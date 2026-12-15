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
        support_list_roi=NormRect(0.18, 0.22, 0.82, 0.80),
    )
    save_calibration(c_path, cal)
    loaded_cal = load_calibration(c_path)
    assert loaded_cal.templates["settlement_1"].click_point == NormPoint(0.5, 0.9)
    assert loaded_cal.templates["settlement_1"].color_check is True
    assert loaded_cal.support_list_roi == NormRect(0.18, 0.22, 0.82, 0.80)


def test_load_missing_files_returns_defaults(tmp_path: Path):
    s = load_settings(tmp_path / "missing_settings.json")
    assert s.window_title == "忘卻前夜 Morimens"
    assert s.defeat_action == "pause"
    assert s.support_select_mode == "first_filtered"
    assert s.event_mode == "auto"
    assert s.background_input is True
    c = load_calibration(tmp_path / "missing_cal.json")
    assert len(c.boss_slots) == 4
    assert c.templates == {}
