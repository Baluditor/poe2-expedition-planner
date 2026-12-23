import math
from dataclasses import dataclass, replace
from functools import lru_cache

from .catalog import DEFAULTS
from .rewards import Reward


Point = tuple[float, float]
KINDS = {"Remnant": "Remnant", "Gold": "Shiny currency chest", "Chest": "Currency chest",
         "Mystery": "Mystery chest", "X": "Special site", "Flag": "Runic monster"}
PROFIT = "Max profit"
CHESTS = "Currency chests only"
HIGH = "High · Rare monsters"
MID = "Mid · Runic rewards"
LOW = "Low · Chests"
MONEY_MODES = (HIGH, MID, LOW, PROFIT)
MODES = (CHESTS, *MONEY_MODES, "Normal map", "Priced items only", "Most remnants", "Most currency", "Remnant value")
LEGACY_MODES = {"Easy chests": LOW, "Juiced remnants": HIGH}
# Relative estimates for monster drops. Blue modifiers have no assumed resale value.
RUNE_WEIGHT = {"Power": 1.0, "Opulent": .95, "Oath": .6, "Bond": .6, "Death": .6, "Soul": .6, "Time": .6}
RUNE_BITS = {name: 1 << i for i, name in enumerate(RUNE_WEIGHT)}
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
    value_ex: float | None = None
    second_crown: int = -1
    # A player can correct slot numbers or supply names without a readable rune bar.
    frames: tuple[str, ...] | None = None

    @property
    def marked(self):
        if self.frames is not None:
            return self.frames
        return tuple(str(j+1) for j in (self.crown, self.second_crown) if j >= 0)

    def runes_for(self, offer=None):
        return offer.runes if offer and offer.runes else self.slots

    def transfers(self, offer=None):
        slots = self.runes_for(offer)
        names = []
        for item in self.marked:
            if item.isdecimal():
                index = int(item)-1
                item = slots[index] if 0 <= index < len(slots) else ""
            if item in RUNE_WEIGHT and item not in names:
                names.append(item)
        return tuple(names)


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


def _profit_options(marker, prices, mode, profit):
    """Offer one stack per remnant and one fallback estimate when all quotes are missing."""
    if marker.value_ex is not None:
        offer = marker.offers[0] if len(marker.offers) == 1 else None
        return [(Pick(marker.value_ex, offer, manual=True), ())]
    if marker.kind != "Remnant":
        value = {"Gold": profit.rare, "Chest": profit.regular, "Mystery": profit.mystery,
                 "Flag": profit.monster, "X": 0}[marker.kind]
        return [(Pick(value), ())]

    base = profit.juiced_base if mode == HIGH else 0
    quotes = [(offer, offer.value(prices)) for offer in marker.offers]
    priced = any(value is not None for _, value in quotes)
    if not quotes or (not priced and len(quotes) > 1 and mode != HIGH):
        quotes.insert(0, (None, None))
    options = {}
    for offer, price in quotes:
        runes = marker.transfers(offer) if mode in (HIGH, PROFIT) else ()
        if price is None and priced and not runes:
            continue
        # An unpriced offer can win on inherited loot alone. Never add a guessed
        # item value when another offer at this remnant already has a quote.
        value = price if price is not None else (0 if priced else profit.unread)
        choice = Pick(value + base, offer, price, monster_loot=base)
        key = frozenset(runes)
        if key not in options or choice.points > options[key][0].points:
            options[key] = choice, runes
    return sorted(options.values(), key=lambda o: o[0].points, reverse=True)


def _rate(mode, profit):
    return {HIGH: profit.juiced_carry, PROFIT: profit.carry}.get(mode, 0)


def _focus_value(mode, marker, choice):
    """Return the part of a pick that depends only on the marker, before rune transfer."""
    if mode == HIGH:
        return choice.points if marker.kind == "Flag" else choice.monster_loot
    if (mode == MID and marker.kind == "Remnant") or (mode == LOW and marker.kind in CURRENCY):
        return choice.points
    return 0


def _profit_rank(mode, focus, bonus, total):
    # Keep priorities separate from ex so a tiebreaker never inflates profit.
    if mode == HIGH:
        return round(bonus, 10), round(focus, 10), round(total, 10)
    if mode in (MID, LOW):
        return round(focus, 10), round(total, 10)
    return (round(total, 10),)


def _credit(choice, runes, later, rate, active=0):
    new = tuple(r for r in runes if not active & RUNE_BITS[r])
    repeated = tuple(r for r in runes if active & RUNE_BITS[r])
    bonus = later * rate * sum(RUNE_WEIGHT[r] for r in new)
    return replace(choice, points=choice.points+bonus, carry=" + ".join(new), bonus=bonus,
                   later=later if new else 0, repeats=repeated)


class ProfitChain:
    """Choose stack and propagation together for a given blast order."""

    def __init__(self, markers, prices, settings):
        self.high = settings.mode == HIGH
        self.rate = _rate(settings.mode, settings.profit)
        self.options = [_profit_options(m, prices, settings.mode, settings.profit) for m in markers]
        self.base = [row[0][0] for row in self.options]
        self.relevant = sum(1 << i for i, row in enumerate(self.options)
                            if self.rate and any(runes for _, runes in row))
        # A marker predicts a pack. Its rarity is unknown until it spawns.
        self.packs = sum(1 << i for i, m in enumerate(markers)
                         if m.kind == "Remnant" or (self.high and m.kind == "Flag"))
        self.optimize = lru_cache(maxsize=24000)(self._optimize)

    def pattern(self, groups):
        later = 0
        order = []
        for mask in reversed(groups):
            # Two stones on one blast receive the same number of future targets.
            if mask & self.relevant:
                order.extend((i, later) for i in bits(mask & self.relevant))
            later += (mask & self.packs).bit_count()
        return tuple(reversed(order))

    def _optimize(self, order):
        # For each set of active runes, retain the best stack combination so far.
        # This lets a second remnant choose a different rune instead of counting
        # a duplicate Power twice, even if the second Power has the better price.
        states = {0: ((0.0, 0.0), ())}
        for i, later in order:
            updated = {}
            for active, ((carry, score), path) in states.items():
                for j, (choice, runes) in enumerate(self.options[i]):
                    mask = active
                    weight = 0.0
                    for rune in runes:
                        if not mask & RUNE_BITS[rune]:
                            weight += RUNE_WEIGHT[rune]
                            mask |= RUNE_BITS[rune]
                    bonus = later * self.rate * weight
                    total = score + (choice.points - self.base[i].points) + bonus
                    rank = (round(carry + bonus, 10) if self.high else 0, total)
                    if mask not in updated or rank > updated[mask][0]:
                        updated[mask] = rank, path + ((i, later, j, active),)
            states = updated
        return max(states.values(), key=lambda entry: entry[0])

    def choices(self, steps):
        choices = {i: self.base[i] for step in steps for i in step.hits}
        if self.relevant:
            groups = tuple(sum(1 << i for i in step.hits) for step in steps)
            sources = {}
            for i, later, j, active in self.optimize(self.pattern(groups))[1]:
                choice, runes = self.options[i][j]
                if self.high and later and runes:
                    sources[i] = runes
                    difference = (self.base[i].price or 0) - (choice.price or 0)
                    choice = replace(choice, forgone_quote=difference)
                choices[i] = _credit(choice, runes, later, self.rate, active)
            if sources:
                # Apply the previous blasts' runes before adding this blast's sources.
                inherited = {}
                for step in steps:
                    for i in step.hits:
                        if inherited and self.packs & (1 << i):
                            choices[i] = replace(choices[i], inherited=tuple(inherited))
                    for i in step.hits:
                        inherited.update(dict.fromkeys(sources.get(i, ())))
        return choices


def pick(marker, prices, mode, later=0, profit=Profit()):
    """Score only one choice per remnant. The market quote never includes monster loot."""
    if mode == CHESTS:
        return Pick({"Chest": 1, "Gold": profit.shiny_weight}.get(marker.kind, 0))
    if mode in MONEY_MODES:
        rate = _rate(mode, profit)
        return max((_credit(c, runes, later, rate) for c, runes in _profit_options(marker, prices, mode, profit)),
                   key=lambda c: (c.bonus if mode == HIGH else 0, c.points, c.price or 0))
    if marker.override is not None:
        return Pick(marker.override, manual=True)
    strict = mode == "Priced items only"
    if marker.kind != "Remnant":
        if marker.kind == "Flag" and mode == "Normal map":
            return Pick(24)
        return Pick(0 if strict else POINTS[marker.kind])
    best = None
    for offer in marker.offers or (None,):
        runes = offer.runes if offer and offer.runes else marker.slots
        carry = "" if mode == "Normal map" else next(iter(marker.transfers(offer)), "")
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
    cost: float | None = None
    profit_rank: tuple[float, ...] = ()
    chest_only: bool = False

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
        hits = tuple(i for i, marker in enumerate(markers) if i not in seen
                     and math.dist(center, marker.pos) <= settings.radius + 1e-7)
        if any(markers[i].avoid for i in hits):
            raise ValueError(f"Charge {number} would hit an excluded marker.")
        if settings.mode == CHESTS:
            hits = tuple(i for i in hits if markers[i].kind in CURRENCY)
        steps.append(Step(tuple(center), hits))
        seen.update(hits)
        previous = center
    if settings.mode in MONEY_MODES:
        choices = ProfitChain(markers, prices, settings).choices(steps)
        total = math.fsum(p.points for p in choices.values())
        focus = math.fsum(_focus_value(settings.mode, markers[i], p) for i, p in choices.items())
        bonus = math.fsum(p.bonus for p in choices.values())
        return Plan(tuple(steps), choices, total, sum(markers[i].kind == "Remnant" for i in choices),
                    settings.profit.cost, _profit_rank(settings.mode, focus, bonus, total))
    choices, later = {}, 0
    for step in reversed(steps):
        for i in step.hits:
            choices[i] = pick(markers[i], prices, settings.mode, later, settings.profit)
        later += sum(markers[i].kind == "Remnant" for i in step.hits)
    return Plan(tuple(steps), choices, math.fsum(p.points for p in choices.values()), later,
                chest_only=settings.mode == CHESTS)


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
    if start is None:
        raise ValueError("Choose Set detonator and click the starting point on the map.")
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
    prioritize_count = settings.mode == "Most remnants"
    prioritize_currency = settings.mode == "Most currency"
    profit_mode = settings.mode in MONEY_MODES
    chest_only = settings.mode == CHESTS
    flags = sum(1 << i for i, m in enumerate(markers) if m.kind == "Flag")
    coins = sum(1 << i for i, m in enumerate(markers) if m.kind in CURRENCY)
    rare = sum(1 << i for i, m in enumerate(markers) if m.kind == "Gold")
    count = rem.bit_count()
    chain = ProfitChain(markers, prices, settings) if profit_mode else None
    options = ([[p] for p in chain.base] if chain else
               [[pick(m, prices, settings.mode, later, settings.profit)
                 for later in range(count+1)] for m in markers])
    # A late pack can benefit from an earlier rune even if its base value is zero.
    carry_active = chain is not None and bool(chain.relevant)
    recipients = chain.packs if carry_active else 0
    valued = [m.pos for i, m in enumerate(markers)
              if not m.avoid and (options[i][-1].points or 1 << i & recipients or (prioritize_count and 1 << i & rem)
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
        if profit_mode or chest_only:
            nodes.extend(_intersections(start, reach, (x, y), radius))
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
        if chain:
            return chain.optimize(chain.pattern(groups))[0]
        later = 0
        total = 0.0
        for group in reversed(groups):
            for i in bits(group):
                total += options[i][later].points
            later += (group & rem).bit_count()
        return total

    focus_values = [_focus_value(settings.mode, m, options[i][0]) for i, m in enumerate(markers)]

    @lru_cache(maxsize=65000)
    def fixed_score(mask):
        hits = tuple(bits(mask))
        return math.fsum(focus_values[i] for i in hits), math.fsum(options[i][0].points for i in hits)

    def rank(mask, groups):
        if chest_only:
            shiny = (mask & rare).bit_count()
            n = (mask & coins).bit_count()
            return n + shiny * (settings.profit.shiny_weight - 1), n
        if profit_mode:
            focus, total = fixed_score(mask)
            bonus, adjustment = score(groups) if carry_active else (0, 0)
            return _profit_rank(settings.mode, focus, bonus, total + adjustment)
        points = score(groups)
        if settings.mode == "Normal map":
            return ((mask & flags).bit_count(), round(points, 6))
        amount = (mask & rem).bit_count()
        if prioritize_currency:
            return ((mask & coins).bit_count(), (mask & rare).bit_count(), amount, round(points, 6))
        return (amount, points) if prioritize_count else (round(points, 6), amount)

    # One bucket per number of charges spent. A state ends at a sampled center and
    # remembers every collected marker. Bridge placements can also pick up rewards.
    buckets = [{} for _ in range(budget+1)]
    buckets[0][len(nodes)-1, 0] = (rank(0, ()), (), ())
    refine = profit_mode or (coins and settings.mode != "Priced items only")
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
            if not refine or len(seen_masks) == 12:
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

        if settings.mode == HIGH and carry_active:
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
        if (profit_mode or chest_only) and len(states) > width:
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
                    if new:
                        extra.append(new)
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
        if profit_mode or (refine and coins & ~seen):
            result = _extra_currency(start, markers, settings, prices, result)
        return result

    def final_rank(result):
        if profit_mode or chest_only:
            return result.priority, -len(result.steps)
        groups = tuple(sum(1 << i for i in s.hits) for s in result.steps)
        return rank(sum(groups), groups), -len(result.steps)

    shortlist = sorted(finalists.values(), key=lambda item: item[0], reverse=True)
    winner = max((finish(path) for _, path in shortlist[:12 if refine else 1]), key=final_rank)
    if profit_mode or chest_only:
        winner = _fit_extra_loot(start, markers, settings, prices, winner)
    if refine:
        centers = _improve_clearance(start, markers, settings, winner)
        improved = evaluate_placements(start, markers, settings, prices, centers)
        if not (profit_mode or chest_only) or (improved.priority >= winner.priority
                                              and _rounds_safely(start, markers, settings, prices, improved)):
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
    packs = route.remnants
    if settings.mode == HIGH:
        packs += sum(markers[i].kind == "Flag" for i in route.choices)
        inherited = sum(c.bonus / c.later for c in route.choices.values() if c.later)
    missed = []
    for i, m in enumerate(markers):
        if i in route.choices or m.avoid:
            continue
        p = pick(m, prices, settings.mode, packs, settings.profit)
        carry = p.bonus
        if settings.mode == HIGH and m.kind in ("Flag", "Remnant"):
            carry += inherited
        if p.points or carry:
            missed.append((_profit_rank(settings.mode, _focus_value(settings.mode, m, p), carry, p.points), i))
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
    """Fit nearby loot without losing a pick or changing the existing remnant order."""
    radius, reach = settings.radius, settings.reach
    count_first = settings.mode == "Most currency"
    profit_mode = settings.mode in MONEY_MODES
    packs = ("Remnant", "Flag") if settings.mode == HIGH else ("Remnant",)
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
                  and (count_first or value > 0 or (profit_mode and markers[i].kind in packs))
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
            gain = tuple(i for i in extras if math.dist(markers[i].pos, point) <= radius+1e-7)
            if not gain or any((m.avoid or (m.kind in packs and first.get(i, j if profit_mode else math.inf) > j))
                               and math.dist(m.pos, point) <= radius+1e-7 for i,m in enumerate(markers)):
                continue
            if gain not in gains:
                if profit_mode or result.chest_only:
                    trial = centers[:j] + [point] + centers[j+1:]
                    gains[gain] = evaluate_placements(start, markers, settings, prices, trial).priority
                else:
                    gains[gain] = (sum(available[i] for i in gain),)
            priority = gains[gain]
            if result.priority and priority <= result.priority:
                continue
            margin = min([r-math.dist(point, p) for p,r in limits]
                         + [radius-math.dist(point, markers[i].pos) for i in gain])
            rank = (len(gain) if count_first else 0, priority, margin, -math.dist(centers[j], point))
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
