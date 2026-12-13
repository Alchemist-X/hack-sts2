"""Online Determinized Combat Expert Iteration (EI) for Fool RL v5.4.

Zero-leak, paired determinized fight search run directly in VecEnv's scratch suffix:
  - Harvests up to `B` live high-leverage Combat decisions per rollout (Boss > Elite > Act 2+ Combat)
    where the policy has >= 3 legal candidates and top-1 probability < `max_top1_prob`.
  - Restores roots into scratch slots, immediately releases snapshot pool entries (zero leak),
    creates `R` independent `determinized=True` clones per root (re-shuffling draw pile & RNG
    from strictly public state), then exact-branches (`determinized=False`) across the top `K`
    candidate actions so all `K` candidates face the EXACT SAME paired determinizations.
  - Rolls out every branch greedily with the current network to combat end (max 80 steps),
    computes paired advantage over the network's own greedy choice (col 0) shrunk by `shrink * SE`,
    and ONLY pushes statistically verified strictly-better moves into a fresh FIFO `EIBuffer`
    using a bounded mixing target `(1 - alpha) * prior + alpha * onehot(best_cand)`.
  - Distilled into pure NN policy weights during PPO epochs -> ZERO search at eval time!
"""

from __future__ import annotations

import math
import time
import numpy as np
import torch

from .pack import MAX_CANDS, ObsPacker
from .eval_fool import PACK_KEYS


FLOAT_PACK_KEYS = {"global_f", "hand_f", "enemy_f", "relic_f", "power_f", "potion_f", "cand_f"}
CAND_PACK_KEYS = {"cand_ids", "cand_ptrs", "cand_f", "cand_mask"}


def _pad_k(arr: np.ndarray, max_k: int) -> np.ndarray:
    cur_k = arr.shape[1]
    if cur_k == max_k:
        return arr
    pad_w = [(0, 0)] * arr.ndim
    pad_w[1] = (0, max_k - cur_k)
    cval = -1 if arr.dtype == np.int8 else 0
    return np.pad(arr, pad_w, mode="constant", constant_values=cval)


def required_scratch_slots(max_states: int, k: int, r: int) -> int:
    """Total scratch slots needed in VecEnv suffix: roots(B) + det(B*R) + branches(B*R*K)."""
    if max_states <= 0:
        return 0
    return int(max_states) * (1 + int(r) + int(r) * int(k))


class EIBuffer:
    """Fresh FIFO ring buffer storing verified Expert-Iteration soft policy targets."""

    def __init__(self, capacity: int = 2048, max_cands: int = MAX_CANDS):
        self.capacity = int(capacity)
        self.max_cands = int(max_cands)
        self.size = 0
        self.ptr = 0
        self._allocated = False
        self.data: dict[str, np.ndarray] = {}
        self.target_probs = np.zeros((self.capacity, self.max_cands), dtype=np.float32)
        self.weights = np.ones(self.capacity, dtype=np.float32)

    def _ensure_alloc(self, sample_packed: dict[str, np.ndarray]) -> None:
        if self._allocated:
            return
        for k in PACK_KEYS:
            arr = sample_packed[k]
            shape = list(arr.shape)
            shape[0] = self.capacity
            if k in CAND_PACK_KEYS:
                shape[1] = self.max_cands
            dtype = np.float16 if k in FLOAT_PACK_KEYS else arr.dtype
            self.data[k] = np.zeros(tuple(shape), dtype=dtype)
        self._allocated = True

    def add_one(self, packed_1: dict[str, np.ndarray], target_prob: np.ndarray, weight: float = 1.0) -> None:
        self._ensure_alloc(packed_1)
        idx = self.ptr
        for k in PACK_KEYS:
            v = packed_1[k]
            if k in CAND_PACK_KEYS:
                v = _pad_k(v, self.max_cands)
            self.data[k][idx] = v[0].astype(np.float16) if k in FLOAT_PACK_KEYS else v[0]
        tp = np.zeros(self.max_cands, dtype=np.float32)
        n_c = min(self.max_cands, int(target_prob.shape[0]))
        tp[:n_c] = target_prob[:n_c]
        self.target_probs[idx] = tp
        self.weights[idx] = float(weight)
        self.ptr = (self.ptr + 1) % self.capacity
        self.size = min(self.capacity, self.size + 1)

    def sample(
        self,
        batch_size: int,
        rng: np.random.Generator,
        device: torch.device,
    ) -> tuple[list[torch.Tensor], torch.Tensor, torch.Tensor]:
        idx = rng.integers(0, self.size, size=batch_size)
        cm = self.data["cand_mask"][idx]
        k_raw = int(cm.sum(axis=1).max()) if batch_size > 0 else 16
        k_mb = 16 if k_raw <= 16 else (32 if k_raw <= 32 else (48 if k_raw <= 48 else self.max_cands))
        nb = (device.type == "cuda")
        t_in: list[torch.Tensor] = []
        for k in PACK_KEYS:
            arr = self.data[k][idx]
            if k in CAND_PACK_KEYS and arr.shape[1] > k_mb:
                arr = arr[:, :k_mb]
            if k in FLOAT_PACK_KEYS:
                arr = arr.astype(np.float32)
            t_in.append(torch.from_numpy(np.ascontiguousarray(arr)).to(device, non_blocking=nb))
        tp = torch.from_numpy(np.ascontiguousarray(self.target_probs[idx, :k_mb])).to(device, non_blocking=nb)
        w = torch.from_numpy(np.ascontiguousarray(self.weights[idx])).to(device, non_blocking=nb)
        return t_in, tp, w


class CombatExpertIterator:
    """Zero-leak paired determinized combat search distiller inside VecEnv's scratch suffix."""

    def __init__(
        self,
        vec_env,
        packer: ObsPacker,
        ei_start: int,
        *,
        max_states: int = 8,
        k: int = 4,
        r: int = 4,
        max_roll_steps: int = 80,
        ei_mix: float = 0.55,
        ei_shrink: float = 0.50,
        max_top1_prob: float = 0.985,
        seed: int = 2026,
    ):
        self.vec = vec_env
        self.packer = packer
        self.ei_start = int(ei_start)
        self.max_states = int(max_states)
        self.K = int(k)
        self.R = int(r)
        self.max_roll_steps = int(max_roll_steps)
        self.ei_mix = float(ei_mix)
        self.ei_shrink = float(ei_shrink)
        self.max_top1_prob = float(max_top1_prob)
        self.total_slots = int(vec_env.num_envs)
        self._le = vec_env.schema.cols("last_episode")
        self._rng = np.random.default_rng(seed)
        self._det_counter = 0

        # Slot partitions inside VecEnv's scratch suffix
        B, R, K = self.max_states, self.R, self.K
        self.root_slots = np.arange(ei_start, ei_start + B, dtype=np.int32)
        self.det_slots = np.arange(ei_start + B, ei_start + B + B * R, dtype=np.int32)
        self.roll_slots = np.arange(ei_start + B + B * R, ei_start + B + B * R + B * R * K, dtype=np.int32)
        assert int(self.roll_slots[-1]) < self.total_slots, "VecEnv scratch suffix too small for CombatExpertIterator!"

        # Harvested roots pending for the current rollout
        self._pending: list[dict] = []
        self._step_acts = np.zeros(self.total_slots, dtype=np.int32)
        self._step_mask = np.zeros(self.total_slots, dtype=bool)

    def clear_pending(self) -> None:
        if self._pending:
            eids = [item["eid"] for item in self._pending]
            self._pending.clear()
            try:
                self.vec.pool.release(eids)
            except Exception:
                pass

    def maybe_harvest(
        self,
        raw_obs: dict[str, np.ndarray],
        packed: dict[str, np.ndarray],
        probs_np: np.ndarray,
        slot_is_replay: np.ndarray,
        max_new: int = 2,
    ) -> int:
        """Harvest up to `max_new` high-leverage Combat snapshots from main slots (0..N-1)."""
        rem = self.max_states - len(self._pending)
        if rem <= 0 or max_new <= 0:
            return 0
        want = min(rem, max_new)
        gi = raw_obs["global_i"]
        cn = raw_obs["cand_n"]
        # Strictly main-combat card/potion/endturn decisions with >= 3 legal options (dk == 1, is_combat == 1)
        is_c = (gi[:, 56] == 1) & (gi[:, 57] != 0) & (cn >= 3) & (~slot_is_replay)
        if not is_c.any():
            return 0
        # Priority score (v5.4.3): Act 2/3 & Boss focus + Blindspot harvest (Power in hand, Shoot fizzle, DiscardPotion!)
        gf = packed["global_f"]
        cf = packed["cand_f"]
        cids = packed["cand_ids"]
        cm = packed["cand_mask"]
        cand_slots = np.flatnonzero(is_c)
        top1_idx = probs_np[cand_slots].argmax(axis=1)
        top1_p = probs_np[cand_slots, top1_idx]
        g0_kind = cids[cand_slots, top1_idx, 0]
        g0_fizzle = (g0_kind == 0) & (cf[cand_slots, top1_idx, 27] > 0.5)
        g0_disc_pot = (g0_kind == 3)
        # Playable Power card in hand that policy is NOT already confident about playing (< 0.70 prob)!
        is_pwr_cand = (cids[cand_slots, :, 0] == 0) & (cf[cand_slots, :, 9] > 0.5) & cm[cand_slots]
        pwr_prob = np.where(is_pwr_cand, probs_np[cand_slots], 0.0).max(axis=1)
        has_ignored_pwr = is_pwr_cand.any(axis=1) & (pwr_prob < 0.70)
        is_blindspot = g0_fizzle | g0_disc_pot | has_ignored_pwr

        keep = (top1_p < self.max_top1_prob) | is_blindspot
        if not keep.any():
            return 0
        cand_slots = cand_slots[keep]
        top1_p = top1_p[keep]
        g0_fizzle = g0_fizzle[keep]
        g0_disc_pot = g0_disc_pot[keep]
        has_ignored_pwr = has_ignored_pwr[keep]

        is_boss = gf[cand_slots, 11] > 0.5
        is_elite = gf[cand_slots, 10] > 0.5
        act_idx = gi[cand_slots, 3].astype(np.float32)
        base_prio = np.where(
            is_boss & (act_idx >= 1.0), 5.5,
            np.where(
                is_elite & (act_idx >= 2.0), 4.6,
                np.where(
                    act_idx >= 2.0, 3.8,
                    np.where(
                        is_elite & (act_idx >= 1.0), 3.2,
                        np.where(
                            is_boss, 2.8,
                            np.where(act_idx >= 1.0, 2.4, np.where(is_elite, 1.5, 0.2)),
                        ),
                    ),
                ),
            ),
        )
        blind_bonus = np.where(g0_fizzle | g0_disc_pot, 2.5, 0.0) + np.where(has_ignored_pwr, 2.2, 0.0)
        prio = base_prio + blind_bonus + (1.0 - top1_p) + self._rng.uniform(0.0, 0.25, size=cand_slots.size)
        order = np.argsort(-prio)[:want]
        taken = 0
        for oi in order:
            si = int(cand_slots[oi])
            c_n = int(cn[si])
            p_row = probs_np[si, :c_n].astype(np.float32)
            p_sum = float(p_row.sum())
            if p_sum <= 1e-6:
                continue
            p_row = p_row / p_sum
            k_eff = min(self.K, c_n)
            # Blindspot-aware Top-K: col 0 is ALWAYS greedy argmax; deprioritize DiscardPotion;
            # inject 1 high-leverage blindspot candidate (Power / UsePotion / non-fizzle PlayCard) when outside top-(K-1)!
            g0 = int(np.argmax(p_row))
            ck_row = cids[si, :c_n, 0]
            cf_row = cf[si, :c_n]
            rank_score = p_row.copy()
            rank_score[g0] = 2.0  # force col 0 = greedy argmax
            rank_score[ck_row == 3] -= 1.0  # never waste a search slot on DiscardPotion unless no other option
            sorted_idx = np.argsort(-rank_score, kind="stable")
            top_k = sorted_idx[:k_eff].astype(np.int32)
            if k_eff >= 4 and c_n >= k_eff:
                in_pre = set(int(x) for x in top_k[: k_eff - 1])
                blind_cand = -1
                # Priority 1: playable Power card not in top-(K-1)
                pwr_cands = [j for j in range(c_n) if j not in in_pre and int(ck_row[j]) == 0 and float(cf_row[j, 9]) > 0.5]
                if pwr_cands:
                    blind_cand = max(pwr_cands, key=lambda j: float(p_row[j]))
                else:
                    # Priority 2: UsePotion on Boss / Elite / HP < 65% not in top-(K-1)
                    hp_frac_s = float(gf[si, 17])
                    if bool(is_boss[oi]) or bool(is_elite[oi]) or hp_frac_s < 0.65:
                        pot_cands = [j for j in range(c_n) if j not in in_pre and int(ck_row[j]) == 2]
                        if pot_cands:
                            blind_cand = max(pot_cands, key=lambda j: float(p_row[j]))
                if blind_cand < 0 and (bool(g0_fizzle[oi]) or bool(g0_disc_pot[oi])):
                    # Priority 3: non-fizzle PlayCard if greedy argmax is a Shoot fizzle or DiscardPotion
                    ok_cands = [j for j in range(c_n) if j not in in_pre and int(ck_row[j]) == 0 and float(cf_row[j, 27]) < 0.5]
                    if ok_cands:
                        blind_cand = max(ok_cands, key=lambda j: float(p_row[j]))
                if blind_cand >= 0:
                    top_k[k_eff - 1] = blind_cand

            eid = int(self.vec.snapshot(si))
            p_one = {k: packed[k][si : si + 1].copy() for k in PACK_KEYS}
            self._pending.append({
                "eid": eid,
                "packed": p_one,
                "prior": p_row,
                "top_k": top_k,
                "k_eff": k_eff,
                "cand_n": c_n,
                "is_boss": bool(is_boss[oi]),
            })
            taken += 1
        return taken

    @torch.inference_mode()
    def run_search_and_fill(
        self,
        fn_rollout,
        device: torch.device,
        amp_dtype: torch.dtype | None,
        use_amp: bool,
        ei_buf: EIBuffer,
    ) -> dict[str, float]:
        """Run batched paired determinized combat rollouts on harvested roots and push verified overrides."""
        m = len(self._pending)
        if m == 0:
            return {"searched": 0, "accepted": 0, "mean_gain": 0.0, "time_s": 0.0}

        t0 = time.perf_counter()
        items = self._pending
        self._pending = []
        R, K = self.R, self.K

        # 1. Restore all m roots into scratch root_slots, then immediately release snapshot pool entries!
        eids = [it["eid"] for it in items]
        r_slots = self.root_slots[:m]
        self.vec.restore_many(r_slots, eids)
        self.vec.pool.release(eids)

        # 2. Determinize each root into R independent public-view copies (100% zero-leak!)
        det_srcs = np.repeat(r_slots, R)
        det_dsts = self.det_slots[: m * R]
        self._det_counter += 1
        det_seed = int((self._det_counter * 0x9E3779B97F4A7C15) & 0xFFFF_FFFF_FFFF_FFFF)
        self.vec.branch(det_srcs, det_dsts, determinized=True, seed=det_seed)

        # 3. Exact-branch each determinized state K times (all K actions share identical hidden draw/RNG!)
        roll_srcs = np.repeat(det_dsts, K)
        n_roll = m * R * K
        roll_dsts = self.roll_slots[:n_roll]
        obs_full = self.vec.branch(roll_srcs, roll_dsts, determinized=False, seed=0)

        # Record initial enemy effective HP & potion counts per rollout (for tie-break & non-boss potion conservation)
        en_init = obs_full["enemies"][roll_dsts]
        init_ehp = np.where(en_init[:, :, 0] > 0, en_init[:, :, 3] + en_init[:, :, 5], 0).sum(axis=1).astype(np.float32)
        init_ehp = np.maximum(init_ehp, 1.0)
        init_pots = (obs_full["potions"][roll_dsts, :4, 0] > 0).sum(axis=1).astype(np.float64)
        is_boss_roll = np.repeat(np.array([bool(it.get("is_boss", False)) for it in items], dtype=bool), R * K)

        # Build first-step actions & valid branch mask [m, R, K]
        valid_branch = np.zeros((m, R, K), dtype=bool)
        first_acts = np.zeros(n_roll, dtype=np.int32)
        for bi, it in enumerate(items):
            k_eff = it["k_eff"]
            top_k = it["top_k"]
            valid_branch[bi, :, :k_eff] = True
            for ri in range(R):
                base = (bi * R + ri) * K
                for ki in range(k_eff):
                    first_acts[base + ki] = int(top_k[ki])

        active = valid_branch.reshape(n_roll).copy()
        leaf = np.zeros(n_roll, dtype=np.float64)
        finished = np.zeros(n_roll, dtype=bool)

        def _score_step(obs_f, term_f, trunc_f, le_f, step_slots_mask: np.ndarray) -> None:
            idx_local = np.flatnonzero(step_slots_mask)
            if idx_local.size == 0:
                return
            slots_g = roll_dsts[idx_local]
            t_b = term_f[slots_g].astype(bool)
            tr_b = trunc_f[slots_g].astype(bool)
            done_b = t_b | tr_b
            gi_s = obs_f["global_i"][slots_g]
            in_comb = gi_s[:, 57] != 0

            # Case A: Episode terminated / truncated during this combat
            if done_b.any():
                d_loc = idx_local[done_b]
                d_g = roll_dsts[d_loc]
                won_run = (le_f[d_g, self._le["win"]] != 0)
                f_hp = np.maximum(le_f[d_g, self._le["final_hp"]].astype(np.float64), 0.0)
                f_mhp = np.maximum(le_f[d_g, self._le["final_max_hp"]].astype(np.float64), 1.0)
                leaf[d_loc] = np.where(won_run, 1.0 + 0.35 * np.clip(f_hp / f_mhp, 0.0, 1.0), 0.0)
                active[d_loc] = False
                finished[d_loc] = True

            # Case B: Still alive and exited combat -> COMBAT WON!
            won_comb = (~done_b) & (~in_comb)
            if won_comb.any():
                w_loc = idx_local[won_comb]
                w_g = roll_dsts[w_loc]
                hp_w = np.maximum(obs_f["global_i"][w_g, 9].astype(np.float64), 0.0)
                mhp_w = np.maximum(obs_f["global_i"][w_g, 10].astype(np.float64), 1.0)
                pots_now = (obs_f["potions"][w_g, :4, 0] > 0).sum(axis=1).astype(np.float64)
                pots_spent = np.maximum(0.0, init_pots[w_loc] - pots_now)
                pot_pen = np.where(is_boss_roll[w_loc], 0.0, 0.05 * pots_spent)
                leaf[w_loc] = 1.0 + 0.35 * np.clip(hp_w / mhp_w, 0.0, 1.0) - pot_pen
                active[w_loc] = False
                finished[w_loc] = True

        # Step 0: apply the K candidate actions on active branches
        self._step_mask.fill(False)
        act_local = np.flatnonzero(active)
        act_global = roll_dsts[act_local]
        self._step_mask[act_global] = True
        self._step_acts[act_global] = first_acts[act_local]
        obs_full, _, term_f, trunc_f, _, info_f = self.vec.step_masked(self._step_acts, self._step_mask)
        _score_step(obs_full, term_f, trunc_f, info_f["last_episode"], active.copy())

        # Greedy rollouts until all branches finish combat or hit max_roll_steps
        nb = (device.type == "cuda")
        for _ in range(self.max_roll_steps):
            if not active.any():
                break
            act_local = np.flatnonzero(active)
            act_global = roll_dsts[act_local]
            sub_obs = {k: v[act_global] for k, v in obs_full.items()}
            p_sub = self.packer.pack(sub_obs, compact_k=True, bucket_k=True)
            t_in = [torch.from_numpy(p_sub[k]).to(device, non_blocking=nb) for k in PACK_KEYS]
            with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                logits, _ = fn_rollout(*t_in)
            greedy_acts = logits.argmax(dim=-1).cpu().numpy().astype(np.int32)

            self._step_mask.fill(False)
            self._step_mask[act_global] = True
            self._step_acts[act_global] = greedy_acts
            obs_full, _, term_f, trunc_f, _, info_f = self.vec.step_masked(self._step_acts, self._step_mask)
            _score_step(obs_full, term_f, trunc_f, info_f["last_episode"], active.copy())

        # Partial progress fallback for any capped marathon combat
        if active.any():
            rem_loc = np.flatnonzero(active)
            rem_g = roll_dsts[rem_loc]
            en_rem = obs_full["enemies"][rem_g]
            rem_ehp = np.where(en_rem[:, :, 0] > 0, en_rem[:, :, 3] + en_rem[:, :, 5], 0).sum(axis=1).astype(np.float64)
            dmg_frac = np.clip(1.0 - rem_ehp / init_ehp[rem_loc], 0.0, 1.0)
            leaf[rem_loc] = 0.25 * dmg_frac

        # 4. Paired advantage analysis per root -> push verified overrides to EIBuffer!
        leaves_3d = leaf.reshape(m, R, K)
        accepted = 0
        gains: list[float] = []
        for bi, it in enumerate(items):
            k_eff = it["k_eff"]
            if k_eff < 2:
                continue
            y = leaves_3d[bi, :, :k_eff]  # [R, k_eff]
            paired = y - y[:, :1]        # advantage over col 0 (policy's own greedy choice)
            delta = paired.mean(axis=0)
            se = paired.std(axis=0, ddof=1) / math.sqrt(R) if R > 1 else np.zeros_like(delta)
            shrunk = delta - self.ei_shrink * np.maximum(se, 0.008)
            shrunk[0] = -1e9  # never override with own choice
            best_j = int(np.argmax(shrunk))
            sig = float(shrunk[best_j])
            if sig > 0.010:
                best_cand = int(it["top_k"][best_j])
                alpha = self.ei_mix * min(1.0, sig / 0.08)
                prior = it["prior"].astype(np.float64)
                target = (1.0 - alpha) * prior
                target[best_cand] += alpha
                target = target / max(1e-8, float(target.sum()))
                weight = min(2.0, 0.5 + sig / 0.08)
                ei_buf.add_one(it["packed"], target.astype(np.float32), weight=weight)
                accepted += 1
                gains.append(float(delta[best_j]))

        return {
            "searched": m,
            "accepted": accepted,
            "mean_gain": float(np.mean(gains)) if gains else 0.0,
            "time_s": time.perf_counter() - t0,
        }
