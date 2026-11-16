"""Honest fight search, ported from hybrid/fsearch on claude/llm-decision-model-game-5974af.

Only public observation buffers enter the policy. Mirror game slots advance with the returned
real actions and every live buffer is checked on every call. Exact branches are permitted
ONLY from roots determinized in the current search. No snapshots or hidden-state reads.
Rollouts run to combat end (600-step cap -> invalid), with the fixed outcome leaf below.
Use ``python -m sts2train.fsearch_eval --help``; off never imports this module.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import torch
from sts2vec import STATUS, VecEnv

from .features import USED_BUFFERS, obs_to_torch
from .eval_settings import ALGORITHM, HP_W, ROLL_CAP, validate_preset
from .lookahead import Desync, det_seed, inv_branch_seed, trim_padding

BAD_BITS = STATUS["SIM_ERROR"] | STATUS["CONTENT_GAP"] | STATUS["ILLEGAL_ACTION"]
FWD_CHUNK = 1024
CUDA_FWD_CHUNK = 4096
TIE_EPS = 1e-9
R_RUN, R_LOST, R_WON, R_ERR, R_CAP = range(5)
ROOMS = {"boss": ("Boss",), "elite+boss": ("Elite", "Boss"), "all": ("Monster", "Elite", "Boss", "Unknown")}


def outcome_leaf(won, hp_frac) -> np.ndarray:
    """Fixed outcome leaf: won -> 1 + 0.2 * hp / max_hp, lost -> 0."""
    won = np.asarray(won, bool)
    return np.where(won, 1.0 + HP_W * np.clip(np.asarray(hp_frac, np.float64), 0.0, 1.0), 0.0)


class FightSearcher:
    def __init__(self, model, *, rooms: str = "boss", K: int = 6, R: int = 8, when: str = "always",
                 unsure_p: float = 0.9, seed: int = 0, content: str = "ported_only",
                 macros: str | None = None, threads: int = 4, cap: int | None = None, device: str = "cpu",
                 preset: str | None = None, log=print):
        self.device = torch.device(device)
        if self.device.type == "cuda" and self.device.index is None:
            self.device = torch.device("cuda", torch.cuda.current_device())
        if model is not None:
            misplaced = [name for name, tensor in list(model.named_parameters()) + list(model.named_buffers())
                         if tensor.device != self.device]
            if misplaced:
                raise ValueError(f"fight search model tensors must be on {self.device}: {misplaced[:5]}")
        self.preset = preset
        validate_preset(dict(preset=preset, rooms=rooms, K=K, R=R, when=when, seed=seed))
        cap = cap if cap is not None else (1536 if self.device.type == "cuda" else 384)
        self.forward_chunk = CUDA_FWD_CHUNK if self.device.type == "cuda" else FWD_CHUNK
        if rooms not in ROOMS:
            raise ValueError(rooms)
        self.model = model
        self.spec = getattr(model, "spec", None)
        self.rooms = ROOMS[rooms]
        self.all_rooms = rooms == "all"
        self.K, self.R = int(K), int(R)
        if K < 1 or R < 1 or threads < 1 or cap < 1:
            raise ValueError("K, R, threads and cap must be positive")
        if when not in ("always", "unsure") or not 0 <= unsure_p <= 1:
            raise ValueError("expected always|unsure and 0 <= unsure_p <= 1")
        self.when, self.unsure_p = when, float(unsure_p)
        self.seed = int(seed)
        self.content = content
        self.macros = macros or None
        self.threads = int(threads)
        self.cap = max(int(cap), self.K * self.R)
        self.log = log
        self.env: VecEnv | None = None
        self._searching = False
        self._roots: set[int] = set()
        self.census: dict[str, dict] = {}
        self.records: list[dict] = []
        self.fights: dict[tuple, dict] = {}     # (game, fight index) -> per-fight stats
        self.cur: dict[int, tuple] = {}         # game -> key of its current selected fight
        self.nfight: dict[int, int] = {}
        self.st = {"combat_decisions_selected": 0, "searched": 0, "skipped_sure": 0, "overrides": 0,
                   "no_valid": 0, "rollouts": 0, "rollout_errors": 0, "rollout_capped": 0, "rollout_steps": 0,
                   "branch_det": 0, "branch_exact_rollout": 0, "sync_checks": 0, "fwd_rows": 0,
                   "fwd_calls": 0, "rollout_fwd_calls": 0, "rollout_fwd_rows": 0,
                   "t_forward": 0.0, "t_features": 0.0, "t_env_rollout": 0.0,
                   "t_env_mirror": 0.0, "t_branch": 0.0, "t_inner": 0.0,
                   "t_search": 0.0, "t_sync": 0.0, "t_policy": 0.0}

    # ------------------------------------------------------------------ mirror env
    def _init(self, ctx):
        self.keys = list(ctx.keys)
        self.M = len(self.keys)
        self.asc = int(ctx.ascension)
        self.cap = max(self.K * self.R, min(self.cap, self.M * self.K * self.R))
        self.N = self.M + self.cap
        self.hist = [[] for _ in range(self.M)]
        env = VecEnv(self.N, threads=self.threads, step_cap=1 << 30, floor_step_cap=0, auto_reset=False,
                     seed_text="EVAL", content=self.content, pool=None, macros=self.macros)
        for key in self.keys:
            ch, sd = key.split("-", 1)
            env.pool.add_fresh(ch, seed=sd, ascension=self.asc, content=self.content)
        mask = np.zeros(self.N, np.uint8)
        mask[:self.M] = 1
        start = np.full(self.N, -1, np.int32)
        start[:self.M] = np.arange(self.M)
        env.reset(mask=mask, start_ids=start)
        self.env = env
        S = env.schema
        self.G, self.CC = S.cols("global_i"), S.cols("cand")
        kinds = S.vocab.enums["RunActionKind"]
        self.END_TURN, self.DISCARD = kinds.index_of("EndTurn"), kinds.index_of("DiscardPotion")
        self.kind_names = [kinds.name(i) for i in range(len(kinds))]
        self.pt_names = list(S.vocab.enums.get("MapPointType") or [])
        self.PT = S.cols("map_nodes")["point_type"]
        self.map_shape = tuple(S["map_nodes"].shape[:2])
        self.sel_pt = {self.pt_names.index(r) for r in self.rooms if r in self.pt_names}

    def _check_sync(self, obs, live):
        sh, M = self.env.obs, self.M
        bad = [k for k, v in obs.items()
               if k not in sh or v[live].dtype != sh[k].dtype
               or v[live].shape != sh[k][:M][live].shape
               or v[live].tobytes() != sh[k][:M][live].tobytes()]
        self.st["sync_checks"] += int(live.sum())
        if bad:
            raise Desync(f"fight-search mirror differs from the evaluator in buffers {bad[:8]}")

    def _branch(self, src, dsts, *, determinized: bool, seed: int = 0):
        """Every branch goes through here. Determinized: from a game (shadow) slot. Exact: ONLY from rollout slots
        (a determinized root) to rollout slots; an exact copy of a game slot would read its hidden state."""
        srcs = np.atleast_1d(np.asarray(src))
        d = np.atleast_1d(np.asarray(dsts))
        if not self._searching:
            raise RuntimeError("fsearch: branch outside a search")
        if (d < self.M).any():
            raise RuntimeError("fsearch: branch into a game slot")
        if determinized:
            if not ((srcs >= 0) & (srcs < self.M)).all():
                raise PermissionError("fsearch: determinization must start from a game slot")
            self._roots.update(int(x) for x in d)
            self.st["branch_det"] += len(d)
        else:
            if not (srcs >= self.M).all() or not all(int(x) in self._roots for x in srcs):
                raise PermissionError("fsearch: exact copy of a game slot (hidden state) refused")
            self.st["branch_exact_rollout"] += len(d)
        t0 = time.perf_counter()
        result = self.env.branch(src, dsts, determinized=determinized, seed=seed)
        self.st["t_branch"] += time.perf_counter() - t0
        return result

    def close(self):
        if self.env is not None:
            self.env.close()
            self.env = None

    # ------------------------------------------------------------------ helpers
    def _room_pt(self, obs, g) -> int:
        gi = obs["global_i"][g]
        r, c = int(gi[self.G.map_row]), int(gi[self.G.map_col])
        R, C = self.map_shape
        if not (0 <= r < R and 0 <= c < C):
            return 0
        return int(obs["map_nodes"][g, r, c, self.PT])

    def _forward(self, o, rows, *, rollout=False):
        acts = np.empty(len(rows), np.int32)
        L = []
        with torch.inference_mode():
            for c in range(0, len(rows), self.forward_chunk):
                part = rows[c:c + self.forward_chunk]
                tf = time.perf_counter()
                # Trim public padding on the host, avoiding scalar GPU synchronizations.
                # Derived v3/v4 features still run inside the model on its own device.
                x = obs_to_torch(o, "cpu", index=part,
                                 buffers=getattr(self.model, "input_buffers", USED_BUFFERS))
                if self.spec is not None:
                    x = trim_padding(x, self.spec)
                x = {k: v.to(self.device) for k, v in x.items()}
                if self.device.type == "cuda":
                    torch.cuda.synchronize(self.device)
                self.st["t_features"] += time.perf_counter() - tf
                tf = time.perf_counter()
                lg, _ = self.model(x)
                lg = lg.float().cpu().numpy()
                self.st["t_forward"] += time.perf_counter() - tf
                self.st["fwd_calls"] += 1
                if rollout:
                    self.st["rollout_fwd_calls"] += 1
                    self.st["rollout_fwd_rows"] += len(part)
                acts[c:c + len(part)] = lg.argmax(-1)
                L.append(lg)
        self.st["fwd_rows"] += len(rows)
        return acts, L

    def _candidates(self, obs, g, choice, lrow) -> list[int]:
        n = int(obs["cand_n"][g])
        kinds = obs["cand"][g, :n, self.CC.kind]
        # A network drop stays unchanged; never simulate a DiscardPotion row.
        if kinds[choice] == self.DISCARD:
            return []
        order = [int(choice)]
        ends = np.flatnonzero(kinds == self.END_TURN)
        if len(ends) and int(ends[0]) != order[0]:
            order.append(int(ends[0]))
        rest = [j for j in range(n) if kinds[j] != self.DISCARD and j not in order]
        rest.sort(key=lambda j: (-float(lrow[j]), j))
        return (order + rest)[:self.K]

    # ------------------------------------------------------------------ policy
    def wrap(self, inner, *, commit=None):
        def act(obs, ctx):
            t0 = time.perf_counter()
            if self.env is None:
                self._init(ctx)
            live = np.asarray(ctx.live, dtype=bool)
            ts = time.perf_counter()
            self._check_sync(obs, live)
            self.st["t_sync"] += time.perf_counter() - ts
            ti = time.perf_counter()
            a = np.asarray(inner(obs, ctx)).astype(np.int32).copy()
            self.st["t_inner"] += time.perf_counter() - ti
            gi = obs["global_i"]
            jobs = []
            for g in np.flatnonzero(live).tolist():
                if not gi[g, self.G.is_combat]:
                    self.cur.pop(g, None)
                    continue
                room = self.pt_names[self._room_pt(obs, g)]
                census = self.census.setdefault(room, {"decisions": 0, "searchable": 0})
                census["decisions"] += 1
                census["searchable"] += int(obs["cand_n"][g] >= 2)
                if not self.all_rooms and self._room_pt(obs, g) not in self.sel_pt:
                    continue
                if g not in self.cur:
                    j = self.nfight.get(g, 0)
                    self.nfight[g] = j + 1
                    fk = (g, j)
                    self.cur[g] = fk
                    self.fights[fk] = {"key": self.keys[g], "room": self.pt_names[self._room_pt(obs, g)],
                                       "act": int(gi[g, self.G.act_index]) + 1,
                                       "floor": int(gi[g, self.G.total_floor]), "hp_before": int(gi[g, self.G.hp]),
                                       "decisions": 0, "searched": 0, "overrides": 0, "search_s": 0.0}
                self.fights[self.cur[g]]["decisions"] += 1
                if int(obs["cand_n"][g]) >= 2:
                    self.st["combat_decisions_selected"] += 1
                    jobs.append(g)
            if jobs:
                tf = time.perf_counter()
                self._search(obs, np.array(jobs), a)
                self.st["t_search"] += time.perf_counter() - tf
            if commit is not None:
                commit(a)
            sa = np.full(self.N, -1, np.int32)
            sa[:self.M] = np.where(live, a, -1)
            te = time.perf_counter()
            self.env.step(sa)
            self.st["t_env_mirror"] += time.perf_counter() - te
            for g in np.flatnonzero(live):
                self.hist[g].append(int(a[g]))
            self.st["t_policy"] += time.perf_counter() - t0
            return a
        return act

    # ------------------------------------------------------------------ search
    def _search(self, obs, games, a):
        _, L = self._forward(obs, games)
        logits = np.concatenate(L, 0) if len(L) == 1 else None
        if logits is None:      # chunks may differ in width
            W = max(x.shape[1] for x in L)
            logits = np.full((len(games), W), -np.inf, np.float32)
            k = 0
            for x in L:
                logits[k:k + len(x), :x.shape[1]] = x
                k += len(x)
        plans = []
        for i, g in enumerate(games.tolist()):
            n = int(obs["cand_n"][g])
            if self.when == "unsure":
                z = logits[i, :n].astype(np.float64)
                p = np.exp(z - z.max())
                if p.max() / p.sum() >= self.unsure_p:
                    self.st["skipped_sure"] += 1
                    continue
            c = self._candidates(obs, g, int(a[g]), logits[i])
            if len(c) >= 2:
                plans.append((g, c, logits[i]))
        # chunk the plans so that each chunk's rollouts fit the rollout region
        per = max(1, self.cap // (self.K * self.R))
        for s in range(0, len(plans), per):
            self._search_chunk(obs, plans[s:s + per], a)

    def _search_chunk(self, obs, plans, a):
        t0 = time.perf_counter()
        R = self.R
        slots, first, roots = [], [], []
        pos = self.M
        for g, c, _ in plans:
            for r in range(R):
                roots.append((g, pos, len(c)))
                slots += list(range(pos, pos + len(c)))
                first += c
                pos += len(c)
        assert pos <= self.N
        self._searching = True
        self._roots.clear()
        try:
            for pi, (g, c, _) in enumerate(plans):
                for r in range(R):
                    sd = det_seed(self.seed, self.keys[g], len(self.hist[g]), r)
                    self._branch(g, [roots[pi * R + r][1]], determinized=True, seed=inv_branch_seed(sd))
            src = np.concatenate([np.full(n - 1, root) for _, root, n in roots]).astype(np.int32)
            dst = np.concatenate([np.arange(root + 1, root + n) for _, root, n in roots]).astype(np.int32)
            if len(dst):
                self._branch(src, dst, determinized=False)
        finally:
            self._searching = False
            self._roots.clear()
        slots = np.asarray(slots)
        ob = self.env.obs
        gs = np.array([g for g, _, n in roots for _ in range(n)])
        if not (np.array_equal(ob["cand_n"][slots], obs["cand_n"][gs])
                and np.array_equal(ob["cand"][slots], obs["cand"][gs])):
            raise Desync("fsearch: a determinized root's candidate rows differ from its game's")
        res, hpf = self._rollouts(slots, np.asarray(first, np.int32))
        q = np.full(len(slots), np.nan)
        valid = (res == R_WON) | (res == R_LOST)
        q[valid] = outcome_leaf(res[valid] == R_WON, hpf[valid])
        dt = (time.perf_counter() - t0) / max(1, len(plans))
        self._nlog = getattr(self, "_nlog", 0) + 1
        if self._nlog % 20 == 1:
            self.log(f"fsearch: chunk of {len(plans)} decisions in {time.perf_counter() - t0:.1f}s; searched "
                     f"{self.st['searched'] + len(plans)}, overrides {self.st['overrides']}, fights "
                     f"{len(self.fights)}, t_search {self.st['t_search']:.0f}s")
        p0 = 0
        for g, c, lrow in plans:
            n = len(c)
            block = q[p0:p0 + n * R].reshape(R, n)
            rb = res[p0:p0 + n * R]
            p0 += n * R
            self.st["searched"] += 1
            self.st["rollouts"] += n * R
            self.st["rollout_errors"] += int((rb == R_ERR).sum())
            self.st["rollout_capped"] += int((rb == R_CAP).sum())
            fr = self.fights[self.cur[g]]
            fr["searched"] += 1
            fr["search_s"] += dt
            v = ~np.isnan(block)
            cnt = v.sum(0)
            rec = {"key": self.keys[g], "game": self.keys[g], "candidates": [int(x) for x in c], "n": len(self.hist[g]), "room": fr["room"], "act": fr["act"],
                   "floor": int(obs["global_i"][g, self.G.total_floor]), "cands": [int(x) for x in c],
                   "kinds": [self.kind_names[int(obs["cand"][g, x, self.CC.kind])] for x in c],
                   "rows": obs["cand"][g, c].tolist(), "network_choice": int(c[0]),
                   "logits": [float(lrow[x]) for x in c], "counts": [int(x) for x in cnt],
                   "won": [int(x) for x in ((rb.reshape(R, n) == R_WON).sum(0))], "s": dt}
            if not cnt.any():
                self.st["no_valid"] += 1
                rec.update(scores=None, choice=int(c[0]), override=False, values=None, chosen=int(c[0]), changed=False)
                self.records.append(rec)
                continue
            mean = np.where(cnt > 0, np.where(v, block, 0.0).sum(0) / np.maximum(cnt, 1), -np.inf)
            p = int(np.flatnonzero(mean >= mean.max() - TIE_EPS)[0])
            rec.update(scores=[None if not np.isfinite(m) else float(m) for m in mean], choice=int(c[p]),
                       override=p != 0)
            rec.update(game=rec["key"], candidates=rec["cands"], values=rec["scores"],
                       chosen=rec["choice"], changed=rec["override"])
            self.records.append(rec)
            if p != 0:
                a[g] = c[p]
                self.st["overrides"] += 1
                fr["overrides"] += 1

    def _rollouts(self, slots, first):
        env, G = self.env, self.G
        U = len(slots)
        res = np.zeros(U, np.int8)
        hpf = np.zeros(U)
        running = np.ones(U, bool)
        act = np.full(self.N, -1, np.int32)
        act[slots] = first
        for h in range(ROLL_CAP):
            te = time.perf_counter()
            o, rew, term, trunc, status, _ = env.step(act)
            self.st["t_env_rollout"] += time.perf_counter() - te
            idx = np.flatnonzero(running)
            s = slots[idx]
            self.st["rollout_steps"] += len(idx)
            bad = ((status[s] & BAD_BITS) != 0) | ((trunc[s] != 0) & (term[s] == 0))
            done = (term[s] != 0) & ~bad
            over = ~bad & ~done & (o["global_i"][s, G.is_combat] == 0)
            win_term = done & (rew[s] > 0)
            res[idx[bad]] = R_ERR
            res[idx[done & ~win_term]] = R_LOST
            res[idx[win_term | over]] = R_WON
            fin = idx[win_term | over]
            gi = o["global_i"][slots[fin]]
            hpf[fin] = gi[:, G.hp] / np.maximum(gi[:, G.max_hp], 1)
            running[idx[bad | done | over]] = False
            still = np.flatnonzero(running)
            act[:] = -1
            if not len(still):
                break
            if h == ROLL_CAP - 1:
                res[still] = R_CAP
                break
            acts, _ = self._forward(o, slots[still], rollout=True)
            act[slots[still]] = acts
        return res, hpf

    # ------------------------------------------------------------------ reporting
    def write(self, out_dir) -> dict:
        out = Path(out_dir)
        with open(out / "fsearch.jsonl", "w", encoding="utf-8") as f:
            for r in self.records:
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
        st = dict(self.st, setting="S" if self.preset else "custom-search", preset=self.preset,
                  algorithm=ALGORITHM, hp_w=HP_W, roll_cap=ROLL_CAP,
                  forward_chunk=self.forward_chunk, rollout_capacity=self.cap, device=str(self.device))
        st["mean_rollout_length"] = st["rollout_steps"] / max(1, st["rollouts"])
        st["forwards_per_decision"] = st["fwd_calls"] / max(1, st["searched"])
        st["forward_rows_per_decision"] = st["fwd_rows"] / max(1, st["searched"])
        st["room_census"] = self.census
        st["per_game"] = [{"key": k, "searched": sum(r["key"] == k for r in self.records),
                           "overrides": sum(r["key"] == k and r["override"] for r in self.records),
                           "search_s": sum(f["search_s"] for f in self.fights.values() if f["key"] == k)}
                          for k in self.keys]
        for k in list(st):
            if k.startswith("t_"):
                st[k] = round(st[k], 6)
        fights = [dict(v, search_s=round(v["search_s"], 6)) for v in self.fights.values()]
        st["fights"] = len(fights)
        st["fights_searched"] = sum(1 for f in fights if f["searched"])
        st["search_s_per_searched_fight"] = round(sum(f["search_s"] for f in fights) / max(1, st["fights_searched"]), 1)
        (out / "fsearch_report.json").write_text(json.dumps({**st, "per_fight": fights}, indent=1), encoding="utf-8")
        return st
