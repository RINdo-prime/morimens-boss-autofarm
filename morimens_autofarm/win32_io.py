from __future__ import annotations

import ctypes
import logging
import random
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Protocol

import numpy as np

logger = logging.getLogger(__name__)

# Win32 constants
_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_KEYEVENTF_KEYUP = 0x0002

_WM_NULL = 0x0000
_WM_ACTIVATE = 0x0006
_WA_ACTIVE = 1
_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_WM_MOUSEWHEEL = 0x020A
_WM_KEYDOWN = 0x0100
_WM_KEYUP = 0x0101
_MK_LBUTTON = 0x0001
_MAPVK_VK_TO_VSC = 0
_SMTO_ABORTIFHUNG = 0x0002
_POS_VERIFY_TOLERANCE_PX = 24

_SWP_NOSIZE = 0x0001
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_NOSENDCHANGING = 0x0400
_SWP_BG_MOVE_FLAGS = _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_NOSENDCHANGING

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

_PW_RENDERFULLCONTENT = 0x00000002
_SRCCOPY = 0x00CC0020
_SW_RESTORE = 9
_VK_ESCAPE = 0x1B
_VK_F8 = 0x77


class EmergencyStopError(RuntimeError):
    """Raised when user triggers global F8 or corner emergency stop."""


class CaptureBlockedError(RuntimeError):
    """The game window exists but there is no reliable frame for recognition."""


@dataclass(frozen=True)
class WindowGeometry:
    hwnd: int
    left: int
    top: int
    width: int
    height: int


class GameIO(Protocol):
    def find_window(self) -> WindowGeometry | None: ...
    def capture_client(self) -> np.ndarray: ...
    def is_foreground(self) -> bool: ...
    def focus_window(self) -> bool: ...
    def click_client(self, x: int, y: int, jitter: int = 3) -> bool: ...
    def wheel_client(self, x: int, y: int, delta: int) -> bool: ...
    def drag_client(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.25) -> bool: ...
    def press_escape(self) -> bool: ...
    def check_emergency_stop(self) -> bool: ...


_ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


_dpi_initialized = False


def ensure_dpi_aware() -> None:
    global _dpi_initialized
    if _dpi_initialized:
        return
    try:
        # PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    _dpi_initialized = True


class Win32GameIO:
    def __init__(
        self,
        window_title: str = "忘卻前夜 Morimens",
        corner_failsafe: bool = True,
        use_print_window: bool = True,
        background_input: bool = False,
    ) -> None:
        ensure_dpi_aware()
        self.window_title = window_title
        self.corner_failsafe = corner_failsafe
        self.use_print_window = use_print_window
        self.background_input = background_input
        self._window_pos_lock = threading.Lock()
        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        self._configure_win32_signatures()

    def _configure_win32_signatures(self) -> None:
        try:
            self._user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            self._user32.PostMessageW.restype = wintypes.BOOL
            self._user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            self._user32.SetWindowPos.restype = wintypes.BOOL
            self._user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
            self._user32.MapVirtualKeyW.restype = wintypes.UINT
        except Exception:
            pass

    def _is_f8_pressed(self) -> bool:
        return bool(self._user32.GetAsyncKeyState(_VK_F8) & 0x8000)

    def _get_cursor_pos(self) -> tuple[int, int]:
        pt = wintypes.POINT()
        if not self._user32.GetCursorPos(ctypes.byref(pt)):
            return (9999, 9999)
        return (int(pt.x), int(pt.y))

    def check_emergency_stop(self) -> bool:
        if self._is_f8_pressed():
            return True
        if self.corner_failsafe:
            cx, cy = self._get_cursor_pos()
            if cx <= 5 and cy <= 5:
                return True
        return False

    def find_window(self) -> WindowGeometry | None:
        hwnd = self._user32.FindWindowW(None, self.window_title)
        if not hwnd:
            return None
        if self._user32.IsIconic(hwnd):
            return None
        cr = wintypes.RECT()
        if not self._user32.GetClientRect(hwnd, ctypes.byref(cr)):
            return None
        w = cr.right - cr.left
        h = cr.bottom - cr.top
        if w <= 0 or h <= 0:
            return None
        pt = wintypes.POINT(0, 0)
        self._user32.ClientToScreen(hwnd, ctypes.byref(pt))
        return WindowGeometry(hwnd=int(hwnd), left=int(pt.x), top=int(pt.y), width=int(w), height=int(h))

    def is_foreground(self) -> bool:
        geom = self.find_window()
        if geom is None:
            return False
        return int(self._user32.GetForegroundWindow()) == geom.hwnd

    def focus_window(self) -> bool:
        hwnd = self._user32.FindWindowW(None, self.window_title)
        if not hwnd:
            return False
        if self._user32.IsIconic(hwnd):
            self._user32.ShowWindow(hwnd, _SW_RESTORE)
        fg_hwnd = self._user32.GetForegroundWindow()
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
        fg_tid = self._user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(self._user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            self._user32.BringWindowToTop(hwnd)
            self._user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                self._user32.AttachThreadInput(cur_tid, fg_tid, False)
        time.sleep(0.15)
        return int(self._user32.GetForegroundWindow()) == int(hwnd)

    def _capture_dc_rect(self, hwnd: int, geom: WindowGeometry, via_print_window: bool) -> np.ndarray | None:
        if via_print_window:
            wr = wintypes.RECT()
            if not self._user32.GetWindowRect(hwnd, ctypes.byref(wr)):
                return None
            ww = wr.right - wr.left
            wh = wr.bottom - wr.top
            if ww <= 0 or wh <= 0:
                return None
            src_dc = self._user32.GetWindowDC(hwnd)
            if not src_dc:
                return None
            mem_dc = self._gdi32.CreateCompatibleDC(src_dc)
            if not mem_dc:
                self._user32.ReleaseDC(hwnd, src_dc)
                return None
            bmp = self._gdi32.CreateCompatibleBitmap(src_dc, ww, wh)
            if not bmp:
                self._gdi32.DeleteDC(mem_dc)
                self._user32.ReleaseDC(hwnd, src_dc)
                return None
            old_bmp = self._gdi32.SelectObject(mem_dc, bmp)
            deselected = False
            try:
                ok = self._user32.PrintWindow(hwnd, mem_dc, _PW_RENDERFULLCONTENT)
                self._gdi32.SelectObject(mem_dc, old_bmp)
                deselected = True
                if not ok:
                    return None
                arr = self._read_bitmap_rgb(mem_dc, bmp, ww, wh)
                if arr is None:
                    return None
            finally:
                if not deselected:
                    self._gdi32.SelectObject(mem_dc, old_bmp)
                self._gdi32.DeleteObject(bmp)
                self._gdi32.DeleteDC(mem_dc)
                self._user32.ReleaseDC(hwnd, src_dc)

            off_x = max(0, geom.left - wr.left)
            off_y = max(0, geom.top - wr.top)
            cropped = arr[off_y : off_y + geom.height, off_x : off_x + geom.width]
            if cropped.shape[0] != geom.height or cropped.shape[1] != geom.width:
                return None
            return cropped

        # Fallback: desktop DC BitBlt at client screen coordinates
        src_dc = self._user32.GetDC(0)
        if not src_dc:
            return None
        mem_dc = self._gdi32.CreateCompatibleDC(src_dc)
        if not mem_dc:
            self._user32.ReleaseDC(0, src_dc)
            return None
        bmp = self._gdi32.CreateCompatibleBitmap(src_dc, geom.width, geom.height)
        if not bmp:
            self._gdi32.DeleteDC(mem_dc)
            self._user32.ReleaseDC(0, src_dc)
            return None
        old_bmp = self._gdi32.SelectObject(mem_dc, bmp)
        deselected = False
        try:
            ok = self._gdi32.BitBlt(
                mem_dc, 0, 0, geom.width, geom.height, src_dc, geom.left, geom.top, _SRCCOPY
            )
            self._gdi32.SelectObject(mem_dc, old_bmp)
            deselected = True
            if not ok:
                return None
            return self._read_bitmap_rgb(mem_dc, bmp, geom.width, geom.height)
        finally:
            if not deselected:
                self._gdi32.SelectObject(mem_dc, old_bmp)
            self._gdi32.DeleteObject(bmp)
            self._gdi32.DeleteDC(mem_dc)
            self._user32.ReleaseDC(0, src_dc)

    def _read_bitmap_rgb(self, mem_dc: int, bmp: int, width: int, height: int) -> np.ndarray | None:
        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = width
        bmi.biHeight = -height  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        buf = ctypes.create_string_buffer(width * height * 4)
        lines = self._gdi32.GetDIBits(mem_dc, bmp, 0, height, buf, ctypes.byref(bmi), 0)
        if not lines:
            return None
        bgra = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 4))
        return bgra[:, :, [2, 1, 0]].copy()

    def capture_client(self) -> np.ndarray:
        with self._window_pos_lock:
            geom = self.find_window()
            if geom is None:
                raise RuntimeError(f"Window not found or minimized: {self.window_title}")

            if self.use_print_window:
                img = self._capture_dc_rect(geom.hwnd, geom, via_print_window=True)
                if img is not None and float(img.max()) > 0.0:
                    return img

            # Desktop pixels can belong to another app covering the game.
            if not self.is_foreground():
                raise CaptureBlockedError("PrintWindow 无有效画面，请将游戏切到前台并保持窗口可见")
            img = self._capture_dc_rect(geom.hwnd, geom, via_print_window=False)
            if img is None or not img.any() or not self.is_foreground():
                raise CaptureBlockedError("游戏抓屏失败或画面全黑，请检查游戏窗口")
            return img

    def _to_absolute_virtual(self, sx: int, sy: int) -> tuple[int, int]:
        vx = int(self._user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
        vy = int(self._user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
        vw = max(1, int(self._user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)))
        vh = max(1, int(self._user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)))
        nx = int(round((sx - vx) * 65535.0 / max(1, vw - 1)))
        ny = int(round((sy - vy) * 65535.0 / max(1, vh - 1)))
        return (max(0, min(65535, nx)), max(0, min(65535, ny)))

    def _send_mouse_input(self, dx: int, dy: int, flags: int, mouse_data: int = 0) -> None:
        inp = _INPUT()
        inp.type = _INPUT_MOUSE
        inp.union.mi = _MOUSEINPUT(
            dx=dx,
            dy=dy,
            mouseData=ctypes.c_uint32(mouse_data).value,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        )
        self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def _move_screen(self, sx: int, sy: int) -> None:
        nx, ny = self._to_absolute_virtual(sx, sy)
        self._send_mouse_input(nx, ny, _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK)

    def _send_mouse_click_screen(self, sx: int, sy: int) -> None:
        self._move_screen(sx, sy)
        time.sleep(random.uniform(0.02, 0.05))
        self._send_mouse_input(0, 0, _MOUSEEVENTF_LEFTDOWN)
        time.sleep(random.uniform(0.04, 0.09))
        self._send_mouse_input(0, 0, _MOUSEEVENTF_LEFTUP)

    def _send_mouse_wheel_screen(self, sx: int, sy: int, delta: int) -> None:
        self._move_screen(sx, sy)
        time.sleep(random.uniform(0.02, 0.05))
        self._send_mouse_input(0, 0, _MOUSEEVENTF_WHEEL, mouse_data=delta)

    def _send_mouse_drag_screen(self, sx1: int, sy1: int, sx2: int, sy2: int, duration: float) -> None:
        self._move_screen(sx1, sy1)
        time.sleep(0.03)
        self._send_mouse_input(0, 0, _MOUSEEVENTF_LEFTDOWN)
        steps = max(6, int(duration / 0.02))
        for i in range(1, steps + 1):
            t = i / float(steps)
            cx = int(round(sx1 + (sx2 - sx1) * t))
            cy = int(round(sy1 + (sy2 - sy1) * t))
            self._move_screen(cx, cy)
            time.sleep(duration / steps)
        self._send_mouse_input(0, 0, _MOUSEEVENTF_LEFTUP)

    def _send_key_vk(self, vk: int) -> None:
        down = _INPUT()
        down.type = _INPUT_KEYBOARD
        down.union.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)
        up = _INPUT()
        up.type = _INPUT_KEYBOARD
        up.union.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        self._user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(_INPUT))
        time.sleep(random.uniform(0.04, 0.08))
        self._user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_INPUT))

    @staticmethod
    def _make_lparam(x: int, y: int) -> int:
        return ((y & 0xFFFF) << 16) | (x & 0xFFFF)

    def _post_activate(self, hwnd: int) -> None:
        self._user32.PostMessageW(hwnd, _WM_ACTIVATE, _WA_ACTIVE, 0)
        time.sleep(0.015)

    def _drain_window_queue(self, hwnd: int) -> None:
        smto = getattr(self._user32, "SendMessageTimeoutW", None)
        if smto is None:
            return
        try:
            res = ctypes.c_size_t(0)
            smto(hwnd, _WM_NULL, 0, 0, _SMTO_ABORTIFHUNG, 60, ctypes.byref(res))
        except Exception:
            pass

    def _align_window_under_cursor(self, hwnd: int, client_x: int, client_y: int) -> tuple[int, int] | None:
        """Slide background window (keeping Z-order & inactive) so client (x, y) sits directly under current cursor."""
        cursor = wintypes.POINT()
        if not self._user32.GetCursorPos(ctypes.byref(cursor)):
            return None
        wr = wintypes.RECT()
        if not self._user32.GetWindowRect(hwnd, ctypes.byref(wr)):
            return None
        origin = wintypes.POINT(0, 0)
        if not self._user32.ClientToScreen(hwnd, ctypes.byref(origin)):
            return None

        border_x = int(origin.x) - int(wr.left)
        border_y = int(origin.y) - int(wr.top)
        new_left = int(cursor.x) - int(client_x) - border_x
        new_top = int(cursor.y) - int(client_y) - border_y
        orig_pos = (int(wr.left), int(wr.top))

        ok = self._user32.SetWindowPos(hwnd, 0, new_left, new_top, 0, 0, _SWP_BG_MOVE_FLAGS)
        if not ok:
            logger.warning(
                "Background SetWindowPos failed (hwnd=%s); if the game runs as Administrator, run this script as Administrator or use --foreground.",
                hwnd,
            )
            return None
        time.sleep(0.02)

        # Verify the window actually reached the requested coordinates; refuse to blind-click wrong spots if OS blocked/clamped it
        after = wintypes.RECT()
        if self._user32.GetWindowRect(hwnd, ctypes.byref(after)):
            if (
                abs(int(after.left) - new_left) > _POS_VERIFY_TOLERANCE_PX
                or abs(int(after.top) - new_top) > _POS_VERIFY_TOLERANCE_PX
            ):
                if (int(after.left), int(after.top)) != orig_pos:
                    self._restore_window_pos(hwnd, orig_pos)
                logger.warning(
                    "Background window position could not align (wanted=(%d,%d), actual=(%d,%d)); aborting click to prevent misclick. Try windowed mode or --foreground.",
                    new_left,
                    new_top,
                    int(after.left),
                    int(after.top),
                )
                return None
        return orig_pos

    def _restore_window_pos(self, hwnd: int, orig_pos: tuple[int, int]) -> None:
        self._user32.SetWindowPos(hwnd, 0, orig_pos[0], orig_pos[1], 0, 0, _SWP_BG_MOVE_FLAGS)

    def _post_click_client(self, hwnd: int, x: int, y: int) -> bool:
        """PostMessageWithWindowPos: clicks Unity windows in the background without moving the user's cursor."""
        with self._window_pos_lock:
            self._post_activate(hwnd)
            orig_pos = self._align_window_under_cursor(hwnd, x, y)
            if orig_pos is None:
                return False
            try:
                lp = self._make_lparam(x, y)
                self._user32.PostMessageW(hwnd, _WM_MOUSEMOVE, 0, lp)
                time.sleep(0.025)
                ok_down = bool(self._user32.PostMessageW(hwnd, _WM_LBUTTONDOWN, _MK_LBUTTON, lp))
                time.sleep(random.uniform(0.055, 0.085))
                ok_up = bool(self._user32.PostMessageW(hwnd, _WM_LBUTTONUP, 0, lp))
                time.sleep(0.045)
                self._drain_window_queue(hwnd)
                if not (ok_down and ok_up):
                    logger.warning(
                        "Background PostMessageW click rejected (down=%s, up=%s); try running as Administrator or --foreground.",
                        ok_down,
                        ok_up,
                    )
                    return False
                return True
            finally:
                self._restore_window_pos(hwnd, orig_pos)

    def _post_wheel_client(self, hwnd: int, client_x: int, client_y: int, delta: int) -> bool:
        with self._window_pos_lock:
            self._post_activate(hwnd)
            orig_pos = self._align_window_under_cursor(hwnd, client_x, client_y)
            if orig_pos is None:
                return False
            try:
                cursor = wintypes.POINT()
                if self._user32.GetCursorPos(ctypes.byref(cursor)):
                    sx, sy = int(cursor.x), int(cursor.y)
                else:
                    sx, sy = client_x, client_y
                wparam = ctypes.c_uint16(delta).value << 16
                lp = self._make_lparam(sx, sy)
                ok = bool(self._user32.PostMessageW(hwnd, _WM_MOUSEWHEEL, wparam, lp))
                time.sleep(0.03)
                self._drain_window_queue(hwnd)
                return ok
            finally:
                self._restore_window_pos(hwnd, orig_pos)

    def _post_key(self, hwnd: int, vk: int) -> bool:
        self._post_activate(hwnd)
        scan = int(self._user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC)) & 0xFF
        down_lp = 1 | (scan << 16)
        up_lp = 1 | (scan << 16) | (1 << 30) | (1 << 31)
        ok_down = bool(self._user32.PostMessageW(hwnd, _WM_KEYDOWN, vk, down_lp))
        time.sleep(random.uniform(0.05, 0.08))
        ok_up = bool(self._user32.PostMessageW(hwnd, _WM_KEYUP, vk, up_lp))
        self._drain_window_queue(hwnd)
        return ok_down and ok_up

    def _prepare_input(self) -> WindowGeometry | None:
        if self.check_emergency_stop():
            raise EmergencyStopError("Emergency stop triggered (F8 or top-left corner)")
        geom = self.find_window()
        if geom is None:
            return None
        if not self.background_input and not self.is_foreground():
            return None
        return geom

    def click_client(self, x: int, y: int, jitter: int = 3) -> bool:
        geom = self._prepare_input()
        if geom is None:
            return False
        jx = random.randint(-jitter, jitter) if jitter > 0 else 0
        jy = random.randint(-jitter, jitter) if jitter > 0 else 0
        cx = max(0, min(geom.width - 1, x + jx))
        cy = max(0, min(geom.height - 1, y + jy))
        if self.background_input:
            return self._post_click_client(geom.hwnd, cx, cy)
        self._send_mouse_click_screen(geom.left + cx, geom.top + cy)
        return True

    def wheel_client(self, x: int, y: int, delta: int) -> bool:
        geom = self._prepare_input()
        if geom is None:
            return False
        cx = max(0, min(geom.width - 1, x))
        cy = max(0, min(geom.height - 1, y))
        if self.background_input:
            return self._post_wheel_client(geom.hwnd, cx, cy, delta)
        self._send_mouse_wheel_screen(geom.left + cx, geom.top + cy, delta)
        return True

    def drag_client(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.25) -> bool:
        geom = self._prepare_input()
        if geom is None:
            return False
        cx1 = max(0, min(geom.width - 1, x1))
        cy1 = max(0, min(geom.height - 1, y1))
        cx2 = max(0, min(geom.width - 1, x2))
        cy2 = max(0, min(geom.height - 1, y2))
        self._send_mouse_drag_screen(geom.left + cx1, geom.top + cy1, geom.left + cx2, geom.top + cy2, duration)
        return True

    def press_escape(self) -> bool:
        geom = self._prepare_input()
        if geom is None:
            return False
        if self.background_input:
            return self._post_key(geom.hwnd, _VK_ESCAPE)
        self._send_key_vk(_VK_ESCAPE)
        return True
