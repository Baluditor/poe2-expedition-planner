"""Versioned read-only game data. Each app session uses one complete snapshot."""
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).parent
DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Expedition Planner"
CATALOG = "catalog-v1.json"
MAX_BYTES = 512 * 1024
ICONS = set("currency:Chest currency:Gold map:ChestCrisp map:StartCrisp map:MysteryCrisp "
            "map:StartSharp map:Remnant map:X map:Gold map:Chest map:Start map:Mystery".split())
FIELDS = {"regular", "rare", "unread", "mystery", "monster", "carry", "cost"}


def encode(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def create_catalog(directory, revision):
    payload = {name: json.loads((directory / f"{name}.json").read_text("utf-8"))
               for name in ("defaults", "features", "recipes")}
    record = dict(schema=1, revision=revision, payload=payload)
    data = encode(dict(record, sha256=hashlib.sha256(encode(record)).hexdigest()))
    parse_catalog(data)
    return data


def parse_catalog(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Reference data exceeds the download limit.")
    try:
        record = json.loads(data)
        digest = record.pop("sha256")
        if (record["schema"] != 1 or type(record["revision"]) is not int
                or not 1 <= record["revision"] <= 2**53
                or digest != hashlib.sha256(encode(record)).hexdigest()):
            raise ValueError("Invalid reference data version or checksum.")
        payload = record["payload"]
        defaults = payload["defaults"]
        amounts = defaults["profit"]
        league = defaults["league"]
        if (not isinstance(league, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 .'-]{0,79}", league)
                or set(amounts) != FIELDS
                or any(type(x) not in (int, float) or not 0 <= x <= 1e9 for x in amounts.values())):
            raise ValueError("Invalid league or profit estimates.")
        features = payload["features"]
        recipes = payload["recipes"]
        if (not isinstance(features, list) or not 15 <= len(features) <= 256
                or not isinstance(recipes, list) or not 100 <= len(recipes) <= 3000):
            raise ValueError("Incomplete icon or recipe data.")
        names = set()
        for row in features:
            if not isinstance(row, list) or len(row) != 2:
                raise ValueError("Invalid icon entry.")
            name, pixels = row
            size = 324 if name in ICONS else 400 if name == "book" else 576
            if (name in names or (name not in ICONS | {"empty", "book"}
                                  and not re.fullmatch("[A-Z][A-Za-z '-]{0,47}", name))
                    or len(pixels) != size or not re.fullmatch("[0-9a-fA-F]+", pixels)):
                raise ValueError("Invalid icon template.")
            names.add(name)
        if not (ICONS | {"empty", "book"}) <= names or len(names - ICONS) < 4:
            raise ValueError("Missing essential recognition templates.")
        glyphs = names - ICONS - {"empty", "book"}
        for row in recipes:
            if (not isinstance(row, list) or not 3 <= len(row) <= 12
                    or not isinstance(row[0], str) or not row[0].isprintable()
                    or not 1 <= len(row[0].strip()) <= 120 or type(row[1]) is not int
                    or not 1 <= row[1] <= 99 or not all(g in glyphs for g in row[2:])):
                raise ValueError("Invalid recipe or unknown glyph.")
        return record
    except (AttributeError, IndexError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid reference data.") from exc


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def active_catalog(bundled, directory):
    try:
        with (directory / CATALOG).open("rb") as file:
            saved = parse_catalog(file.read(MAX_BYTES + 1))
        if saved["revision"] > bundled["revision"]:
            return saved
    except (OSError, ValueError):
        pass
    return bundled


def stage_catalog(data, directory, current):
    candidate = parse_catalog(data)
    latest = active_catalog(current, directory)
    if candidate["revision"] > latest["revision"]:
        atomic_write(directory / CATALOG, data)
        return candidate["revision"]
    return latest["revision"]


if getattr(sys, "frozen", False):
    BUNDLED = parse_catalog((ROOT / CATALOG).read_bytes())
    ACTIVE = BUNDLED if "--self-test" in sys.argv else active_catalog(BUNDLED, DATA)
else:
    # Development and tests always read the files in the checkout.
    BUNDLED = ACTIVE = parse_catalog(create_catalog(ROOT, 1))

DEFAULTS = ACTIVE["payload"]["defaults"]
