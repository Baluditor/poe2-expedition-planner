import math
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np

from .catalog import ACTIVE
from .rewards import ROOT, possibilities, read_reward


def _decode(hexadecimal):
    side = math.isqrt(len(hexadecimal))
    return np.array([int(x, 16) * 17 for x in hexadecimal], np.uint8).reshape(side, side)


FEATURES = {k: _decode(v) for k, v in ACTIVE["payload"]["features"]}
GLYPHS = {k: v for k, v in FEATURES.items() if k[0].isupper()}
ANCHORS = {
    # Channel and minimum correlation at a 1440 pixel reference height.
    "Remnant": (0, .755), "Gold": (2, .82), "Chest": (2, .83),
    "X": (0, .84), "Mystery": (1, .80),
}

# The orange player X has a solid middle and four flared tips.
PLAYER_X = _decode(
    "0000000000000"
    "0000000000000"
    "0000000000000"
    "0005200025000"
    "0029955599200"
    "0003899983000"
    "0003889883000"
    "0029998999200"
    "0299500059920"
    "0022000002200"
    "0000000000000"
    "0000000000000"
    "0000000000000"
)


@dataclass(frozen=True)
class Icon:
    kind: str
    x: int
    y: int
    confidence: float


@dataclass(frozen=True)
class Bar:
    x: float
    y: int
    slots: tuple[str, ...]
    crown: int = -1
    second_crown: int = -1

    @property
    def selected(self):
        if not all(self.slots):
            return ()
        results = possibilities(self.slots)
        return results if len(results) == 1 else ()


def peaks(gray, template, threshold, limit=70):
    if any(a < b for a, b in zip(gray.shape, template.shape)):
        return
    scores = cv.matchTemplate(gray, template, cv.TM_CCOEFF_NORMED)
    if cv.minMaxLoc(scores)[1] < threshold:
        return
    maxima = cv.dilate(scores, np.ones((13, 13), np.uint8))
    ys, xs = np.where((scores >= threshold) & (scores == maxima))
    for i in np.argsort(-scores[ys, xs])[:limit]:
        yield (int(xs[i]) + template.shape[1] // 2, int(ys[i]) + template.shape[0] // 2,
               float(scores[ys[i], xs[i]]))


def player_crosses(frame):
    """Find the player's orange X on a normalized Tab map."""
    h, w = frame.shape[:2]
    x0, y0 = int(.06*w), int(.086*h)
    region = frame[y0:int(.85*h), x0:int(.89*w)]
    if min(region.shape[:2]) < len(PLAYER_X):
        return []
    blue, green, red = cv.split(region)
    found = []
    for x, y, _ in peaks(cv.subtract(red, blue), PLAYER_X, .74):
        # A checkpoint can have the same silhouette, but its center is yellow.
        b, g, r, _ = cv.mean(region[y-1:y+2, x-1:x+2])
        if r < 140 or r-g < 60 or g-b < 20:
            continue
        tips = [green[y+dy:y+dy+3, x+dx:x+dx+4].max() for dy in (-3, 1) for dx in (-5, 2)]
        if sum(int(t) > g+15 for t in tips) >= 3:
            found.append((x+x0, y+y0))
    return found


@lru_cache(maxsize=6)
def _currency_templates(scale):
    return [(kind, size, cv.resize(FEATURES["currency:"+kind], (size, size)))
            for kind in ("Chest", "Gold")
            for size in (max(8, round(n*scale)) for n in (14, 16, 18, 20, 22))]


def _currency_icons(region, channels, scale, x0, y0):
    """Find gold highlights, then compare the icon shape in green minus blue."""
    b, g, r = channels
    yellow = cv.subtract(g, b)
    warm = cv.subtract(r, g)
    highlights = ((r >= 172) & (yellow > 48) & (warm > 7) & (warm < 72)).astype(np.uint8)
    mask = cv.dilate(highlights, np.ones((4, 4), np.uint8))
    _, _, stats, centers = cv.connectedComponentsWithStats(mask)
    templates = _currency_templates(scale)
    pad = max(13, round(16*scale))
    for (cx, cy), (_, _, w, h, area) in zip(centers[1:], stats[1:]):
        if not 52*scale**2 <= area <= 600*scale**2 or max(w, h) > 31*scale:
            continue
        x, y = round(cx), round(cy)
        left, top = max(0, x-pad), max(0, y-pad+1)
        patch = yellow[top:y+pad+3, left:x+pad]
        best = None
        for kind, size, template in templates:
            if min(patch.shape) < size:
                continue
            _, score, _, (u, v) = cv.minMaxLoc(cv.matchTemplate(patch, template, cv.TM_CCOEFF_NORMED))
            if score < .67 or (best and score <= best.confidence):
                continue
            u, v = u+left+size//2, v+top+size//2
            d = round(size/3)
            blue, green, red, _ = cv.mean(region[v-d:v+d, u-d:u+d])
            if kind == "Gold":
                valid = red >= 160 and green-blue >= 55 and red-green >= 13
            else:
                valid = 98 <= red <= 154 and 33 <= green-blue <= 67 and 14 <= red-green <= 33
            if valid:
                best = Icon(kind, u+x0, v+y0, score)
        if best:
            yield best


def _detonator(region, green, size, x0, y0):
    """Check all three detonator designs and return only the strongest match."""
    best = None
    candidates = []

    def consider(x, y, score, side):
        nonlocal best
        if best and score <= best.confidence:
            return
        d = max(3, round(side / 3))
        b, g, r, _ = cv.mean(region[y-d:y+d, x-d:x+d])
        if 38 < g < 140 and abs(r-b) < 47:
            best = Icon("Start", x+x0, y+y0, score)

    for ref, threshold in (("Start", .84), ("StartSharp", .84), ("StartCrisp", .80)):
        base = FEATURES["map:" + ref]
        template = cv.resize(base, (size, size))
        for u, v, score in peaks(green, template, .52, limit=45):
            if score >= threshold:
                consider(u, v, score, size)
            elif best is None:
                candidates.append((base, u, v))
    if best:
        return best

    # A resized screenshot changes the icon size. Only rescan promising patches.
    pad = size
    sizes = {max(8, round(n*size/18)) for n in (13, 14, 15, 16, 20, 21, 22, 23, 24)}
    for base, u, v in candidates:
        left, top = max(0, u-pad), max(0, v-pad)
        patch = green[top:v+pad, left:u+pad]
        for side in sizes:
            if side > min(patch.shape):
                continue
            scores = cv.matchTemplate(patch, cv.resize(base, (side, side)), cv.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv.minMaxLoc(scores)
            if score >= .86:
                consider(left+x+side//2, top+y+side//2, score, side)
    return best


def minimap_icons(frame, scale=1.0, *, crop=True):
    h, w = frame.shape[:2]
    x0, y0 = (int(.06 * w), int(.086 * h)) if crop else (0, 0)
    region = frame[y0:int(.85*h), x0:int(.89*w)] if crop else frame
    channels = cv.split(region)
    icons = []
    d = max(3, round(6 * scale))
    size = max(8, round(18 * scale))
    start = _detonator(region, channels[1], size, x0, y0)
    if start:
        icons.append(start)
    refs = {**ANCHORS, "ChestCrisp": (2, .79), "MysteryCrisp": (1, .82)}
    for ref, (channel, threshold) in refs.items():
        kind = ref.removesuffix("Crisp")
        template = cv.resize(FEATURES["map:" + ref], (size, size))
        for u, v, score in peaks(channels[channel], template, threshold):
            b, g, r, _ = cv.mean(region[v-d:v+d, u-d:u+d])
            if kind == "Remnant" and not (b > r + 4 and 118 < b < 223 and g > 88):
                continue
            if kind == "Gold" and not (r > b + 61 and r > 154 and g > 125 and (g > b + 44 or score >= .9)):
                continue
            # A blue spell effect can wash out the gold. Require a strong shape match there.
            if kind == "Chest" and not (r > b + 10 and g > b + (3 if score >= .92 else 7)
                                        and 80 < r < 153):
                continue
            if kind == "X" and not (b > 106 and abs(r - g) < 45):
                continue
            if kind == "Mystery" and not (70 < r < 145 and r > b + 12):
                continue
            icons.append(Icon(kind, u + x0, v + y0, score))
    # A placed pin can cover the left half of a stone. Learn the exposed half
    # from intact stones in this same view, then check its blue color separately.
    if scale == 1:
        halves = [frame[i.y-9:i.y+10, i.x:i.x+10, 0] for i in icons
                  if i.kind == "Remnant" and i.confidence >= .82 and i.y+10 <= h and i.x+10 <= w]
        if len(halves) >= 3:
            template = np.median(halves, axis=0).astype(np.uint8)
            for u, v, score in peaks(channels[0], template, .74):
                u -= 5
                b, g, r, _ = cv.mean(region[v-6:v+6, u:u+7])
                if 135 < b < 218 and b > r+38 and b > g+14:
                    icons.append(Icon("Remnant", u+x0, v+y0, min(.75, score)))
    icons.extend(_currency_icons(region, channels, scale, x0, y0))
    result = []
    for icon in sorted(icons, key=lambda a: -a.confidence):
        if all(math.hypot(i.x-icon.x, i.y-icon.y) > 11*scale for i in result):
            result.append(icon)
    return result


def _glyph(tile):
    green = tile[:, :, 1]
    # Purple socket rims are bright blue in this channel, even on empty slots.
    blue = cv.inRange(tile[:, :, 0], 135, 255)
    if cv.countNonZero(blue) < 110 or cv.countNonZero(blue[17:-17, 17:-17]) < 45:
        empty = cv.resize(green, (27, 27), interpolation=cv.INTER_AREA)
        if cv.minMaxLoc(cv.matchTemplate(empty, FEATURES["empty"], cv.TM_CCOEFF_NORMED))[1] > .50:
            return ""
        return None
    scores = {}
    for size in (28, 30, 32):
        picture = cv.resize(green, (size, size), interpolation=cv.INTER_AREA)
        for name, glyph in GLYPHS.items():
            score = cv.minMaxLoc(cv.matchTemplate(picture, glyph, cv.TM_CCOEFF_NORMED))[1]
            scores[name] = max(score, scores.get(name, 0))
    first, second = sorted(scores, key=scores.get, reverse=True)[:2]
    if scores[first] > .65 and scores[first] - scores[second] > .065:
        return first
    return None


def _gold_frame(tile):
    # Only the crest above the socket matters. An Opulent glyph is gold too.
    b, g, r = cv.split(tile[:12, 10:-10])
    warm = (cv.subtract(r, b) > 31) & (r > 108) & (g > 80)
    return int(warm.sum()) if warm[:10, 14:34].sum() >= 56 else 0


def rune_bars(frame):
    """Find the recipe button, then read sockets to its left at fixed UI spacing."""
    template = cv.resize(FEATURES["book"], (30, 30))
    result = []
    for x, y, _ in peaks(frame[:, :, 1], template, .825, limit=12):
        if not 35 <= y < frame.shape[0] - 34:
            continue
        slots, gold = [], []
        for j in range(1, 11):
            u = round(x - 2 - j * 76.0)
            if u < 34:
                break
            tile = frame[y-34:y+34, u-34:u+34]
            glyph = _glyph(tile)
            if glyph is None:
                break
            slots.append(glyph)
            gold.append(_gold_frame(tile))
        if len(slots) >= 2 and any(slots):
            crests = [i for i, strength in enumerate(reversed(gold)) if strength >= 110]
            if len(crests) > 2:
                crests = []
            first, second = (crests + [-1, -1])[:2]
            result.append(Bar(x-2-38*(len(slots)+1), y, tuple(reversed(slots)), first, second))
    return result


@lru_cache(maxsize=1)
def tesseract():
    if getattr(sys, "frozen", False):
        engine = ROOT / "ocr" / "tesseract.exe"
        if engine.is_file() and (engine.parent / "tessdata" / "eng.traineddata").is_file():
            return str(engine)
        return None
    fallback = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    return shutil.which("tesseract") or (str(fallback) if fallback.is_file() else None)


def _read_text(engine, image, mode, *options):
    # Relative language paths also work under Windows accounts with accented names.
    packaged = getattr(sys, "frozen", False)
    data = ["--tessdata-dir", "tessdata"] if packaged else []
    return subprocess.run(
        [engine, "stdin", "stdout", *data, "-l", "eng", "--psm", mode, *options],
        cwd=Path(engine).parent if packaged else None, input=image, capture_output=True,
        timeout=7, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def charge_count(frame):
    """Read the number above the placement button at the standard HUD scale."""
    x = frame.shape[1]//2 + 434
    panel = frame[1234:1268, x-25:x+25]
    engine = tesseract()
    if not engine or panel.shape[:2] != (34, 50):
        return None
    gray = cv.cvtColor(panel, cv.COLOR_BGR2GRAY)
    if np.median(gray) > 25 or not 15 <= np.count_nonzero(gray > 140) <= 165:
        return None
    # Center the digits independently of HUD offsets. A two-digit counter
    # must not silently become a single digit when OCR drops the leading 1.
    mask = gray > 140
    columns = mask.any(axis=0)
    spans = np.flatnonzero(np.diff(np.r_[False, columns, False])).reshape(-1, 2)
    spans = [(a, b) for a, b in spans if b-a >= 2]
    if len(spans) not in (1, 2):
        return None
    left, right = spans[0][0], spans[-1][1]
    rows = np.flatnonzero(mask[:, left:right].any(axis=1))
    glyphs = gray[rows[0]:rows[-1]+1, left:right]
    if not 8 <= glyphs.shape[0] <= 23 or right-left > 28:
        return None
    dy, dx, mode = (6, 6, "7") if len(spans) == 2 else (4, 3, "8")
    ink = np.full((glyphs.shape[0]+2*dy, glyphs.shape[1]+2*dx), 255, np.uint8)
    ink[dy:-dy, dx:-dx] = cv.threshold(glyphs, 140, 255, cv.THRESH_BINARY_INV)[1]
    bitmap = cv.imencode(".png", cv.resize(ink, None, fx=3, fy=3))[1]
    try:
        result = _read_text(engine, bitmap.tobytes(), mode, "-c", "tessedit_char_whitelist=0123456789")
    except (OSError, subprocess.SubprocessError):
        return None
    digits = result.strip()
    if digits.isdigit() and len(digits) == len(spans) and 1 <= int(digits) <= 40:
        return int(digits)
    return None


def parchment(frame):
    """Extract aligned pale rows from the English Runeshape Combinations panel."""
    panel = frame[:1060, :760]
    gray = cv.cvtColor(panel, cv.COLOR_BGR2GRAY)
    b, _, r = cv.split(panel)
    for level in (137, 88):
        mask = ((gray > level) & (r > b) & (cv.subtract(r, b) < 85)).astype(np.uint8)
        solid = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((3, 25), np.uint8))
        # A thin seam can split a wrapped recipe between its runes and its reward.
        active = (solid.sum(axis=1) > 460).astype(np.uint8)
        active = cv.morphologyEx(active, cv.MORPH_CLOSE, np.ones((3, 1), np.uint8)).ravel()
        spans = np.flatnonzero(np.diff(np.r_[False, active, False])).reshape(-1, 2)
        rows = []
        next_top = 201 if abs(frame.shape[0]-1440) <= 3 else None
        blank = np.full((44, 80), 255, np.uint8)
        for y, z in spans:
            if not 39 <= z-y <= 107 or z < 47:
                continue
            columns = solid[y:z].mean(axis=0) > .60
            runs = np.flatnonzero(np.diff(np.r_[False, columns, False])).reshape(-1, 2)
            if not len(runs):
                continue
            start, end = max(runs, key=lambda span: span[1]-span[0])
            if end - start < 555 or not 625 <= end <= 745:
                continue
            if gray[max(0,y-6):y, start:end].mean() > level*.97:
                continue
            right = int(end)-1
            # Long recipes wrap onto two lines. Short ones share a row with the glyphs.
            left = max(0, right-648)
            if z-y < 75:
                dark = (gray[y:z, left:right-40] < level*.79).sum(axis=0)
                strokes = np.flatnonzero(dark > (z-y)*.57)
                if strokes.size:
                    left += int(strokes[-1]) + 3
            # At 1440p a standard row takes 63 pixels, including its gutter.
            # Measure from the previous bottom since long recipes can wrap.
            if next_top is not None:
                gap = y - next_top
                missing = round(gap / 63)
                if missing > 0 and abs(gap - missing*63) <= 5:
                    rows.extend([blank]*missing)
            next_top = z+11
            rows.append(gray[z-46:z-2, left:right-4].copy() if right-left >= 80 else blank)
        if rows:
            return rows
    return []


def ocr_rows(rows):
    engine = tesseract()
    if not engine or not rows:
        return ()
    stride, scale = 64, 2
    sheet = np.full((len(rows)*stride, 700), 255, np.uint8)
    for i, line in enumerate(rows):
        ink = np.where(line < np.median(line)*.62, 0, 255).astype(np.uint8)
        # A blurred socket rim can leave one glyph before the right-aligned name.
        columns = np.flatnonzero((ink == 0).any(axis=0))
        gaps = np.flatnonzero(np.diff(columns) > 48)
        if gaps.size and columns[gaps[-1]] < 76 and columns[-1] - columns[gaps[-1]+1] >= 60:
            ink[:, :columns[gaps[-1]]+1] = 255
        top = i*stride+10
        sheet[top:top+len(ink), 14:14+ink.shape[1]] = ink
    bitmap = cv.imencode(".png", cv.resize(sheet, None, fx=scale, fy=scale, interpolation=cv.INTER_CUBIC))[1]
    result = _read_text(engine, bitmap.tobytes(), "6", "-c", "tessedit_create_tsv=1")
    # Tesseract can skip a line entirely. Match words to the original panel
    # by height on the sheet so a missed reward never renumbers the rest.
    words = [[] for _ in rows]
    for line in result.decode("utf-8", "replace").splitlines():
        fields = line.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5":
            continue
        try:
            left, top, _, height = map(int, fields[6:10])
        except ValueError:
            continue
        index = (top + height//2) // (stride*scale)
        if 0 <= index < len(rows):
            words[index].append((left, fields[11]))
    offers = []
    for number, line in enumerate(words, 1):
        reward = read_reward(" ".join(text for _, text in sorted(line)))
        if reward:
            offers.append(replace(reward, row=number))
    return tuple(offers)
