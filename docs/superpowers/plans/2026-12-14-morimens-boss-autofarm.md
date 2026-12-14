# 《忘却前夜》三周年「诸世垂临」Boss 分身全自动刷取脚本 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Windows desktop UI automation tool (with an interactive template-calibration wizard) that automatically farms all unlocked Boss clones in Steam `忘卻前夜 Morimens`「诸世垂临」until remaining drops reach 0.

**Architecture:** A modular Python 3.14 package (`morimens_autofarm/`) separating Win32 DPI-aware capture/input (`PrintWindow` + `SendInput`), pure-`numpy` color-aware FFT ZNCC template matching, a persistent dual-language Windows native OCR PowerShell worker (`zh-Hans-CN` + `en-US`), a priority-ordered deterministic state machine, and a `tkinter` calibration/testing wizard. Every non-Win32 component is dependency-injected and tested offline against synthetic images and a fixture copy of the user's `诸世垂临` 16:9 screenshot.

**Tech Stack:** Python 3.14, `numpy`, `Pillow`, stdlib `tkinter` / `ctypes` / `subprocess` / `json` / `unittest` / `pytest`, Windows native `Windows.Media.Ocr` (`zh-Hans-CN`, `en-US`), Win32 `PrintWindow` / `SendInput` / `GetAsyncKeyState`.

**Spec:** `docs/superpowers/specs/2026-12-14-morimens-boss-autofarm-design.md`

## Global Constraints

- Platform: Windows 10/11 Steam client, window title default `忘卻前夜 Morimens` (borderless windowed `2560x1440`, 16:9 DPI-aware; must adapt to arbitrary 16:9 client sizes).
- Runtime dependencies: Python 3.14 with **zero** additional heavy pip packages beyond pre-installed `numpy`, `Pillow`, `pytest` and stdlib (`tkinter`, `ctypes`, `subprocess`).
- Pure external UI automation only: no memory reading/writing, no packet tampering, no anti-cheat bypass.
- Foreground safety: never send `SendInput` clicks or wheel scrolls unless `GetForegroundWindow() == hwnd`; support global emergency stop via `F8` (`VK_F8`) and top-left screen corner `(x <= 5, y <= 5)`.
- Zero stamina/ticket handling (mode has no stamina cost); no mid-battle relic popup handling; no automatic daily-first-win roster swapping.
- Pre-battle mandatory support: 4-unit full team auto-replaces same-name unit; duplicate 命轮 confirmation popup must be auto-confirmed; lit「调查」button (`start_battle_btn`) is the color-verified ready indicator; support list scrolls via mouse wheel (`MOUSEEVENTF_WHEEL`); never pick a non-神图 support or click a greyed-out support/button.
- Battle `AUTO`: resets every battle; click `auto_off` once with cooldown and verify `auto_on` (or `auto_off` gone) so `AUTO` is never toggled off accidentally.
- Every run returns to `诸世垂临` where Boss remaining drops are re-verified by OCR before continuing or advancing to the next unlocked Boss.

## Review Focus

1. **Greyed-out vs lit「调查」button & cooldown support portraits** — A disabled button or greyed-out support shares grayscale edges with the active state; color/brightness/saturation verification must reject greyed-out matches (pinned in Task 2).
2. **Foreground window stolen mid-run (Alt-Tab / toast overlay)** — If `忘卻前夜 Morimens` loses foreground focus before an input call, `win32_io` must refuse to send mouse clicks/wheel events instead of clicking another app (pinned in Task 4).
3. **OCR worker crash, non-JSON stdout noise, or hang** — If the persistent PowerShell `Windows.Media.Ocr` subprocess dies or emits stray text, `ocr.py` must recover/restart or return `UNKNOWN` cleanly without hanging the loop (pinned in Task 3).
4. **Boss drop count failing to decrement (e.g., exhausted UI hides counter)** — If the same Boss's parsed count fails to decrease across 3 consecutive runs, the state machine must safe-pause and save a debug screenshot instead of farming endlessly (pinned in Task 5).
5. **Cross-resolution template scaling & click-point separation** — Templates captured at `2560x1440` must match accurately on `1920x1080`, and settlement templates with a custom `click_point` must click the safe blank point rather than the matched banner center (pinned in Task 2 and Task 5).

---

## File Structure

- `morimens_autofarm/__init__.py` — Package version and public exports.
- `morimens_autofarm/config.py` — Typed config dataclasses (`NormRect`, `NormPoint`, `BossSlotConfig`, `TemplateSpec`, `CalibrationConfig`, `SettingsConfig`), JSON persistence, and verified default 16:9 ROIs for the 4 Boss cards.
- `morimens_autofarm/vision.py` — Pure-`numpy` FFT ZNCC template matcher, cross-resolution template scaler, RGB/HSV color-consistency scorer, and multi-match NMS.
- `morimens_autofarm/ocr.py` — Persistent PowerShell dual-engine `Windows.Media.Ocr` worker (`zh-Hans-CN` + `en-US`) and Boss-card status/count parser (`AVAILABLE`, `EXHAUSTED`, `LOCKED`, `UNKNOWN`).
- `morimens_autofarm/win32_io.py` — Win32 DPI awareness, window lookup, `PrintWindow` (with `BitBlt` fallback) client capture, foreground-guarded `SendInput` click/wheel/drag, and `F8`/corner emergency stop monitor.
- `morimens_autofarm/state_machine.py` — Dependency-injected `BossAutoFarmEngine` implementing the full priority state machine, support scroll/refresh retries, `AUTO` anti-toggle guard, non-decrement guard, defeat handling, and dry-run mode.
- `morimens_autofarm/calibrate.py` — Interactive `tkinter` calibration wizard (capture via button/`F9`, box templates, optional custom `click_point`, live recognition & hub OCR tester).
- `main.py` — CLI entry point (`--calibrate`, `--test-hub`, `--dry-run`, `--bosses`, `--max-runs`), rotating file/console logger, debug screenshot dumper, and TOS risk banner.
- `README.md` — Concise Chinese usage & calibration guide.
- `tests/fixtures/hub_16x9.png` — Copy of the user's `诸世垂临` 16:9 screenshot for real-image OCR regression tests.
- `tests/test_config.py`, `tests/test_vision.py`, `tests/test_ocr.py`, `tests/test_win32_io.py`, `tests/test_state_machine.py`, `tests/test_calibrate.py` — Offline unit and integration tests.

---

### Task 1: Project Scaffolding, Fixture Copy & Configuration Layer

**Files:**
- Create: `morimens_autofarm/__init__.py`
- Create: `morimens_autofarm/config.py`
- Create: `tests/fixtures/hub_16x9.png` (anonymized 16:9 event hub screenshot fixture)
- Create: `tests/test_config.py`
- Create: `.gitignore`

**Interfaces:**
- Consumes: none.
- Produces in `morimens_autofarm/config.py`:
  - `NormRect(x1: float, y1: float, x2: float, y2: float)` with `.to_pixels(width: int, height: int) -> tuple[int, int, int, int]` and `.center() -> NormPoint`
  - `NormPoint(x: float, y: float)` with `.to_pixels(width: int, height: int) -> tuple[int, int]`
  - `BossSlotConfig(slot_id: int, card_x: tuple[float, float], title_y: tuple[float, float], status_y: tuple[float, float], count_y: tuple[float, float], click_point: NormPoint)`
  - `TemplateSpec(name: str, filename: str, ref_width: int, ref_height: int, search_roi: NormRect, threshold: float = 0.82, color_check: bool = False, max_color_diff: float = 28.0, click_point: NormPoint | None = None)`
  - `CalibrationConfig(boss_slots: list[BossSlotConfig], templates: dict[str, TemplateSpec], support_list_roi: NormRect = NormRect(0.15, 0.20, 0.85, 0.82))`
  - `SettingsConfig` (window_title=`"忘卻前夜 Morimens"`, poll_interval_sec=`0.8`, auto_click_cooldown_sec=`3.0`, battle_timeout_sec=`600.0`, unknown_timeout_sec=`45.0`, max_support_scrolls=`4`, max_support_refreshes=`3`, wheel_delta=`-360`, scroll_mode=`"wheel"`, boss_order=`[1, 2, 3, 4]`, defeat_action=`"pause"`, max_consecutive_defeats=`2`, max_non_decrement_runs=`3`, focus_retry_sec=`3.0`, auto_focus_window=`True`)
  - `default_boss_slots() -> list[BossSlotConfig]` (using the exact spec 5.2 normalized coordinates)
  - `load_settings(path: Path) -> SettingsConfig`, `save_settings(path: Path, cfg: SettingsConfig) -> None`
  - `load_calibration(path: Path) -> CalibrationConfig`, `save_calibration(path: Path, cfg: CalibrationConfig) -> None`
  - `DEFAULT_TEMPLATE_KEYS: list[dict]` describing the calibration wizard steps (key, label, required, color_check, default_threshold, allow_custom_click)

- [ ] **Step 1: Initialize git repo, `.gitignore`, and copy `hub_16x9.png` fixture**

Initialize git in workspace (`git init`), ignore `logs/`, `__pycache__/`, `.pytest_cache/`, `config/templates/*.png` (keep `config/.gitkeep`), and copy the user's `诸世垂临` screenshot to `tests/fixtures/hub_16x9.png`.

- [ ] **Step 2: Write the failing test in `tests/test_config.py`**

```python
from pathlib import Path
from morimens_autofarm.config import (
    CalibrationConfig,
    NormPoint,
    NormRect,
    SettingsConfig,
    TemplateSpec,
    default_boss_slots,
    load_calibration,
    load_settings,
    save_calibration,
    save_settings,
)

def test_default_boss_slots_match_spec_16x9():
    slots = default_boss_slots()
    assert [s.slot_id for s in slots] == [1, 2, 3, 4]
    assert slots[0].card_x == (0.020, 0.230)
    assert slots[1].card_x == (0.243, 0.453)
    assert slots[2].card_x == (0.467, 0.677)
    assert slots[3].card_x == (0.695, 0.955)
    assert slots[0].count_y == (0.575, 0.635)
    assert slots[0].status_y == (0.520, 0.640)
    assert slots[0].title_y == (0.200, 0.280)
    assert slots[0].click_point == NormPoint(0.125, 0.430)

def test_norm_rect_and_point_pixel_conversion():
    r = NormRect(0.1, 0.2, 0.5, 0.8)
    assert r.to_pixels(2560, 1440) == (256, 288, 1280, 1152)
    assert r.center().to_pixels(2560, 1440) == (768, 720)

def test_settings_and_calibration_roundtrip(tmp_path: Path):
    s_path = tmp_path / "settings.json"
    cfg = SettingsConfig(max_support_scrolls=6, boss_order=[2, 1, 3])
    save_settings(s_path, cfg)
    loaded = load_settings(s_path)
    assert loaded.max_support_scrolls == 6
    assert loaded.boss_order == [2, 1, 3]
    assert loaded.window_title == "忘卻前夜 Morimens"

    c_path = tmp_path / "calibration.json"
    cal = CalibrationConfig(
        boss_slots=default_boss_slots(),
        templates={
            "settlement_1": TemplateSpec(
                name="settlement_1",
                filename="settlement_1.png",
                ref_width=2560,
                ref_height=1440,
                search_roi=NormRect(0.3, 0.1, 0.7, 0.3),
                threshold=0.85,
                color_check=True,
                click_point=NormPoint(0.5, 0.9),
            )
        },
    )
    save_calibration(c_path, cal)
    loaded_cal = load_calibration(c_path)
    assert loaded_cal.templates["settlement_1"].click_point == NormPoint(0.5, 0.9)
    assert loaded_cal.templates["settlement_1"].color_check is True
```

- [ ] **Step 3: Run test to verify it fails**

Run: `pytest tests/test_config.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'morimens_autofarm'`)

- [ ] **Step 4: Implement `morimens_autofarm/__init__.py` and `morimens_autofarm/config.py`**

Implement dataclasses, JSON serialization/deserialization (creating parent directories on save, returning defaults when file does not exist), `default_boss_slots()` with exact spec Section 5.2 coordinates, and `DEFAULT_TEMPLATE_KEYS` covering `hub_anchor`, `boss_enter_btn`, `support_slot_btn`, `support_1..4`, `support_list_roi`, `support_confirm_btn`, `duplicate_wheel_confirm_btn`, `support_refresh_btn`, `start_battle_btn`, `auto_off`, `auto_on`, `settlement_1`, `settlement_2`, `boss_exhausted`, `defeat_indicator`, `defeat_return_btn`.

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_config.py -v`
Expected: PASS (3 passed)

- [ ] **Step 6: Commit**

```bash
git add .gitignore morimens_autofarm/__init__.py morimens_autofarm/config.py tests/test_config.py tests/fixtures/hub_16x9.png
git commit -m "feat: scaffold package, config dataclasses, and hub fixture"
```

---

### Task 2: Pure-NumPy Color-Aware FFT Template Matching (`vision.py`)

**Files:**
- Create: `morimens_autofarm/vision.py`
- Create: `tests/test_vision.py`

**Interfaces:**
- Consumes: `TemplateSpec`, `NormRect`, `NormPoint` from `morimens_autofarm/config.py`.
- Produces in `morimens_autofarm/vision.py`:
  - `MatchResult(name: str, score: float, color_diff: float, bbox: tuple[int, int, int, int], click_xy: tuple[int, int])`
  - `TemplateLibrary(templates_dir: Path, specs: dict[str, TemplateSpec])` with `.load_rgb(name: str) -> np.ndarray | None` and `.get_spec(name: str) -> TemplateSpec | None`
  - `match_template_zncc(haystack_gray: np.ndarray, needle_gray: np.ndarray) -> np.ndarray` (2D float32 score map in `[-1, 1]` using FFT correlation + integral-image local mean/variance with zero-variance protection)
  - `find_template(frame_rgb: np.ndarray, template_rgb: np.ndarray, spec: TemplateSpec) -> MatchResult | None` (crops `spec.search_roi`, rescales `template_rgb` from `(spec.ref_width, spec.ref_height)` to `(frame_w, frame_h)` via Pillow `BICUBIC`, computes ZNCC, enforces `spec.color_check` via mean RGB + HSV saturation/value difference against `spec.max_color_diff`, resolves `click_xy` from `spec.click_point` if set else bbox center)
  - `find_all_matches(frame_rgb: np.ndarray, template_rgb: np.ndarray, spec: TemplateSpec, max_results: int = 5) -> list[MatchResult]` (non-maximum suppression by IoU/center distance, filtered by threshold + `color_check`)

- [ ] **Step 1: Write the failing tests in `tests/test_vision.py`**

Cover exact match, cross-resolution scaling (`2560x1440` → `1920x1080`), greyed-out/desaturated rejection (`color_check=True`, Review Focus #1), custom `click_point` separation (Review Focus #5), and zero-variance solid background safety:

```python
import numpy as np
from PIL import Image
from morimens_autofarm.config import NormPoint, NormRect, TemplateSpec
from morimens_autofarm.vision import find_all_matches, find_template, match_template_zncc

def _make_colorful_badge(w: int = 80, h: int = 40) -> np.ndarray:
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[:, :, 0] = np.linspace(180, 255, w, dtype=np.uint8)[None, :]
    arr[:, :, 1] = np.linspace(120, 210, h, dtype=np.uint8)[:, None]
    arr[:, :, 2] = 30
    arr[10:30, 15:65] = [255, 220, 40]
    arr[15:25, 25:55] = [40, 20, 10]
    return arr

def test_find_template_exact_and_custom_click_point():
    frame = np.full((360, 640, 3), 25, dtype=np.uint8)
    badge = _make_colorful_badge(80, 40)
    frame[100:140, 200:280] = badge
    spec = TemplateSpec(
        name="settlement_1", filename="s1.png", ref_width=640, ref_height=360,
        search_roi=NormRect(0.2, 0.2, 0.6, 0.5), threshold=0.9,
        click_point=NormPoint(0.5, 0.9),
    )
    m = find_template(frame, badge, spec)
    assert m is not None
    assert m.score > 0.98
    assert m.bbox == (200, 100, 280, 140)
    assert m.click_xy == (320, 324)  # custom blank click point, NOT badge center (240, 120)

def test_color_check_rejects_greyed_out_button_and_accepts_lit():
    lit = _make_colorful_badge(80, 40)
    gray_val = np.mean(lit, axis=2, keepdims=True).astype(np.uint8)
    greyed = np.repeat((gray_val * 0.65).astype(np.uint8), 3, axis=2)

    frame_disabled = np.full((360, 640, 3), 20, dtype=np.uint8)
    frame_disabled[200:240, 400:480] = greyed
    frame_lit = np.full((360, 640, 3), 20, dtype=np.uint8)
    frame_lit[200:240, 400:480] = lit

    spec = TemplateSpec(
        name="start_battle_btn", filename="start.png", ref_width=640, ref_height=360,
        search_roi=NormRect(0.5, 0.5, 0.9, 0.8), threshold=0.80,
        color_check=True, max_color_diff=25.0,
    )
    assert find_template(frame_disabled, lit, spec) is None
    m_lit = find_template(frame_lit, lit, spec)
    assert m_lit is not None and m_lit.score > 0.95

def test_cross_resolution_2560x1440_to_1920x1080():
    base = np.full((1440, 2560, 3), 18, dtype=np.uint8)
    badge = _make_colorful_badge(160, 80)
    base[600:680, 1000:1160] = badge
    resized = np.asarray(Image.fromarray(base).resize((1920, 1080), Image.Resampling.BICUBIC))
    spec = TemplateSpec(
        name="support_1", filename="sup1.png", ref_width=2560, ref_height=1440,
        search_roi=NormRect(0.3, 0.3, 0.6, 0.6), threshold=0.80, color_check=True,
    )
    m = find_template(resized, badge, spec)
    assert m is not None
    assert abs(m.click_xy[0] - 810) <= 3
    assert abs(m.click_xy[1] - 480) <= 3

def test_zero_variance_frame_does_not_nan():
    flat = np.full((120, 160), 50.0, dtype=np.float32)
    tpl = np.linspace(0, 255, 20 * 20, dtype=np.float32).reshape(20, 20)
    scores = match_template_zncc(flat, tpl)
    assert np.all(np.isfinite(scores))
    assert float(scores.max()) < 0.1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_vision.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `morimens_autofarm/vision.py`**

Implement Lewis FFT-based ZNCC (`np.fft.rfft2` / `irfft2` with integral-image local sum and local sum-of-squares, clamping denominator `< 1e-6` to score `0.0`), Pillow bicubic scaling when `(frame_w, frame_h) != (ref_w, ref_h)`, color difference check combining mean abs RGB channel diff and saturation diff (rejecting greyed-out/dimmed UI), and `find_all_matches` with greedy NMS.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_vision.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add morimens_autofarm/vision.py tests/test_vision.py
git commit -m "feat: add pure-numpy color-aware FFT template matcher"
```

---

### Task 3: Persistent Dual-Engine Windows Native OCR & Boss Card Parser (`ocr.py`)

**Files:**
- Create: `morimens_autofarm/ocr.py`
- Create: `tests/test_ocr.py`

**Interfaces:**
- Consumes: `BossSlotConfig`, `default_boss_slots` from `morimens_autofarm/config.py`.
- Produces in `morimens_autofarm/ocr.py`:
  - `BossCardState(Enum)`: `AVAILABLE`, `EXHAUSTED`, `LOCKED`, `UNKNOWN`
  - `BossCardInfo(slot_id: int, title: str, state: BossCardState, remaining: int | None, total: int | None, raw_status: str, raw_count: str)`
  - `OCRBackend(Protocol)` with `.recognize(image: Image.Image, lang: str) -> str` and `.close() -> None`
  - `WindowsOcrWorker` implementing `OCRBackend`: keeps one persistent PowerShell process with `Windows.Media.Ocr` engines (`zh-Hans-CN`, `en-US`) communicating over UTF-8 JSON lines via temp PNG files; automatically restarts once on broken pipe / timeout / non-JSON noise and returns `""` cleanly if recovery fails.
  - `parse_boss_card_texts(slot_id: int, title_text: str, status_text: str, count_text: str) -> BossCardInfo` (checks locked keywords `解锁`/`达成后`, exhausted keywords `已领完`/`已满`/`无剩余`/`已达成上限`, generic fraction regex `(\d+)\s*/\s*(\d+)` with `O/o->0`, `I/l/|->1`, fullwidth slash normalization)
  - `scan_hub_bosses(frame_rgb: np.ndarray, slots: list[BossSlotConfig], ocr: OCRBackend) -> list[BossCardInfo]` (crops `title_y` & `status_y` for `zh-Hans-CN`, crops `count_y` with 2× bicubic upscale for `en-US`)

- [ ] **Step 1: Write the failing tests in `tests/test_ocr.py`**

Include pure parser tests, worker crash/noise recovery test (Review Focus #3), AND real-image integration test against `tests/fixtures/hub_16x9.png`:

```python
from pathlib import Path
import numpy as np
from PIL import Image
from morimens_autofarm.config import default_boss_slots
from morimens_autofarm.ocr import (
    BossCardState,
    WindowsOcrWorker,
    parse_boss_card_texts,
    scan_hub_bosses,
)

def test_parse_boss_card_texts_variants():
    a = parse_boss_card_texts(1, "万千末日归于此", "剩余掉落次数 22/50", "22/50")
    assert a.state == BossCardState.AVAILABLE and a.remaining == 22 and a.total == 50

    b = parse_boss_card_texts(2, "过往未来无新事", "剩余掉落次数 0/50", "O/50")
    assert b.state == BossCardState.EXHAUSTED and b.remaining == 0 and b.total == 50

    c = parse_boss_card_texts(3, "众生前路皆如旧", "奖励已领完", "")
    assert c.state == BossCardState.EXHAUSTED and c.remaining == 0

    d = parse_boss_card_texts(4, "", "其余首领的击杀目标均达成后解锁", "")
    assert d.state == BossCardState.LOCKED and d.remaining is None

    e = parse_boss_card_texts(1, "", "", "")
    assert e.state == BossCardState.UNKNOWN

def test_scan_hub_bosses_on_real_screenshot():
    img = Image.open(Path("tests/fixtures/hub_16x9.png")).convert("RGB")
    frame = np.asarray(img)
    worker = WindowsOcrWorker()
    try:
        results = scan_hub_bosses(frame, default_boss_slots(), worker)
    finally:
        worker.close()
    assert len(results) == 4
    assert results[0].state == BossCardState.AVAILABLE and results[0].remaining == 22 and results[0].total == 50
    assert results[1].state == BossCardState.AVAILABLE and results[1].remaining == 50 and results[1].total == 50
    assert results[2].state == BossCardState.AVAILABLE and results[2].remaining == 50 and results[2].total == 50
    assert results[3].state == BossCardState.LOCKED

def test_worker_recovers_from_subprocess_crash():
    worker = WindowsOcrWorker()
    try:
        # Force start then terminate underlying process to simulate crash
        img = Image.new("RGB", (60, 30), (0, 0, 0))
        _ = worker.recognize(img, "en-US")
        assert worker._proc is not None
        worker._proc.kill()
        worker._proc.wait(timeout=5)
        # Next call must transparently restart and return a str without raising
        out = worker.recognize(img, "en-US")
        assert isinstance(out, str)
    finally:
        worker.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_ocr.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `morimens_autofarm/ocr.py`**

Implement `WindowsOcrWorker` with a persistent UTF-8 PowerShell script that initializes `zh-Hans-CN` and `en-US` `OcrEngine` instances once, loops on `[Console]::In.ReadLine()`, decodes temp PNG via `SoftwareBitmap`, and writes `{"ok": true, "text": "..."}` JSON lines; ignore non-JSON stdout noise lines up to a cap, handle read timeout / dead process by restarting once, and clean up temp files in `finally`. Implement `parse_boss_card_texts` and `scan_hub_bosses`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_ocr.py -v`
Expected: PASS (3 passed, including real `22/50`, `50/50`, `50/50`, `LOCKED` on `hub_16x9.png`)

- [ ] **Step 5: Commit**

```bash
git add morimens_autofarm/ocr.py tests/test_ocr.py
git commit -m "feat: add persistent dual-language Windows native OCR and hub boss parser"
```

---

### Task 4: Win32 DPI-Aware Capture, Foreground-Safe Input & Emergency Stop (`win32_io.py`)

**Files:**
- Create: `morimens_autofarm/win32_io.py`
- Create: `tests/test_win32_io.py`

**Interfaces:**
- Consumes: none.
- Produces in `morimens_autofarm/win32_io.py`:
  - `WindowGeometry(hwnd: int, left: int, top: int, width: int, height: int)`
  - `EmergencyStopError(RuntimeError)`
  - `GameIO(Protocol)` with:
    - `find_window() -> WindowGeometry | None`
    - `capture_client() -> np.ndarray` (H×W×3 RGB uint8)
    - `is_foreground() -> bool`
    - `focus_window() -> bool`
    - `click_client(x: int, y: int, jitter: int = 3) -> bool` (returns `False` without sending input if not foreground!)
    - `wheel_client(x: int, y: int, delta: int) -> bool` (returns `False` without sending input if not foreground!)
    - `drag_client(x1: int, y1: int, x2: int, y2: int, duration: float = 0.25) -> bool`
    - `check_emergency_stop() -> bool` (True if `F8` pressed or cursor in top-left `<= 5, <= 5`)
  - `Win32GameIO(window_title: str = "忘卻前夜 Morimens", corner_failsafe: bool = True, use_print_window: bool = True)` implementing `GameIO`

- [ ] **Step 1: Write the failing tests in `tests/test_win32_io.py`**

Test foreground guard blocking clicks/wheel when another window is focused (Review Focus #2), emergency stop detection via injected key/cursor probes, and coordinate mapping (`client_to_screen` + jitter bounds):

```python
import pytest
from morimens_autofarm.win32_io import EmergencyStopError, Win32GameIO, WindowGeometry

def test_click_and_wheel_refuse_input_when_not_foreground(monkeypatch):
    io = Win32GameIO("FakeGame", corner_failsafe=False)
    sent = []
    monkeypatch.setattr(io, "find_window", lambda: WindowGeometry(123, 100, 50, 1280, 720))
    monkeypatch.setattr(io, "is_foreground", lambda: False)
    monkeypatch.setattr(io, "check_emergency_stop", lambda: False)
    monkeypatch.setattr(io, "_send_mouse_click_screen", lambda sx, sy: sent.append(("click", sx, sy)))
    monkeypatch.setattr(io, "_send_mouse_wheel_screen", lambda sx, sy, d: sent.append(("wheel", sx, sy, d)))

    assert io.click_client(200, 300) is False
    assert io.wheel_client(200, 300, -360) is False
    assert sent == []

def test_click_maps_client_to_screen_with_jitter_when_foreground(monkeypatch):
    io = Win32GameIO("FakeGame", corner_failsafe=False)
    sent = []
    monkeypatch.setattr(io, "find_window", lambda: WindowGeometry(123, 100, 50, 1280, 720))
    monkeypatch.setattr(io, "is_foreground", lambda: True)
    monkeypatch.setattr(io, "check_emergency_stop", lambda: False)
    monkeypatch.setattr(io, "_send_mouse_click_screen", lambda sx, sy: sent.append((sx, sy)))

    assert io.click_client(200, 300, jitter=4) is True
    assert len(sent) == 1
    assert 296 <= sent[0][0] <= 304
    assert 346 <= sent[0][1] <= 354

def test_emergency_stop_raises_before_sending_input(monkeypatch):
    io = Win32GameIO("FakeGame", corner_failsafe=True)
    monkeypatch.setattr(io, "check_emergency_stop", lambda: True)
    with pytest.raises(EmergencyStopError):
        io.click_client(100, 100)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_win32_io.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `morimens_autofarm/win32_io.py`**

Implement DPI awareness init, `FindWindowW` + `GetClientRect` + `ClientToScreen`, `PrintWindow(hwnd, dc, PW_RENDERFULLCONTENT=2)` with fallback to screen DC `BitBlt` returning RGB uint8 array, `SendInput` (`MOUSEINPUT` with `MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK`, `LEFTDOWN/LEFTUP` with 40–90ms randomized hold, `MOUSEEVENTF_WHEEL`), `GetForegroundWindow() == hwnd` guard, and `GetAsyncKeyState(0x77)` (`VK_F8`) + `GetCursorPos` top-left corner failsafe.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_win32_io.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add morimens_autofarm/win32_io.py tests/test_win32_io.py
git commit -m "feat: add Win32 DPI-aware PrintWindow capture and foreground-safe SendInput layer"
```

---

### Task 5: Priority State Machine Engine (`state_machine.py`)

**Files:**
- Create: `morimens_autofarm/state_machine.py`
- Create: `tests/test_state_machine.py`

**Interfaces:**
- Consumes: `CalibrationConfig`, `SettingsConfig` (`config.py`), `TemplateLibrary`, `MatchResult`, `find_template`, `find_all_matches` (`vision.py`), `BossCardInfo`, `BossCardState`, `OCRBackend`, `scan_hub_bosses` (`ocr.py`), `GameIO`, `EmergencyStopError` (`win32_io.py`).
- Produces in `morimens_autofarm/state_machine.py`:
  - `RunPhase(Enum)`: `IDLE`, `HUB_BOSS_SELECT`, `PRE_BATTLE_PREP`, `IN_BATTLE`, `SETTLEMENT`, `DEFEAT`, `TRANSITION`, `FINISHED`, `PAUSED_ERROR`
  - `StepReport(phase: RunPhase, action: str, detail: str, matched: dict[str, float])`
  - `RunStats(runs_completed: int, defeats: int, active_boss_slot: int | None, last_boss_remaining: dict[int, int], non_decrement_streak: int)`
  - `BossAutoFarmEngine(io: GameIO, ocr: OCRBackend, settings: SettingsConfig, calibration: CalibrationConfig, templates: TemplateLibrary, dry_run: bool = False, max_runs: int | None = None, debug_dir: Path | None = None, clock: Callable[[], float] = time.monotonic)`
    - `.step() -> StepReport` (executes one frame evaluation & action)
    - `.run(stop_event: threading.Event | None = None) -> RunStats` (loop calling `.step()` until `FINISHED`, `PAUSED_ERROR`, `max_runs`, or emergency stop)
    - `.inspect_frame(frame_rgb: np.ndarray) -> tuple[RunPhase, dict[str, MatchResult], list[BossCardInfo]]` (reused by calibration wizard's live test & `--test-hub`!)

- [ ] **Step 1: Write the failing tests in `tests/test_state_machine.py`**

Exercise all critical state transitions and Review Focus items (#4 non-decrement guard, #5 custom click_point, plus duplicate 命轮 priority > lit 调查 > support hire/scroll/refresh, `AUTO` anti-double-toggle cooldown, defeat safe pause vs dedicated return button, dry-run zero-click guarantee, and finish-when-all-0):

```python
import numpy as np
from morimens_autofarm.config import CalibrationConfig, NormPoint, NormRect, SettingsConfig, TemplateSpec, default_boss_slots
from morimens_autofarm.ocr import BossCardInfo, BossCardState
from morimens_autofarm.state_machine import BossAutoFarmEngine, RunPhase
from morimens_autofarm.vision import MatchResult

def test_prep_priority_duplicate_wheel_beats_start_and_support():
    # When both duplicate_wheel_confirm_btn and start_battle_btn match, confirm popup wins.
    ...
    assert report.phase == RunPhase.PRE_BATTLE_PREP
    assert report.action == "click:duplicate_wheel_confirm_btn"

def test_prep_priority_lit_start_battle_beats_support_slot():
    # Even if support_slot_btn remains visible after hiring, lit start_battle_btn wins.
    ...
    assert report.action == "click:start_battle_btn"

def test_support_scroll_then_refresh_then_safe_pause():
    # With max_support_scrolls=2, max_support_refreshes=1: scrolls twice, refreshes once,
    # scrolls twice more, then pauses safely (PAUSED_ERROR) without clicking any wrong support.
    ...
    assert actions == ["wheel", "wheel", "click:support_refresh_btn", "wheel", "wheel", "pause"]
    assert final_report.phase == RunPhase.PAUSED_ERROR

def test_auto_off_clicks_once_and_respects_cooldown():
    # Clicking auto_off enters cooldown so next tick still showing auto_off does not double-click.
    ...
    assert len(clicks) == 1

def test_hub_selects_first_available_advances_and_finishes():
    # Boss 1 (0/50), Boss 2 (5/50), Boss 3 (50/50), Boss 4 (LOCKED) -> clicks Boss 2.
    # When all unlocked are 0/50 -> phase == RunPhase.FINISHED.
    ...

def test_non_decrement_guard_pauses_after_3_stuck_runs():
    # Simulate returning to hub 3 times after starting Boss 1 with remaining stuck at 22 -> PAUSED_ERROR.
    ...
    assert report.phase == RunPhase.PAUSED_ERROR

def test_settlement_clicks_custom_click_point_and_dry_run_never_clicks():
    # Custom click_point on settlement_1 is clicked instead of matched bbox center;
    # in dry_run=True mode, clicks list stays empty.
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_state_machine.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `morimens_autofarm/state_machine.py`**

Implement `BossAutoFarmEngine` with exact spec Section 5.1 state priority:
1. Emergency stop check first.
2. `defeat_indicator` → default `PAUSED_ERROR` + save debug screenshot; if `settings.defeat_action == "retry"` and defeats <= `max_consecutive_defeats` and `defeat_return_btn` matched, click `defeat_return_btn`.
3. `duplicate_wheel_confirm_btn` → click confirm.
4. `start_battle_btn` (lit, color-checked) → click to enter battle, reset support scroll/refresh counters, mark battle start.
5. `support_confirm_btn` → click.
6. Support portraits `support_*` (ordered by name) inside `support_list_roi` (if calibrated): on match click portrait; if in support picker (detected via `support_refresh_btn` or `support_list_roi` after clicking `support_slot_btn`) and none matched, wheel-scroll down up to `max_support_scrolls`, then click `support_refresh_btn` up to `max_support_refreshes`, else `PAUSED_ERROR` (never click random support!).
7. `boss_enter_btn` / `support_slot_btn` → click to open support selection.
8. `auto_on` → stay in `IN_BATTLE` (check `battle_timeout_sec`); `auto_off` → click once if outside `auto_click_cooldown_sec`.
9. `settlement_*` → click matched template's `click_xy` (respecting custom `click_point`).
10. `hub_anchor` → run `scan_hub_bosses` (retry up to 3 frames if all `UNKNOWN`), update `non_decrement_streak` when returning from a battle on the same Boss, pause on `>= max_non_decrement_runs`, finish (`FINISHED`) if all unlocked bosses are `EXHAUSTED`, else click first `AVAILABLE` boss in `settings.boss_order`.
11. Unknown frame → `TRANSITION`; if elapsed > `unknown_timeout_sec`, save debug screenshot and `PAUSED_ERROR`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_state_machine.py -v`
Expected: PASS (all state machine tests passed)

- [ ] **Step 5: Commit**

```bash
git add morimens_autofarm/state_machine.py tests/test_state_machine.py
git commit -m "feat: implement priority boss auto-farm state machine and safety guards"
```

---

### Task 6: Interactive `tkinter` Calibration Wizard & CLI Entry Point (`calibrate.py`, `main.py`, `README.md`)

**Files:**
- Create: `morimens_autofarm/calibrate.py`
- Create: `main.py`
- Create: `README.md`
- Create: `tests/test_calibrate.py`

**Interfaces:**
- Consumes: `config.py`, `vision.py`, `ocr.py`, `win32_io.py`, `state_machine.py`.
- Produces in `morimens_autofarm/calibrate.py`:
  - `crop_and_save_template(frame_rgb: np.ndarray, pixel_bbox: tuple[int, int, int, int], spec_name: str, templates_dir: Path, calibration: CalibrationConfig, color_check: bool = False, threshold: float = 0.82, pad_ratio: float = 0.08, custom_click_point: NormPoint | None = None) -> TemplateSpec` (pure logic helper testable without opening a GUI!)
  - `save_region_roi(frame_rgb: np.ndarray, pixel_bbox: tuple[int, int, int, int], region_name: str, calibration: CalibrationConfig) -> NormRect` (stores `support_list_roi` without saving a PNG template)
  - `run_calibration_wizard(config_dir: Path, io: GameIO, ocr: OCRBackend) -> None` (`tkinter` GUI: step list for all required/optional templates including `support_1..4`, `support_list_roi`, `duplicate_wheel_confirm_btn`, `start_battle_btn`, `auto_off/on`, `settlement_*`, `defeat_*`; button + `F9` capture via `PrintWindow`; scaled canvas drag-to-box crop; optional mode to click a separate safe `click_point`; "Live Recognition Test" button calling `BossAutoFarmEngine.inspect_frame` and showing state, match scores & 4-boss OCR results).
- Produces in `main.py`:
  - `build_arg_parser() -> argparse.ArgumentParser` supporting `--calibrate`, `--test-hub`, `--dry-run`, `--bosses`, `--max-runs`, `--config-dir`
  - `main(argv: list[str] | None = None) -> int`

- [ ] **Step 1: Write the failing tests in `tests/test_calibrate.py`**

Test `crop_and_save_template` (template PNG creation, padded `search_roi` clamping to `[0, 1]`, custom `click_point` storage, `support_list_roi` full-area handling) and `main.py` CLI parsing + `--test-hub` offline flow:

```python
from pathlib import Path
import numpy as np
from PIL import Image
from morimens_autofarm.calibrate import crop_and_save_template
from morimens_autofarm.config import CalibrationConfig, NormPoint, default_boss_slots
from main import build_arg_parser

def test_crop_and_save_template_creates_png_and_padded_roi(tmp_path: Path):
    frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
    frame[500:580, 1000:1200] = [200, 180, 50]
    cal = CalibrationConfig(boss_slots=default_boss_slots(), templates={})
    spec = crop_and_save_template(
        frame_rgb=frame,
        pixel_bbox=(1000, 500, 1200, 580),
        spec_name="start_battle_btn",
        templates_dir=tmp_path,
        calibration=cal,
        color_check=True,
        threshold=0.84,
        custom_click_point=NormPoint(0.5, 0.9),
    )
    saved = tmp_path / "start_battle_btn.png"
    assert saved.exists()
    assert Image.open(saved).size == (200, 80)
    assert spec.ref_width == 2560 and spec.ref_height == 1440
    assert spec.color_check is True
    assert spec.click_point == NormPoint(0.5, 0.9)
    assert 0.0 <= spec.search_roi.x1 < (1000 / 2560)
    assert (1200 / 2560) < spec.search_roi.x2 <= 1.0
    assert "start_battle_btn" in cal.templates

def test_cli_arg_parser_flags():
    parser = build_arg_parser()
    args = parser.parse_args(["--dry-run", "--bosses", "2,1,3", "--max-runs", "10"])
    assert args.dry_run is True
    assert args.bosses == "2,1,3"
    assert args.max_runs == 10
    assert args.calibrate is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_calibrate.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `morimens_autofarm/calibrate.py`, `main.py`, and `README.md`**

Implement `crop_and_save_template` and `run_calibration_wizard` in `calibrate.py` (with dynamic canvas downscaling so `2560x1440` fits comfortably inside a `1280x720` preview canvas, accurate canvas→game pixel coordinate conversion, right-click or toggle to set custom `click_point`, and live recognition/OCR test panel). Implement `main.py` CLI (`--calibrate`, `--test-hub`, `--dry-run`, `--bosses`, `--max-runs`, `--config-dir`), file+console logging, debug screenshot capture on error, and explicit TOS/risk disclaimer. Write a clear Chinese `README.md`.

- [ ] **Step 4: Run full test suite & verify live `--test-hub` smoke check**

Run: `pytest -v`
Expected: ALL tests PASS (config, vision, ocr including real `hub_16x9.png`, win32_io, state_machine, calibrate).
Also run: `python main.py --help`
Expected: Exit code 0 showing all CLI flags cleanly.

- [ ] **Step 5: Commit**

```bash
git add morimens_autofarm/calibrate.py main.py README.md tests/test_calibrate.py
git commit -m "feat: add interactive tkinter calibration wizard, CLI entry point, and README"
```
