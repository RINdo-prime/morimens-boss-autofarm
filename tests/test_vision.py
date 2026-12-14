from pathlib import Path
import numpy as np
from PIL import Image
from morimens_autofarm.config import NormPoint, NormRect, TemplateSpec
from morimens_autofarm.vision import (
    TemplateLibrary,
    find_all_matches,
    find_template,
    match_template_zncc,
)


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
        name="settlement_1",
        filename="s1.png",
        ref_width=640,
        ref_height=360,
        search_roi=NormRect(0.2, 0.2, 0.6, 0.5),
        threshold=0.9,
        click_point=NormPoint(0.5, 0.9),
    )
    m = find_template(frame, badge, spec)
    assert m is not None
    assert m.score > 0.98
    assert m.bbox == (200, 100, 280, 140)
    assert m.click_xy == (320, 324)


def test_color_check_rejects_greyed_out_button_and_accepts_lit():
    lit = _make_colorful_badge(80, 40)
    gray_val = np.mean(lit, axis=2, keepdims=True)
    greyed = np.repeat((gray_val * 0.65).astype(np.uint8), 3, axis=2)

    frame_disabled = np.full((360, 640, 3), 20, dtype=np.uint8)
    frame_disabled[200:240, 400:480] = greyed
    frame_lit = np.full((360, 640, 3), 20, dtype=np.uint8)
    frame_lit[200:240, 400:480] = lit

    spec = TemplateSpec(
        name="start_battle_btn",
        filename="start.png",
        ref_width=640,
        ref_height=360,
        search_roi=NormRect(0.5, 0.5, 0.9, 0.8),
        threshold=0.80,
        color_check=True,
        max_color_diff=25.0,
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
        name="support_1",
        filename="sup1.png",
        ref_width=2560,
        ref_height=1440,
        search_roi=NormRect(0.3, 0.3, 0.6, 0.6),
        threshold=0.80,
        color_check=True,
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


def test_find_all_matches_returns_multiple_non_overlapping_and_library_caches(tmp_path: Path):
    frame = np.full((360, 640, 3), 15, dtype=np.uint8)
    badge = _make_colorful_badge(60, 30)
    frame[60:90, 80:140] = badge
    frame[180:210, 320:380] = badge
    spec = TemplateSpec(
        name="support_1",
        filename="support_1.png",
        ref_width=640,
        ref_height=360,
        search_roi=NormRect(0.0, 0.0, 1.0, 1.0),
        threshold=0.90,
        color_check=True,
    )
    Image.fromarray(badge).save(tmp_path / "support_1.png")
    lib = TemplateLibrary(tmp_path, {"support_1": spec})
    loaded = lib.load_rgb("support_1")
    assert loaded is not None
    matches = find_all_matches(frame, loaded, spec, max_results=5)
    assert len(matches) == 2


def test_color_check_rejects_dimmed_dark_gothic_button():
    # Realistic dark Morimens button: 65% dark background + muted gold/parchment lettering/border
    lit = np.full((60, 140, 3), 18, dtype=np.uint8)
    lit[4:56, 4:136] = [28, 25, 24]
    lit[16:44, 24:116] = [195, 165, 95]
    lit[22:38, 36:104] = [30, 26, 22]

    # Disabled/greyed button: dimmed + desaturated (same grayscale structure!)
    gray = np.mean(lit, axis=2, keepdims=True)
    greyed = np.repeat((gray * 0.58).astype(np.uint8), 3, axis=2)

    frame_disabled = np.full((360, 640, 3), 14, dtype=np.uint8)
    frame_disabled[240:300, 440:580] = greyed
    frame_lit = np.full((360, 640, 3), 14, dtype=np.uint8)
    frame_lit[240:300, 440:580] = lit

    spec = TemplateSpec(
        name="start_battle_btn",
        filename="start.png",
        ref_width=640,
        ref_height=360,
        search_roi=NormRect(0.6, 0.55, 0.98, 0.95),
        threshold=0.82,
        color_check=True,
    )
    assert find_template(frame_disabled, lit, spec) is None
    m_lit = find_template(frame_lit, lit, spec)
    assert m_lit is not None and m_lit.score > 0.95
