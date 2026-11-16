"""Official evaluation settings, independent of torch and the simulator.

N is greedy network inference. S uses the frozen S1 fight-search preset.
See docs/eval-settings-2026-11-16.md.
"""
from types import MappingProxyType

HP_W = 0.2
ROLL_CAP = 600
ALGORITHM = "honest-outcome-v1"
S1 = MappingProxyType(dict(rooms="elite+boss", K=6, R=8, when="always", seed=0))
FIGHT_SEARCH_PRESETS = MappingProxyType({"S1": S1})


def fight_search_preset(name: str) -> dict:
    """Return a fresh config. A preset's algorithm and leaf are fixed by this module."""
    try:
        return dict(FIGHT_SEARCH_PRESETS[name], preset=name)
    except KeyError:
        raise ValueError(f"unknown fight-search preset {name!r}") from None


def validate_preset(config: dict) -> None:
    name = config.get("preset")
    if name is not None:
        expected = fight_search_preset(name)
        if any(config.get(k) != v for k, v in expected.items()):
            raise ValueError(f"{name} parameters differ from the official preset")
