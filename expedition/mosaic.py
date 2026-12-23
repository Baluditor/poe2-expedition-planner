"""Combine aligned Tab-map views without copying the fixed game interface."""
import math

import cv2 as cv
import numpy as np


BACKGROUND = (16, 23, 31)
LIMIT = 16_000_000


def map_bounds(points, padding=112):
    xs, ys = zip(*points)
    return (math.floor(min(xs))-padding, math.floor(min(ys))-padding,
            math.ceil(max(xs))+padding+1, math.ceil(max(ys))+padding+1)


def map_piece(frame, shift, cropped, points, bars, visible, *, trim=True):
    """Keep the useful map area. The scene and fixed HUD move differently from Tab icons."""
    h, w = frame.shape[:2]
    x, y = shift
    left, top, right, bottom = 0, 0, w, h
    if not cropped:
        # Exclude buffs, the objectives column, side panels and the skill bar.
        left, top, right, bottom = int(w*.07), int(h*.10), int(w*.79), int(h*.85)
        if visible:
            # Keep targets at the screen edge until a clearer shot covers them.
            a, b, c, d = map_bounds(visible, padding=45)
            left, top = max(0, min(left, a)), max(0, min(top, b))
            right, bottom = min(w, max(right, c)), min(h, max(bottom, d))
        if trim and points:
            x0, y0, x1, y1 = map_bounds(points)
            left, top = max(left, x0-x), max(top, y0-y)
            right, bottom = min(right, x1-x), min(bottom, y1-y)
    if left >= right or top >= bottom:
        return None
    rgb = frame[top:bottom, left:right, ::-1].copy()
    usable = np.ones(rgb.shape[:2], np.uint8)
    if not cropped:
        # The life globe starts above the skill bar in the lower left corner.
        usable[max(0, int(h*.72)-top):, :max(0, int(w*.16)-left)] = 0
        usable[:max(0, int(h*.10)-top), :] = 0
        usable[:, max(0, int(w*.79)-left):] = 0
        usable[max(0, int(h*.85)-top):, :] = 0
    for bar in bars:
        half = 38*(len(bar.slots)+1)+47
        x0, x1 = round(bar.x-half)-left, round(bar.x+half)-left
        y0, y1 = bar.y-42-top, bar.y+43-top
        usable[max(y0,0):max(y1,0), max(x0,0):max(x1,0)] = 0
    # Prefer the interior of a clear view. Leave obscured pixels replaceable.
    border = np.zeros((usable.shape[0]+2, usable.shape[1]+2), np.uint8)
    border[1:-1, 1:-1] = usable
    distance = cv.distanceTransform(border, cv.DIST_L2, 3)[1:-1, 1:-1]
    weight = np.minimum(distance*5, 255).astype(np.uint8)
    # A passing cursor or label can hide an icon visible in a different shot.
    for px, py in points:
        u, v = round(px-x), round(py-y)
        if left <= u < right and top <= v < bottom:
            if not any(math.hypot(u-i, v-j) <= 10 for i, j in visible):
                cv.circle(weight, (u-left, v-top), 12, 0, -1)
    for u, v in visible:
        cv.circle(weight, (u-left, v-top), 10, 255, -1)
    return rgb, (left+x, top+y), weight


def stitch(image, origin, weight, new, prefer_new):
    """Keep one clear view per region and crossfade only where it ends."""
    if new is None:
        return image, origin, weight
    if image is None:
        return new
    tile, (x, y), confidence = new
    ox, oy = origin
    h, w = image.shape[:2]
    th, tw = tile.shape[:2]
    x0, y0 = min(ox, x), min(oy, y)
    x1, y1 = max(ox+w, x+tw), max(oy+h, y+th)
    if (x1-x0)*(y1-y0) > LIMIT:
        return image, origin, weight
    if weight is None:
        weight = np.full((h, w), 255, np.uint8)
    old = np.s_[oy-y0:oy-y0+h, ox-x0:ox-x0+w]
    fresh = np.s_[y-y0:y-y0+th, x-x0:x-x0+tw]
    if not prefer_new and (x0, y0, x1, y1) == (ox, oy, ox+w, oy+h):
        if np.all(weight[fresh] >= confidence):
            return image, origin, weight
    output = np.full((y1-y0, x1-x0, 3), BACKGROUND, np.uint8)
    quality = np.zeros(output.shape[:2], np.uint8)
    output[old], quality[old] = image, weight
    dst, current = output[fresh], quality[fresh]
    # A bare border or covered socket strip should yield to a clear screenshot.
    take = (current == 0) | ((confidence == 255) & prefer_new)
    dst[take] = tile[take]
    blend = ~take & (confidence > 0) & ((current < 255) | prefer_new)
    if blend.any():
        a = confidence[blend].astype(np.float32)/255
        b = current[blend].astype(np.float32)/255
        alpha = (a if prefer_new else a*(1-b)) / (a+b-a*b)
        mix = alpha[:, None]
        dst[blend] = np.rint(dst[blend]*(1-mix) + tile[blend]*mix).astype(np.uint8)
    np.maximum(current, confidence, out=current)
    return output, (x0, y0), quality
