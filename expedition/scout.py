import base64
import json
import math
import statistics
import subprocess
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import cv2 as cv
import numpy as np

from .mosaic import map_bounds, map_piece, stitch
from .planner import CURRENCY, KINDS, RUNE_WEIGHT, Marker, Profit, Settings
from .render import View, names
from .rewards import Reward
from .terrain import Terrain
from .vision import Icon, charge_count, minimap_icons, ocr_rows, parchment, player_crosses, rune_bars


def shift_votes(known, visible, scale=1):
    """Group pairs of like icons by their map displacement."""
    shifts = defaultdict(list)
    for i, a in enumerate(known):
        for j, b in enumerate(visible):
            if a.kind != b.kind:
                continue
            dx, dy = a.x-b.x*scale, a.y-b.y*scale
            # Offset bins overlap so a one pixel shift at a boundary still agrees.
            for d in (0, 3):
                for e in (0, 3):
                    shifts[d, e, (dx+d)//6, (dy+e)//6].append((dx, dy, a.kind, i, j))
    return shifts.values()


def translation(known, visible):
    """Vote on map translation using pairs of like icons, ignoring the moving world."""
    shifts = shift_votes(known, visible)
    if not shifts:
        return None
    group = max(shifts, key=lambda xs: (len(xs), len({x[2] for x in xs})))
    if len(group) < 2:
        return None
    shift = tuple(round(statistics.median(v[k] for v in group)) for k in (0, 1))
    if len(group) == 2 and not any(g[2] == "Start" for g in group):
        if any(len(s) >= 2 and math.dist(shift, s[0][:2]) > 6 for s in shifts):
            return None
    return shift


def match_landmarks(known, visible, pixel_scale, minimum=3):
    """Map recorded points to the normalized game frame. Reject ambiguous matches."""
    # Full frames use 1440p map units. Snipped maps can have native pixel coordinates.
    best, views = minimum, []
    for scale in dict.fromkeys((1, 1 / pixel_scale)):
        for group in shift_votes(visible, known, scale):
            if len(group) < best:
                continue
            count = min(len({row[3] for row in group}), len({row[4] for row in group}))
            if count < best:
                continue
            dx, dy = (statistics.median(row[k] for row in group) for k in (0, 1))
            if count > best:
                best, views = count, []
            views.append(View(scale, dx, dy))
    if not views:
        return None
    first = views[0]
    for view in views[1:]:
        for icon in known:
            point = icon.x, icon.y
            if math.dist(first.screen(point), view.screen(point)) > 6:
                return None
    return first


def estimate_bar_position(bar, width, zoom=1.0, *, player=None):
    # Panning moves the orange X on the Tab map. The character and rune bar
    # in the world view stay put, so only the map origin changes.
    px, py = player or (width/2, 700)
    return (px + (bar.x-width/2)*.087*zoom, py + (bar.y+240-700)*.107*zoom)


def nearest(markers, point, limit=32):
    distances = sorted((math.dist(m.pos, point), i) for i, m in enumerate(markers)
                       if m.kind == "Remnant")
    if not distances or distances[0][0] > limit:
        return None
    if len(distances) > 1 and distances[1][0] < distances[0][0]+8:
        return None
    return distances[0][1]


def _matches_rune_scan(previous, offers):
    if set(previous).intersection(offers):
        return True
    # Older maps saved the rune sequence but used generic names for uniques.
    return any(old.name in ("Unique", "Rare Unique", "Very Rare Unique") and old.runes
               and old.runes == new.runes and old.count == new.count
               for old in previous for new in offers)


def analyze_frame(frame):
    """Keep native map crops at their original scale. Normalize full game views."""
    h, w = frame.shape[:2]
    widescreen = w >= h*1.7 or abs(w/h-1.6) < .012
    cropped = not widescreen or h < 680
    raw_icons = minimap_icons(frame, crop=False) if cropped and h <= 1440 else []
    raw_rows = parchment(frame) if cropped else []
    native_crop = bool(raw_rows or sum(i.kind == "Remnant" for i in raw_icons) >= 2
                       or len(raw_icons) >= 3 or (h < 480 and raw_icons))
    if not native_crop and abs(h-1440) > 3:
        frame = cv.resize(frame, (max(1, round(w*1440/h)), 1440), interpolation=cv.INTER_LINEAR)
    rows = raw_rows if native_crop else parchment(frame)
    icons = raw_icons if native_crop else minimap_icons(frame)
    # Bright terrain can resemble a parchment row. An opaque reward panel
    # would hide the map icons underneath it.
    if rows and sum(i.kind in ("Chest", "Gold", "Remnant") and i.x < 750 and i.y < 1030 for i in icons) >= 3:
        rows = []
    if rows:
        icons = [icon for icon in icons if icon.x > 775 or icon.y > 1050]
    return frame, icons, rows, native_crop


@dataclass
class Survey:
    markers: list[Marker] = field(default_factory=list)
    start: tuple[float, float] | None = None
    frames: int = 0
    skipped: int = 0
    panels: int = 0
    charges: int | None = None
    unmatched: list[tuple[Reward, ...]] = field(default_factory=list)
    background: np.ndarray | None = None
    origin: tuple[int, int] = (0, 0)
    saved_centers: tuple = ()
    _best_view: int = 0
    _weight: np.ndarray | None = None
    composite: bool = False
    start_mismatch: bool = False
    last_shift: tuple[int, int] = (0, 0)
    map_zoom: float = 1.0
    last_bar: int | None = None
    error: str = ""
    scout_note: str = ""
    _previous_panel: bytes = b""
    _last_offers: tuple[Reward, ...] = ()
    terrain: Terrain | None = None

    @property
    def walls(self):
        return self.terrain.walls if self.terrain else ()

    def set_walls(self, walls):
        previous = self.terrain
        if previous is None or previous.source == "Sketch":
            points = [m.pos for m in self.markers]
            if self.start:
                points.append(self.start)
            updated = Terrain.sketch(points, walls)
        else:
            updated = previous.with_walls(walls)
        if (self.start and updated and not updated.allows(self.start)
                and (previous is None or previous.allows(self.start))):
            raise ValueError("That wall covers START. Draw around the detonator or move START first.")
        self.terrain = updated

    def scan_terrain(self):
        previous = self.terrain
        self.terrain = Terrain.scan(self.background, self.origin, self.markers, self.start)
        if previous and self.terrain:
            if previous.source == "Manual":
                self.terrain.retain_edits(previous)
            self.terrain = self.terrain.with_walls(previous.walls)

    def landmarks(self):
        icons = [Icon(m.kind, *m.pos, 1) for m in self.markers]
        if self.start:
            icons.append(Icon("Start", *self.start, 1))
        return icons

    def set_detonator(self, point):
        self.start = point
        self.start_mismatch = False

    def merge(self, icons, shift):
        for icon in icons:
            point = (icon.x+shift[0], icon.y+shift[1])
            if icon.kind == "Start":
                if self.start is None:
                    self.start = point
                elif math.dist(self.start, point) > 15:
                    self.start_mismatch = True
                continue
            existing = next((m for m in self.markers if math.dist(m.pos, point) <= 10), None)
            if existing is None:
                self.markers.append(Marker(point, icon.kind))
            elif (icon.kind == "Gold" and existing.kind == "Chest" and existing.source == "Map"
                  and icon.confidence >= .8):
                existing.kind = "Gold"

    def rescan_currency(self):
        """Find chests on a saved screenshot without moving the route or reading new rewards."""
        if self.background is None:
            raise ValueError("This map has no screenshot. Paste one or add the original views first.")
        image = self.background[:, :, ::-1].copy()
        icons = minimap_icons(image, crop=False)
        self.merge((i for i in icons if i.kind in CURRENCY), self.origin)

    def set_map_image(self, frame):
        """Register a clean Tab map under an existing route without changing its coordinates."""
        if not self.markers and self.start is None:
            self.process(frame)
            if self.background is None:
                self.background = frame[:, :, ::-1].copy()
                self.origin = (0, 0)
            return
        picture, icons, rows, native_crop = analyze_frame(frame)
        known = self.landmarks()
        shift = translation(known, icons)
        if rows or shift is None or sum(any(
                a.kind == b.kind and math.hypot(a.x-b.x-shift[0], a.y-b.y-shift[1]) <= 6
                for a in known) for b in icons) < 3:
            raise ValueError("Cannot match this screenshot. Use the same map zoom and include at least three shared icons.")
        observed = next(((i.x+shift[0], i.y+shift[1]) for i in icons if i.kind == "Start"), None)
        self.start_mismatch = bool(observed and self.start and math.dist(self.start, observed) > 15)
        if self.start is None:
            self.start = observed
        # A dedicated background replaces the view. Only map recording extends the mosaic.
        self.background = self._weight = None
        self._background(picture, shift, 10000, native_crop, [], icons)

    def _background(self, frame, shift, score, native_crop, bars, icons, new_points=()):
        points = [m.pos for m in self.markers]
        if self.start:
            points.append(self.start)
        piece = map_piece(frame, shift, native_crop, points, bars, [(i.x, i.y) for i in icons],
                          trim=self.start is not None)
        if self.background is not None and new_points:
            # Reveal newly discovered icons even if the previous view was sharper.
            self._weight = (np.full(self.background.shape[:2], 255, np.uint8)
                            if self._weight is None else self._weight.copy())
            for x, y in new_points:
                cv.circle(self._weight, (x-self.origin[0], y-self.origin[1]), 12, 0, -1)
        self.background, self.origin, self._weight = stitch(
            self.background, self.origin, self._weight, piece, score > self._best_view)
        self._best_view = max(score, self._best_view)
        self.composite = True

    def _read_panel(self, rows):
        if not rows:
            self._previous_panel = b""
            return ()
        signature = tuple(r.shape[1]//6 for r in rows)
        sample = np.vstack([cv.resize(r, (80, 8), interpolation=cv.INTER_AREA) for r in rows])
        fingerprint = bytes(signature) + (sample < np.median(sample)*.82).tobytes()
        if fingerprint != self._previous_panel:
            try:
                self._last_offers = ocr_rows(rows)
            except (OSError, subprocess.SubprocessError):
                self.error = "OCR failed. Check Tesseract or enter the reward manually."
                self._last_offers = ()
            self._previous_panel = fingerprint
            self.panels += bool(self._last_offers)
        return self._last_offers

    def _record_view(self, frame, icons, rows, native_crop, bars, prior):
        shift = translation(prior, icons) if prior else (0, 0)
        aligned = shift is not None and (len(icons) >= 2 or any(i.kind == "Remnant" for i in icons))
        if not prior and len(icons) == 1 and icons[0].kind in CURRENCY:
            aligned = True
        if not aligned:
            return None
        self.last_shift = shift
        if not native_crop and self.charges is None and self.frames - self.skipped <= 3:
            self.charges = charge_count(frame)
        known = len(self.markers)
        had_start = self.start is not None
        self.merge(icons, shift)
        if not rows:
            added = [m.pos for m in self.markers[known:]]
            if self.start and not had_start:
                added.append(self.start)
            self._background(frame, shift, len(icons) - 5*len(bars), native_crop, bars, icons, added)
        return View(1, -shift[0], -shift[1])

    def process(self, frame, *, scout_only=False):
        self.frames += 1
        self.scout_note = ""
        height = frame.shape[0] if scout_only else None
        frame, icons, rows, native_crop = analyze_frame(frame)
        w = frame.shape[1]
        offers = self._read_panel(rows)
        bars = [] if native_crop else rune_bars(frame)
        if bars:
            # A blue socket on the opaque recipe strip can resemble half a map icon.
            icons = [icon for icon in icons if not any(
                abs(icon.y-bar.y) <= 32 and abs(icon.x-bar.x) <= 38*len(bar.slots)
                for bar in bars)]
        prior = self.landmarks()
        minimum = 2 if len(prior) == 2 else 3
        if scout_only:
            # Project observations back onto the fixed map. Never add, move or reclassify landmarks.
            pixel_scale = height / frame.shape[0]
            view = match_landmarks(prior, icons, pixel_scale, minimum)
        else:
            view = self._record_view(frame, icons, rows, native_crop, bars, prior)
        if view is None:
            self.skipped += 1
            if scout_only and (not rows or len(icons) >= minimum):
                self.last_bar = None
                self.scout_note = "No map match. Use the same Tab zoom and show three recorded icons."
            if not offers and not rows:
                self.last_bar = None
                return

        crosses = player_crosses(frame) if view and not native_crop and (bars or offers) else []
        if len(crosses) > 1:
            self.last_bar = None
            self.scout_note = "Multiple player markers. Recenter the Tab map and try again."
            if offers and offers not in self.unmatched:
                self.unmatched.append(offers)
            return
        player = crosses[0] if crosses else (w/2, 700)

        def locate(x, y, limit):
            index = nearest(self.markers, view.world(x, y), limit / view.scale)
            if scout_only and index is not None:
                # An unrecorded remnant may be closer than the nearest saved one.
                distance = math.dist(view.screen(self.markers[index].pos), (x, y))
                if any(i.kind == "Remnant" and math.hypot(i.x-x, i.y-y) + 8 < distance for i in icons):
                    return None
            return index

        candidates = []
        missing_bar = False
        if view is not None:
            for bar in bars:
                x, y = estimate_bar_position(bar, w, self.map_zoom, player=player)
                distance = math.dist((x, y), player)
                index = locate(x, y, 32)
                if index is None:
                    if scout_only and distance < 52:
                        missing_bar = True
                        self.scout_note = ("No matching remnant. Check the marker or add it manually." if crosses
                                           else "No matching remnant. Recenter Tab or show the orange player X.")
                    continue
                m = self.markers[index]
                if len(bar.slots) >= len(m.slots):
                    if bar.selected and (m.source not in ("OCR", "Manual") or not m.offers):
                        m.offers, m.source = bar.selected, "Runes"
                    if not m.slots or sum(map(bool, bar.slots)) >= sum(map(bool, m.slots)):
                        m.slots = bar.slots
                    if bar.crown >= 0 and (m.second_crown < 0 or bar.second_crown >= 0):
                        m.crown, m.second_crown = bar.crown, bar.second_crown
                candidates.append((distance, index, bar.selected))
        if offers:
            if native_crop:
                target = None
            elif view is None:
                target = self.last_bar
            else:
                target = locate(*player, 55)
                matching = {i for _, i, selected in candidates if any(o in offers for o in selected)}
                if len(matching) == 1:
                    target = matching.pop()
                elif missing_bar:
                    target = None
                elif len(candidates) == 1 and candidates[0][0] <= 65:
                    target = candidates[0][1]
                elif candidates and target not in {i for _, i, _ in candidates}:
                    target = None
            if target is not None:
                m = self.markers[target]
                if m.offers and (m.source == "Manual" or
                                 (m.source == "Runes" and not _matches_rune_scan(m.offers, offers))):
                    target = None
            if target is None:
                if offers not in self.unmatched:
                    self.unmatched.append(offers)
            else:
                marker = self.markers[target]
                if marker.source != "OCR" or len(offers) >= len(marker.offers):
                    marker.offers, marker.source = offers, "OCR"
                if offers in self.unmatched:
                    self.unmatched.remove(offers)
        else:
            target = None
        if not rows or bars:
            nearby = sorted((d, i) for d, i, _ in candidates if d < 52)
            self.last_bar = nearby[0][1] if not missing_bar and nearby and (
                len(nearby) == 1 or nearby[1][0] > nearby[0][0]+8) else None
        if scout_only and not self.scout_note:
            self.scout_note = self._scout_feedback(target, rows, offers)

    def _scout_feedback(self, target, rows, offers):
        if rows and not offers:
            return "Could not read the rewards. Show the full English list and try again."
        if offers and target is None:
            return "Reward list unassigned. Show the rune bar and your orange X, then try again."
        index = target if offers else self.last_bar
        if index is None:
            return "No clear rune bar nearby. Move closer and keep the cursor off the sockets."
        marker = self.markers[index]
        parts = [names(self.markers)[index]]
        if offers:
            parts.append(f"{len(offers)}/{len(rows)} rewards read")
        if marker.crown >= 0:
            slots = [str(n+1) for n in (marker.crown, marker.second_crown) if n >= 0]
            parts.append("Gold " + ("slots " if len(slots) > 1 else "slot ") + ", ".join(slots))
        if marker.needs_scout:
            if not marker.marked:
                parts.append("Check the gold borders with the list closed")
            elif not rows:
                parts.append("Open the reward list and press F7")
            else:
                parts.append("Check the gold slots in Edit")
        elif not offers:
            parts.append("Rune bar read")
        return " · ".join(parts) + "."

    def save(self, path, settings, route=None, include_image=False):
        options = asdict(replace(settings, terrain=None))
        del options["terrain"]
        data = {"version": 1, "start": self.start, "settings": options,
                "markers": [asdict(m) for m in self.markers],
                "unmatched": [[asdict(o) for o in group] for group in self.unmatched]}
        if self.terrain:
            data["terrain"] = self.terrain.save()
        if route:
            data["centers"] = route.centers
        if include_image and self.background is not None:
            image = cv.imencode(".png", self.background[:, :, ::-1])[1]
            data["map_png"] = base64.b64encode(image).decode("ascii")
            data["origin"] = self.origin
            data["composite"] = self.composite
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path, default_profit=Profit()):
        data = json.loads(Path(path).read_text("utf-8"))
        if data.get("version") != 1 or len(data["markers"]) > 300:
            raise ValueError("Unrecognized survey or too many markers.")

        def glyphs(values):
            if not isinstance(values, list) or len(values) > 10 or not all(isinstance(s, str) for s in values):
                raise ValueError("Invalid runeshape list.")
            return tuple(values)

        def rewards(rows):
            if any(not isinstance(o["name"], str) or type(o["count"]) is not int
                   or not 1 <= o["count"] <= 99 for o in rows):
                raise ValueError("Invalid reward name or quantity.")
            numbers = [o["row"] for o in rows if o.get("row") is not None]
            if any(type(n) is not int or not 1 <= n <= 99 for n in numbers) or numbers != sorted(set(numbers)):
                raise ValueError("Invalid reward row numbers.")
            return tuple(Reward(o["name"], o["count"], glyphs(o["runes"]), o.get("row")) for o in rows)

        def point(pair):
            x, y = map(float, pair)
            if not (abs(x) < 50000 and abs(y) < 50000):
                raise ValueError("Invalid map coordinates.")
            return x, y

        survey = cls(start=point(data["start"]) if data["start"] else None)
        for row in data["markers"]:
            row["pos"], row["slots"] = point(row["pos"]), glyphs(row["slots"])
            row["offers"] = rewards(row["offers"])
            if row.get("selected_reward") is not None:
                if row["kind"] != "Remnant" or not isinstance(row["selected_reward"], dict):
                    raise ValueError("Invalid manual reward.")
                row["selected_reward"] = rewards([row["selected_reward"]])[0]
            if row["kind"] not in KINDS or any(type(j) is not int or not -1 <= j < 10
                                               for j in (row["crown"], row.get("second_crown", -1))):
                raise ValueError("Unknown marker or invalid gold border.")
            if row.get("frames") is not None:
                frames = row["frames"] = glyphs(row["frames"])
                if len(frames) > 2 or any(x not in RUNE_WEIGHT and x != "Soul" and x not in {str(k) for k in range(1,11)}
                                          for x in frames):
                    raise ValueError("Invalid gold slot selection.")
            if row.get("slot_count") is not None and (type(row["slot_count"]) is not int
                                                       or not 1 <= row["slot_count"] <= 10):
                raise ValueError("Invalid remnant size.")
            if row.get("override") is not None and not 0 <= row["override"] <= 1e9:
                raise ValueError("Invalid marker score.")
            if row.get("value_ex") is not None and (type(row["value_ex"]) not in (int, float)
                                                     or not 0 <= row["value_ex"] <= 1e9):
                raise ValueError("Invalid marker value in ex.")
            survey.markers.append(Marker(**row))
        survey.unmatched = [rewards(rows) for rows in data.get("unmatched", [])]
        if "map_png" in data:
            raw = base64.b64decode(data["map_png"], validate=True)
            dimensions = (int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big"))
            if raw[:8] != b"\x89PNG\r\n\x1a\n" or not 1 <= math.prod(dimensions) <= 16_000_000:
                raise ValueError("Invalid screenshot dimensions.")
            image = cv.imdecode(np.frombuffer(raw, np.uint8), cv.IMREAD_COLOR)
            if image is None:
                raise ValueError("Damaged map screenshot.")
            survey.background = image[:, :, ::-1].copy()
            survey.origin = tuple(round(v) for v in point(data["origin"]))
            survey._best_view = 10000
            survey.composite = bool(data.get("composite"))
            # Earlier surveys included the entire union of the game windows.
            if not survey.composite and survey.markers and (dimensions[0] > 2560 or dimensions[1] > 1440):
                points = [m.pos for m in survey.markers] + ([survey.start] if survey.start else [])
                left, top, right, bottom = map_bounds(points)
                x, y = survey.origin
                a, b = max(0, left-x), max(0, top-y)
                c, d = min(dimensions[0], right-x), min(dimensions[1], bottom-y)
                if a < c and b < d:
                    survey.background = survey.background[b:d, a:c].copy()
                    survey.origin = (x+a, y+b)
                    survey.composite = True
        survey.saved_centers = tuple(point(p) for p in data.get("centers", []))
        if "terrain" in data:
            survey.terrain = Terrain.load(data["terrain"])
        elif survey.background is not None:
            survey.scan_terrain()
        settings = data["settings"]
        settings["terrain"] = survey.terrain
        settings["profit"] = Profit(**settings["profit"]) if "profit" in settings else default_profit
        return survey, Settings(**settings)


def file_frames(paths, stop):
    for path in paths:
        if stop.is_set():
            return
        if Path(path).suffix.lower() not in {".mp4", ".mkv", ".avi", ".mov", ".webm"}:
            frame = cv.imdecode(np.fromfile(path, dtype=np.uint8), cv.IMREAD_COLOR)
            if frame is None:
                raise ValueError(f"Cannot read {Path(path).name}.")
            yield frame
            continue
        video = cv.VideoCapture(str(path))
        try:
            if not video.isOpened():
                raise ValueError(f"Cannot open {Path(path).name}.")
            stride = max(1, round((video.get(cv.CAP_PROP_FPS) or 30)/2))
            i = 0
            while not stop.is_set() and video.grab():
                if i % stride == 0:
                    ok, frame = video.retrieve()
                    if ok:
                        yield frame
                i += 1
        finally:
            video.release()
