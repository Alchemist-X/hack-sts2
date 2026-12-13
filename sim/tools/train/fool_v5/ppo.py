"""Fool RL v5 PPO Trainer: Balatro v4.3 RL Stack Rebuilt for STS2 Fool.

Implements the complete high-performance RL v5 engine:
  - Decoupled Dual-Critic (value_head Huber + win_prob_head unbiased complete-episode outcome_buf BCE)
  - Separate Actor & Critic fused AdamW optimizers + Critic warmup + wall-clock cosine LR
  - Same-Seed Group RLOO / GRPO (G=8, Empirical-Bayes shrunk LOO on win + progress + return)
  - Pivotal-Seed ReST / Self-Imitation Learning (Act 2-3 1.8x boost, trust-region gate p in [0.005, 0.78],
    full-batch normalization, early Act 2+ Boss bootstrap fallback when WR < 5%)
  - 5-Phase Closed-Loop Entropy Control (Combat / Rewards / Map / Shop+Rest / Event+Prompt)
    with negative restoring pull and late-round target annealing
  - Unbiased Rare-Action IS Exploration (Smith when HP >= 65%, Elite when HP >= 60%)
  - Dense Actor Aux Heads (Act Boss Clear BCE, Remaining Progress, Final Floor)
  - Zero-Sync PPO Loop + AMP (bf16 on sm>=8.0, fp16+GradScaler on sm<8.0) + torch.compile
  - Polyak EMA (ema.pt) + Compact Weights-Only Best Copy (best_w.pt) + Periodic Fast Greedy Eval
"""

from __future__ import annotations

import argparse
from collections import OrderedDict, deque
import copy
import json
import math
import os
import time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from .pack import MAX_CANDS, NUM_ENT_PHASES, ObsPacker
from .env_wrapper import FoolGroupVecEnv, RewardConfig
from .net import FoolNetV5, FoolNetConfig, load_weights_compat
from .combat_ei import CombatExpertIterator, EIBuffer, required_scratch_slots
from .eval_fool import (
    PACK_KEYS,
    evaluate_policy,
    format_eval_line,
    load_seedset_games,
    make_disjoint_val_games,
)


FLOAT_PACK_KEYS = {"global_f", "hand_f", "enemy_f", "relic_f", "power_f", "potion_f", "cand_f"}
CAND_PACK_KEYS = {"cand_ids", "cand_ptrs", "cand_f", "cand_mask"}


def _pad_cand_to_max(arr: np.ndarray, max_k: int) -> np.ndarray:
    """Pad candidate axis (axis=1) to max_k if narrower."""
    cur_k = arr.shape[1]
    if cur_k == max_k:
        return arr
    pad_w = [(0, 0)] * arr.ndim
    pad_w[1] = (0, max_k - cur_k)
    cval = -1 if arr.dtype == np.int8 else 0
    return np.pad(arr, pad_w, mode="constant", constant_values=cval)


def compute_gae(
    rewards: np.ndarray,
    values: np.ndarray,
    dones: np.ndarray,
    next_value: np.ndarray,
    gamma: float,
    gae_lambda: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Standard GAE over [T, N] arrays."""
    T, N = rewards.shape
    adv = np.zeros((T, N), dtype=np.float32)
    last_gae = np.zeros(N, dtype=np.float32)
    for t in range(T - 1, -1, -1):
        non_term = 1.0 - dones[t].astype(np.float32)
        next_v = next_value if t == T - 1 else values[t + 1]
        delta = rewards[t] + gamma * next_v * non_term - values[t]
        last_gae = delta + gamma * gae_lambda * non_term * last_gae
        adv[t] = last_gae
    ret = adv + values
    return adv, ret


class CompactRingBuffer:
    """Memory-efficient fp16 ring buffer for complete-episode SIL and unbiased Dual-Critic outcome_buf."""

    def __init__(self, capacity: int, max_cands: int = MAX_CANDS, uniform_weights: bool = False):
        self.capacity = int(capacity)
        self.max_cands = int(max_cands)
        self.uniform_weights = bool(uniform_weights)
        self.size = 0
        self.ptr = 0
        self._allocated = False
        self.data: dict[str, np.ndarray] = {}
        self.actions = np.zeros(self.capacity, dtype=np.int64)
        self.targets = np.zeros(self.capacity, dtype=np.float32)
        self.weights = np.ones(self.capacity, dtype=np.float32)
        self._cdf: np.ndarray | None = None
        self._cdf_dirty = True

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

    def add_batch(
        self,
        packed_ep: dict[str, np.ndarray],
        actions: np.ndarray,
        targets: np.ndarray,
        weights: np.ndarray,
    ) -> None:
        m = int(actions.shape[0])
        if m <= 0:
            return
        self._ensure_alloc(packed_ep)
        if m >= self.capacity:
            # Keep last capacity frames
            sl = slice(m - self.capacity, m)
            packed_ep = {k: v[sl] for k, v in packed_ep.items()}
            actions = actions[sl]
            targets = targets[sl]
            weights = weights[sl]
            m = self.capacity

        end = self.ptr + m
        if end <= self.capacity:
            dst_sl = slice(self.ptr, end)
            for k in PACK_KEYS:
                v = packed_ep[k]
                if k in CAND_PACK_KEYS:
                    v = _pad_cand_to_max(v, self.max_cands)
                self.data[k][dst_sl] = v.astype(np.float16) if k in FLOAT_PACK_KEYS else v
            self.actions[dst_sl] = actions
            self.targets[dst_sl] = targets
            self.weights[dst_sl] = weights
        else:
            first = self.capacity - self.ptr
            second = m - first
            for k in PACK_KEYS:
                v = packed_ep[k]
                if k in CAND_PACK_KEYS:
                    v = _pad_cand_to_max(v, self.max_cands)
                if k in FLOAT_PACK_KEYS:
                    v = v.astype(np.float16)
                self.data[k][self.ptr :] = v[:first]
                self.data[k][:second] = v[first:]
            self.actions[self.ptr :] = actions[:first]
            self.actions[:second] = actions[first:]
            self.targets[self.ptr :] = targets[:first]
            self.targets[:second] = targets[first:]
            self.weights[self.ptr :] = weights[:first]
            self.weights[:second] = weights[first:]

        self.ptr = (self.ptr + m) % self.capacity
        self.size = min(self.capacity, self.size + m)
        self._cdf_dirty = True

    def sample(self, batch_size: int, rng: np.random.Generator, device: torch.device) -> tuple[list[torch.Tensor], torch.Tensor, torch.Tensor]:
        n = self.size
        if self.uniform_weights:
            idx = rng.integers(0, n, size=batch_size)
        else:
            if self._cdf_dirty or self._cdf is None:
                w = np.maximum(self.weights[:n].astype(np.float64), 1e-6)
                c = np.cumsum(w)
                c /= c[-1]
                self._cdf = c
                self._cdf_dirty = False
            u = rng.random(batch_size)
            idx = np.searchsorted(self._cdf, u, side="right")
            idx = np.minimum(idx, n - 1)

        cm_s = self.data["cand_mask"][idx]
        k_raw = int(cm_s.sum(axis=1).max())
        k_mb = 16 if k_raw <= 16 else (32 if k_raw <= 32 else (48 if k_raw <= 48 else self.max_cands))

        nb = (device.type == "cuda")
        t_obs: list[torch.Tensor] = []
        for k in PACK_KEYS:
            arr = self.data[k][idx]
            if k in CAND_PACK_KEYS and arr.shape[1] > k_mb:
                arr = arr[:, :k_mb]
            if k in FLOAT_PACK_KEYS:
                arr = arr.astype(np.float32)
            t_obs.append(torch.from_numpy(arr).to(device, non_blocking=nb))
        t_act = torch.from_numpy(self.actions[idx]).to(device, non_blocking=nb)
        t_tgt = torch.from_numpy(self.targets[idx]).to(device, non_blocking=nb)
        return t_obs, t_act, t_tgt


class StratRLOOBuffer:
    """Fresh FIFO buffer for Full-Horizon Strategic Same-Seed RLOO (v5.5).

    Stores ONLY non-combat strategic decisions (CardReward, Rewards, Shop, RestSite, Map,
    Treasure, Event, Prompt) from completed Floor-1 episodes along with their exact rollout
    `old_lp`, `is_w`, and full-run undiscounted same-seed G=8 RLOO advantage `a_rloo`.
    Fixes the 128-step horizon truncation & 10:1 combat step dilution so Act 1/2 deckbuilding
    receives direct counterfactual credit from Act 3 Boss damage & Victory!
    """

    def __init__(self, capacity: int = 8192, max_cands: int = MAX_CANDS):
        self.capacity = int(capacity)
        self.max_cands = int(max_cands)
        self.size = 0
        self.ptr = 0
        self._allocated = False
        self.data: dict[str, np.ndarray] = {}
        self.actions = np.zeros(self.capacity, dtype=np.int64)
        self.old_lp = np.zeros(self.capacity, dtype=np.float32)
        self.is_w = np.ones(self.capacity, dtype=np.float32)
        self.adv = np.zeros(self.capacity, dtype=np.float32)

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

    def add_batch(
        self,
        packed_s: dict[str, np.ndarray],
        actions: np.ndarray,
        old_lp: np.ndarray,
        is_w: np.ndarray,
        adv: np.ndarray,
    ) -> None:
        m = int(actions.shape[0])
        if m <= 0:
            return
        self._ensure_alloc(packed_s)
        if m >= self.capacity:
            sl = slice(m - self.capacity, m)
            packed_s = {k: v[sl] for k, v in packed_s.items()}
            actions, old_lp, is_w, adv = actions[sl], old_lp[sl], is_w[sl], adv[sl]
            m = self.capacity
        end = self.ptr + m
        if end <= self.capacity:
            sl = slice(self.ptr, end)
            for k in PACK_KEYS:
                v = _pad_cand_to_max(packed_s[k], self.max_cands) if k in CAND_PACK_KEYS else packed_s[k]
                self.data[k][sl] = v.astype(np.float16) if k in FLOAT_PACK_KEYS else v
            self.actions[sl] = actions
            self.old_lp[sl] = old_lp
            self.is_w[sl] = is_w
            self.adv[sl] = adv
        else:
            first = self.capacity - self.ptr
            second = m - first
            for k in PACK_KEYS:
                v = _pad_cand_to_max(packed_s[k], self.max_cands) if k in CAND_PACK_KEYS else packed_s[k]
                if k in FLOAT_PACK_KEYS:
                    v = v.astype(np.float16)
                self.data[k][self.ptr :] = v[:first]
                self.data[k][:second] = v[first:]
            self.actions[self.ptr :] = actions[:first]
            self.actions[:second] = actions[first:]
            self.old_lp[self.ptr :] = old_lp[:first]
            self.old_lp[:second] = old_lp[first:]
            self.is_w[self.ptr :] = is_w[:first]
            self.is_w[:second] = is_w[first:]
            self.adv[self.ptr :] = adv[:first]
            self.adv[:second] = adv[first:]
        self.ptr = (self.ptr + m) % self.capacity
        self.size = min(self.capacity, self.size + m)

    def sample(
        self, batch_size: int, rng: np.random.Generator, device: torch.device
    ) -> tuple[list[torch.Tensor], torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        idx = rng.integers(0, self.size, size=batch_size)
        cm_s = self.data["cand_mask"][idx]
        k_raw = int(cm_s.sum(axis=1).max())
        k_mb = 16 if k_raw <= 16 else (32 if k_raw <= 32 else (48 if k_raw <= 48 else self.max_cands))
        nb = (device.type == "cuda")
        t_obs: list[torch.Tensor] = []
        for k in PACK_KEYS:
            arr = self.data[k][idx]
            if k in CAND_PACK_KEYS and arr.shape[1] > k_mb:
                arr = arr[:, :k_mb]
            if k in FLOAT_PACK_KEYS:
                arr = arr.astype(np.float32)
            t_obs.append(torch.from_numpy(np.ascontiguousarray(arr)).to(device, non_blocking=nb))
        t_act = torch.from_numpy(np.ascontiguousarray(self.actions[idx])).to(device, non_blocking=nb)
        t_lp = torch.from_numpy(np.ascontiguousarray(self.old_lp[idx])).to(device, non_blocking=nb)
        t_iw = torch.from_numpy(np.ascontiguousarray(self.is_w[idx])).to(device, non_blocking=nb)
        t_adv = torch.from_numpy(np.ascontiguousarray(self.adv[idx])).to(device, non_blocking=nb)
        return t_obs, t_act, t_lp, t_iw, t_adv


def save_weights_only(ckpt_path: str, out_path: str) -> None:
    """Write a compact weights+cfg+meta checkpoint (no optimizer states) for fast upload/resume."""
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    slim = {
        "model": ck["model"],
        "cfg": ck["cfg"],
        "meta": ck.get("meta", {}),
    }
    tmp = out_path + ".tmp"
    torch.save(slim, tmp)
    os.replace(tmp, out_path)


def save_checkpoint(
    path: str,
    model: FoolNetV5,
    actor_opt: torch.optim.Optimizer | None,
    critic_opt: torch.optim.Optimizer | None,
    meta: dict,
    *,
    weights_only: bool = False,
) -> None:
    payload = {
        "model": {k: v.detach().cpu() for k, v in model.state_dict().items()},
        "cfg": model.cfg.to_dict(),
        "meta": meta,
    }
    if not weights_only and actor_opt is not None and critic_opt is not None:
        payload["actor_opt"] = actor_opt.state_dict()
        payload["critic_opt"] = critic_opt.state_dict()
    tmp = path + ".tmp"
    torch.save(payload, tmp)
    os.replace(tmp, path)


def _concat_slot_chunks(chunks: list[tuple[dict[str, np.ndarray], np.ndarray]], max_frames: int) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Concatenate per-rollout chunks for a single episode, keeping up to max_frames (tail-preserved if > cap)."""
    if len(chunks) == 1:
        p, a = chunks[0]
        if a.shape[0] > max_frames:
            sl = slice(a.shape[0] - max_frames, a.shape[0])
            return {k: v[sl] for k, v in p.items()}, a[sl]
        return p, a
    total = sum(a.shape[0] for _, a in chunks)
    p_out = {k: np.concatenate([c[0][k] for c in chunks], axis=0) for k in PACK_KEYS}
    a_out = np.concatenate([c[1] for c in chunks], axis=0)
    if total > max_frames:
        sl = slice(total - max_frames, total)
        p_out = {k: v[sl] for k, v in p_out.items()}
        a_out = a_out[sl]
    return p_out, a_out


def train(args: argparse.Namespace) -> dict:
    os.makedirs(args.save_dir, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu"))
    if device.type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        cc = torch.cuda.get_device_capability(device)
        use_amp = not args.no_amp
        amp_dtype = torch.bfloat16 if cc[0] >= 8 else torch.float16
        use_scaler = use_amp and (amp_dtype == torch.float16)
    elif device.type == "mps":
        use_amp = not args.no_amp
        amp_dtype = torch.bfloat16
        use_scaler = False
    else:
        use_amp = False
        amp_dtype = torch.float32
        use_scaler = False

    ei_scratch = required_scratch_slots(args.ei_states, args.ei_k, args.ei_r) if args.ei_states > 0 else 0
    print(
        f"[FOOL-V5] device={device} amp={use_amp}({amp_dtype}) compile={args.compile and device.type=='cuda'} "
        f"asc=A{args.ascension} replay={args.replay_ascension}({args.replay_frac:.2f}) frontier={args.frontier_frac:.2f} "
        f"ei={args.ei_states}x{args.ei_k}x{args.ei_r}(c={args.ei_coef:.2f}) "
        f"envs={args.num_envs}(G={args.group_size}) T={args.rollout_len} mb={args.minibatch_size} ep={args.ppo_epochs}"
    )

    rc = RewardConfig(
        win_reward=args.win_reward,
        act1_boss_bonus=args.act1_boss_bonus,
        act2_boss_bonus=args.act2_boss_bonus,
        act3_boss1_bonus=args.act3_boss1_bonus,
        act3_boss_dmg_bonus=args.act3_boss_dmg_bonus,
        floor_reward=args.floor_reward,
        elite_bonus=args.elite_bonus,
        shoot_fizzle_penalty=args.shoot_fizzle_penalty,
        reward_scale=args.reward_scale,
    )
    env = FoolGroupVecEnv(
        args.num_envs,
        group_size=args.group_size,
        ascension=args.ascension,
        replay_ascension=args.replay_ascension,
        replay_frac=args.replay_frac,
        frontier_frac=args.frontier_frac,
        ei_scratch_slots=ei_scratch,
        seed_epoch=args.seed_epoch,
        threads=args.threads,
        step_cap=args.step_cap,
        macros="all",
        reward_cfg=rc,
        max_cands=MAX_CANDS,
        dll=args.dll,
    )
    vs = env.packer.vocab_sizes()
    cfg = FoolNetConfig(
        n_cards=vs["cards"],
        n_relics=vs["relics"],
        n_potions=vs["potions"],
        n_powers=vs["powers"],
        n_monsters=vs["monsters"],
        n_encounters=vs["encounters"],
        n_events=vs["events"],
        n_acts=vs["acts"],
        d_model=args.d_model,
        num_heads=args.num_heads,
        num_entity_layers=args.entity_layers,
        num_cand_layers=args.cand_layers,
        logit_softcap=args.logit_softcap,
        decouple_value=True,
        use_dual_critic=True,
        use_aux_heads=True,
        use_effects=not args.no_effects,
        use_deck_bag=not args.no_deck_bag,
    )
    model = FoolNetV5(cfg).to(device)
    loaded_ckpt = None
    if args.resume:
        loaded_ckpt = torch.load(args.resume, map_location="cpu", weights_only=False)
        miss, _ = load_weights_compat(model, loaded_ckpt["model"])
        if miss:
            print(f"[FOOL-V5] Transplanted weights from {args.resume} (+{len(miss)} zero-init v5.4 effect/deck_bag tensors!)")
        else:
            print(f"[FOOL-V5] Resumed weights from {args.resume}")

    actor_params, critic_params = model.actor_critic_params()
    n_a = sum(p.numel() for p in actor_params)
    n_c = sum(p.numel() for p in critic_params)
    print(f"[FOOL-V5] Model params: total={n_a+n_c:,} (actor={n_a:,}, critic={n_c:,})")

    use_fused = (device.type == "cuda")
    # Separate gentle 0.3x LR group for EffectEncoder/eff_*_proj so fresh AdamW moments cannot shock all 719 cards at once!
    eff_prefixes = ("effect_enc.", "eff_card_proj.", "eff_relic_proj.", "eff_potion_proj.", "eff_power_proj.")
    c_pref = model.critic_module_prefixes()
    base_actor_p: list[nn.Parameter] = []
    eff_actor_p: list[nn.Parameter] = []
    for name, p in model.named_parameters():
        if not p.requires_grad or name.startswith(c_pref):
            continue
        if name.startswith(eff_prefixes):
            eff_actor_p.append(p)
        else:
            base_actor_p.append(p)
    actor_groups = [{"params": base_actor_p, "lr": args.lr, "lr_mult": 1.0}]
    if eff_actor_p:
        # v5.5: Dual-Clip PPO + target_kl=0.025 safely guard KL; wake EffectEncoder/eff_*_proj at 2.0x LR!
        actor_groups.append({"params": eff_actor_p, "lr": args.lr * 2.0, "lr_mult": 2.0})
    actor_opt = torch.optim.AdamW(actor_groups, lr=args.lr, eps=1e-5, weight_decay=args.weight_decay, fused=use_fused)
    critic_opt = torch.optim.AdamW(critic_params, lr=args.lr * args.critic_lr_mult, eps=1e-5, weight_decay=args.weight_decay, fused=use_fused)
    keep_optim_active = False
    if args.keep_optim and loaded_ckpt is not None and "actor_opt" in loaded_ckpt and "critic_opt" in loaded_ckpt:
        try:
            actor_opt.load_state_dict(loaded_ckpt["actor_opt"])
            critic_opt.load_state_dict(loaded_ckpt["critic_opt"])
            actor_opt.param_groups[0]["lr_mult"] = 1.0
            if len(actor_opt.param_groups) > 1:
                actor_opt.param_groups[1]["lr_mult"] = 2.0
            keep_optim_active = True
            print("[FOOL-V5] Restored Actor & Critic AdamW optimizer states (--keep-optim)")
        except Exception as e:
            print(f"[FOOL-V5] Warning: failed to restore optimizer states ({e}); starting fresh optim")

    scaler = torch.amp.GradScaler("cuda", enabled=use_scaler)

    # Optional torch.compile on CUDA (compiled wrappers keep raw `model` untouched for saving/EMA)
    fn_full = model.forward_full
    fn_rollout = model.forward_rollout
    fn_logits = model.forward_logits
    fn_win = model.forward_win_logit
    if args.compile and device.type == "cuda":
        fn_full = torch.compile(model.forward_full, mode="default")
        fn_rollout = torch.compile(model.forward_rollout, mode="default")
        fn_logits = torch.compile(model.forward_logits, mode="default")
        fn_win = torch.compile(model.forward_win_logit, mode="default")

    # Polyak EMA shadow weights (CPU/GPU float32)
    ema_model: FoolNetV5 | None = None
    ema_updates = 0
    if args.ema_decay > 0.0:
        ema_model = copy.deepcopy(model).to(device)
        ema_model.eval()
        for p in ema_model.parameters():
            p.requires_grad_(False)

    # Evaluation games (disjoint dev set!)
    if args.dev_seedset:
        dev_games, dev_meta = load_seedset_games(args.dev_seedset)
        dev_tag = dev_meta.get("name", os.path.basename(args.dev_seedset))
    else:
        dev_games = make_disjoint_val_games(args.ascension, args.dev_games, prefix="V5DEV")
        dev_tag = f"dev-a{args.ascension}-s{args.dev_games}"

    # Ring buffers for Dual-Critic outcome_buf, Pivotal-Seed SIL, Online Combat EI, and Full-Horizon Strat RLOO
    outcome_buf = CompactRingBuffer(args.outcome_cap, max_cands=MAX_CANDS, uniform_weights=True)
    sil_buf = CompactRingBuffer(args.sil_cap, max_cands=MAX_CANDS, uniform_weights=False)
    strat_buf = StratRLOOBuffer(capacity=args.strat_cap, max_cands=MAX_CANDS)
    ei_buf = EIBuffer(capacity=args.ei_cap, max_cands=MAX_CANDS)
    ei_runner: CombatExpertIterator | None = None
    if args.ei_states > 0 and ei_scratch > 0:
        ei_runner = CombatExpertIterator(
            env.env,
            env.packer,
            env.ei_start,
            max_states=args.ei_states,
            k=args.ei_k,
            r=args.ei_r,
            max_roll_steps=args.ei_max_steps,
            ei_mix=args.ei_mix,
            ei_shrink=args.ei_shrink,
            seed=args.seed + args.seed_epoch * 7919,
        )

    # Same-Seed RLOO/GRPO outcome tracker (LRU capped at 8192 seeds)
    seed_outcomes: OrderedDict[int, list[tuple[float, float, float, float]]] = OrderedDict()
    pending_wins: dict[int, list[tuple[dict[str, np.ndarray], np.ndarray, np.ndarray, float, int, bool]]] = {}
    pending_strat: dict[int, list[tuple[dict[str, np.ndarray], np.ndarray, np.ndarray, np.ndarray, float]]] = {}
    recent_wins: deque[float] = deque(maxlen=512)
    recent_front_wins: deque[float] = deque(maxlen=512)
    recent_progs: deque[float] = deque(maxlen=512)
    recent_floors: deque[float] = deque(maxlen=512)
    recent_lens: deque[float] = deque(maxlen=512)
    recent_fizzles: deque[float] = deque(maxlen=512)
    recent_elites: deque[float] = deque(maxlen=512)
    recent_smith_num = deque(maxlen=512)
    recent_smith_den = deque(maxlen=512)

    rng = np.random.default_rng(args.seed + args.seed_epoch * 997)

    # Per-phase closed-loop entropy control (5 STS2 phases)
    pe_targets_init = [float(x) for x in args.phase_ent_targets.split(",")]
    assert len(pe_targets_init) == NUM_ENT_PHASES, f"Need {NUM_ENT_PHASES} phase entropy targets"
    pe_coef = [min(0.004, t * 0.03) for t in pe_targets_init]
    pe_lo = [-0.015, -0.008, -0.006, -0.008, -0.006]
    pe_hi = [0.018, 0.035, 0.030, 0.035, 0.030]

    def flush_pending_seed(suid: int) -> None:
        outs = seed_outcomes.get(suid)
        pws = pending_wins.pop(suid, None)
        pstr = pending_strat.pop(suid, None)

        # v5.5 Full-Horizon Strategic Same-Seed RLOO: push Floor 1->51 non-combat choices with exact G=8 LOO advantage!
        # Frame-weighted zero-centering guarantees longer surviving siblings cannot bias mean(adv) > 0!
        if pstr and len(pstr) >= 4:
            scores = np.array([item[4] for item in pstr], dtype=np.float32)
            lens = np.array([int(item[1].shape[0]) for item in pstr], dtype=np.float32)
            m_s = scores.shape[0]
            sum_s = float(scores.sum())
            loo_adv = (scores - (sum_s - scores) / max(1, m_s - 1)).astype(np.float32)
            tot_l = float(lens.sum())
            if tot_l > 0.0:
                w_mean = float((loo_adv * lens).sum()) / tot_l
                loo_c = loo_adv - w_mean
                w_std = float(np.sqrt(float(((loo_c ** 2) * lens).sum()) / tot_l))
                if w_std > 1e-4:
                    loo_norm = np.clip(loo_c / (w_std + 1e-6), -2.5, 2.5)
                    for idx_s, (ps_ep, as_ep, lps_ep, iws_ep, _) in enumerate(pstr):
                        L_s = as_ep.shape[0]
                        if L_s > 0:
                            strat_buf.add_batch(ps_ep, as_ep, lps_ep, iws_ep, np.full(L_s, float(loo_norm[idx_s]), dtype=np.float32))

        if not outs or not pws:
            return
        m = len(outs)
        k_wins = sum(1 for w, _, _, _ in outs if w > 0.5)
        cur_wr = float(np.mean(recent_wins)) if len(recent_wins) >= 32 else 0.0

        # Separate genuine Floor-1 full-run wins vs Act-3 Frontier snapshot wins (v5.5: never let Frontier drown Floor-1!)
        real_wins = [item for item in pws if item[3] > 0.5]
        if real_wins:
            if k_wins >= m and m >= 4:
                base_wt = 0.20
                kp = 0.12
            else:
                base_wt = 2.0 * (1.0 - k_wins / max(1, m)) + 0.35
                kp = 1.0
            for p_ep, a_ep, ep_ep, _, _, is_fr_win in real_wins:
                if is_fr_win:
                    # Throttle Frontier wins to 8% & low weight so Floor-1 full-run winning decks dominate sil_buf!
                    if rng.random() > 0.08:
                        continue
                    wt0 = 0.35
                else:
                    if kp < 1.0 and rng.random() > kp:
                        continue
                    wt0 = base_wt
                L = a_ep.shape[0]
                wts = np.full(L, wt0, dtype=np.float32)
                late_mask = p_ep["global_f"][:, 14] >= 0.49
                wts[late_mask] *= args.sil_late_boost
                if not is_fr_win:
                    # 2x weight on non-combat deckbuilding steps inside genuine Floor-1 winning runs!
                    wts[ep_ep != 0] *= 2.0
                sil_buf.add_batch(p_ep, a_ep, np.ones(L, dtype=np.float32), wts)
        elif cur_wr < 0.05 and args.sil_bootstrap_bosses > 0:
            cands = [item for item in pws if (not item[5]) and item[4] >= args.sil_bootstrap_bosses]
            if cands and rng.random() < 0.50:
                best_item = max(cands, key=lambda x: x[4])
                p_ep, a_ep, ep_ep, _, _, _ = best_item
                L = a_ep.shape[0]
                wts = np.full(L, 0.50, dtype=np.float32)
                late_mask = p_ep["global_f"][:, 14] >= 0.49
                wts[late_mask] *= args.sil_late_boost
                sil_buf.add_batch(p_ep, a_ep, np.ones(L, dtype=np.float32), wts)

    # Initial reset
    raw_obs = env.reset()
    N = args.num_envs
    T = args.rollout_len
    batch_size = N * T
    total_updates = max(1, args.total_steps // batch_size)

    # Preallocated ring of rollout snapshots for zero-copy-waste episode harvesting (v5.1!)
    # Eliminates copying 512 x 16 strided slices at end of every rollout; only harvests ~25% selected episodes.
    slot_ep_uid = np.arange(1, N + 1, dtype=np.int64)
    next_ep_uid = N + 1

    sample_p = env.packer.pack(raw_obs, compact_k=False)
    # Cap rollout snapshot ring cleanly on smaller-RAM VMs (e.g. 12GB Standard T4) while keeping full 8 on L4/A100!
    max_ring = 8
    try:
        if os.path.isfile("/proc/meminfo"):
            for _ln in open("/proc/meminfo"):
                if _ln.startswith("MemTotal:"):
                    _kb = int(_ln.split()[1])
                    if _kb < 20_000_000:  # < 20 GB RAM
                        max_ring = 3
                    break
    except Exception:
        pass
    hist_ring_len = max(2, min(max_ring, (args.frame_cap + T - 1) // T + 2))
    ring_obs: list[dict[str, np.ndarray]] = []
    for _ in range(hist_ring_len):
        b_o: dict[str, np.ndarray] = {}
        for k in PACK_KEYS:
            arr = sample_p[k]
            dtype = np.float16 if k in FLOAT_PACK_KEYS else arr.dtype
            b_o[k] = np.empty((T, N) + arr.shape[1:], dtype=dtype)
        ring_obs.append(b_o)
    ring_act = [np.empty((T, N), dtype=np.int64) for _ in range(hist_ring_len)]
    ring_uid = [np.zeros((T, N), dtype=np.int64) for _ in range(hist_ring_len)]
    ring_logp = [np.empty((T, N), dtype=np.float32) for _ in range(hist_ring_len)]
    ring_is_w = [np.ones((T, N), dtype=np.float32) for _ in range(hist_ring_len)]
    ring_ep = [np.zeros((T, N), dtype=np.int64) for _ in range(hist_ring_len)]
    hist_order: deque[int] = deque(maxlen=hist_ring_len)

    buf_logp = np.empty((T, N), dtype=np.float32)
    buf_is_w = np.ones((T, N), dtype=np.float32)
    buf_val = np.empty((T, N), dtype=np.float32)
    buf_rew = np.empty((T, N), dtype=np.float32)
    buf_done = np.empty((T, N), dtype=bool)
    buf_ent_phase = np.empty((T, N), dtype=np.int64)
    buf_step_act = np.empty((T, N), dtype=np.int32)
    buf_step_ff = np.empty((T, N), dtype=np.float32)

    def _harvest_episode(slot_i: int, target_uid: int, cur_ring_idx: int, cur_t: int) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray]:
        chunks_local: list[tuple[dict[str, np.ndarray], np.ndarray, np.ndarray]] = []
        for r_idx in hist_order:
            uid_col = ring_uid[r_idx][: cur_t + 1, slot_i] if r_idx == cur_ring_idx else ring_uid[r_idx][:, slot_i]
            rows = np.flatnonzero(uid_col == target_uid)
            if rows.size > 0:
                r0, r1 = int(rows[0]), int(rows[-1]) + 1
                p_seg = {k: ring_obs[r_idx][k][r0:r1, slot_i] for k in PACK_KEYS}
                a_seg = ring_act[r_idx][r0:r1, slot_i]
                ep_seg = ring_ep[r_idx][r0:r1, slot_i]
                chunks_local.append((p_seg, a_seg, ep_seg))
        if not chunks_local:
            p_seg = {k: ring_obs[cur_ring_idx][k][cur_t : cur_t + 1, slot_i] for k in PACK_KEYS}
            a_seg = ring_act[cur_ring_idx][cur_t : cur_t + 1, slot_i]
            ep_seg = ring_ep[cur_ring_idx][cur_t : cur_t + 1, slot_i]
            chunks_local.append((p_seg, a_seg, ep_seg))
        p_out, a_out = _concat_slot_chunks([(c[0], c[1]) for c in chunks_local], args.frame_cap)
        ep_all = chunks_local[0][2] if len(chunks_local) == 1 else np.concatenate([c[2] for c in chunks_local], axis=0)
        if ep_all.shape[0] > args.frame_cap:
            ep_all = ep_all[ep_all.shape[0] - args.frame_cap :]
        return p_out, a_out, ep_all

    def _harvest_strat(
        slot_i: int, target_uid: int, cur_ring_idx: int, cur_t: int
    ) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray, np.ndarray] | None:
        """Harvest ALL non-combat strategic decisions (ent_phase != 0) from Floor 1 -> End of episode!"""
        chunks_s: list[tuple[dict[str, np.ndarray], np.ndarray, np.ndarray, np.ndarray]] = []
        for r_idx in hist_order:
            if r_idx == cur_ring_idx:
                uid_col = ring_uid[r_idx][: cur_t + 1, slot_i]
                ep_col = ring_ep[r_idx][: cur_t + 1, slot_i]
            else:
                uid_col = ring_uid[r_idx][:, slot_i]
                ep_col = ring_ep[r_idx][:, slot_i]
            rows = np.flatnonzero((uid_col == target_uid) & (ep_col != 0))
            if rows.size > 0:
                p_seg = {k: ring_obs[r_idx][k][rows, slot_i] for k in PACK_KEYS}
                chunks_s.append((
                    p_seg,
                    ring_act[r_idx][rows, slot_i].copy(),
                    ring_logp[r_idx][rows, slot_i].copy(),
                    ring_is_w[r_idx][rows, slot_i].copy(),
                ))
        if not chunks_s:
            return None
        if len(chunks_s) == 1:
            return chunks_s[0]
        return (
            {k: np.concatenate([c[0][k] for c in chunks_s], axis=0) for k in PACK_KEYS},
            np.concatenate([c[1] for c in chunks_s], axis=0),
            np.concatenate([c[2] for c in chunks_s], axis=0),
            np.concatenate([c[3] for c in chunks_s], axis=0),
        )

    t_start = time.perf_counter()
    best_dev_score = -1.0  # tuple proxy: win_rate + 0.001 * mean_progress
    best_dev_wr = -1.0
    best_dev_prog = -1.0
    metrics_path = os.path.join(args.save_dir, "metrics.jsonl")
    global_step = 0
    last_eval_res = None

    for upd in range(1, total_updates + 1):
        elapsed_m = (time.perf_counter() - t_start) / 60.0
        if args.max_minutes > 0 and elapsed_m >= args.max_minutes:
            print(f"[FOOL-V5] Reached max_minutes={args.max_minutes:.1f}m at upd={upd-1}; stopping cleanly.")
            break

        # Wall-clock + step cosine LR schedule (Balatro v4.1)
        step_frac = (upd - 1) / max(1, total_updates)
        time_frac = (elapsed_m / args.max_minutes) if args.max_minutes > 0 else 0.0
        frac = min(1.0, max(step_frac, time_frac))
        lr_now = args.lr_min + 0.5 * (args.lr - args.lr_min) * (1.0 + math.cos(math.pi * frac))
        # Always warm up Actor LR for 8 updates after critic_warmup whenever resuming pretrained weights!
        # Prevents fresh-AdamW KL spikes (e.g. kl=0.049) right after weights-only GPU handoff!
        if args.resume and upd > args.critic_warmup_updates:
            actor_upd = upd - args.critic_warmup_updates
            if actor_upd <= 8:
                lr_now *= 0.2 + 0.8 * (actor_upd / 8.0)

        for pg in actor_opt.param_groups:
            pg["lr"] = lr_now * float(pg.get("lr_mult", 1.0))
        for pg in critic_opt.param_groups:
            pg["lr"] = lr_now * args.critic_lr_mult

        # Late-round entropy target annealing (Balatro v4.1)
        if frac <= 0.30 or args.phase_ent_end_scale >= 0.999:
            ent_scale = 1.0
        else:
            ent_scale = 1.0 + (args.phase_ent_end_scale - 1.0) * ((frac - 0.30) / 0.70)
        pe_targets = [t * ent_scale for t in pe_targets_init]

        # Rare-action IS exploration decay
        decay_f = (1.0 - frac / max(1e-6, args.rare_decay_frac)) if frac < args.rare_decay_frac else 0.0
        rare_eps_now = args.rare_eps * decay_f if args.rare_eps > 0.0 else 0.0
        rare_skip_now = args.rare_skip_eps * decay_f if args.rare_skip_eps > 0.0 else 0.0
        rare_relic_now = args.rare_relic_eps * decay_f if args.rare_relic_eps > 0.0 else 0.0
        rare_power_now = args.rare_power_eps * decay_f if args.rare_power_eps > 0.0 else 0.0
        rare_rare_now = args.rare_rare_eps * decay_f if args.rare_rare_eps > 0.0 else 0.0
        rare_play_pwr_now = args.rare_play_power_eps * decay_f if args.rare_play_power_eps > 0.0 else 0.0

        # ===================== ROLLOUT PHASE (T steps x N envs) =====================
        t_roll0 = time.perf_counter()
        model.eval()
        cur_ring = (upd - 1) % hist_ring_len
        buf_obs = ring_obs[cur_ring]
        buf_act = ring_act[cur_ring]
        buf_ep_uid = ring_uid[cur_ring]
        buf_logp = ring_logp[cur_ring]
        buf_is_w = ring_is_w[cur_ring]
        buf_ent_phase = ring_ep[cur_ring]
        buf_ep_uid[:] = 0
        hist_order.append(cur_ring)
        roll_completed: list[tuple[int, dict]] = []  # (t, ep_info)
        k_roll_max = 16
        want_ei_this_upd = (
            ei_runner is not None
            and upd > args.critic_warmup_updates
            and (args.ei_every <= 1 or (upd % args.ei_every == 0))
        )
        ei_harvest_steps = {max(0, T // 4 - 1), max(0, T // 2 - 1), max(0, (3 * T) // 4 - 1), T - 1} if want_ei_this_upd else set()
        ei_per_tap = max(1, (args.ei_states + 3) // 4) if want_ei_this_upd else 0

        with torch.no_grad():
            # v5.4.1: Compute EffectEncoder item tables ONCE per rollout outside torch.compile!
            # Keeps compiled fn_rollout graphs 100% identical in size to v5.3 (~15s compile, zero graph breaks!).
            with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                roll_tables = model.compute_item_tables()
            model._eff_cache = roll_tables
            for t in range(T):
                # Pack up to bucketed K in {16, 32, 48, 64} -> enables torch.compile(fn_rollout) with only 4 graphs!
                packed = env.packer.pack(raw_obs, compact_k=True, bucket_k=True)
                k_act = packed["cand_mask"].shape[1]
                if k_act > k_roll_max:
                    k_roll_max = k_act
                for k in PACK_KEYS:
                    v = packed[k]
                    if k in CAND_PACK_KEYS:
                        if k_act < MAX_CANDS:
                            buf_obs[k][t, :, :k_act] = v.astype(np.float16) if k in FLOAT_PACK_KEYS else v
                            buf_obs[k][t, :, k_act:] = -1 if v.dtype == np.int8 else 0
                        else:
                            buf_obs[k][t] = v.astype(np.float16) if k in FLOAT_PACK_KEYS else v
                    else:
                        buf_obs[k][t] = v.astype(np.float16) if k in FLOAT_PACK_KEYS else v
                buf_ep_uid[t] = slot_ep_uid
                buf_ent_phase[t] = env.packer.ent_phase_of(raw_obs)
                buf_step_act[t] = raw_obs["global_i"][:, 3]
                buf_step_ff[t] = raw_obs["global_f"][:, 2]

                nb = (device.type == "cuda")
                t_in = [torch.from_numpy(packed[k]).to(device, non_blocking=nb) for k in PACK_KEYS]
                with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                    logits, val = fn_rollout(*t_in, *roll_tables)

                probs = torch.softmax(logits.float(), dim=-1)
                if (
                    rare_eps_now > 0.0 or rare_skip_now > 0.0 or rare_relic_now > 0.0
                    or rare_power_now > 0.0 or rare_rare_now > 0.0 or rare_play_pwr_now > 0.0
                ):
                    # Unbiased rare-action IS exploration: SMITH, Elite, SkipCard (deck>=20), ShopRelic,
                    # plus v5.3 Power/Rare Card Drafting & Turn 1-4 Non-Lethal Power Playing in Combat!
                    gf_t = t_in[0]
                    cf_t = t_in[14]
                    cids_t = t_in[12]
                    cm_t = t_in[15]
                    boost = torch.zeros_like(probs)
                    if rare_eps_now > 0.0:
                        is_smith = (cids_t[:, :, 0] == 11) & (cf_t[:, :, 34] > 0.5) & (cf_t[:, :, 36] < 0.5) & cm_t & (gf_t[:, 17:18] >= 0.65)
                        sm_cnt = is_smith.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_smith & (sm_cnt > 0), rare_eps_now / sm_cnt.clamp(min=1.0), 0.0)
                        is_elt = (cids_t[:, :, 0] == 4) & (cf_t[:, :, 34] > 0.5) & cm_t & (gf_t[:, 17:18] >= 0.60)
                        el_cnt = is_elt.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_elt & (el_cnt > 0), rare_eps_now / el_cnt.clamp(min=1.0), 0.0)
                    is_offer_cand = ((cids_t[:, :, 0] == 21) | (cids_t[:, :, 0] == 7)) & cm_t
                    if rare_skip_now > 0.0:
                        has_offer_row = is_offer_cand.any(dim=1, keepdim=True)
                        # v5.5 Fix: On Rewards screen with unclaimed Gold/Relic/Potion (kind==5) + Card offers,
                        # boost ClaimReward FIRST so gold/relics are never skipped; then once ~has_claim_row,
                        # boost ProceedRewards/Skip cleanly! Fixes 96% missed skip triggers when policy drafts first!
                        is_claim_cand = (cids_t[:, :, 0] == 5) & cm_t
                        has_claim_row = is_claim_cand.any(dim=1, keepdim=True)
                        deck_bloated = gf_t[:, 72:73] >= (18.0 / 35.0)
                        is_claim_first = is_claim_cand & has_offer_row & deck_bloated
                        cf_cnt = is_claim_first.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_claim_first & (cf_cnt > 0), rare_skip_now / cf_cnt.clamp(min=1.0), 0.0)
                        is_skip = (
                            (cids_t[:, :, 0] == 8)
                            | (cids_t[:, :, 0] == 22)
                            | ((cids_t[:, :, 0] == 6) & (~has_claim_row))
                        ) & cm_t & has_offer_row & deck_bloated
                        sk_cnt = is_skip.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_skip & (sk_cnt > 0), rare_skip_now / sk_cnt.clamp(min=1.0), 0.0)
                    if rare_power_now > 0.0:
                        # Offered Power card (cf[:,:,9]>0.5) when deck has < 5 powers (gf[:,84]*gf[:,72]*35 < 5)
                        deck_pwrs = gf_t[:, 84:85] * gf_t[:, 72:73] * 35.0
                        is_pwr_off = is_offer_cand & (cf_t[:, :, 9] > 0.5) & (deck_pwrs < 5.0)
                        pw_cnt = is_pwr_off.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_pwr_off & (pw_cnt > 0), rare_power_now / pw_cnt.clamp(min=1.0), 0.0)
                    if rare_rare_now > 0.0:
                        # Offered Rare card (cf[:,:,12]>0.5)
                        is_rar_off = is_offer_cand & (cf_t[:, :, 12] > 0.5)
                        rr_cnt = is_rar_off.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_rar_off & (rr_cnt > 0), rare_rare_now / rr_cnt.clamp(min=1.0), 0.0)
                    if rare_play_pwr_now > 0.0:
                        # Playable Power card in hand (kind==0 & cf[:,:,9]>0.5) on turns 1-4 (gf[:,27]<=0.47) & non-lethal (gf[:,36]<0.5)
                        is_play_pwr = (cids_t[:, :, 0] == 0) & (cf_t[:, :, 9] > 0.5) & cm_t & (gf_t[:, 27:28] <= 0.47) & (gf_t[:, 36:37] < 0.5)
                        pp_cnt = is_play_pwr.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_play_pwr & (pp_cnt > 0), rare_play_pwr_now / pp_cnt.clamp(min=1.0), 0.0)
                    if rare_relic_now > 0.0:
                        # Shop Relic purchase (cids[:,:,3]==1) OR Shop Strike/Defend/Curse Removal (cf[:,:,36]>0.5 & cf[:,:,38]>0.5)
                        is_srel = (cids_t[:, :, 0] == 9) & (cids_t[:, :, 3] == 1) & cm_t
                        sr_cnt = is_srel.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_srel & (sr_cnt > 0), rare_relic_now / sr_cnt.clamp(min=1.0), 0.0)
                        is_srem = (cids_t[:, :, 0] == 9) & (cf_t[:, :, 36] > 0.5) & (cf_t[:, :, 38] > 0.5) & cm_t & (gf_t[:, 72:73] >= (16.0 / 35.0))
                        rm_cnt = is_srem.float().sum(dim=1, keepdim=True)
                        boost = boost + torch.where(is_srem & (rm_cnt > 0), rare_relic_now / rm_cnt.clamp(min=1.0), 0.0)

                    bsum = boost.sum(dim=1, keepdim=True).clamp(max=0.40)
                    beh_probs = probs * (1.0 - bsum) + boost
                    beh_probs = beh_probs / beh_probs.sum(dim=1, keepdim=True).clamp(min=1e-8)
                    act_t = torch.multinomial(beh_probs, 1).squeeze(-1)
                    # v5.4 Decoupled-IS PPO Fix:
                    # Store TRUE on-policy log pi_old(a) for PPO clipping & true KL (starts at ratio=1.0, kl=0.0!),
                    # and separately weight the surrogate by safely clipped IS ratio rho = clamp(pi_old / beh, 0.25, 1.50).
                    pi_p = probs.gather(1, act_t.unsqueeze(-1)).squeeze(-1).clamp(min=1e-8)
                    beh_p = beh_probs.gather(1, act_t.unsqueeze(-1)).squeeze(-1).clamp(min=1e-8)
                    lp_t = torch.log(pi_p)
                    is_w_t = (pi_p / beh_p).clamp(0.25, 1.50)
                else:
                    dist = torch.distributions.Categorical(probs=probs)
                    act_t = dist.sample()
                    lp_t = dist.log_prob(act_t)
                    is_w_t = torch.ones_like(lp_t)

                # Harvest high-leverage Combat roots for Online Determinized Combat EI (4 taps per rollout)
                if want_ei_this_upd and (t in ei_harvest_steps):
                    ei_runner.maybe_harvest(raw_obs, packed, probs.float().cpu().numpy(), env.slot_is_replay, max_new=ei_per_tap)

                # Single stacked D2H sync per step (Balatro v4.3 zero-sync rollout!)
                packed_out = torch.stack([act_t.float(), lp_t, is_w_t, val.float()], dim=0).cpu().numpy()
                acts_np = packed_out[0].astype(np.int32)
                buf_act[t] = acts_np
                buf_logp[t] = packed_out[1]
                buf_is_w[t] = packed_out[2]
                buf_val[t] = packed_out[3]

                raw_obs, rew, dones, eps = env.step(acts_np)
                buf_rew[t] = rew
                buf_done[t] = dones

                if eps:
                    for ep in eps:
                        s_i = ep["slot"]
                        uid_done = int(slot_ep_uid[s_i])
                        ep["ep_uid"] = uid_done
                        roll_completed.append((t, ep))

                        # Record seed outcome for Same-Seed RLOO/GRPO
                        suid = ep["seed_uid"]
                        if suid not in seed_outcomes:
                            if len(seed_outcomes) >= 8192:
                                ev_suid, _ = seed_outcomes.popitem(last=False)
                                flush_pending_seed(ev_suid)  # Balatro v4.0 fix #2: flush BEFORE evict!
                            seed_outcomes[suid] = []
                        else:
                            seed_outcomes.move_to_end(suid)
                        seed_outcomes[suid].append((
                            ep["win"], ep["ext_progress"], ep["ep_return"], float(ep.get("a3_boss_dmg_frac", 0.0))
                        ))

                        # Feed complete episode to unbiased Dual-Critic outcome_buf (Markov-exact on target asc + Frontier!)
                        is_fr_ep = bool(ep.get("is_frontier", False))
                        want_outcome = (not ep["is_replay"]) and (rng.random() < args.outcome_keep_prob)
                        want_sil = (ep["win"] > 0.5) or (
                            (not is_fr_ep)
                            and args.sil_bootstrap_bosses > 0
                            and ep["bosses_killed"] >= args.sil_bootstrap_bosses
                            and len(recent_wins) >= 16
                            and float(np.mean(recent_wins)) < 0.05
                        )
                        if want_outcome or want_sil:
                            p_ep, a_ep, ep_ep = _harvest_episode(s_i, uid_done, cur_ring, t)
                            if want_outcome:
                                L = a_ep.shape[0]
                                outcome_buf.add_batch(
                                    p_ep, a_ep,
                                    np.full(L, ep["win"], dtype=np.float32),
                                    np.ones(L, dtype=np.float32),
                                )
                            if want_sil:
                                pending_wins.setdefault(suid, []).append(
                                    (p_ep, a_ep, ep_ep, ep["win"], ep["bosses_killed"], is_fr_ep)
                                )

                        # v5.5 Full-Horizon Strategic Same-Seed RLOO: harvest non-combat frames from ALL Floor-1 target runs!
                        if args.strat_rloo_coef > 0.0 and (not ep["is_replay"]) and (not is_fr_ep):
                            hs = _harvest_strat(s_i, uid_done, cur_ring, t)
                            if hs is not None:
                                ps_ep, as_ep, lps_ep, iws_ep = hs
                                strat_score = (
                                    2.0 * float(ep["win"])
                                    + 0.60 * float(ep.get("a3_boss_dmg_frac", 0.0))
                                    + 0.50 * float(ep["ext_progress"])
                                    + 0.15 * float(ep["ep_return"])
                                )
                                pending_strat.setdefault(suid, []).append((ps_ep, as_ep, lps_ep, iws_ep, strat_score))

                        if len(seed_outcomes[suid]) >= args.group_size:
                            flush_pending_seed(suid)

                        # Update rolling stats (strictly Floor-1 target tier only! Frontier tracked separately in fwr)
                        if (not ep["is_replay"]) and (not is_fr_ep):
                            recent_wins.append(ep["win"])
                            recent_progs.append(ep["progress"])
                            recent_floors.append(float(ep["floor"]))
                            recent_lens.append(float(ep["steps"]))
                            recent_fizzles.append(float(ep["shoot_fizzles"]))
                            recent_elites.append(float(ep["elites_won"]))
                            recent_smith_num.append(ep["smiths"])
                            recent_smith_den.append(ep["smiths"] + ep["heals"])
                        elif is_fr_ep:
                            recent_front_wins.append(ep["win"])

                        # Assign fresh ep_uid for the new episode on slot s_i
                        slot_ep_uid[s_i] = next_ep_uid
                        next_ep_uid += 1

            # Bootstrap next_value at T (bucketed + compiled fn_rollout!)
            packed_last = env.packer.pack(raw_obs, compact_k=True, bucket_k=True)
            nb = (device.type == "cuda")
            t_last = [torch.from_numpy(packed_last[k]).to(device, non_blocking=nb) for k in PACK_KEYS]
            with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                _, next_val_t = fn_rollout(*t_last, *roll_tables)
            next_val = next_val_t.float().cpu().numpy()

        # Online Determinized Combat Expert Iteration (eager model.forward_rollout -> zero torch.compile recompiles on variable active batch!)
        ei_stats = {"searched": 0, "accepted": 0, "mean_gain": 0.0, "time_s": 0.0}
        if want_ei_this_upd and ei_runner is not None:
            ei_stats = ei_runner.run_search_and_fill(model.forward_rollout, device, amp_dtype, use_amp, ei_buf)

        t_roll = time.perf_counter() - t_roll0
        global_step += batch_size

        # ===================== GAE + SAME-SEED RLOO/GRPO + AUX TARGETS =====================
        gae_adv, returns = compute_gae(buf_rew, buf_val, buf_done, next_val, args.gamma, args.gae_lambda)

        # Build Same-Seed RLOO/GRPO advantages & dense Aux Head targets on completed episodes
        grpo_adv = np.zeros((T, N), dtype=np.float32)
        grpo_mask = np.zeros((T, N), dtype=bool)
        aux_t0 = np.zeros((T, N), dtype=np.float32)  # Act Boss Clear BCE
        aux_t1 = np.zeros((T, N), dtype=np.float32)  # Remaining progress
        aux_t2 = np.zeros((T, N), dtype=np.float32)  # Final floor / 49
        aux_mask = np.zeros((T, N), dtype=bool)

        w_prior = float(np.mean(recent_wins)) if len(recent_wins) >= 16 else 0.0
        if roll_completed:
            ep_map: dict[int, tuple[float, float, float, int]] = {}
            for _, ep in roll_completed:
                suid = ep["seed_uid"]
                outs = seed_outcomes.get(suid, ())
                m = len(outs)
                wi, pi, ri, di = ep["win"], ep["ext_progress"], ep["ep_return"], float(ep.get("a3_boss_dmg_frac", 0.0))
                sum_w = sum(x[0] for x in outs)
                # Empirical-Bayes shrunk LOO baseline (Balatro v4.0)
                k0 = 2.0
                w_other = ((sum_w - wi) + k0 * w_prior) / max(1e-6, (m - 1) + k0)
                a_rloo = wi - w_other
                if m >= 2:
                    sum_p = sum(x[1] for x in outs)
                    sum_r = sum(x[2] for x in outs)
                    sum_d = sum(x[3] for x in outs)
                    p_other = (sum_p - pi) / (m - 1)
                    r_other = (sum_r - ri) / (m - 1)
                    d_other = (sum_d - di) / (m - 1)
                    a_rloo += 0.45 * (di - d_other) + 0.40 * (pi - p_other) + 0.15 * (ri - r_other)
                ep_map[ep["ep_uid"]] = (a_rloo, pi, min(1.0, ep["floor"] / 49.0), ep["bosses_killed"])

            # Vectorized broadcast onto [T, N] via unique completed uids
            # Group by slot for fast assignment
            slot_ep_lookup: dict[int, list[tuple[int, float, float, float, int]]] = {}
            for _, ep in roll_completed:
                uid = ep["ep_uid"]
                if uid in ep_map:
                    a_rloo, pi, ff, bk = ep_map[uid]
                    slot_ep_lookup.setdefault(ep["slot"], []).append((uid, a_rloo, pi, ff, bk))
            for s_i, items in slot_ep_lookup.items():
                col_uids = buf_ep_uid[:, s_i]
                for uid, a_rloo, pi, ff, bk in items:
                    m_col = (col_uids == uid)
                    if m_col.any():
                        grpo_adv[m_col, s_i] = a_rloo
                        grpo_mask[m_col, s_i] = True
                        aux_t0[m_col, s_i] = (bk >= (buf_step_act[m_col, s_i] + 1)).astype(np.float32)
                        aux_t1[m_col, s_i] = np.clip(pi - buf_step_ff[m_col, s_i], 0.0, 1.0)
                        aux_t2[m_col, s_i] = ff
                        aux_mask[m_col, s_i] = True

        # Flatten [T, N] -> [B]
        flat_obs = {k: buf_obs[k].reshape(batch_size, *buf_obs[k].shape[2:]) for k in PACK_KEYS}
        flat_act = buf_act.reshape(batch_size)
        flat_logp = buf_logp.reshape(batch_size)
        flat_is_w = buf_is_w.reshape(batch_size)
        flat_ret = returns.reshape(batch_size)
        flat_val = buf_val.reshape(batch_size)
        flat_adv = gae_adv.reshape(batch_size)
        flat_adv = (flat_adv - flat_adv.mean()) / (flat_adv.std() + 1e-8)

        # Mix Same-Seed RLOO/GRPO advantage
        gm_f = grpo_mask.reshape(batch_size)
        if args.grpo_coef > 0.0 and int(gm_f.sum()) >= 64:
            ga_f = grpo_adv.reshape(batch_size)
            gv = ga_f[gm_f]
            g_std = float(gv.std())
            if g_std > 1e-4:
                g_norm = np.zeros_like(ga_f)
                g_norm[gm_f] = np.clip((gv - gv.mean()) / (g_std + 1e-8), -3.0, 3.0)
                flat_adv = flat_adv + args.grpo_coef * g_norm
                flat_adv = (flat_adv - flat_adv.mean()) / (flat_adv.std() + 1e-8)

        flat_ep = buf_ent_phase.reshape(batch_size)
        flat_aux_t0 = aux_t0.reshape(batch_size)
        flat_aux_t1 = aux_t1.reshape(batch_size)
        flat_aux_t2 = aux_t2.reshape(batch_size)
        flat_aux_m = aux_mask.reshape(batch_size).astype(np.float32)

        # Explained variance (CPU, exact)
        var_y = float(np.var(flat_ret))
        ev = float(1.0 - np.var(flat_ret - flat_val) / max(var_y, 1e-8)) if var_y > 1e-8 else 0.0

        # ===================== PPO + DUAL-CRITIC + SIL OPTIMIZATION =====================
        t_opt0 = time.perf_counter()
        model.train()
        critic_only = (upd <= args.critic_warmup_updates)
        mb_size = args.minibatch_size
        n_mbs = batch_size // mb_size

        # v5.1 Speedup #1: Bucket indices by cand_n (98%+ of STS2 steps have cand_n <= 16!)
        # Shuffles within each bucket and shuffles minibatch order -> 93%+ of minibatches run at K=16 (~3x faster GPU!)
        flat_cn = flat_obs["cand_mask"][:, :k_roll_max].sum(axis=1)
        bkt_16 = np.flatnonzero(flat_cn <= 16)
        bkt_32 = np.flatnonzero((flat_cn > 16) & (flat_cn <= 32))
        bkt_48 = np.flatnonzero((flat_cn > 32) & (flat_cn <= 48))
        bkt_64 = np.flatnonzero(flat_cn > 48)
        non_empty_bkts = [b for b in (bkt_16, bkt_32, bkt_48, bkt_64) if b.size > 0]

        # v5.1 Speedup #2: Upload full rollout (~250-470MB fp16) to GPU ONCE before 3 PPO epochs!
        # Eliminates 48 x 25 unpinned CPU->GPU copies and CPU fp16->fp32 conversions!
        use_gpu_buf = (device.type == "cuda")
        if use_gpu_buf:
            gpu_obs: dict[str, torch.Tensor] = {}
            for k in PACK_KEYS:
                arr = flat_obs[k]
                if k in CAND_PACK_KEYS and arr.shape[1] > k_roll_max:
                    arr = np.ascontiguousarray(arr[:, :k_roll_max])
                gpu_obs[k] = torch.from_numpy(arr).to(device, non_blocking=True)
            gpu_act = torch.from_numpy(flat_act).to(device, non_blocking=True)
            gpu_old_lp = torch.from_numpy(flat_logp).to(device, non_blocking=True)
            gpu_is_w = torch.from_numpy(flat_is_w).to(device, non_blocking=True)
            gpu_ret = torch.from_numpy(flat_ret).to(device, non_blocking=True)
            gpu_adv = torch.from_numpy(flat_adv).to(device, non_blocking=True)
            gpu_ep = torch.from_numpy(flat_ep).to(device, non_blocking=True)
            gpu_a0 = torch.from_numpy(flat_aux_t0).to(device, non_blocking=True)
            gpu_a1 = torch.from_numpy(flat_aux_t1).to(device, non_blocking=True)
            gpu_a2 = torch.from_numpy(flat_aux_t2).to(device, non_blocking=True)
            gpu_am = torch.from_numpy(flat_aux_m).to(device, non_blocking=True)

        # Zero-sync GPU metric accumulators (Balatro v4.3!)
        acc = torch.zeros(12, device=device, dtype=torch.float32)
        # 0:pg, 1:vf, 2:wb, 3:aux, 4:sil, 5:kl, 6:clip, 7:ent, 8:agn, 9:cgn, 10:ei, 11:strat
        pe_sum_t = torch.zeros(NUM_ENT_PHASES, device=device, dtype=torch.float32)
        pe_cnt_t = torch.zeros(NUM_ENT_PHASES, device=device, dtype=torch.float32)
        pe_coef_t = torch.tensor(pe_coef, device=device, dtype=torch.float32)
        n_steps_opt = 0
        n_wb_steps = 0
        n_sil_steps = 0
        n_ei_steps = 0
        n_strat_steps = 0
        mb_counter = 0

        for ep_idx in range(args.ppo_epochs):
            ep_kl_sum = torch.zeros((), device=device, dtype=torch.float32)
            ep_kl_cnt = 0
            for b in non_empty_bkts:
                rng.shuffle(b)
            ordered = np.concatenate(non_empty_bkts)
            mb_order = rng.permutation(n_mbs)
            for mb_slot in mb_order:
                mb_counter += 1
                idx = ordered[mb_slot * mb_size : (mb_slot + 1) * mb_size]
                nb = (device.type == "cuda")
                k_raw_m = int(flat_cn[idx].max())
                k_mb = 16 if k_raw_m <= 16 else (32 if k_raw_m <= 32 else (48 if k_raw_m <= 48 else MAX_CANDS))
                k_mb = min(k_mb, k_roll_max)

                if use_gpu_buf:
                    idx_t = torch.from_numpy(idx).to(device, non_blocking=True)
                    t_in = []
                    for k in PACK_KEYS:
                        t_k = gpu_obs[k][idx_t]
                        if k in CAND_PACK_KEYS and t_k.shape[1] > k_mb:
                            t_k = t_k[:, :k_mb]
                        if k in FLOAT_PACK_KEYS:
                            t_k = t_k.float()
                        t_in.append(t_k)
                    b_act = gpu_act[idx_t]
                    b_old_lp = gpu_old_lp[idx_t]
                    b_is_w = gpu_is_w[idx_t]
                    b_ret = gpu_ret[idx_t]
                    b_adv = gpu_adv[idx_t]
                    b_ep = gpu_ep[idx_t]
                    b_a0 = gpu_a0[idx_t]
                    b_a1 = gpu_a1[idx_t]
                    b_a2 = gpu_a2[idx_t]
                    b_am = gpu_am[idx_t]
                else:
                    t_in = []
                    for k in PACK_KEYS:
                        arr = flat_obs[k][idx]
                        if k in CAND_PACK_KEYS and arr.shape[1] > k_mb:
                            arr = arr[:, :k_mb]
                        if k in FLOAT_PACK_KEYS:
                            arr = arr.astype(np.float32)
                        t_in.append(torch.from_numpy(arr).to(device, non_blocking=nb))

                    b_act = torch.from_numpy(flat_act[idx]).to(device, non_blocking=nb)
                    b_old_lp = torch.from_numpy(flat_logp[idx]).to(device, non_blocking=nb)
                    b_is_w = torch.from_numpy(flat_is_w[idx]).to(device, non_blocking=nb)
                    b_ret = torch.from_numpy(flat_ret[idx]).to(device, non_blocking=nb)
                    b_adv = torch.from_numpy(flat_adv[idx]).to(device, non_blocking=nb)
                    b_ep = torch.from_numpy(flat_ep[idx]).to(device, non_blocking=nb)
                    b_a0 = torch.from_numpy(flat_aux_t0[idx]).to(device, non_blocking=nb)
                    b_a1 = torch.from_numpy(flat_aux_t1[idx]).to(device, non_blocking=nb)
                    b_a2 = torch.from_numpy(flat_aux_t2[idx]).to(device, non_blocking=nb)
                    b_am = torch.from_numpy(flat_aux_m[idx]).to(device, non_blocking=nb)
                cm_mb = t_in[15]  # cand_mask

                actor_opt.zero_grad(set_to_none=True)
                critic_opt.zero_grad(set_to_none=True)

                with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                    # v5.4.1: Compute EffectEncoder tables ONCE eagerly per minibatch outside torch.compile!
                    # Eliminates 20+ giant Inductor EffectEncoder graphs (~15min -> ~20s compile, 5x faster t_opt!)
                    # and shares tables cleanly across PPO + outcome_buf + SIL + Combat EI!
                    if critic_only:
                        with torch.no_grad():
                            mb_tables = model.compute_item_tables()
                    else:
                        mb_tables = model.compute_item_tables()
                    logits, val_pred, _, aux_out = fn_full(
                        *t_in, *mb_tables, need_critic=True, need_actor_heads=not critic_only
                    )

                # Value loss (Huber beta=0.25, unclipped — crisp on small early returns & robust on +1.7 wins)
                vf_loss = F.smooth_l1_loss(val_pred.float(), b_ret, beta=0.25)
                critic_loss = vf_loss

                # Unbiased Dual-Critic win_prob_head BCE from complete-episode outcome_buf (decimated every aux_buf_every)
                wb_loss_t = torch.zeros((), device=device)
                if (mb_counter % args.aux_buf_every == 0) and outcome_buf.size >= args.aux_mb_size:
                    o_in, _, o_win = outcome_buf.sample(args.aux_mb_size, rng, device)
                    mb_tables_det = tuple(x.detach() for x in mb_tables)
                    with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                        w_logit = fn_win(*o_in, *mb_tables_det)
                    wb_loss_t = F.binary_cross_entropy_with_logits(w_logit.float(), o_win)
                    critic_loss = critic_loss + args.win_bce_coef * wb_loss_t
                    n_wb_steps += 1

                if critic_only:
                    total_loss = critic_loss
                    pg_loss_t = torch.zeros((), device=device)
                    aux_loss_t = torch.zeros((), device=device)
                    sil_loss_t = torch.zeros((), device=device)
                    ei_loss_t = torch.zeros((), device=device)
                    strat_loss_t = torch.zeros((), device=device)
                    kl_t = torch.zeros((), device=device)
                    clip_t = torch.zeros((), device=device)
                    ent_mean_t = torch.zeros((), device=device)
                else:
                    log_probs = F.log_softmax(logits.float(), dim=-1)
                    probs_mb = log_probs.exp()
                    new_lp = log_probs.gather(1, b_act.unsqueeze(-1)).squeeze(-1)
                    log_ratio = (new_lp - b_old_lp).clamp(-6.0, 6.0)
                    ratio = log_ratio.exp()

                    # v5.4.2 Dual-Clip PPO + v5.4.3 Optimistic Positive-Advantage IS:
                    # Never 4x-downweight rare exploratory actions (Power draft, Skip, Shop Removal, Smith, Elite)
                    # that BEAT their same-seed siblings (adv > 0); still strictly PPO-clipped & KL-guarded!
                    surr1 = ratio * b_adv
                    surr2 = ratio.clamp(1.0 - args.clip_coef, 1.0 + args.clip_coef) * b_adv
                    surr_min = torch.min(surr1, surr2)
                    surr_dc = torch.where(b_adv < 0.0, torch.max(surr_min, 2.0 * b_adv), surr_min)
                    eff_is_w = torch.where(b_adv > 0.0, torch.maximum(b_is_w, torch.ones_like(b_is_w)), b_is_w)
                    pg_loss_t = -(eff_is_w * surr_dc).mean()

                    # Per-phase entropy strictly on multi-choice states (cand_n >= 2)
                    ent_per = -(probs_mb * log_probs.clamp(min=-25.0)).sum(dim=-1)
                    multi = (cm_mb.sum(dim=-1) >= 2)
                    ent_bonus = torch.zeros((), device=device)
                    for pid in range(NUM_ENT_PHASES):
                        pmask = multi & (b_ep == pid)
                        cnt_p = pmask.float().sum()
                        sum_p = (ent_per * pmask.float()).sum()
                        mp_ent = sum_p / cnt_p.clamp(min=1.0)
                        wp = (cnt_p / 32.0).clamp(max=1.0)
                        ent_bonus = ent_bonus + (pe_coef_t[pid] * wp) * mp_ent
                        pe_sum_t[pid] += sum_p.detach()
                        pe_cnt_t[pid] += cnt_p.detach()

                    ent_mean_t = (ent_per * multi.float()).sum() / multi.float().sum().clamp(min=1.0)
                    # Measure KL strictly on on-policy / near-on-policy samples (exclude extreme rare-IS tail ratio spikes)
                    kl_elem = ((ratio - 1.0) - log_ratio).clamp(max=2.0)
                    kl_t = kl_elem.mean()
                    clip_t = ((ratio - 1.0).abs() > args.clip_coef).float().mean()

                    # Dense Actor Aux Heads (masked to completed episodes!)
                    aux_loss_t = torch.zeros((), device=device)
                    if aux_out is not None:
                        am_sum = b_am.sum().clamp(min=1.0)
                        l0 = (F.binary_cross_entropy_with_logits(aux_out[:, 0], b_a0, reduction="none") * b_am).sum() / am_sum
                        l1 = (F.smooth_l1_loss(aux_out[:, 1], b_a1, beta=0.25, reduction="none") * b_am).sum() / am_sum
                        l2 = (F.smooth_l1_loss(aux_out[:, 2], b_a2, beta=0.25, reduction="none") * b_am).sum() / am_sum
                        has_am = (b_am.sum() > 0.5).float()
                        aux_loss_t = (l0 + l1 + l2) * has_am

                    actor_loss = pg_loss_t - ent_bonus + args.aux_coef * aux_loss_t

                    # Pivotal-Seed SIL / ReST with Balatro v4.1 Trust-Region Gate + Full-Batch Normalization
                    sil_loss_t = torch.zeros((), device=device)
                    if args.sil_coef > 0.0 and (mb_counter % args.aux_buf_every == 0) and sil_buf.size >= args.aux_mb_size:
                        s_in, s_act, _ = sil_buf.sample(args.aux_mb_size, rng, device)
                        with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                            s_logits = fn_logits(*s_in, *mb_tables)
                        s_lp_all = F.log_softmax(s_logits.float(), dim=-1)
                        s_lpa = s_lp_all.gather(1, s_act.unsqueeze(-1)).squeeze(-1)
                        s_p = s_lpa.exp().detach()
                        tr_gate = ((s_p >= 0.005) & (s_p <= 0.78)).float()
                        soft_w = (s_p / 0.15).clamp(0.25, 1.0)
                        sil_loss_t = (tr_gate * soft_w * (-s_lpa).clamp(max=5.5)).mean()
                        actor_loss = actor_loss + args.sil_coef * sil_loss_t
                        n_sil_steps += 1

                    # Online Determinized Combat Expert Iteration Distillation (pure NN policy!)
                    ei_loss_t = torch.zeros((), device=device)
                    if args.ei_coef > 0.0 and (mb_counter % args.aux_buf_every == 0) and ei_buf.size >= args.ei_min_buf:
                        # Fixed batch size args.ei_mb_size (sampling w/ replacement) avoids torch.compile recompilations!
                        e_in, e_tp, e_w = ei_buf.sample(args.ei_mb_size, rng, device)
                        with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                            e_logits = fn_logits(*e_in, *mb_tables)
                        e_lp = F.log_softmax(e_logits.float(), dim=-1).clamp(min=-20.0)
                        # Excess KL(target || pi) (identical gradient to CE, clean 0.000 floor for telemetry!)
                        e_kl = (e_tp * (torch.log(e_tp.clamp(min=1e-8)) - e_lp)).sum(dim=-1).clamp(min=0.0)
                        ei_loss_t = (e_w * e_kl).sum() / e_w.sum().clamp(min=1e-6)
                        actor_loss = actor_loss + args.ei_coef * ei_loss_t
                        n_ei_steps += 1

                    # v5.5 Full-Horizon Strategic Same-Seed RLOO PPO (Act 1/2/3 CardReward/Shop/Rest/Map -> Act 3 Outcome!)
                    strat_loss_t = torch.zeros((), device=device)
                    if args.strat_rloo_coef > 0.0 and (mb_counter % args.aux_buf_every == 0) and strat_buf.size >= args.strat_mb_size:
                        st_in, st_act, st_old_lp, st_is_w, st_adv = strat_buf.sample(args.strat_mb_size, rng, device)
                        st_adv = (st_adv - st_adv.mean()) / (st_adv.std() + 1e-6)
                        with torch.amp.autocast(device.type, dtype=amp_dtype, enabled=use_amp):
                            st_logits = fn_logits(*st_in, *mb_tables)
                        st_lp = F.log_softmax(st_logits.float(), dim=-1).gather(1, st_act.unsqueeze(-1)).squeeze(-1)
                        st_ratio = (st_lp - st_old_lp).clamp(-4.0, 4.0).exp()
                        st_s1 = st_ratio * st_adv
                        st_s2 = st_ratio.clamp(1.0 - args.clip_coef, 1.0 + args.clip_coef) * st_adv
                        st_smin = torch.min(st_s1, st_s2)
                        st_sdc = torch.where(st_adv < 0.0, torch.max(st_smin, 2.0 * st_adv), st_smin)
                        st_eff_iw = torch.where(st_adv > 0.0, torch.maximum(st_is_w, torch.ones_like(st_is_w)), st_is_w)
                        strat_loss_t = -(st_eff_iw * st_sdc).mean()
                        actor_loss = actor_loss + args.strat_rloo_coef * strat_loss_t
                        n_strat_steps += 1

                    # Strictly decoupled Actor + Critic total loss (zero cross-gradient!)
                    total_loss = actor_loss + critic_loss

                if use_scaler:
                    scaler.scale(total_loss).backward()
                    if not critic_only:
                        scaler.unscale_(actor_opt)
                    scaler.unscale_(critic_opt)
                else:
                    total_loss.backward()

                cgn_t = nn.utils.clip_grad_norm_(critic_params, args.critic_max_grad_norm)
                if not critic_only:
                    agn_t = nn.utils.clip_grad_norm_(actor_params, args.actor_max_grad_norm)
                else:
                    agn_t = torch.zeros((), device=device)

                if use_scaler:
                    if not critic_only:
                        scaler.step(actor_opt)
                    scaler.step(critic_opt)
                    scaler.update()
                else:
                    if not critic_only:
                        actor_opt.step()
                    critic_opt.step()

                acc[0] += pg_loss_t.detach()
                acc[1] += vf_loss.detach()
                acc[2] += wb_loss_t.detach()
                acc[3] += aux_loss_t.detach()
                acc[4] += sil_loss_t.detach()
                acc[5] += kl_t.detach()
                acc[6] += clip_t.detach()
                acc[7] += ent_mean_t.detach()
                acc[8] += agn_t.detach()
                acc[9] += cgn_t.detach()
                acc[10] += ei_loss_t.detach()
                acc[11] += strat_loss_t.detach()
                ep_kl_sum += kl_t.detach()
                ep_kl_cnt += 1
                n_steps_opt += 1

            # v5.4.2 Per-epoch target-KL guard: stop remaining PPO epochs if policy moved too far!
            if (not critic_only) and args.target_kl > 0.0 and ep_kl_cnt > 0:
                if float((ep_kl_sum / ep_kl_cnt).item()) > args.target_kl:
                    break

        # Free GPU rollout buffer immediately after optimization epochs
        if use_gpu_buf:
            del gpu_obs, gpu_act, gpu_old_lp, gpu_is_w, gpu_ret, gpu_adv, gpu_ep, gpu_a0, gpu_a1, gpu_a2, gpu_am

        # Single D2H sync for all update metrics (Balatro v4.3!)
        acc_cpu = acc.cpu().tolist()
        pe_sum_cpu = pe_sum_t.cpu().tolist()
        pe_cnt_cpu = pe_cnt_t.cpu().tolist()

        # Closed-loop Per-Phase Entropy Controller update (post-warmup)
        pe_means = [pe_sum_cpu[i] / max(1.0, pe_cnt_cpu[i]) for i in range(NUM_ENT_PHASES)]
        if not critic_only:
            for pid in range(NUM_ENT_PHASES):
                if pe_cnt_cpu[pid] >= 64.0:
                    err = (pe_targets[pid] - pe_means[pid]) / max(0.05, pe_targets[pid])
                    pe_coef[pid] = float(np.clip(pe_coef[pid] + 0.0025 * np.clip(err, -1.5, 1.5), pe_lo[pid], pe_hi[pid]))

        # Polyak EMA update (1x per PPO update post-warmup)
        if ema_model is not None and not critic_only:
            ema_updates += 1
            d_ema = min(args.ema_decay, (ema_updates + 1.0) / (ema_updates + 10.0))
            with torch.no_grad():
                for pe_p, m_p in zip(ema_model.parameters(), model.parameters()):
                    pe_p.lerp_(m_p, 1.0 - d_ema)

        t_opt = time.perf_counter() - t_opt0
        sps = batch_size / max(1e-6, t_roll + t_opt)

        # Log row
        wr_roll = float(np.mean(recent_wins)) if recent_wins else 0.0
        fwr_roll = float(np.mean(recent_front_wins)) if recent_front_wins else 0.0
        pr_roll = float(np.mean(recent_progs)) if recent_progs else 0.0
        fl_roll = float(np.mean(recent_floors)) if recent_floors else 0.0
        ln_roll = float(np.mean(recent_lens)) if recent_lens else 0.0
        fz_roll = float(np.mean(recent_fizzles)) if recent_fizzles else 0.0
        el_roll = float(np.mean(recent_elites)) if recent_elites else 0.0
        sm_rat = sum(recent_smith_num) / max(1, sum(recent_smith_den))

        pg_m = acc_cpu[0] / max(1, n_steps_opt)
        vf_m = acc_cpu[1] / max(1, n_steps_opt)
        wb_m = acc_cpu[2] / max(1, n_wb_steps) if n_wb_steps > 0 else 0.0
        aux_m = acc_cpu[3] / max(1, n_steps_opt)
        sil_m = acc_cpu[4] / max(1, n_sil_steps) if n_sil_steps > 0 else 0.0
        kl_m = acc_cpu[5] / max(1, n_steps_opt)
        clp_m = acc_cpu[6] / max(1, n_steps_opt)
        ent_m = acc_cpu[7] / max(1, n_steps_opt)
        agn_m = acc_cpu[8] / max(1, n_steps_opt)
        cgn_m = acc_cpu[9] / max(1, n_steps_opt)
        ei_m = acc_cpu[10] / max(1, n_ei_steps) if n_ei_steps > 0 else 0.0
        st_m = acc_cpu[11] / max(1, n_strat_steps) if n_strat_steps > 0 else 0.0

        if upd == 1 or upd % args.log_every == 0 or upd == total_updates:
            pe_str = "/".join(f"{x:.2f}" for x in pe_means)
            fr_str = f" fwr={fwr_roll:.3f}({len(env._front_q_act2)}/{len(env._front_q_act3)})" if args.frontier_frac > 0.0 else ""
            ei_str = f" ei={ei_m:.3f}({ei_buf.size},+{ei_stats['accepted']}/{ei_stats['searched']})" if args.ei_states > 0 else ""
            st_str = f" sr={st_m:+.3f}({strat_buf.size})" if args.strat_rloo_coef > 0.0 else ""
            print(
                f"[PPO {upd:4d}/{total_updates}] step={global_step:9,d} | "
                f"wr={wr_roll:.3f}{fr_str} prg={pr_roll:.3f} flr={fl_roll:4.1f} len={ln_roll:4.0f} | "
                f"pg={pg_m:+.4f} vf={vf_m:.4f} wb={wb_m:.3f} ev={ev:.3f} kl={kl_m:.4f} "
                f"agn={agn_m:.2f} cgn={cgn_m:.2f} aux={aux_m:.3f} sil={sil_m:.3f}({sil_buf.size}){ei_str}{st_str} "
                f"ent={ent_m:.3f} pe={pe_str} | fiz={fz_roll:.2f} elt={el_roll:.2f} sm={sm_rat:.2f} "
                f"| lr={lr_now:.1e} {sps:,.0f}sps ({t_roll:.1f}+{t_opt:.1f}s)"
            )

        rec = {
            "upd": upd, "step": global_step, "elapsed_m": round((time.perf_counter() - t_start) / 60.0, 2),
            "wr_roll": round(wr_roll, 4), "prog_roll": round(pr_roll, 4), "floor_roll": round(fl_roll, 2),
            "len_roll": round(ln_roll, 1), "pg": round(pg_m, 5), "vf": round(vf_m, 5), "wb": round(wb_m, 4),
            "ev": round(ev, 4), "kl": round(kl_m, 5), "clip": round(clp_m, 4), "aux": round(aux_m, 4),
            "sil": round(sil_m, 4), "sil_n": sil_buf.size, "out_n": outcome_buf.size,
            "ei": round(ei_m, 4), "ei_n": ei_buf.size, "ei_acc": ei_stats["accepted"], "ei_t": round(ei_stats["time_s"], 2),
            "ent": round(ent_m, 4), "pe": [round(x, 3) for x in pe_means], "pe_coef": [round(x, 5) for x in pe_coef],
            "agn": round(agn_m, 3), "cgn": round(cgn_m, 3), "fiz": round(fz_roll, 3),
            "elt": round(el_roll, 3), "smith_ratio": round(sm_rat, 3), "lr": lr_now, "sps": round(sps, 1),
        }

        # Periodic fast greedy evaluation on dev set!
        do_eval = (args.eval_every > 0 and upd % args.eval_every == 0) or (upd == total_updates)
        if do_eval:
            ev_res = evaluate_policy(
                model, dev_games, device,
                batch_size=min(128, len(dev_games)), threads=args.threads,
                greedy=True, amp_dtype=amp_dtype if use_amp else None, dll=args.dll, autopsy=True,
            )
            last_eval_res = ev_res
            print("  >>> " + format_eval_line(f"{dev_tag} @ {global_step:,}", ev_res))
            rec["dev_wr"] = round(ev_res["win_rate"], 4)
            rec["dev_prog"] = round(ev_res["mean_progress"], 4)
            rec["dev_floor"] = round(ev_res["mean_floor"], 2)

            meta = {
                "upd": upd, "step": global_step, "ascension": args.ascension,
                "dev_wr": ev_res["win_rate"], "dev_prog": ev_res["mean_progress"],
                "dev_tag": dev_tag, "seed_epoch": args.seed_epoch,
            }
            save_checkpoint(os.path.join(args.save_dir, "latest.pt"), model, actor_opt, critic_opt, meta)

            score = ev_res["win_rate"] + 0.001 * ev_res["mean_progress"]
            if score > best_dev_score:
                best_dev_score = score
                best_dev_wr = ev_res["win_rate"]
                best_dev_prog = ev_res["mean_progress"]
                best_p = os.path.join(args.save_dir, "best.pt")
                save_checkpoint(best_p, model, actor_opt, critic_opt, meta)
                save_checkpoint(os.path.join(args.save_dir, "best_w.pt"), model, None, None, meta, weights_only=True)
                if args.live_best_path:
                    save_checkpoint(args.live_best_path, model, None, None, meta, weights_only=True)
                print(f"  >>> Saved new best.pt (dev wr={best_dev_wr:.4f}, prog={best_dev_prog:.4f})")

            # Early stop only after min_early_stop_frac AND strong CI95 (Balatro v4.3 fix!)
            if (
                args.dev_stop_wr > 0.0
                and frac >= args.min_early_stop_frac
                and ev_res["win_rate"] >= args.dev_stop_wr
                and ev_res["win_ci95"][0] >= args.dev_stop_ci_lo
            ):
                print(f"[FOOL-V5] Early stop met at frac={frac:.2f}: dev wr={ev_res['win_rate']:.4f} CI_lo={ev_res['win_ci95'][0]:.4f}")
                with open(metrics_path, "a", encoding="utf-8") as mf:
                    mf.write(json.dumps(rec) + "\n")
                break

        with open(metrics_path, "a", encoding="utf-8") as mf:
            mf.write(json.dumps(rec) + "\n")

    # Always save final latest.pt and ema.pt
    final_meta = {
        "upd": upd, "step": global_step, "ascension": args.ascension,
        "best_dev_wr": best_dev_wr, "best_dev_prog": best_dev_prog,
        "seed_epoch": args.seed_epoch,
    }
    save_checkpoint(os.path.join(args.save_dir, "latest.pt"), model, actor_opt, critic_opt, final_meta)
    save_checkpoint(os.path.join(args.save_dir, "latest_w.pt"), model, None, None, final_meta, weights_only=True)
    if ema_model is not None and ema_updates >= 5:
        save_checkpoint(os.path.join(args.save_dir, "ema.pt"), ema_model, None, None, {**final_meta, "ema_updates": ema_updates}, weights_only=True)
        print(f"[FOOL-V5] Saved ema.pt (ema_updates={ema_updates})")

    if ei_runner is not None:
        ei_runner.clear_pending()
    env.close()
    return {
        "best_dev_wr": best_dev_wr,
        "best_dev_prog": best_dev_prog,
        "global_step": global_step,
        "last_eval": last_eval_res,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Fool RL v5 PPO Trainer")
    p.add_argument("--save-dir", required=True)
    p.add_argument("--ascension", type=int, default=0)
    p.add_argument("--replay-ascension", type=int, default=None)
    p.add_argument("--replay-frac", type=float, default=0.0)
    p.add_argument("--frontier-frac", type=float, default=0.0)
    p.add_argument("--resume", default=None)
    p.add_argument("--keep-optim", action="store_true")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--seed-epoch", type=int, default=1)
    p.add_argument("--dll", default=None)

    # Env & batch
    p.add_argument("--num-envs", type=int, default=512)
    p.add_argument("--group-size", type=int, default=8)
    p.add_argument("--rollout-len", type=int, default=128)
    p.add_argument("--minibatch-size", type=int, default=4096)
    p.add_argument("--ppo-epochs", type=int, default=3)
    p.add_argument("--threads", type=int, default=12)
    p.add_argument("--step-cap", type=int, default=2000)
    p.add_argument("--total-steps", type=int, default=30_000_000)
    p.add_argument("--max-minutes", type=float, default=0.0)

    # Model
    p.add_argument("--d-model", type=int, default=256)
    p.add_argument("--num-heads", type=int, default=8)
    p.add_argument("--entity-layers", type=int, default=2)
    p.add_argument("--cand-layers", type=int, default=2)
    p.add_argument("--logit-softcap", type=float, default=15.0)
    p.add_argument("--no-effects", action="store_true")
    p.add_argument("--no-deck-bag", action="store_true")

    # RL hyperparams
    p.add_argument("--lr", type=float, default=2.5e-4)
    p.add_argument("--lr-min", type=float, default=3.0e-5)
    p.add_argument("--critic-lr-mult", type=float, default=1.5)
    p.add_argument("--weight-decay", type=float, default=1e-4)
    p.add_argument("--gamma", type=float, default=0.9995)
    p.add_argument("--gae-lambda", type=float, default=0.98)
    p.add_argument("--clip-coef", type=float, default=0.18)
    p.add_argument("--actor-max-grad-norm", type=float, default=0.5)
    p.add_argument("--critic-max-grad-norm", type=float, default=1.0)
    p.add_argument("--critic-warmup-updates", type=int, default=3)

    # Rewards (v5.5 Win-Dominant + Strictly-Monotone Act 3 Boss Damage Credit!)
    p.add_argument("--win-reward", type=float, default=100.0)
    p.add_argument("--act1-boss-bonus", type=float, default=4.0)
    p.add_argument("--act2-boss-bonus", type=float, default=10.0)
    p.add_argument("--act3-boss1-bonus", type=float, default=16.0)
    p.add_argument("--act3-boss-dmg-bonus", type=float, default=12.0)
    p.add_argument("--floor-reward", type=float, default=0.45)
    p.add_argument("--elite-bonus", type=float, default=0.70)
    p.add_argument("--shoot-fizzle-penalty", type=float, default=-0.10)
    p.add_argument("--reward-scale", type=float, default=0.025)

    # Dual-Critic, GRPO, Full-Horizon Strat RLOO, SIL, Aux, Online Combat EI, Entropy, IS, EMA
    p.add_argument("--win-bce-coef", type=float, default=0.30)
    p.add_argument("--outcome-cap", type=int, default=24576)
    p.add_argument("--outcome-keep-prob", type=float, default=0.25)
    p.add_argument("--grpo-coef", type=float, default=0.18)
    p.add_argument("--strat-rloo-coef", type=float, default=0.25)
    p.add_argument("--strat-cap", type=int, default=8192)
    p.add_argument("--strat-mb-size", type=int, default=512)
    p.add_argument("--sil-coef", type=float, default=0.020)
    p.add_argument("--sil-cap", type=int, default=32768)
    p.add_argument("--sil-late-boost", type=float, default=1.8)
    p.add_argument("--sil-bootstrap-bosses", type=int, default=0)
    p.add_argument("--ei-states", type=int, default=8)
    p.add_argument("--ei-k", type=int, default=4)
    p.add_argument("--ei-r", type=int, default=4)
    p.add_argument("--ei-max-steps", type=int, default=100)
    p.add_argument("--ei-every", type=int, default=1)
    p.add_argument("--ei-coef", type=float, default=0.18)
    p.add_argument("--ei-mix", type=float, default=0.55)
    p.add_argument("--ei-shrink", type=float, default=0.50)
    p.add_argument("--ei-cap", type=int, default=2048)
    p.add_argument("--ei-mb-size", type=int, default=128)
    p.add_argument("--ei-min-buf", type=int, default=32)
    p.add_argument("--target-kl", type=float, default=0.025)
    p.add_argument("--aux-coef", type=float, default=0.05)
    p.add_argument("--aux-mb-size", type=int, default=384)
    p.add_argument("--aux-buf-every", type=int, default=2)
    p.add_argument("--frame-cap", type=int, default=1000)
    p.add_argument("--phase-ent-targets", default="0.55,0.65,0.45,0.65,0.55")
    p.add_argument("--phase-ent-end-scale", type=float, default=1.0)
    p.add_argument("--rare-eps", type=float, default=0.05)
    p.add_argument("--rare-skip-eps", type=float, default=0.0)
    p.add_argument("--rare-relic-eps", type=float, default=0.0)
    p.add_argument("--rare-power-eps", type=float, default=0.0)
    p.add_argument("--rare-rare-eps", type=float, default=0.0)
    p.add_argument("--rare-play-power-eps", type=float, default=0.0)
    p.add_argument("--rare-decay-frac", type=float, default=1.0)
    p.add_argument("--ema-decay", type=float, default=0.992)

    # Speed & eval
    p.add_argument("--no-amp", action="store_true")
    p.add_argument("--compile", action="store_true")
    p.add_argument("--log-every", type=int, default=2)
    p.add_argument("--eval-every", type=int, default=25)
    p.add_argument("--dev-seedset", default=None)
    p.add_argument("--dev-games", type=int, default=128)
    p.add_argument("--dev-stop-wr", type=float, default=0.0)
    p.add_argument("--dev-stop-ci-lo", type=float, default=0.55)
    p.add_argument("--min-early-stop-frac", type=float, default=0.50)
    p.add_argument("--live-best-path", default=None)
    return p


def main():
    args = build_arg_parser().parse_args()
    train(args)


if __name__ == "__main__":
    main()
