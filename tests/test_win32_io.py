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
    monkeypatch.setattr(io_bg, "_post_click_client", lambda hwnd, x, y: posted.append(("post_click", hwnd, x, y)))
    monkeypatch.setattr(io_bg, "_post_key", lambda hwnd, vk: posted.append(("post_key", hwnd, vk)))

    assert io_bg.click_client(200, 300, jitter=0) is True
    assert io_bg.press_escape() is True
    assert posted == [("post_click", 123, 200, 300), ("post_key", 123, 0x1B)]
