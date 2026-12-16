"""Pure MLX port of sts2train.derived (inputs v3 combat arithmetic).

Bit-accurate vectorized port of `sts2train/derived.py` designed for `mx.compile` fusion:
  - Zero Python loops over batch/hand/enemies/candidates.
  - Exact deterministic stable ordering in `_greedy` via single-kernel uint64 composite key sort
    (matches PyTorch's two-pass stable sort on (group DESC, key DESC, hand_idx ASC) identically).
"""

from __future__ import annotations

import mlx.core as mx

N_PAIR = 5
N_BUDGET_G = 4
N_BUDGET_E = 2
RATIO_CAP = 4.0

_F = mx.float32
_U32_MAX = mx.array(0xFFFFFFFF, dtype=mx.uint32)


def symlog(t: mx.array) -> mx.array:
    return mx.sign(t) * mx.log1p(mx.abs(t))


def _has(x: dict, cols: dict, name: str) -> bool:
    return name in x and name in cols


def _c(x: dict, cols: dict, buf: str, field: str) -> mx.array:
    return x[buf][..., cols[buf][field]]


def _mask(x: dict, cols: dict) -> mx.array:
    if _has(x, cols, "combat_x"):
        return (_c(x, cols, "combat_x", "valid") == 1).astype(_F)
    return (_c(x, cols, "global_i", "is_combat") == 1).astype(_F)


def _present(x: dict, cols: dict) -> mx.array:
    return _c(x, cols, "hand", "card_id") != 0


def _alive_ehp(x: dict, cols: dict) -> tuple[mx.array, mx.array]:
    alive = _c(x, cols, "enemies", "present") != 0
    ehp = (_c(x, cols, "enemies", "hp").astype(_F) + _c(x, cols, "enemies", "block").astype(_F)) * alive.astype(_F)
    return alive, ehp


def _hand_dmg(x: dict, cols: dict, E: int) -> mx.array:
    hd = x["hand_dmg"]
    hc = cols.get("hand_dmg") or {}
    idx = [hc.get(f"vs_enemy_{j}", j) for j in range(E)]
    if idx == list(range(E)) and hd.shape[-1] == E:
        return hd.astype(_F)
    return mx.take(hd, mx.array(idx, dtype=mx.int32), axis=-1).astype(_F)


def card_hits(x: dict[str, mx.array], cols: dict) -> mx.array:
    if _has(x, cols, "hand_calc"):
        raw = _c(x, cols, "hand_calc", "hits_preview")
    else:
        raw = _c(x, cols, "hand", "hits")
    return mx.maximum(raw.astype(_F), 1.0) * _present(x, cols).astype(_F)


def pair_features(x: dict[str, mx.array], cols: dict, target_all: int) -> mx.array:
    cand = x["cand"]
    B, C = cand.shape[0], cand.shape[1]
    H = x["hand"].shape[1]
    E = x["enemies"].shape[1]

    present = _present(x, cols)                                            # [B, H]
    hits = card_hits(x, cols)                                              # [B, H]
    alive, ehp = _alive_ehp(x, cols)                                       # [B, E]
    total = _hand_dmg(x, cols, E) * mx.expand_dims(hits, -1)               # [B, H, E]

    hs = cand[..., cols["cand"]["hand_slot"]].astype(mx.int32)             # [B, C]
    ts = cand[..., cols["cand"]["target_slot"]].astype(mx.int32)
    hs_ok = (hs >= 0) & (hs < H)
    ts_ok = (ts >= 0) & (ts < E)
    hs_c = mx.where(hs_ok, hs, 0)
    ts_c = mx.where(ts_ok, ts, 0)

    if "cand_n" in x:
        row_ok = mx.arange(C, dtype=mx.int32)[None, :] < x["cand_n"].reshape(-1, 1).astype(mx.int32)
    else:
        row_ok = mx.ones((B, C), dtype=mx.bool_)
    card_ok = hs_ok & mx.take_along_axis(present, hs_c, axis=1) & row_ok   # [B, C]

    hs_exp = mx.broadcast_to(mx.expand_dims(hs_c, -1), (B, C, E))
    D = mx.take_along_axis(total, hs_exp, axis=1)                          # [B, C, E]
    dmg = mx.take_along_axis(D, mx.expand_dims(ts_c, -1), axis=2).squeeze(-1)  # [B, C]
    ehp_t = mx.take_along_axis(ehp, ts_c, axis=1)
    alive_t = mx.take_along_axis(alive, ts_c, axis=1) & ts_ok
    single = (card_ok & alive_t).astype(_F)

    kill = ((dmg >= ehp_t) & (dmg > 0)).astype(_F)
    ratio = mx.clip(dmg / mx.maximum(ehp_t, 1.0), 0.0, RATIO_CAP)

    tgt = mx.take_along_axis(_c(x, cols, "hand", "target"), hs_c, axis=1)
    aoe = (card_ok & (tgt == target_all) & (~ts_ok)).astype(_F)
    kills = ((D >= mx.expand_dims(ehp, 1)) & (D > 0) & mx.expand_dims(alive, 1)).sum(axis=-1).astype(_F)

    out = mx.stack(
        [symlog(dmg) * single, symlog(ehp_t) * single, kill * single, ratio * single, symlog(kills) * aoe],
        axis=-1,
    )
    return out * _mask(x, cols).reshape(B, 1, 1)


def _greedy(v: mx.array, cost: mx.array, playable: mx.array, e0: mx.array) -> mx.array:
    """Vectorized greedy knapsack matching `derived._greedy` bit-identically.

    Orders eligible cards by (group DESC: 2=zero-cost, 1=pos-cost, 0=ineligible; key DESC; hand_idx ASC)
    using a single exact uint64 composite argsort (valid because v >= 0 and cost >= 0 -> key >= 0 finite).
    """
    H = v.shape[-1]
    e0b = e0.reshape(-1, 1, 1)
    costb = mx.broadcast_to(mx.expand_dims(cost, 1), v.shape)
    elig = mx.expand_dims(playable, 1) & (v > 0) & (costb <= e0b)
    zero = costb == 0
    safe_cost = mx.where(zero, 1.0, costb)
    key = mx.where(zero, v, v / safe_cost)
    key = mx.where(elig, key, 0.0).astype(_F)
    key = mx.where(key == 0.0, 0.0, key)                                   # canonicalize -0.0 -> +0.0
    group = mx.where(elig, mx.where(zero, 2, 1), 0).astype(mx.uint64)

    inv_key = (_U32_MAX - key.view(mx.uint32)).astype(mx.uint64)
    idx_tie = mx.arange(H, dtype=mx.uint64)
    composite = ((2 - group) << 40) | (inv_key << 8) | idx_tie
    order = mx.argsort(composite, axis=-1)

    el = mx.take_along_axis(elig, order, axis=-1)
    vs = mx.take_along_axis(v, order, axis=-1) * el.astype(_F)
    cs = mx.take_along_axis(costb, order, axis=-1) * el.astype(_F)
    take = el & (mx.cumsum(cs, axis=-1) <= e0b)
    return (vs * take.astype(_F)).sum(axis=-1)


def turn_budget(x: dict[str, mx.array], cols: dict) -> dict[str, mx.array]:
    en = x["enemies"]
    B, E = en.shape[0], en.shape[1]
    mask = _mask(x, cols)
    alive, ehp = _alive_ehp(x, cols)
    alive_f = alive.astype(_F) * mask.reshape(B, 1)

    e0 = _c(x, cols, "global_i", "energy").astype(_F)
    cc = _c(x, cols, "hand", "cost_current").astype(_F)
    cost = mx.where(cc == -1, mx.broadcast_to(e0.reshape(B, 1), cc.shape), cc)
    playable = _present(x, cols) & (_c(x, cols, "hand", "playable") == 1) & (cc != -2) & (cost >= 0)

    dmg = _hand_dmg(x, cols, E) * mx.expand_dims(card_hits(x, cols), -1)   # [B, H, E]
    block_eff = x["hand_f"][..., cols["hand_f"]["block_eff"]].astype(_F)   # [B, H]
    v = mx.concatenate([mx.swapaxes(dmg, 1, 2), mx.expand_dims(block_eff, 1)], axis=1)  # [B, E+1, H]
    v = mx.maximum(v, 0.0)
    g = _greedy(v, cost, playable, e0)                                     # [B, E+1]

    max_dmg = g[:, :E] * alive_f
    max_block = g[:, E] * mask
    eot = (
        _c(x, cols, "combat_x", "eot_blockable").astype(_F)
        if _has(x, cols, "combat_x")
        else mx.zeros_like(e0)
    )
    shortfall = (
        _c(x, cols, "global_i", "incoming_damage").astype(_F)
        + eot
        - _c(x, cols, "global_i", "block").astype(_F)
        - g[:, E]
    ) * mask
    ehp = ehp * alive_f
    lethal = ((alive_f > 0) & (ehp > 0) & (max_dmg >= ehp)).astype(_F)
    return {"max_dmg": max_dmg, "max_block": max_block, "shortfall": shortfall, "ehp": ehp, "lethal": lethal}


def budget_features(x: dict[str, mx.array], cols: dict) -> tuple[mx.array, mx.array]:
    t = turn_budget(x, cols)
    sf = t["shortfall"]
    g = mx.stack([symlog(t["max_block"]), symlog(sf), (sf > 0).astype(_F), mx.max(t["lethal"], axis=-1)], axis=-1)
    ratio = mx.clip(t["max_dmg"] / mx.maximum(t["ehp"], 1.0), 0.0, RATIO_CAP)
    e = mx.stack([t["lethal"], ratio], axis=-1)
    return g, e
