from __future__ import annotations

from pathlib import Path
import numpy as np
import pytest
from PIL import Image

from morimens_autofarm.config import (
    CalibrationConfig,
    NormPoint,
    NormRect,
    SettingsConfig,
    TemplateSpec,
    default_boss_slots,
    load_calibration,
)
from morimens_autofarm.ocr import BossCardInfo, BossCardState
from morimens_autofarm.state_machine import BossAutoFarmEngine, RunPhase
from morimens_autofarm.vision import MatchResult, TemplateLibrary
from morimens_autofarm.win32_io import CaptureBlockedError, WindowGeometry


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class FakeGameIO:
    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.width = width
        self.height = height
        self.frame = np.zeros((height, width, 3), dtype=np.uint8)
        self.foreground = True
        self.emergency = False
        self.actions: list[tuple] = []

    def find_window(self) -> WindowGeometry | None:
        return WindowGeometry(1, 0, 0, self.width, self.height)

    def capture_client(self) -> np.ndarray:
        return self.frame

    def is_foreground(self) -> bool:
        return self.foreground

    def focus_window(self) -> bool:
        self.foreground = True
        return True

    def click_client(self, x: int, y: int, jitter: int = 3) -> bool:
        self.actions.append(("click", x, y))
        return True

    def wheel_client(self, x: int, y: int, delta: int) -> bool:
        self.actions.append(("wheel", x, y, delta))
        return True

    def drag_client(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.25) -> bool:
        self.actions.append(("drag", x1, y1, x2, y2))
        return True

    def press_escape(self) -> bool:
        self.actions.append(("key", "ESC"))
        return True

    def check_emergency_stop(self) -> bool:
        return self.emergency


class FakeOCR:
    def __init__(self, hub_results: list[BossCardInfo] | None = None) -> None:
        self.hub_results = hub_results or []

    def recognize(self, image: Image.Image, lang: str = "zh-Hans-CN") -> str:
        return ""

    def close(self) -> None:
        pass


def _make_match(name: str, cx: int, cy: int, score: float = 0.96) -> MatchResult:
    return MatchResult(name=name, score=score, color_diff=2.0, bbox=(cx - 20, cy - 10, cx + 20, cy + 10), click_xy=(cx, cy))


def _make_engine(
    tmp_path: Path,
    monkeypatch,
    matches_provider,
    hub_provider=None,
    settings: SettingsConfig | None = None,
    dry_run: bool = False,
) -> tuple[BossAutoFarmEngine, FakeGameIO, FakeClock]:
    io = FakeGameIO()
    clock = FakeClock()
    ocr = FakeOCR()
    cal = CalibrationConfig(
        boss_slots=default_boss_slots(),
        templates={
            "hub_anchor": TemplateSpec("hub_anchor", "hub.png", 1280, 720, NormRect(0, 0, 0.3, 0.2)),
            "start_battle_btn": TemplateSpec("start_battle_btn", "start.png", 1280, 720, NormRect(0.6, 0.7, 1.0, 1.0), color_check=True),
            "support_slot_btn": TemplateSpec("support_slot_btn", "slot.png", 1280, 720, NormRect(0.1, 0.1, 0.5, 0.5)),
            "support_1": TemplateSpec("support_1", "s1.png", 1280, 720, NormRect(0.1, 0.2, 0.9, 0.8), color_check=True),
            "support_refresh_btn": TemplateSpec("support_refresh_btn", "ref.png", 1280, 720, NormRect(0.7, 0.1, 0.95, 0.25)),
            "duplicate_wheel_confirm_btn": TemplateSpec("duplicate_wheel_confirm_btn", "dup.png", 1280, 720, NormRect(0.3, 0.4, 0.7, 0.8)),
            "auto_off": TemplateSpec("auto_off", "aoff.png", 1280, 720, NormRect(0.8, 0.0, 1.0, 0.2), color_check=True),
            "auto_on": TemplateSpec("auto_on", "aon.png", 1280, 720, NormRect(0.8, 0.0, 1.0, 0.2), color_check=True),
            "settlement_1": TemplateSpec("settlement_1", "set1.png", 1280, 720, NormRect(0.3, 0.1, 0.7, 0.3), click_point=NormPoint(0.5, 0.92)),
            "defeat_indicator": TemplateSpec("defeat_indicator", "def.png", 1280, 720, NormRect(0.3, 0.2, 0.7, 0.5)),
            "defeat_return_btn": TemplateSpec("defeat_return_btn", "dret.png", 1280, 720, NormRect(0.3, 0.6, 0.7, 0.9)),
        },
        support_list_roi=NormRect(0.2, 0.2, 0.8, 0.8),
    )
    lib = TemplateLibrary(tmp_path, cal.templates)
    cfg = settings or SettingsConfig(click_cooldown_sec=0.0, auto_click_cooldown_sec=3.0)
    engine = BossAutoFarmEngine(
        io=io,
        ocr=ocr,
        settings=cfg,
        calibration=cal,
        templates=lib,
        dry_run=dry_run,
        debug_dir=tmp_path / "debug",
        clock=clock,
    )
    monkeypatch.setattr(engine, "_match_all_templates", lambda frame: matches_provider())
    if hub_provider is not None:
        monkeypatch.setattr(engine, "_scan_hub", lambda frame: hub_provider())
    return engine, io, clock


def test_prep_priority_duplicate_wheel_beats_start_and_support(tmp_path: Path, monkeypatch):
    matches = {
        "duplicate_wheel_confirm_btn": _make_match("duplicate_wheel_confirm_btn", 640, 480),
        "start_battle_btn": _make_match("start_battle_btn", 1100, 650),
        "support_slot_btn": _make_match("support_slot_btn", 200, 300),
    }
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches)
    report = engine.step()
    assert report.phase == RunPhase.PRE_BATTLE_PREP
    assert report.action == "click:duplicate_wheel_confirm_btn"
    assert io.actions == [("click", 640, 480)]


def test_prep_priority_lit_start_battle_beats_support_slot(tmp_path: Path, monkeypatch):
    matches = {
        "start_battle_btn": _make_match("start_battle_btn", 1100, 650),
        "support_slot_btn": _make_match("support_slot_btn", 200, 300),
        "support_1": _make_match("support_1", 500, 400),
    }
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches)
    report = engine.step()
    assert report.phase == RunPhase.PRE_BATTLE_PREP
    assert report.action == "click:start_battle_btn"
    assert io.actions == [("click", 1100, 650)]


def test_support_scroll_then_refresh_then_safe_pause(tmp_path: Path, monkeypatch):
    # Support picker open (support_refresh_btn visible), no support_1..4 matched
    matches = {"support_refresh_btn": _make_match("support_refresh_btn", 1050, 120)}
    cfg = SettingsConfig(
        click_cooldown_sec=0.0,
        support_select_mode="match_portrait",
        max_support_scrolls=2,
        max_support_refreshes=1,
        wheel_delta=-360,
    )
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: matches, settings=cfg)
    seen_actions = []
    for _ in range(6):
        rep = engine.step()
        seen_actions.append(rep.action)
        clock.advance(1.0)
        if rep.phase == RunPhase.PAUSED_ERROR:
            break
    assert seen_actions == [
        "scroll_support",
        "scroll_support",
        "click:support_refresh_btn",
        "scroll_support",
        "scroll_support",
        "pause:support_not_found",
    ]
    assert rep.phase == RunPhase.PAUSED_ERROR


def test_auto_off_clicks_once_and_respects_cooldown(tmp_path: Path, monkeypatch):
    matches = {"auto_off": _make_match("auto_off", 1180, 80)}
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: matches)
    r1 = engine.step()
    assert r1.phase == RunPhase.IN_BATTLE
    assert r1.action == "click:auto_off"
    clock.advance(1.0)  # still inside 3.0s auto cooldown
    r2 = engine.step()
    assert r2.phase == RunPhase.IN_BATTLE
    assert r2.action == "wait:auto_cooldown"
    assert len(io.actions) == 1


def test_hub_selects_first_available_advances_and_finishes(tmp_path: Path, monkeypatch):
    hub_state = [
        [
            BossCardInfo(1, "B1", BossCardState.EXHAUSTED, 0, 50, "0/50", "0/50"),
            BossCardInfo(2, "B2", BossCardState.AVAILABLE, 5, 50, "5/50", "5/50"),
            BossCardInfo(3, "B3", BossCardState.AVAILABLE, 50, 50, "50/50", "50/50"),
            BossCardInfo(4, "B4", BossCardState.LOCKED, None, None, "解锁", ""),
        ]
    ]
    matches = {"hub_anchor": _make_match("hub_anchor", 100, 60)}
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches, hub_provider=lambda: hub_state[0])

    r1 = engine.step()
    assert r1.phase == RunPhase.HUB_BOSS_SELECT
    assert r1.action == "click:boss_2"
    assert len(io.actions) == 1

    # Now all unlocked bosses are 0/50 -> FINISHED
    hub_state[0] = [
        BossCardInfo(1, "B1", BossCardState.EXHAUSTED, 0, 50, "0/50", "0/50"),
        BossCardInfo(2, "B2", BossCardState.EXHAUSTED, 0, 50, "0/50", "0/50"),
        BossCardInfo(3, "B3", BossCardState.EXHAUSTED, 0, 50, "0/50", "0/50"),
        BossCardInfo(4, "B4", BossCardState.LOCKED, None, None, "解锁", ""),
    ]
    r2 = engine.step()
    assert r2.phase == RunPhase.FINISHED


def test_non_decrement_guard_pauses_after_3_stuck_runs(tmp_path: Path, monkeypatch):
    state = {"mode": "hub"}
    hub_cards = [
        BossCardInfo(1, "B1", BossCardState.AVAILABLE, 22, 50, "22/50", "22/50"),
        BossCardInfo(2, "B2", BossCardState.LOCKED, None, None, "解锁", ""),
        BossCardInfo(3, "B3", BossCardState.LOCKED, None, None, "解锁", ""),
        BossCardInfo(4, "B4", BossCardState.LOCKED, None, None, "解锁", ""),
    ]

    def get_matches():
        if state["mode"] == "hub":
            return {"hub_anchor": _make_match("hub_anchor", 100, 60)}
        return {"start_battle_btn": _make_match("start_battle_btn", 1100, 650)}

    cfg = SettingsConfig(click_cooldown_sec=0.0, max_non_decrement_runs=3)
    engine, _, _ = _make_engine(tmp_path, monkeypatch, get_matches, hub_provider=lambda: hub_cards, settings=cfg)

    # 3 runs where Boss 1 stays at 22/50 upon returning to hub
    for _ in range(3):
        state["mode"] = "hub"
        r_hub = engine.step()
        if r_hub.phase == RunPhase.PAUSED_ERROR:
            break
        state["mode"] = "prep"
        engine.step()  # enters battle

    state["mode"] = "hub"
    final_rep = engine.step()
    assert final_rep.phase == RunPhase.PAUSED_ERROR
    assert final_rep.action == "pause:non_decrement"
    assert list((tmp_path / "debug").glob("*.png"))


def test_settlement_uses_custom_click_point_and_dry_run_never_clicks(tmp_path: Path, monkeypatch):
    # MatchResult already resolves custom click_point from vision.py (640, 662) vs bbox center (640, 140)
    custom_match = MatchResult(
        name="settlement_1",
        score=0.95,
        color_diff=1.0,
        bbox=(500, 100, 780, 180),
        click_xy=(640, 662),
    )
    engine_real, io_real, _ = _make_engine(tmp_path, monkeypatch, lambda: {"settlement_1": custom_match}, dry_run=False)
    r_real = engine_real.step()
    assert r_real.phase == RunPhase.SETTLEMENT
    assert io_real.actions == [("click", 640, 662)]

    engine_dry, io_dry, _ = _make_engine(tmp_path, monkeypatch, lambda: {"settlement_1": custom_match}, dry_run=True)
    r_dry = engine_dry.step()
    assert r_dry.phase == RunPhase.SETTLEMENT
    assert io_dry.actions == []


def test_defeat_default_pauses_and_retry_uses_dedicated_return_btn(tmp_path: Path, monkeypatch):
    matches = {
        "defeat_indicator": _make_match("defeat_indicator", 640, 260),
        "defeat_return_btn": _make_match("defeat_return_btn", 640, 560),
    }
    engine_pause, io_pause, _ = _make_engine(
        tmp_path, monkeypatch, lambda: matches, settings=SettingsConfig(defeat_action="pause")
    )
    r_p = engine_pause.step()
    assert r_p.phase == RunPhase.PAUSED_ERROR
    assert io_pause.actions == []

    screen = {"mode": "defeat"}
    defeat_matches = {
        "defeat_indicator": _make_match("defeat_indicator", 640, 260),
        "defeat_return_btn": _make_match("defeat_return_btn", 640, 560),
    }
    engine_retry, io_retry, _ = _make_engine(
        tmp_path,
        monkeypatch,
        lambda: defeat_matches if screen["mode"] == "defeat" else {"start_battle_btn": _make_match("start_battle_btn", 1100, 650)},
        settings=SettingsConfig(click_cooldown_sec=0.0, defeat_action="retry", max_consecutive_defeats=1),
    )
    r_r1 = engine_retry.step()
    assert r_r1.phase == RunPhase.DEFEAT
    assert io_retry.actions == [("click", 640, 560)]
    # Enter next battle, then lose a second consecutive time -> PAUSED_ERROR
    screen["mode"] = "battle_start"
    assert engine_retry.step().action == "click:start_battle_btn"
    screen["mode"] = "defeat"
    r_r2 = engine_retry.step()
    assert r_r2.phase == RunPhase.PAUSED_ERROR


def test_hub_partial_unknown_pauses_after_ocr_retry_limit(tmp_path: Path, monkeypatch):
    # Boss 1 fails OCR (UNKNOWN), Boss 2 & 3 EXHAUSTED, Boss 4 LOCKED
    hub_cards = [
        BossCardInfo(1, "B1", BossCardState.UNKNOWN, None, None, "", ""),
        BossCardInfo(2, "B2", BossCardState.EXHAUSTED, 0, 50, "0/50", "0/50"),
        BossCardInfo(3, "B3", BossCardState.EXHAUSTED, 0, 50, "0/50", "0/50"),
        BossCardInfo(4, "B4", BossCardState.LOCKED, None, None, "解锁", ""),
    ]
    matches = {"hub_anchor": _make_match("hub_anchor", 100, 60)}
    cfg = SettingsConfig(click_cooldown_sec=0.0, ocr_retry_limit=3)
    engine, _, _ = _make_engine(tmp_path, monkeypatch, lambda: matches, hub_provider=lambda: hub_cards, settings=cfg)

    r1 = engine.step()
    r2 = engine.step()
    r3 = engine.step()
    assert r1.action == "wait:ocr_retry"
    assert r2.action == "wait:ocr_retry"
    assert r3.phase == RunPhase.PAUSED_ERROR
    assert r3.action == "pause:hub_ocr_failed"


def test_hub_post_battle_prev_slot_unknown_retries_before_advancing(tmp_path: Path, monkeypatch):
    # Returning from Boss 1 battle; first hub frame has Boss 1 UNKNOWN while Boss 2 is AVAILABLE
    mode = {"screen": "hub", "calls": 0}
    matches_hub = {"hub_anchor": _make_match("hub_anchor", 100, 60)}
    matches_start = {"start_battle_btn": _make_match("start_battle_btn", 1100, 650)}

    def hub_provider():
        mode["calls"] += 1
        if mode["calls"] == 1:
            return [
                BossCardInfo(1, "B1", BossCardState.AVAILABLE, 22, 50, "22/50", "22/50"),
                BossCardInfo(2, "B2", BossCardState.AVAILABLE, 50, 50, "50/50", "50/50"),
            ]
        if mode["calls"] == 2:
            # Transient OCR glitch on Boss 1 after returning from battle
            return [
                BossCardInfo(1, "B1", BossCardState.UNKNOWN, None, None, "", ""),
                BossCardInfo(2, "B2", BossCardState.AVAILABLE, 50, 50, "50/50", "50/50"),
            ]
        return [
            BossCardInfo(1, "B1", BossCardState.AVAILABLE, 21, 50, "21/50", "21/50"),
            BossCardInfo(2, "B2", BossCardState.AVAILABLE, 50, 50, "50/50", "50/50"),
        ]

    engine, _, _ = _make_engine(
        tmp_path,
        monkeypatch,
        lambda: matches_hub if mode["screen"] == "hub" else matches_start,
        hub_provider=hub_provider,
    )
    assert engine.step().action == "click:boss_1"
    mode["screen"] = "prep"
    assert engine.step().action == "click:start_battle_btn"
    mode["screen"] = "hub"
    # Transient UNKNOWN on prev Boss 1 must retry instead of jumping to Boss 2!
    r_retry = engine.step()
    assert r_retry.action == "wait:ocr_retry"
    assert engine.stats.runs_completed == 0
    # Next frame parses Boss 1 = 21/50 cleanly -> counts run and continues Boss 1
    r_ok = engine.step()
    assert r_ok.action == "click:boss_1"
    assert engine.stats.runs_completed == 1


def test_battle_prefers_better_color_match_between_auto_on_and_auto_off(tmp_path: Path, monkeypatch):
    # Both auto_on and auto_off pass threshold, but auto_off is a much better color match
    matches = {
        "auto_on": MatchResult("auto_on", score=0.84, color_diff=24.0, bbox=(0, 0, 20, 20), click_xy=(1180, 80)),
        "auto_off": MatchResult("auto_off", score=0.96, color_diff=3.0, bbox=(0, 0, 20, 20), click_xy=(1180, 80)),
    }
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches)
    r = engine.step()
    assert r.phase == RunPhase.IN_BATTLE
    assert r.action == "click:auto_off"
    assert io.actions == [("click", 1180, 80)]


def test_focus_attempts_once_per_loss_and_minimized_capture_does_not_crash(tmp_path: Path, monkeypatch):
    matches = {"start_battle_btn": _make_match("start_battle_btn", 1100, 650)}
    cfg = SettingsConfig(click_cooldown_sec=0.0, auto_focus_window=True, focus_retry_sec=10.0)
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: matches, settings=cfg)
    io.foreground = False
    focus_calls = []

    def deny_focus():
        focus_calls.append(clock())
        return False

    monkeypatch.setattr(io, "focus_window", deny_focus)
    r1 = engine.step()
    clock.advance(1.0)
    r2 = engine.step()
    assert r1.action == "wait:not_foreground"
    assert r2.action == "wait:not_foreground"
    # Must NOT spam SetForegroundWindow on every tick while user Alt-Tabbed away
    assert len(focus_calls) == 1

    # Minimized window capture failure must not crash step()
    monkeypatch.setattr(io, "capture_client", lambda: (_ for _ in ()).throw(RuntimeError("minimized")))
    r3 = engine.step()
    assert r3.phase == RunPhase.TRANSITION
    assert r3.action == "wait:window_unavailable"


def test_defeat_not_counted_while_not_foreground_or_latched(tmp_path: Path, monkeypatch):
    matches = {
        "defeat_indicator": _make_match("defeat_indicator", 640, 260),
        "defeat_return_btn": _make_match("defeat_return_btn", 640, 560),
    }
    cfg = SettingsConfig(click_cooldown_sec=0.0, defeat_action="retry", max_consecutive_defeats=1, auto_focus_window=False)
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches, settings=cfg)
    io.foreground = False

    r1 = engine.step()
    r2 = engine.step()
    assert r1.action == "wait:not_foreground"
    assert r2.action == "wait:not_foreground"
    assert engine.stats.defeats == 0

    io.foreground = True
    r3 = engine.step()
    assert r3.phase == RunPhase.DEFEAT
    assert r3.action == "click:defeat_return_btn"
    assert engine.stats.defeats == 1
    # Same defeat screen still closing on next tick must NOT double-count as a 2nd defeat
    r4 = engine.step()
    assert r4.phase == RunPhase.DEFEAT
    assert engine.stats.defeats == 1


def test_support_scroll_and_pause_reachable_without_optional_slot_or_refresh_buttons(tmp_path: Path, monkeypatch):
    # User skipped optional support_slot_btn & support_refresh_btn; after clicking Boss 1,
    # prep screen opens directly to support list with no support_1..4 visible on page 1.
    state = {"screen": "hub"}
    hub_cards = [BossCardInfo(1, "B1", BossCardState.AVAILABLE, 22, 50, "22/50", "22/50")]
    cfg = SettingsConfig(
        click_cooldown_sec=0.0,
        support_select_mode="match_portrait",
        max_support_scrolls=2,
        max_support_refreshes=1,
    )
    engine, io, _ = _make_engine(
        tmp_path,
        monkeypatch,
        lambda: {"hub_anchor": _make_match("hub_anchor", 100, 60)} if state["screen"] == "hub" else {},
        hub_provider=lambda: hub_cards,
        settings=cfg,
    )
    assert engine.step().action == "click:boss_1"
    state["screen"] = "support_list_no_match"
    actions = []
    for _ in range(5):
        rep = engine.step()
        actions.append(rep.action)
        if rep.phase == RunPhase.PAUSED_ERROR:
            break
    # Allow brief transition settle, then scroll twice and pause safely without clicking wrong support
    assert "scroll_support" in actions
    assert actions.count("scroll_support") == 2
    assert actions[-1] == "pause:support_not_found"


def test_support_confirm_does_not_fire_before_selecting_shentu_portrait(tmp_path: Path, monkeypatch):
    # On the support picker screen, '上场' (support_confirm_btn) is already visible alongside support_1..4.
    # Engine must click support_1 FIRST, then click support_confirm_btn on the next tick.
    matches = {
        "support_confirm_btn": _make_match("support_confirm_btn", 1100, 650),
        "support_1": _make_match("support_1", 400, 360),
        "support_refresh_btn": _make_match("support_refresh_btn", 800, 650),
    }
    engine, io, _ = _make_engine(
        tmp_path,
        monkeypatch,
        lambda: matches,
        settings=SettingsConfig(click_cooldown_sec=0.0, support_select_mode="match_portrait"),
    )
    r1 = engine.step()
    assert r1.action == "click:support_1"
    r2 = engine.step()
    assert r2.action == "click:support_confirm_btn"
    assert io.actions == [("click", 400, 360), ("click", 1100, 650)]


def test_support_confirm_ignored_when_no_shentu_portrait_visible_yet(tmp_path: Path, monkeypatch):
    # Even if '上场' is visible (e.g. default slot-1 non-神图 highlighted), engine must scroll instead of hiring slot-1!
    matches = {
        "support_confirm_btn": _make_match("support_confirm_btn", 1100, 650),
        "support_refresh_btn": _make_match("support_refresh_btn", 800, 650),
    }
    cfg = SettingsConfig(
        click_cooldown_sec=0.0,
        support_select_mode="match_portrait",
        max_support_scrolls=1,
        max_support_refreshes=0,
    )
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches, settings=cfg)
    r1 = engine.step()
    assert r1.action == "scroll_support"
    r2 = engine.step()
    assert r2.phase == RunPhase.PAUSED_ERROR
    assert r2.action == "pause:support_not_found"
    assert all(a[0] != "click" for a in io.actions)


def test_first_filtered_mode_clicks_row1_then_confirm_without_portrait_templates(tmp_path: Path, monkeypatch):
    # Game filter '已筛选唤醒体' is active: no support_1..4 matched, only support_refresh_btn visible at first,
    # then after clicking Row 1, lit support_confirm_btn ('上场') appears.
    stage = {"selected": False}

    def get_matches():
        if stage["selected"]:
            return {
                "support_refresh_btn": _make_match("support_refresh_btn", 796, 658),
                "support_confirm_btn": _make_match("support_confirm_btn", 1100, 658),
            }
        return {"support_refresh_btn": _make_match("support_refresh_btn", 796, 658)}

    cfg = SettingsConfig(click_cooldown_sec=0.0, support_select_mode="first_filtered")
    engine, io, _ = _make_engine(tmp_path, monkeypatch, get_matches, settings=cfg)

    r1 = engine.step()
    assert r1.phase == RunPhase.PRE_BATTLE_PREP
    assert r1.action == "click:first_filtered_support_1"
    # Clicking Row 1 selects a support and lights up '上场'
    stage["selected"] = True
    r2 = engine.step()
    assert r2.phase == RunPhase.PRE_BATTLE_PREP
    assert r2.action == "click:support_confirm_btn"
    assert len(io.actions) == 2
    assert io.actions[1] == ("click", 1100, 658)


def test_first_filtered_mode_falls_back_to_row2_then_refresh_if_confirm_stays_disabled(tmp_path: Path, monkeypatch):
    matches = {"support_refresh_btn": _make_match("support_refresh_btn", 796, 658)}
    cfg = SettingsConfig(
        click_cooldown_sec=0.0,
        support_select_mode="first_filtered",
        max_support_refreshes=1,
    )
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches, settings=cfg)
    actions = [engine.step().action for _ in range(6)]
    assert actions == [
        "click:first_filtered_support_1",
        "click:first_filtered_support_2",
        "click:support_refresh_btn",
        "click:first_filtered_support_1",
        "click:first_filtered_support_2",
        "pause:support_not_found",
    ]


def test_click_cooldown_skips_capture_and_matching(tmp_path: Path, monkeypatch):
    matches = {"start_battle_btn": _make_match("start_battle_btn", 1100, 650)}
    cfg = SettingsConfig(click_cooldown_sec=1.5)
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: matches, settings=cfg)
    captures = []
    orig_capture = io.capture_client
    monkeypatch.setattr(io, "capture_client", lambda: (captures.append(clock()), orig_capture())[1])

    r1 = engine.step()
    assert r1.action == "click:start_battle_btn"
    assert len(captures) == 1

    clock.advance(0.5)
    r2 = engine.step()
    assert r2.action == "wait:click_cooldown"
    assert len(captures) == 1  # Did NOT capture or run FFT during cooldown!


def test_detail_page_exhausted_presses_esc_to_return_to_hub(tmp_path: Path, monkeypatch):
    matches = {"boss_enter_btn": _make_match("boss_enter_btn", 1050, 620)}
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches)
    monkeypatch.setattr(
        engine,
        "_scan_boss_detail_remaining",
        lambda frame, btn: BossCardInfo(1, "", BossCardState.EXHAUSTED, 0, 50, "剩余掉落次数 0/50", "0/50"),
    )
    r = engine.step()
    assert r.phase == RunPhase.PRE_BATTLE_PREP
    assert r.action == "key:esc_boss_exhausted"
    assert io.actions == [("key", "ESC")]


def test_settlement_to_boss_detail_counts_run_and_honors_max_runs(tmp_path: Path, monkeypatch):
    screen = {"mode": "start"}

    def get_matches():
        if screen["mode"] == "start":
            return {"start_battle_btn": _make_match("start_battle_btn", 1100, 650)}
        if screen["mode"] == "settlement":
            return {"settlement_1": _make_match("settlement_1", 1100, 650)}
        return {"boss_enter_btn": _make_match("boss_enter_btn", 1050, 620)}

    engine, io, _ = _make_engine(tmp_path, monkeypatch, get_matches)
    engine.max_runs = 1
    monkeypatch.setattr(
        engine,
        "_scan_boss_detail_remaining",
        lambda frame, btn: BossCardInfo(1, "", BossCardState.AVAILABLE, 19, 50, "剩余掉落次数 19/50", "19/50"),
    )

    assert engine.step().action == "click:start_battle_btn"
    screen["mode"] = "settlement"
    assert engine.step().action == "click:settlement_1"
    screen["mode"] = "detail"
    r_done = engine.step()
    assert r_done.phase == RunPhase.FINISHED
    assert r_done.action == "finish:max_runs"
    assert engine.stats.runs_completed == 1


def test_auto_confirmed_latch_prevents_mid_battle_dark_flash_retoggle(tmp_path: Path, monkeypatch):
    screen = {"mode": "auto_on"}

    def get_matches():
        if screen["mode"] == "auto_on":
            return {"auto_on": _make_match("auto_on", 100, 500)}
        return {"auto_off": _make_match("auto_off", 100, 500)}

    engine, io, clock = _make_engine(tmp_path, monkeypatch, get_matches)
    r1 = engine.step()
    assert r1.action == "wait:in_battle_auto_on"

    # Later dark ultimate flash briefly matches auto_off -> MUST NOT click and toggle AUTO off!
    clock.advance(10.0)
    screen["mode"] = "auto_off"
    r2 = engine.step()
    assert r2.phase == RunPhase.IN_BATTLE
    assert r2.action == "wait:auto_already_confirmed"
    assert io.actions == []


@pytest.mark.parametrize("width,height", [(1280, 720), (1920, 1066), (1920, 1080), (2560, 1440)])
def test_auto_tinted_background_needs_battle_and_stable_glyphs(width, height):
    # Synthetic battle backgrounds, using the actual release templates and ROIs.
    config = Path(__file__).resolve().parents[1] / "config"
    cal = load_calibration(config / "calibration.json")
    keys = ("auto_on", "auto_off", "start_battle_btn", "settlement_1")
    lib = TemplateLibrary(config / "templates", {k: cal.templates[k] for k in keys})
    io = FakeGameIO(width, height)
    clock = FakeClock()
    engine = BossAutoFarmEngine(io, FakeOCR(), SettingsConfig(), cal, lib, clock=clock)

    def render(key, tint=False, offset=0):
        io.frame.fill(0)
        tpl = Image.fromarray(lib.load_rgb(key))
        size = round(tpl.width * width / 2560), round(tpl.height * height / 1440)
        patch = np.asarray(tpl.resize(size, Image.Resampling.BICUBIC))
        if tint:
            # Simulate a warm gradient showing through the darker parts of the UI.
            opacity = np.clip((patch @ [0.299, 0.587, 0.114] - 50) / 80, 0, 1)
            gradient = np.linspace(120, 0, size[0])[None, :, None] * [1, 0.6, 0.2]
            patch = np.clip(patch + gradient * (1 - opacity[:, :, None]), 0, 255)
        if key.startswith("auto"):
            x, y = round(width * 0.027) + offset, round(width * 0.383)
        else:
            x, y = round(width * 0.74), round(io.height * 0.82)
        io.frame[y:y + size[1], x:x + size[0]] = patch
        clock.advance(2)
        return x + size[0] // 2, y + size[1] // 2

    render("auto_off", tint=True)
    assert engine.step().action == "wait:transition"
    assert engine.step().action == "wait:transition"
    assert not io.actions
    render("start_battle_btn")
    assert engine.step().action == "click:start_battle_btn"
    render("auto_off", tint=True, offset=10)
    assert engine.step().action == "wait:auto_candidate"
    expected = render("auto_off", tint=True)
    assert engine.step().action == "wait:auto_candidate"
    io.frame.fill(0)
    assert engine.step().action == "wait:transition"
    render("auto_off", tint=True)
    assert engine.step().action == "wait:auto_candidate"
    clock.advance(1)
    assert engine.step().action == "click:auto_off"
    assert io.actions[-1] == ("click", *expected)
    render("auto_on")
    assert engine.step().action == "wait:in_battle_auto_on"
    render("auto_off", tint=True)
    for _ in range(4):
        clock.advance(13)
        assert engine.step().action == "wait:auto_candidate"
        clock.advance(1)
        assert engine.step().action == "wait:auto_already_confirmed"
    assert len(io.actions) == 2
    io.frame.fill(0)
    assert engine.step().action == "wait:transition"
    clock.advance(46)
    report = engine.step()
    assert report.action == "pause:unknown_timeout"
    assert "auto_clicks=1 confirmed=True" in report.detail
    assert "auto_off(score=" in report.detail and "auto_on(score=" in report.detail


@pytest.mark.parametrize("mode", ["complete", "missing_spec", "missing_file", "invalid_roi"])
def test_auto_on_2560x1369_uniform_scale_and_missing_template(mode):
    from dataclasses import replace

    config = Path(__file__).resolve().parents[1] / "config"
    cal = load_calibration(config / "calibration.json")
    specs = {k: cal.templates[k] for k in ("auto_on", "auto_off", "start_battle_btn", "settlement_1")}
    if mode == "missing_spec":
        del specs["auto_on"]
    elif mode == "missing_file":
        specs["auto_on"] = replace(specs["auto_on"], filename="absent.png")
    elif mode == "invalid_roi":
        specs["auto_on"] = replace(specs["auto_on"], search_roi=NormRect(0, 0, .01, .01))
    lib = TemplateLibrary(config / "templates", specs)
    io = FakeGameIO(2560, 1369)
    clock = FakeClock()
    engine = BossAutoFarmEngine(io, FakeOCR(), SettingsConfig(), cal, lib, clock=clock)

    def show(key, x=72, y=923):
        io.frame.fill(0)
        with Image.open(config / "templates" / f"{key}.png") as tpl:
            size = tuple(round(v * 1369 / 1440) for v in tpl.size)
            io.frame[y:y+size[1], x:x+size[0]] = tpl.convert("RGB").resize(size, Image.Resampling.BICUBIC)
        clock.advance(4)
        return engine.step()

    assert show("start_battle_btn", 1900, 1120).action == "click:start_battle_btn"
    assert show("auto_off").action == "click:auto_off"
    assert show("auto_off").action == "click:auto_off"
    if mode != "complete":
        assert f"auto_on={mode}" in engine._auto_diagnostics(io.frame)
        assert show("auto_on", x=165).action == "wait:transition"
        assert show("auto_on").action == "wait:auto_candidate"
        io.frame.fill(255)
        assert engine.step().action == "wait:transition"
        assert show("auto_on").action == "wait:auto_candidate"
    assert show("auto_on").action == "wait:in_battle_auto_on"
    clock.advance(46)
    assert engine.step().action == "wait:in_battle_auto_on"
    assert show("auto_off").action == "wait:auto_already_confirmed"
    assert len(io.actions) == 3


def test_large_custom_auto_crop_with_changed_background(tmp_path):
    from dataclasses import replace
    from morimens_autofarm.vision import find_template

    # Simulated extra scenery above and below a user's OFF selection.
    config = Path(__file__).resolve().parents[1] / "config"
    cal = load_calibration(config / "calibration.json")
    spec = replace(cal.templates["auto_off"], ref_height=1369)
    labels = []
    for key in ("auto_off", "auto_on"):
        with Image.open(config / "templates" / f"{key}.png") as tpl:
            labels.append(np.asarray(tpl.convert("RGB").resize((98, 30), Image.Resampling.BICUBIC)))
    off, on = labels
    crop = np.pad(off, ((30, 30), (0, 0), (0, 0)), constant_values=45)
    Image.fromarray(crop).save(tmp_path / "auto_off.png")
    lib = TemplateLibrary(tmp_path, {"auto_off": spec})
    io = FakeGameIO(2560, 1369)
    clock = FakeClock()
    engine = BossAutoFarmEngine(io, FakeOCR(), SettingsConfig(), cal, lib, clock=clock)
    io.frame[893:983, 72:170] = crop
    for _ in range(2):
        assert engine.step().action == "click:auto_off"
        clock.advance(4)
    io.frame[893:923, 72:170] = 177
    io.frame[923:953, 72:170] = on
    best = find_template(io.frame, crop, replace(spec, threshold=0, color_check=False))
    assert 0.4 < best.score < 0.5
    assert engine.step().action == "wait:auto_candidate"
    clock.advance(2)
    assert engine.step().action == "wait:in_battle_auto_on"
    clock.advance(46)
    assert engine.step().action == "wait:in_battle_auto_on"
    assert len(io.actions) == 2


@pytest.mark.parametrize("click_ok", [True, False])
def test_auto_timeout_reports_click_and_confirmation_state(tmp_path, monkeypatch, click_ok):
    screen = {"start_battle_btn": _make_match("start_battle_btn", 1000, 600)}
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: screen)
    assert engine.step().action == "click:start_battle_btn"
    if not click_ok:
        monkeypatch.setattr(io, "click_client", lambda *args: False)
    screen.clear()
    screen["auto_off"] = _make_match("auto_off", 1180, 80)
    assert engine.step().action == ("click:auto_off" if click_ok else "wait:auto_input_failed")
    clock.advance(601)
    report = engine.step()
    assert report.action == "pause:battle_timeout"
    assert f"auto_clicks={int(click_ok)} confirmed=False" in report.detail
    assert len(io.actions) == 1 + int(click_ok)


@pytest.mark.parametrize("picker", [False, True])
def test_network_wait_recovers_without_blind_clicks(tmp_path, monkeypatch, picker):
    key = "support_slot_btn" if picker else "start_battle_btn"
    screen = {key: _make_match(key, 1000, 600)}
    Image.new("RGB", (40, 20)).save(tmp_path / "ref.png")
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: screen)
    assert engine.step().action == f"click:{key}"
    screen.clear()
    monkeypatch.setattr(engine.ocr, "recognize", lambda *a, **kw: "网 络 通 信 中，请稍候")
    engine.step()
    clock.advance(46)
    assert engine.step().action == "wait:network_loading"
    clock.advance(18)
    assert engine.step().action == "wait:network_loading"
    assert len(io.actions) == 1
    ready = "support_refresh_btn" if picker else "auto_off"
    screen[ready] = _make_match(ready, 70, 500)
    assert engine.step().action == ("click:first_filtered_support_1" if picker else "click:auto_off")
    assert len(io.actions) == 2


@pytest.mark.parametrize("message,expected", [
    ("失 去 同 步，稍后将返回登录界面。", "pause:sync_lost"),
    ("檢測到新的遊戲版本，請重新啟動遊戲進行資源更新", "pause:update_required"),
    ("网络通信中，请稍候", "pause:network_timeout"),
    ("确认", "pause:unknown_timeout"),
    ("", "pause:unknown_timeout"),
])
def test_unknown_screen_deadline_is_bounded(tmp_path, monkeypatch, message, expected):
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: {})
    monkeypatch.setattr(engine.ocr, "recognize", lambda *a, **kw: message)
    assert engine.step().action == "wait:transition"
    clock.advance(46)
    report = engine.step()
    if expected == "pause:network_timeout":
        assert report.action == "wait:network_loading"
        clock.advance(45)
        report = engine.step()
    assert report.phase == RunPhase.PAUSED_ERROR
    assert report.action == expected
    assert len(list((tmp_path / "debug").glob("*.png"))) == 1
    assert io.actions == []


def test_window_unavailable_does_not_consume_unknown_timeout(tmp_path, monkeypatch):
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: {})
    assert engine.step().action == "wait:transition"
    with monkeypatch.context() as patch:
        def unavailable():
            raise RuntimeError("minimized")
        patch.setattr(io, "capture_client", unavailable)
        assert engine.step().action == "wait:window_unavailable"
        clock.advance(60)
    assert engine.step().action == "wait:transition"
    clock.advance(46)
    assert engine.step().action == "pause:unknown_timeout"
    assert io.actions == []


def test_capture_blocked_times_out_without_saving_desktop(tmp_path, monkeypatch):
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: {})

    def blocked():
        raise CaptureBlockedError("PrintWindow unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(io, "capture_client", blocked)
        assert engine.step().action == "wait:capture_blocked"
        clock.advance(40)
    assert engine.step().action == "wait:transition"
    monkeypatch.setattr(io, "capture_client", blocked)
    clock.advance(7)
    assert engine.step().action == "wait:capture_blocked"
    clock.advance(46)
    assert engine.step().action == "pause:capture_blocked"
    assert not (tmp_path / "debug").exists()
    assert io.actions == []


def test_pause_log_includes_build_and_last_action(tmp_path, monkeypatch, caplog):
    from morimens_autofarm import __version__

    screen = {"start_battle_btn": _make_match("start_battle_btn", 1000, 600)}
    engine, io, clock = _make_engine(tmp_path, monkeypatch, lambda: screen)

    def advance(seconds):
        screen.clear()
        clock.advance(46)

    monkeypatch.setattr("morimens_autofarm.state_machine.time.sleep", advance)
    with caplog.at_level("INFO"):
        stats = engine.run()
    assert stats.pause_reason == "pause:unknown_timeout"
    assert f"v{__version__} last=click:start_battle_btn" in caplog.messages[-1]
    assert len(io.actions) == 1


def test_state_machine_recognizes_qunxing_hub_via_ocr_without_template(tmp_path: Path, monkeypatch):
    # User switches to 「群星阖眼」 without re-capturing hub_anchor_qunxing; OCR detects hub and selects Boss 1.
    hub_cards = [
        BossCardInfo(1, "群星Boss1", BossCardState.AVAILABLE, 50, 50, "50/50", "50/50"),
        BossCardInfo(2, "群星Boss2", BossCardState.AVAILABLE, 50, 50, "50/50", "50/50"),
        BossCardInfo(3, "群星Boss3", BossCardState.AVAILABLE, 50, 50, "50/50", "50/50"),
        BossCardInfo(4, "群星Boss4", BossCardState.LOCKED, None, None, "解锁", ""),
    ]
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: {}, hub_provider=lambda: hub_cards)
    monkeypatch.setattr(engine, "_detect_hub_via_ocr", lambda frame: "qunxing")
    r = engine.step()
    assert r.phase == RunPhase.HUB_BOSS_SELECT
    assert r.action == "click:boss_1"
    assert "群星阖眼" in r.detail or "qunxing" in r.detail


def test_state_machine_recognizes_hub_anchor_qunxing_template(tmp_path: Path, monkeypatch):
    hub_cards = [BossCardInfo(1, "B1", BossCardState.AVAILABLE, 10, 50, "10/50", "10/50")]
    matches = {"hub_anchor_qunxing": _make_match("hub_anchor_qunxing", 120, 60)}
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: matches, hub_provider=lambda: hub_cards)
    r = engine.step()
    assert r.phase == RunPhase.HUB_BOSS_SELECT
    assert r.action == "click:boss_1"


def test_detail_page_rejects_impossible_jump_from_11_to_0_and_continues_battle(tmp_path: Path, monkeypatch):
    # Overnight bug: Boss 1 was at 10/50 on hub, detail OCR clipped '10/50' -> '0/50'.
    # Dropping >4 in a single battle is impossible; must NOT press ESC ping-pong!
    screen = {"mode": "hub"}
    hub_cards = [BossCardInfo(1, "允我们在此燃尽", BossCardState.AVAILABLE, 10, 50, "10/50", "10/50")]

    def get_matches():
        if screen["mode"] == "hub":
            return {"hub_anchor_qunxing": _make_match("hub_anchor_qunxing", 120, 60)}
        return {"boss_enter_btn": _make_match("boss_enter_btn", 1050, 620)}

    engine, io, _ = _make_engine(tmp_path, monkeypatch, get_matches, hub_provider=lambda: hub_cards)
    monkeypatch.setattr(
        engine,
        "_scan_boss_detail_remaining",
        lambda frame, btn: BossCardInfo(1, "", BossCardState.EXHAUSTED, 0, 50, "剩余掉落次数 0/50", "0/50"),
    )

    assert engine.step().action == "click:boss_1"  # Hub reports 10/50
    screen["mode"] = "detail"
    r_detail = engine.step()
    assert r_detail.action == "click:boss_enter_btn"
    assert ("key", "ESC") not in io.actions


def test_detail_page_allows_genuine_1_to_0_exhausted_esc(tmp_path: Path, monkeypatch):
    # When Boss 1 really drops from 1/50 -> 0/50, ESC must still fire cleanly!
    screen = {"mode": "hub"}
    hub_cards = [BossCardInfo(1, "B1", BossCardState.AVAILABLE, 1, 50, "1/50", "1/50")]

    def get_matches():
        if screen["mode"] == "hub":
            return {"hub_anchor_qunxing": _make_match("hub_anchor_qunxing", 120, 60)}
        if screen["mode"] == "start":
            return {"start_battle_btn": _make_match("start_battle_btn", 1100, 650)}
        return {"boss_enter_btn": _make_match("boss_enter_btn", 1050, 620)}

    engine, io, _ = _make_engine(tmp_path, monkeypatch, get_matches, hub_provider=lambda: hub_cards)
    monkeypatch.setattr(
        engine,
        "_scan_boss_detail_remaining",
        lambda frame, btn: BossCardInfo(1, "", BossCardState.EXHAUSTED, 0, 50, "剩余掉落次数 0/50", "0/50"),
    )

    assert engine.step().action == "click:boss_1"
    screen["mode"] = "start"
    assert engine.step().action == "click:start_battle_btn"
    screen["mode"] = "detail"
    r_esc = engine.step()
    assert r_esc.action == "key:esc_boss_exhausted"
    assert ("key", "ESC") in io.actions


def test_missed_boss_click_on_qunxing_hub_retries_instead_of_scrolling_and_pausing(tmp_path: Path, monkeypatch):
    # Overnight bug: after clicking boss_1 on OCR-only 群星阖眼 hub, if click didn't open boss page,
    # next ticks stayed on hub. In first_filtered mode, must re-detect hub and retry clicking boss_1,
    # NEVER scroll_support / pause:support_not_found!
    hub_cards = [BossCardInfo(1, "允我们在此燃尽", BossCardState.AVAILABLE, 10, 50, "10/50", "10/50")]
    cfg = SettingsConfig(click_cooldown_sec=0.0, support_select_mode="first_filtered")
    engine, io, _ = _make_engine(tmp_path, monkeypatch, lambda: {}, hub_provider=lambda: hub_cards, settings=cfg)
    monkeypatch.setattr(engine, "_detect_hub_via_ocr", lambda frame: "qunxing")

    r1 = engine.step()
    r2 = engine.step()
    r3 = engine.step()
    assert r1.action == "click:boss_1"
    assert r2.action == "click:boss_1"
    assert r3.action == "click:boss_1"
    assert r3.phase == RunPhase.HUB_BOSS_SELECT


def test_laggy_support_slot_click_does_not_blind_click_team_awakener_slots(tmp_path: Path, monkeypatch):
    # Real user bug: after clicking '助战' (support_slot_btn), network lag keeps Team Prep or loading overlay visible.
    # Engine must NOT blindly click first_filtered_support_1 (which hits party slot 2 on Team Prep -> 选择唤醒体)!
    Image.new("RGB", (40, 20), (100, 120, 140)).save(tmp_path / "ref.png")
    screen = {"mode": "team_prep"}

    def get_matches():
        if screen["mode"] == "team_prep":
            return {"support_slot_btn": _make_match("support_slot_btn", 1150, 350)}
        if screen["mode"] == "loading":
            return {}
        return {"support_refresh_btn": _make_match("support_refresh_btn", 796, 658)}

    cfg = SettingsConfig(click_cooldown_sec=0.0, support_select_mode="first_filtered")
    engine, io, _ = _make_engine(tmp_path, monkeypatch, get_matches, settings=cfg)

    r1 = engine.step()
    assert r1.action == "click:support_slot_btn"
    # Tick 2: still on Team Prep (previous click lagged/missed) -> must retry support_slot_btn, NEVER click row 1!
    r2 = engine.step()
    assert r2.action == "click:support_slot_btn"
    # Tick 3: network loading overlay (empty matches while support_refresh_btn template exists) -> must wait!
    screen["mode"] = "loading"
    r3 = engine.step()
    assert r3.phase == RunPhase.TRANSITION
    assert r3.action == "wait:support_picker_loading"
    assert len(io.actions) == 2
    # Tick 4: support picker actually loaded (support_refresh_btn matched) -> NOW pick row 1!
    screen["mode"] = "picker_ready"
    r4 = engine.step()
    assert r4.action == "click:first_filtered_support_1"
    assert len(io.actions) == 3


def test_missed_support_confirm_click_retries_confirm_instead_of_repicking_row1(tmp_path: Path, monkeypatch):
    stage = {"selected": False}

    def get_matches():
        if stage["selected"]:
            return {
                "support_refresh_btn": _make_match("support_refresh_btn", 796, 658),
                "support_confirm_btn": _make_match("support_confirm_btn", 1100, 658),
            }
        return {"support_refresh_btn": _make_match("support_refresh_btn", 796, 658)}

    cfg = SettingsConfig(click_cooldown_sec=0.0, support_select_mode="first_filtered")
    engine, io, _ = _make_engine(tmp_path, monkeypatch, get_matches, settings=cfg)

    assert engine.step().action == "click:first_filtered_support_1"
    stage["selected"] = True
    assert engine.step().action == "click:support_confirm_btn"
    # First '上场' click missed/lagged; support picker still open with lit '上场' -> retry confirm, don't re-click row 1!
    assert engine.step().action == "click:support_confirm_btn"
    assert io.actions[1:] == [("click", 1100, 658), ("click", 1100, 658)]
