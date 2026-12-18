from __future__ import annotations

import base64
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

import numpy as np
from PIL import Image

from morimens_autofarm.config import BossSlotConfig


class BossCardState(str, Enum):
    AVAILABLE = "available"
    EXHAUSTED = "exhausted"
    LOCKED = "locked"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class BossCardInfo:
    slot_id: int
    title: str
    state: BossCardState
    remaining: int | None
    total: int | None
    raw_status: str
    raw_count: str


class OCRBackend(Protocol):
    def recognize(self, image: Image.Image, lang: str = "zh-Hans-CN") -> str: ...
    def close(self) -> None: ...


_PS_WORKER_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$engines = @{}
function Get-OcrEngine([string]$langTag) {
    if ($engines.ContainsKey($langTag)) {
        return $engines[$langTag]
    }
    $lang = [Windows.Globalization.Language]::new($langTag)
    $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    if ($null -eq $eng) {
        $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    }
    $engines[$langTag] = $eng
    return $eng
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $line = $line.Trim()
    if ($line -eq '') { continue }
    try {
        $req = $line | ConvertFrom-Json
        $imgPath = [string]$req.path
        $langTag = if ($req.lang) { [string]$req.lang } else { 'zh-Hans-CN' }
        $eng = Get-OcrEngine $langTag
        if ($null -eq $eng) {
            $resp = @{ ok = $false; error = 'no_ocr_engine'; text = '' } | ConvertTo-Json -Compress
            [Console]::Out.WriteLine($resp)
            continue
        }
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {
            $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $res = Await ($eng.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $resp = @{ ok = $true; text = [string]$res.Text } | ConvertTo-Json -Compress
            [Console]::Out.WriteLine($resp)
        } finally {
            $stream.Dispose()
        }
    } catch {
        $resp = @{ ok = $false; error = $_.Exception.Message; text = '' } | ConvertTo-Json -Compress
        [Console]::Out.WriteLine($resp)
    }
}
"""


class WindowsOcrWorker:
    """Persistent dual-engine Windows.Media.Ocr worker over PowerShell stdio."""

    def __init__(self, timeout_sec: float = 15.0) -> None:
        self._timeout_sec = timeout_sec
        self._proc: subprocess.Popen[bytes] | None = None
        self._out_queue: queue.Queue[bytes | None] = queue.Queue()
        self._reader_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="morimens_ocr_"))

    def _start(self) -> None:
        self._stop_proc()
        encoded = base64.b64encode(_PS_WORKER_SCRIPT.encode("utf-16-le")).decode("ascii")
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._out_queue = queue.Queue()
        self._proc = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
        proc = self._proc
        q = self._out_queue

        def _reader() -> None:
            assert proc.stdout is not None
            try:
                for raw_line in proc.stdout:
                    q.put(raw_line)
            finally:
                q.put(None)

        self._reader_thread = threading.Thread(target=_reader, daemon=True)
        self._reader_thread.start()

    def _stop_proc(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except OSError:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def _send_and_read(self, img_path: Path, lang: str) -> str | None:
        if self._proc is None or self._proc.poll() is not None or self._proc.stdin is None:
            self._start()
        assert self._proc is not None and self._proc.stdin is not None
        payload = json.dumps({"path": str(img_path), "lang": lang}, ensure_ascii=False) + "\n"
        try:
            self._proc.stdin.write(payload.encode("utf-8"))
            self._proc.stdin.flush()
        except OSError:
            return None

        # Read until a valid JSON response arrives (ignoring stray noise lines)
        for _ in range(10):
            try:
                raw = self._out_queue.get(timeout=self._timeout_sec)
            except queue.Empty:
                return None
            if raw is None:
                return None
            text_line = raw.decode("utf-8", errors="replace").strip()
            if not text_line or not text_line.startswith("{"):
                continue
            try:
                data = json.loads(text_line)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and "text" in data:
                return str(data.get("text", ""))
        return None

    def recognize(self, image: Image.Image, lang: str = "zh-Hans-CN") -> str:
        with self._lock:
            fd, tmp_name = tempfile.mkstemp(suffix=".png", dir=self._tmp_dir)
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                image.save(tmp_path, format="PNG")
                result = self._send_and_read(tmp_path, lang)
                if result is None:
                    # Auto-restart once on worker crash / timeout
                    self._start()
                    result = self._send_and_read(tmp_path, lang)
                return result if result is not None else ""
            finally:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def close(self) -> None:
        with self._lock:
            self._stop_proc()
            try:
                for p in self._tmp_dir.glob("*"):
                    p.unlink(missing_ok=True)
                self._tmp_dir.rmdir()
            except OSError:
                pass


_LOCKED_KEYWORDS = ("解锁", "解鎖", "達成後", "达成后", "未解锁", "未開放", "未开放")
_EXHAUSTED_KEYWORDS = ("已领完", "已領完", "已满", "已滿", "无剩余", "無剩餘", "已达成上限", "已達成上限")
_NON_HUB_HEADER_KEYWORDS = ("队伍", "隊伍", "编队", "編隊", "信息", "資訊", "唤醒体", "喚醒體", "助战", "助戰")
_FRACTION_RE = re.compile(r"(\d+)\s*/\s*(\d+)")

EVENT_DISPLAY_NAMES = {
    "zhushi": "诸世垂临",
    "qunxing": "群星阖眼",
}


def detect_event_hub_from_text(header_text: str, event_mode: str = "auto") -> str | None:
    """Detect whether the top-left header belongs to 诸世垂临 (zhushi) or 群星阖眼 (qunxing)."""
    compact = re.sub(r"\s+", "", header_text).strip()
    if not compact:
        return None
    if any(kw in compact for kw in _NON_HUB_HEADER_KEYWORDS):
        return None

    is_zhushi = any(kw in compact for kw in ("诸世垂临", "諸世垂臨", "诸世垂", "世垂临", "諸世垂", "世垂臨"))
    is_qunxing = any(kw in compact for kw in ("群星阖眼", "群星闔眼", "群星合眼", "群星阁眼", "群星闭眼")) or (
        "群星" in compact and any(ch in compact for ch in ("眼", "阖", "闔", "合"))
    )

    if event_mode in ("auto", "zhushi") and is_zhushi:
        return "zhushi"
    if event_mode in ("auto", "qunxing") and is_qunxing:
        return "qunxing"
    return None


def detect_event_hub_title(
    frame_rgb: np.ndarray,
    ocr: OCRBackend,
    event_mode: str = "auto",
) -> str | None:
    """Crop top-left event title band and detect 诸世垂临 / 群星阖眼 via zh-Hans-CN OCR."""
    frame_h, frame_w = frame_rgb.shape[:2]
    # Primary tight band avoids top-left FPS/CPU overlays while spanning wide enough (0.36)
    # to include Team Prep breadcrumb text ('队伍4 队伍信息') so Team Prep is never misclassified as Hub.
    for y1_r, y2_r in ((0.030, 0.135), (0.0, 0.15)):
        crop = Image.fromarray(frame_rgb).crop((0, int(frame_h * y1_r), int(frame_w * 0.36), int(frame_h * y2_r)))
        text = ocr.recognize(crop, lang="zh-Hans-CN")
        compact = re.sub(r"\s+", "", text).strip()
        if any(kw in compact for kw in _NON_HUB_HEADER_KEYWORDS):
            return None
        found = detect_event_hub_from_text(text, event_mode=event_mode)
        if found is not None:
            return found
    return None


def detect_blocking_notice(frame_rgb: np.ndarray, ocr: OCRBackend) -> str | None:
    """Read the white text of known network and update notices, never a generic OK button."""
    h, w = frame_rgb.shape[:2]

    def read_band(left: float, top: float, right: float, bottom: float) -> str:
        crop = frame_rgb[round(top * h):round(bottom * h), round(left * w):round(right * w)]
        if not crop.size:
            return ""
        # Remove dim party cards and level labels underneath the translucent overlay.
        band = Image.fromarray(crop).convert("L").point(lambda x: 255 if x > 165 else 0)
        return "".join(ocr.recognize(band, lang="zh-Hans-CN").split())

    body = read_band(0.21, 0.40, 0.79, 0.56)
    if "失去同步" in body and any(s in body for s in ("返回登录", "返回登入", "返回登錄")):
        return "sync_lost"
    if any(s in body for s in ("游戏版本", "遊戲版本")) and any(s in body for s in ("资源更新", "資源更新")):
        return "update_required"
    status = read_band(0.40, 0.575, 0.60, 0.65)
    if any(s in status for s in ("网络通信中", "網絡通信中", "網路通訊中", "網路通信中")):
        return "network_loading"
    return None


def _normalize_numeric_text(text: str) -> str:
    cleaned = text.strip()
    trans = str.maketrans(
        {
            "／": "/",
            "\\": "/",
            "O": "0",
            "o": "0",
            "D": "0",
            "I": "1",
            "l": "1",
            "|": "1",
            "S": "5",
        }
    )
    return cleaned.translate(trans)


def parse_boss_card_texts(
    slot_id: int,
    title_text: str,
    status_text: str,
    count_text: str,
) -> BossCardInfo:
    title = re.sub(r"\s+", "", title_text).strip()
    status_compact = re.sub(r"\s+", "", status_text).strip()

    if any(kw in status_compact for kw in _LOCKED_KEYWORDS):
        return BossCardInfo(
            slot_id=slot_id,
            title=title,
            state=BossCardState.LOCKED,
            remaining=None,
            total=None,
            raw_status=status_text,
            raw_count=count_text,
        )

    if any(kw in status_compact for kw in _EXHAUSTED_KEYWORDS):
        return BossCardInfo(
            slot_id=slot_id,
            title=title,
            state=BossCardState.EXHAUSTED,
            remaining=0,
            total=None,
            raw_status=status_text,
            raw_count=count_text,
        )

    # Parse BOTH en-US count band and zh-Hans-CN status band.
    # If en-US clips a leading digit (e.g. '10/50' -> '0/50') while zh-Hans-CN reads '10/50',
    # prefer the positive reading rather than falsely declaring EXHAUSTED.
    parsed: list[tuple[int, int]] = []
    for candidate in (count_text, status_text):
        norm = _normalize_numeric_text(candidate)
        m = _FRACTION_RE.search(norm)
        if m:
            rem = int(m.group(1))
            tot = int(m.group(2))
            if tot > 0 and rem <= tot:
                parsed.append((rem, tot))

    if parsed:
        chosen_rem, chosen_tot = parsed[0]
        if chosen_rem == 0 and len(parsed) > 1 and parsed[1][0] > 0:
            chosen_rem, chosen_tot = parsed[1]
        state = BossCardState.EXHAUSTED if chosen_rem == 0 else BossCardState.AVAILABLE
        return BossCardInfo(
            slot_id=slot_id,
            title=title,
            state=state,
            remaining=chosen_rem,
            total=chosen_tot,
            raw_status=status_text,
            raw_count=count_text,
        )

    return BossCardInfo(
        slot_id=slot_id,
        title=title,
        state=BossCardState.UNKNOWN,
        remaining=None,
        total=None,
        raw_status=status_text,
        raw_count=count_text,
    )


def scan_hub_bosses(
    frame_rgb: np.ndarray,
    slots: list[BossSlotConfig],
    ocr: OCRBackend,
) -> list[BossCardInfo]:
    frame_h, frame_w = frame_rgb.shape[:2]
    pil_full = Image.fromarray(frame_rgb)
    results: list[BossCardInfo] = []

    for slot in slots:
        title_crop = pil_full.crop(slot.title_rect().to_pixels(frame_w, frame_h))
        status_crop = pil_full.crop(slot.status_rect().to_pixels(frame_w, frame_h))
        count_crop = pil_full.crop(slot.count_rect().to_pixels(frame_w, frame_h))
        count_upscaled = count_crop.resize(
            (max(2, count_crop.width * 2), max(2, count_crop.height * 2)),
            Image.Resampling.BICUBIC,
        )

        title_text = ocr.recognize(title_crop, lang="zh-Hans-CN")
        status_text = ocr.recognize(status_crop, lang="zh-Hans-CN")
        count_text = ocr.recognize(count_upscaled, lang="en-US")

        results.append(parse_boss_card_texts(slot.slot_id, title_text, status_text, count_text))

    return results
