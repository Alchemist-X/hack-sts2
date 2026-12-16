"""Policy-only Expert Iteration on honest, paired fight rollouts.

Search runs on the pre-update network in the raw environment's scratch suffix.
Only this module owns scratch branches. Replay and its independent RNGs live in
an atomic PPO checkpoint. The ordinary trainer imports this module only with EI.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from contextlib import nullcontext

import numpy as np
import torch

from .features import obs_to_torch
from .fsearch import BAD_BITS, ROOMS, R_CAP, R_ERR, R_LOST, R_WON, FightSearcher, outcome_leaf
from .lookahead import Desync, det_seed, inv_branch_seed, trim_padding

VERSION = "ei-fight-policy-v2"      # v2: shrunk paired advantages, independent gain audit and gate, gradient cap
ROLL_CAP = 600
# Shrunk advantage (leaf units: 5 % of a won fight, or a quarter of the HP bar) at which a mixing label moves the
# full ``mix``; smaller advantages move proportionally less.
MIX_REF = 0.05


def resolve_ei(cfg):
    if not cfg.ei:
        return
    if cfg.start_mode != "stream" or cfg.overlap != "off":
        raise ValueError("EI v1 requires --start-mode stream --overlap off")
    allow_h = bool(getattr(cfg, "ei_allow_harvest", False))
    if (not allow_h and (cfg.harvest or cfg.dual_clip)) or cfg.start_saves or cfg.teacher or cfg.explore_push:
        raise ValueError("EI v1 requires harvest, save starts, teacher, explore-push and dual-clip off")
    if cfg.step_cap <= ROLL_CAP:
        raise ValueError("EI requires step_cap > 600 so native truncation cannot alias the fight cap")
    for name in ("ei_states", "ei_k", "ei_r", "ei_batch_states", "ei_replay_size", "ei_batch_size", "ei_ttl",
                 "ei_uses", "ei_max_states"):
        v = getattr(cfg, name)
        if int(v) != v or v < 1:
            raise ValueError(f"{name} must be a positive integer")
    if cfg.ei_k < 2 or cfg.ei_uses > 4 or cfg.ei_batch_states > 32:
        raise ValueError("EI needs K >= 2, uses <= 4 and batch_states <= 32")
    if cfg.ei_states > cfg.ei_max_states or cfg.ei_rooms not in ("boss", "elite+boss"):
        raise ValueError("invalid EI state budget or rooms")
    if not 0 <= cfg.ei_mix < 1 or (cfg.ei_mix > 0 and not cfg.ei_shrink > 0):
        raise ValueError("EI mix must be in [0,1), and a mixing label needs ei_shrink > 0")
    if int(cfg.ei_gate_min) != cfg.ei_gate_min or cfg.ei_gate_min < 0 or not 0 <= cfg.ei_gain_audit <= 1:
        raise ValueError("EI gate minimum must be a nonnegative integer and the gain audit fraction in [0,1]")
    for name in ("ei_share", "ei_audit_fraction", "ei_temperature", "ei_tilt", "ei_coef", "ei_grad_cap", "ei_shrink",
                 "ei_gain_audit"):
        if not math.isfinite(getattr(cfg, name)) or getattr(cfg, name) < 0:
            raise ValueError(f"{name} must be finite and nonnegative")
    if not 0 <= cfg.ei_share < 1 or not 0 <= cfg.ei_audit_fraction <= 1 or cfg.ei_temperature == 0:
        raise ValueError("EI share must be in [0,1), audit fraction in [0,1], temperature > 0")
    if cfg.ei_seed < 0:
        raise ValueError("EI seed must be nonnegative")
    if cfg.ei_ramp < 0 or (cfg.ei_start_update is not None and cfg.ei_start_update < 0):
        raise ValueError("EI ramp and schedule origin must be nonnegative")


def scratch_slots(cfg):
    # R32 audits use smaller chunks within the same bounded allocation.
    return cfg.ei_batch_states * cfg.ei_k * cfg.ei_r


def coefficient(cfg, update):
    fraction = min(1.0, max(0.0, (update - cfg.ei_start_update) / max(1, cfg.ei_ramp)))
    return cfg.ei_coef * (fraction if cfg.ei_ramp else 1.0)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def public_digest(obs):
    h = hashlib.sha256()
    for k, v in sorted(obs.items()):
        h.update(k.encode())
        h.update(str((v.dtype.str, v.shape)).encode())
        h.update(v.tobytes())
    return h.hexdigest()


def policy_target(prior, candidates, leaves, valid, *, temperature=0.1, tilt=1.0, shrink=1.0, mix=0.0):
    """Label of one searched root on common complete determinizations.

    Column 0 is the network's own choice. With ``shrink`` > 0 the tilt of a candidate is its mean PAIRED advantage
    over that choice, pulled toward zero by ``shrink`` standard errors (floor 0.005): a difference the copies cannot
    tell from noise moves nothing, so a noisy search does not flatten what the network already knows. A label whose
    every advantage shrinks to zero is refused (``no_signal``). ``shrink`` 0 is the first version (raw means, weight
    from best against worst).

    ``mix`` > 0 (needs ``shrink`` > 0) is the MIXING rule: j = the candidate with the largest shrunk advantage; if it
    is not above zero the label is refused (``agrees``: a target equal to the prior would only anchor the policy).
    Otherwise target = (1 - a) * prior + a * onehot(j) with a = mix * min(1, signal[j] / MIX_REF). Why: the trained
    prior is nearly one-hot (median top probability 0.996), so the exponential tilt either changes nothing (temperature
    0.1-0.2) or flips the choice on a tiny advantage (temperature <= 0.01); mixing moves a bounded share, scaled by the
    evidence, and the own choice always keeps (1 - mix) of its prior. ``mix`` 0 is the tilt rule.
    """
    if mix > 0 and not shrink > 0:
        raise ValueError("a mixing label needs shrink > 0")
    common = valid.all(1)
    n, r = int(common.sum()), len(valid)
    if n < max(2, math.ceil(0.75 * r)):
        return None, "common_roots"
    y = leaves[common].astype(np.float64)
    if not np.isfinite(y).all():
        return None, "nonfinite"
    q = y.mean(0)
    hi, lo = int(q.argmax()), int(q.argmin())
    gap = float(q[hi] - q[lo])
    if gap < 0.005:
        return None, "equal_q"
    pair = y[:, hi] - y[:, lo]
    se = float(pair.std(ddof=1) / math.sqrt(n))
    paired = y - y[:, :1]
    delta, delta_se = paired.mean(0), paired.std(0, ddof=1) / math.sqrt(n)
    if shrink > 0:
        signal = np.sign(delta) * np.maximum(0.0, np.abs(delta) - shrink * np.maximum(delta_se, 0.005))
        if not np.any(signal != 0):
            return None, "no_signal"
    else:
        signal = q - q.max()
    c = np.asarray(candidates)
    mass = float(prior[c].sum())
    if mass <= 0:
        return None, "zero_mass"
    pc = prior[c] / mass
    if mix > 0:
        j = int(np.argmax(signal))
        if signal[j] <= 1e-9:          # nothing above zero beyond float residue
            return None, "agrees"
        move = mix * min(1.0, float(signal[j]) / MIX_REF)
        target = (1 - move) * prior.astype(np.float64)
        target[c[j]] += move
        target = target.astype(np.float32)
        weight, choice = n / r, int(c[j])
        soft_gain = float((target[c].astype(np.float64) - prior[c]) @ q)
    else:
        # Floor only candidates the search actually moves: a zero-signal candidate keeps its prior share exactly.
        z = np.log(np.maximum(pc, np.where(signal != 0, 1e-4, 1e-30))) + tilt * signal / temperature
        target_c = np.exp(z - z.max())
        target_c /= target_c.sum()
        target = prior.copy()
        target[c] = mass * target_c
        weight = n / r if shrink > 0 else (n / r) * min(1.0, gap / (2 * max(se, 0.01)))
        choice, soft_gain = int(c[hi]), float(target_c @ q - pc @ q)
        move = 0.5 * float(np.abs(target.astype(np.float64) - prior).sum())
    order = np.argsort(-q, kind="stable")
    runner_se = float((y[:, order[0]] - y[:, order[1]]).std(ddof=1) / math.sqrt(n))
    positive = target > 0
    kl = float((target[positive] * (np.log(target[positive]) - np.log(np.maximum(prior[positive], 1e-30)))).sum())
    return dict(target_prob=target.astype(np.float32), weight=weight, q_mean=q.astype(np.float32),
                q_se=(y.std(0, ddof=1) / math.sqrt(n)).astype(np.float32), common_count=n,
                gap=gap, paired_se=se, runner_se=runner_se, candidate_mass=mass, target_kl=kl,
                advantage=delta.astype(np.float32), advantage_se=delta_se.astype(np.float32),
                signal=np.asarray(signal, np.float32),
                target_entropy=float(-(target[positive] * np.log(target[positive])).sum()),
                search_choice=choice, mc_best_gain=float(q[hi] - q[0]), mc_soft_gain=soft_gain,
                label_move=move), "accepted"


def imitation_loss(model, batch):
    """Weighted forward KL, normalized by label count. Targets never receive gradients."""
    logits, _ = model(batch["obs"])
    logp = logits.float().log_softmax(-1)
    target = batch["target"][:, :logp.shape[1]].detach()
    terms = target * (target.clamp_min(1e-30).log() - logp)
    per = torch.where(target > 0, terms, 0).sum(-1)
    loss = (per * batch["weight"].detach()).mean()
    if not torch.isfinite(loss):
        raise FloatingPointError("nonfinite EI imitation loss")
    return loss


def batch_rows(rows, model, device, max_rows):
    obs = {k: np.stack([row["obs"][k] for row in rows]) for k in model.input_buffers}
    x = obs_to_torch(obs, "cpu", max_rows=max_rows, buffers=model.input_buffers)
    x = trim_padding(x, model.spec)
    return dict(obs={k: v.to(device) for k, v in x.items()},
                target=torch.from_numpy(np.stack([row["target_prob"] for row in rows])).to(device),
                weight=torch.tensor([row["weight"] for row in rows], device=device))


class Replay:
    def __init__(self, cfg, fingerprint, seed, state=None, layout=None):
        self.cfg, self.fingerprint = cfg, fingerprint
        self.layout = layout
        self.rng = np.random.default_rng(seed)
        self.rows = []
        self.cursor = 0
        self.expired = Counter()
        if state is not None:
            if state["version"] != VERSION or state["fingerprint"] != fingerprint:
                raise ValueError("EI replay algorithm/input provenance mismatch")
            self.rows = copy.deepcopy(state["rows"])
            self.cursor = int(state["cursor"])
            self.rng.bit_generator.state = state["rng"]
            self.expired.update(state.get("expired", {}))
            if len(self.rows) > cfg.ei_replay_size or not 0 <= self.cursor < cfg.ei_replay_size:
                raise ValueError("EI replay capacity changed on resume")
            for row in self.rows:
                self.validate(row)

    def validate(self, row):
        obs, c = row["obs"], row["candidate_indices"]
        if self.layout is not None:
            if set(obs) != set(self.layout):
                raise ValueError("EI replay input buffers differ")
            for name, (shape, dtype) in self.layout.items():
                if obs[name].shape != shape or obs[name].dtype != dtype:
                    raise ValueError(f"EI replay shape/dtype differs for {name}")
        if row["provenance"]["fingerprint"] != self.fingerprint or row["provenance"]["origin"] != "training-stream":
            raise ValueError("EI foreign/evaluation label refused")
        if not np.array_equal(obs["cand"][c], row["candidate_rows"]):
            raise ValueError("EI saved candidate rows differ")
        p, t = row["old_prob"], row["target_prob"]
        if p.shape != t.shape or len(t) != self.cfg.max_rows or not np.isfinite(t).all() or (t < 0).any():
            raise ValueError("EI target shape/probabilities invalid")
        if not np.isclose(t.sum(), 1, atol=2e-6) or (t[~row["effective_mask"]] != 0).any():
            raise ValueError("EI target includes illegal/masked rows")
        if not 0 <= row["uses"] <= 4 or len(c) < 2 or (c < 0).any() or (c >= int(obs["cand_n"])).any():
            raise ValueError("EI replay uses/candidates invalid")
        if not math.isfinite(row["weight"]) or not 0 <= row["weight"] <= 1:
            raise ValueError("EI replay confidence weight invalid")

    def add(self, row):
        self.validate(row)
        if any(x["key"] == row["key"] for x in self.rows):
            return False
        if len(self.rows) < self.cfg.ei_replay_size:
            self.rows.append(row)
        else:
            self.rows[self.cursor] = row
        self.cursor = (self.cursor + 1) % self.cfg.ei_replay_size
        return True

    def plan(self, update, calls):
        remaining = {}
        for i, row in enumerate(self.rows):
            age = update - row["created_update"]
            if age > self.cfg.ei_ttl:
                self.expired["ttl"] += int(not row.get("expired"))
                row["expired"] = True
            if not row.get("expired") and row["uses"] < self.cfg.ei_uses:
                remaining[i] = self.cfg.ei_uses - row["uses"]
        batches = []
        while remaining and len(batches) < calls:
            order = self.rng.permutation(list(remaining))[:self.cfg.ei_batch_size].tolist()
            batches.append(order)
            for i in order:
                remaining[i] -= 1
                if remaining[i] == 0:
                    del remaining[i]
        # Spread the fixed exposure plan over optimizer calls.
        positions = np.linspace(0, calls - 1, len(batches), dtype=int) if batches else []
        return dict(zip(positions, batches))

    def batch(self, ids, model, device):
        return batch_rows([self.rows[i] for i in ids], model, device, self.cfg.max_rows)

    def consume(self, ids):
        for i in ids:
            self.rows[i]["uses"] += 1
            if self.rows[i]["uses"] > self.cfg.ei_uses:
                raise AssertionError("EI replay use credit exceeded")

    def state_dict(self):
        return dict(version=VERSION, fingerprint=self.fingerprint, rows=self.rows, cursor=self.cursor,
                    rng=self.rng.bit_generator.state, expired=dict(self.expired))


class Budget:
    def __init__(self, cfg, state=None):
        self.cfg = cfg
        self.seconds_per_state = None
        self.base_seconds = None
        if state:
            self.seconds_per_state = state["seconds_per_state"]
            self.base_seconds = state["base_seconds"]

    def count(self):
        if not self.cfg.ei_share or not self.seconds_per_state or not self.base_seconds:
            return self.cfg.ei_states
        desired = self.base_seconds * self.cfg.ei_share / (1 - self.cfg.ei_share) / self.seconds_per_state
        return max(1, min(self.cfg.ei_max_states, int(desired)))

    def observe(self, seconds, searched, base=None):
        if searched:
            cost = seconds / searched
            self.seconds_per_state = cost if self.seconds_per_state is None else 0.8 * self.seconds_per_state + 0.2 * cost
        if base is not None:
            self.base_seconds = base if self.base_seconds is None else 0.8 * self.base_seconds + 0.2 * base

    def state_dict(self):
        return dict(seconds_per_state=self.seconds_per_state, base_seconds=self.base_seconds)


def rank_correlation(a, b):
    def ranks(x):
        return np.array([(np.sum(x < v) + (np.sum(x == v) - 1) / 2) for v in x], dtype=float)
    x, y = ranks(a), ranks(b)
    if x.std() == 0 or y.std() == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


class TrainingSearch(FightSearcher):
    """Use the evaluator's candidate/branch semantics with a training-only slot provider."""

    def __init__(self, raw, count, model, cfg, device, amp):
        super().__init__(model, rooms=cfg.ei_rooms, K=cfg.ei_k, R=cfg.ei_r, threads=raw.threads,
                         device=str(device), cap=raw.num_envs - count, log=lambda _: None)
        self.env, self.M, self.N = raw, count, raw.num_envs
        self.cfg, self.amp = cfg, amp
        self.G, self.CC = raw.schema.cols("global_i"), raw.schema.cols("cand")
        kinds = raw.schema.vocab.enums["RunActionKind"]
        self.END_TURN, self.DISCARD = kinds.index_of("EndTurn"), kinds.index_of("DiscardPotion")
        self.kind_names = [kinds.name(i) for i in range(len(kinds))]
        self.pt_names = list(raw.schema.vocab.enums["MapPointType"])
        self.PT = raw.schema.col("map_nodes", "point_type")
        self.map_shape = tuple(raw.schema["map_nodes"].shape[:2])
        self.sel_pt = {self.pt_names.index(r) for r in ROOMS[cfg.ei_rooms]}
        self.forward_chunk = 1024
        self.overflow = 0
        self.dropped_roots = 0
        self.invalid_kinds = Counter()

    def _forward(self, obs, rows, *, rollout=False):
        acts, logits = [], []
        with torch.inference_mode():
            for start in range(0, len(rows), self.forward_chunk):
                part = rows[start:start + self.forward_chunk]
                t = time.perf_counter()
                x = obs_to_torch(obs, "cpu", index=part, max_rows=self.cfg.max_rows, buffers=self.model.input_buffers)
                x = {k: v.to(self.device) for k, v in trim_padding(x, self.spec).items()}
                self.st["t_features"] += time.perf_counter() - t
                t = time.perf_counter()
                _ei_dt = self.device.type if hasattr(self.device, "type") else torch.device(self.device).type
                with (torch.autocast(_ei_dt, dtype=torch.bfloat16) if (self.amp and _ei_dt in ("cuda", "mps")) else nullcontext()):
                    lg, _ = self.model(x)
                lg = lg.float().cpu().numpy()
                padded = np.full((len(part), self.cfg.max_rows), -1e9, np.float32)
                padded[:, :lg.shape[1]] = lg
                logits.append(padded)
                acts.extend(lg.argmax(-1))
                self.st["t_forward"] += time.perf_counter() - t
                self.st["fwd_calls"] += 1
        self.st["fwd_rows"] += len(rows)
        return np.asarray(acts, np.int32), logits

    def eligible(self, obs):
        gi = obs["global_i"]
        candidates = []
        for i in np.flatnonzero(gi[:self.M, self.G.is_combat]):
            n = int(obs["cand_n"][i])
            if self._room_pt(obs, i) not in self.sel_pt or n > self.cfg.max_rows:
                continue
            kinds = obs["cand"][i, :n, self.CC.kind]
            if np.count_nonzero(kinds != self.DISCARD) >= 2:
                candidates.append(int(i))
        return candidates

    def stratum(self, obs, g):
        gi = obs["global_i"][g]
        turn = int(gi[self.G.turn])
        return f"{int(gi[self.G.act_index]) + 1}/{self.pt_names[self._room_pt(obs, g)]}/{min(3, (turn + 2) // 2) if turn > 1 else 1}"

    def _branch(self, src, dsts, *, determinized, seed=0):
        d = np.atleast_1d(dsts)
        if ((d < self.M) | (d >= self.N)).any():
            raise PermissionError("EI branch destination outside scratch")
        # a copy whose branch failed is dropped with its root in _outcomes (no exception: one odd state must not
        # end a training session)
        return super()._branch(src, dsts, determinized=determinized, seed=seed)

    def outcomes(self, plans, R):
        # Same provider for base R and R32, splitting audit R when capacity is small.
        max_r = max(1, self.cap // max(len(p[1]) for p in plans))
        if R > max_r and len(plans) > 1:
            return [self.outcomes([plan], R)[0] for plan in plans]
        if R > max_r:
            # One plan split over several calls: a part dropped for an unfaithful copy invalidates the whole root,
            # or the surviving parts would still pass the common-root thresholds on a root known to be broken.
            dropped0, parts, dropped = self.dropped_roots, [], False
            for r in range(0, R, max_r):
                before = self.dropped_roots
                parts.append(self._outcomes(plans, min(max_r, R - r), offset=r)[0])
                dropped |= self.dropped_roots > before
            outcomes, leaf, hp, seeds = (np.concatenate([p[j] for p in parts], axis=0) for j in range(4))
            if dropped:
                outcomes[:], leaf[:] = R_ERR, np.nan
                self.dropped_roots = dropped0 + 1
            return [(outcomes, leaf, hp, seeds)]
        per = max(1, self.cap // (R * self.K))
        result = []
        for start in range(0, len(plans), per):
            result.extend(self._outcomes(plans[start:start + per], R))
        return result

    def _outcomes(self, plans, R, offset=0):
        pos, slots, first, seeds = self.M, [], [], []
        self._searching = True
        self._roots.clear()
        try:
            exact_src, exact_dst = [], []
            for g, c, identity in plans:
                sd_row = []
                for r in range(R):
                    sd = det_seed(self.cfg.ei_seed, identity, 0, r + offset)
                    sd_row.append(sd)
                    self._branch(g, [pos], determinized=True, seed=inv_branch_seed(sd))
                    slots.extend(range(pos, pos + len(c)))
                    first.extend(c)
                    exact_src.extend([pos] * (len(c) - 1))
                    exact_dst.extend(range(pos + 1, pos + len(c)))
                    pos += len(c)
                seeds.append(np.asarray(sd_row, np.uint64))
            if exact_dst:
                self._branch(np.asarray(exact_src, np.int32), exact_dst, determinized=False)
        finally:
            self._searching = False
            self._roots.clear()  # roots become consumed before the first action
        slots = np.asarray(slots, np.int32)
        original = np.array([g for g, c, _ in plans for _ in range(R * len(c))])
        # Every public observation buffer of every copy must equal its training slot's (branch bookkeeping
        # excluded). A copy that failed to branch, or differs, is not a faithful copy: its whole ROOT is dropped
        # (all outcomes invalid) and counted. The training slots are untouched either way (checked after the phase).
        bad = (self.env.status[slots] & BAD_BITS) != 0
        for k, v in self.env.obs.items():
            bad |= (v[slots] != v[original]).reshape(len(slots), -1).any(1)
        outcomes, hp = self._rollouts(slots, np.asarray(first, np.int32))
        valid = np.isin(outcomes, (R_WON, R_LOST))
        leaf = np.where(valid, outcome_leaf(outcomes == R_WON, hp), np.nan).astype(np.float32)
        result, start = [], 0
        for i, (_, c, _) in enumerate(plans):
            end = start + R * len(c)
            if bad[start:end].any():
                outcomes[start:end], valid[start:end], leaf[start:end] = R_ERR, False, np.nan
                self.dropped_roots += 1
            result.append((outcomes[start:end].reshape(R, len(c)), leaf[start:end].reshape(R, len(c)),
                           hp[start:end].reshape(R, len(c)), seeds[i]))
            start = end
        return result

    def _rollouts(self, slots, first):
        res, hp = np.zeros(len(slots), np.uint8), np.zeros(len(slots), np.float32)
        running = np.ones(len(slots), bool)
        actions = np.full(self.N, -1, np.int32)
        actions[slots] = first
        for h in range(ROLL_CAP):
            active = np.flatnonzero(running)
            s = slots[active]
            mask = np.zeros(self.N, np.uint8)
            mask[s] = 1
            action_kinds = self.env.obs["cand"][s, np.maximum(actions[s], 0), self.CC.kind].copy()
            t = time.perf_counter()
            obs, rew, term, trunc, status, _ = self.env.step_masked(actions, mask)
            self.st["t_env_rollout"] += time.perf_counter() - t
            self.st["rollout_steps"] += len(s)
            bad = ((status[s] & BAD_BITS) != 0) | ((trunc[s] != 0) & (term[s] == 0))
            done = (term[s] != 0) & ~bad
            won = (~bad & ~done & (obs["global_i"][s, self.G.is_combat] == 0)) | (done & (rew[s] > 0))
            self.invalid_kinds.update(self.kind_names[int(k)] for k in action_kinds[bad])
            res[active[bad]] = R_ERR
            res[active[done & ~won]] = R_LOST
            res[active[won]] = R_WON
            gi = obs["global_i"][s[won]]
            hp[active[won]] = gi[:, self.G.hp] / np.maximum(gi[:, self.G.max_hp], 1)
            running[active[bad | done | won]] = False
            still = np.flatnonzero(running)
            if not len(still):
                break
            if h == ROLL_CAP - 1:
                res[still] = R_CAP
                break
            self.overflow += int((obs["cand_n"][slots[still]] > self.cfg.max_rows).sum())
            a, _ = self._forward(obs, slots[still], rollout=True)
            actions[:] = -1
            actions[slots[still]] = a
        return res, hp


class ExpertIteration:
    def __init__(self, raw, count, model, cfg, device, amp, run, state=None):
        self.cfg, self.model, self.device, self.amp = cfg, model, device, amp
        self.run = run
        self.search = TrainingSearch(raw, count, model, cfg, device, amp)
        # The label rule is part of the fingerprint: a resume with another rule must not mix its labels in the replay.
        self.fingerprint = digest(dict(version=VERSION, spec=model.spec.to_json(), inputs=model.input_buffers,
                                       arch=model.arch, mask=cfg.mask_drop_potion, macros=cfg.macros,
                                       max_rows=cfg.max_rows, amp=amp, temperature=cfg.ei_temperature,
                                       tilt=cfg.ei_tilt, shrink=cfg.ei_shrink, mix=cfg.ei_mix))
        self.select_rng = np.random.default_rng(cfg.ei_seed)
        self.audit_rng = np.random.default_rng(cfg.ei_seed ^ 0xA8D17)
        self.replay = Replay(cfg, self.fingerprint, cfg.ei_seed ^ 0xB4C7, (state or {}).get("replay"),
                             layout={k: (raw.buffers[k].shape[1:], raw.buffers[k].dtype) for k in model.input_buffers})
        self.diagnostic_rows = copy.deepcopy((state or {}).get("diagnostic_rows", []))
        for row in self.diagnostic_rows:
            self.replay.validate(row)
        self.budget = Budget(cfg, (state or {}).get("budget"))
        if not state and (run / "stage0-ei.json").exists():
            measurement = json.loads((run / "stage0-ei.json").read_text())
            if measurement.get("ok"):
                self.budget.seconds_per_state = float(measurement["seconds_per_searched_state"])
        self.totals = Counter((state or {}).get("totals", {}))
        self.no_labels = int((state or {}).get("no_labels", 0))
        # Independent gain of accepted labels (fresh R32 copies) and the gate it drives.
        self.gains = [float(x) for x in (state or {}).get("gains", [])]
        # the same gains by act and room type ("2/Boss" -> [count, sum, sum of squares]) over the whole run: the
        # pooled mean can hide a part of the game where the labels are bad
        self.gain_strata = {str(k): [int(v[0]), float(v[1]), float(v[2])]
                            for k, v in (state or {}).get("gain_strata", {}).items()}
        self.gate_off = bool((state or {}).get("gate_off", False))
        self.grad_ratios, self.grad_scales = [], []
        if state:
            if state["version"] != VERSION or state["seed"] != cfg.ei_seed:
                raise ValueError("EI algorithm/seed changed on resume")
            if state["start_update"] != cfg.ei_start_update:
                raise ValueError("EI coefficient origin changed on resume")
            self.select_rng.bit_generator.state = state["selection_rng"]
            self.audit_rng.bit_generator.state = state["audit_rng"]
        self.losses, self.exposures, self.replay_seconds = [], [], 0.0
        self.phase_seconds = []
        self.phase_metrics = {}
        self.eligible_stream = 0
        self.stream_strata = Counter()
        self.probe = None
        self.grad_metrics = {}

    def count_decisions(self, obs):
        eligible = self.search.eligible(obs)
        self.eligible_stream += len(eligible)
        self.stream_strata.update(self.search.stratum(obs, g) for g in eligible)

    def _sample(self, obs, eligible, count):
        count = min(count, len(eligible))
        if bool(getattr(self.cfg, "ei_late_act_bias", False)) and count > 0:
            # Late-Act Boss Priority Sampling (Fool v10.3):
            # Weight strata by Act (Act 3 = 4x, Act 2 = 2x, Act 1 = 1x) with turn round-robin within each act,
            # pouring EI search compute directly into Act 2 & Act 3 Boss fights where FightSearch gains +9.4% WR!
            by_stratum = defaultdict(list)
            for g in eligible:
                by_stratum[self.search.stratum(obs, g)].append(g)
            by_act = defaultdict(list)
            for k in sorted(by_stratum):
                act_num = min(3, max(1, int(k.split("/")[0])))
                by_act[act_num].append(k)
            for a in by_act:
                by_act[a] = self.select_rng.permutation(by_act[a]).tolist()
            act_schedule = (3, 3, 3, 3, 2, 2, 1)
            rr = {1: 0, 2: 0, 3: 0}
            chosen = []
            while len(chosen) < count:
                progressed = False
                for a in act_schedule:
                    if len(chosen) >= count:
                        break
                    ks = by_act.get(a)
                    if not ks:
                        continue
                    for _ in range(len(ks)):
                        k = ks[rr[a] % len(ks)]
                        rr[a] += 1
                        if by_stratum[k]:
                            j = int(self.select_rng.integers(len(by_stratum[k])))
                            chosen.append(by_stratum[k].pop(j))
                            progressed = True
                            break
                if not progressed:
                    break
            return chosen
        uniform = min(count, int(count * 0.75))
        chosen = self.select_rng.permutation(eligible)[:uniform].tolist()
        rest = defaultdict(list)
        for g in eligible:
            if g not in chosen:
                rest[self.search.stratum(obs, g)].append(g)
        keys = self.select_rng.permutation(sorted(rest)).tolist()
        while len(chosen) < count:
            for key in keys:
                if rest[key] and len(chosen) < count:
                    j = int(self.select_rng.integers(len(rest[key])))
                    chosen.append(rest[key].pop(j))
        return chosen

    def phase(self, stream, update):
        t = time.perf_counter()
        raw, M = self.search.env, self.search.M
        before = {k: v[:M].tobytes() for k, v in raw.buffers.arrays.items()}
        seed_state = copy.deepcopy(stream.stream.state_dict())
        mode = self.model.training
        tf32 = None
        if self.device.type == "cuda":
            tf32 = (torch.backends.cuda.matmul.allow_tf32, torch.backends.cudnn.allow_tf32)
            torch.backends.cuda.matmul.allow_tf32 = False
            torch.backends.cudnn.allow_tf32 = False
        try:
            self.model.eval()
            self.phase_metrics = self._phase(stream, update)
        finally:
            self.model.train(mode)
            if tf32 is not None:
                torch.backends.cuda.matmul.allow_tf32, torch.backends.cudnn.allow_tf32 = tf32
            for k, value in raw.buffers.arrays.items():
                if value[:M].tobytes() != before[k]:
                    raise Desync(f"EI modified live training buffer {k}")
            if stream.stream.state_dict() != seed_state:
                raise Desync("EI consumed training stream seeds")
        seconds = time.perf_counter() - t
        self.phase_seconds.append(seconds)
        self.phase_seconds = self.phase_seconds[-128:]
        self.phase_metrics["ei_search_s"] = seconds
        self.budget.observe(seconds, self.phase_metrics["ei_searched"])
        self.totals["search_s"] += seconds
        self.losses, self.exposures, self.replay_seconds = [], [], 0.0
        self.grad_ratios, self.grad_scales = [], []
        self.grad_metrics = {}
        return seconds

    def gain_stats(self):
        """Mean and standard error of the independent soft gain over the last 1000 audited accepted labels."""
        g = np.asarray(self.gains[-1000:], np.float64)
        if len(g) < 2:
            return (float(g.mean()) if len(g) else None), None
        return float(g.mean()), float(g.std(ddof=1) / math.sqrt(len(g)))

    def gain_by_stratum(self):
        """{"act/room": {"n", "mean", "se"}} of the independent gain of audited accepted labels since the run began."""
        out = {}
        for key, (n, total, squares) in sorted(self.gain_strata.items()):
            mean = total / n
            var = max(0.0, squares / n - mean * mean) * n / (n - 1) if n > 1 else None
            out[key] = dict(n=n, mean=mean, se=math.sqrt(var / n) if var is not None else None)
        return out

    def gate(self):
        """True = stop learning from labels: enough audits and their mean gain is below zero by TWO standard errors
        (one standard error closed the gate 26 % of the time at a true gain of +0.001)."""
        if not self.cfg.ei_gate_min or len(self.gains) < self.cfg.ei_gate_min:
            return False
        mean, se = self.gain_stats()
        return bool(se is not None and mean + 2 * se < 0)

    def _phase(self, stream, update):
        search, obs = self.search, self.search.env.obs
        eligible = search.eligible(obs)
        chosen = self._sample(obs, eligible, self.budget.count())
        previous = dict(search.st)
        search.invalid_kinds.clear()
        search.overflow = 0
        search.dropped_roots = 0
        reject, audits, records = Counter(), [], []
        plans = []
        snapshots = []
        logits_rows = []
        if chosen:
            _, chunks = search._forward(obs, np.asarray(chosen))
            logits_rows = np.concatenate(chunks)
        for g, lg in zip(chosen, logits_rows):
            c = search._candidates(obs, g, int(lg.argmax()), lg)
            c = [j for j in c if lg[j] > -1e8]
            if len(c) < 2:
                reject["candidates"] += 1
                continue
            snap = {k: obs[k][g].copy() for k in self.model.input_buffers}
            identity = digest([VERSION, stream.slot_text[g], int(stream.slot_n[g]),
                               int(search.env.info()["step_index"][g]), public_digest(snap)])
            if any(row["key"] == identity for row in self.replay.rows + self.diagnostic_rows):
                reject["duplicate"] += 1
                continue
            plans.append((g, c, identity))
            snapshots.append((snap, lg.copy()))
        # Preselect audit roots before observing any rollout outcome.
        audited = [i for i in range(len(plans)) if self.audit_rng.random() < self.cfg.ei_audit_fraction]
        results = search.outcomes(plans, self.cfg.ei_r) if plans else []
        self.selected_root_slots = {g for g, _, _ in plans}
        audit_results = {}
        if audited:
            audit_plans = [(plans[i][0], plans[i][1], plans[i][2] + "/audit") for i in audited]
            audit_results = dict(zip(audited, search.outcomes(audit_plans, 32)))
        from .ppo import weights_hash
        teacher_hash = weights_hash(self.model) if plans else None
        accepted = 0
        agreements = []
        for i, ((g, c, identity), result, (snap, lg)) in enumerate(zip(plans, results, snapshots)):
            outcomes, leaves, hp, seeds = result
            valid = np.isin(outcomes, (R_WON, R_LOST))
            prior = np.exp(lg.astype(np.float64) - float(lg.max()))
            prior /= prior.sum()
            prior = prior.astype(np.float32)
            target, reason = policy_target(prior, c, leaves, valid, temperature=self.cfg.ei_temperature,
                                           tilt=self.cfg.ei_tilt, shrink=self.cfg.ei_shrink, mix=self.cfg.ei_mix)
            gi = obs["global_i"][g]
            row = dict(key=identity, obs=snap, candidate_indices=np.asarray(c, np.int32),
                       candidate_rows=snap["cand"][c].copy(), candidate_mask=np.ones(len(c), bool),
                       old_prob=prior, effective_mask=(lg > -1e8), outcomes=outcomes, leaf=leaves, hp_fraction=hp, valid=valid,
                       valid_count=valid.sum(0), det_seeds=seeds, uses=0, created_update=update,
                       network_choice=c[0], acceptance=reason,
                       provenance=dict(version=VERSION, fingerprint=self.fingerprint, origin="training-stream",
                                       teacher_update=update - 1, teacher_hash=teacher_hash,
                                       encoder_version=self.model.spec.encoder_version, inputs=self.model.input_buffers,
                                       seed_text=stream.slot_text[g], episode_n=int(stream.slot_n[g]),
                                       step=int(search.env.info()["step_index"][g]),
                                       public_digest=public_digest(snap), room=self.search.pt_names[search._room_pt(obs, g)],
                                       act=int(gi[search.G.act_index]) + 1, turn=int(gi[search.G.turn]),
                                       floor=int(gi[search.G.total_floor]), hp=int(gi[search.G.hp]),
                                       stratum=search.stratum(obs, g),
                                       selection=("late-act-4x2x1x" if getattr(self.cfg, "ei_late_act_bias", False) else "75%-uniform+25%-strata"),
                                       selection_probability=None,
                                       eligible=len(eligible), sampled=len(chosen), k=self.cfg.ei_k, r=self.cfg.ei_r,
                                       temperature=self.cfg.ei_temperature, tilt=self.cfg.ei_tilt,
                                       shrink=self.cfg.ei_shrink, mix=self.cfg.ei_mix, grad_cap=self.cfg.ei_grad_cap,
                                       mask_drop_potion=self.cfg.mask_drop_potion, max_rows=self.cfg.max_rows,
                                       macros=self.cfg.macros, amp=self.amp))
            if i in audit_results:
                ao, al, ah, aseeds = audit_results[i]
                common = np.isin(ao, (R_WON, R_LOST)).all(1)
                base_common = valid.all(1)
                audit = dict(outcomes=ao, leaf=al, hp_fraction=ah, det_seeds=aseeds,
                             common_count=int(common.sum()), agreement=None, rank_correlation=None)
                if common.sum() >= 24 and base_common.sum() >= max(2, math.ceil(0.75 * self.cfg.ei_r)):
                    a, b = leaves[base_common].mean(0), al[common].mean(0)
                    audit.update(agreement=int(a.argmax() == b.argmax()), rank_correlation=rank_correlation(a, b),
                                 mc_independent_best_gain=float(b[int(a.argmax())] - b[0]))
                row["audit"] = audit
                audits.append(audit)
            common = valid.all(1)
            if common.sum() >= max(2, math.ceil(.75 * self.cfg.ei_r)):
                agreements.append(int(leaves[common].mean(0).argmax() == 0))
            if target is not None:
                row.update(target)
                # A fixed, outcome-independent 5% split measures expert-target transfer.
                row["diagnostic_only"] = int(identity[:8], 16) % 20 == 0
                if row["diagnostic_only"]:
                    self.diagnostic_rows.append(row)
                    self.diagnostic_rows = self.diagnostic_rows[-32:]
                    accepted += 1
                else:
                    accepted += int(self.replay.add(row))
            else:
                reject[reason] += 1
            records.append(row)
        # Honest check of the accepted labels: fresh R32 copies with their own seeds, never used as labels. The gain
        # of moving from the prior to the target, valued on those copies, says whether a label is an improvement.
        update_gains = []
        gain_ids = [i for i, row in enumerate(records) if row["acceptance"] == "accepted"
                    and self.audit_rng.random() < self.cfg.ei_gain_audit]
        if gain_ids:
            fresh = search.outcomes([(plans[i][0], plans[i][1], plans[i][2] + "/gain") for i in gain_ids], 32)
            for i, (go, gl, _, _) in zip(gain_ids, fresh):
                ok = np.isin(go, (R_WON, R_LOST)).all(1)
                if ok.sum() < 24:
                    continue
                row = records[i]
                c = row["candidate_indices"]
                b = gl[ok].astype(np.float64).mean(0)
                old, new = row["old_prob"][c].astype(np.float64), row["target_prob"][c].astype(np.float64)
                row["independent_q"] = b.astype(np.float32)
                row["independent_soft_gain"] = float((new - old) @ b / old.sum())
                row["independent_best_gain"] = float(b[int(np.flatnonzero(c == row["search_choice"])[0])] - b[0])
                update_gains.append(row["independent_soft_gain"])
                part = self.gain_strata.setdefault("/".join(row["provenance"]["stratum"].split("/")[:2]), [0, 0.0, 0.0])
                part[0] += 1
                part[1] += row["independent_soft_gain"]
                part[2] += row["independent_soft_gain"] ** 2
        self.gains = (self.gains + update_gains)[-2000:]
        gate = self.gate()
        gate_changed, self.gate_off = gate != self.gate_off, gate
        gain_mean, gain_se = self.gain_stats()
        # Rich public roots plus paired outcomes include uninformative/value-only records.
        if records:
            def encode(x):
                if isinstance(x, np.ndarray):
                    return np.where(np.isfinite(x), x, None).tolist() if x.dtype.kind == "f" else x.tolist()
                return x.item()
            with gzip.open(self.run / "ei-outcomes.jsonl.gz", "at", encoding="utf-8") as f:
                for row in records:
                    f.write(json.dumps(row, default=encode, allow_nan=False, separators=(",", ":")) + "\n")
        self.no_labels = self.no_labels + 1 if accepted == 0 else 0
        self.totals.update(attempted=len(chosen), searched=len(plans), accepted=accepted, audit=len(audits))
        def mean(values):
            return float(np.mean(values)) if values else None
        selected_strata = Counter(search.stratum(obs, g) for g in chosen)
        accepted_rows = [r for r in records if r["acceptance"] == "accepted"]
        metrics = dict(ei_eligible_stream=self.eligible_stream, ei_eligible_endpoints=len(eligible),
                       ei_stream_strata=dict(self.stream_strata), ei_attempted=len(chosen), ei_searched=len(plans), ei_accepted=accepted,
                       ei_acceptance=accepted / max(1, len(plans)), ei_rejected=dict(reject),
                       ei_diagnostic_labels=sum(r.get("diagnostic_only", False) for r in records),
                       ei_replay_added=accepted - sum(r.get("diagnostic_only", False) for r in records),
                       ei_budget_states=self.budget.count(), ei_population_strata=dict(Counter(search.stratum(obs, g) for g in eligible)),
                       ei_sample_strata=dict(selected_strata), ei_search_network_agreement=mean(agreements),
                       ei_agreement_count=len(agreements),
                       ei_audits=len(audits), ei_audit_valid=sum(a["agreement"] is not None for a in audits),
                       ei_audit_agreement=mean([a["agreement"] for a in audits if a["agreement"] is not None]),
                       ei_audit_rank_count=sum(a["rank_correlation"] is not None for a in audits),
                       ei_audit_rank_correlation=mean([a["rank_correlation"] for a in audits if a["rank_correlation"] is not None]),
                       ei_no_labels_updates=self.no_labels, ei_alert_no_labels=self.no_labels >= 10,
                       ei_candidate_count=mean([len(r["candidate_indices"]) for r in records]),
                       ei_common_roots=mean([int(r["valid"].all(1).sum()) for r in records]),
                       ei_rollout_errors=sum(int((r["outcomes"] == R_ERR).sum()) for r in records),
                       ei_rollout_capped=sum(int((r["outcomes"] == R_CAP).sum()) for r in records),
                       ei_rollout_total=sum(r["outcomes"].size for r in records),
                       ei_continuation_overflow=search.overflow, ei_invalid_by_kind=dict(search.invalid_kinds),
                       ei_dropped_roots=search.dropped_roots,
                       ei_fight_value_loss=None, ei_origin_violations=0, ei_isolation_violations=0,
                       ei_independent_gain=gain_mean, ei_independent_gain_se=gain_se,
                       ei_independent_gain_n=min(len(self.gains), 1000), ei_independent_gain_update=mean(update_gains),
                       ei_independent_best_gain_update=mean([r["independent_best_gain"] for r in records
                                                             if "independent_best_gain" in r]),
                       ei_gain_audits=len(update_gains), ei_gate_off=self.gate_off, ei_gate_changed=gate_changed,
                       ei_gain_by_stratum=self.gain_by_stratum())
        for field in ("candidate_mass", "gap", "paired_se", "runner_se", "target_entropy", "target_kl", "mc_best_gain", "mc_soft_gain",
                      "label_move"):
            metrics["ei_" + field] = mean([r[field] for r in accepted_rows])
        for name in ("rollout_steps", "fwd_rows", "fwd_calls", "t_forward", "t_features", "t_env_rollout", "t_branch"):
            value = search.st[name] - previous[name]
            metrics["ei_" + name] = value
            self.totals[name] += value
        self.eligible_stream = 0
        self.stream_strata.clear()
        return metrics

    def before_learning(self, update):
        self.probe = None
        self.grad_metrics = dict(ei_probe_policy_kl_combat=None, ei_probe_policy_kl_noncombat=None,
                                 ei_probe_agreement=None, ei_gradient_cosine=None, ei_gradient_norm_ratio=None,
                                 ei_heldout_imitation_kl=None, ei_heldout_agreement=None, ei_heldout_labels=0)
        if (update - 1) % 25:
            return
        # Held-out training endpoints, excluded from this update's searched root sample.
        slots = [g for g in range(self.search.M) if g not in self.selected_root_slots
                 and 0 < self.search.env.obs["cand_n"][g] <= self.cfg.max_rows][:16]
        if not slots:
            return
        obs = self.search.env.obs
        x = obs_to_torch(obs, "cpu", index=np.asarray(slots), max_rows=self.cfg.max_rows,
                         buffers=self.model.input_buffers)
        x = {k: v.to(self.device) for k, v in trim_padding(x, self.model.spec).items()}
        with torch.no_grad():
            logits, _ = self.model(x)
            logp = logits.float().log_softmax(-1)
        combat = obs["global_i"][slots, self.search.G.is_combat] != 0
        self.probe = (x, logp.detach(), combat)

    def after_learning(self):
        if self.diagnostic_rows:
            batch = batch_rows(self.diagnostic_rows, self.model, self.device, self.cfg.max_rows)
            with torch.no_grad():
                loss = imitation_loss(self.model, batch)
                logits, _ = self.model(batch["obs"])
                agreement = (logits.argmax(-1) == batch["target"].argmax(-1)).float().mean()
            self.grad_metrics.update(ei_heldout_imitation_kl=float(loss), ei_heldout_agreement=float(agreement),
                                     ei_heldout_labels=len(self.diagnostic_rows))
        if self.probe is None:
            return
        x, before, combat = self.probe
        with torch.no_grad():
            logits, _ = self.model(x)
            after = logits.float().log_softmax(-1)
            kl = (before.exp() * (before - after)).sum(-1).cpu().numpy()
            self.grad_metrics["ei_probe_agreement"] = float((before.argmax(-1) == after.argmax(-1)).float().mean())
        for mask, name in ((combat, "combat"), (~combat, "noncombat")):
            self.grad_metrics["ei_probe_policy_kl_" + name] = float(kl[mask].mean()) if mask.any() else None
        self.probe = None

    def learning_plan(self, update, calls):
        self.diagnostic_rows = [row for row in self.diagnostic_rows if update - row["created_update"] <= self.cfg.ei_ttl]
        self.coef = 0.0 if self.gate_off else coefficient(self.cfg, update)
        return self.replay.plan(update, calls) if self.coef > 0 else {}

    def learn_batch(self, ids):
        started = time.perf_counter()
        batch = self.replay.batch(ids, self.model, self.device)
        self.pending_batch_seconds = time.perf_counter() - started
        return batch

    def learned(self, ids, loss, seconds, grad=None):
        self.replay.consume(ids)
        self.losses.append(float(loss))
        self.exposures.extend(ids)
        self.replay_seconds += seconds + self.pending_batch_seconds
        if grad and grad.get("ei_gradient_norm_ratio") is not None:
            self.grad_ratios.append(float(grad["ei_gradient_norm_ratio"]))
            self.grad_scales.append(float(grad["ei_gradient_scale"]))

    def replay_bytes(self):
        return sum(v.nbytes for row in self.replay.rows for v in list(row["obs"].values())
                   + [a for a in row.values() if isinstance(a, np.ndarray)])

    def metrics(self, update, base_seconds, calls):
        self.budget.observe(0, 0, base_seconds)
        phase = self.phase_metrics
        times = self.phase_seconds
        ages = [update - self.replay.rows[i]["created_update"] for i in self.exposures]
        out = dict(phase, ei_imitation_kl=float(np.mean(self.losses)) if self.losses else None,
                    ei_coef=self.coef, ei_effective_coef=self.coef * len(self.losses) / max(1, calls),
                    ei_active_step_share=len(self.losses) / max(1, calls), ei_exposures=len(self.exposures),
                    ei_unique_labels=len(set(self.exposures)), ei_replay_size=len(self.replay.rows),
                    ei_replay_age_mean=float(np.mean(ages)) if ages else None,
                    ei_replay_max_uses=max((r["uses"] for r in self.replay.rows), default=0),
                    ei_replay_expired=dict(self.replay.expired), ei_replay_s=self.replay_seconds,
                    ei_search_share=phase["ei_search_s"] / max(1e-9, phase["ei_search_s"] + base_seconds),
                    ei_seconds_per_state=self.budget.seconds_per_state,
                    ei_search_p50_s=float(np.percentile(times, 50)), ei_search_p95_s=float(np.percentile(times, 95)),
                    ei_budget_overshoot_s=max(0., phase["ei_search_s"] - base_seconds * self.cfg.ei_share / max(1e-9, 1 - self.cfg.ei_share))
                    if self.cfg.ei_share else 0.,
                    ei_ppo_updates_per_hour=3600 / max(1e-9, phase["ei_search_s"] + base_seconds),
                    ei_replay_array_bytes=self.replay_bytes(),
                    **self.grad_metrics)
        # Per update: the mean uncapped size of the imitation gradient against the PPO gradient, and the mean scale
        # the cap applied to it (1 = not capped).
        out.update(ei_gradient_norm_ratio=float(np.mean(self.grad_ratios)) if self.grad_ratios else None,
                   ei_gradient_scale=float(np.mean(self.grad_scales)) if self.grad_scales else None)
        return out

    def state_dict(self):
        return dict(version=VERSION, seed=self.cfg.ei_seed, start_update=self.cfg.ei_start_update,
                    selection_rng=self.select_rng.bit_generator.state, audit_rng=self.audit_rng.bit_generator.state,
                    replay=self.replay.state_dict(), diagnostic_rows=self.diagnostic_rows,
                    budget=self.budget.state_dict(), totals=dict(self.totals),
                    no_labels=self.no_labels, gains=list(self.gains), gate_off=self.gate_off,
                    gain_strata={k: list(v) for k, v in self.gain_strata.items()})
