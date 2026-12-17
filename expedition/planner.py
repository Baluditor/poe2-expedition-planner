import math
from dataclasses import dataclass
from functools import lru_cache

from .rewards import Reward


Point = tuple[float, float]
KINDS = {"Remnant": "Remnant", "Gold": "Rare currency", "Chest": "Currency",
         "Mystery": "Mystery chest", "X": "Special site", "Flag": "Runic monster"}
MODES = ("Remnant value", "Most remnants", "Most currency", "Priced items only", "Normal map")
CURRENCY = ("Chest", "Gold")
POINTS = {"Gold": 18, "Chest": 2, "Mystery": 1.5, "X": 0, "Flag": 1}
SLOT_POINTS = (0, 0, 1, 2, 4, 8, 12, 19, 30, 45, 70)
PROPAGATION = {"Power": 6, "Bond": 5, "Life": 3, "Death": 3, "Time": 3,
               "Earth": 2, "Soul": 2, "Oath": 2, "Sky": 2, "Rebirth": 2, "Opulent": 2}


@dataclass
class Marker:
    pos: Point
    kind: str = "Remnant"
    slots: tuple[str, ...] = ()
    crown: int = -1
    offers: tuple[Reward, ...] = ()
    source: str = "Map"
    override: float | None = None
    avoid: bool = False


@dataclass(frozen=True)
class Settings:
    count: int = 15
    reach: float = 112
    radius: float = 40
    mode: str = MODES[0]

    def __post_init__(self):
        if not (type(self.count) is int and 1 <= self.count <= 40
                and 1 <= self.reach <= 600 and 1 <= self.radius <= 400
                and self.mode in MODES):
            raise ValueError("Use 1 to 40 charges, reach 1 to 600 and radius 1 to 400.")


@dataclass(frozen=True)
class Pick:
    points: float
    offer: Reward | None = None
    price: float | None = None
    carry: str = ""


def pick(marker, prices, mode, later=0):
    """Score only one choice per remnant. The market quote never includes monster loot."""
    if marker.override is not None:
        return Pick(marker.override)
    strict = mode == "Priced items only"
    if marker.kind != "Remnant":
        if marker.kind == "Flag" and mode == "Normal map":
            return Pick(24)
        return Pick(0 if strict else POINTS[marker.kind])
    best = None
    for offer in marker.offers or (None,):
        runes = offer.runes if offer and offer.runes else marker.slots
        carry = runes[marker.crown] if 0 <= marker.crown < len(runes) else ""
        ex = offer.value(prices) if offer else None
        points = ex or 0
        if not strict:
            tier = SLOT_POINTS[len(runes)] if runes else 9
            points += tier if ex is None else tier * .35
            points += later * PROPAGATION.get(carry, 0)
        choice = Pick(points, offer, ex, carry)
        if best is None or (points, ex is not None) > (best.points, best.price is not None):
            best = choice
    return best


@dataclass(frozen=True)
class Step:
    pos: Point
    hits: tuple[int, ...]


@dataclass(frozen=True)
class Plan:
    steps: tuple[Step, ...]
    choices: dict[int, Pick]
    score: float
    remnants: int

    @property
    def priced_total(self):
        return sum(choice.price or 0 for choice in self.choices.values())

    @property
    def centers(self):
        return tuple(step.pos for step in self.steps)


def currency_counts(markers, route=None):
    """Return covered and detected counts for regular and rare currency."""
    hit = route.choices if route else {}
    return {kind: (sum(i in hit for i, m in enumerate(markers) if m.kind == kind),
                   sum(m.kind == kind for m in markers)) for kind in CURRENCY}


def evaluate_placements(start, markers, settings, prices, centers):
    """Check a chain drawn on the screenshot and score each target at its first hit."""
    if start is None:
        raise ValueError("Right-click the map to set the detonator first.")
    if len(centers) > settings.count:
        raise ValueError(f"All {settings.count} charges are in use.")
    steps = []
    seen = set()
    previous = start
    for number, center in enumerate(centers, 1):
        distance = math.dist(center, previous)
        if not math.isfinite(distance) or distance > settings.reach + 1e-6:
            origin = f"charge {number-1}" if number > 1 else "the start"
            raise ValueError(f"Charge {number} is {distance:.1f} px from {origin}. Reach is {settings.reach:g} px.")
        hits = tuple(i for i, marker in enumerate(markers) if i not in seen
                     and math.dist(center, marker.pos) <= settings.radius + 1e-7)
        if any(markers[i].avoid for i in hits):
            raise ValueError(f"Charge {number} would hit an excluded marker.")
        steps.append(Step(tuple(center), hits))
        seen.update(hits)
        previous = center
    choices, later = {}, 0
    for step in reversed(steps):
        for i in step.hits:
            choices[i] = pick(markers[i], prices, settings.mode, later)
        later += sum(markers[i].kind == "Remnant" for i in step.hits)
    return Plan(tuple(steps), choices, sum(p.points for p in choices.values()), later)


def count_bound(start, markers, settings):
    """Upper bound on coverage, even with arbitrary continuous placement centers."""
    points = [m.pos for m in markers if m.kind == "Remnant" and not m.avoid]
    n = len(points)
    if n > 13:
        return n
    r, link = settings.radius, settings.reach
    # Give each hop the best possible entry AND exit point on its two disks.
    # This relaxes the real problem, so the resulting charge cost is a lower bound.
    hops = [[max(0, math.ceil((math.dist(a, b)-2*r)/link-1e-10)) for b in points] for a in points]
    dp = [{} for _ in range(1 << n)]
    for i, p in enumerate(points):
        used = max(1, math.ceil((math.dist(start, p)-r)/link-1e-10))
        if used <= settings.count:
            dp[1 << i][i] = used
    best = 0
    for mask, ends in enumerate(dp):
        if not ends:
            continue
        best = max(best, mask.bit_count())
        for nxt in bits(((1 << n)-1) ^ mask):
            cost = min(used+hops[last][nxt] for last, used in ends.items())
            if cost <= settings.count:
                dp[mask | (1 << nxt)][nxt] = cost
    return best


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask -= bit


def _centers(start, targets, radius):
    # A placement between two markers may collect both. Include the two intersections
    # as well as their midpoint, since a third marker can lie off the center line.
    points = {}

    def add(x, y):
        points.setdefault((round(x, 2), round(y, 2)), (x, y))

    for i, (x, y) in enumerate(targets):
        add(x, y)
        for u, v in (start, *targets):
            d = math.hypot(u-x, v-y)
            if d > radius:
                # Keep the approach closest to each of six directions.
                angle = round(math.atan2(v-y, u-x)*3/math.pi)*math.pi/3
                add(x+radius*.97*math.cos(angle), y+radius*.97*math.sin(angle))
        for u, v in targets[:i]:
            d = math.hypot(u-x, v-y)
            if not 0 < d <= 2*radius:
                continue
            mx, my = (x+u)/2, (y+v)/2
            add(mx, my)
            h = math.sqrt(max(0, radius**2-d*d/4))*.97/d
            for sign in (-1, 1):
                add(mx+sign*h*(y-v), my+sign*h*(u-x))
    return list(points.values())


def plan(start: Point, markers: list[Marker], settings: Settings, prices, width=420):
    """Search chains of legal placements. A bounded beam keeps large maps interactive."""
    if len(markers) > 30:
        width = min(width, 120)
    rem = sum(1 << i for i, m in enumerate(markers) if m.kind == "Remnant")
    forbidden = sum(1 << i for i, m in enumerate(markers) if m.avoid)
    budget, radius, reach = settings.count, settings.radius, settings.reach
    prioritize_count = settings.mode == "Most remnants"
    prioritize_currency = settings.mode == "Most currency"
    coins = sum(1 << i for i, m in enumerate(markers) if m.kind in CURRENCY)
    rare = sum(1 << i for i, m in enumerate(markers) if m.kind == "Gold")
    count = rem.bit_count()
    options = [[pick(m, prices, settings.mode, later) for later in range(count+1)] for m in markers]
    valued = [m.pos for i, m in enumerate(markers)
              if not m.avoid and (options[i][-1].points or (prioritize_count and 1 << i & rem)
                                  or (prioritize_currency and 1 << i & coins))
              and math.dist(start, m.pos) <= budget*reach+radius]

    def coverage(p):
        return sum(1 << i for i, m in enumerate(markers) if math.dist(p, m.pos) <= radius+1e-7)

    nodes = _centers(start, valued, radius)
    # Include the exact approach from the detonator even for marginal one-step hits.
    for x, y in valued:
        d = math.dist(start, (x, y))
        if d > radius:
            nodes.append((x+(start[0]-x)*radius/d, y+(start[1]-y)*radius/d))
    masks = [coverage(pos) for pos in nodes]
    nodes.append(start)

    @lru_cache(maxsize=15000)
    def connection(a, b):
        p, q = nodes[a], nodes[b]
        cost = max(1, math.ceil(math.dist(p, q)/reach - 1e-10))
        if cost > budget:
            return ()
        line = []
        for j in range(1, cost+1):
            pos = (p[0]+(q[0]-p[0])*j/cost, p[1]+(q[1]-p[1])*j/cost)
            mask = masks[b] if j == cost else coverage(pos)
            if forbidden & mask:
                return ()
            line.append((pos, mask))
        return tuple(line)

    @lru_cache(maxsize=65000)
    def score(groups):
        later = 0
        total = 0.0
        for group in reversed(groups):
            for i in bits(group):
                total += options[i][later].points
            later += (group & rem).bit_count()
        return total

    def rank(mask, points):
        amount = (mask & rem).bit_count()
        if prioritize_currency:
            return ((mask & coins).bit_count(), (mask & rare).bit_count(), amount, round(points, 6))
        return (amount, points) if prioritize_count else (round(points, 6), amount)

    # One bucket per number of charges spent. A state ends at a sampled center and
    # remembers every collected marker. Bridge placements can also pick up rewards.
    buckets = [{} for _ in range(budget+1)]
    buckets[0][len(nodes)-1, 0] = (0, (), ())
    refine = coins and settings.mode != "Priced items only"
    finalists = {}
    for used, bucket in enumerate(buckets):
        states = sorted(bucket.items(), key=lambda item: rank(item[0][1], item[1][0]), reverse=True)
        bucket.clear()
        # A slightly lower scoring chain can have more room to reach nearby chests.
        # Compare different sets of hits, not just different endpoints on the same route.
        seen_masks = set()
        for (_, mask), (points, _, path) in states:
            if mask in seen_masks:
                continue
            seen_masks.add(mask)
            key = rank(mask, points), -used
            if mask not in finalists or key > finalists[mask][0]:
                finalists[mask] = (key, path)
            if not refine or len(seen_masks) == 12:
                break
        if used == budget:
            break
        kept, expanded = {}, 0
        for (a, mask), (points, groups, path) in states:
            # Keep some alternative endpoints without filling the beam with the same picks.
            if kept.get(mask, 0) >= 3:
                continue
            kept[mask] = kept.get(mask, 0)+1
            expanded += 1
            if expanded > width:
                break
            for b, dest in enumerate(masks):
                if not dest & ~mask or forbidden & dest:
                    continue
                line = connection(a, b)
                end = used + len(line)
                if not line or end > budget:
                    continue
                seen = mask
                extra = []
                for _, affected in line:
                    new = affected & ~seen
                    if new:
                        extra.append(new)
                    seen |= affected
                seq = groups + tuple(extra)
                total = score(seq)
                previous = buckets[end].get((b, seen))
                if previous is None or total > previous[0]:
                    buckets[end][b, seen] = (total, seq, path+line)

    def finish(path):
        seen = 0
        steps = []
        for pos, mask in path:
            steps.append(Step(pos, tuple(bits(mask & ~seen))))
            seen |= mask
        while steps and not steps[-1].hits:
            steps.pop()
        centered = _center_hits(start, steps, settings, markers)
        result = evaluate_placements(start, markers, settings, prices, [s.pos for s in centered])
        if refine and coins & ~seen:
            result = _extra_currency(start, markers, settings, prices, result)
        return result

    def final_rank(result):
        return rank(sum(1 << i for i in result.choices), result.score), -len(result.steps)

    shortlist = sorted(finalists.values(), key=lambda item: item[0], reverse=True)
    winner = max((finish(path) for _, path in shortlist[:12 if refine else 1]), key=final_rank)
    if refine:
        centers = _improve_clearance(start, markers, settings, winner)
        winner = evaluate_placements(start, markers, settings, prices, centers)
    return winner


def _improve_clearance(start, markers, settings, route):
    """Give tight placements a little room for rounding on the game map."""
    centers = [start, *route.centers]
    first = {i: k for k, step in enumerate(route.steps, 1) for i in step.hits}
    for delta in (4, 2, 1, .5, .25, .125):
        for k, step in enumerate(route.steps, 1):
            limits = [(centers[k-1], settings.reach)]
            if k+1 < len(centers):
                limits.append((centers[k+1], settings.reach))
            limits.extend((markers[i].pos, settings.radius) for i in step.hits)

            def clearance(p):
                return min(r-math.dist(p, q) for q, r in limits)

            x, y = centers[k]
            margin = clearance((x, y))
            if margin >= 3:
                continue
            for dx in (-delta, 0, delta):
                for dy in (-delta, 0, delta):
                    point = (x+dx, y+dy)
                    gap = clearance(point)
                    if gap > margin and not any(first.get(i, math.inf) > k and
                            math.dist(point, m.pos) <= settings.radius+1e-7
                            for i, m in enumerate(markers)):
                        centers[k], margin = point, gap
    return centers[1:]


def _intersections(a, ra, b, rb):
    d = math.dist(a, b)
    if d < 1e-8 or d > ra+rb or d < abs(ra-rb):
        return
    along = (ra*ra-rb*rb+d*d)/(2*d)
    across = math.sqrt(max(0, ra*ra-along*along))
    dx, dy = (b[0]-a[0])/d, (b[1]-a[1])/d
    for sign in (-1, 1):
        yield (a[0]+along*dx+sign*across*dy, a[1]+along*dy-sign*across*dx)


def _extra_currency(start, markers, settings, prices, result):
    """Shift a charge when a nearby chest fits without losing a pick or changing remnant order."""
    radius, reach = settings.radius, settings.reach
    count_first = settings.mode == "Most currency"
    for j in range(len(result.steps)):
        centers = list(result.centers)
        limits = [(centers[j-1] if j else start, reach)]
        if j+1 < len(centers):
            limits.append((centers[j+1], reach))
        limits.extend((markers[i].pos, radius) for i in result.steps[j].hits)
        extras = [i for i, m in enumerate(markers) if m.kind in CURRENCY and not m.avoid
                  and i not in result.choices and (count_first or m.override != 0)
                  and all(math.dist(m.pos, p) <= r+radius for p,r in limits)]
        if not extras:
            continue
        disks = limits + [(markers[i].pos, radius) for i in extras]
        candidates = [p for p,_ in disks]
        for k, (p, r) in enumerate(disks):
            for q, s in disks[:k]:
                candidates.extend(_intersections(p, r, q, s))
                # Aim inside both circles when the reach and blast radii differ.
                d = math.dist(p, q)
                if d > abs(r-s):
                    t = (d+r-s)/(2*d)
                    candidates.append((p[0]+t*(q[0]-p[0]), p[1]+t*(q[1]-p[1])))
        first = {i: k for k, step in enumerate(result.steps) for i in step.hits}
        best, move = (), None
        for point in candidates:
            if any(math.dist(point, p) > r+1e-7 for p,r in limits):
                continue
            gain = [i for i in extras if math.dist(markers[i].pos, point) <= radius+1e-7]
            if not gain or any((m.avoid or (m.kind == "Remnant" and first.get(i, math.inf) > j))
                               and math.dist(m.pos, point) <= radius+1e-7 for i,m in enumerate(markers)):
                continue
            score = sum(pick(markers[i], prices, settings.mode).points for i in gain)
            margin = min([r-math.dist(point, p) for p,r in limits]
                         + [radius-math.dist(point, markers[i].pos) for i in gain])
            rank = (len(gain) if count_first else 0, score, margin, -math.dist(centers[j], point))
            if rank > best:
                best, move = rank, point
        if move is not None:
            centers[j] = move
            result = evaluate_placements(start, markers, settings, prices, centers)
    return result


def _center_hits(start, steps, settings, markers):
    """Move edge hits inward where possible without changing the picks or their order."""
    points = [start] + [s.pos for s in steps]
    first = {i: k for k, s in enumerate(steps, 1) for i in s.hits}
    for _ in range(5):
        for k, step in enumerate(steps, 1):
            if not step.hits:
                if k == len(steps):
                    continue
                goals = (points[k-1], points[k+1])
            else:
                goals = [markers[i].pos for i in step.hits]
            x, y = points[k]
            gx = sum(g[0] for g in goals)/len(goals)
            gy = sum(g[1] for g in goals)/len(goals)
            for weight in (1, .5, .25, .125, .0625):
                p = (x+(gx-x)*weight, y+(gy-y)*weight)
                if math.dist(p, points[k-1]) > settings.reach:
                    continue
                if k < len(steps) and math.dist(p, points[k+1]) > settings.reach:
                    continue
                if any((math.dist(m.pos, p) <= settings.radius+1e-7) != (first.get(i) == k)
                       for i, m in enumerate(markers) if first.get(i, math.inf) >= k):
                    continue
                points[k] = p
                break
    return tuple(Step(points[k], s.hits) for k, s in enumerate(steps, 1))
