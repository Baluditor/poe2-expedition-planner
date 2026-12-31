import math
from dataclasses import dataclass
from functools import lru_cache

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .planner import CHESTS, CURRENCY, KINDS, currency_counts
from .terrain import WALL_WIDTH


BG = "#10171f"
PAPER = "#e7edf4"
MUTED = "#a0b0c1"
AQUA = "#63e6c1"
GOLD = "#ffcf72"
LILAC = "#c5afff"
WALL_INK = "#ff735f"
COLORS = {"Remnant": LILAC, "Gold": GOLD, "Chest": "#e9c58f",
          "X": "#b2becd", "Mystery": "#eca57a", "Flag": "#f58d8d"}
SYMBOLS = {"Gold": "$", "Chest": "c", "Mystery": "?", "X": "x", "Flag": "F"}


@lru_cache(maxsize=60)
def font(size, bold=False):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def names(markers):
    ids = {}
    for i, marker in sorted(enumerate(markers), key=lambda t: t[1].pos[::-1]):
        if marker.kind == "Remnant":
            ids[i] = f"R{len(ids)+1}"
    return ids


def reward_row(marker, offer):
    number = offer.row
    approximate = False
    if number is None:
        # Older scans saved the recognized offers in order but skipped unreadable lines.
        if marker.source != "OCR" or offer not in marker.offers or any(o.row for o in marker.offers):
            return ""
        number = marker.offers.index(offer) + 1
        approximate = True
    suffix = "th" if 11 <= number % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}" + ("?" if approximate else "")


def reward_text(marker, offer):
    row = reward_row(marker, offer)
    item = offer.name if offer.count == 1 else offer.label
    return f"{row} · {item}" if row else item


def description(index, marker, choice, ids):
    if marker.kind == "Flag" and choice and choice.inherited:
        return "Runic monster   ·   " + " + ".join(choice.inherited)
    if marker.kind != "Remnant":
        return KINDS[marker.kind]
    label = ids[index]
    if choice and choice.offer:
        label += "  " + reward_text(marker, choice.offer)
    if choice and choice.size >= 7:
        label += f"  {choice.size} runes"
    if choice and choice.keep:
        label += "  Keep"
    if choice and choice.carry and choice.later:
        label += f"  ★ {choice.carry} → {choice.later}"
    if choice and choice.offer:
        return label
    if choice and choice.manual:
        return f"{label}   Manual value"
    if marker.reward_options:
        return f"{label}   Unpriced offers"
    if marker.size() >= 7 and choice and choice.size >= 7:
        return label
    if marker.size():
        return f"{label}   {marker.size()} " + ("slot" if marker.size() == 1 else "slots")
    return f"{label}   Unread"


def step_text(step, survey, route, ids):
    hits = sorted(step.hits, key=lambda i: (i not in ids, -route.choices[i].bonus))
    return "  +  ".join(description(i, survey.markers[i], route.choices[i], ids)
                       for i in hits) or "Link"


def rune_note(marker, choice, mode):
    """Explain a specific, confirmed choice without assigning a value to a reroll."""
    if mode == CHESTS or choice.manual:
        return ""
    if choice.keep:
        return "Keep this stack. It is worth at least one Divine Orb."
    if marker.needs_scout:
        prefix = f"Keep this {choice.size}-rune remnant for later. " if choice.size >= 7 else ""
        return prefix + "Check the gold borders with the reward list closed."
    slots = marker.runes_for(choice.offer)
    if choice.carry and choice.later:
        packs = "pack" if choice.later == 1 else "packs"
        tip = f"★ {choice.carry} reaches {choice.later} later {packs} (+~{choice.bonus:.2f} ex)."
        if choice.forgone_quote:
            more = " more" if choice.price is not None else ""
            tip += f" Another stack is quoted at {choice.forgone_quote:,.2f} ex{more}."
        return tip
    if choice.size >= 7:
        return f"Keep this {choice.size}-rune remnant for a late blast."
    if choice.repeats:
        return "Already active. A repeat adds no extra bonus."
    if "Opulent" in slots:
        return "Keep Opulent. It helps here even without a transfer."
    if choice.packs_after and 0 < choice.size <= 5 and not set(slots) & {"Power", "Death", "Bond"}:
        if choice.price is None:
            return "Check the reward value before spending Liquid Verisium."
        return "Consider a Liquid Verisium reroll. Clear and rescan this remnant afterwards."
    if choice.carry:
        return "No later pack gains a new rune here."
    return "Check the reward list before spending Liquid Verisium."


def step_value(step, route):
    picks = [route.choices[i] for i in step.hits]
    if route.chest_only:
        return chest_points(sum(p.points for p in picks)) if picks else ""
    if route.net_profit is None:
        value = sum(p.price or 0 for p in picks)
        return f"{value:.2f} ex" if value else ""
    value = sum(p.points for p in picks)
    estimated = any(p.points != (p.price or 0) for p in picks)
    return ("~" if estimated else "") + f"{value:.2f} ex" if value else ""


def chest_points(value):
    return "1 pt" if value == 1 else f"{value:g} pts"


def currency_text(markers, route, *, chest_only=False):
    counts = currency_counts(markers, route)
    def amount(kind):
        hits, total = counts[kind]
        return f"{hits}/{total}" if route else str(total)
    label = "shiny"
    return f"Currency     {amount('Chest')} regular     •     {amount('Gold')} {label}"


def strategy_text(route, mode):
    if mode == CHESTS:
        return ""
    packs = sum(bool(p.inherited) for p in route.choices.values())
    if not packs:
        return "No rune bonus reaches a later pack"
    unit = "pack" if packs == 1 else "packs"
    bonus = sum(p.bonus for p in route.choices.values())
    return f"Rune bonuses on {packs} {unit}   ·   ~{bonus:,.2f} ex"


@dataclass(frozen=True)
class View:
    scale: float
    left: float
    top: float

    def screen(self, p):
        return self.left+p[0]*self.scale, self.top+p[1]*self.scale

    def world(self, x, y):
        return (x-self.left)/self.scale, (y-self.top)/self.scale


def fit(size, survey, route, radius, *, full_image=False):
    points = [m.pos for m in survey.markers]
    if survey.start:
        points.append(survey.start)
    if route:
        points.extend(s.pos for s in route.steps)
    if survey.background is not None:
        x, y = survey.origin
        h, w = survey.background.shape[:2]
        if (full_image or survey.start is None or not points or (len(points) >= 3 and
                max(p[0] for p in points) - min(p[0] for p in points) > .67*w and
                max(p[1] for p in points) - min(p[1] for p in points) > .62*h and
                all(x <= a < x+w and y <= b < y+h for a,b in points))):
            scale = min(size[0]/w, size[1]/h)
            return View(scale, (size[0]-w*scale)/2-x*scale, (size[1]-h*scale)/2-y*scale)
    if not points:
        return View(1, size[0]/2, size[1]/2)
    xs, ys = zip(*points)
    scale = max(.01, min(2, (size[0]-80)/(max(xs)-min(xs)+2*radius),
                         (size[1]-80)/(max(ys)-min(ys)+2*radius)))
    return View(scale, (size[0]-(min(xs)+max(xs))*scale)/2,
                (size[1]-(min(ys)+max(ys))*scale)/2)


def map_image(size, survey, route, radius, view, highlight=None, terrain=True, *,
              labels=False, focus=None, circles=True, original=False, scouting=False):
    w, h = size
    photo = terrain and survey.background is not None
    if photo:
        x, y = view.screen(survey.origin)
        mat = np.float32([[view.scale, 0, x], [0, view.scale, y]])
        rgb = cv.warpAffine(survey.background, mat, size, borderValue=(16, 23, 31))
        image = Image.fromarray(rgb).convert("RGB")
        if original:
            return image
    else:
        image = Image.new("RGB", size, BG)
    draw = ImageDraw.Draw(image, "RGBA")
    if not photo:
        for x in range(round(view.left) % 42, w, 42):
            for y in range(round(view.top) % 42, h, 42):
                draw.point((x, y), fill=(154, 185, 202, 76))

    def ring(x, y, r, color, fill=None, width=1):
        draw.ellipse((x-r, y-r, x+r, y+r), outline=color, fill=fill, width=width)

    def stroke(points, color, width=3):
        draw.line(points, fill=(5, 12, 19, 232), width=width+4, joint="curve")
        draw.line(points, fill=color, width=width, joint="curve")

    def tag(p, text, color, pt=14):
        draw.text(p, text, fill=color, anchor="mm", font=font(pt, True),
                  stroke_width=3, stroke_fill="#071117")

    def star(x, y):
        for size, fill in ((9, ink), (6.5, yellow)):
            points = []
            for k in range(10):
                angle = math.pi*k/5
                r = size if k % 2 == 0 else size*.48
                points.append((x+r*math.sin(angle), y-r*math.cos(angle)))
            draw.polygon(points, fill=fill)

    if survey.walls and not original:
        width = max(3, round(WALL_WIDTH*view.scale))
        for wall in survey.walls:
            path = [view.screen(p) for p in wall]
            stroke(path, WALL_INK, width)
            for x, y in (path[0], path[-1]):
                ring(x, y, width/2+1, BG, WALL_INK, 1)

    ids = names(survey.markers)
    projected = [view.screen(m.pos) for m in survey.markers]
    selected = route.choices if route else {}
    centers = [view.screen(s.pos) for s in route.steps] if route else []
    start = view.screen(survey.start) if survey.start else None
    if focus is not None and not 0 <= focus < len(centers):
        focus = None
    visible = range(len(centers)) if focus is None else range(max(0, focus-1), min(len(centers), focus+2))
    ink = "#05131a"
    mint = "#4fffd6"
    yellow = "#ffda65"
    if centers:
        for j in visible:
            if j != focus and (not circles or focus is not None):
                continue
            x, y = centers[j]
            r = radius*view.scale
            active = j == focus
            ring(x, y, r+1.5, (0, 10, 15, 204), width=6 if active else 4)
            ring(x, y, r, yellow if active else mint, (255, 220, 100, 26) if active else
                 (24, 246, 198, 13), width=3 if active else 2)
        for j in visible:
            if focus is not None and j < focus:
                continue
            x, y = centers[j-1] if j else start
            a, b = centers[j]
            color = yellow if focus == j else mint
            stroke([(x,y), (a,b)], color)
            d = math.hypot(a-x, b-y)
            if d >= 56:
                u, v = (a-x)/d, (b-y)/d
                mx, my = (a+x)/2, (b+y)/2
                for length, width, fill in ((10, 8, ink), (7, 5, color)):
                    draw.polygon([(mx+length*u, my+length*v), (mx-length*u+width*v, my-length*v-width*u),
                                  (mx-length*u-width*v, my-length*v+width*u)], fill=fill)
    occupied = projected + centers + ([start] if start else [])
    hidden_chests = []
    for i, (x, y) in enumerate(projected):
        marker = survey.markers[i]
        color = COLORS[marker.kind] if not route or i in selected else "#909cb0"
        if marker.avoid:
            ring(x, y, radius*view.scale, "#ff665f", (196, 70, 67, 55), 2)
            color = "#fa827a"
        if i == highlight or (focus is not None and i in route.steps[focus].hits):
            ring(x, y, 16, ink, width=5)
            ring(x, y, 15, "#ffffff", width=2)
        if photo and marker.kind in CURRENCY and not marker.avoid:
            taken = i in selected
            edge = (mint if taken else "#ffad59") if route else yellow if marker.kind == "Gold" else PAPER
            if any(math.dist((x,y), centers[j]) < 22 for j in visible):
                hidden_chests.append((x, y, edge, marker.kind))
            else:
                r = min(23, max(9, round(11*view.scale)))
                ring(x, y, r+1, ink, width=4)
                ring(x, y, r, edge, width=2)
                if marker.kind == "Gold":
                    star(x, y-r-6)
            if labels:
                tag((x, y+20), "Shiny" if marker.kind == "Gold" else "C", edge, 12)
        if scouting and i in ids and not marker.avoid and not original:
            pending = marker.needs_scout
            color = GOLD if pending else AQUA
            ring(x, y, 11, ink, color, 2)
            if pending:
                draw.text((x, y-1), "?", font=font(15, True), anchor="mm", fill=ink)
            else:
                draw.line([(x-5, y), (x-1, y+4), (x+5, y-4)], fill=ink, width=3, joint="curve")
            if photo and not labels:
                continue
        elif photo and marker.source != "Manual":
            if not labels or i not in ids:
                continue
        elif i in ids:
            draw.polygon([(x, y-10), (x+10, y), (x, y+10), (x-10, y)],
                         fill=color, outline=BG, width=2)
            if marker.reward_options:
                ring(x, y, 3, BG, BG)
        else:
            ring(x, y, 9, color, color if marker.kind == "Gold" else BG)
            draw.text((x, y-1), SYMBOLS[marker.kind], anchor="mm", font=font(12, True),
                      fill=BG if marker.kind == "Gold" else color)
        if i in ids:
            options = [(x+dx, y+dy) for dx, dy in ((0,-23), (0,23), (25,0), (-25,0))]
            label = max(options, key=lambda p: min((math.dist(p,q) for q in occupied if q != (x,y)), default=0))
            occupied.append(label)
            choice = selected.get(i)
            caption = ids[i]
            if labels and choice:
                row = reward_row(marker, choice.offer) if choice.offer else ""
                if row:
                    caption += " · " + row
                elif choice.bonus:
                    caption += " " + choice.carry
                if choice.bonus:
                    color = yellow
            tag(label, caption, color)
    if start and (focus is None or focus == 0):
        x, y = start
        ring(x, y, 18, ink, None if photo else BG, 6)
        ring(x, y, 16, yellow, width=3)
        if not photo:
            ring(x, y, 5, GOLD, GOLD)
        tag((x, y+31), "START", yellow, 16)
    for j in visible:
        x, y = centers[j]
        active = focus == j
        color = yellow if active else mint if focus is None else PAPER
        r = 19 if active else 16 if focus is None else 13
        if focus is None:
            gap = min((math.dist(centers[j], centers[k]) for k in visible if k != j), default=80)
            r = max(8, min(r, int(gap*.44), int(radius*view.scale*.62)))
        ring(x, y, r+1, ink, color, 3)
        draw.text((x,y-1), str(j+1), anchor="mm", font=font(max(10,r+1), True), fill=ink)
    # Keep a chest identifiable even when the charge number sits on the icon.
    for x, y, edge, kind in hidden_chests:
        center = min((centers[j] for j in visible), key=lambda p: math.dist((x,y), p))
        angle = math.atan2(y-center[1], x-center[0]) if math.dist((x,y), center) > 2 else -math.pi/4
        a, b = center[0]+22*math.cos(angle), center[1]+22*math.sin(angle)
        ring(a, b, 8, edge, ink, 2)
        if kind == "Gold":
            star(a, b)
        else:
            draw.text((a,b-1), "c", anchor="mm", font=font(12, True), fill=PAPER)
    return image


def export_screenshot(path, survey, route, settings, labels=False, circles=True):
    """Draw the full route at the resolution of the registered screenshot."""
    if survey.background is None:
        raise ValueError("Paste or import a game screenshot before exporting placements.")
    h, w = survey.background.shape[:2]
    x, y = survey.origin
    points = [survey.start] + list(route.centers)
    if any(not (x <= px < x+w and y <= py < y+h) for px, py in points):
        raise ValueError("A charge is outside this screenshot. Use a wider view or export the route sheet.")
    image = map_image((w,h), survey, route, settings.radius, View(1, -x, -y),
                      labels=labels, circles=circles)
    image.save(path, format="PNG")


def export_map(path, survey, route, settings, league, terrain=True):
    ids = names(survey.markers)
    height = max(965, 345+len(route.steps)*37)
    image = Image.new("RGB", (1600, height), BG)
    size = 1110, height-175
    view = fit(size, survey, route, settings.radius)
    image.paste(map_image(size, survey, route, settings.radius, view, terrain=terrain), (24, 98))
    pen = ImageDraw.Draw(image)
    profit = route.net_profit
    title = f"Expedition   /   Estimated profit {profit:,.2f} ex" if profit is not None else "Expedition   /   Remnant route"
    if route.chest_only:
        title = f"Currency chests   /   {chest_points(route.score)}"
    pen.text((36, 16), title, font=font(29, True), fill=PAPER)
    pen.text((37, 59), f"{league}     /     {settings.mode}     /     Reach {settings.reach:g} px"
             f"     /     Radius {settings.radius:g} px", font=font(17), fill=MUTED)
    coverage = (f"Chests covered   {len(route.choices)}" if route.chest_only
                else f"{route.remnants} of {len(ids)} remnants")
    subtitle = (f"Shiny = {settings.profit.shiny_weight:g} regular" if route.chest_only
                else f"{route.priced_total:.2f} ex priced")
    pen.text((1162, 22), coverage, font=font(26, True), fill=LILAC)
    pen.text((1163, 60), f"{len(route.steps)} of {settings.count} charges     /     "
             f"{subtitle}", font=font(17), fill=AQUA)
    if profit is not None:
        pen.text((1164, 84), f"{route.estimated_loot:,.2f} ex estimated loot   /   {route.cost:,.2f} ex cost",
                 font=font(16), fill=GOLD)
    pen.text((1164, 112), "PLACEMENT ORDER", font=font(15, True), fill=MUTED)
    for j, step in enumerate(route.steps):
        y = 149+j*37
        pen.text((1164, y), f"{j+1:02d}", font=font(17, True), fill=AQUA)
        label = step_text(step, survey, route, ids)
        value = step_value(step, route) if profit is not None or route.chest_only else ""
        available = 360 - (pen.textlength(value, font=font(16)) + 15 if value else 0)
        while len(label) > 1 and pen.textlength(label, font=font(16)) > available:
            label = label[:-2]+"…"
        pen.text((1206, y), label, font=font(16), fill=PAPER if step.hits else MUTED)
        if value:
            pen.text((1570, y), value, anchor="ra", font=font(16), fill=GOLD if value.startswith("~") else AQUA)
    pen.text((1164, height-180), currency_text(survey.markers, route), font=font(16, True), fill=AQUA)
    pen.text((1164, height-150), "Check the circles against the in-game preview.", font=font(16), fill=GOLD)
    pen.text((1164, height-120), "Terrain can block a suggested placement.", font=font(16), fill=MUTED)
    if profit is not None:
        pen.text((1164, height-90), "~ includes estimates. Cost is deducted once.", font=font(16), fill=MUTED)
        pen.text((1164, height-60), strategy_text(route, settings.mode), font=font(16, True), fill=AQUA)
    legend = ("Numbers mark charge centers. Small rings mark currency. Mint means covered, orange means skipped. "
              "Stars mark shiny chests." if terrain and survey.background is not None
              else "R = remnant      $ = shiny currency      c = currency      ? = mystery      "
                   "x = special site      F = runic monster      Gray = skipped")
    pen.text((35, height-52), legend, font=font(16), fill=MUTED)
    image.save(path, format="PNG")
