from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from morimens_autofarm import __version__
from morimens_autofarm.config import CalibrationConfig, SettingsConfig, TemplateSpec
from morimens_autofarm.ocr import (
    EVENT_DISPLAY_NAMES,
    BossCardInfo,
    BossCardState,
    OCRBackend,
    detect_blocking_notice,
    detect_event_hub_title,
    parse_boss_card_texts,
    scan_hub_bosses,
)
from morimens_autofarm.vision import (
    MatchResult, TemplateLibrary, find_auto_off_candidate, find_lit_auto_candidate, find_template,
)
from morimens_autofarm.win32_io import CaptureBlockedError, EmergencyStopError, GameIO

logger = logging.getLogger(__name__)


class RunPhase(str, Enum):
    IDLE = "idle"
    HUB_BOSS_SELECT = "hub_boss_select"
    PRE_BATTLE_PREP = "pre_battle_prep"
    IN_BATTLE = "in_battle"
    SETTLEMENT = "settlement"
    DEFEAT = "defeat"
    TRANSITION = "transition"
    FINISHED = "finished"
    PAUSED_ERROR = "paused_error"


@dataclass(frozen=True)
class StepReport:
    phase: RunPhase
    action: str
    detail: str
    matched: dict[str, float]


@dataclass
class RunStats:
    runs_completed: int = 0
    defeats: int = 0
    active_boss_slot: int | None = None
    last_boss_remaining: dict[int, int] = field(default_factory=dict)
    non_decrement_streak: int = 0
    pause_reason: str | None = None


class BossAutoFarmEngine:
    def __init__(
        self,
        io: GameIO,
        ocr: OCRBackend,
        settings: SettingsConfig,
        calibration: CalibrationConfig,
        templates: TemplateLibrary,
        dry_run: bool = False,
        max_runs: int | None = None,
        debug_dir: Path | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.io = io
        self.ocr = ocr
        self.settings = settings
        self.calibration = calibration
        self.templates = templates
        self.dry_run = dry_run
        self.max_runs = max_runs
        self.debug_dir = debug_dir
        self._clock = clock

        self.stats = RunStats()
        self._last_click_at: float = -1e9
        self._last_auto_click_at: float = -1e9
        self._auto_confirmed_this_battle: bool = False
        self._auto_clicks = 0
        self._auto_candidate: MatchResult | None = None
        self._last_auto_target: MatchResult | None = None
        self._battle_start_time: float | None = None
        self._unknown_since: float | None = None
        self._capture_blocked_since: float | None = None
        self._network_grace = False
        self._support_scrolls: int = 0
        self._support_refreshes: int = 0
        self._support_picker_open: bool = False
        self._support_portrait_selected: bool = False
        self._support_confirm_clicks: int = 0
        self._first_filtered_attempts: int = 0
        self._awaiting_support_after_boss: bool = False
        self._prep_unmatched_ticks: int = 0
        self._battle_entered_since_hub: bool = False
        self._entered_boss_remaining: int | None = None
        self._hub_ocr_unknown_streak: int = 0
        self._consecutive_defeats: int = 0
        self._defeat_latched: bool = False
        self._last_focus_attempt_at: float = -1e9
        self._focus_attempted_this_loss: bool = False

    def _save_debug_frame(self, frame_rgb: np.ndarray, tag: str) -> Path | None:
        if self.debug_dir is None:
            return None
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.debug_dir / f"{ts}_{tag}.png"
        Image.fromarray(frame_rgb).save(path)
        return path

    def _match_all_templates(self, frame_rgb: np.ndarray) -> dict[str, MatchResult]:
        results: dict[str, MatchResult] = {}
        portrait_names: list[str] = []
        for name in self.templates.names():
            if self._is_support_portrait(name):
                portrait_names.append(name)
                continue
            spec = self.templates.get_spec(name)
            tpl = self.templates.load_rgb(name)
            if spec is None or tpl is None:
                continue
            match = find_template(frame_rgb, tpl, spec)
            if match is not None:
                results[name] = match

        # Skip heavy full-list support portrait FFT when in first_filtered mode or on a decisive non-picker screen
        skip_portraits = (
            self.settings.support_select_mode == "first_filtered"
            or any(
                k in results
                for k in (
                    "defeat_indicator",
                    "duplicate_wheel_confirm_btn",
                    "start_battle_btn",
                    "auto_on",
                    "auto_off",
                )
            )
            or any(k.startswith(("settlement_", "hub_anchor")) for k in results)
        )
        if skip_portraits:
            return results

        for name in sorted(portrait_names):
            spec = self.templates.get_spec(name)
            tpl = self.templates.load_rgb(name)
            if spec is None or tpl is None:
                continue
            effective_spec = TemplateSpec(
                name=spec.name,
                filename=spec.filename,
                ref_width=spec.ref_width,
                ref_height=spec.ref_height,
                search_roi=self.calibration.support_list_roi,
                threshold=spec.threshold,
                color_check=spec.color_check,
                max_color_diff=spec.max_color_diff,
                click_point=spec.click_point,
            )
            match = find_template(frame_rgb, tpl, effective_spec)
            if match is not None:
                results[name] = match
                break  # First matching highest-priority 神图 portrait is sufficient
        return results

    def _scan_hub(self, frame_rgb: np.ndarray) -> list[BossCardInfo]:
        cards = scan_hub_bosses(frame_rgb, self.calibration.boss_slots, self.ocr)
        exhausted_spec = self.templates.get_spec("boss_exhausted")
        exhausted_tpl = self.templates.load_rgb("boss_exhausted") if exhausted_spec else None
        if exhausted_spec is None or exhausted_tpl is None:
            return cards

        # Optional visual fallback for exhausted boss cards
        enriched: list[BossCardInfo] = []
        slot_map = {s.slot_id: s for s in self.calibration.boss_slots}
        for card in cards:
            if card.state == BossCardState.UNKNOWN and card.slot_id in slot_map:
                slot = slot_map[card.slot_id]
                card_spec = TemplateSpec(
                    name="boss_exhausted",
                    filename=exhausted_spec.filename,
                    ref_width=exhausted_spec.ref_width,
                    ref_height=exhausted_spec.ref_height,
                    search_roi=slot.status_rect(),
                    threshold=exhausted_spec.threshold,
                    color_check=exhausted_spec.color_check,
                    max_color_diff=exhausted_spec.max_color_diff,
                )
                if find_template(frame_rgb, exhausted_tpl, card_spec) is not None:
                    enriched.append(
                        BossCardInfo(
                            slot_id=card.slot_id,
                            title=card.title,
                            state=BossCardState.EXHAUSTED,
                            remaining=0,
                            total=card.total,
                            raw_status=card.raw_status,
                            raw_count=card.raw_count,
                        )
                    )
                    continue
            enriched.append(card)
        return enriched

    def _detect_hub_via_templates(self, matches: dict[str, MatchResult]) -> str | None:
        mode = self.settings.event_mode
        if mode in ("auto", "qunxing") and "hub_anchor_qunxing" in matches:
            return "qunxing"
        if mode in ("auto", "zhushi") and "hub_anchor" in matches:
            return "zhushi"
        for k in matches:
            if k.startswith("hub_anchor"):
                ev = "qunxing" if "qunxing" in k else "zhushi"
                if mode in ("auto", ev):
                    return ev
        return None

    def _detect_hub_via_ocr(self, frame_rgb: np.ndarray) -> str | None:
        return detect_event_hub_title(frame_rgb, self.ocr, event_mode=self.settings.event_mode)

    def inspect_frame(self, frame_rgb: np.ndarray) -> tuple[RunPhase, dict[str, MatchResult], list[BossCardInfo]]:
        matches = self._match_all_templates(frame_rgb)
        hub_cards: list[BossCardInfo] = []
        if "defeat_indicator" in matches:
            phase = RunPhase.DEFEAT
        elif any(
            k in matches
            for k in (
                "duplicate_wheel_confirm_btn",
                "start_battle_btn",
                "support_confirm_btn",
                "support_refresh_btn",
                "support_slot_btn",
                "boss_enter_btn",
            )
        ) or any(self._is_support_portrait(k) for k in matches):
            phase = RunPhase.PRE_BATTLE_PREP
        elif "auto_on" in matches or "auto_off" in matches:
            phase = RunPhase.IN_BATTLE
        elif any(k.startswith("settlement_") for k in matches):
            phase = RunPhase.SETTLEMENT
        elif self._detect_hub_via_templates(matches) is not None or self._detect_hub_via_ocr(frame_rgb) is not None:
            phase = RunPhase.HUB_BOSS_SELECT
            hub_cards = self._scan_hub(frame_rgb)
        else:
            phase = RunPhase.TRANSITION
        return phase, matches, hub_cards

    @staticmethod
    def _is_support_portrait(name: str) -> bool:
        return name.startswith("support_") and name not in {
            "support_slot_btn",
            "support_confirm_btn",
            "support_refresh_btn",
        }

    def _ensure_foreground(self) -> bool:
        if self.dry_run or getattr(self.io, "background_input", False):
            return True
        if self.io.is_foreground():
            self._focus_attempted_this_loss = False
            return True
        if not self.settings.auto_focus_window:
            return False
        now = self._clock()
        if not self._focus_attempted_this_loss and (now - self._last_focus_attempt_at >= self.settings.focus_retry_sec):
            self._last_focus_attempt_at = now
            self._focus_attempted_this_loss = True
            ok = self.io.focus_window()
            if ok:
                self._focus_attempted_this_loss = False
            return ok
        return False

    def _perform_click(self, x: int, y: int) -> bool:
        if self.dry_run:
            return True
        if not self._ensure_foreground():
            return False
        ok = self.io.click_client(x, y)
        if ok:
            self._last_click_at = self._clock()
        return ok

    def _perform_escape(self) -> bool:
        if self.dry_run:
            return True
        if not self._ensure_foreground():
            return False
        ok = self.io.press_escape()
        if ok:
            self._last_click_at = self._clock()
        return ok

    def _scan_boss_detail_remaining(self, frame_rgb: np.ndarray, btn: MatchResult) -> BossCardInfo:
        frame_h, frame_w = frame_rgb.shape[:2]
        x1 = max(0, btn.bbox[0] - 20)
        x2 = min(frame_w, btn.bbox[2] + 20)
        y2 = max(4, min(frame_h, btn.bbox[1] + int(round(frame_h * 0.008))))
        y1 = max(0, btn.bbox[1] - int(round(frame_h * 0.068)))
        if x2 - x1 < 10 or y2 - y1 < 8:
            return BossCardInfo(self.stats.active_boss_slot or 0, "", BossCardState.UNKNOWN, None, None, "", "")
        full_crop = Image.fromarray(frame_rgb[y1:y2, x1:x2])
        # Isolate right half (pure digits, no Chinese prefix '剩余掉落次数' colliding with leading '1' of '10/50')
        num_crop = full_crop.crop((int(full_crop.width * 0.48), 0, full_crop.width, full_crop.height))
        num_upscaled = num_crop.resize((max(2, num_crop.width * 3), max(2, num_crop.height * 3)), Image.Resampling.BICUBIC)
        status_text = self.ocr.recognize(full_crop, lang="zh-Hans-CN")
        count_text = self.ocr.recognize(num_upscaled, lang="en-US")
        return parse_boss_card_texts(self.stats.active_boss_slot or 0, "", status_text, count_text)

    def _perform_support_scroll(self, frame_w: int, frame_h: int) -> bool:
        if self.dry_run:
            return True
        if not self._ensure_foreground():
            return False
        roi = self.calibration.support_list_roi
        cx, cy = roi.center().to_pixels(frame_w, frame_h)
        if self.settings.scroll_mode == "drag":
            _, y1, _, y2 = roi.to_pixels(frame_w, frame_h)
            start_y = int(y1 + (y2 - y1) * 0.72)
            end_y = int(y1 + (y2 - y1) * 0.28)
            ok = self.io.drag_client(cx, start_y, cx, end_y)
        else:
            ok = self.io.wheel_client(cx, cy, self.settings.wheel_delta)
        if ok:
            self._last_click_at = self._clock()
        return ok

    def _score_map(self, matches: dict[str, MatchResult]) -> dict[str, float]:
        return {k: round(v.score, 4) for k, v in matches.items()}

    def _reset_support_counters(self) -> None:
        self._support_scrolls = 0
        self._support_refreshes = 0
        self._support_picker_open = False
        self._support_portrait_selected = False
        self._support_confirm_clicks = 0
        self._first_filtered_attempts = 0
        self._awaiting_support_after_boss = False
        self._prep_unmatched_ticks = 0

    def _run_first_filtered_support_pick(
        self,
        frame: np.ndarray,
        matches: dict[str, MatchResult],
        scores: dict[str, float],
    ) -> StepReport:
        frame_h, frame_w = frame.shape[:2]
        if self._first_filtered_attempts < 2:
            row_idx = self._first_filtered_attempts + 1
            ny = min(0.85, self.settings.first_support_y + self._first_filtered_attempts * self.settings.support_row_step_y)
            cx = max(0, min(frame_w - 1, int(round(self.settings.first_support_x * frame_w))))
            cy = max(0, min(frame_h - 1, int(round(ny * frame_h))))
            if not self._perform_click(cx, cy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._first_filtered_attempts += 1
            self._support_portrait_selected = True
            self._support_confirm_clicks = 0
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                f"click:first_filtered_support_{row_idx}",
                f"Selecting filtered support row {row_idx} at ({cx}, {cy})",
                scores,
            )
        if "support_refresh_btn" in matches and self._support_refreshes < self.settings.max_support_refreshes:
            btn = matches["support_refresh_btn"]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._support_refreshes += 1
            self._first_filtered_attempts = 0
            self._support_portrait_selected = False
            self._support_confirm_clicks = 0
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                "click:support_refresh_btn",
                f"Refreshing filtered support list ({self._support_refreshes}/{self.settings.max_support_refreshes})",
                scores,
            )
        saved = self._save_debug_frame(frame, "support_not_found")
        return StepReport(
            RunPhase.PAUSED_ERROR,
            "pause:support_not_found",
            f"Filtered support selection did not enable 上场 after refreshes; debug={saved}",
            scores,
        )

    def _run_support_scroll_or_refresh(
        self,
        frame: np.ndarray,
        matches: dict[str, MatchResult],
        scores: dict[str, float],
    ) -> StepReport:
        frame_h, frame_w = frame.shape[:2]
        if self._support_scrolls < self.settings.max_support_scrolls:
            if not self._perform_support_scroll(frame_w, frame_h):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._support_scrolls += 1
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                "scroll_support",
                f"Scrolling support list ({self._support_scrolls}/{self.settings.max_support_scrolls})",
                scores,
            )
        if "support_refresh_btn" in matches and self._support_refreshes < self.settings.max_support_refreshes:
            btn = matches["support_refresh_btn"]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._support_refreshes += 1
            self._support_scrolls = 0
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                "click:support_refresh_btn",
                f"Refreshing support list ({self._support_refreshes}/{self.settings.max_support_refreshes})",
                scores,
            )
        saved = self._save_debug_frame(frame, "support_not_found")
        return StepReport(
            RunPhase.PAUSED_ERROR,
            "pause:support_not_found",
            f"No 神图 support found after scrolls/refreshes; debug={saved}",
            scores,
        )

    def _auto_diagnostics(self, frame: np.ndarray) -> str:
        if self._battle_start_time is None:
            return f"frame={frame.shape[1]}x{frame.shape[0]} no active battle"
        fields = [f"frame={frame.shape[1]}x{frame.shape[0]}", f"auto_clicks={self._auto_clicks}",
                  f"confirmed={self._auto_confirmed_this_battle}"]
        for key in ("auto_off", "auto_on"):
            spec = self.templates.get_spec(key)
            tpl = self.templates.load_rgb(key)
            if spec is None:
                fields.append(f"{key}=missing_spec")
            elif tpl is None:
                fields.append(f"{key}=missing_file")
            else:
                # Report rejected candidates too. These never enter the action path.
                best = find_template(frame, tpl, replace(spec, threshold=0.0, color_check=False))
                if best:
                    fields.append(f"{key}(score={best.score:.3f},diff={best.color_diff:.1f})")
                else:
                    fields.append(f"{key}=invalid_roi")
        return " ".join(fields)

    def _check_screen_timeout(
        self, frame: np.ndarray, now: float, scores: dict[str, float], *, picker: bool = False
    ) -> StepReport | None:
        if self._unknown_since is None:
            self._unknown_since = now
            self._network_grace = False
            return None
        elapsed = now - self._unknown_since
        timeout = self.settings.unknown_timeout_sec
        if elapsed <= timeout:
            return None

        # Only a recognized network overlay earns extra time. Keep the original
        # start time so repeated notices cannot extend this deadline indefinitely.
        deadline = timeout + min(timeout, 45.0)
        if not self._network_grace or elapsed >= deadline:
            notice = detect_blocking_notice(frame, self.ocr)
            self._network_grace = notice == "network_loading"
        else:
            notice = "network_loading"

        if self._network_grace and elapsed < deadline:
            return StepReport(RunPhase.TRANSITION, "wait:network_loading",
                              f"网络通信中，等待恢复 ({elapsed:.0f}/{deadline:g}s)", scores)

        if notice == "sync_lost":
            tag, message = "sync_lost", "游戏已失去同步，请重新登录并返回活动页"
        elif notice == "update_required":
            tag, message = "update_required", "游戏需要资源更新，请重启游戏完成更新"
        elif notice == "network_loading":
            tag, message = "network_timeout", "网络通信超时，请检查游戏连接"
        else:
            tag = "unknown_timeout"
            message = "助战列表加载超时" if picker else "未识别画面，请检查弹窗、活动页及窗口比例"
        saved = self._save_debug_frame(frame, "support_picker_timeout" if picker and not notice else tag)
        return StepReport(RunPhase.PAUSED_ERROR, f"pause:{tag}",
                          f"{message} ({elapsed:.1f}s); {self._auto_diagnostics(frame)}; debug={saved}", scores)

    def step(self) -> StepReport:
        if self.io.check_emergency_stop():
            raise EmergencyStopError("Emergency stop triggered (F8 or top-left corner)")

        now = self._clock()
        if now - self._last_click_at < self.settings.click_cooldown_sec:
            return StepReport(RunPhase.TRANSITION, "wait:click_cooldown", "Waiting click cooldown", {})

        previous_candidate = self._auto_candidate
        self._auto_candidate = None
        try:
            frame = self.io.capture_client()
        except CaptureBlockedError as exc:
            self._unknown_since = None
            if self._capture_blocked_since is None:
                self._capture_blocked_since = now
            if now - self._capture_blocked_since > self.settings.unknown_timeout_sec:
                return StepReport(RunPhase.PAUSED_ERROR, "pause:capture_blocked", str(exc), {})
            return StepReport(RunPhase.TRANSITION, "wait:capture_blocked", str(exc), {})
        except RuntimeError as exc:
            self._unknown_since = None
            self._capture_blocked_since = None
            self._ensure_foreground()
            return StepReport(RunPhase.TRANSITION, "wait:window_unavailable", f"Window unavailable: {exc}", {})

        self._capture_blocked_since = None
        frame_h, frame_w = frame.shape[:2]
        matches = self._match_all_templates(frame)
        scores = self._score_map(matches)

        # 1. Defeat handling (highest priority safety check; count only after foreground/action confirmation)
        if "defeat_indicator" in matches:
            self._unknown_since = None
            self._prep_unmatched_ticks = 0
            next_defeat_count = self._consecutive_defeats if self._defeat_latched else (self._consecutive_defeats + 1)
            if (
                self.settings.defeat_action == "retry"
                and next_defeat_count <= self.settings.max_consecutive_defeats
                and "defeat_return_btn" in matches
            ):
                btn = matches["defeat_return_btn"]
                if not self._perform_click(*btn.click_xy):
                    return StepReport(RunPhase.DEFEAT, "wait:not_foreground", "Game window not foreground", scores)
                if not self._defeat_latched:
                    self.stats.defeats += 1
                    self._consecutive_defeats += 1
                    self._defeat_latched = True
                self._battle_entered_since_hub = False
                self._battle_start_time = None
                return StepReport(
                    RunPhase.DEFEAT,
                    "click:defeat_return_btn",
                    f"Defeat #{self._consecutive_defeats}, clicking return button",
                    scores,
                )
            if not self._defeat_latched:
                self.stats.defeats += 1
                self._consecutive_defeats += 1
                self._defeat_latched = True
            saved = self._save_debug_frame(frame, "defeat")
            return StepReport(
                RunPhase.PAUSED_ERROR,
                "pause:defeat",
                f"Defeat detected (count={self._consecutive_defeats}); debug={saved}",
                scores,
            )

        # Clear defeat latch once defeat screen is gone
        if matches:
            self._defeat_latched = False

        # 2. Duplicate 命轮 confirmation popup (beats everything in prep)
        if "duplicate_wheel_confirm_btn" in matches:
            self._unknown_since = None
            self._prep_unmatched_ticks = 0
            btn = matches["duplicate_wheel_confirm_btn"]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                "click:duplicate_wheel_confirm_btn",
                "Confirming duplicate wheel dialog",
                scores,
            )

        # 3. Lit 「调查」 button (proves support is selected & ready!)
        if "start_battle_btn" in matches:
            self._unknown_since = None
            btn = matches["start_battle_btn"]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._reset_support_counters()
            self._battle_entered_since_hub = True
            self._battle_start_time = now
            self._last_auto_click_at = -1e9
            self._last_auto_target = None
            self._auto_confirmed_this_battle = False
            self._auto_clicks = 0
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                "click:start_battle_btn",
                "Support ready; clicking lit 调查 button to start battle",
                scores,
            )

        # 4. Support hire confirmation button ('上场'): ONLY click AFTER we selected a support!
        if "support_confirm_btn" in matches and self._support_portrait_selected:
            self._unknown_since = None
            self._prep_unmatched_ticks = 0
            btn = matches["support_confirm_btn"]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._support_confirm_clicks += 1
            if self._support_confirm_clicks >= 3:
                # If repeated confirm clicks did not close picker, clear selection and re-pick cleanly
                self._support_portrait_selected = False
                self._support_confirm_clicks = 0
                self._first_filtered_attempts = 0
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                "click:support_confirm_btn",
                "Confirming hired support",
                scores,
            )

        # 5. 神图 support portraits (ordered support_1, support_2, ...)
        portrait_keys = sorted(k for k in matches if self._is_support_portrait(k))
        if portrait_keys:
            self._unknown_since = None
            self._prep_unmatched_ticks = 0
            chosen_key = portrait_keys[0]
            btn = matches[chosen_key]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._support_portrait_selected = True
            self._support_confirm_clicks = 0
            return StepReport(
                RunPhase.PRE_BATTLE_PREP,
                f"click:{chosen_key}",
                f"Hiring support {chosen_key} (score={btn.score:.3f}, cdiff={btn.color_diff:.1f})",
                scores,
            )

        # 6. Support picker positively verified open ('刷新' visible) -> pick / scroll / refresh / safe pause
        if "support_refresh_btn" in matches:
            self._unknown_since = None
            self._prep_unmatched_ticks = 0
            self._support_picker_open = True
            if self.settings.support_select_mode == "first_filtered":
                return self._run_first_filtered_support_pick(frame, matches, scores)
            return self._run_support_scroll_or_refresh(frame, matches, scores)

        # 7. Boss detail enter ('挑战') / Support slot entry ('助战')
        # Checked BEFORE any unverified _support_picker_open fallback so laggy/missed '助战' clicks
        # retry '助战' instead of blindly clicking party slots 1-3 on Team Prep!
        if "boss_enter_btn" in matches:
            self._unknown_since = None
            self._prep_unmatched_ticks = 0
            self._battle_start_time = None
            self._auto_confirmed_this_battle = False
            self._support_picker_open = False
            self._support_portrait_selected = False
            self._support_confirm_clicks = 0
            self._first_filtered_attempts = 0
            btn = matches["boss_enter_btn"]
            detail_card = self._scan_boss_detail_remaining(frame, btn)

            # If returning here directly from settlement after a battle, record completion & guards!
            if self._battle_entered_since_hub:
                self.stats.runs_completed += 1
                self._battle_entered_since_hub = False
                self._consecutive_defeats = 0
                if (
                    self._entered_boss_remaining is not None
                    and detail_card.remaining is not None
                    and detail_card.remaining >= self._entered_boss_remaining
                ):
                    self.stats.non_decrement_streak += 1
                elif detail_card.remaining is not None:
                    self.stats.non_decrement_streak = 0
                if self.stats.non_decrement_streak >= self.settings.max_non_decrement_runs:
                    saved = self._save_debug_frame(frame, "non_decrement_detail")
                    return StepReport(
                        RunPhase.PAUSED_ERROR,
                        "pause:non_decrement",
                        f"Boss detail remaining stuck at {detail_card.remaining} for {self.stats.non_decrement_streak} runs; debug={saved}",
                        scores,
                    )
                if self.max_runs is not None and self.stats.runs_completed >= self.max_runs:
                    return StepReport(
                        RunPhase.FINISHED,
                        "finish:max_runs",
                        f"Reached max_runs={self.max_runs}",
                        scores,
                    )

            if detail_card.remaining is not None and self.stats.active_boss_slot is not None:
                self.stats.last_boss_remaining[self.stats.active_boss_slot] = detail_card.remaining

            # If this Boss is exhausted (0/50), press ESC to return to hub and switch to next Boss.
            # Guard against leading-digit OCR clips (e.g. '10/50' misread as '0/50'):
            # a single battle drops remaining by at most 4 (1 base + max 3 daily first-win bonus).
            suspicious_zero_clip = (
                detail_card.state == BossCardState.EXHAUSTED
                and detail_card.remaining == 0
                and self._entered_boss_remaining is not None
                and self._entered_boss_remaining > 4
            )
            if suspicious_zero_clip:
                logger.warning(
                    "Ignoring suspicious detail OCR 0/%s when previous remaining was %d (likely clipped leading digit); continuing battle",
                    detail_card.total,
                    self._entered_boss_remaining,
                )
            elif detail_card.state == BossCardState.EXHAUSTED:
                if not self._perform_escape():
                    return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
                self._reset_support_counters()
                return StepReport(
                    RunPhase.PRE_BATTLE_PREP,
                    "key:esc_boss_exhausted",
                    f"Boss detail shows exhausted ({detail_card.raw_count or detail_card.raw_status}); pressing ESC to return to hub",
                    scores,
                )

            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            if detail_card.remaining is not None and not suspicious_zero_clip:
                self._entered_boss_remaining = detail_card.remaining
            elif suspicious_zero_clip and self._entered_boss_remaining is not None:
                # Conservatively decrement estimate by 1 when battle finished so we still reach <=4 naturally
                self._entered_boss_remaining = max(1, self._entered_boss_remaining - 1)
            self._awaiting_support_after_boss = True
            rem_label = f" ({detail_card.remaining}/{detail_card.total})" if detail_card.remaining is not None else ""
            return StepReport(RunPhase.PRE_BATTLE_PREP, "click:boss_enter_btn", f"Entering boss prep screen{rem_label}", scores)

        if "support_slot_btn" in matches:
            self._unknown_since = None
            self._prep_unmatched_ticks = 0
            self._support_portrait_selected = False
            self._support_confirm_clicks = 0
            self._first_filtered_attempts = 0
            btn = matches["support_slot_btn"]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.PRE_BATTLE_PREP, "wait:not_foreground", "Game window not foreground", scores)
            self._support_picker_open = True
            return StepReport(RunPhase.PRE_BATTLE_PREP, "click:support_slot_btn", "Opening support selection list", scores)

        # 7b. Waiting for support picker to finish loading after clicking '助战'
        if self._support_picker_open:
            has_refresh_tpl = self.templates.load_rgb("support_refresh_btn") is not None
            if has_refresh_tpl:
                # Never blind-click while network/UI is still loading the support picker!
                timeout = self._check_screen_timeout(frame, now, scores, picker=True)
                if timeout:
                    return timeout
                return StepReport(
                    RunPhase.TRANSITION,
                    "wait:support_picker_loading",
                    "Waiting for support picker list to finish loading",
                    scores,
                )
            # Only when user intentionally omitted support_refresh_btn.png: allow settle ticks before fallback
            self._prep_unmatched_ticks += 1
            if self._prep_unmatched_ticks < 2:
                return StepReport(
                    RunPhase.TRANSITION,
                    "wait:support_picker_loading",
                    "Waiting for support picker list to settle",
                    scores,
                )
            self._unknown_since = None
            if self.settings.support_select_mode == "first_filtered":
                return self._run_first_filtered_support_pick(frame, matches, scores)
            return self._run_support_scroll_or_refresh(frame, matches, scores)

        # After 调查, two stable samples can identify battle even during dim animations.
        # The AUTO latch below prevents toggling a previously confirmed button.
        if not matches and self._battle_start_time is not None:
            candidate = None
            if self._last_auto_target is not None:
                candidate = find_lit_auto_candidate(frame, self.templates, self._last_auto_target)
            if candidate is None and self._battle_entered_since_hub:
                candidate = find_auto_off_candidate(frame, self.templates)
            if candidate is not None:
                scores[f"{candidate.name}_candidate"] = candidate.score
                stable = previous_candidate and previous_candidate.name == candidate.name and all(
                    abs(a - b) <= 2 for a, b in zip(candidate.bbox, previous_candidate.bbox)
                )
                if stable or (candidate.name == "auto_on" and self._auto_confirmed_this_battle):
                    matches[candidate.name] = candidate
                    scores[candidate.name] = candidate.score
                else:
                    self._auto_candidate = candidate

        # 8. In battle: AUTO ON / AUTO OFF (compare color_diff & score when both hit)
        if "auto_on" in matches or "auto_off" in matches:
            self._unknown_since = None
            self._reset_support_counters()
            if self._battle_start_time is None:
                self._battle_start_time = now
            if now - self._battle_start_time > self.settings.battle_timeout_sec:
                saved = self._save_debug_frame(frame, "battle_timeout")
                return StepReport(
                    RunPhase.PAUSED_ERROR,
                    "pause:battle_timeout",
                    f"Battle exceeded {self.settings.battle_timeout_sec}s; {self._auto_diagnostics(frame)}; debug={saved}",
                    scores,
                )
            auto_is_on = "auto_on" in matches
            if "auto_on" in matches and "auto_off" in matches:
                m_on = matches["auto_on"]
                m_off = matches["auto_off"]
                # Prefer whichever state matches closer in color_diff (tie-break by ZNCC score)
                auto_is_on = (m_on.color_diff, -m_on.score) < (m_off.color_diff, -m_off.score)
            if auto_is_on:
                self._auto_confirmed_this_battle = True
                source = "bright glyphs" if "auto_on_candidate" in scores else "template"
                return StepReport(RunPhase.IN_BATTLE, "wait:in_battle_auto_on",
                                  f"Battle running with AUTO enabled ({source})", scores)
            if self._auto_confirmed_this_battle:
                return StepReport(
                    RunPhase.IN_BATTLE,
                    "wait:auto_already_confirmed",
                    "AUTO already confirmed this battle; ignoring transient dark frame",
                    scores,
                )
            if now - self._last_auto_click_at < self.settings.auto_click_cooldown_sec:
                return StepReport(RunPhase.IN_BATTLE, "wait:auto_cooldown", "Waiting after AUTO click", scores)
            btn = matches["auto_off"]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.IN_BATTLE, "wait:auto_input_failed", "AUTO OFF detected; click failed", scores)
            self._last_auto_click_at = now
            self._last_auto_target = btn
            self._auto_clicks += 1
            source = "two-frame" if "auto_off_candidate" in scores else "template"
            return StepReport(RunPhase.IN_BATTLE, "click:auto_off",
                              f"Enabling AUTO battle ({source}, score={btn.score:.3f}, diff={btn.color_diff:.1f})", scores)

        # 9. Settlement screens
        settlement_keys = sorted(k for k in matches if k.startswith("settlement_"))
        if settlement_keys:
            self._unknown_since = None
            self._battle_start_time = None
            self._auto_confirmed_this_battle = False
            self._consecutive_defeats = 0
            self._reset_support_counters()
            key = settlement_keys[0]
            btn = matches[key]
            if not self._perform_click(*btn.click_xy):
                return StepReport(RunPhase.SETTLEMENT, "wait:not_foreground", "Game window not foreground", scores)
            return StepReport(
                RunPhase.SETTLEMENT,
                f"click:{key}",
                f"Advancing settlement via {key} at {btn.click_xy}",
                scores,
            )

        # 10. Hub Boss Selection (诸世垂临 / 群星阖眼 — template anchor OR automatic OCR title fallback)
        detected_hub = self._detect_hub_via_templates(matches)
        if detected_hub is None:
            detected_hub = self._detect_hub_via_ocr(frame)

        if detected_hub is not None:
            self._auto_candidate = None
            event_label = EVENT_DISPLAY_NAMES.get(detected_hub, detected_hub)
            self._unknown_since = None
            self._battle_start_time = None
            self._auto_confirmed_this_battle = False
            self._reset_support_counters()
            cards = self._scan_hub(frame)
            card_by_slot = {c.slot_id: c for c in cards}

            if all(c.state == BossCardState.UNKNOWN for c in cards):
                self._hub_ocr_unknown_streak += 1
                if self._hub_ocr_unknown_streak < self.settings.ocr_retry_limit:
                    return StepReport(
                        RunPhase.HUB_BOSS_SELECT,
                        "wait:ocr_retry",
                        f"[{event_label}] All boss cards UNKNOWN ({self._hub_ocr_unknown_streak}/{self.settings.ocr_retry_limit})",
                        scores,
                    )
                saved = self._save_debug_frame(frame, "hub_ocr_failed")
                return StepReport(
                    RunPhase.PAUSED_ERROR,
                    "pause:hub_ocr_failed",
                    f"[{event_label}] Failed to OCR boss cards on hub; debug={saved}",
                    scores,
                )

            # Track completed run & non-decrement guard (retry if previous boss transiently UNKNOWN)
            if self._battle_entered_since_hub:
                prev_slot = self.stats.active_boss_slot
                if prev_slot is not None and prev_slot in card_by_slot and card_by_slot[prev_slot].state == BossCardState.UNKNOWN:
                    self._hub_ocr_unknown_streak += 1
                    if self._hub_ocr_unknown_streak < self.settings.ocr_retry_limit:
                        return StepReport(
                            RunPhase.HUB_BOSS_SELECT,
                            "wait:ocr_retry",
                            f"[{event_label}] Previous Boss {prev_slot} transiently UNKNOWN after battle ({self._hub_ocr_unknown_streak}/{self.settings.ocr_retry_limit})",
                            scores,
                        )
                    saved = self._save_debug_frame(frame, "hub_ocr_prev_unknown")
                    return StepReport(
                        RunPhase.PAUSED_ERROR,
                        "pause:hub_ocr_failed",
                        f"[{event_label}] Previous Boss {prev_slot} remained UNKNOWN after battle; debug={saved}",
                        scores,
                    )

                self.stats.runs_completed += 1
                self._battle_entered_since_hub = False
                self._consecutive_defeats = 0
                if prev_slot is not None and prev_slot in card_by_slot:
                    prev_card = card_by_slot[prev_slot]
                    if (
                        self._entered_boss_remaining is not None
                        and prev_card.remaining is not None
                        and prev_card.remaining >= self._entered_boss_remaining
                    ):
                        self.stats.non_decrement_streak += 1
                    else:
                        self.stats.non_decrement_streak = 0
                    if self.stats.non_decrement_streak >= self.settings.max_non_decrement_runs:
                        saved = self._save_debug_frame(frame, "non_decrement")
                        return StepReport(
                            RunPhase.PAUSED_ERROR,
                            "pause:non_decrement",
                            f"[{event_label}] Boss {prev_slot} remaining stuck at {prev_card.remaining} for {self.stats.non_decrement_streak} runs; debug={saved}",
                            scores,
                        )
                if self.max_runs is not None and self.stats.runs_completed >= self.max_runs:
                    self._hub_ocr_unknown_streak = 0
                    return StepReport(
                        RunPhase.FINISHED,
                        "finish:max_runs",
                        f"[{event_label}] Reached max_runs={self.max_runs}",
                        scores,
                    )

            for c in cards:
                if c.remaining is not None:
                    self.stats.last_boss_remaining[c.slot_id] = c.remaining

            # Choose next available boss according to configured boss_order
            slot_cfg_map = {s.slot_id: s for s in self.calibration.boss_slots}
            target_card: BossCardInfo | None = None
            for sid in self.settings.boss_order:
                c = card_by_slot.get(sid)
                if c is not None and c.state == BossCardState.AVAILABLE and (c.remaining or 0) > 0:
                    target_card = c
                    break

            if target_card is None:
                ordered_cards = [card_by_slot[sid] for sid in self.settings.boss_order if sid in card_by_slot]
                if any(c.state == BossCardState.UNKNOWN for c in ordered_cards):
                    self._hub_ocr_unknown_streak += 1
                    if self._hub_ocr_unknown_streak < self.settings.ocr_retry_limit:
                        return StepReport(
                            RunPhase.HUB_BOSS_SELECT,
                            "wait:ocr_retry",
                            f"[{event_label}] Partial UNKNOWN on hub ({self._hub_ocr_unknown_streak}/{self.settings.ocr_retry_limit})",
                            scores,
                        )
                    saved = self._save_debug_frame(frame, "hub_ocr_partial_unknown")
                    return StepReport(
                        RunPhase.PAUSED_ERROR,
                        "pause:hub_ocr_failed",
                        f"[{event_label}] Unresolved UNKNOWN boss card on hub; debug={saved}",
                        scores,
                    )
                self._hub_ocr_unknown_streak = 0
                return StepReport(
                    RunPhase.FINISHED,
                    "finish:all_exhausted",
                    f"[{event_label}] All unlocked bosses in order have 0 remaining drops",
                    scores,
                )

            self._hub_ocr_unknown_streak = 0
            slot_cfg = slot_cfg_map[target_card.slot_id]
            click_x, click_y = slot_cfg.click_point.to_pixels(frame_w, frame_h)
            if not self._perform_click(click_x, click_y):
                return StepReport(RunPhase.HUB_BOSS_SELECT, "wait:not_foreground", "Game window not foreground", scores)
            self.stats.active_boss_slot = target_card.slot_id
            self._entered_boss_remaining = target_card.remaining
            self._awaiting_support_after_boss = True
            return StepReport(
                RunPhase.HUB_BOSS_SELECT,
                f"click:boss_{target_card.slot_id}",
                f"[{event_label}] Entering Boss {target_card.slot_id} ({target_card.title}) remaining={target_card.remaining}/{target_card.total}",
                scores,
            )

        # 11. In match_portrait mode only: if optional support_slot_btn & support_refresh_btn were skipped,
        # allow wheel-scrolling the support list after 1 settle tick and safe-pausing if none found.
        if self._awaiting_support_after_boss and self.settings.support_select_mode == "match_portrait":
            self._prep_unmatched_ticks += 1
            if self._prep_unmatched_ticks >= 2:
                self._unknown_since = None
                return self._run_support_scroll_or_refresh(frame, matches, scores)
            return StepReport(RunPhase.TRANSITION, "wait:prep_settle", "Waiting for support list to load", scores)

        # 12. Unknown / loading transition frame
        timeout = self._check_screen_timeout(frame, now, scores)
        if timeout:
            return timeout
        if self._auto_candidate is not None:
            return StepReport(RunPhase.TRANSITION, "wait:auto_candidate",
                              f"Rechecking {self._auto_candidate.name} lettering (score={self._auto_candidate.score:.3f})", scores)
        return StepReport(RunPhase.TRANSITION, "wait:transition", "Waiting for recognizable screen", scores)

    def run(self, stop_event: threading.Event | None = None) -> RunStats:
        logger.info(
            "Starting boss auto-farm loop (version=%s, dry_run=%s, boss_order=%s, max_runs=%s)",
            __version__,
            self.dry_run,
            self.settings.boss_order,
            self.max_runs,
        )
        self.stats.pause_reason = None
        if self.templates.get_spec("auto_on") is None or self.templates.load_rgb("auto_on") is None:
            logger.warning("缺少 auto_on 模板或配置，将在点击后复核文字亮度。建议使用完整发行包或重新采集开启态。")
        last_action = "startup"
        while stop_event is None or not stop_event.is_set():
            try:
                report = self.step()
            except EmergencyStopError as exc:
                logger.warning("Stopped by emergency trigger: %s", exc)
                break

            prefix = "[DRY-RUN 未点击] " if self.dry_run else ""
            if report.phase == RunPhase.PAUSED_ERROR:
                self.stats.pause_reason = report.action
                prefix += f"[v{__version__} last={last_action}] "
            elif not report.action.startswith("wait:") or report.phase == RunPhase.IN_BATTLE:
                last_action = report.action
            logger.info("%s[%s] %s — %s", prefix, report.phase.value, report.action, report.detail)
            if report.phase in (RunPhase.FINISHED, RunPhase.PAUSED_ERROR):
                break
            time.sleep(self.settings.poll_interval_sec)
        return self.stats
