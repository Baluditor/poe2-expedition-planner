"""Match a route to a single Tab map view and draw a click-through guide."""
import math
import queue
import statistics
import threading

import cv2 as cv
from PIL import Image, ImageDraw

from .render import AQUA, BG, GOLD, PAPER, View, font, names, step_text
from .scout import shift_votes
from .vision import minimap_icons


def match_view(known, visible, pixel_scale):
    """Project survey coordinates into client pixels, or decline an ambiguous match."""
    # Full frames use 1440p map units. Snipped maps can have native pixel coordinates.
    best, views = 2, []
    for scale in dict.fromkeys((1, 1 / pixel_scale)):
        for group in shift_votes(visible, known, scale):
            if len(group) < max(3, best):
                continue
            count = min(len({row[3] for row in group}), len({row[4] for row in group}))
            if count < max(3, best):
                continue
            dx, dy = (statistics.median(row[k] for row in group) for k in (0, 1))
            if count > best:
                best, views = count, []
            views.append(View(scale * pixel_scale, dx * pixel_scale, dy * pixel_scale))
    if not views:
        return None
    first = views[0]
    for view in views[1:]:
        for icon in known:
            point = icon.x, icon.y
            if math.dist(first.screen(point), view.screen(point)) > 6 * pixel_scale:
                return None
    return first


def align_frame(known, frame):
    height, width = frame.shape[:2]
    scale = height / 1440 if abs(height - 1440) > 3 else 1
    if scale != 1:
        frame = cv.resize(frame, (round(width / scale), 1440), interpolation=cv.INTER_LINEAR)
    return match_view(known, minimap_icons(frame), scale)


def pin_view(start, cursor, height):
    scale = height / 1440
    return View(scale, cursor[0] - start[0]*scale, cursor[1] - start[1]*scale)


def _fit_route(points, width, height, margin):
    xs, ys = zip(*points)
    scale = min((width - 2*margin) / max(1, max(xs) - min(xs)),
                (height - 2*margin) / max(1, max(ys) - min(ys)))
    return View(scale, (width - (min(xs) + max(xs))*scale)/2,
                (height - (min(ys) + max(ys))*scale)/2)


def _route(draw, points, focus, unit, radius=None, landmarks=()):
    ink = "#05131a"
    mint = "#53ffda"
    line = max(2, round(2*unit))
    start, *centers = points
    indices = range(len(centers))
    if radius is not None and focus is not None:
        indices = range(max(0, focus-1), min(len(centers), focus+2))

    def disc(x, y, r, color, fill=None, width=2):
        draw.ellipse((x-r, y-r, x+r, y+r), outline=color, fill=fill, width=width)

    def stroke(a, b, color):
        draw.line([a, b], fill=ink, width=line+3)
        draw.line([a, b], fill=color, width=line)

    for i in indices:
        if radius is not None and focus is not None and i < focus:
            continue
        a, b = points[i], centers[i]
        color = GOLD if i == focus else mint if focus is None else "#91a8ba"
        stroke(a, b, color)
        dist = math.dist(a, b)
        if dist > 45*unit:
            x, y = (a[0]+b[0])/2, (a[1]+b[1])/2
            dx, dy = (b[0]-a[0])/dist, (b[1]-a[1])/dist
            for r, fill in ((7*unit, ink), (5*unit, color)):
                draw.polygon([(x+r*dx, y+r*dy), (x-r*dx+r*dy, y-r*dy-r*dx),
                              (x-r*dx-r*dy, y-r*dy+r*dx)], fill=fill)
    if radius is None or focus in (None, 0):
        x, y = start
        r = 9*unit
        disc(x, y, r+1, ink, width=line+3)
        disc(x, y, r, GOLD, width=line)
        draw.text((x, y-17*unit), "START", font=font(round(12*unit), True), fill=GOLD,
                  anchor="mm", stroke_width=2, stroke_fill=ink)
    labels = []
    active = None
    for i in indices:
        x, y = centers[i]
        color = GOLD if i == focus else mint if focus is None else "#b8cbd8"
        if radius is not None:
            if radius >= 5 and focus in (None, i):
                disc(x, y, radius+1, ink, width=line+2)
                disc(x, y, radius, color, width=line)
            # Leave the actual placement point visible under a small crosshair.
            gap = round(6*unit)
            stroke((x-gap, y), (x+gap, y), color)
            stroke((x, y-gap), (x, y+gap), color)
            r = round(12*unit)
            options = [(x+dx*r, y+dy*r) for dx, dy in ((1.35,-1.35), (-1.35,-1.35),
                                                        (1.35,1.35), (-1.35,1.35))]
            occupied = points + labels + list(landmarks)
            x, y = max(options, key=lambda p: min(math.dist(p, q) for q in occupied))
            labels.append((x, y))
        else:
            gap = min((math.dist((x,y), other) for j, other in enumerate(centers) if i != j),
                      default=100)
            r = max(8*unit, min(12*unit, gap*.47))
        if i != focus:
            disc(x, y, r, ink, color)
            draw.text((x, y-1), str(i+1), font=font(round(r+1), True), anchor="mm", fill=ink)
        else:
            active = (x, y, r)
    if active:
        x, y, r = active
        disc(x, y, r+2, ink, GOLD)
        draw.text((x, y-1), str(focus+1), font=font(round(r+2), True), anchor="mm", fill=ink)


def render_overlay(size, survey, route, radius, *, view=None, focus=None, notice=""):
    """Return a transparent layer and its offset inside the game client."""
    width, height = size
    unit = max(.88, min(2, height / 1080))
    def px(value):
        return round(value*unit)

    points = [survey.start, *route.centers]
    panel_width = px(360)
    chart = min(px(304), round(.37*height)) if view is None else 0
    panel_height = px(92 + (24 if focus is not None else 0)) + chart
    panel = Image.new("RGBA", (panel_width, panel_height))
    draw = ImageDraw.Draw(panel)
    draw.rounded_rectangle((0, 0, panel_width-1, panel_height-1), radius=px(12),
                           fill=(12, 21, 31, 232), outline="#467468", width=px(2))
    draw.text((px(16), px(22)), "Expedition", font=font(px(18), True), anchor="lm", fill=AQUA)
    count = len(route.steps)
    title = "1 charge" if count == 1 else f"{count} charges"
    if focus is not None:
        title = f"Step {focus+1} / {count}"
    draw.text((px(122), px(22)), title, font=font(px(16), True), anchor="lm", fill=PAPER)
    draw.text((px(343), px(22)), "F6  Hide", font=font(px(14), True), anchor="rm", fill=PAPER)
    draw.line((px(16), px(41), px(344), px(41)), fill="#384b5c", width=px(1))
    if view is None:
        fit = _fit_route(points, panel_width, chart, px(26))
        projected = [(x, y+px(43)) for x, y in map(fit.screen, points)]
        _route(draw, projected, focus, unit)
    if focus is not None:
        detail = step_text(route.steps[focus], survey, route, names(survey.markers))
        face = font(px(15), True)
        if face.getlength(detail) > px(326):
            detail = detail[:55]
            while face.getlength(detail+"…") > px(326):
                detail = detail[:-1]
            detail += "…"
        draw.text((px(16), chart+px(55)), detail, font=face, anchor="lm", fill=GOLD)
    hint = "F7  Read the Tab map once and align" if view is None else "Fixed on Tab map. Press F7 after moving."
    draw.text((px(16), panel_height-px(36)), notice or hint, font=font(px(14), True),
              anchor="lm", fill=GOLD if notice or view else AQUA)
    draw.text((px(16), panel_height-px(16)), "F9  Next       Shift+F9  Back       Home  All",
              font=font(px(14)), anchor="lm", fill="#c0cfde")
    margin, top = px(16), round(height*.135)
    if view is None:
        return panel, margin, top
    layer = Image.new("RGBA", size)
    projected = list(map(view.screen, points))
    landmarks = [view.screen(m.pos) for m in survey.markers]
    _route(ImageDraw.Draw(layer), projected, focus, unit, radius * view.scale, landmarks)

    def overlaps(left):
        return sum(left-20 < x < left+panel_width+20 and top-20 < y < top+panel_height+20
                   for x,y in projected)
    left = min((margin, width-margin-panel_width), key=overlaps)
    layer.alpha_composite(panel, (left, top))
    return layer, 0, 0


F6, F7, F9, SHIFT, HOME = 0x75, 0x76, 0x78, 0x10, 0x24


class GameOverlay:
    def __init__(self):
        from . import capture
        from .windows import OverlayWindow, cursor_position
        self.capture = capture
        self.cursor = cursor_position
        self.window = OverlayWindow()
        self.route = None
        self.client = None
        self.down = set()
        self.close()

    def _detach(self):
        self.window.hide()
        self.view = self.drawn = self.pending = None
        self.notice = ""
        self.requested = False

    def close(self):
        self.enabled = False
        self.focus = None
        self._detach()

    def set_route(self, route):
        if route is not self.route:
            self.close()
            self.route = route

    def toggle(self):
        if self.enabled:
            self.close()
        elif self.route:
            self.enabled = True

    def _match(self, known):
        client = self.client
        results = self.pending = queue.Queue()
        self.requested = False

        def work():
            try:
                frame = self.capture.snapshot(client)
                view = align_frame(known, frame) if frame is not None else None
                results.put((view, "" if view else "No match. Shift+F7 pins START at cursor."))
            except Exception:
                results.put((None, "Capture failed. Try windowed mode."))

        threading.Thread(target=work, daemon=True).start()

    def poll(self, survey, radius, circles):
        if not self.route:
            return
        client = self.capture.foreground()
        if client != self.client:
            self._detach()
            self.client = client
        if not client:
            return
        down = {code for code in (F6, F7, F9, HOME) if self.capture.held(code)}
        taps, self.down = down - self.down, down
        if F6 in taps:
            self.toggle()
        elif self.enabled and F7 in taps:
            if self.capture.held(SHIFT):
                self._detach()
                point = self.cursor(client)
                if point is None:
                    self.notice = "Point at START in PoE 2 and press Shift+F7."
                else:
                    self.view = pin_view(survey.start, point, client.height)
                    self.notice = "Pinned. Use Shift+F7 again after moving."
            elif not self.pending:
                # Give Windows one UI tick to remove the previous guide before capture.
                self._detach()
                self.requested = True
                return
        if not self.enabled:
            return
        if self.requested:
            self._match(survey.landmarks())
        if self.pending:
            try:
                self.view, self.notice = self.pending.get_nowait()
            except queue.Empty:
                return
            self.pending = None
        if F9 in taps:
            last = len(self.route.steps) - 1
            if self.capture.held(SHIFT):
                self.focus = last if self.focus is None else max(0, self.focus-1)
            else:
                self.focus = 0 if self.focus is None else min(last, self.focus+1)
        elif HOME in taps:
            self.focus = None
        key = self.view, self.focus, circles, self.notice
        if self.drawn != key:
            image, x, y = render_overlay((client.width, client.height), survey, self.route,
                                         radius if circles else 0, view=self.view,
                                         focus=self.focus, notice=self.notice)
            if self.capture.foreground() == client:
                self.window.show(client.left+x, client.top+y, image)
                self.drawn = key
            else:
                self._detach()
