import json
import math
import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


from .catalog import ACTIVE, DATA, DEFAULTS, ROOT


LEAGUE = DEFAULTS["league"]
MARKET = "https://poe.ninja/poe2/api/economy/exchange/current/overview?"
FEEDS = ("Currency", "Runes", "Expedition", "SoulCores", "UncutGems", "LineageSupportGems")


def key(name):
    return re.sub("[^a-z0-9]", "", name.casefold())


@dataclass(frozen=True)
class Reward:
    name: str
    count: int = 1
    runes: tuple[str, ...] = ()
    # A recipe can appear on different lines in different panels.
    row: int | None = field(default=None, compare=False)

    @property
    def label(self):
        return f"{self.count}x {self.name}"

    def value(self, prices):
        price = prices.get(key(self.name))
        return None if price is None else price * self.count


RECIPES = tuple(
    Reward(name, count, tuple(runes))
    for name, count, *runes in ACTIVE["payload"]["recipes"]
)
NAMES = {key(r.name): r.name for r in RECIPES}
# These rows can omit the quantity. Never assume one item for a stack with a missing count.
UNCOUNTED = {
    r.name.casefold(): r for r in RECIPES
    if r.count == 1 and (r.name.startswith("Unique ") or r.name in {
        "Rare Unique Item", "Very Rare Unique Item", "Uncut Spirit Gem", "Uncut Support Gem", "Uncut Skill Gem",
    })
}


@lru_cache(maxsize=512)
def possibilities(slots):
    """Empty sockets are wildcards. Filled sockets have fixed positions."""
    return tuple(
        r for r in RECIPES if len(r.runes) <= len(slots)
        and all(not glyph or (i < len(r.runes) and glyph == r.runes[i])
                for i, glyph in enumerate(slots))
    )


def read_reward(text):
    match = re.search(r"(?<!\w)([1-9]\d?|[Iil|])\s*[xX×]\s*(.+)", text)
    if not match:
        name = " ".join(text.split()).casefold().replace("unigue ", "unique ")
        return UNCOUNTED.get(name)
    amount, raw = match.groups()
    count = int(amount) if amount.isdecimal() else 1
    slug = key(raw)
    if len(slug) < 3:
        return None
    name = NAMES.get(slug)
    if not name and len(slug) >= 9:
        # A near miss on the level or tier can multiply an item's price.
        candidates = sorted(
            (SequenceMatcher(None, slug, other).ratio(), other) for other in NAMES
            if abs(len(slug) - len(other)) <= 2
            and re.findall(r"\d+", slug) == re.findall(r"\d+", other)
        )
        if candidates and candidates[-1][0] >= 0.92 and (
            len(candidates) == 1 or candidates[-1][0] - candidates[-2][0] > 0.04
        ):
            name = NAMES[candidates[-1][1]]
    if not name or (count != 1 and "Unique" in name):
        return None
    matched = [r for r in RECIPES if r.name == name and r.count == count]
    return matched[0] if len(matched) == 1 else Reward(name, count)


def exchange_prices(payload):
    core = payload["core"]
    rates = core["rates"]
    base = core["primary"]
    factor = 1.0 if base == "exalted" else float(rates["exalted"])
    names = {item["id"]: item["name"] for item in payload["items"]}
    prices = {}
    for line in payload["lines"]:
        item = line["id"]
        if item not in names or not line.get("primaryValue"):
            continue
        value = float(line["primaryValue"]) * factor
        if item in rates and rates[item]:
            value = factor / float(rates[item])
        if math.isfinite(value) and value > 0:
            prices[key(names[item])] = value
    if not prices:
        raise ValueError("No quotes for this category.")
    # The primary currency can be absent from the list of items for sale.
    divine_rate = 1 if base == "divine" else rates.get("divine")
    if divine_rate and float(divine_rate) > 0:
        value = factor / float(divine_rate)
        if math.isfinite(value) and value > 0:
            prices.setdefault("divineorb", value)
    return prices


def market_prices(league=LEAGUE, refresh=False, directory=DATA):
    """Use hourly quotes, retaining the last good feed for up to a day while offline."""
    cache = directory / ("prices-" + key(league)[:80] + ".json")
    try:
        feeds = json.loads(cache.read_text("utf-8"))
    except (OSError, ValueError):
        feeds = {}
    if not isinstance(feeds, dict):
        feeds = {}
    now = time.time()
    prices = {"exaltedorb": 1.0}
    unavailable = []
    for category in FEEDS:
        saved = feeds.get(category, {})
        if (not isinstance(saved, dict) or type(saved.get("checked")) not in (int, float)
                or not 0 <= saved["checked"] <= now or not isinstance(saved.get("prices"), dict)):
            saved = {}
        if refresh and time.time() - now < 8 and now - saved.get("checked", 0) >= 3600:
            headers = {"User-Agent": "ExpeditionPlanner (desktop tool)"}
            if saved.get("etag"):
                headers["If-None-Match"] = saved["etag"]
            query = urlencode({"league": league, "type": category})
            try:
                with urlopen(Request(MARKET + query, headers=headers), timeout=4) as response:
                    saved = {"prices": exchange_prices(json.load(response)),
                             "checked": now, "etag": response.headers.get("ETag")}
            except HTTPError as exc:
                if exc.code == 304 and saved:
                    saved["checked"] = now
                elif exc.code == 429:
                    refresh = False
            except OSError:
                refresh = False
            except (ValueError, TypeError, KeyError, AttributeError):
                pass
            feeds[category] = saved
        age = now - saved.get("checked", 0)
        if age < 86400:
            prices.update((k, v) for k, v in saved.get("prices", {}).items()
                          if type(v) in (float, int) and 0 < v <= 1e12)
        if age >= 3600:
            unavailable.append(category)
    if any(isinstance(f, dict) and f.get("checked") == now for f in feeds.values()):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            temp = cache.with_suffix(".tmp")
            temp.write_text(json.dumps(feeds), encoding="utf-8")
            temp.replace(cache)
        except OSError:
            pass  # A read-only cache should not discard a successful quote.
    prices["exaltedorb"] = 1.0
    return prices, unavailable
