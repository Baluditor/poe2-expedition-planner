import ctypes
import struct
from ctypes import wintypes
from dataclasses import dataclass

user = ctypes.WinDLL("user32", use_last_error=True)
user.SetProcessDpiAwarenessContext.argtypes = (wintypes.HANDLE,)
user.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
user.GetForegroundWindow.argtypes = ()
user.GetForegroundWindow.restype = wintypes.HWND
user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user.GetWindowTextW.restype = ctypes.c_int
user.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user.GetClientRect.restype = wintypes.BOOL
user.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
user.ClientToScreen.restype = wintypes.BOOL


def use_physical_pixels():
    user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


@dataclass(frozen=True)
class ClientRect:
    hwnd: int
    left: int
    top: int
    width: int
    height: int

    def capture_region(self):
        return {"left": self.left, "top": self.top, "width": self.width, "height": self.height}


def _function(dll, name, result, *args):
    func = getattr(dll, name)
    func.argtypes = args
    func.restype = result
    return func


gdi = ctypes.WinDLL("gdi32", use_last_error=True)
_point = ctypes.POINTER(wintypes.POINT)
_int = ctypes.c_int
_ptr = ctypes.c_void_p
_cursor = _function(user, "GetCursorPos", wintypes.BOOL, _point)
_create = _function(user, "CreateWindowExW", wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR,
                    wintypes.LPCWSTR, wintypes.DWORD, _int, _int, _int, _int, wintypes.HWND,
                    wintypes.HMENU, wintypes.HINSTANCE, _ptr)
_destroy = _function(user, "DestroyWindow", wintypes.BOOL, wintypes.HWND)
_show = _function(user, "ShowWindow", wintypes.BOOL, wintypes.HWND, _int)
_update = _function(user, "UpdateLayeredWindow", wintypes.BOOL, wintypes.HWND, wintypes.HDC,
                    _point, ctypes.POINTER(wintypes.SIZE), wintypes.HDC, _point,
                    wintypes.COLORREF, _ptr, wintypes.DWORD)
_new_dc = _function(gdi, "CreateCompatibleDC", wintypes.HDC, wintypes.HDC)
_delete_dc = _function(gdi, "DeleteDC", wintypes.BOOL, wintypes.HDC)
_bitmap = _function(gdi, "CreateDIBSection", wintypes.HBITMAP, wintypes.HDC, _ptr, wintypes.UINT,
                    ctypes.POINTER(_ptr), wintypes.HANDLE, wintypes.DWORD)
_select = _function(gdi, "SelectObject", wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
_delete = _function(gdi, "DeleteObject", wintypes.BOOL, wintypes.HGDIOBJ)


def cursor_position(client):
    point = wintypes.POINT()
    if _cursor(ctypes.byref(point)):
        x, y = point.x - client.left, point.y - client.top
        if 0 <= x < client.width and 0 <= y < client.height:
            return x, y
    return None


def _checked(value):
    if not value:
        raise ctypes.WinError(ctypes.get_last_error())
    return value


class OverlayWindow:
    """A mouse-transparent Windows popup owned by the planner's UI thread."""
    # WS_EX_LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW | TOPMOST
    styles = 0x80000 | 0x20 | 0x08000000 | 0x80 | 0x8
    hwnd = None

    def show(self, left, top, image):
        if not self.hwnd:
            self.hwnd = _checked(_create(self.styles, "STATIC", "Expedition Planner overlay",
                                         0x80000000, left, top, 1, 1, None, None, None, None))
        width, height = image.size
        # A negative DIB height puts row zero at the top. Windows expects premultiplied BGRA.
        info = struct.pack("<IiiHH6I", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = image.convert("RGBa").tobytes("raw", "BGRa")
        dest, src = wintypes.POINT(left, top), wintypes.POINT()
        size = wintypes.SIZE(width, height)
        blend = bytes((0, 0, 255, 1))  # AC_SRC_OVER, full opacity, per-pixel alpha
        data = _ptr()
        bitmap = previous = None
        dc = _checked(_new_dc(None))
        try:
            bitmap = _checked(_bitmap(dc, info, 0, ctypes.byref(data), None, 0))
            ctypes.memmove(data, pixels, len(pixels))
            previous = _checked(_select(dc, bitmap))
            _checked(_update(self.hwnd, None, dest, size, dc, src, 0, blend, 2))
            _show(self.hwnd, 4)  # SW_SHOWNOACTIVATE
        finally:
            if previous:
                _select(dc, previous)
            if bitmap:
                _delete(bitmap)
            _delete_dc(dc)

    def hide(self):
        if self.hwnd:
            _destroy(self.hwnd)
            self.hwnd = None
