"""Full-Episode Monte-Carlo Macro Credit Assignment (Macro-MC) for sts2train PPO.

Motivation:
  In Slay the Spire 2, a full 3-Act winning run spans ~450-600 steps, while standard GPU PPO uses
  rollout=64 (~8 rollout chunks per run). Short-horizon GAE bootstraps across 7-8 rollout boundaries,
  washing out the true long-horizon value of non-combat macro decisions (CardReward drafting/skipping,
  Power selection, Shop purchases/removals, RestSite upgrades, Boss Relics, and Map routing) whose
  payoff materializes 150-450 steps later in Act 2/3 Boss fights.

Mechanism (100% pure RL, zero heuristics, zero leakage):
  - Tracks ONLY fresh Floor-1 training-stream episodes (never harvest anchors, never eval seeds).
  - Records ONLY non-combat branching macro decisions (`is_combat == 0` and `cand_n > 1`), which
    are ~40-55 decisions per full run (~2 GB CPU RAM for 2048 envs, zero GPU rollout-store cost).
  - When a fresh episode terminates (`term == True`, real Win/Loss, never truncation), computes the
    EXACT unbootstrapped Monte-Carlo remaining return `G_t = R_total - cum_r_before` (using exact
    unshaped rewards: protocol + boss_bonus + boss_hp_bonus + win_bonus) and exact `won in {0, 1}`.
  - Drains completed full-run macro transitions once per update (FIFO, zero stale off-policy reuse)
    and executes one gentle eager gradient step (`lr * lr_scale`, tight `clip=0.15`, `dual_clip=2.0`)
    directly anchoring:
      1. `V(s)` to exact `G_t` (unbootstrapped 600-step return),
      2. `aux win_prob` to exact `won in {0, 1}` (unbootstrapped victory label),
      3. `pi(a|s)` to unbiased full-horizon advantage `A_t = G_t - V_old(s_t)` standardized across
         all completed fresh episodes (both wins and losses).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
import torch
import torch.nn.functional as F

from .features import ROW_TRUNCATED, ModelSpec


@dataclass(slots=True)
class _PendingMacro:
    obs: dict[str, np.ndarray]
    act: int
    old_logp: float
    old_val: float
    cum_r_before: float


@dataclass(slots=True)
class _ReadyMacro:
    obs: dict[str, np.ndarray]
    act: int
    old_logp: float
    old_val: float
    g_true: float
    adv_mc: float
    won: float


class MacroMCTracker:
    """Tracks full-episode non-combat macro decisions for fresh Floor-1 runs and runs unbiased MC updates."""

    def __init__(
        self,
        spec: ModelSpec,
        num_envs: int,
        buffers: tuple[str, ...],
        max_rows: int,
        *,
        max_per_ep: int = 96,
        max_ready: int = 12288,
    ) -> None:
        self.num_envs = int(num_envs)
        self.buffers = tuple(buffers)
        self.max_rows = int(max_rows)
        self.max_per_ep = int(max_per_ep)
        self.is_combat_col = spec.aux_fields.index("is_combat")
        self.fresh_ok = np.ones(self.num_envs, dtype=bool)
        self.cum_r = np.zeros(self.num_envs, dtype=np.float64)
        self.ep_buf: list[list[_PendingMacro]] = [[] for _ in range(self.num_envs)]
        self.ready: deque[_ReadyMacro] = deque(maxlen=int(max_ready))
        self._ep_done_window = 0
        self._ep_wins_window = 0

    def reset_all(self, is_anchor: np.ndarray | None = None) -> None:
        self.cum_r.fill(0.0)
        for b in self.ep_buf:
            b.clear()
        if is_anchor is not None:
            self.fresh_ok[:] = ~np.asarray(is_anchor, dtype=bool)
        else:
            self.fresh_ok[:] = True

    def record_before_step(
        self,
        obs: dict[str, np.ndarray],
        actions: np.ndarray,
        logp: np.ndarray,
        values: np.ndarray,
        valid: np.ndarray,
    ) -> None:
        """Record non-combat branching macro decisions (`is_combat == 0` and `cand_n > 1`) for fresh episodes."""
        is_macro = (
            self.fresh_ok
            & valid
            & (obs["aux"][:, self.is_combat_col] == 0)
            & (obs["cand_n"] > 1)
        )
        idxs = np.flatnonzero(is_macro)
        if len(idxs) == 0:
            return
        mr = self.max_rows
        bufs = self.buffers
        for i in idxs:
            ii = int(i)
            slot_buf = self.ep_buf[ii]
            if len(slot_buf) >= self.max_per_ep:
                continue
            snap: dict[str, np.ndarray] = {}
            for k in bufs:
                arr = obs[k][ii]
                if k in ROW_TRUNCATED:
                    w = min(arr.shape[0], mr)
                    if w < mr:
                        pad = np.zeros((mr, *arr.shape[1:]), dtype=arr.dtype)
                        pad[:w] = arr[:w]
                        snap[k] = pad
                    else:
                        snap[k] = arr[:mr].copy()
                else:
                    snap[k] = arr.copy()
            slot_buf.append(
                _PendingMacro(
                    obs=snap,
                    act=int(actions[ii]),
                    old_logp=float(logp[ii]),
                    old_val=float(values[ii]),
                    cum_r_before=float(self.cum_r[ii]),
                )
            )

    def record_after_step(
        self,
        r_unshaped: np.ndarray,
        term: np.ndarray,
        trunc: np.ndarray,
        fin: list[dict],
        next_is_anchor: np.ndarray | None = None,
    ) -> None:
        """Accumulate unshaped episode rewards; flush terminated fresh episodes into ready queue."""
        self.cum_r += np.asarray(r_unshaped, dtype=np.float64)
        done = (np.asarray(term) != 0) | (np.asarray(trunc) != 0)
        if not done.any():
            return
        fin_by_slot = {int(e["slot"]): e for e in fin if "slot" in e}
        done_idxs = np.flatnonzero(done)
        for i in done_idxs:
            ii = int(i)
            is_term = bool(term[ii]) and not bool(trunc[ii])
            slot_buf = self.ep_buf[ii]
            if self.fresh_ok[ii] and is_term and slot_buf:
                e = fin_by_slot.get(ii)
                # Double-check start_floor <= 1 if available to guarantee zero anchor leakage
                if e is not None and int(e.get("start_floor", 1)) <= 1:
                    r_tot = float(e.get("return", self.cum_r[ii]))
                    won = 1.0 if bool(e.get("win", False)) else 0.0
                    for rec in slot_buf:
                        g_true = r_tot - rec.cum_r_before
                        adv_mc = g_true - rec.old_val
                        self.ready.append(
                            _ReadyMacro(
                                obs=rec.obs,
                                act=rec.act,
                                old_logp=rec.old_logp,
                                old_val=rec.old_val,
                                g_true=g_true,
                                adv_mc=adv_mc,
                                won=won,
                            )
                        )
                    self._ep_done_window += 1
                    self._ep_wins_window += int(won > 0.5)
            slot_buf.clear()
            self.cum_r[ii] = 0.0
            if next_is_anchor is not None:
                self.fresh_ok[ii] = not bool(next_is_anchor[ii])
            else:
                self.fresh_ok[ii] = True

    def step_update(
        self,
        model: torch.nn.Module,
        opt: torch.optim.Optimizer,
        device: torch.device,
        *,
        amp: bool,
        clip: float,
        dual_clip: float,
        vf_coef: float,
        aux_coef: float,
        ent_coef: float,
        max_grad_norm: float,
        lr_scale: float = 0.35,
        min_batch: int = 512,
        max_batch: int = 2048,
        max_steps: int = 2,
    ) -> dict[str, float] | None:
        """Run 1-2 gentle eager full-horizon PPO+Value+WinProb steps shuffled across ALL newly completed fresh runs."""
        if lr_scale <= 0.0 or len(self.ready) < min_batch:
            return None

        items = list(self.ready)
        self.ready.clear()  # strictly fresh on-policy: never carry stale macro transitions across updates!
        ep_cnt = self._ep_done_window
        win_cnt = self._ep_wins_window
        self._ep_done_window = 0
        self._ep_wins_window = 0

        # Compute unbiased advantage mean/std across ALL ~250 finished fresh episodes BEFORE sampling!
        all_adv = np.array([r.adv_mc for r in items], dtype=np.float32)
        adv_mean = float(all_adv.mean())
        adv_std = max(float(all_adv.std()), 1e-6)

        # Win-preserving stratified sampling with dynamic ceiling:
        # At low WR (<15%), preserve 100% of winning episodes' macro transitions up to 25% of batch.
        # At higher WR (20%-55%+), smoothly widen win_frac_cap = max(0.25, min(0.60, p_win_pop + 0.10))
        # so winning decks are never artificially throttled as WR climbs past 25% -> 50%+.
        # Population (adv_mean, adv_std) + exact importance weights (w_win_val, w_loss_val) keep V(s) & win_prob 100% unbiased!
        cap = min(len(items), int(max_batch) * max(1, int(max_steps)))
        win_idxs = [idx for idx, r in enumerate(items) if r.won > 0.5]
        loss_idxs = [idx for idx, r in enumerate(items) if r.won <= 0.5]
        p_win_pop = len(win_idxs) / max(1.0, float(len(items)))
        win_frac_cap = max(0.25, min(0.60, p_win_pop + 0.10))
        win_cap = max(1, int(round(cap * win_frac_cap)))
        if len(win_idxs) > win_cap:
            win_sel = [win_idxs[int(i)] for i in np.random.permutation(len(win_idxs))[:win_cap]]
        else:
            win_sel = list(win_idxs)
        rem_cap = max(0, cap - len(win_sel))
        if len(loss_idxs) > rem_cap:
            loss_sel = [loss_idxs[int(i)] for i in np.random.permutation(len(loss_idxs))[:rem_cap]]
        else:
            loss_sel = list(loss_idxs)
        comb = win_sel + loss_sel
        np.random.shuffle(comb)
        # Exact importance weights for V(s) and win_prob BCE so oversampling wins NEVER biases value/win calibration!
        n_all = float(len(items))
        n_sel = float(len(comb))
        w_win_val = (len(win_idxs) / n_all) / max(1e-6, len(win_sel) / n_sel) if win_sel else 1.0
        w_loss_val = (len(loss_idxs) / n_all) / max(1e-6, len(loss_sel) / n_sel) if loss_sel else 1.0
        sel = [items[i] for i in comb]
        chunks = [sel[k:k + int(max_batch)] for k in range(0, len(sel), int(max_batch)) if len(sel[k:k + int(max_batch)]) >= min_batch]
        if not chunks:
            return None

        use_aux = bool(getattr(model, "aux_heads", False)) and aux_coef > 0.0
        mc_clip = min(float(clip), 0.15)
        orig_lrs = [pg["lr"] for pg in opt.param_groups]
        pg_sum = vl_sum = wb_sum = kl_sum = g_sum = v_sum = wf_sum = 0.0
        n_tot = 0
        n_done = 0
        try:
            for pg, base_lr in zip(opt.param_groups, orig_lrs):
                pg["lr"] = base_lr * float(lr_scale)
            for batch in chunks:
                xb: dict[str, torch.Tensor] = {}
                c_max = max(1, min(self.max_rows, max(int(r.obs["cand_n"]) for r in batch)))
                for k in self.buffers:
                    stacked = np.stack([r.obs[k] for r in batch], axis=0)
                    if k == "cand":
                        stacked = stacked[:, :c_max]
                    t = torch.from_numpy(np.ascontiguousarray(stacked))
                    xb[k] = t.to(device, non_blocking=(device.type == "cuda"))

                act = torch.tensor([r.act for r in batch], dtype=torch.long, device=device)
                old_logp = torch.tensor([r.old_logp for r in batch], dtype=torch.float32, device=device)
                g_true = torch.tensor([r.g_true for r in batch], dtype=torch.float32, device=device)
                adv_raw = torch.tensor([r.adv_mc for r in batch], dtype=torch.float32, device=device)
                won = torch.tensor([r.won for r in batch], dtype=torch.float32, device=device)

                adv = (adv_raw - adv_mean) / adv_std

                opt.zero_grad(set_to_none=True)
                if amp and device.type == "cuda":
                    with torch.autocast("cuda", dtype=torch.bfloat16):
                        if use_aux:
                            logits, v, heads = model(xb, aux=True)
                        else:
                            logits, v = model(xb)
                            heads = None
                else:
                    if use_aux:
                        logits, v, heads = model(xb, aux=True)
                    else:
                        logits, v = model(xb)
                        heads = None

                logp_all = F.log_softmax(logits.float(), dim=-1)
                new_logp = logp_all.gather(1, act.unsqueeze(1)).squeeze(1)
                ent = -(logp_all.exp() * logp_all.clamp_min(-1e4)).sum(-1).mean()

                logr = (new_logp - old_logp).clamp(-20.0, 20.0)
                ratio = logr.exp()
                s1 = ratio * adv
                s2 = ratio.clamp(1.0 - mc_clip, 1.0 + mc_clip) * adv
                surr = torch.minimum(s1, s2)
                if dual_clip > 1.0:
                    surr = torch.where(adv < 0.0, torch.maximum(surr, float(dual_clip) * adv), surr)
                pg_loss = -surr.mean()

                v_f = v.float()
                w_cal = torch.where(won > 0.5, torch.full_like(won, w_win_val), torch.full_like(won, w_loss_val))
                vl = 0.5 * (w_cal * ((v_f - g_true) ** 2)).mean()

                loss = pg_loss + float(vf_coef) * vl - float(ent_coef) * ent
                wb_val = 0.0
                if heads is not None and "win_logit" in heads:
                    wl = (w_cal * F.binary_cross_entropy_with_logits(heads["win_logit"].float(), won, reduction="none")).mean()
                    loss = loss + max(float(aux_coef), 0.15) * wl
                    wb_val = float(wl.detach().item())

                if not torch.isfinite(loss):
                    opt.zero_grad(set_to_none=True)
                    continue

                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), float(max_grad_norm))
                opt.step()

                with torch.no_grad():
                    kl = float(((ratio - 1.0) - logr).mean().item())
                n_tot += len(batch)
                n_done += 1
                pg_sum += float(pg_loss.detach().item())
                vl_sum += float(vl.detach().item())
                wb_sum += wb_val
                kl_sum += kl
                g_sum += float(g_true.mean().item())
                v_sum += float(v_f.detach().mean().item())
                wf_sum += float(won.mean().item())
        finally:
            for pg, base_lr in zip(opt.param_groups, orig_lrs):
                pg["lr"] = base_lr

        if n_done == 0:
            return None
        inv = 1.0 / float(n_done)
        return {
            "n": float(n_tot),
            "eps": float(ep_cnt),
            "wins": float(win_cnt),
            "pg": pg_sum * inv,
            "vl": vl_sum * inv,
            "wb": wb_sum * inv,
            "kl": kl_sum * inv,
            "g_mean": g_sum * inv,
            "v_mean": v_sum * inv,
            "win_frac": wf_sum * inv,
        }
