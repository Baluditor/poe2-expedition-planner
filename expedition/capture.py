import ctypes
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes

import mss
import numpy as np

from .windows import ClientRect, user


user.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user.GetAsyncKeyState.restype = ctypes.c_short


def foreground():
    handle = user.GetForegroundWindow()
    title = ctypes.create_unicode_buffer(256)
    if not handle or not user.GetWindowTextW(handle, title, len(title)):
        return None
    if title.value.strip().casefold() != "path of exile 2":
        return None
    rect, origin = wintypes.RECT(), wintypes.POINT()
    if not user.GetClientRect(handle, ctypes.byref(rect)) or not user.ClientToScreen(
        handle, ctypes.byref(origin)
    ):
        return None
    if rect.right >= 640 and rect.bottom >= 480:
        return ClientRect(handle, origin.x, origin.y, rect.right, rect.bottom)
    return None


def held(vk):
    return bool(user.GetAsyncKeyState(vk) & 0x8000)


def snapshot(client):
    """Read one client image only if the same game window stays in front."""
    with mss.mss() as capture:
        if foreground() != client:
            return None
        picture = capture.grab(client.capture_region())
        if foreground() == client:
            return np.asarray(picture)[:, :, :3].copy()
    return None


def live_frames(stop, automatic):
    """Keep listening for the second F7 while the first view is being read."""
    frames = _capture_frames(stop, automatic)
    if automatic:
        yield from frames
        return
    # Keep MSS on one thread and buffer at most one more manual capture.
    with ThreadPoolExecutor(max_workers=1) as reader:
        pending = reader.submit(next, frames, None)
        try:
            while (frame := pending.result()) is not None:
                pending = reader.submit(next, frames, None)
                yield frame
        finally:
            stop.set()
            reader.submit(frames.close).result()


def _capture_frames(stop, automatic):
    previous = held(0x76)
    next_frame = 0.0
    with mss.mss() as capture:
        while not stop.wait(.025 if automatic else .012):
            down = held(0x76)
            tapped, previous = down and not previous, down
            client = foreground()
            if client is None:
                continue
            if tapped or (automatic and time.monotonic() >= next_frame):
                next_frame = time.monotonic() + .52
                picture = capture.grab(client.capture_region())
                if foreground() == client and not stop.is_set():
                    yield np.asarray(picture)[:, :, :3].copy()
