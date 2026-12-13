"""Same-Seed Group VecEnv wrapper with warmed StartPool rotation and win-aligned Fool rewards.

Key design choices (adapted from hack-balatro v4.3 for STS2 Fool):
  1. Same-Seed Group RLOO/GRPO (G=8): N = num_groups * G slots. Each group shares
     its seed sequence (seed(g, gen=0, 1, 2, ...)) with zero idle waiting: when a slot
     finishes gen k, it immediately starts gen k+1 while slower siblings finish gen k.
  2. Amortized 8x NewRun: each seed entry is warmed in parallel batches and cloned
     by all G=8 siblings, then released from StartPool once all G siblings finish it.
  3. Zero-Inversion Monotone Reward:
     - Win = +40.0 raw (+1.0 after reward_scale=0.025)
     - Act 1 / Act 2 / Act 3-Boss-1 clear bonuses = +3.0 / +6.0 / +8.0 raw (ONLY on kill!)
     - Floor advance = +0.25 raw, Elite clear = +0.50 raw
     - Loss = -2.0 - 1.5 * max(0, 3 - act_1based) + loss-only potion/gold hoard penalties
     - Zero AcqShaping, zero death-only boss_hp_bonus!
  4. Dynamic mixed-ascension / replay assignment per seed group (apples-to-apples RLOO).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import glob
import json
import os
import numpy as np

from sts2vec import VecEnv, PoolSpec, FreshEntry, FLOOR_STEP_CAP
from .pack import ObsPacker, MAX_CANDS


@dataclass
class RewardConfig:
    # v5.5 Win-Dominant + Strictly-Monotone Act 3 Boss Credit Scale:
    # Act1Clear (~0.29) -> Act2Clear (~0.72) -> Act3Boss1 (~1.29) -> Win (~3.79)
    # Winning (+2.50 bonus) strictly crushes Act 1/2 floor-farming (+0.011/floor) so long-term
    # Power drafting & deck discipline strictly dominate Act-1 common-attack bloat!
    win_reward: float = 100.0
    act1_boss_bonus: float = 4.0
    act2_boss_bonus: float = 10.0
    act3_boss1_bonus: float = 16.0
    act3_boss_dmg_bonus: float = 12.0     # death-only partial credit in Act 3 Boss (max +0.30 << +2.50 Win, zero inversion!)
    floor_reward: float = 0.45
    elite_bonus: float = 0.70
    loss_base_penalty: float = 0.0
    loss_early_act_penalty: float = 0.0
    potion_hoard_penalty: float = -0.40   # mild loss-only penalty (+ includes mid-combat discards to prevent DiscardPotion exploit!)
    gold_hoard_scale: float = -0.010      # * clamp(gold - 100, 0, 250) on Act 2+ death (loss-only)
    shoot_fizzle_penalty: float = -0.10   # tiny exact no-op penalty strictly on 0-arrow Shoot fizzles (-0.0025 scaled)
    trunc_penalty: float = -8.0
    reward_scale: float = 0.025           # scales win +100.0 -> +2.50, floor +0.45 -> +0.01125


def load_forbidden_seeds(seedsets_dir: str | None = None) -> set[str]:
    """Load all frozen eval/dev/ab/test seed strings to guarantee zero train/test overlap."""
    out: set[str] = set()
    if seedsets_dir is None:
        here = os.path.dirname(os.path.abspath(__file__))
        seedsets_dir = os.path.normpath(os.path.join(here, "..", "..", "eval", "seedsets"))
    if not os.path.isdir(seedsets_dir):
        return out
    for path in glob.glob(os.path.join(seedsets_dir, "*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for g in data.get("games", ()):
                s = g.get("seed")
                if isinstance(s, str):
                    out.add(s)
        except Exception:
            pass
    return out


def compute_protocol_progress(win: bool, act_idx_0based: int, act_floor: int, act_rooms: int, ascension: int) -> float:
    """Exact STS2 bench protocol v0.2 progress metric in [0, 1]."""
    if win:
        return 1.0
    act1 = max(1, int(act_idx_0based) + 1)
    if act_rooms <= 0:
        default_rooms = {1: 17, 2: 16, 3: 16 if ascension >= 10 else 15}
        L = default_rooms.get(act1, 16)
    else:
        L = int(act_rooms)
    cleared = max(0, int(act_floor) - 1)
    return ((act1 - 1) + min(cleared, L - 1) / float(L)) / 3.0


class FoolGroupVecEnv:
    """High-throughput Same-Seed Group Vectorized Environment for STS2 Fool."""

    def __init__(
        self,
        num_envs: int = 512,
        *,
        group_size: int = 8,
        ascension: int = 0,
        replay_ascension: int | None = None,
        replay_frac: float = 0.0,
        frontier_frac: float = 0.0,
        frontier_act3_prob: float = 0.70,
        ei_scratch_slots: int = 0,
        seed_epoch: int = 1,
        threads: int = 12,
        step_cap: int = 2000,
        floor_step_cap: int = FLOOR_STEP_CAP,
        macros: str = "all",
        reward_cfg: RewardConfig | None = None,
        max_cands: int = MAX_CANDS,
        dll: str | os.PathLike | None = None,
        seedsets_dir: str | None = None,
    ):
        if num_envs % group_size != 0:
            raise ValueError(f"num_envs ({num_envs}) must be divisible by group_size ({group_size})")
        self.num_envs = int(num_envs)
        self.group_size = int(group_size)
        self.num_groups = self.num_envs // self.group_size
        self.ascension = int(ascension)
        self.replay_ascension = int(replay_ascension) if replay_ascension is not None else None
        self.replay_frac = float(replay_frac)
        self.frontier_frac = float(max(0.0, min(0.50, frontier_frac)))
        self.frontier_act3_prob = float(max(0.0, min(1.0, frontier_act3_prob)))
        self.seed_epoch = int(seed_epoch)
        self.reward_cfg = reward_cfg or RewardConfig()
        self.forbidden_seeds = load_forbidden_seeds(seedsets_dir)

        # Assign per-group ascension & Frontier Snapshot groups (strictly apples-to-apples G=8 RLOO!)
        # Layout: [regular Floor-1 target groups | frontier snapshot groups | replay lower-asc groups]
        self.group_asc = np.full(self.num_groups, self.ascension, dtype=np.int32)
        self.group_is_replay = np.zeros(self.num_groups, dtype=bool)
        self.group_is_frontier = np.zeros(self.num_groups, dtype=bool)
        n_rep = 0
        if self.replay_ascension is not None and self.replay_ascension != self.ascension and self.replay_frac > 0.0:
            n_rep = max(1, int(round(self.num_groups * self.replay_frac)))
            n_rep = min(n_rep, max(0, self.num_groups - 2))
            if n_rep > 0:
                self.group_asc[self.num_groups - n_rep :] = self.replay_ascension
                self.group_is_replay[self.num_groups - n_rep :] = True
        avail_for_front = self.num_groups - n_rep
        if self.frontier_frac > 0.0 and avail_for_front >= 2:
            n_front = max(1, int(round(self.num_groups * self.frontier_frac)))
            n_front = min(n_front, avail_for_front // 2)  # keep >= 50% Floor-1 target runs!
            f_end = self.num_groups - n_rep
            self.group_is_frontier[f_end - n_front : f_end] = True

        self.slot_group = np.repeat(np.arange(self.num_groups, dtype=np.int32), self.group_size)
        self.slot_asc = self.group_asc[self.slot_group]
        self.slot_is_replay = self.group_is_replay[self.slot_group]
        self.slot_is_frontier = self.group_is_frontier[self.slot_group]

        # Empty initial PoolSpec (we manage warmed StartPool entries explicitly!)
        # Optional EI scratch suffix lives in slots [num_envs .. num_envs + ei_scratch_slots - 1]
        self.ei_scratch_slots = int(max(0, ei_scratch_slots))
        self.total_vec_slots = self.num_envs + self.ei_scratch_slots
        self.ei_start = self.num_envs
        self._main_mask = np.zeros(self.total_vec_slots, dtype=bool)
        self._main_mask[: self.num_envs] = True
        self._full_acts = np.zeros(self.total_vec_slots, dtype=np.int32)
        self._full_reset_mask = np.zeros(self.total_vec_slots, dtype=bool)
        self._full_reset_ids = np.full(self.total_vec_slots, -1, dtype=np.int32)

        self.env = VecEnv(
            self.total_vec_slots,
            threads=threads,
            step_cap=step_cap,
            auto_reset=False,  # explicit group-seed reset on finished slots!
            pool=PoolSpec(count=0),
            pool_cache=4096,
            fast_path=True,
            floor_step_cap=floor_step_cap,
            macros=macros,
            dll=dll,
        )
        self.schema = self.env.schema
        self.packer = ObsPacker(self.schema, max_cands=max_cands)

        # Seed / pool management + strict pool-entry refcounting (supports Frontier Snapshots with zero leaks!)
        self._seed_counter = 0
        self._warm_queues: dict[int, deque[tuple[int, int]]] = {}  # asc -> deque[(seed_uid, pool_entry_id)]
        self._group_gen_entries: list[dict[int, tuple[int, int, bool]]] = [{} for _ in range(self.num_groups)]
        self._group_gen_rem: list[dict[int, int]] = [{} for _ in range(self.num_groups)]
        self._slot_gen = np.zeros(self.num_envs, dtype=np.int32)
        self._slot_seed_uid = np.zeros(self.num_envs, dtype=np.int64)
        self._slot_ep_is_frontier = np.zeros(self.num_envs, dtype=bool)
        self._eid_ref: dict[int, int] = {}
        self._pending_release: list[int] = []

        # Frontier Snapshot Curriculum pools (bounded rolling legal Act 2/3 snapshots from current policy!)
        self._front_cap = 64
        self._front_q_act2: deque[tuple[int, int]] = deque()  # (snap_uid, pool_eid)
        self._front_q_act3: deque[tuple[int, int]] = deque()
        self._snap_counter = 0
        self._snap_use_counter = 0
        self._front_rng = np.random.default_rng(self.seed_epoch * 1337 + self.ascension * 17 + 7)
        self.frontier_harvested_act2 = 0
        self.frontier_harvested_act3 = 0

        # Per-slot tracking for monotone reward deltas & episode telemetry
        self._prev_floor = np.ones(self.num_envs, dtype=np.int32)
        self._prev_act = np.zeros(self.num_envs, dtype=np.int32)
        self._prev_act_floor = np.ones(self.num_envs, dtype=np.int32)
        self._prev_act_rooms = np.full(self.num_envs, 17, dtype=np.int32)
        self._prev_bosses = np.zeros(self.num_envs, dtype=np.int32)
        self._prev_combats = np.zeros(self.num_envs, dtype=np.int32)
        self._prev_is_elite = np.zeros(self.num_envs, dtype=bool)
        self._prev_in_boss = np.zeros(self.num_envs, dtype=bool)
        self._prev_is_combat = np.zeros(self.num_envs, dtype=bool)
        self._prev_usable_pots = np.zeros(self.num_envs, dtype=np.int32)
        self._prev_gold = np.full(self.num_envs, 99, dtype=np.int32)
        self._ep_return_raw = np.zeros(self.num_envs, dtype=np.float32)
        self._ep_elites = np.zeros(self.num_envs, dtype=np.int32)
        self._ep_smiths = np.zeros(self.num_envs, dtype=np.int32)
        self._ep_heals = np.zeros(self.num_envs, dtype=np.int32)
        self._ep_removals = np.zeros(self.num_envs, dtype=np.int32)
        self._ep_shoot_fizzles = np.zeros(self.num_envs, dtype=np.int32)
        self._combat_pot_discards = np.zeros(self.num_envs, dtype=np.int32)
        self._last_step_fizzle = np.zeros(self.num_envs, dtype=np.float32)
        self._prev_a3_boss_hp = np.zeros(self.num_envs, dtype=np.float32)
        self._ep_a3_boss_dmg = np.zeros(self.num_envs, dtype=np.float32)

        # Lookup column indices
        self._gi = self.schema.cols("global_i")
        self._le = self.schema.cols("last_episode")
        self._aux_c = self.schema.cols("aux")
        self._raw_obs: dict[str, np.ndarray] | None = None

    def set_ascension_mix(self, target_asc: int, replay_asc: int | None = None, replay_frac: float = 0.0) -> None:
        """Dynamically update per-group ascension schedule (takes effect on next newly assigned group seeds)."""
        self.ascension = int(target_asc)
        self.replay_ascension = int(replay_asc) if replay_asc is not None else None
        self.replay_frac = float(replay_frac)
        self.group_asc[:] = self.ascension
        self.group_is_replay[:] = False
        if self.replay_ascension is not None and self.replay_ascension != self.ascension and self.replay_frac > 0.0:
            n_rep = max(1, int(round(self.num_groups * self.replay_frac)))
            n_rep = min(n_rep, self.num_groups - 1)
            self.group_asc[self.num_groups - n_rep :] = self.replay_ascension
            self.group_is_replay[self.num_groups - n_rep :] = True
        self.slot_asc = self.group_asc[self.slot_group]
        self.slot_is_replay = self.group_is_replay[self.slot_group]

    def _refill_warm_queue(self, asc: int, count: int = 64) -> None:
        q = self._warm_queues.setdefault(asc, deque())
        added: list[tuple[int, int]] = []
        for _ in range(count):
            while True:
                self._seed_counter += 1
                uid = (self.seed_epoch * 100_000_000) + (asc * 1_000_000) + self._seed_counter
                seed_str = f"F5E{self.seed_epoch}A{asc}S{self._seed_counter}"
                if seed_str not in self.forbidden_seeds:
                    break
            eid = self.env.pool.add_fresh("FOOL", seed=seed_str, ascension=asc, content="ported_only")
            added.append((uid, eid))
        self.env.pool.warm()
        q.extend(added)

    def _inc_eid_ref(self, eid: int) -> None:
        self._eid_ref[eid] = self._eid_ref.get(eid, 0) + 1

    def _dec_eid_ref(self, eid: int) -> None:
        r = self._eid_ref.get(eid, 0) - 1
        if r <= 0:
            self._eid_ref.pop(eid, None)
            self._pending_release.append(eid)
        else:
            self._eid_ref[eid] = r

    def _push_frontier_snapshot(self, slot_i: int, tier: int) -> None:
        """Capture legal live mid-run state into bounded Frontier Snapshot queue (tier 2=Act2/Boss, 3=Act3/Boss)."""
        q = self._front_q_act3 if tier >= 3 else self._front_q_act2
        snap_eid = int(self.env.snapshot(slot_i))
        self._snap_counter += 1
        snap_uid = (self.seed_epoch * 100_000_000) + 90_000_000 + self._snap_counter
        self._inc_eid_ref(snap_eid)
        q.append((snap_uid, snap_eid))
        if tier >= 3:
            self.frontier_harvested_act3 += 1
        else:
            self.frontier_harvested_act2 += 1
        while len(q) > self._front_cap:
            _, ev_eid = q.popleft()
            self._dec_eid_ref(ev_eid)

    def _get_group_entry(self, g: int, gen: int) -> tuple[int, int, bool]:
        entries = self._group_gen_entries[g]
        if gen in entries:
            return entries[gen]
        # Frontier groups pull from live Act 2/3 snapshots when available!
        if self.group_is_frontier[g] and (self._front_q_act3 or self._front_q_act2):
            use_a3 = bool(self._front_q_act3) and ((not self._front_q_act2) or (float(self._front_rng.random()) < self.frontier_act3_prob))
            q_f = self._front_q_act3 if use_a3 else self._front_q_act2
            pick_i = int(self._front_rng.integers(0, len(q_f)))
            snap_uid, snap_eid = q_f[pick_i]
            self._inc_eid_ref(snap_eid)
            self._snap_use_counter += 1
            # Unique seed_uid per group-generation so G=8 siblings get an isolated RLOO group!
            gen_uid = (snap_uid * 10000) + (self._snap_use_counter % 10000)
            entries[gen] = (gen_uid, snap_eid, True)
            self._group_gen_rem[g][gen] = self.group_size
            return gen_uid, snap_eid, True

        asc = int(self.group_asc[g])
        q = self._warm_queues.setdefault(asc, deque())
        if not q:
            batch = max(64, self.num_groups)
            self._refill_warm_queue(asc, count=batch)
        uid, eid = q.popleft()
        self._inc_eid_ref(eid)
        entries[gen] = (uid, eid, False)
        self._group_gen_rem[g][gen] = self.group_size
        return uid, eid, False

    def _sync_slot_trackers(self, obs: dict[str, np.ndarray], mask: np.ndarray | None = None) -> None:
        gi = obs["global_i"]
        aux = obs["aux"]
        map_nodes = obs["map_nodes"]
        potions = obs["potions"]
        ar = np.arange(self.num_envs) if mask is None else np.flatnonzero(mask)
        if ar.size == 0:
            return
        self._prev_floor[ar] = gi[ar, 5]
        self._prev_act[ar] = gi[ar, 3]
        self._prev_act_floor[ar] = gi[ar, 6]
        self._prev_act_rooms[ar] = np.maximum(aux[ar, 13].astype(np.int32), 1)
        self._prev_bosses[ar] = aux[ar, 5].astype(np.int32)
        self._prev_combats[ar] = aux[ar, 6].astype(np.int32)
        r = np.clip(gi[ar, 7], 0, 17)
        c = np.clip(gi[ar, 8], 0, 6)
        has_c = (gi[ar, 7] >= 0) & (gi[ar, 8] >= 0)
        rtype = np.where(has_c, map_nodes[ar, r, c, 0], 0)
        self._prev_is_elite[ar] = (rtype == 6)
        self._prev_in_boss[ar] = (rtype == 7)
        self._prev_is_combat[ar] = (gi[ar, 57] != 0)
        self._prev_usable_pots[ar] = (potions[ar, :4, 1] > 0).sum(axis=1)
        self._prev_gold[ar] = gi[ar, 11]
        en_ar = obs["enemies"][ar]
        en_hp_ar = np.where(en_ar[:, :, 0] > 0, np.maximum(0, en_ar[:, :, 3]), 0).sum(axis=1).astype(np.float32)
        in_a3b_ar = (gi[ar, 3] == 2) & (rtype == 7) & (gi[ar, 57] != 0)
        self._prev_a3_boss_hp[ar] = np.where(in_a3b_ar, en_hp_ar, 0.0)

    def reset(self) -> dict[str, np.ndarray]:
        """Reset all N slots to initial group-shared seeds and return raw obs."""
        # Pre-warm enough entries for all groups
        for asc in np.unique(self.group_asc):
            n_g = int((self.group_asc == asc).sum())
            self._refill_warm_queue(int(asc), count=max(64, n_g * 2))

        start_ids = np.empty(self.num_envs, dtype=np.int32)
        self._slot_gen[:] = 0
        for g in range(self.num_groups):
            self._group_gen_entries[g].clear()
            self._group_gen_rem[g].clear()
            uid, eid, is_fr = self._get_group_entry(g, 0)
            s0 = g * self.group_size
            s1 = s0 + self.group_size
            start_ids[s0:s1] = eid
            self._slot_seed_uid[s0:s1] = uid
            self._slot_ep_is_frontier[s0:s1] = is_fr

        if self.ei_scratch_slots > 0:
            self._full_reset_ids.fill(-1)
            self._full_reset_ids[: self.num_envs] = start_ids
            raw_full = self.env.reset(mask=self._main_mask, start_ids=self._full_reset_ids)
            obs = {k: v[: self.num_envs] for k, v in raw_full.items()}
        else:
            obs = self.env.reset(mask=None, start_ids=start_ids)
        self._raw_obs = obs
        self._sync_slot_trackers(obs, None)
        self._ep_return_raw[:] = 0.0
        self._ep_elites[:] = 0
        self._ep_smiths[:] = 0
        self._ep_heals[:] = 0
        self._ep_removals[:] = 0
        self._ep_shoot_fizzles[:] = 0
        self._combat_pot_discards[:] = 0
        self._last_step_fizzle[:] = 0.0
        self._ep_a3_boss_dmg[:] = 0.0
        return obs

    def _record_action_telemetry(self, actions: np.ndarray) -> None:
        if self._raw_obs is None:
            return
        obs = self._raw_obs
        cand = obs["cand"]
        ar = np.arange(self.num_envs)
        a_safe = np.clip(actions, 0, cand.shape[1] - 1)
        kind = cand[ar, a_safe, 0]
        opt = cand[ar, a_safe, 6]
        cid = np.clip(cand[ar, a_safe, 7], 0, self.packer.n_cards - 1)

        # Shoot with 0 retrieved arrows fizzle!
        is_play = (kind == 0)
        arr_ret = obs["arrows"][:, 1]
        fizzle = is_play & (self.packer.tag_shoot[cid] > 0.5) & (arr_ret == 0)
        self._ep_shoot_fizzles += fizzle.astype(np.int32)
        self._last_step_fizzle = fizzle.astype(np.float32)

        # Anti-exploit: track mid-combat DiscardPotion so discarding cannot dodge potion_hoard_penalty!
        in_comb_now = obs["global_i"][:, 57] != 0
        self._combat_pot_discards += ((kind == 3) & in_comb_now).astype(np.int32)
        self._combat_pot_discards[~in_comb_now] = 0

        # Rest HEAL / SMITH
        is_rest = (kind == 11)
        if is_rest.any():
            r_idx = np.flatnonzero(is_rest)
            ropt = obs["rest"][r_idx, np.clip(opt[r_idx], 0, 8), 0]
            self._ep_heals[r_idx] += (ropt == self.packer.rest_heal_id).astype(np.int32)
            self._ep_smiths[r_idx] += (ropt == self.packer.rest_smith_id).astype(np.int32)

        # Shop Card Removal
        is_buy = (kind == 9)
        if is_buy.any():
            b_idx = np.flatnonzero(is_buy)
            scat = obs["shop"][b_idx, np.clip(opt[b_idx], 0, 13), 0]
            self._ep_removals[b_idx] += (scat == 3).astype(np.int32)

    def step(self, actions: np.ndarray):
        """Step all N slots, compute win-aligned rewards, and auto-reset finished slots on next group seed.

        Returns:
            obs: raw sts2vec obs dict (post-reset for finished slots)
            rewards: float32 [N] scaled rewards (raw * reward_scale)
            dones: bool [N]
            completed_eps: list of dicts describing every episode that ended on this step
        """
        self._record_action_telemetry(actions)
        if self.ei_scratch_slots > 0:
            self._full_acts[: self.num_envs] = actions
            raw_full, _raw_win_rew, term_f, trunc_f, status_f, info_f = self.env.step_masked(self._full_acts, self._main_mask)
            obs = {k: v[: self.num_envs] for k, v in raw_full.items()}
            term = term_f[: self.num_envs]
            trunc = trunc_f[: self.num_envs]
            le = info_f["last_episode"][: self.num_envs]
        else:
            obs, _raw_win_rew, term, trunc, status, info = self.env.step(actions)
            le = info["last_episode"]
        rc = self.reward_cfg

        term_b = term.astype(bool)
        trunc_b = trunc.astype(bool)
        dones = term_b | trunc_b

        gi = obs["global_i"]
        aux = obs["aux"]

        # Monotone step deltas for live (non-terminal) slots
        cur_floor = gi[:, 5]
        cur_bosses = aux[:, 5].astype(np.int32)
        cur_combats = aux[:, 6].astype(np.int32)

        raw_rew = np.zeros(self.num_envs, dtype=np.float32)
        live = ~dones

        # Exact 0-arrow Shoot no-op penalty (tiny, mathematically strictly dominated action!)
        if rc.shoot_fizzle_penalty != 0.0:
            raw_rew += self._last_step_fizzle * rc.shoot_fizzle_penalty

        # Accumulate cumulative Act 3 Boss HP stripped (counts multi-phase TestSubject 100+200+300=600 HP cleanly!)
        in_a3b_prev = live & (self._prev_act == 2) & self._prev_in_boss & self._prev_is_combat
        if in_a3b_prev.any():
            en_cur = obs["enemies"]
            cur_ehp = np.where(en_cur[:, :, 0] > 0, np.maximum(0, en_cur[:, :, 3]), 0).sum(axis=1).astype(np.float32)
            # Only accumulate positive drops (boss respawn raises cur_ehp > prev -> 0 delta, then strips next phase!)
            d_boss_dmg = np.where(in_a3b_prev & (self._prev_a3_boss_hp > 0.0), np.maximum(0.0, self._prev_a3_boss_hp - cur_ehp), 0.0)
            self._ep_a3_boss_dmg += d_boss_dmg

        # Floor delta
        d_floor = np.where(live, np.maximum(0, cur_floor - self._prev_floor), 0)
        raw_rew += d_floor.astype(np.float32) * rc.floor_reward

        # Boss clear bonuses (ONLY on boss victory!)
        d_boss = np.where(live, np.maximum(0, cur_bosses - self._prev_bosses), 0)
        if (d_boss > 0).any():
            b_idx = np.flatnonzero(d_boss > 0)
            for i in b_idx:
                pb = int(self._prev_bosses[i])
                cb = int(cur_bosses[i])
                for b_num in range(pb + 1, cb + 1):
                    if b_num == 1:
                        raw_rew[i] += rc.act1_boss_bonus
                    elif b_num == 2:
                        raw_rew[i] += rc.act2_boss_bonus
                    elif b_num >= 3:
                        raw_rew[i] += rc.act3_boss1_bonus

        # Elite combat clear bonus
        d_combat = np.where(live, np.maximum(0, cur_combats - self._prev_combats), 0)
        elite_won = (d_combat > 0) & self._prev_is_elite
        if elite_won.any():
            raw_rew += elite_won.astype(np.float32) * rc.elite_bonus
            self._ep_elites += elite_won.astype(np.int32)

        # Harvest legal mid-run Frontier Snapshots from regular Floor-1 target slots BEFORE updating _prev_*!
        if self.frontier_frac > 0.0:
            reg_live = live & (~self.slot_is_replay) & (~self._slot_ep_is_frontier)
            if reg_live.any():
                r_c = np.clip(gi[:, 7], 0, 17)
                c_c = np.clip(gi[:, 8], 0, 6)
                has_rc = (gi[:, 7] >= 0) & (gi[:, 8] >= 0)
                cur_rt = np.where(has_rc, obs["map_nodes"][np.arange(self.num_envs), r_c, c_c, 0], 0)
                cur_act = gi[:, 3]
                # Tier 3 (highest value): Act 2 Boss just killed (entering Act 3!) OR entering Act 3 Boss room!
                a3_trig = reg_live & (
                    ((self._prev_bosses < 2) & (cur_bosses >= 2))
                    | ((cur_act == 2) & (cur_rt == 7) & (~self._prev_in_boss))
                )
                for si in np.flatnonzero(a3_trig):
                    self._push_frontier_snapshot(int(si), tier=3)
                # Tier 2: Entering Act 2 Boss room, OR clearing Act 1 Boss (throttled once pool >= 32)
                a2_boss_trig = reg_live & (cur_act == 1) & (cur_rt == 7) & (~self._prev_in_boss) & (~a3_trig)
                for si in np.flatnonzero(a2_boss_trig):
                    self._push_frontier_snapshot(int(si), tier=2)
                if len(self._front_q_act2) < 32:
                    a1_clr_trig = reg_live & (self._prev_bosses < 1) & (cur_bosses >= 1) & (~a3_trig) & (~a2_boss_trig)
                    for si in np.flatnonzero(a1_clr_trig):
                        self._push_frontier_snapshot(int(si), tier=2)

        # Update live trackers
        self._ep_return_raw += raw_rew
        self._sync_slot_trackers(obs, live)

        # Process finished episodes
        completed_eps: list[dict] = []
        if dones.any():
            done_idx = np.flatnonzero(dones)
            reset_start_ids = np.full(self.num_envs, -1, dtype=np.int32)

            for i in done_idx:
                i = int(i)
                win = bool(le[i, self._le["win"]] != 0)
                ep_floor = int(le[i, self._le["floor"]])
                ep_act0 = int(le[i, self._le["act"]])
                ep_steps = int(le[i, self._le["steps"]])
                end_kind = int(le[i, self._le["end_kind"]])
                last_enc = int(le[i, self._le["last_encounter_id"]])
                asc_i = int(self.slot_asc[i])
                is_rep_i = bool(self.slot_is_replay[i])
                seed_uid = int(self._slot_seed_uid[i])
                bosses_i = int(self._prev_bosses[i]) + (1 if win else 0)

                if win:
                    term_r = rc.win_reward
                elif trunc_b[i]:
                    term_r = rc.trunc_penalty
                else:
                    act1 = max(1, ep_act0 + 1)
                    term_r = rc.loss_base_penalty + rc.loss_early_act_penalty * max(0, 3 - act1)
                    if self._prev_is_combat[i]:
                        eff_pots = min(4, int(self._prev_usable_pots[i]) + int(self._combat_pot_discards[i]))
                        if eff_pots > 0:
                            term_r += rc.potion_hoard_penalty * float(eff_pots)
                    if act1 >= 2 and self._prev_gold[i] > 100:
                        term_r += rc.gold_hoard_scale * float(min(250, max(0, int(self._prev_gold[i]) - 100)))
                    if ep_act0 == 2 and self._prev_in_boss[i] and self._ep_a3_boss_dmg[i] > 0.0 and rc.act3_boss_dmg_bonus > 0.0:
                        a3_dmg_f = min(1.0, float(self._ep_a3_boss_dmg[i]) / 600.0)
                        term_r += rc.act3_boss_dmg_bonus * a3_dmg_f

                raw_rew[i] += term_r
                tot_raw = float(self._ep_return_raw[i] + term_r)
                tot_scaled = tot_raw * rc.reward_scale

                # Compute exact protocol progress + extended progress (distinguishing Act 3 Boss 1 kill)
                act_f = int(self._prev_act_floor[i])
                act_r = int(self._prev_act_rooms[i])
                prog = compute_protocol_progress(win, ep_act0, act_f, act_r, asc_i)
                ext_prog = 1.0 if win else (0.985 if (asc_i >= 10 and bosses_i >= 3) else prog)
                a3_dmg_frac_ep = 1.0 if win else min(1.0, float(self._ep_a3_boss_dmg[i]) / 600.0)

                completed_eps.append({
                    "slot": i,
                    "seed_uid": seed_uid,
                    "ascension": asc_i,
                    "is_replay": is_rep_i,
                    "is_frontier": bool(self._slot_ep_is_frontier[i]),
                    "win": 1.0 if win else 0.0,
                    "progress": prog,
                    "ext_progress": ext_prog,
                    "a3_boss_dmg_frac": a3_dmg_frac_ep,
                    "ep_return": tot_scaled,
                    "floor": ep_floor,
                    "act": ep_act0 + 1,
                    "steps": ep_steps,
                    "bosses_killed": bosses_i,
                    "elites_won": int(self._ep_elites[i]),
                    "smiths": int(self._ep_smiths[i]),
                    "heals": int(self._ep_heals[i]),
                    "removals": int(self._ep_removals[i]),
                    "shoot_fizzles": int(self._ep_shoot_fizzles[i]),
                    "unused_pots_on_death": int(self._prev_usable_pots[i]) if (not win and self._prev_is_combat[i]) else 0,
                    "truncated": bool(trunc_b[i]),
                    "end_kind": end_kind,
                    "last_encounter_id": last_enc,
                })

                # Decrement remaining siblings on old generation; refcount-release StartPool entry when all G finish!
                g = int(self.slot_group[i])
                old_gen = int(self._slot_gen[i])
                rem = self._group_gen_rem[g].get(old_gen, 1) - 1
                if rem <= 0:
                    _, old_eid, _ = self._group_gen_entries[g].pop(old_gen, (0, -1, False))
                    self._group_gen_rem[g].pop(old_gen, None)
                    if old_eid >= 0:
                        self._dec_eid_ref(old_eid)
                else:
                    self._group_gen_rem[g][old_gen] = rem

                # Advance this slot immediately to gen + 1 (shared across all G siblings of group g!)
                new_gen = old_gen + 1
                self._slot_gen[i] = new_gen
                new_uid, new_eid, new_is_fr = self._get_group_entry(g, new_gen)
                self._slot_seed_uid[i] = new_uid
                self._slot_ep_is_frontier[i] = new_is_fr
                reset_start_ids[i] = new_eid

                # Reset episode accumulators
                self._ep_return_raw[i] = 0.0
                self._ep_elites[i] = 0
                self._ep_smiths[i] = 0
                self._ep_heals[i] = 0
                self._ep_removals[i] = 0
                self._ep_shoot_fizzles[i] = 0
                self._combat_pot_discards[i] = 0
                self._ep_a3_boss_dmg[i] = 0.0

            # Reset ONLY the finished slots onto their new group-shared seeds
            if self.ei_scratch_slots > 0:
                self._full_reset_mask.fill(False)
                self._full_reset_mask[: self.num_envs] = dones
                self._full_reset_ids.fill(-1)
                self._full_reset_ids[: self.num_envs] = reset_start_ids
                raw_full = self.env.reset(mask=self._full_reset_mask, start_ids=self._full_reset_ids)
                obs = {k: v[: self.num_envs] for k, v in raw_full.items()}
            else:
                obs = self.env.reset(mask=dones, start_ids=reset_start_ids)
            self._sync_slot_trackers(obs, dones)

            # Batch-release retired pool entries periodically (deduplicated safety)
            if len(self._pending_release) >= 32:
                rel_ids = list(dict.fromkeys(self._pending_release))
                self._pending_release.clear()
                self.env.pool.release(rel_ids)

        self._raw_obs = obs
        scaled_rew = raw_rew * rc.reward_scale
        return obs, scaled_rew, dones, completed_eps

    @property
    def current_seed_uids(self) -> np.ndarray:
        return self._slot_seed_uid

    @property
    def current_is_replay(self) -> np.ndarray:
        return self.slot_is_replay

    @property
    def current_bosses_killed(self) -> np.ndarray:
        return self._prev_bosses

    def close(self) -> None:
        self.env.close()
