"""Training diagnostics (read-only): the measurements behind the monitoring groups A-G of `sts2train.monitor`
(docs/training-monitoring-2026-11-14.md). Nothing here changes a parameter, an optimizer state, a rollout array or
any random generator the trainer uses: every forward runs under ``torch.no_grad`` on copies of stored observations,
the sampling uses its own ``numpy.random.Generator``, and the one temporary write (the ablation of an input path,
group E) puts the exact same tensor back before returning.

Decision types (group A). Each stored decision gets exactly one of PART_TYPES, from the observation it was taken at
(``global_i.decision_kind`` = the RunPhase of the decision, ``global_i.is_combat``, ``global_i.prompt_kind``), the
candidate table (``cand.kind``) and, inside combat, the kind of the action taken:

    decision_kind  condition                                                    type
    Combat         chosen kind PlayCard                                         combat_play
    Combat         chosen kind EndTurn                                          combat_end
    Combat         chosen kind UsePotion / DiscardPotion                        combat_potion
    Prompt         is_combat (hand select / upgrade / pile pick in a fight)     combat_prompt
    Prompt         prompt_kind CardReward (out of combat)                       card_reward
    Prompt         any other prompt out of combat (deck upgrade / remove ...)   prompt
    CardReward     (the opened card screen)                                     card_reward
    Rewards        a TakeRewardCard / TakeRewardAlternative row is legal        card_reward
    Rewards        otherwise (gold, potion, relic, proceed)                     reward_other
    Treasure                                                                    reward_other
    Map                                                                         map
    RestSite                                                                    rest
    Shop                                                                        shop
    Event                                                                       event
    anything else (Combat with another chosen kind, Victory / Defeat)           other

The aggregate ``combat`` = combat_play + combat_end + combat_potion (every Combat decision). The three combat_* splits
go by the action taken (a state-level split does not exist: every combat state offers both PlayCard and EndTurn), so
their entropy / KL describe "states where the policy played a card" etc."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext

import numpy as np
import torch
import torch.nn.functional as F

PART_TYPES = ("combat_play", "combat_end", "combat_potion", "combat_prompt", "card_reward", "reward_other", "map",
              "rest", "shop", "event", "prompt", "other")
AGG_TYPES = {"combat": ("combat_play", "combat_end", "combat_potion")}
ALL_TYPES = PART_TYPES + tuple(AGG_TYPES)
TYPE_ID = {t: i for i, t in enumerate(PART_TYPES)}

DORMANT_TAU = 0.025         # Sokar et al. 2023: a unit is dormant when its mean |activation| <= tau x the layer mean
SRANK_DELTA = 0.01          # Kumar et al. 2021: srank = smallest k with sum_{i<=k} sigma_i >= (1 - delta) sum sigma

# Group E: the tensor each zero-initialised outlet is added to ("out" = that module's output; "out2d" = only its
# calls with a 2-D output). Proxies (the real summand is not a module output) are marked in PROXY_BASE.
OUTLET_BASE = {"v2_route": ("node_mlp.l1", "out"), "v2_event": ("event_mlp.l1", "out"),
               "v2_shop_card": ("shop_mlp.l1", "out"), "v2_route_cur": ("map_proj", "out2d"),
               "v2_rc_pool": ("global_mlp", "out"), "v2_rc_cand": ("c_state", "out"),
               "v2_deck_cand": ("c_state", "out"),
               # inputs for the Fool: each adds to the first pre-activation of the encoder it feeds
               "fool_arrows": ("global_mlp.l1", "out"), "fool_enemy": ("enemy_mlp.l1", "out"),
               "fool_hand": ("card_mlp.l1", "out"),
               # inputs v3: the enemy / global encoders' first pre-activation, and the candidate pre-activation
               "v3_enemy": ("enemy_mlp.l1", "out"), "v3_global": ("global_mlp.l1", "out"),
               "v3_pair": ("c_state", "out"),
               "v4_hand": ("card_mlp.l1", "out"), "v4_pair": ("c_state", "out"),
               "v4_offer_pair": ("c_state", "out"), "v4_relic": ("relic_mlp.l1", "out"),
               "v4_power": ("power_mlp.l1", "out"), "v4_global": ("global_mlp.l1", "out")}
# outlets that act on id tables (rows = vocabulary ids, not samples): no forward-hook probe; their ratios come from
# static_outlet_ratio / effect_outlet_ratios / fool_tags_ratio
TABLE_OUTLETS = ("v2_static", "fool_tags")
PROXY_BASE = {"v4_pair": "candidate state preactivation", "v4_offer_pair": "candidate state preactivation", "v2_rc_pool": "the global table token (the pooled card-reward token it is added to is not a module "
                            "output)",
              "v2_rc_cand": "the state's term c_state(state) of every candidate's pre-activation",
              "v2_deck_cand": "the state's term c_state(state) of every candidate's pre-activation",
              "v3_pair": "the state's term c_state(state) of every candidate's pre-activation"}


def _f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


# ------------------------------------------------------------------------------------------------ A: decision types


class DecisionTyper:
    """Per-decision type ids (PART_TYPES) of a rollout store, computed on its device (one small host read)."""

    def __init__(self, spec):
        gc, cc = spec.cols["global_i"], spec.cols["cand"]
        self.c_dk, self.c_isc, self.c_pk = gc["decision_kind"], gc["is_combat"], gc["prompt_kind"]
        self.c_kind = cc["kind"]
        ph = list(spec.enum_names["RunPhase"])
        ak = list(spec.enum_names["RunActionKind"])
        pk = list(spec.enum_names.get("ChoicePromptKind") or [])
        idx = lambda lst, n: lst.index(n) if n in lst else -999  # noqa: E731
        self.ph = {n: idx(ph, n) for n in ("Combat", "Prompt", "CardReward", "Rewards", "Treasure", "Map",
                                           "RestSite", "Shop", "Event")}
        self.ak = {n: idx(ak, n) for n in ("PlayCard", "EndTurn", "UsePotion", "DiscardPotion", "TakeRewardCard",
                                           "TakeRewardAlternative")}
        self.pk_card_reward = idx(pk, "CardReward")

    def store_columns(self, store) -> dict[str, np.ndarray]:
        """{dk, is_combat, prompt_kind, chosen_kind, has_pick} [T, N] host arrays."""
        gi = store.obs["global_i"]
        cand = store.obs["cand"]
        kinds = cand[..., self.c_kind]                                       # [T, N, R]
        R = kinds.shape[-1]
        act = torch.from_numpy(np.ascontiguousarray(store.actions)).to(kinds.device).clamp(0, R - 1)
        chosen = kinds.gather(2, act.unsqueeze(-1)).squeeze(-1)
        n = torch.from_numpy(np.ascontiguousarray(store.cand_n_h)).to(kinds.device)
        ok = torch.arange(R, device=kinds.device).view(1, 1, -1) < n.unsqueeze(-1)
        pick = (((kinds == self.ak["TakeRewardCard"]) | (kinds == self.ak["TakeRewardAlternative"])) & ok).any(-1)
        out = torch.stack([gi[..., self.c_dk].long(), gi[..., self.c_isc].long(), gi[..., self.c_pk].long(),
                           chosen.long(), pick.long()]).cpu().numpy()
        return dict(zip(("dk", "is_combat", "prompt_kind", "chosen_kind", "has_pick"), out))

    def classify(self, dk, is_combat, prompt_kind, chosen_kind, has_pick) -> np.ndarray:
        """int8 PART_TYPES ids (any shape; numpy)."""
        P, A, T = self.ph, self.ak, TYPE_ID
        out = np.full(np.shape(dk), T["other"], dtype=np.int8)
        cmb = dk == P["Combat"]
        out[cmb & (chosen_kind == A["PlayCard"])] = T["combat_play"]
        out[cmb & (chosen_kind == A["EndTurn"])] = T["combat_end"]
        out[cmb & ((chosen_kind == A["UsePotion"]) | (chosen_kind == A["DiscardPotion"]))] = T["combat_potion"]
        pr = dk == P["Prompt"]
        out[pr] = T["prompt"]
        out[pr & (prompt_kind == self.pk_card_reward)] = T["card_reward"]
        out[pr & (is_combat != 0)] = T["combat_prompt"]
        out[dk == P["CardReward"]] = T["card_reward"]
        rw = dk == P["Rewards"]
        out[rw] = T["reward_other"]
        out[rw & (has_pick != 0)] = T["card_reward"]
        out[dk == P["Treasure"]] = T["reward_other"]
        for ph, t in (("Map", "map"), ("RestSite", "rest"), ("Shop", "shop"), ("Event", "event")):
            out[dk == P[ph]] = T[t]
        return out

    def store_types(self, store) -> np.ndarray:
        """[T * N] int8 type ids of the store's decisions (invalid slots get one too: callers index by valid)."""
        c = self.store_columns(store)
        return self.classify(**c).reshape(-1)


def type_masks(types: np.ndarray) -> dict[str, np.ndarray]:
    """{type: bool mask} for every PART type present plus the aggregates (present when a member is)."""
    out = {t: types == i for t, i in TYPE_ID.items()}
    out = {t: m for t, m in out.items() if m.any()}
    for agg, parts in AGG_TYPES.items():
        ms = [out[p] for p in parts if p in out]
        if ms:
            out[agg] = np.logical_or.reduce(ms)
    return out


def _ev(ret: np.ndarray, val: np.ndarray) -> float | None:
    if len(ret) < 2:
        return None
    vr = float(np.var(ret))
    return (1.0 - float(np.var(ret - val)) / vr) if vr > 1e-12 else None


def by_type_basic(types: np.ndarray, adv: np.ndarray, ret: np.ndarray, val: np.ndarray, cand_n: np.ndarray,
                  logp_old: np.ndarray) -> dict:
    """Group A, free part (host arrays of the update's valid decisions): share, n, |advantage| mean / std (before the
    normalisation), explained variance of the value, mean candidate count, mean probability of the chosen action
    under the rollout policy (exp of the stored log-probability)."""
    n_all = max(len(types), 1)
    out = {}
    for t, m in type_masks(types).items():
        k = int(m.sum())
        a = np.abs(adv[m])
        p = f"by_type.{t}."
        out[p + "n"] = k
        out[p + "share"] = k / n_all
        out[p + "adv_abs_mean"] = float(a.mean())
        out[p + "adv_abs_std"] = float(a.std())
        out[p + "ev"] = _ev(ret[m], val[m])
        out[p + "cand_n"] = float(cand_n[m].mean())
        out[p + "p_old"] = float(np.exp(logp_old[m].astype(np.float64)).mean())
    return out


# ------------------------------------------------------------------------------------------------ B: advantages


def dist_stats(prefix: str, x: np.ndarray) -> dict:
    """Group B: mean, std, min, max, 5th / 95th percentile of `x` (empty -> nothing)."""
    if not len(x):
        return {}
    x = x.astype(np.float64)
    q = np.percentile(x, [5, 95])
    return {f"{prefix}.mean": float(x.mean()), f"{prefix}.std": float(x.std()), f"{prefix}.min": float(x.min()),
            f"{prefix}.max": float(x.max()), f"{prefix}.p05": float(q[0]), f"{prefix}.p95": float(q[1])}


# ------------------------------------------------------------------------------------------------ sampling


def stratified_sample(types: np.ndarray, flat_idx: np.ndarray, total: int, rng: np.random.Generator) -> np.ndarray:
    """Up to `total` of the flat sample indices `flat_idx` (types aligned), spread evenly over the PART types
    present (water-filling: a type with fewer decisions than its share gives the rest to the others), sorted."""
    groups = [flat_idx[types == i] for i in range(len(PART_TYPES))]
    groups = [g for g in groups if len(g)]
    if not groups:
        return np.zeros(0, dtype=np.int64)
    sizes = np.array([len(g) for g in groups])
    alloc = np.zeros(len(groups), dtype=np.int64)
    left = int(min(total, sizes.sum()))
    open_ = np.ones(len(groups), dtype=bool)
    while left > 0 and open_.any():
        share = max(left // int(open_.sum()), 1)
        for i in np.flatnonzero(open_):
            take = min(share, sizes[i] - alloc[i], left)
            alloc[i] += take
            left -= take
            if alloc[i] >= sizes[i]:
                open_[i] = False
            if left <= 0:
                break
    out = [rng.choice(g, size=int(a), replace=False) if a < len(g) else g for g, a in zip(groups, alloc) if a > 0]
    return np.sort(np.concatenate(out)).astype(np.int64)


def per_type_means(types: np.ndarray, values: dict[str, np.ndarray], shares: dict[str, float], prefix: str,
                   overall_prefix: str | None, min_n: int = 1) -> dict:
    """Per-type means of each `values` array (aligned with `types`, a stratified sample) as by_type.<t>.<prefix><k>,
    and (with `overall_prefix`) the overall value = the share-weighted mean over the PART types (the sample is
    stratified, so its plain mean would over-weight the rare types). The aggregates get the share-weighted mean of
    their members."""
    out = {}
    tm: dict[str, dict[str, float]] = {}
    for t, i in TYPE_ID.items():
        m = types == i
        if int(m.sum()) < min_n:
            continue
        tm[t] = {k: float(v[m].astype(np.float64).mean()) for k, v in values.items()}
        tm[t]["_n"] = int(m.sum())
    for agg, parts in AGG_TYPES.items():
        ps = [p for p in parts if p in tm and shares.get(p)]
        w = sum(shares[p] for p in ps)
        if ps and w > 0:
            tm[agg] = {k: sum(shares[p] * tm[p][k] for p in ps) / w for k in values}
            tm[agg]["_n"] = sum(tm[p]["_n"] for p in ps)
    for t, d in tm.items():
        for k, v in d.items():
            out[f"by_type.{t}.{prefix}{'n' if k == '_n' else k}"] = v
    if overall_prefix is not None:
        ps = [t for t in PART_TYPES if t in tm and shares.get(t)]
        w = sum(shares[t] for t in ps)
        if ps and w > 0:
            for k in values:
                out[f"{overall_prefix}.{k}"] = sum(shares[t] * tm[t][k] for t in ps) / w
            out[f"{overall_prefix}.n"] = int(len(types))
    return out


@contextmanager
def eval_mode(model):
    was = model.training
    model.eval()
    try:
        yield
    finally:
        model.train(was)


def _autocast(amp: bool, device_type: str | None = None):
    if not amp:
        return nullcontext()
    dt = device_type or ("cuda" if torch.cuda.is_available() else ("mps" if (getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()) else "cpu"))
    return torch.autocast(dt, dtype=torch.bfloat16) if dt in ("cuda", "mps") else nullcontext()


def forward_logp(model, x: dict, amp: bool) -> tuple[torch.Tensor, torch.Tensor]:
    """(log-probabilities [B, C] float32, value [B] float32) of `model` on `x` (no graph)."""
    with torch.no_grad(), _autocast(amp):
        logits, v = model(x)
    return F.log_softmax(logits.float(), -1), v.float()


def entropy_of(logp: torch.Tensor) -> torch.Tensor:
    return -(logp.exp() * logp.clamp_min(-1e4)).sum(-1)


def kl_of(logp_p: torch.Tensor, logp_q: torch.Tensor) -> torch.Tensor:
    """KL(p || q) per row (masked rows have p = 0 exactly and contribute 0)."""
    return (logp_p.exp() * (logp_p.clamp_min(-1e4) - logp_q.clamp_min(-1e4))).sum(-1).clamp_min(0.0)


# ------------------------------------------------------------------------------------------------ D: update size


TRUNK_TOP = ("tok_type", "hand_pos", "enemy_pos", "potion_pos", "blocks", "trunk_ln", "state_mlp")


def param_group(name: str, outlets) -> str:
    """Top-level module group of a parameter name: encoders, trunk, policy (candidate scorer), value, aux, and one
    group per zero-initialised input outlet ("in.<outlet>"; the other parameters of the inputs-v2 encoders:
    "in.v2_inner")."""
    top = name.split(".")[0]
    if top in outlets:
        return f"in.{top}"
    if top.startswith("v2_"):
        return "in.v2_inner"
    if top.startswith("eff_"):          # the effect-descriptor encoder (eff_enc; outlets eff_out_* are listed above)
        return "in.eff_inner"
    if top == "value_head":
        return "value"
    if top in ("win_head", "combat_head"):
        return "aux"
    if top in TRUNK_TOP:
        return "trunk"
    if top.startswith("c_") or top == "q_state":
        return "policy"
    return "encoders"


class UpdateSize:
    """Group D: per update ||theta_after - theta_before|| / ||theta_before|| overall and per `param_group`, and the
    per-group gradient norm before clipping (the root-mean-square over the update's minibatches of each minibatch's
    group norm). `grad_probe(model)` is called by the trainer between backward and the gradient clip; it reads the
    gradients (no write) and queues device ops only (no sync)."""

    def __init__(self, model, outlets):
        self.names, self.params = zip(*[(n, p) for n, p in model.named_parameters()])
        groups = [param_group(n, outlets) for n in self.names]
        self.group_names = sorted(set(groups))
        gi = {g: i for i, g in enumerate(self.group_names)}
        self.gid = [gi[g] for g in groups]
        dev = self.params[0].device
        self.gid_t = torch.tensor(self.gid, dtype=torch.long, device=dev)
        self._before: list[torch.Tensor] | None = None
        self._g2: list[torch.Tensor] = []
        self._pos = {id(p): i for i, p in enumerate(self.params)}

    def snapshot(self) -> None:
        with torch.no_grad():
            self._before = [p.detach().clone() for p in self.params]
        self._g2 = []

    def grad_probe(self, model) -> None:
        with torch.no_grad():
            have = [(i, p.grad) for i, p in enumerate(self.params) if p.grad is not None]
            if not have:
                return
            idx, grads = zip(*have)
            try:
                norms = torch._foreach_norm(list(grads))
            except Exception:       # (an older torch / a backend without the fused op)
                norms = [g.norm() for g in grads]
            sq = torch.stack([n.float() for n in norms]) ** 2
            acc = torch.zeros(len(self.group_names), dtype=torch.float32, device=sq.device)
            acc.index_add_(0, self.gid_t[list(idx)].to(sq.device), sq)
            self._g2.append(acc)

    def stats(self) -> dict:
        if self._before is None:
            return {}
        G = len(self.group_names)
        with torch.no_grad():
            d2 = torch.stack([(p.detach().float() - b.float()).pow(2).sum() for p, b in zip(self.params, self._before)])
            w2 = torch.stack([b.float().pow(2).sum() for b in self._before])
            gid = self.gid_t.to(d2.device)
            gd2 = torch.zeros(G, device=d2.device).index_add_(0, gid, d2)
            gw2 = torch.zeros(G, device=d2.device).index_add_(0, gid, w2)
            gg = (torch.stack(self._g2).to(d2.device).mean(0) if self._g2 else torch.full((G,), float("nan"),
                                                                                          device=d2.device))
            host = torch.cat([gd2, gw2, gg, d2.sum().view(1), w2.sum().view(1)]).cpu().numpy().astype(np.float64)
        self._before, self._g2 = None, []
        gd2, gw2, gg = host[:G], host[G:2 * G], host[2 * G:3 * G]
        out = {"upd.delta_norm": math.sqrt(host[-2]), "upd.param_norm": math.sqrt(host[-1]),
               "upd.ratio": math.sqrt(host[-2]) / math.sqrt(host[-1]) if host[-1] > 0 else None}
        for i, g in enumerate(self.group_names):
            out[f"upd.{g}.delta_norm"] = math.sqrt(gd2[i])
            out[f"upd.{g}.param_norm"] = math.sqrt(gw2[i])
            out[f"upd.{g}.ratio"] = math.sqrt(gd2[i]) / math.sqrt(gw2[i]) if gw2[i] > 0 else None
            out[f"upd.{g}.grad_norm"] = math.sqrt(gg[i]) if np.isfinite(gg[i]) else None
        return out


# ------------------------------------------------------------------------------------------------ E: new inputs


def find_outlets(model) -> list[str]:
    """Names of the zero-initialised residual input paths of `model`: the known outlets (model inputs v2:
    `model.V2_OUTLETS` when the model has them; any names a model lists in a ``zero_outlets`` attribute, e.g. the
    effect path) plus every top-level Linear whose weight is exactly zero right now (a fresh zero-init path whose
    name is not listed yet). [] = the model has none (group E emits nothing)."""
    from . import model as M

    names = []
    if getattr(model, "inputs_v2", False):
        names += [n for n in getattr(M, "V2_OUTLETS", ()) if hasattr(model, n)]
    names += [n for n in getattr(model, "zero_outlets", ()) or () if hasattr(model, n)]
    for n, m in model.named_children():
        if isinstance(m, torch.nn.Linear) and n not in names and m.weight.numel() and bool((m.weight == 0).all()):
            names.append(n)
    return list(dict.fromkeys(names))


def outlet_weight_norms(model, outlets) -> dict:
    out = {}
    with torch.no_grad():
        for n in outlets:
            out[f"inputs.{n}.w_norm"] = float(getattr(model, n).weight.float().norm())
    return out


def _row_norms(t: torch.Tensor) -> torch.Tensor:
    return t.detach().float().reshape(-1, t.shape[-1]).norm(dim=-1)


class OutletProbe:
    """Forward hooks that read, on one diagnostic forward, each outlet's output rows and the rows of the tensor it is
    added to (OUTLET_BASE); `ratios()` -> inputs.<outlet>.out_ratio (mean row norm of the outlet's output over the
    rows whose input is non-zero / mean row norm of the base) and inputs.<outlet>.active_frac."""

    def __init__(self, model, outlets):
        # v2_static and the effect outlets act on id tables (rows = vocabulary ids, not samples): their ratios come from
        # static_outlet_ratio / effect_outlet_ratios
        self.model, self.outlets = model, [o for o in outlets if o not in TABLE_OUTLETS and not o.startswith("eff_out")]
        self.acc: dict[str, list[float]] = {}
        self.handles = []
        mods = dict(model.named_modules())
        bases: dict[str, list[str]] = {}
        for o in self.outlets:
            if o in mods:
                self.handles.append(mods[o].register_forward_hook(self._outlet_hook(o)))
            b = OUTLET_BASE.get(o)
            if b and b[0] in mods:
                bases.setdefault(b[0], []).append(o)
        for bname, os_ in bases.items():
            self.handles.append(mods[bname].register_forward_hook(self._base_hook(bname, os_)))

    def _outlet_hook(self, o):
        def hook(mod, inp, out):
            x = inp[0]
            act = _row_norms(x) > 0
            on = _row_norms(out)
            a = self.acc.setdefault(o, [0.0, 0.0, 0.0, 0.0, 0.0])   # out sum, active rows, all rows, base sum, base n
            a[0] += float(on[act].sum())
            a[1] += float(act.sum())
            a[2] += float(act.numel())
        return hook

    def _base_hook(self, bname, outlets):
        def hook(mod, inp, out):
            if OUTLET_BASE[outlets[0]][1] == "out2d" and out.dim() != 2:
                return
            bn = _row_norms(out)
            for o in outlets:
                a = self.acc.setdefault(o, [0.0, 0.0, 0.0, 0.0, 0.0])
                a[3] += float(bn.sum())
                a[4] += float(bn.numel())
        return hook

    def close(self) -> None:
        for h in self.handles:
            h.remove()
        self.handles = []

    def ratios(self) -> dict:
        out = {}
        for o, (s, k, n_all, bs, bn) in self.acc.items():
            if o not in self.outlets:
                continue
            mo = s / k if k else None
            mb = bs / bn if bn else None
            out[f"inputs.{o}.active_frac"] = k / n_all if n_all else None
            out[f"inputs.{o}.out_ratio"] = (mo / mb) if (mo is not None and mb) else None
        return out


def static_outlet_ratio(model) -> dict:
    """v2_static: ||v2_static(card_static)|| / ||card_emb.weight|| over the card rows (ids >= 1)."""
    if not getattr(model, "inputs_v2", False) or not hasattr(model, "v2_static"):
        return {}
    with torch.no_grad():
        W = model.card_emb.weight.float()
        dlt = model.static_residual().float()[1:]
        return {"inputs.v2_static.out_ratio": float(dlt.norm(dim=-1).mean() / W[1:].norm(dim=-1).mean().clamp_min(1e-12)),
                "inputs.v2_static.active_frac": 1.0}


def fool_tags_ratio(model) -> dict:
    """fool_tags: ||fool_tags(card_tags)|| / ||card_emb.weight|| over the card rows (ids >= 1); active_frac = share of
    card ids with at least one tag. {} without the inputs for the Fool."""
    if not getattr(model, "inputs_fool", False) or not hasattr(model, "fool_tags"):
        return {}
    with torch.no_grad():
        W = model.card_emb.weight.float()
        r = model.tags_residual().float()[1:]
        return {"inputs.fool_tags.out_ratio": float(r.norm(dim=-1).mean() / W[1:].norm(dim=-1).mean().clamp_min(1e-12)),
                "inputs.fool_tags.active_frac": float((model._ct_mask[1:] != 0).float().mean())}


def effect_outlet_ratios(model) -> dict:
    """The effect-descriptor outlets (model.EFFECT_OUTLETS: eff_out_<kind> adds a residual to that kind's id table,
    eff_out_item_<kind> to item_emb's rows of that kind): inputs.<outlet>.out_ratio = mean row norm of the residual /
    mean row norm of the table it is added to, over the ids >= 1; inputs.<outlet>.active_frac = share of those ids
    whose descriptor row is not empty (has_def or has_text). {} without effect descriptors."""
    if not getattr(model, "inputs_effects", False):
        return {}
    from .model import ID_EMBEDDINGS, ITEM_KINDS_EFF
    from .effects import EFFECT_KINDS

    out = {}
    with torch.no_grad():
        res = model._effect_residuals()
        T = model.id_tables()
        fields = list((model.spec.effects or {}).get("fields") or [])
        for k in EFFECT_KINDS:
            rows = getattr(model, f"eff_rows_{k}")
            cols = [fields.index(c) for c in ("has_def", "has_text") if c in fields]
            act = (rows[1:, cols] != 0).any(-1) if cols else (rows[1:] != 0).any(-1)
            frac = float(act.float().mean()) if act.numel() else None
            base = (model.card_table() if (k == "cards" and (getattr(model, "inputs_v2", False)
                                                              or getattr(model, "inputs_fool", False)))
                    else getattr(model, ID_EMBEDDINGS[k]).weight).float()[1:]
            r = res[k].float()[1:]
            out[f"inputs.eff_out_{k}.out_ratio"] = float(r.norm(dim=-1).mean() / base.norm(dim=-1).mean().clamp_min(1e-12))
            out[f"inputs.eff_out_{k}.active_frac"] = frac
            if k in ITEM_KINDS_EFF and f"item_{k}" in T:
                ri = res[f"item_{k}"].float()[1:]
                bi = model.item_emb.weight.float()[1:ri.shape[0] + 1]
                out[f"inputs.eff_out_item_{k}.out_ratio"] = float(ri.norm(dim=-1).mean()
                                                                   / bi.norm(dim=-1).mean().clamp_min(1e-12))
                out[f"inputs.eff_out_item_{k}.active_frac"] = frac
    return out


@contextmanager
def ablated(model, name: str):
    """Temporarily zero the weight of outlet `name` (and its bias, if any); the very same values are copied back."""
    mod = getattr(model, name)
    saved = {k: p.detach().clone() for k, p in mod.named_parameters(recurse=False)}
    try:
        with torch.no_grad():
            for k, p in mod.named_parameters(recurse=False):
                p.zero_()
        yield
    finally:
        with torch.no_grad():
            for k, p in mod.named_parameters(recurse=False):
                p.copy_(saved[k])


# ------------------------------------------------------------------------------------------------ F: plasticity


def plasticity_layers(model) -> dict[str, tuple[torch.nn.Module, str]]:
    """{label: (module, activation)}: the layers whose units the dormant-unit fraction is measured on. activation
    "relu" / "gelu" = applied to the module's output by the model (functional), "id" = the module is the activation."""
    out = {}
    mods = dict(model.named_modules())
    for n in ("global_mlp.l1", "global_mlp.l2", "c_l2"):
        if n in mods:
            out[n] = (mods[n], "relu")
    for top in ("state_mlp", "value_head", "win_head", "combat_head"):
        seq = mods.get(top)
        if isinstance(seq, torch.nn.Sequential):
            for i, m in enumerate(seq):
                if isinstance(m, torch.nn.ReLU):
                    out[f"{top}.{i}"] = (m, "id")
    for n, m in mods.items():
        if n.startswith("blocks.") and n.endswith(".ff1"):
            out[n] = (m, "gelu")
    return out


class PlasticityProbe:
    """Hooks that collect per-unit mean |activation| of `plasticity_layers` (c_l2: only the legal candidate rows) and
    the trunk features (state_mlp output) on one forward."""

    def __init__(self, model, cand_valid: torch.Tensor | None):
        self.sums: dict[str, torch.Tensor] = {}
        self.counts: dict[str, int] = {}
        self.state: list[torch.Tensor] = []
        self.handles = []
        self.valid = cand_valid
        for label, (m, act) in plasticity_layers(model).items():
            self.handles.append(m.register_forward_hook(self._hook(label, act)))
        if hasattr(model, "state_mlp"):
            self.handles.append(model.state_mlp.register_forward_hook(
                lambda mod, inp, out: self.state.append(out.detach().float())))

    def _hook(self, label, act):
        def hook(mod, inp, out):
            a = out.detach().float()
            a = F.relu(a) if act == "relu" else F.gelu(a) if act == "gelu" else a
            if label == "c_l2" and self.valid is not None and a.dim() == 3 and a.shape[:2] == self.valid.shape:
                a = a[self.valid]
            a = a.reshape(-1, a.shape[-1]).abs()
            if not len(a):
                return
            self.sums[label] = self.sums.get(label, 0) + a.sum(0)
            self.counts[label] = self.counts.get(label, 0) + a.shape[0]
        return hook

    def close(self) -> None:
        for h in self.handles:
            h.remove()
        self.handles = []

    def stats(self) -> dict:
        out = {}
        dorm_units = all_units = 0
        for label, s in self.sums.items():
            score = s / max(self.counts[label], 1)
            mean = score.mean()
            frac = float((score <= DORMANT_TAU * mean).float().mean()) if float(mean) > 0 else 1.0
            out[f"plast.dormant.{label}"] = frac
            dorm_units += frac * score.numel()
            all_units += score.numel()
        if all_units:
            out["plast.dormant_frac"] = dorm_units / all_units
        if self.state:
            st = torch.cat(self.state, 0)
            out.update(srank_stats(st, "plast"))
        return out


def srank_stats(feat: torch.Tensor, prefix: str) -> dict:
    """srank_delta of features [B, s] (uncentred, Kumar et al. 2021) and srank / min(B, s)."""
    try:
        sv = torch.linalg.svdvals(feat.double().cpu())
    except Exception:
        return {}
    tot = float(sv.sum())
    if tot <= 0:
        return {f"{prefix}.srank": 0, f"{prefix}.srank_frac": 0.0}
    k = int(np.searchsorted(np.cumsum(sv.numpy()) / tot, 1.0 - SRANK_DELTA) + 1)
    return {f"{prefix}.srank": k, f"{prefix}.srank_frac": k / max(min(feat.shape), 1)}


# ------------------------------------------------------------------------------------------------ G: system


def _run(cmd: list[str], timeout: float = 3.0) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


class SysSampler:
    """Group G: cheap system readings. Every update: 1-minute load, disk free under the run directory, process RSS and
    host memory where the OS gives them without a subprocess (psutil if installed, else /proc on Linux); on macOS
    without psutil the RSS / host memory come from `ps` / `vm_stat` every `slow_every` updates. GPU utilisation /
    temperature: torch.cuda.utilization / temperature (need pynvml), else `nvidia-smi` every `slow_every` updates.
    Never raises; a reading that fails is left out."""

    def __init__(self, run_dir, device, slow_every: int = 10):
        self.run_dir = str(run_dir)
        self.device = device
        self.slow_every = max(1, int(slow_every))
        self.n = 0
        try:
            import psutil  # noqa: F401
            self.psutil = psutil
        except Exception:
            self.psutil = None
        self.linux = sys.platform.startswith("linux")
        self.mac = sys.platform == "darwin"
        self.torch_gpu_ok = True
        self.total_mem = None

    def sample(self) -> dict:
        self.n += 1
        slow = (self.n - 1) % self.slow_every == 0
        out: dict = {}
        try:
            out["sys.load1"] = os.getloadavg()[0]
        except Exception:
            pass
        try:
            du = shutil.disk_usage(self.run_dir)
            out["sys.disk_free_gb"] = du.free / 2 ** 30
            out["sys.disk_free_frac"] = du.free / du.total if du.total else None
        except Exception:
            pass
        out.update(self._mem(slow))
        if self.device is not None and getattr(self.device, "type", None) == "cuda":
            out.update(self._gpu(slow))
        return out

    def _mem(self, slow: bool) -> dict:
        out = {}
        if self.psutil is not None:
            try:
                out["sys.rss_mb"] = self.psutil.Process().memory_info().rss / 2 ** 20
                vm = self.psutil.virtual_memory()
                out["sys.mem_avail_gb"] = vm.available / 2 ** 30
                out["sys.mem_avail_frac"] = vm.available / vm.total
                return out
            except Exception:
                pass
        if self.linux:
            try:
                with open("/proc/self/statm") as f:
                    out["sys.rss_mb"] = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 20
                mi = {}
                with open("/proc/meminfo") as f:
                    for line in f:
                        k, v = line.split(":", 1)
                        mi[k] = int(v.split()[0]) * 1024
                out["sys.mem_avail_gb"] = mi["MemAvailable"] / 2 ** 30
                out["sys.mem_avail_frac"] = mi["MemAvailable"] / mi["MemTotal"]
            except Exception:
                pass
            return out
        if self.mac and slow:
            s = _run(["ps", "-o", "rss=", "-p", str(os.getpid())])
            if s and s.strip().isdigit():
                out["sys.rss_mb"] = int(s.strip()) / 1024
            if self.total_mem is None:
                t = _run(["sysctl", "-n", "hw.memsize"])
                self.total_mem = int(t.strip()) if t and t.strip().isdigit() else 0
            v = _run(["vm_stat"])
            if v and self.total_mem:
                try:
                    ps_ = int(v.split("page size of ")[1].split()[0])
                    pg = {}
                    for line in v.splitlines()[1:]:
                        if ":" in line:
                            k, val = line.split(":", 1)
                            pg[k.strip()] = int(val.strip().rstrip("."))
                    avail = (pg.get("Pages free", 0) + pg.get("Pages inactive", 0) + pg.get("Pages speculative", 0)
                             + pg.get("Pages purgeable", 0)) * ps_
                    out["sys.mem_avail_gb"] = avail / 2 ** 30
                    out["sys.mem_avail_frac"] = avail / self.total_mem
                except Exception:
                    pass
        return out

    def _gpu(self, slow: bool) -> dict:
        out = {}
        if self.torch_gpu_ok:
            try:
                out["sys.gpu_util"] = float(torch.cuda.utilization(self.device))
                if hasattr(torch.cuda, "temperature"):
                    out["sys.gpu_temp_c"] = float(torch.cuda.temperature(self.device))
                return out
            except Exception:
                self.torch_gpu_ok = False
        if slow:
            idx = self.device.index if self.device.index is not None else torch.cuda.current_device()
            s = _run(["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits",
                      "-i", str(idx)])
            if s:
                try:
                    u, t = (float(v) for v in s.strip().splitlines()[0].split(","))
                    out["sys.gpu_util"], out["sys.gpu_temp_c"] = u, t
                except Exception:
                    pass
        return out


def now() -> float:
    return time.monotonic()
