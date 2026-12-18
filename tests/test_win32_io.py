import numpy as np
import pytest
from morimens_autofarm.win32_io import EmergencyStopError, Win32GameIO, WindowGeometry


@pytest.mark.parametrize("foreground", [False, True])
def test_no_desktop_capture_behind_other_windows(monkeypatch, foreground):
    io = Win32GameIO("FakeGame", background_input=True)
    monkeypatch.setattr(io, "find_window", lambda: WindowGeometry(123, 0, 0, 100, 80))
    monkeypatch.setattr(io, "is_foreground", lambda: foreground)
    calls = []

    def capture(hwnd, geom, via_print_window):
        calls.append(via_print_window)
        return np.full((80, 100, 3), 0 if via_print_window else 255, dtype=np.uint8)

    monkeypatch.setattr(io, "_capture_dc_rect", capture)
    if foreground:
        assert io.capture_client().max() == 255
        assert calls == [True, False]
    else:
        with pytest.raises(RuntimeError, match="PrintWindow"):
            io.capture_client()
        assert calls == [True]


def test_click_and_wheel_refuse_input_when_not_foreground(monkeypatch):
    io = Win32GameIO("FakeGame", corner_failsafe=False)
    sent = []
    monkeypatch.setattr(io, "find_window", lambda: WindowGeometry(123, 100, 50, 1280, 720))
    monkeypatch.setattr(io, "is_foreground", lambda: False)
    monkeypatch.setattr(io, "check_emergency_stop", lambda: False)
    monkeypatch.setattr(io, "_send_mouse_click_screen", lambda sx, sy: sent.append(("click", sx, sy)))
    monkeypatch.setattr(io, "_send_mouse_wheel_screen", lambda sx, sy, d: sent.append(("wheel", sx, sy, d)))
    monkeypatch.setattr(io, "_send_mouse_drag_screen", lambda *a: sent.append(("drag", a)))

    assert io.click_client(200, 300) is False
    assert io.wheel_client(200, 300, -360) is False
    assert io.drag_client(200, 400, 200, 200) is False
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
    with pytest.raises(EmergencyStopError):
        io.wheel_client(100, 100, -360)


def test_corner_failsafe_triggers_emergency_stop(monkeypatch):
    io = Win32GameIO("FakeGame", corner_failsafe=True)
    monkeypatch.setattr(io, "_is_f8_pressed", lambda: False)
    monkeypatch.setattr(io, "_get_cursor_pos", lambda: (2, 3))
    assert io.check_emergency_stop() is True

    monkeypatch.setattr(io, "_get_cursor_pos", lambda: (500, 500))
    assert io.check_emergency_stop() is False


def test_print_window_deselects_bitmap_before_getdibits_and_checks_return(monkeypatch):
    io = Win32GameIO("FakeGame", corner_failsafe=False)
    calls: list[str] = []

    class FakeUser32:
        def GetWindowRect(self, hwnd, ref):
            ref._obj.left, ref._obj.top, ref._obj.right, ref._obj.bottom = 0, 0, 100, 80
            return 1
        def GetWindowDC(self, hwnd):
            return 11
        def PrintWindow(self, hwnd, dc, flags):
            calls.append("PrintWindow")
            return 1
        def ReleaseDC(self, hwnd, dc):
            return 1

    class FakeGdi32:
        def __init__(self, dib_ok: int = 1):
            self.dib_ok = dib_ok
            self.select_count = 0
        def CreateCompatibleDC(self, dc):
            return 22
        def CreateCompatibleBitmap(self, dc, w, h):
            return 33
        def SelectObject(self, dc, obj):
            self.select_count += 1
            calls.append(f"SelectObject:{obj}")
            return 44 if self.select_count == 1 else 33
        def GetDIBits(self, dc, bmp, start, lines, buf, bmi, usage):
            calls.append("GetDIBits")
            return self.dib_ok
        def DeleteObject(self, obj):
            return 1
        def DeleteDC(self, dc):
            return 1

    io._user32 = FakeUser32()
    io._gdi32 = FakeGdi32(dib_ok=80)
    geom = WindowGeometry(1, 0, 0, 100, 80)
    arr = io._capture_dc_rect(1, geom, via_print_window=True)
    assert arr is not None
    # Bitmap (33) must be deselected (SelectObject:44) BEFORE GetDIBits is called
    assert calls.index("SelectObject:44") < calls.index("GetDIBits")

    # GetDIBits failure (0) must return None instead of silent black buffer
    calls.clear()
    io._gdi32 = FakeGdi32(dib_ok=0)
    assert io._capture_dc_rect(1, geom, via_print_window=True) is None


def test_press_escape_respects_foreground_and_background_mode_posts_messages(monkeypatch):
    io_fg = Win32GameIO("FakeGame", corner_failsafe=False, background_input=False)
    monkeypatch.setattr(io_fg, "find_window", lambda: WindowGeometry(123, 0, 0, 1280, 720))
    monkeypatch.setattr(io_fg, "is_foreground", lambda: False)
    monkeypatch.setattr(io_fg, "check_emergency_stop", lambda: False)
    assert io_fg.press_escape() is False

    io_bg = Win32GameIO("FakeGame", corner_failsafe=False, background_input=True)
    posted = []
    monkeypatch.setattr(io_bg, "find_window", lambda: WindowGeometry(123, 0, 0, 1280, 720))
    monkeypatch.setattr(io_bg, "is_foreground", lambda: False)
    monkeypatch.setattr(io_bg, "check_emergency_stop", lambda: False)
    monkeypatch.setattr(io_bg, "_post_click_client", lambda hwnd, x, y: (posted.append(("post_click", hwnd, x, y)), True)[1])
    monkeypatch.setattr(io_bg, "_post_key", lambda hwnd, vk: (posted.append(("post_key", hwnd, vk)), True)[1])

    assert io_bg.click_client(200, 300, jitter=0) is True
    assert io_bg.press_escape() is True
    assert posted == [("post_click", 123, 200, 300), ("post_key", 123, 0x1B)]


def test_post_message_with_window_pos_aligns_clicks_and_restores_window(monkeypatch):
    io = Win32GameIO("FakeGame", corner_failsafe=False, background_input=True)
    events: list[tuple] = []

    class FakeUser32:
        def __init__(self):
            self.left = 100
            self.top = 50
        def GetCursorPos(self, ref):
            ref._obj.x, ref._obj.y = 900, 600
            return 1
        def GetWindowRect(self, hwnd, ref):
            ref._obj.left, ref._obj.top, ref._obj.right, ref._obj.bottom = self.left, self.top, self.left + 1280, self.top + 720
            return 1
        def ClientToScreen(self, hwnd, ref):
            # 8px left border, 31px titlebar
            ref._obj.x, ref._obj.y = self.left + 8, self.top + 31
            return 1
        def SetWindowPos(self, hwnd, insert_after, x, y, cx, cy, flags):
            self.left, self.top = x, y
            events.append(("SetWindowPos", hwnd, x, y, flags))
            return 1
        def PostMessageW(self, hwnd, msg, wp, lp):
            events.append(("PostMessageW", hwnd, msg, wp, lp))
            return 1
        def MapVirtualKeyW(self, vk, map_type):
            return 0x01 if vk == 0x1B else 0

    io._user32 = FakeUser32()
    monkeypatch.setattr("morimens_autofarm.win32_io.time.sleep", lambda _: None)

    assert io._post_click_client(123, 200, 300) is True
    # Expected aligned left = cursor.x(900) - x(200) - border_x(8) = 692
    # Expected aligned top  = cursor.y(600) - y(300) - border_y(31) = 269
    setpos_calls = [e for e in events if e[0] == "SetWindowPos"]
    assert len(setpos_calls) == 2
    assert (setpos_calls[0][2], setpos_calls[0][3]) == (692, 269)
    assert (setpos_calls[1][2], setpos_calls[1][3]) == (100, 50)  # Restored!
    # WM_ACTIVATE (0x0006) must be posted before clicks, and hover WM_MOUSEMOVE uses wParam=0 (no button down yet)
    post_msgs = [(e[2], e[3]) for e in events if e[0] == "PostMessageW"]
    msg_ids = [m[0] for m in post_msgs]
    assert 0x0006 in msg_ids
    assert msg_ids.index(0x0006) < msg_ids.index(0x0200) < msg_ids.index(0x0201) < msg_ids.index(0x0202)
    assert post_msgs[msg_ids.index(0x0200)][1] == 0

    events.clear()
    assert io._post_key(123, 0x1B) is True
    key_msgs = [(e[2], e[4]) for e in events if e[0] == "PostMessageW"]
    assert key_msgs[0][0] == 0x0006  # WM_ACTIVATE
    assert key_msgs[1][0] == 0x0100 and (key_msgs[1][1] & 0x00FF0000) == (0x01 << 16)  # WM_KEYDOWN with scan code
    assert key_msgs[2][0] == 0x0101 and (key_msgs[2][1] & 0xC0000000) == 0xC0000000  # WM_KEYUP with transition flags


def test_post_click_aborts_without_clicking_when_window_cannot_move(monkeypatch):
    # If SetWindowPos is blocked/clamped (e.g. elevated game / exclusive fullscreen), do NOT fire blind WM_LBUTTONDOWN
    # that would click whatever happens to sit under the user's real cursor!
    io = Win32GameIO("FakeGame", corner_failsafe=False, background_input=True)
    events: list[tuple] = []

    class StuckUser32:
        def GetCursorPos(self, ref):
            ref._obj.x, ref._obj.y = 900, 600
            return 1
        def GetWindowRect(self, hwnd, ref):
            ref._obj.left, ref._obj.top, ref._obj.right, ref._obj.bottom = 0, 0, 1920, 1080
            return 1
        def ClientToScreen(self, hwnd, ref):
            ref._obj.x, ref._obj.y = 0, 0
            return 1
        def SetWindowPos(self, hwnd, insert_after, x, y, cx, cy, flags):
            events.append(("SetWindowPos", x, y))
            return 1  # Returns truthy, yet OS refused to actually move the window!
        def PostMessageW(self, hwnd, msg, wp, lp):
            events.append(("PostMessageW", msg))
            return 1

    io._user32 = StuckUser32()
    monkeypatch.setattr("morimens_autofarm.win32_io.time.sleep", lambda _: None)

    assert io._post_click_client(123, 1600, 980) is False
    posted_msgs = [e[1] for e in events if e[0] == "PostMessageW"]
    assert 0x0201 not in posted_msgs
    assert 0x0202 not in posted_msgs
