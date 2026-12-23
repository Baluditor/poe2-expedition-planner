"""Keep scouting and pricing preferences on this PC, separate from shared maps."""
import json
from dataclasses import asdict, dataclass

from .planner import CHESTS, LEGACY_MODES, MODES, Profit
from .rewards import DATA, LEAGUE, key


@dataclass(frozen=True)
class Preferences:
    league: str = LEAGUE
    auto_prices: bool = True
    profit: Profit = Profit()
    mode: str = CHESTS

    def __post_init__(self):
        if not isinstance(self.league, str) or not key(self.league) or len(self.league) > 80:
            raise ValueError("Enter the league name as it appears on poe.ninja.")
        if type(self.auto_prices) is not bool or not isinstance(self.profit, Profit) or self.mode not in MODES:
            raise ValueError("Invalid pricing preferences.")

    @classmethod
    def load(cls, directory=DATA):
        try:
            raw = json.loads((directory / "profit.json").read_text("utf-8"))
            mode = raw.get("mode", CHESTS)
            return cls(raw["league"], raw["auto_prices"], Profit(**raw["profit"]), LEGACY_MODES.get(mode, mode))
        except (OSError, KeyError, TypeError, ValueError):
            return cls()

    def save(self, directory=DATA):
        directory.mkdir(parents=True, exist_ok=True)
        temp = directory / "profit.tmp"
        temp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        temp.replace(directory / "profit.json")
