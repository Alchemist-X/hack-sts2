"""Bounded-Trust-Region ReST-EM / Winner Self-Imitation Learning (Winner-SIL) for sts2train.

Motivation:
  At 15%-25% win rate on STS2 Ascension 8-10, ~80% of online RL rollouts are losses whose negative
  advantages flatten softmax entropy and dilute the ~15-35 genuinely winning runs produced every update.
  Winner-SIL implements a strictly on-policy / near-policy ReST-EM flywheel (100% self-generated from
  the training seedstream, zero human data, zero eval seeds, zero rollout-speed overhead):

  Stream A (Winning Macro Decisions):
    - Strategic non-combat decisions (`CardDraft`, `Shop`, `RestSite`, `Map`, `Event`, `PromptSelect`)
      from fresh Floor-1 runs that end in full Victory (`term & ~trunc & win & start_floor <= 1`).
  Stream B (Winning Act 2+ Boss Combat Decisions):
    - Combat decisions (`is_combat == 1, cand_n > 1`) inside Act 2+ Boss fights (including Act 3 Boss
      and A10 Double-Boss, from both fresh runs and pure Copy-0 harvest starts) that end in a verified
      Boss Kill (Act 2 -> Act 3 transition after Boss combat, or full Victory!).

  Bounded Trust-Region Target (mathematically immune to entropy collapse or KL explosion):
    For each verified winning decision (s, a*, pi_old), define surprise weight:
      w_surp = clamp(1.0 - pi_old(a* | s), 0.10, 1.0)
      alpha  = w_surp / (beta_kl + w_surp)        # with beta_kl=2.0 -> alpha in [0.048, 0.333]
      target = (1 - alpha) * pi_old + alpha * onehot(a*)
    Minimizing exact forward KL D_KL(target || pi_theta) moves probability smoothly onto surprising
    winning plays while preserving >= (1 - alpha) of pi_old at every state.
    Every stored transition expires after `max_age` updates or `max_uses` replay draws.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
import torch
import torch.nn.functional as F

from .features import ROW_TRUNCATED, ModelSpec
from .macro_mc import StrategicMacroSpec


@dataclass(slots=True)
class _PendingSIL:
    obs: dict[str, np.ndarray]
    act: int
    old_probs: np.ndarray  # float16 [cand_w] exact legal distribution pi_old(.|s)


@dataclass(slots=True)
class _WinItem:
    obs: dict[str, np.ndarray]
    act: int
    old_probs: np.ndarray  # float16 [cand_w]
    created_upd: int
    uses: int = 0
    stream: int = 0        # 0 = winning macro, 1 = winning Act 2+ boss combat


def bounded_trust_target(
    old_probs: torch.Tensor,
    act: torch.Tensor,
    *,
    beta_kl: float = 2.0,
    min_surp: float = 0.10,
    uniform_alpha: float | None = None,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Closed-form bounded trust-region target: target = (1 - alpha) * pi_old + alpha * onehot(act).

    When `uniform_alpha` is set (> 0), uses constant step size alpha instead of `1 - p(a*)` surprise weighting,
    eliminating random-misplay entropy amplification inside winning runs.
    Returns (target [B, C] float32, alpha [B] float32).
    """
    p = old_probs.float().clamp_min(0.0)
    p = p / p.sum(dim=-1, keepdim=True).clamp_min(1e-12)
    if uniform_alpha is not None:
        alpha = torch.full((p.shape[0],), float(max(0.0, min(1.0, uniform_alpha))), dtype=torch.float32, device=p.device)
    else:
        p_act = p.gather(1, act.unsqueeze(1)).squeeze(1)
        w_surp = (1.0 - p_act).clamp(float(min_surp), 1.0)
        alpha = w_surp / (max(float(beta_kl), 1e-3) + w_surp)
    target = (1.0 - alpha.unsqueeze(1)) * p
    target.scatter_add_(1, act.unsqueeze(1), alpha.unsqueeze(1))
    target = target / target.sum(dim=-1, keepdim=True).clamp_min(1e-12)
    return target, alpha


class WinnerSILTracker:
    """Tracks recent winning Macro + Act 2+ Boss Combat trajectories and runs bounded-KL ReST-EM updates."""

    def __init__(
        self,
        spec: ModelSpec,
        num_envs: int,
        buffers: tuple[str, ...],
        max_rows: int,
        *,
        max_macro_per_ep: int = 72,
        max_boss_per_fight: int = 48,
        max_macro_buf: int = 4096,
        max_boss_buf: int = 4096,
        max_age: int = 16,
        max_uses: int = 2,
        min_boss_act: int = 1,  # 0-based act_index >= 1 -> Act 2 & Act 3 Bosses (+ A10 Double-Boss!)
        macro_slot_mask: np.ndarray | None = None,
        boss_slot_mask: np.ndarray | None = None,
    ) -> None:
        self.num_envs = int(num_envs)
        self.buffers = tuple(buffers)
        self.max_rows = int(max_rows)
        self.max_macro_per_ep = int(max_macro_per_ep)
        self.max_boss_per_fight = int(max_boss_per_fight)
        self.max_age = max(1, int(max_age))
        self.max_uses = max(1, int(max_uses))
        self.min_boss_act = int(min_boss_act)
        self.macro_slot_ok = (
            np.asarray(macro_slot_mask, dtype=bool).copy()
            if macro_slot_mask is not None
            else np.ones(self.num_envs, dtype=bool)
        )
        self.boss_slot_ok = (
            np.asarray(boss_slot_mask, dtype=bool).copy()
            if boss_slot_mask is not None
            else np.ones(self.num_envs, dtype=bool)
        )
        self.strat_spec = StrategicMacroSpec(spec)

        self.is_combat_col = spec.aux_fields.index("is_combat")
        self.act_col = spec.aux_fields.index("act_index")
        mn_cols = (spec.cols.get("map_nodes") or {})
        self.mn_pt_col = int(mn_cols.get("point_type", 0))
        self.mn_cur_col = int(mn_cols.get("current", 1))
        pt_names = list((spec.enum_names or {}).get("MapPointType") or ())
        self.pt_boss = pt_names.index("Boss") if "Boss" in pt_names else -1

        self.fresh_ok = np.ones(self.num_envs, dtype=bool)
        self.macro_ep_buf: list[list[_PendingSIL]] = [[] for _ in range(self.num_envs)]
        self.boss_fight_buf: list[list[_PendingSIL]] = [[] for _ in range(self.num_envs)]
        self.in_target_boss = np.zeros(self.num_envs, dtype=bool)
        self.boss_fight_act = np.full(self.num_envs, -1, dtype=np.int32)

        self.macro_wins: deque[_WinItem] = deque(maxlen=int(max_macro_buf))
        self.boss_wins: deque[_WinItem] = deque(maxlen=int(max_boss_buf))
        self._upd_idx = 0
        self._added_macro_w = 0
        self._added_boss_w = 0
        self._macro_win_eps = 0
        self._boss_win_fights = 0

    def reset_all(self, is_anchor: np.ndarray | None = None) -> None:
        for b in self.macro_ep_buf:
            b.clear()
        for b in self.boss_fight_buf:
            b.clear()
        self.in_target_boss.fill(False)
        self.boss_fight_act.fill(-1)
        if is_anchor is not None:
            self.fresh_ok[:] = ~np.asarray(is_anchor, dtype=bool)
        else:
            self.fresh_ok[:] = True

    def _snap_obs(self, obs: dict[str, np.ndarray], ii: int) -> dict[str, np.ndarray]:
        mr = self.max_rows
        snap: dict[str, np.ndarray] = {}
        for k in self.buffers:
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
        return snap

    def _is_boss_cell(self, obs: dict[str, np.ndarray], slots: np.ndarray) -> np.ndarray:
        if self.pt_boss < 0 or "map_nodes" not in obs or len(slots) == 0:
            return np.zeros(len(slots), dtype=bool)
        mn = obs["map_nodes"][slots]  # [K, R, C, F]
        cur = mn[..., self.mn_cur_col] != 0
        pt = mn[..., self.mn_pt_col] == self.pt_boss
        return (cur & pt).reshape(len(slots), -1).any(axis=1)

    def _extract_probs(self, logits: torch.Tensor | np.ndarray, slots: np.ndarray) -> np.ndarray:
        """Compute float16 [len(slots), max_rows] legal policy probabilities ONLY on selected slots (19 KB copy!)."""
        mr = self.max_rows
        if len(slots) == 0:
            return np.zeros((0, mr), dtype=np.float16)
        if isinstance(logits, torch.Tensor):
            idx_t = torch.as_tensor(slots, dtype=torch.long, device=logits.device)
            lg = logits.index_select(0, idx_t).float()
            p = F.softmax(lg, dim=-1).to(torch.float16).cpu().numpy()
        else:
            lg = np.asarray(logits[slots], dtype=np.float32)
            lg = lg - lg.max(axis=-1, keepdims=True)
            e = np.exp(np.clip(lg, -60.0, 0.0))
            p = (e / np.maximum(e.sum(axis=-1, keepdims=True), 1e-12)).astype(np.float16)
        w = p.shape[1]
        if w < mr:
            pad = np.zeros((len(slots), mr), dtype=np.float16)
            pad[:, :w] = p
            return pad
        return p[:, :mr].copy()

    def record_before_step(
        self,
        obs: dict[str, np.ndarray],
        actions: np.ndarray,
        logits: torch.Tensor | np.ndarray,
        valid: np.ndarray,
    ) -> None:
        """Record candidate strategic macro steps (fresh runs) & Act 2+ Boss combat steps (all runs)."""
        aux = obs["aux"]
        is_comb = aux[:, self.is_combat_col] != 0
        act_idx = aux[:, self.act_col]
        cand_n = obs["cand_n"]
        br = valid & (cand_n > 1)

        # Stream A: Fresh non-combat strategic macro steps (GCME: restricted to greedy-combat macro slots!)
        m_raw = np.flatnonzero(self.fresh_ok & self.macro_slot_ok & (~is_comb) & br)
        ss = self.strat_spec
        cand_buf = obs.get("cand")
        m_keep: list[int] = []
        for i in m_raw:
            ii = int(i)
            if len(self.macro_ep_buf[ii]) >= self.max_macro_per_ep:
                continue
            act_i = int(actions[ii])
            if cand_buf is not None:
                cn_i = min(int(cand_n[ii]), cand_buf.shape[1])
                ks_i = cand_buf[ii, :cn_i, ss.kind_col]
                ck_i = int(ks_i[act_i]) if 0 <= act_i < cn_i else -1
                if not ss.is_row_strategic(ks_i, cn_i, ck_i):
                    continue
            m_keep.append(ii)

        # Stream B: Act 2+ Boss combat steps (Harvest Boss anchors (~fresh_ok) + stochastic-combat fresh slots!)
        allow_boss = (~self.fresh_ok) | self.boss_slot_ok
        b_cand = np.flatnonzero(allow_boss & is_comb & (act_idx >= self.min_boss_act) & br)
        b_keep: list[int] = []
        if len(b_cand) > 0:
            is_boss = self._is_boss_cell(obs, b_cand)
            b_keep = [int(slot) for slot, ib in zip(b_cand, is_boss) if ib]

        if not m_keep and not b_keep:
            return

        # Single compact batched GPU->CPU probability gather for ONLY the kept slots!
        comb_slots = np.array(m_keep + b_keep, dtype=np.int64)
        comb_probs = self._extract_probs(logits, comb_slots)
        nm = len(m_keep)

        for k_i, ii in enumerate(m_keep):
            self.macro_ep_buf[ii].append(_PendingSIL(
                obs=self._snap_obs(obs, ii),
                act=int(actions[ii]),
                old_probs=comb_probs[k_i].copy(),
            ))

        for k_i, ii in enumerate(b_keep):
            ai = int(act_idx[ii])
            if (not self.in_target_boss[ii]) or (self.boss_fight_act[ii] != ai):
                self.boss_fight_buf[ii].clear()
                self.in_target_boss[ii] = True
                self.boss_fight_act[ii] = ai
            bbuf = self.boss_fight_buf[ii]
            if len(bbuf) >= self.max_boss_per_fight:
                bbuf.pop(0)
            bbuf.append(_PendingSIL(
                obs=self._snap_obs(obs, ii),
                act=int(actions[ii]),
                old_probs=comb_probs[nm + k_i].copy(),
            ))

    def record_after_step(
        self,
        next_obs: dict[str, np.ndarray],
        term: np.ndarray,
        trunc: np.ndarray,
        fin: list[dict],
        next_is_anchor: np.ndarray | None = None,
    ) -> None:
        """Promote winning macro & winning Act 2+ Boss combat trajectories into the fresh SIL replay buffers."""
        next_comb = next_obs["aux"][:, self.is_combat_col] != 0
        done = (np.asarray(term) != 0) | (np.asarray(trunc) != 0)
        fin_by_slot = {int(e["slot"]): e for e in fin if "slot" in e}

        # 1. Detect non-terminal Act 2+ Boss kills (combat ended while episode stayed alive -> Rewards/Act3/SecondBoss!)
        surv_boss = self.in_target_boss & (~done) & (~next_comb)
        for slot in np.flatnonzero(surv_boss):
            ii = int(slot)
            bbuf = self.boss_fight_buf[ii]
            if bbuf:
                for rec in bbuf:
                    self.boss_wins.append(_WinItem(
                        obs=rec.obs, act=rec.act, old_probs=rec.old_probs,
                        created_upd=self._upd_idx, uses=0, stream=1,
                    ))
                self._added_boss_w += len(bbuf)
                self._boss_win_fights += 1
                bbuf.clear()
            self.in_target_boss[ii] = False
            self.boss_fight_act[ii] = -1

        # 2. Handle finished episodes (Victory promotes BOTH Stream A Macro AND Stream B Final Boss combat!)
        if not done.any():
            return
        for slot in np.flatnonzero(done):
            ii = int(slot)
            is_term = bool(term[ii]) and not bool(trunc[ii])
            e = fin_by_slot.get(ii)
            won = bool(e is not None and e.get("win", False)) if is_term else False

            if won:
                # Stream A: Full Floor-1 Victory promotes all strategic macro decisions!
                if self.fresh_ok[ii] and int(e.get("start_floor", 1)) <= 1 and self.macro_ep_buf[ii]:
                    for rec in self.macro_ep_buf[ii]:
                        self.macro_wins.append(_WinItem(
                            obs=rec.obs, act=rec.act, old_probs=rec.old_probs,
                            created_upd=self._upd_idx, uses=0, stream=0,
                        ))
                    self._added_macro_w += len(self.macro_ep_buf[ii])
                    self._macro_win_eps += 1
                # Stream B: Final Boss kill promotes the winning Act 3 / Double-Boss fight!
                if self.in_target_boss[ii] and self.boss_fight_buf[ii]:
                    for rec in self.boss_fight_buf[ii]:
                        self.boss_wins.append(_WinItem(
                            obs=rec.obs, act=rec.act, old_probs=rec.old_probs,
                            created_upd=self._upd_idx, uses=0, stream=1,
                        ))
                    self._added_boss_w += len(self.boss_fight_buf[ii])
                    self._boss_win_fights += 1

            self.macro_ep_buf[ii].clear()
            self.boss_fight_buf[ii].clear()
            self.in_target_boss[ii] = False
            self.boss_fight_act[ii] = -1
            if next_is_anchor is not None:
                self.fresh_ok[ii] = not bool(next_is_anchor[ii])
            else:
                self.fresh_ok[ii] = True

    def _prune(self, buf: deque[_WinItem]) -> None:
        cutoff = self._upd_idx - self.max_age
        keep = [it for it in buf if (it.created_upd >= cutoff) and (it.uses < self.max_uses)]
        buf.clear()
        buf.extend(keep)

    def step_update(
        self,
        model: torch.nn.Module,
        opt: torch.optim.Optimizer,
        device: torch.device,
        *,
        amp: bool,
        max_grad_norm: float,
        lr_scale: float = 0.30,
        beta_kl: float = 2.0,
        batch_size: int = 1024,
        max_steps: int = 2,
        min_items: int = 128,
    ) -> dict[str, float] | None:
        """Run 1-2 bounded-KL ReST-EM Winner-SIL steps (balanced 50/50 between Macro wins & Act 2+ Boss wins)."""
        self._upd_idx += 1
        self._prune(self.macro_wins)
        self._prune(self.boss_wins)
        add_m, add_b = self._added_macro_w, self._added_boss_w
        m_eps, b_f = self._macro_win_eps, self._boss_win_fights
        self._added_macro_w = self._added_boss_w = 0
        self._macro_win_eps = self._boss_win_fights = 0

        if lr_scale <= 0.0:
            return None
        n_m, n_b = len(self.macro_wins), len(self.boss_wins)
        if (n_m + n_b) < min_items:
            return None

        # Draw balanced mix (up to batch_size * max_steps total, 50% Macro wins + 50% Act 2+ Boss wins when both available)
        cap = int(batch_size) * max(1, int(max_steps))
        if n_m > 0 and n_b > 0:
            half = cap // 2
            take_m = min(n_m, half + max(0, half - n_b))
            take_b = min(n_b, cap - take_m)
        elif n_m > 0:
            take_m, take_b = min(n_m, cap), 0
        else:
            take_m, take_b = 0, min(n_b, cap)

        m_list = list(self.macro_wins)
        b_list = list(self.boss_wins)
        sel: list[_WinItem] = []
        if take_m > 0:
            idx_m = np.random.permutation(n_m)[:take_m]
            sel.extend(m_list[int(i)] for i in idx_m)
        if take_b > 0:
            idx_b = np.random.permutation(n_b)[:take_b]
            sel.extend(b_list[int(i)] for i in idx_b)
        if len(sel) < min_items:
            return None
        np.random.shuffle(sel)

        chunks = [sel[k:k + int(batch_size)] for k in range(0, len(sel), int(batch_size)) if len(sel[k:k + int(batch_size)]) >= min_items]
        if not chunks:
            return None

        orig_lrs = [pg["lr"] for pg in opt.param_groups]
        kl_sum = alpha_sum = pwin_sum = 0.0
        pm_sum = pb_sum = 0.0
        nm_tot = nb_tot = 0
        n_tot = n_done = 0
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
                is_boss_s = torch.tensor([r.stream == 1 for r in batch], dtype=torch.bool, device=device)
                old_p = torch.from_numpy(np.stack([r.old_probs[:c_max] for r in batch], axis=0)).to(device)
                target, alpha = bounded_trust_target(old_p, act, beta_kl=beta_kl)

                opt.zero_grad(set_to_none=True)
                if amp and device.type in ("cuda", "mps"):
                    with torch.autocast(device.type, dtype=torch.bfloat16):
                        logits, _ = model(xb)
                else:
                    logits, _ = model(xb)

                logp = F.log_softmax(logits.float(), dim=-1)
                # Exact forward KL D_KL(target || pi_theta): convex in logits, zero when pi_theta == target!
                pos = target > 1e-12
                terms = torch.where(pos, target * (target.clamp_min(1e-30).log() - logp), torch.zeros_like(logp))
                loss = terms.sum(dim=-1).mean()
                if not torch.isfinite(loss):
                    opt.zero_grad(set_to_none=True)
                    continue

                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), float(max_grad_norm))
                opt.step()

                for r in batch:
                    r.uses += 1

                with torch.no_grad():
                    p_per = logp.exp().gather(1, act.unsqueeze(1)).squeeze(1)
                    kl_sum += float(loss.detach().item())
                    alpha_sum += float(alpha.mean().item())
                    pwin_sum += float(p_per.mean().item())
                    m_mask = ~is_boss_s
                    nm_c = int(m_mask.sum().item())
                    nb_c = int(is_boss_s.sum().item())
                    if nm_c > 0:
                        pm_sum += float(p_per[m_mask].sum().item())
                        nm_tot += nm_c
                    if nb_c > 0:
                        pb_sum += float(p_per[is_boss_s].sum().item())
                        nb_tot += nb_c
                n_tot += len(batch)
                n_done += 1
        finally:
            for pg, base_lr in zip(opt.param_groups, orig_lrs):
                pg["lr"] = base_lr

        if n_done == 0:
            return None
        inv = 1.0 / float(n_done)
        return {
            "n": float(n_tot),
            "buf_m": float(len(self.macro_wins)),
            "buf_b": float(len(self.boss_wins)),
            "add_m": float(add_m),
            "add_b": float(add_b),
            "m_eps": float(m_eps),
            "b_fights": float(b_f),
            "kl": kl_sum * inv,
            "alpha": alpha_sum * inv,
            "p_act": pwin_sum * inv,
            "p_macro": (pm_sum / float(nm_tot)) if nm_tot > 0 else float("nan"),
            "p_boss": (pb_sum / float(nb_tot)) if nb_tot > 0 else float("nan"),
        }
