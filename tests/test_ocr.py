from pathlib import Path
import subprocess
import numpy as np
import pytest
from PIL import Image
from morimens_autofarm.config import default_boss_slots


def _has_zh_ocr_pack() -> bool:
    try:
        out = subprocess.check_output(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
                "[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null; "
                "[Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag }",
            ],
            text=True,
            timeout=10,
        )
        return "zh-Hans" in out or "zh-CN" in out
    except Exception:
        return False


_HAS_ZH_OCR = _has_zh_ocr_pack()
from morimens_autofarm.ocr import (
    BossCardState,
    WindowsOcrWorker,
    detect_event_hub_from_text,
    detect_event_hub_title,
    parse_boss_card_texts,
    scan_hub_bosses,
)


def test_parse_boss_card_texts_variants():
    a = parse_boss_card_texts(1, "万千末日归于此", "剩余掉落次数 22/50", "22/50")
    assert a.state == BossCardState.AVAILABLE
    assert a.remaining == 22
    assert a.total == 50

    b = parse_boss_card_texts(2, "过往未来无新事", "剩余掉落次数 0/50", "O/50")
    assert b.state == BossCardState.EXHAUSTED
    assert b.remaining == 0
    assert b.total == 50

    c = parse_boss_card_texts(3, "众生前路皆如旧", "奖励已领完", "")
    assert c.state == BossCardState.EXHAUSTED
    assert c.remaining == 0

    d = parse_boss_card_texts(4, "", "其余首领的击杀目标均达成后解锁", "")
    assert d.state == BossCardState.LOCKED
    assert d.remaining is None

    e = parse_boss_card_texts(1, "", "", "")
    assert e.state == BossCardState.UNKNOWN


def test_parse_boss_card_prefers_nonzero_when_en_ocr_clips_leading_digit():
    # Overnight bug: en-US OCR clipped leading '1' of '10/50' -> '0/50', while zh-Hans-CN read '10 / 50'
    res = parse_boss_card_texts(1, "允我们在此燃尽", "剩余掉落次数 10 / 50", "0/50")
    assert res.state == BossCardState.AVAILABLE
    assert res.remaining == 10
    assert res.total == 50


def test_parse_boss_card_supports_non_50_denominator_and_ocr_typos():
    x = parse_boss_card_texts(1, "测试首领", "", "l2／1OO")
    assert x.state == BossCardState.AVAILABLE
    assert x.remaining == 12
    assert x.total == 100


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
    if _HAS_ZH_OCR:
        assert results[3].state == BossCardState.LOCKED


def test_worker_recovers_from_subprocess_crash():
    worker = WindowsOcrWorker()
    try:
        img = Image.new("RGB", (60, 30), (0, 0, 0))
        _ = worker.recognize(img, "en-US")
        assert worker._proc is not None
        worker._proc.kill()
        worker._proc.wait(timeout=5)
        out = worker.recognize(img, "en-US")
        assert isinstance(out, str)
    finally:
        worker.close()


def test_detect_event_hub_from_text_zhushi_and_qunxing_variants():
    assert detect_event_hub_from_text("诸 世 垂 临") == "zhushi"
    assert detect_event_hub_from_text("諸世垂臨") == "zhushi"
    assert detect_event_hub_from_text("群 星 阖 眼") == "qunxing"
    assert detect_event_hub_from_text("群星闔眼") == "qunxing"
    assert detect_event_hub_from_text("群星合眼") == "qunxing"  # OCR typo on rare char 阖
    assert detect_event_hub_from_text("选择助战") is None
    assert detect_event_hub_from_text("群星", event_mode="zhushi") is None
    assert detect_event_hub_from_text("诸世垂临", event_mode="qunxing") is None
    # Team Prep top-left breadcrumb headers MUST NOT be misclassified as Hub!
    assert detect_event_hub_from_text("诸 世 垂 临 队 伍 4 队 伍 信 息") is None
    assert detect_event_hub_from_text("群 星 阖 眼 队 伍 4 队 伍 信 息") is None
    assert detect_event_hub_from_text("群星阖眼 队伍1") is None
    assert detect_event_hub_from_text("诸世垂临 编队") is None


@pytest.mark.skipif(not _HAS_ZH_OCR, reason="Requires Windows zh-Hans-CN OCR language pack")
def test_detect_event_hub_title_on_real_screenshot():
    img = Image.open(Path("tests/fixtures/hub_16x9.png")).convert("RGB")
    frame = np.asarray(img)
    worker = WindowsOcrWorker()
    try:
        assert detect_event_hub_title(frame, worker) == "zhushi"
        for dbg in (
            Path("logs/debug/20261215_004713_hub_ocr_failed.png"),
            Path("logs/debug/20261215_060020_hub_ocr_failed.png"),
        ):
            if dbg.exists():
                dbg_frame = np.asarray(Image.open(dbg).convert("RGB"))
                assert detect_event_hub_title(dbg_frame, worker) is None
    finally:
        worker.close()
