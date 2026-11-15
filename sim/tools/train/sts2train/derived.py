"""Derived combat arithmetic for model inputs v3 (2026-11-15; `Policy(inputs_v3=True)`, train --inputs-v3).

Pure torch functions of observation tensors (the dict `features.obs_to_torch` returns: int32 / float32 tensors with a
leading batch axis) and the spec's column map `cols` (`ModelSpec.cols`: buffer -> field -> column). No parameters, no
state, no randomness; every output is float32, finite, and zero where it does not apply (out of combat, absent rows).
Everything here is an *estimate* from visible numbers: it ignores draws, card synergies, Strength gained mid-turn and
random targets.

SKELETON (inputs v3 step 0): the signatures, shapes and constants below are binding (SPEC §4); the bodies return zeros
of the stated shapes until owner D replaces them. Owner M calls these through the module (``derived.pair_features``),
never by `from .derived import ...`, so tests can monkeypatch them.
"""

from __future__ import annotations

import torch

N_PAIR = 5          # pair_features: per candidate
N_BUDGET_G = 4      # budget_features: global part
N_BUDGET_E = 2      # budget_features: per enemy
RATIO_CAP = 4.0     # damage / effective HP ratios are clamped to [0, RATIO_CAP]


def card_hits(x: dict[str, torch.Tensor], cols: dict) -> torch.Tensor:
    """Hits per play of each hand row -> [B, H] float32, >= 1 on rows with a card, 0 on empty rows."""
    h = x["hand"]
    return torch.zeros(h.shape[0], h.shape[1], dtype=torch.float32, device=h.device)


def pair_features(x: dict[str, torch.Tensor], cols: dict, target_all: int) -> torch.Tensor:
    """Per candidate kill features -> [B, C, N_PAIR] float32 (C = x["cand"].shape[1]); `target_all` = the TargetType
    value of AllEnemies."""
    c = x["cand"]
    return torch.zeros(c.shape[0], c.shape[1], N_PAIR, dtype=torch.float32, device=c.device)


def turn_budget(x: dict[str, torch.Tensor], cols: dict) -> dict[str, torch.Tensor]:
    """Greedy turn budget -> {"max_dmg": [B, E], "max_block": [B], "shortfall": [B], "ehp": [B, E], "lethal": [B, E]}
    (float32; lethal 0/1)."""
    en = x["enemies"]
    B, E = en.shape[0], en.shape[1]
    z = lambda *s: torch.zeros(*s, dtype=torch.float32, device=en.device)  # noqa: E731
    return {"max_dmg": z(B, E), "max_block": z(B), "shortfall": z(B), "ehp": z(B, E), "lethal": z(B, E)}


def budget_features(x: dict[str, torch.Tensor], cols: dict) -> tuple[torch.Tensor, torch.Tensor]:
    """turn_budget as model features -> (global [B, N_BUDGET_G], per enemy [B, E, N_BUDGET_E]) float32."""
    en = x["enemies"]
    B, E = en.shape[0], en.shape[1]
    return (torch.zeros(B, N_BUDGET_G, dtype=torch.float32, device=en.device),
            torch.zeros(B, E, N_BUDGET_E, dtype=torch.float32, device=en.device))
