"""Unified-memory rollout store and coarse shape-bucketing observation bridge for MLX.

Why shape bucketing?
  `mx.compile` caches fused Metal graphs keyed by input shapes. Dynamic sequence dimensions
  (`cand`, `prompt_options`, `deck`, `relics`) vary from step to step; bucketing each to a small
  fixed ladder (all `>= actual_need` with zero-padded trailing rows) keeps the compiled graph cache
  tiny (~4-12 graphs total) while computing BIT-IDENTICAL masked logits, values, and gradients.
"""

from __future__ import annotations

import numpy as np
import mlx.core as mx

from ..features import (
    ROW_TRUNCATED,
    USED_BUFFERS,
    ModelSpec,
    _DECK_N_COL,
    _PROMPT_N_COL,
    _RELIC_N_COL,
    _deck_relic_need,
    _row_need,
    _static_need,
)

BUCKET_CAND = (8, 16, 32, 64)
BUCKET_PROMPT = (8, 32, 64)
BUCKET_DECK = (16, 32, 64, 96)
BUCKET_RELIC = (8, 16, 32)


def bucket_width(need: int, cap: int, ladder: tuple[int, ...]) -> int:
    """Smallest width in `ladder` that is >= `need`, clamped to `cap`."""
    need = max(1, min(int(need), int(cap)))
    for b in ladder:
        if b >= need:
            return min(b, int(cap))
    return int(cap)


def _resize_axis1(a: np.ndarray, w: int) -> np.ndarray:
    cur = a.shape[1]
    if cur == w:
        return a if a.flags.c_contiguous else np.ascontiguousarray(a)
    if cur > w:
        s = a[:, :w]
        return s if s.flags.c_contiguous else np.ascontiguousarray(s)
    out = np.zeros((a.shape[0], w, *a.shape[2:]), dtype=a.dtype)
    out[:, :cur] = a
    return out


def obs_to_mlx(
    obs: dict[str, np.ndarray],
    *,
    max_rows: int | None = None,
    static: bool = False,
    bucket: bool = True,
    buffers: tuple[str, ...] = USED_BUFFERS,
) -> dict[str, mx.array]:
    """Convert a NumPy observation dict directly into MLX arrays with optional coarse shape bucketing."""
    c_raw, p_raw = _static_need(obs, max_rows) if static else _row_need(obs, max_rows)
    c_cap = obs["cand"].shape[1] if max_rows is None else min(max_rows, obs["cand"].shape[1])
    p_cap = obs["prompt_options"].shape[1] if max_rows is None else min(max_rows, obs["prompt_options"].shape[1])

    if static:
        c_w, p_w = c_raw, p_raw
        d_w = obs["deck"].shape[1] if "deck" in obs else 1
        r_w = obs["relics"].shape[1] if "relics" in obs else 1
    else:
        d_raw, r_raw = _deck_relic_need(obs)
        d_cap = obs["deck"].shape[1] if "deck" in obs else 1
        r_cap = obs["relics"].shape[1] if "relics" in obs else 1
        if bucket:
            c_w = bucket_width(c_raw, c_cap, BUCKET_CAND)
            p_w = bucket_width(p_raw, p_cap, BUCKET_PROMPT)
            d_w = bucket_width(d_raw, d_cap, BUCKET_DECK)
            r_w = bucket_width(r_raw, r_cap, BUCKET_RELIC)
        else:
            c_w, p_w, d_w, r_w = c_raw, p_raw, d_raw, r_raw

    out: dict[str, mx.array] = {}
    for name in buffers:
        a = obs[name]
        if name == "cand":
            a = _resize_axis1(a, c_w)
        elif name == "prompt_options":
            a = _resize_axis1(a, p_w)
        elif name == "deck":
            a = _resize_axis1(a, d_w)
        elif name == "relics":
            a = _resize_axis1(a, r_w)
        elif not a.flags.c_contiguous:
            a = np.ascontiguousarray(a)
        if a.dtype == np.uint8:
            a = a.astype(np.int32)
        out[name] = mx.array(a)
    return out


class RolloutStoreMLX:
    """Unified-memory NumPy-backed rollout store for MLX (single copy in RAM, zero duplicate GPU buffer).

    Mirrors `sts2train.features.RolloutStore`'s public attributes (`actions`, `logp`, `values`, `rewards`,
    `dones`, `valid`, `buffers`, `nbytes`, `rows`) so all `ppo.py` bookkeeping works seamlessly.
    """

    def __init__(
        self,
        spec: ModelSpec,
        steps: int,
        num_envs: int,
        max_rows: int,
        dtypes: dict[str, np.dtype],
        buffers: tuple[str, ...] = USED_BUFFERS,
    ):
        self.T, self.N, self.max_rows = steps, num_envs, max_rows
        self.buffers = tuple(buffers)
        gi_cols = spec.cols["global_i"]
        self._prompt_col = gi_cols["prompt_option_n"]
        self._deck_col = gi_cols.get("deck_n", _DECK_N_COL)
        self._relic_col = gi_cols.get("relic_n", _RELIC_N_COL)

        self.obs: dict[str, np.ndarray] = {}
        for name in self.buffers:
            shape = list(spec.shapes[name])
            if name in ROW_TRUNCATED:
                shape[0] = min(shape[0], max_rows)
            self.obs[name] = np.zeros((steps, num_envs, *shape), dtype=np.dtype(dtypes[name]))

        self.actions = np.zeros((steps, num_envs), dtype=np.int64)
        self.logp = np.zeros((steps, num_envs), dtype=np.float32)
        self.values = np.zeros((steps, num_envs), dtype=np.float32)
        self.rewards = np.zeros((steps, num_envs), dtype=np.float32)
        self.dones = np.zeros((steps, num_envs), dtype=np.float32)
        self.valid = np.zeros((steps, num_envs), dtype=bool)
        self.cand_n_h = np.zeros((steps, num_envs), dtype=np.int64)
        self.prompt_n_h = np.zeros((steps, num_envs), dtype=np.int64)
        self.deck_n_h = np.zeros((steps, num_envs), dtype=np.int64)
        self.relic_n_h = np.zeros((steps, num_envs), dtype=np.int64)

    def put_obs(self, t: int, obs: dict[str, np.ndarray]) -> None:
        """Store step `t` directly from the simulator's NumPy observation views."""
        for name in self.buffers:
            dst = self.obs[name][t]
            src = obs[name]
            if name in ROW_TRUNCATED:
                w = min(src.shape[1], dst.shape[1])
                dst[:, :w] = src[:, :w]
                if w < dst.shape[1]:
                    dst[:, w:] = 0
            else:
                dst[...] = src
        self.cand_n_h[t] = obs["cand_n"]
        gi = obs["global_i"]
        self.prompt_n_h[t] = gi[:, self._prompt_col]
        if "deck" in self.obs:
            dn = gi[:, self._deck_col] if self._deck_col < gi.shape[1] else np.full(len(gi), self.obs["deck"].shape[2], dtype=np.int64)
            if int(dn.max()) <= 0 and "deck" in obs and bool((obs["deck"][:, :, 0] != 0).any()):
                self.deck_n_h[t] = self.obs["deck"].shape[2]
            else:
                self.deck_n_h[t] = dn
        if "relics" in self.obs:
            rn = gi[:, self._relic_col] if self._relic_col < gi.shape[1] else np.full(len(gi), self.obs["relics"].shape[2], dtype=np.int64)
            if int(rn.max()) <= 0 and "relics" in obs and bool((obs["relics"][:, :, 0] != 0).any()):
                self.relic_n_h[t] = self.obs["relics"].shape[2]
            else:
                self.relic_n_h[t] = rn

    def rows(self, index: np.ndarray) -> tuple[int, int, int, int]:
        index = np.asarray(index)
        if not len(index):
            return 1, 1, 1, 1
        c = int(self.cand_n_h.reshape(-1)[index].max())
        p = int(self.prompt_n_h.reshape(-1)[index].max())
        d = int(self.deck_n_h.reshape(-1)[index].max()) if "deck" in self.obs else 1
        r = int(self.relic_n_h.reshape(-1)[index].max()) if "relics" in self.obs else 1
        d_cap = self.obs["deck"].shape[2] if "deck" in self.obs else 1
        r_cap = self.obs["relics"].shape[2] if "relics" in self.obs else 1
        return (
            max(1, min(c, self.obs["cand"].shape[2])),
            max(1, min(p, self.obs["prompt_options"].shape[2])),
            max(1, min(d, d_cap)),
            max(1, min(r, r_cap)),
        )

    def batch_mlx(self, index: np.ndarray, *, static: bool = False, bucket: bool = True) -> dict[str, mx.array]:
        """Gather flat sample indices `index` directly into bucketed MLX arrays."""
        idx = np.asarray(index, dtype=np.int64)
        c_cap = self.obs["cand"].shape[2]
        p_cap = self.obs["prompt_options"].shape[2]
        d_cap = self.obs["deck"].shape[2] if "deck" in self.obs else 1
        r_cap = self.obs["relics"].shape[2] if "relics" in self.obs else 1
        if static:
            c_w, p_w, d_w, r_w = c_cap, p_cap, d_cap, r_cap
        else:
            c_raw, p_raw, d_raw, r_raw = self.rows(idx)
            if bucket:
                c_w = bucket_width(c_raw, c_cap, BUCKET_CAND)
                p_w = bucket_width(p_raw, p_cap, BUCKET_PROMPT)
                d_w = bucket_width(d_raw, d_cap, BUCKET_DECK)
                r_w = bucket_width(r_raw, r_cap, BUCKET_RELIC)
            else:
                c_w, p_w, d_w, r_w = c_raw, p_raw, d_raw, r_raw

        out: dict[str, mx.array] = {}
        for name in self.buffers:
            v = self.obs[name]
            flat = v.reshape(self.T * self.N, *v.shape[2:])
            sel = flat[idx]
            if name == "cand":
                sel = _resize_axis1(sel, c_w)
            elif name == "prompt_options":
                sel = _resize_axis1(sel, p_w)
            elif name == "deck":
                sel = _resize_axis1(sel, d_w)
            elif name == "relics":
                sel = _resize_axis1(sel, r_w)
            if sel.dtype == np.uint8:
                sel = sel.astype(np.int32)
            out[name] = mx.array(sel)
        return out

    def drop_potion_stats(self, model) -> dict:
        """Compute DiscardPotion rollout telemetry directly on host NumPy arrays (zero GPU round-trip)."""
        from ..ppo import DROP_POTION_METRICS
        ids = getattr(model, "_drop_ids", None)
        if not isinstance(ids, dict):
            return {k: (None if k == "drop_potion_actions" else 0) for k in DROP_POTION_METRICS}
        cand = self.obs["cand"].reshape(self.T * self.N, *self.obs["cand"].shape[2:])
        ok = self.valid.reshape(-1)
        a = np.clip(self.actions.reshape(-1), 0, cand.shape[1] - 1)
        kind = cand[np.arange(len(a)), a, ids["kind_col"]]
        n_act = int(((kind == ids["kind"]) & ok).sum())
        if not getattr(model, "mask_drop_potion", False):
            return dict(zip(DROP_POTION_METRICS, (n_act, 0, 0)))

        cand_n = self.obs["cand_n"].reshape(-1)
        gi = self.obs["global_i"].reshape(self.T * self.N, -1)
        pot = self.obs["potions"].reshape(self.T * self.N, *self.obs["potions"].shape[2:])
        rew = self.obs["rewards"].reshape(self.T * self.N, *self.obs["rewards"].shape[2:])
        sh = self.obs["shop"].reshape(self.T * self.N, *self.obs["shop"].shape[2:])
        valid = np.arange(cand.shape[1])[None, :] < cand_n[:, None]
        drop = (cand[..., ids["kind_col"]] == ids["kind"]) & valid
        slots = gi[:, ids["slots_col"]]
        held = (pot[..., ids["potion_col"]] != 0).sum(axis=1)
        full = (slots > 0) & (held >= slots)
        offer = (rew[..., ids["reward_col"]] == ids["reward"]).any(axis=1) | (
            (sh[..., ids["cat_col"]] == ids["shop"])
            & (sh[..., ids["stocked_col"]] != 0)
            & (sh[..., ids["afford_col"]] != 0)
        ).any(axis=1)
        masked = drop & (~(full & offer))[:, None]
        fb = masked.any(axis=1) & (~(valid & (~masked)).any(axis=1))
        eff_masked = masked & (~fb)[:, None]
        return dict(zip(DROP_POTION_METRICS, (n_act, int((eff_masked.sum(axis=1) * ok).sum()), int((fb & ok).sum()))))

    @property
    def nbytes(self) -> int:
        return sum(v.nbytes for v in self.obs.values())
