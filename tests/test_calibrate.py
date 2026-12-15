from pathlib import Path
import numpy as np
from PIL import Image

from morimens_autofarm.calibrate import crop_and_save_template, save_region_roi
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


def test_save_region_roi_updates_support_list_roi():
    frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
    cal = CalibrationConfig(boss_slots=default_boss_slots(), templates={})
    roi = save_region_roi(frame, (512, 288, 2048, 1152), "support_list_roi", cal)
    assert abs(roi.x1 - 0.2) < 1e-4
    assert abs(roi.y1 - 0.2) < 1e-4
    assert abs(roi.x2 - 0.8) < 1e-4
    assert abs(roi.y2 - 0.8) < 1e-4
    assert cal.support_list_roi == roi


def test_cli_arg_parser_flags():
    parser = build_arg_parser()
    args = parser.parse_args(["--dry-run", "--bosses", "2,1,3", "--max-runs", "10", "--event", "qunxing", "--foreground"])
    assert args.dry_run is True
    assert args.bosses == "2,1,3"
    assert args.max_runs == 10
    assert args.event == "qunxing"
    assert args.foreground is True
    assert args.calibrate is False
    assert args.test_hub is False


def test_setup_logging_handles_pythonw_none_stdout(tmp_path: Path, monkeypatch):
    import logging
    import sys
    from main import _setup_logging

    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    log_path = _setup_logging(tmp_path)
    assert all(getattr(h, "stream", None) is not None for h in logging.getLogger().handlers)
    logging.getLogger("test_pythonw").info("hello from pythonw")
    assert log_path.exists()
    assert "hello from pythonw" in log_path.read_text(encoding="utf-8")


def test_launcher_resolve_pythonw_and_start_stop(tmp_path: Path, monkeypatch):
    from morimens_autofarm import launcher

    pyw = launcher.resolve_pythonw()
    assert pyw.exists()
    assert pyw.name.lower() in ("pythonw.exe", "python.exe")

    launched = {}

    class FakeProc:
        pid = 42424
        def poll(self):
            return None

    def fake_popen(cmd, **kwargs):
        launched["cmd"] = cmd
        launched["kwargs"] = kwargs
        return FakeProc()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launcher.time, "sleep", lambda _: None)
    pid_file = tmp_path / "autofarm.pid"
    rc = launcher.start_background(extra_args=["--dry-run"], pid_file=pid_file, workdir=tmp_path)
    assert rc == 0
    assert "--no-countdown" in launched["cmd"]
    assert "--dry-run" in launched["cmd"]
    assert pid_file.read_text(encoding="utf-8").strip() == "42424"

    killed = []
    monkeypatch.setattr(launcher, "_kill_pid_tree", lambda pid: killed.append(pid) or True)
    rc_stop = launcher.stop_background(pid_file=pid_file)
    assert rc_stop == 0
    assert killed == [42424]
    assert not pid_file.exists()
