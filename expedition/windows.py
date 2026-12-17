import ctypes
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
