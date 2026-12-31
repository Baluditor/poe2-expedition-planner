"""Read the Tab map outline and keep charge centers and links on mapped ground."""
import base64
import math
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from functools import cached_property

import cv2 as cv
import numpy as np

from .mosaic import BACKGROUND, LIMIT, map_bounds


WALL_WIDTH = 8
Wall = tuple[tuple[int, int], ...]


def wall_stroke(points) -> Wall:
    """Keep corners in map coordinates and discard redundant mouse samples."""
    path = np.rint(points).astype(np.int32)
    simple = cv.approxPolyDP(path, .75, False).reshape(-1, 2)
    return tuple(map(tuple, simple.tolist()))


def wall_at(walls, point, tolerance):
    """Pick the nearest segment, preferring the latest stroke on a tie."""
    x, y = point
    result = None
    for i, wall in enumerate(walls):
        for (u, v), (a, b) in zip(wall, wall[1:]):
            dx, dy = a-u, b-v
            t = ((x-u)*dx+(y-v)*dy) / max(1, dx*dx+dy*dy)
            t = min(1, max(0, t))
            d = math.hypot(x-u-t*dx, y-v-t*dy)
            if d <= tolerance:
                result, tolerance = i, d
    return result


def _disk(radius):
    return cv.getStructuringElement(cv.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))


def _lines(rgb):
    # The lavender outline is blended over the world. On sand the red channel
    # can be brighter than the blue one, even on the same stretch of wall.
    r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
    blue = (b-g > 11) | ((b-g > 3) & (r > g+6) & (g > 95))
    edges = (blue & (g > 74) & (g < 173) & (b-g <= 51) & (r > g-14) &
             (r <= g+80) & (b > 108) & (b < 207)).astype(np.uint8)
    if not .0006 < cv.countNonZero(edges)/edges.size < .12:
        return None
    joined = cv.dilate(edges, _disk(2))
    _, labels, stats, _ = cv.connectedComponentsWithStats(joined)
    keep = (stats[:, cv.CC_STAT_AREA] >= 95).astype(np.uint8)
    keep[0] = 0
    return keep[labels]


def _outline(rgb, anchors, start):
    lines = _lines(rgb)
    if lines is None:
        return None
    # Map icons can match the outline color. They do not form walls.
    for point in anchors:
        cv.circle(lines, point, 12, 0, -1)
    if start:
        cv.circle(lines, start, 13, 0, -1)
    height, width = lines.shape
    for gap in (10, 14, 20, 28, 38):
        # Bridge gaps left by labels and icons. Exterior space touches the
        # image border. Interior islands don't connect to the playable area.
        spaces = 1 - cv.dilate(lines, _disk(gap))
        _, labels, stats, _ = cv.connectedComponentsWithStats(spaces, connectivity=4)
        x, y, w, h, area = stats.T
        inside = (x > 0) & (y > 0) & (x+w < width) & (y+h < height)
        k = np.argmax(np.where(inside, area, 0))
        if not k or area[k] < .05 * lines.size:
            continue
        ground = cv.dilate(np.uint8(labels == k), _disk(gap-7))
        near = cv.dilate(ground, _disk(18))
        def contains(p):
            x, y = p
            return 0 <= x < width and 0 <= y < height and near[y, x] != 0
        if start and not contains(start):
            continue
        if anchors and sum(map(contains, anchors)) < len(anchors)*.6:
            continue
        return ground
    return None


@dataclass(eq=False)
class Terrain:
    ground: np.ndarray
    origin: tuple[int, int]
    source: str = "Manual"
    walls: tuple[Wall, ...] = ()

    def copy(self):
        return replace(self, ground=self.ground.copy())

    def with_walls(self, walls):
        return replace(self, walls=tuple(walls))

    @classmethod
    def sketch(cls, points, walls):
        """Give a marker-only map room to route around the ends of its walls."""
        if not walls:
            return None
        x, y, u, v = map_bounds([*points, *(p for wall in walls for p in wall)], padding=224)
        if (u-x)*(v-y) > LIMIT:
            raise ValueError("This wall is too far from the map. Zoom in and draw closer to the markers.")
        return cls(np.ones((v-y, u-x), np.uint8), (x, y), "Sketch", walls)

    @cached_property
    def walkable(self):
        # Keep the outline and brush edits intact when a wall is removed.
        if not self.walls:
            return self.ground
        mask = self.ground.copy()
        paths = [np.int32(wall) - np.int32(self.origin) for wall in self.walls]
        cv.polylines(mask, paths, False, 0, WALL_WIDTH)
        return mask

    def retain_edits(self, old):
        # Extensions use the same world coordinates even when the image origin changes.
        dx, dy = old.origin[0]-self.origin[0], old.origin[1]-self.origin[1]
        x, y = max(dx, 0), max(dy, 0)
        u = min(self.ground.shape[1], dx + old.ground.shape[1])
        v = min(self.ground.shape[0], dy + old.ground.shape[0])
        if x < u and y < v:
            self.ground[y:v, x:u] = old.ground[y-dy:v-dy, x-dx:u-dx]
            self.__dict__.pop("walkable", None)
            self.source = "Manual"

    @classmethod
    def scan(cls, image, origin, markers, start):
        if image is None:
            return None
        def local(point):
            return round(point[0]-origin[0]), round(point[1]-origin[1])
        ground = _outline(image, [local(m.pos) for m in markers], local(start) if start else None)
        source = "Auto" if ground is not None else "Bounds"
        if ground is None:
            ground = np.ones(image.shape[:2], np.uint8)
        # Uniform gaps between stitched images have no map data.
        blank = cv.inRange(image, BACKGROUND, BACKGROUND)
        ground[cv.morphologyEx(blank, cv.MORPH_OPEN, _disk(4)) != 0] = 0
        return cls(ground, origin, source)

    def pixel(self, point):
        return round(point[0]-self.origin[0]), round(point[1]-self.origin[1])

    def allows(self, point):
        x, y = self.pixel(point)
        h, w = self.ground.shape
        return 0 <= x < w and 0 <= y < h and bool(self.walkable[y, x])

    def clear(self, a, b):
        """Check the link and its endpoints. The blast itself may extend over a wall."""
        x, y = self.pixel(a)
        u, v = self.pixel(b)
        left, top = min(x, u), min(y, v)
        right, bottom = max(x, u)+1, max(y, v)+1
        h, w = self.ground.shape
        if left < 0 or top < 0 or right > w or bottom > h:
            return False
        tile = self.walkable[top:bottom, left:right]
        if cv.countNonZero(tile) == tile.size:
            return True
        if not tile[y-top, x-left] or not tile[v-top, u-left]:
            return False
        line = np.zeros(tile.shape, np.uint8)
        cv.line(line, (x-left, y-top), (u-left, v-top), 1, lineType=cv.LINE_4)
        return cv.countNonZero(cv.subtract(line, tile)) == 0

    def paint(self, a, b, radius, allow):
        cv.line(self.ground, self.pixel(a), self.pixel(b), int(allow), 2*radius)
        self.__dict__.pop("walkable", None)
        self.source = "Manual"

    def clear_blocks(self):
        self.ground.fill(1)
        self.__dict__.pop("walkable", None)
        self.source = "Manual"

    def save(self):
        image = cv.imencode(".png", self.ground*255)[1]
        data = dict(origin=self.origin, source=self.source, png=base64.b64encode(image).decode("ascii"))
        if self.walls:
            data["walls"] = self.walls
        return data

    @classmethod
    def load(cls, data):
        if not isinstance(data, dict) or data.get("source") not in ("Auto", "Bounds", "Manual", "Sketch"):
            raise ValueError("Invalid terrain settings.")
        origin = data["origin"]
        if len(origin) != 2 or any(type(i) is not int or abs(i) > 10**7 for i in origin):
            raise ValueError("Invalid terrain origin.")
        raw = base64.b64decode(data["png"], validate=True)
        w, h = (int.from_bytes(raw[i:i+4], "big") for i in (16, 20))
        if raw[:8] != b"\x89PNG\r\n\x1a\n" or not 1 <= w*h <= LIMIT:
            raise ValueError("Invalid terrain dimensions.")
        image = cv.imdecode(np.frombuffer(raw, np.uint8), cv.IMREAD_GRAYSCALE)
        if image is None or image.shape != (h, w):
            raise ValueError("Damaged terrain mask.")
        walls = data.get("walls", [])
        if (not isinstance(walls, list) or any(not isinstance(line, list) or len(line) < 2 for line in walls)
                or sum(map(len, walls)) > 100_000 or
                any(not isinstance(p, list) or len(p) != 2 or
                    any(type(v) is not int or abs(v) > 10**7 for v in p)
                    for line in walls for p in line)):
            raise ValueError("Invalid wall coordinates.")
        return cls(np.uint8(image > 0), tuple(origin), data["source"],
                   tuple(tuple(map(tuple, line)) for line in walls))


class Detours:
    """Connect target placements through open patches when a straight link is blocked."""

    def __init__(self, terrain, nodes, start, reach, budget, forbidden):
        self.terrain = terrain
        self.nodes = list(nodes)
        self.reach = reach
        self.budget = budget
        self.neighbors = {}
        self.paths = {}
        h, w = terrain.ground.shape
        ox, oy = terrain.origin
        stride = max(1, round(reach*.38), math.ceil(math.sqrt(w*h / 4500)))
        distance = cv.distanceTransform(terrain.walkable, cv.DIST_L2, 3)
        for y in range(0, h, stride):
            for x in range(0, w, stride):
                if math.hypot(x+ox-start[0], y+oy-start[1]) > budget*reach+2*stride:
                    continue
                region = distance[y:y+stride, x:x+stride]
                _, room, _, (i, j) = cv.minMaxLoc(region)
                if room <= 0:
                    continue
                point = x+i+ox, y+j+oy
                if not forbidden(point):
                    self.nodes.append(point)
        self.cells = defaultdict(list)
        for i, point in enumerate(self.nodes):
            # A detonator may sit next to a marker set to Avoid. The first
            # link can start there, but a detour must not place a charge there.
            if point != start or not forbidden(point):
                self.cells[self.cell(point)].append(i)

    def cell(self, p):
        return math.floor(p[0]/self.reach), math.floor(p[1]/self.reach)

    def adjacent(self, i):
        if i not in self.neighbors:
            x, y = self.cell(self.nodes[i])
            row = []
            for u in range(x-1, x+2):
                for v in range(y-1, y+2):
                    for j in self.cells.get((u, v), ()):
                        if (j != i and math.dist(self.nodes[i], self.nodes[j]) <= self.reach
                                and self.terrain.clear(self.nodes[i], self.nodes[j])):
                            row.append(j)
            self.neighbors[i] = row
        return self.neighbors[i]

    def path(self, a, b):
        if a not in self.paths:
            previous = {a: None}
            queue = deque([(a, 0)])
            while queue:
                current, cost = queue.popleft()
                if cost >= self.budget:
                    continue
                for other in self.adjacent(current):
                    if other not in previous:
                        previous[other] = current
                        queue.append((other, cost+1))
            self.paths[a] = previous
        previous = self.paths[a]
        if b not in previous:
            return ()
        result = []
        while b != a:
            result.append(self.nodes[b])
            b = previous[b]
        return result[::-1]
