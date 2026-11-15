"""Derived combat arithmetic for model inputs v3 (2026-11-15; `Policy(inputs_v3=True)`, train --inputs-v3).

Pure torch functions of observation tensors (the dict `features.obs_to_torch` returns: int32 / float32 tensors with a
leading batch axis) and the spec's column map `cols` (`ModelSpec.cols`: buffer -> field -> column). No parameters, no
state, no randomness; every output is float32, finite, and zero where it does not apply (out of combat, absent rows).
Everything here is an *estimate* from visible numbers: it ignores draws, card synergies, Strength gained mid-turn and
random targets.

Binding definitions: SPEC §4 of the inputs-v3 package (scratchpad night/v3/SPEC.md). Summary:

- ``present_i`` = ``hand.card_id != 0``; ``alive_j`` = ``enemies.present != 0``; ``ehp_j`` = ``hp_j + block_j``;
  the per-sample ``mask`` = ``combat_x.valid == 1`` when ``combat_x`` is in both ``x`` and ``cols``, else
  ``global_i.is_combat == 1``. Every output of `pair_features`, `turn_budget` and `budget_features` is multiplied by
  it. `card_hits` is a per-card helper and is not masked (it is 0 on empty hand rows).
- `card_hits`: ``hand_calc.hits_preview`` (when available) else ``hand.hits``, ``max(1, .)`` on present rows.
- `pair_features` (per candidate, N_PAIR = 5): a single-target play of hand row ``hs`` on a live enemy ``ts`` gives
  [symlog(dmg), symlog(ehp), kill, clamp(dmg / max(ehp, 1), 0, 4), 0] with ``dmg = hand_dmg[hs, ts] * hits[hs]``;
  an untargeted play of an AllEnemies card gives [0, 0, 0, 0, symlog(#live enemies it kills)]; every other row 0.
  Rows at or past ``cand_n`` (zero padding, which would otherwise read as "PlayCard hand 0 on enemy 0") are 0.
- `turn_budget`: a greedy knapsack within this turn's energy, per enemy (damage) and for block: eligible cards
  (present, playable, cost not -2, value > 0, cost <= energy; X cost = all the energy) are ordered zero-cost first
  (by value), then by value / cost, ties in hand order, and the prefix whose cumulative cost fits is taken.
- `budget_features`: global [symlog(max_block), symlog(shortfall), shortfall > 0, any lethal], per enemy
  [lethal, clamp(max_dmg / max(ehp, 1), 0, 4)].

Vectorised over batch, hand, enemies and candidates (no Python loop over any of them). Deterministic: the only
reordering is two stable sorts. Owner M calls these through the module (``derived.pair_features``), never by
`from .derived import ...`, so tests can monkeypatch them. This module must not import `.model` (circular import).
"""

from __future__ import annotations

import torch

N_PAIR = 5          # pair_features: per candidate
N_BUDGET_G = 4      # budget_features: global part
N_BUDGET_E = 2      # budget_features: per enemy
RATIO_CAP = 4.0     # damage / effective HP ratios are clamped to [0, RATIO_CAP]

_F = torch.float32


def symlog(t: torch.Tensor) -> torch.Tensor:
    """sign(t) * log1p(|t|) (the model's symlog, redefined here: derived must not import .model)."""
    return torch.sign(t) * torch.log1p(torch.abs(t))


def _has(x: dict, cols: dict, name: str) -> bool:
    return name in x and name in cols


def _c(x: dict, cols: dict, buf: str, field: str) -> torch.Tensor:
    """Column `field` of buffer `buf` (all leading axes kept)."""
    return x[buf][..., cols[buf][field]]


def _mask(x: dict, cols: dict) -> torch.Tensor:
    """[B] float32: 1 where the derived features apply (player-side combat / combat), else 0."""
    if _has(x, cols, "combat_x"):
        return (_c(x, cols, "combat_x", "valid") == 1).to(_F)
    return (_c(x, cols, "global_i", "is_combat") == 1).to(_F)


def _present(x: dict, cols: dict) -> torch.Tensor:
    """[B, H] bool: hand rows holding a card."""
    return _c(x, cols, "hand", "card_id") != 0


def _alive_ehp(x: dict, cols: dict) -> tuple[torch.Tensor, torch.Tensor]:
    """([B, E] bool alive, [B, E] float32 hp + block of live enemies, 0 elsewhere)."""
    alive = _c(x, cols, "enemies", "present") != 0
    ehp = (_c(x, cols, "enemies", "hp").to(_F) + _c(x, cols, "enemies", "block").to(_F)) * alive.to(_F)
    return alive, ehp


def _hand_dmg(x: dict, cols: dict, E: int) -> torch.Tensor:
    """[B, H, E] float32 per-hit damage of hand row i on enemy row j (hand_dmg columns vs_enemy_0..E-1)."""
    hd = x["hand_dmg"]
    hc = cols.get("hand_dmg") or {}
    idx = [hc.get(f"vs_enemy_{j}", j) for j in range(E)]
    if idx == list(range(E)) and hd.shape[-1] == E:
        return hd.to(_F)
    return hd[..., torch.tensor(idx, device=hd.device)].to(_F)


def card_hits(x: dict[str, torch.Tensor], cols: dict) -> torch.Tensor:
    """Hits per play of each hand row -> [B, H] float32, >= 1 on rows with a card, 0 on empty rows."""
    if _has(x, cols, "hand_calc"):
        raw = _c(x, cols, "hand_calc", "hits_preview")
    else:
        raw = _c(x, cols, "hand", "hits")
    return torch.clamp(raw.to(_F), min=1.0) * _present(x, cols).to(_F)


def pair_features(x: dict[str, torch.Tensor], cols: dict, target_all: int) -> torch.Tensor:
    """Per candidate kill features -> [B, C, N_PAIR] float32 (C = x["cand"].shape[1]); `target_all` = the TargetType
    value of AllEnemies."""
    cand = x["cand"]
    B, C = cand.shape[0], cand.shape[1]
    H = x["hand"].shape[1]
    E = x["enemies"].shape[1]
    dev = cand.device

    present = _present(x, cols)                                         # [B, H]
    hits = card_hits(x, cols)                                           # [B, H]
    alive, ehp = _alive_ehp(x, cols)                                    # [B, E]
    total = _hand_dmg(x, cols, E) * hits.unsqueeze(-1)                  # [B, H, E] damage of one play

    hs = cand[..., cols["cand"]["hand_slot"]].long()                    # [B, C]
    ts = cand[..., cols["cand"]["target_slot"]].long()
    hs_ok = (hs >= 0) & (hs < H)
    ts_ok = (ts >= 0) & (ts < E)
    hs_c = torch.where(hs_ok, hs, torch.zeros_like(hs))
    ts_c = torch.where(ts_ok, ts, torch.zeros_like(ts))

    row_ok = torch.ones(B, C, dtype=torch.bool, device=dev)
    if "cand_n" in x:
        row_ok = torch.arange(C, device=dev).view(1, -1) < x["cand_n"].reshape(-1, 1).to(dev)
    card_ok = hs_ok & torch.gather(present, 1, hs_c) & row_ok           # [B, C]

    D = torch.gather(total, 1, hs_c.unsqueeze(-1).expand(B, C, E))      # [B, C, E] the candidate's card vs every enemy
    dmg = torch.gather(D, 2, ts_c.unsqueeze(-1)).squeeze(-1)            # [B, C]
    ehp_t = torch.gather(ehp, 1, ts_c)
    alive_t = torch.gather(alive, 1, ts_c) & ts_ok
    single = (card_ok & alive_t).to(_F)

    kill = ((dmg >= ehp_t) & (dmg > 0)).to(_F)
    ratio = torch.clamp(dmg / torch.clamp(ehp_t, min=1.0), 0.0, RATIO_CAP)

    tgt = torch.gather(_c(x, cols, "hand", "target"), 1, hs_c)
    aoe = (card_ok & (tgt == target_all) & ~ts_ok).to(_F)
    kills = ((D >= ehp.unsqueeze(1)) & (D > 0) & alive.unsqueeze(1)).sum(-1).to(_F)

    out = torch.stack([symlog(dmg) * single, symlog(ehp_t) * single, kill * single, ratio * single,
                       symlog(kills) * aoe], -1)
    return out * _mask(x, cols).view(B, 1, 1)


def _greedy(v: torch.Tensor, cost: torch.Tensor, playable: torch.Tensor, e0: torch.Tensor) -> torch.Tensor:
    """Greedy value within the energy, per row of v.

    v [B, K, H] values (>= 0), cost [B, H] energy cost per card, playable [B, H] bool, e0 [B] energy -> [B, K].
    Order: zero-cost eligible cards first (by value), then by value / cost; ties keep hand order (two stable sorts:
    by key, then by group); the prefix whose cumulative cost <= e0 is taken.
    """
    e0b = e0.view(-1, 1, 1)
    costb = cost.unsqueeze(1).expand_as(v)
    elig = playable.unsqueeze(1) & (v > 0) & (costb <= e0b)
    zero = costb == 0
    key = torch.where(zero, v, v / torch.where(zero, torch.ones_like(costb), costb))
    key = torch.where(elig, key, torch.zeros_like(key))
    group = torch.where(elig, torch.where(zero, 2, 1), 0).to(torch.int32)
    o1 = torch.sort(key, dim=-1, descending=True, stable=True).indices
    o2 = torch.sort(torch.gather(group, -1, o1), dim=-1, descending=True, stable=True).indices
    order = torch.gather(o1, -1, o2)
    el = torch.gather(elig, -1, order)
    vs = torch.gather(v, -1, order) * el.to(_F)
    cs = torch.gather(costb, -1, order) * el.to(_F)
    take = el & (torch.cumsum(cs, -1) <= e0b)
    return (vs * take.to(_F)).sum(-1)


def turn_budget(x: dict[str, torch.Tensor], cols: dict) -> dict[str, torch.Tensor]:
    """Greedy turn budget -> {"max_dmg": [B, E], "max_block": [B], "shortfall": [B], "ehp": [B, E], "lethal": [B, E]}
    (float32; lethal 0/1)."""
    en = x["enemies"]
    B, E = en.shape[0], en.shape[1]
    mask = _mask(x, cols)                                               # [B]
    alive, ehp = _alive_ehp(x, cols)
    alive_f = alive.to(_F) * mask.view(B, 1)

    e0 = _c(x, cols, "global_i", "energy").to(_F)                       # [B]
    cc = _c(x, cols, "hand", "cost_current").to(_F)                     # [B, H]
    cost = torch.where(cc == -1, e0.view(B, 1).expand_as(cc), cc)
    playable = _present(x, cols) & (_c(x, cols, "hand", "playable") == 1) & (cc != -2) & (cost >= 0)

    dmg = _hand_dmg(x, cols, E) * card_hits(x, cols).unsqueeze(-1)     # [B, H, E]
    block_eff = x["hand_f"][..., cols["hand_f"]["block_eff"]].to(_F)    # [B, H]
    v = torch.cat([dmg.transpose(1, 2), block_eff.unsqueeze(1)], 1)     # [B, E + 1, H]
    v = torch.clamp(v, min=0.0)
    g = _greedy(v, cost, playable, e0)                                  # [B, E + 1]

    max_dmg = g[:, :E] * alive_f
    max_block = g[:, E] * mask
    eot = _c(x, cols, "combat_x", "eot_blockable").to(_F) if _has(x, cols, "combat_x") else torch.zeros_like(e0)
    shortfall = (_c(x, cols, "global_i", "incoming_damage").to(_F) + eot
                 - _c(x, cols, "global_i", "block").to(_F) - g[:, E]) * mask
    ehp = ehp * alive_f
    lethal = ((alive_f > 0) & (ehp > 0) & (max_dmg >= ehp)).to(_F)
    return {"max_dmg": max_dmg, "max_block": max_block, "shortfall": shortfall, "ehp": ehp, "lethal": lethal}


def budget_features(x: dict[str, torch.Tensor], cols: dict) -> tuple[torch.Tensor, torch.Tensor]:
    """turn_budget as model features -> (global [B, N_BUDGET_G], per enemy [B, E, N_BUDGET_E]) float32."""
    t = turn_budget(x, cols)
    sf = t["shortfall"]
    g = torch.stack([symlog(t["max_block"]), symlog(sf), (sf > 0).to(_F), t["lethal"].amax(-1)], -1)
    ratio = torch.clamp(t["max_dmg"] / torch.clamp(t["ehp"], min=1.0), 0.0, RATIO_CAP)
    e = torch.stack([t["lethal"], ratio], -1)
    return g, e
