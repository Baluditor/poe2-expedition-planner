import math
from dataclasses import dataclass, field, replace
from functools import lru_cache

from .catalog import DEFAULTS
from .rewards import Reward
from .terrain import Detours, Terrain


Point = tuple[float, float]
KINDS = {"Remnant": "Remnant", "Gold": "Shiny currency chest", "Chest": "Currency chest",
         "Mystery": "Mystery chest", "X": "Special site", "Flag": "Runic monster"}
CHESTS = "Chest only"
MID = "Mid juiced propagation"
HIGH = "Max juiced propagation"
PROPAGATION_MODES = (MID, HIGH)
MODES = (CHESTS, *PROPAGATION_MODES)
LEGACY_MODES = {
    "Currency chests only": CHESTS, "Low · Chests": CHESTS, "Easy chests": CHESTS,
    "Most currency": CHESTS, "Mid · Runic rewards": MID, "Max profit": MID,
    "Priced items only": MID, "Remnant value": MID, "High · Rare monsters": HIGH,
    "Juiced remnants": HIGH, "Most remnants": HIGH, "Normal map": HIGH,
}
# Relative route priorities, not measured drop rates. A seven-rune pack gets double credit.
RUNE_WEIGHT = {"Opulent": 2, "Power": 1, "Death": 1, "Bond": 1,
               "Time": .5, "Oath": .5, "Rebirth": .5}
RUNE_BITS = {name: 1 << i for i, name in enumerate(RUNE_WEIGHT)}
WEIGHTS = tuple(sum(w for name, w in RUNE_WEIGHT.items() if mask & RUNE_BITS[name])
                for mask in range(1 << len(RUNE_BITS)))
CURRENCY = ("Chest", "Gold")
PACKS = ("Remnant", "Flag")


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
    value_ex: float | None = None
    second_crown: int = -1
    # A player can correct slot numbers or supply names without a readable rune bar.
    frames: tuple[str, ...] | None = None

    # A manual count also works when the screenshot only shows the Tab map.
    slot_count: int | None = None
    selected_reward: Reward | None = None

    @property
    def reward_options(self):
        return (self.selected_reward,) if self.selected_reward else self.offers

    @property
    def marked(self):
        if self.frames is not None:
            return self.frames
        return tuple(str(j+1) for j in (self.crown, self.second_crown) if j >= 0)

    def runes_for(self, offer=None):
        return offer.runes if offer and offer.runes else self.slots

    def size(self, offer=None):
        return self.slot_count or len(self.runes_for(offer))

    def bordered(self, offer=None):
        slots = self.runes_for(offer)
        for item in self.marked:
            if item.isdecimal():
                index = int(item)-1
                item = slots[index] if 0 <= index < len(slots) else ""
            yield item

    def transfers(self, offer=None):
        return tuple(dict.fromkeys(r for r in self.bordered(offer) if r in RUNE_WEIGHT))

    @property
    def needs_scout(self):
        if self.kind != "Remnant" or self.avoid or self.value_ex is not None:
            return False
        if not self.marked:
            return self.frames is None
        return not any(all(self.bordered(offer)) for offer in self.reward_options or (None,))


def scout_status(markers):
    targets = [i for i, m in enumerate(markers) if m.kind == "Remnant" and not m.avoid]
    missing = [i for i in targets if markers[i].needs_scout]
    return len(targets), missing


@dataclass(frozen=True)
class Profit:
    """Loot estimates in ex and the relative weight for shiny chests."""
    regular: float = DEFAULTS["profit"]["regular"]
    rare: float = DEFAULTS["profit"]["rare"]
    unread: float = DEFAULTS["profit"]["unread"]
    mystery: float = DEFAULTS["profit"]["mystery"]
    monster: float = DEFAULTS["profit"]["monster"]
    carry: float = DEFAULTS["profit"]["carry"]
    cost: float = DEFAULTS["profit"]["cost"]
    juiced_base: float = 3.0
    juiced_carry: float = 1.0
    shiny_weight: float = 3.5

    def __post_init__(self):
        if any(type(x) not in (int, float) or not 0 <= x <= 1e9 for x in vars(self).values()):
            raise ValueError("Use nonnegative amounts up to one billion ex.")
        if self.shiny_weight not in (3, 3.5, 4):
            raise ValueError("Choose a shiny chest weight of 3, 3.5 or 4.")


@dataclass(frozen=True)
class Settings:
    count: int = 15
    reach: float = 112
    radius: float = 40
    mode: str = CHESTS
    profit: Profit = Profit()
    terrain: Terrain | None = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if self.mode in LEGACY_MODES:
            object.__setattr__(self, "mode", LEGACY_MODES[self.mode])
        if not (type(self.count) is int and 1 <= self.count <= 40
                and 1 <= self.reach <= 600 and 1 <= self.radius <= 400
                and self.mode in MODES and isinstance(self.profit, Profit)):
            raise ValueError("Use 1 to 40 charges, reach 1 to 600 and radius 1 to 400.")


@dataclass(frozen=True)
class Pick:
    points: float
    offer: Reward | None = None
    price: float | None = None
    carry: str = ""
    bonus: float = 0
    manual: bool = False
    later: int = 0
    repeats: tuple[str, ...] = ()
    monster_loot: float = 0
    inherited: tuple[str, ...] = ()
    forgone_quote: float = 0
    keep: bool = False
    size: int = 0
    packs_after: int = 0


def _profit_options(marker, prices, mode, profit):
    """Choose one real stack per remnant. A fixed total replaces its own loot and transfer."""
    if marker.value_ex is not None:
        offer = marker.reward_options[0] if len(marker.reward_options) == 1 else None
        return [(Pick(marker.value_ex, offer, manual=True, size=marker.size(offer)), ())]
    if marker.kind != "Remnant":
        value = {"Gold": profit.rare, "Chest": profit.regular, "Mystery": profit.mystery,
                 "Flag": profit.monster, "X": 0}[marker.kind]
        return [(Pick(value), ())]

    base = profit.juiced_base if mode == HIGH else 0
    quotes = [(offer, offer.value(prices)) for offer in marker.reward_options]
    priced = any(price is not None for _, price in quotes)
    divine = prices.get("divineorb")
    options = []
    for offer, price in quotes or [(None, None)]:
        runes = marker.transfers(offer)
        keep = bool((offer and offer.name == "Divine Orb") or
                    (divine and price is not None and price >= divine))
        if price is None and priced and not runes and not keep:
            continue
        value = price if price is not None else (0 if priced else profit.unread)
        choice = Pick(value + base, offer, price, monster_loot=base, keep=keep, size=marker.size(offer))
        options.append((choice, runes))
    # Do not trade a known one-Divine stack for a cheaper recipe at the same stone.
    protected = [option for option in options if option[0].keep]
    return sorted(protected or options, key=lambda o: o[0].points, reverse=True)


def _rate(mode, profit):
    return profit.juiced_carry if mode == HIGH else profit.carry


def _rank(mode, units, local, value):
    # A large remnant with its own Opulent is a useful fallback at the end.
    value = round(value, 10)
    return (units, local, value) if mode == HIGH else (value, units, local)


def _mask(runes):
    return sum(RUNE_BITS.get(r, 0) for r in set(runes))


def _factor(size):
    return 2 if size >= 7 else 1


class ProfitChain:
    """Compare recipes for each blast order, sharing work between common prefixes."""

    def __init__(self, markers, prices, settings):
        self.mode = settings.mode
        self.rate = _rate(self.mode, settings.profit)
        self.options = [_profit_options(m, prices, self.mode, settings.profit) for m in markers]
        self.base = [row[0][0] for row in self.options]
        self.packs = sum(1 << i for i, m in enumerate(markers) if m.kind in PACKS)
        self.relevant = sum(1 << i for i, row in enumerate(self.options) if any(runes for _, runes in row))
        self.recipes = []
        for m, row in zip(markers, self.options):
            recipes = []
            for choice, runes in row:
                own = _mask(m.runes_for(choice.offer)) | _mask(runes)
                recipes.append((own, _mask(runes), _factor(choice.size), choice.points,
                                int(choice.size >= 8 and bool(own & RUNE_BITS["Opulent"]))))
            self.recipes.append(recipes)
        self.advance = lru_cache(maxsize=4096)(self._advance)
        self.paths = lru_cache(maxsize=12000)(self._paths)
        self.best = lru_cache(maxsize=24000)(self._best)

    def _advance(self, group, active):
        # Every pack in a blast inherits from the same previous blast. Merge new
        # runes only for the next blast, even if two sources are under one charge.
        states = {active: (0, 0, 0, ())}
        for i in bits(group):
            updated = {}
            for j, (own, outgoing, factor, points, opulent) in enumerate(self.recipes[i]):
                gain = WEIGHTS[active & ~own] * factor
                for mask, (units, local, value, path) in states.items():
                    new = mask | outgoing
                    candidate = (units + gain, local + opulent, value + points + gain*self.rate)
                    if new not in updated or _rank(self.mode, *candidate) > _rank(self.mode, *updated[new][:3]):
                        updated[new] = (*candidate, path + ((i, j),))
            states = updated
        return states

    def _paths(self, order):
        if not order:
            return {0: (0, 0, 0, ())}
        states = {}
        for active, (units, local, value, path) in self.paths(order[:-1]).items():
            for new, (gain, opulent, points, picks) in self.advance(order[-1], active).items():
                candidate = units + gain, local + opulent, value + points
                if new not in states or _rank(self.mode, *candidate) > _rank(self.mode, *states[new][:3]):
                    states[new] = (*candidate, path + picks)
        return states

    def _best(self, order):
        entries = self.paths(order).values()
        winner = max(entries, key=lambda e: _rank(self.mode, *e[:3]))
        return _rank(self.mode, *winner[:3]), winner[3]

    def choices(self, steps):
        groups = [sum(1 << i for i in step.hits) & self.packs for step in steps]
        rank, selected = self.best(tuple(group for group in groups if group))
        selected = dict(selected)
        choices = {i: self.base[i] for step in steps for i in step.hits}
        sources = {}
        remaining = len(selected)
        for group in groups:
            remaining -= group.bit_count()
            for i in bits(group):
                j = selected[i]
                choice, _ = self.options[i][j]
                own, _, factor, _, _ = self.recipes[i][j]
                inherited = tuple(r for r in sources if not own & RUNE_BITS[r])
                difference = max(0, (self.base[i].price or 0) - (choice.price or 0))
                choices[i] = replace(choice, inherited=inherited, forgone_quote=difference,
                                     packs_after=remaining)
                # Show the estimated bonus on its source. Count each later pack once per source.
                for origin in dict.fromkeys(sources[r] for r in inherited):
                    weight = sum(RUNE_WEIGHT[r] for r in inherited if sources[r] == origin)
                    bonus = self.rate * factor * weight
                    old = choices[origin]
                    choices[origin] = replace(old, bonus=old.bonus+bonus, points=old.points+bonus,
                                              later=old.later+1)
            for i in bits(group):
                _, runes = self.options[i][selected[i]]
                new = tuple(r for r in runes if r not in sources)
                choices[i] = replace(choices[i], carry=" + ".join(new),
                                     repeats=tuple(r for r in runes if r in sources))
                sources.update(dict.fromkeys(new, i))
        return choices, rank


def pick(marker, prices, mode, later=0, profit=Profit()):
    """Preview a single marker before a route is available."""
    if mode == CHESTS:
        return Pick({"Chest": 1, "Gold": profit.shiny_weight}.get(marker.kind, 0))
    def option(row):
        choice, runes = row
        units = WEIGHTS[_mask(runes)] * later
        bonus = units * _rate(mode, profit)
        result = replace(choice, points=choice.points+bonus, carry=" + ".join(runes),
                         bonus=bonus, later=later if runes else 0)
        return _rank(mode, units, 0, result.points), result
    return max(map(option, _profit_options(marker, prices, mode, profit)), key=lambda o: o[0])[1]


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
    cost: float | None = None
    profit_rank: tuple[float, ...] = ()
    chest_only: bool = False
    incidental_remnants: int = 0

    @property
    def priority(self):
        return (self.score, len(self.choices)) if self.chest_only else self.profit_rank

    @property
    def priced_total(self):
        return sum(choice.price or 0 for choice in self.choices.values())

    @property
    def estimated_loot(self):
        if self.cost is not None:
            return sum(p.points - (p.price or 0) for p in self.choices.values())

    @property
    def net_profit(self):
        if self.cost is not None:
            return self.score - self.cost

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
        raise ValueError("Choose Set detonator and click the starting point on the map.")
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
        if settings.terrain:
            if not settings.terrain.allows(center):
                raise ValueError(f"Charge {number} is outside the map or on an obstacle. Check Terrain.")
            if not settings.terrain.clear(previous, center):
                raise ValueError(f"The link to charge {number} crosses blocked ground. Check Terrain.")
        hits = tuple(i for i, marker in enumerate(markers) if i not in seen
                     and math.dist(center, marker.pos) <= settings.radius + 1e-7)
        if any(markers[i].avoid for i in hits):
            raise ValueError(f"Charge {number} would hit an excluded marker.")
        seen.update(hits)
        if settings.mode == CHESTS:
            hits = tuple(i for i in hits if markers[i].kind in CURRENCY)
        steps.append(Step(tuple(center), hits))
        previous = center
    if settings.mode == CHESTS:
        choices = {i: pick(markers[i], prices, CHESTS, profit=settings.profit)
                   for step in steps for i in step.hits}
        incidental = sum(markers[i].kind == "Remnant" for i in seen)
        return Plan(tuple(steps), choices, math.fsum(p.points for p in choices.values()), 0,
                    chest_only=True, incidental_remnants=incidental)
    choices, rank = ProfitChain(markers, prices, settings).choices(steps)
    total = math.fsum(p.points for p in choices.values())
    return Plan(tuple(steps), choices, total, sum(markers[i].kind == "Remnant" for i in choices),
                settings.profit.cost, rank + (round(total, 10),))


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
    if start is None:
        raise ValueError("Choose Set detonator and click the starting point on the map.")
    if settings.terrain and not settings.terrain.allows(start):
        raise ValueError("START is in a blocked area. Check the detonator or correct Terrain.")
    if settings.mode == CHESTS:
        # Only currency chests and exclusions can affect placement or break ties.
        targets = [m for m in markers if m.kind in CURRENCY or m.avoid]
        result = _search(start, targets, settings, {}, width)
        return evaluate_placements(start, markers, settings, {}, result.centers)
    return _search(start, markers, settings, prices, width)


def _search(start, markers, settings, prices, width):
    """Search chains of legal placements. A bounded beam keeps large maps interactive."""
    if len(markers) > 30:
        width = min(width, 120)
    rem = sum(1 << i for i, m in enumerate(markers) if m.kind == "Remnant")
    forbidden = sum(1 << i for i, m in enumerate(markers) if m.avoid)
    budget, radius, reach = settings.count, settings.radius, settings.reach
    chest_only = settings.mode == CHESTS
    coins = sum(1 << i for i, m in enumerate(markers) if m.kind in CURRENCY)
    rare = sum(1 << i for i, m in enumerate(markers) if m.kind == "Gold")
    chain = None if chest_only else ProfitChain(markers, prices, settings)
    base = chain.base if chain else [pick(m, prices, CHESTS, profit=settings.profit) for m in markers]
    carry_active = chain is not None and bool(chain.relevant)
    recipients = chain.packs if carry_active else 0
    valued = [m.pos for i, m in enumerate(markers)
              if not m.avoid and (base[i].points or 1 << i & recipients)
              and math.dist(start, m.pos) <= budget*reach+radius]

    def coverage(p):
        return sum(1 << i for i, m in enumerate(markers) if math.dist(p, m.pos) <= radius+1e-7)

    nodes = _centers(start, valued, radius)
    # Include the exact approach from the detonator even for marginal one-step hits.
    for x, y in valued:
        d = math.dist(start, (x, y))
        if d > radius:
            nodes.append((x+(start[0]-x)*radius/d, y+(start[1]-y)*radius/d))
        nodes.extend(_intersections(start, reach, (x, y), radius))
    terrain = settings.terrain
    exclusions = [m.pos for m in markers if m.avoid]
    def blocked(point):
        return any(math.dist(point, m) <= radius+1e-7 for m in exclusions)
    if terrain:
        nodes = [point for point in dict.fromkeys(nodes) if terrain.allows(point) and not blocked(point)]
    masks = [coverage(pos) for pos in nodes]
    nodes.append(start)
    detours = Detours(terrain, nodes, start, reach, budget, blocked) if terrain else None

    @lru_cache(maxsize=60000 if terrain else 15000)
    def connection(a, b):
        p, q = nodes[a], nodes[b]
        cost = max(1, math.ceil(math.dist(p, q)/reach - 1e-10))
        if cost > budget:
            return ()
        line = []
        previous = p
        for j in range(1, cost+1):
            pos = q if j == cost else (p[0]+(q[0]-p[0])*j/cost, p[1]+(q[1]-p[1])*j/cost)
            mask = masks[b] if j == cost else coverage(pos)
            if terrain and (forbidden & mask or not terrain.clear(previous, pos)):
                return tuple((point, coverage(point)) for point in detours.path(a, b))
            if forbidden & mask:
                return ()
            line.append((pos, mask))
            previous = pos
        return tuple(line)

    @lru_cache(maxsize=24000)
    def side_loot(mask):
        return math.fsum(base[i].points for i in bits(mask))

    def rank(mask, groups):
        if chest_only:
            shiny = (mask & rare).bit_count()
            n = (mask & coins).bit_count()
            return n + shiny * (settings.profit.shiny_weight - 1), n
        priority, _ = chain.best(groups)
        packs = priority[2] if settings.mode == HIGH else priority[0]
        return priority + (round(packs + side_loot(mask & ~chain.packs), 10),)

    # One bucket per number of charges spent. A state ends at a sampled center and
    # remembers every collected marker. Bridge placements can also pick up rewards.
    buckets = [{} for _ in range(budget+1)]
    buckets[0][len(nodes)-1, 0] = (rank(0, ()), (), ())
    finalists = {}
    for used, bucket in enumerate(buckets):
        states = sorted(bucket.items(), key=lambda item: item[1][0], reverse=True)
        bucket.clear()
        # A slightly lower scoring chain can have more room to reach nearby chests.
        # Compare different sets of hits, not just different endpoints on the same route.
        seen_masks = set()
        for (_, mask), (priority, _, path) in states:
            if mask in seen_masks:
                continue
            seen_masks.add(mask)
            key = priority, -used
            if mask not in finalists or key > finalists[mask][0]:
                finalists[mask] = (key, path)
            if len(seen_masks) == 12:
                break
        if used == budget:
            break
        # A large early reward can crowd out paths that collect it later. Reserve
        # extra search space for broad coverage, then compare the finalists.
        selected = {}
        def keep(order, limit):
            kept = {}
            for key, state in order:
                mask = key[1]
                if kept.get(mask, 0) >= 3:
                    continue
                kept[mask] = kept.get(mask, 0)+1
                selected[key] = state
                if len(selected) >= limit:
                    break

        if carry_active:
            # A pricier stack can win a tie now but lose once a later pack inherits
            # both runes. Save room for different blast orders before nearby centers.
            def distinct_orders():
                orders = set()
                for key, state in states:
                    groups = state[1]
                    if groups not in orders:
                        orders.add(groups)
                        yield key, state

            keep(distinct_orders(), width // 3)
        keep(states, width)
        if len(states) > width:
            keep(sorted(states, key=lambda item: ((item[0][1] & rem).bit_count(),
                                                  (item[0][1] & coins).bit_count()), reverse=True),
                 width + width//2)
        for (a, mask), (_, groups, path) in selected.items():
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
                    if chain and new & chain.packs:
                        extra.append(new & chain.packs)
                    seen |= affected
                seq = groups + tuple(extra)
                priority = rank(seen, seq)
                previous = buckets[end].get((b, seen))
                if previous is None or priority > previous[0]:
                    buckets[end][b, seen] = (priority, seq, path+line)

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
        if chain or coins & ~seen:
            result = _extra_currency(start, markers, settings, prices, result)
        return result

    shortlist = sorted(finalists.values(), key=lambda item: item[0], reverse=True)
    winner = max((finish(path) for _, path in shortlist[:12]),
                 key=lambda result: (result.priority, -len(result.steps)))
    winner = _fit_extra_loot(start, markers, settings, prices, winner)
    centers = _improve_clearance(start, markers, settings, winner)
    improved = evaluate_placements(start, markers, settings, prices, centers)
    if improved.priority >= winner.priority and _rounds_safely(start, markers, settings, prices, improved):
        winner = improved
    return winner


def _rounds_safely(start, markers, settings, prices, route):
    try:
        rounded = [(round(x), round(y)) for x, y in route.centers]
        replay = evaluate_placements(start, markers, settings, prices, rounded)
    except ValueError:
        return False
    return replay.choices == route.choices


def _fit_extra_loot(start, markers, settings, prices, route):
    """Try moving neighboring charges together to fit a missed reward."""
    reach, radius = settings.reach, settings.radius
    packs = sum(markers[i].kind in PACKS for i in route.choices)
    has_source = any(c.carry for c in route.choices.values())
    missed = []
    for i, m in enumerate(markers):
        if i in route.choices or m.avoid:
            continue
        p = pick(m, prices, settings.mode, packs, settings.profit)
        if p.points or p.carry or (has_source and m.kind in PACKS):
            missed.append(((p.bonus if settings.mode == HIGH else 0, p.points), i))
    for _, i in sorted(missed, reverse=True):
        if i in route.choices:
            continue
        goal = markers[i].pos
        hits = [(j, markers[h].pos) for j, step in enumerate(route.steps) for h in step.hits]
        order = sorted(range(len(route.steps)), key=lambda j: math.dist(goal, route.steps[j].pos))
        best = route
        for j in order:
            # No rearrangement can bridge these distances while keeping the existing hits.
            if math.dist(start, goal) > (j+1)*reach+radius or any(
                    math.dist(p, goal) > abs(k-j)*reach+2*radius for k, p in hits):
                continue
            centers = [start, *route.centers]
            targets = hits + [(j, goal)]
            # Project into the required blast circles, then share excess link distance
            # between adjacent charges. Leave a small margin for pixel rounding.
            for attempt in range(64):
                gap = min(.8, .03*radius, .03*reach) if attempt < 48 else 0
                for k, p in targets:
                    q = centers[k+1]
                    d = math.dist(p, q)
                    if d > radius-gap:
                        scale = (radius-gap)/d
                        centers[k+1] = (p[0]+(q[0]-p[0])*scale, p[1]+(q[1]-p[1])*scale)
                for k in range(len(centers)-1, 0, -1):
                    p, q = centers[k-1], centers[k]
                    d = math.dist(p, q)
                    if d > reach-2*gap:
                        scale = (d-reach+2*gap)/d * (1 if k == 1 else .5)
                        dx, dy = (q[0]-p[0])*scale, (q[1]-p[1])*scale
                        centers[k] = (q[0]-dx, q[1]-dy)
                        if k > 1:
                            centers[k-1] = (p[0]+dx, p[1]+dy)
                if attempt % 8 != 7:
                    continue
                try:
                    trial = evaluate_placements(start, markers, settings, prices, centers[1:])
                except ValueError:
                    continue
                if (i in trial.choices and route.choices.keys() <= trial.choices.keys()
                        and _rounds_safely(start, markers, settings, prices, trial)):
                    if trial.priority > best.priority:
                        best = trial
                    break
        route = best
    return route


def _legal_move(settings, points, index, point):
    terrain = settings.terrain
    return not terrain or (terrain.clear(points[index-1], point) and
                           (index+1 == len(points) or terrain.clear(point, points[index+1])))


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
                    if gap > margin and _legal_move(settings, centers, k, point) and not any(first.get(i, math.inf) > k and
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
    """Fit nearby loot without losing a pick or changing the existing remnant order."""
    radius, reach = settings.radius, settings.reach
    profit_mode = not result.chest_only
    available = {i: pick(m, prices, settings.mode, profit=settings.profit).points
                 for i, m in enumerate(markers) if (profit_mode or m.kind in CURRENCY)
                 and not m.avoid and i not in result.choices}
    for j in range(len(result.steps)):
        centers = list(result.centers)
        limits = [(centers[j-1] if j else start, reach)]
        if j+1 < len(centers):
            limits.append((centers[j+1], reach))
        limits.extend((markers[i].pos, radius) for i in result.steps[j].hits)
        extras = [i for i, value in available.items() if i not in result.choices
                  and (value > 0 or (profit_mode and markers[i].kind in PACKS))
                  and all(math.dist(markers[i].pos, p) <= r+radius for p,r in limits)]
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
        gains = {}
        for point in candidates:
            if any(math.dist(point, p) > r+1e-7 for p,r in limits):
                continue
            if not _legal_move(settings, [start, *centers], j+1, point):
                continue
            gain = tuple(i for i in extras if math.dist(markers[i].pos, point) <= radius+1e-7)
            if not gain or any((m.avoid or (m.kind in PACKS and first.get(i, j) > j))
                               and math.dist(m.pos, point) <= radius+1e-7 for i,m in enumerate(markers)):
                continue
            if gain not in gains:
                trial = centers[:j] + [point] + centers[j+1:]
                gains[gain] = evaluate_placements(start, markers, settings, prices, trial).priority
            priority = gains[gain]
            if result.priority and priority <= result.priority:
                continue
            margin = min([r-math.dist(point, p) for p,r in limits]
                         + [radius-math.dist(point, markers[i].pos) for i in gain])
            rank = (priority, margin, -math.dist(centers[j], point))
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
                if not _legal_move(settings, points, k, p):
                    continue
                if any((math.dist(m.pos, p) <= settings.radius+1e-7) != (first.get(i) == k)
                       for i, m in enumerate(markers) if first.get(i, math.inf) >= k):
                    continue
                points[k] = p
                break
    return tuple(Step(points[k], s.hits) for k, s in enumerate(steps, 1))
