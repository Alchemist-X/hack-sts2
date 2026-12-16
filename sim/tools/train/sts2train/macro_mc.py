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
    beh_logp: float
    old_val: float
    cum_r_before: float
    phi_hp: float = 0.0
    is_strategic: bool = True


@dataclass(slots=True)
class _ReadyMacro:
    obs: dict[str, np.ndarray]
    act: int
    old_logp: float
    beh_logp: float
    old_val: float
    g_true: float
    adv_mc: float
    won: float
    is_strategic: bool = True
    pg_weight: float = 1.0


class StrategicMacroSpec:
    """Schema-derived RunActionKind masks for surgical strategic-only counterfactual macro exploration.

    100% Free-Loot Shield:
      - NEVER perturbs ClaimReward (gold/relic/potion), OpenChest, TakeTreasureRelic, DiscardPotion,
        LeaveRestSite, LeaveEvent, PromptConfirm, or PromptCancel.
      - ONLY explores within the exact same genuine strategic decision group:
          1. CardDraft: TakeRewardCard / TakeRewardAlternative / PickRewardCard / RewardAlternative
             (+ ProceedRewards ONLY when NO ClaimReward is legal on screen -> explores card skipping!).
          2. Shop: BuyEntry (items + expanded CardRemoval macros!) / LeaveShop.
          3. RestSite: ChooseRestOption (HEAL + all expanded SMITH upgrades + RESTORE).
          4. Map: Travel.
          5. Event: ChooseEventOption.
          6. Prompt: PromptSelect (which card to upgrade/remove/transform).
    """

    def __init__(self, spec: ModelSpec) -> None:
        enums = getattr(spec, "enum_names", None) or {}
        cols = getattr(spec, "cols", None) or {}
        names = list(enums.get("RunActionKind") or ())
        self.kind_col = int((cols.get("cand") or {}).get("kind", 0))
        self.opt_col = int((cols.get("cand") or {}).get("option_index", 6))
        self.card_id_col = int((cols.get("cand") or {}).get("card_id", 7))
        self.num_cards = int((getattr(spec, "vocab", None) or {}).get("cards", 1024))
        self.rest_opt_col = int((cols.get("rest") or {}).get("option_id", 0))
        rest_names = list(enums.get("RestOption") or ())
        self.rest_smith_id = rest_names.index("SMITH") if "SMITH" in rest_names else -1
        self.rest_heal_id = rest_names.index("HEAL") if "HEAL" in rest_names else -1

        def _idx(nm: str) -> int:
            return names.index(nm) if nm in names else -1

        self.claim = _idx("ClaimReward")
        self.proceed = _idx("ProceedRewards")
        self.tcard = _idx("TakeRewardCard")
        self.talt = _idx("TakeRewardAlternative")
        self.pcard = _idx("PickRewardCard")
        self.ralt = _idx("RewardAlternative")
        self.buy = _idx("BuyEntry")
        self.leave_shop = _idx("LeaveShop")
        self.rest = _idx("ChooseRestOption")
        self.travel = _idx("Travel")
        self.event = _idx("ChooseEventOption")
        self.prompt_sel = _idx("PromptSelect")

        self.card_only_ids = tuple(i for i in (self.tcard, self.talt, self.pcard, self.ralt) if i >= 0)
        self.card_with_skip_ids = tuple(i for i in (self.tcard, self.talt, self.pcard, self.ralt, self.proceed) if i >= 0)
        self.shop_ids = tuple(i for i in (self.buy, self.leave_shop) if i >= 0)
        self.rest_ids = tuple(i for i in (self.rest,) if i >= 0)
        self.map_ids = tuple(i for i in (self.travel,) if i >= 0)
        self.event_ids = tuple(i for i in (self.event,) if i >= 0)
        self.prompt_ids = tuple(i for i in (self.prompt_sel,) if i >= 0)

        self.strategic_groups: tuple[tuple[int, ...], ...] = tuple(
            g for g in (self.shop_ids, self.rest_ids, self.map_ids, self.event_ids, self.prompt_ids) if g
        )
        # Fast lookup set of always-strategic action kinds (excluding ProceedRewards which is context-dependent)
        self.always_strategic = frozenset(
            self.card_only_ids + self.shop_ids + self.rest_ids + self.map_ids + self.event_ids + self.prompt_ids
        )
        # Compact GPU-ready lookup table: RunActionKind id -> group code (0=non-strategic, 1=card, 2=shop, 3=rest, 4=map, 5=event, 6=prompt)
        n_kinds = max(len(names), 32)
        lut = np.zeros(n_kinds, dtype=np.int64)
        for gid, grp in ((1, self.card_only_ids), (2, self.shop_ids), (3, self.rest_ids),
                         (4, self.map_ids), (5, self.event_ids), (6, self.prompt_ids)):
            for ki in grp:
                if 0 <= ki < n_kinds:
                    lut[ki] = gid
        self._lut_np = lut
        self._lut_cache: dict[torch.device, torch.Tensor] = {}

    def _lut_on(self, dev: torch.device) -> torch.Tensor:
        t = self._lut_cache.get(dev)
        if t is None:
            t = torch.as_tensor(self._lut_np, dtype=torch.long, device=dev)
            self._lut_cache[dev] = t
        return t

    def support_mask_batch_torch(
        self,
        ck: torch.Tensor,
        a_pi: torch.Tensor,
        legal: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Pure-GPU vectorized Free-Loot Shield + strategic peer mask (ZERO Python loops, ZERO GPU->CPU sync!).

        Args:
            ck: [M, C] int tensor of RunActionKind IDs.
            a_pi: [M] long tensor of policy-chosen candidate indices.
            legal: [M, C] bool tensor of legal candidates.
        Returns:
            (sup [M, C] bool strategic support mask, active [M] bool mask where |sup| >= 2).
        """
        dev = ck.device
        lut = self._lut_on(dev)
        K = lut.shape[0]
        C = ck.shape[1]
        ck_l = ck.long()
        ck_c = ck_l.clamp(0, K - 1)
        row_grp = lut[ck_c]
        chosen_kind = ck_l.gather(1, a_pi.long().clamp(0, max(0, C - 1)).unsqueeze(1)).squeeze(1)
        chosen_grp = lut[chosen_kind.clamp(0, K - 1)]

        has_claim = (legal & (ck_l == self.claim)).any(dim=1) if self.claim >= 0 else torch.zeros(ck.shape[0], dtype=torch.bool, device=dev)
        has_card = (legal & (row_grp == 1)).any(dim=1)
        is_proc_row = (ck_l == self.proceed) if self.proceed >= 0 else torch.zeros_like(legal)
        is_proc_chosen = (chosen_kind == self.proceed) if self.proceed >= 0 else torch.zeros(ck.shape[0], dtype=torch.bool, device=dev)

        m_card_claim = (has_card & has_claim & (chosen_grp == 1)).unsqueeze(1)
        m_card_skip = (has_card & (~has_claim) & ((chosen_grp == 1) | is_proc_chosen)).unsqueeze(1)
        m_other = ((~has_card) & (chosen_grp >= 2)).unsqueeze(1)

        sup_card_claim = legal & (row_grp == 1)
        sup_card_skip = legal & ((row_grp == 1) | is_proc_row)
        sup_other = legal & (row_grp == chosen_grp.unsqueeze(1))

        sup = (m_card_claim & sup_card_claim) | (m_card_skip & sup_card_skip) | (m_other & sup_other)
        active = sup.sum(dim=1) >= 2
        return sup, active

    def support_mask_row(self, kinds_row: np.ndarray, chosen_kind: int, legal_row: np.ndarray) -> np.ndarray | None:
        """Return bool mask of strategic peer candidates for one slot, or None if slot is free-loot / non-strategic."""
        # Card drafting (Rewards with TakeRewardCard/PickRewardCard, or CardReward):
        # If ClaimReward is still on screen and policy chose ClaimReward, NEVER perturb free loot!
        has_claim = (self.claim >= 0) and bool(np.any(legal_row & (kinds_row == self.claim)))
        has_card = bool(np.any(legal_row & np.isin(kinds_row, self.card_only_ids))) if self.card_only_ids else False
        if has_card:
            if chosen_kind == self.claim:
                return None
            if (not has_claim) and chosen_kind in self.card_with_skip_ids:
                m = legal_row & np.isin(kinds_row, self.card_with_skip_ids)
                return m if int(m.sum()) >= 2 else None
            if has_claim and chosen_kind in self.card_only_ids:
                m = legal_row & np.isin(kinds_row, self.card_only_ids)
                return m if int(m.sum()) >= 2 else None
            return None
        for grp in self.strategic_groups:
            if chosen_kind in grp:
                m = legal_row & np.isin(kinds_row, grp)
                return m if int(m.sum()) >= 2 else None
        return None

    def is_row_strategic(self, kinds_row: np.ndarray, cn: int, chosen_kind: int) -> bool:
        """True iff this non-combat decision is a genuine strategic choice (eligible for dedicated macro entropy)."""
        if chosen_kind in self.always_strategic:
            return True
        if self.proceed >= 0 and chosen_kind == self.proceed and self.card_only_ids:
            ks = kinds_row[:cn]
            has_claim = (self.claim >= 0) and bool(np.any(ks == self.claim))
            has_card = bool(np.any(self._lut_np[np.clip(ks, 0, len(self._lut_np) - 1)] == 1))
            return has_card and (not has_claim)
        return False


def sample_macro_counterfactual(
    logits: torch.Tensor,
    a_pi: torch.Tensor,
    logp_pi: torch.Tensor,
    macro_mask: np.ndarray,
    *,
    temp: float = 1.55,
    eps: float = 0.06,
    cand_kind: np.ndarray | torch.Tensor | None = None,
    strat_spec: StrategicMacroSpec | None = None,
    cand_card_id: np.ndarray | torch.Tensor | None = None,
    ucb_card_bonus: torch.Tensor | None = None,
    ucb_card_deficit: torch.Tensor | None = None,
    ucb_gap_frac: float = 0.85,
    ucb_slot_scale: np.ndarray | torch.Tensor | None = None,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Sample softened + eps-floored macro behavior draws ONLY on `macro_mask` slots (never in combat!).

    When `cand_kind` and `strat_spec` are supplied (Fool v8.0+), enforces the 100% Free-Loot Shield
    using pure-GPU vectorized tensor ops (v8.1: zero Python loops, zero GPU->CPU sync!):
      - Only perturbs slots where `a_pi` is a genuine strategic action (CardDraft / Shop / RestSite / Map / Event / Prompt).
      - Restricts softened + eps sampling strictly to legal peers within the same strategic group
        (so free gold/relics/chests are NEVER skipped, RestSite NEVER skips resting, and CardDraft cleanly explores Skip!).

    Returns `(actions, logp_beh, logp_pi_of_actions)`:
      - On unperturbed slots: bit-identical to `(a_pi, logp_pi, logp_pi)`.
    """
    idxs = np.flatnonzero(macro_mask)
    if len(idxs) == 0:
        return a_pi, logp_pi, logp_pi
    dev = logits.device
    idx_t = torch.as_tensor(idxs, dtype=torch.long, device=dev)
    lg = logits.index_select(0, idx_t).float()
    legal = lg > -1e8
    C = lg.shape[1]

    if cand_kind is not None and strat_spec is not None:
        a_sub_pi = a_pi.index_select(0, idx_t)
        lp_sub_pi = logp_pi.index_select(0, idx_t)
        if isinstance(cand_kind, torch.Tensor):
            ck_sub = cand_kind.index_select(0, idx_t)[:, :C]
            if ck_sub.device != dev:
                ck_sub = ck_sub.to(dev)
        else:
            ck_sub = torch.as_tensor(cand_kind[idxs, :C], dtype=torch.long, device=dev)
        sup_t, active = strat_spec.support_mask_batch_torch(ck_sub, a_sub_pi, legal)
        # Safe support for inactive rows so softmax/Categorical never divides by 0 (results masked out via torch.where!)
        safe_sup = torch.where(active.unsqueeze(1), sup_t, legal)
        n_sup = safe_sup.sum(dim=-1, keepdim=True).clamp_min(1)
        lg_t = torch.where(safe_sup, lg / max(float(temp), 1e-3), torch.full_like(lg, -1e9))
        if (ucb_card_bonus is not None or ucb_card_deficit is not None) and cand_card_id is not None:
            if isinstance(cand_card_id, torch.Tensor):
                cc_sub = cand_card_id.index_select(0, idx_t)[:, :C].long()
                if cc_sub.device != dev:
                    cc_sub = cc_sub.to(dev)
            else:
                cc_sub = torch.as_tensor(cand_card_id[idxs, :C], dtype=torch.long, device=dev)
            is_c_row = torch.zeros_like(safe_sup)
            if strat_spec.tcard >= 0:
                is_c_row = is_c_row | (ck_sub == strat_spec.tcard)
            if strat_spec.pcard >= 0:
                is_c_row = is_c_row | (ck_sub == strat_spec.pcard)
            b_add = torch.zeros_like(lg_t)
            if ucb_card_bonus is not None:
                b_vec = ucb_card_bonus if ucb_card_bonus.device == dev else ucb_card_bonus.to(dev)
                b_add = b_vec[cc_sub.clamp(0, b_vec.shape[0] - 1)]
            if ucb_card_deficit is not None and float(ucb_gap_frac) > 0.0:
                # Gap-Aware Relative UCB (Fool v13.1): overcomes fossilized -8..-18 logit chasms by lifting collapsed
                # cards up to `ucb_gap_frac` of their screen gap below the best legal strategic option on UCB slots!
                d_vec = ucb_card_deficit if ucb_card_deficit.device == dev else ucb_card_deficit.to(dev)
                d_sub = d_vec[cc_sub.clamp(0, d_vec.shape[0] - 1)]
                screen_max = lg_t.max(dim=-1, keepdim=True).values
                gap_t = (screen_max - lg_t).clamp_min(0.0)
                b_gap = float(ucb_gap_frac) * d_sub * gap_t
                b_add = torch.maximum(b_add, b_gap)
            b_add = b_add * is_c_row.float()
            if ucb_slot_scale is not None:
                if isinstance(ucb_slot_scale, torch.Tensor):
                    sc = ucb_slot_scale.index_select(0, idx_t).to(dev, dtype=torch.float32)
                else:
                    sc = torch.as_tensor(ucb_slot_scale[idxs], dtype=torch.float32, device=dev)
                b_add = b_add * sc.unsqueeze(1)
            lg_t = torch.where(safe_sup, lg_t + b_add, lg_t)
        p_soft = F.softmax(lg_t, dim=-1) * safe_sup.float()
        p_unif = safe_sup.float() / n_sup.float()
        e = float(np.clip(eps, 0.0, 0.5))
        p_beh = ((1.0 - e) * p_soft + e * p_unif) * safe_sup.float()
        p_beh = p_beh / p_beh.sum(dim=-1, keepdim=True).clamp_min(1e-12)
        a_draw = torch.distributions.Categorical(probs=p_beh, validate_args=False).sample()
        lp_beh_draw = p_beh.gather(1, a_draw.unsqueeze(1)).squeeze(1).clamp_min(1e-12).log()
        lp_pi_all = F.log_softmax(torch.where(legal, lg, torch.full_like(lg, -1e9)), dim=-1)
        lp_pi_draw = lp_pi_all.gather(1, a_draw.unsqueeze(1)).squeeze(1)

        a_sub = torch.where(active, a_draw, a_sub_pi)
        lp_beh_sub = torch.where(active, lp_beh_draw.to(lp_sub_pi.dtype), lp_sub_pi)
        lp_pi_sub = torch.where(active, lp_pi_draw.to(lp_sub_pi.dtype), lp_sub_pi)
    else:
        n_legal = legal.sum(dim=-1, keepdim=True).clamp_min(1)
        lg_t = torch.where(legal, lg / max(float(temp), 1e-3), torch.full_like(lg, -1e9))
        p_soft = F.softmax(lg_t, dim=-1)
        p_unif = legal.float() / n_legal.float()
        e = float(np.clip(eps, 0.0, 0.5))
        p_beh = ((1.0 - e) * p_soft + e * p_unif) * legal.float()
        p_beh = p_beh / p_beh.sum(dim=-1, keepdim=True).clamp_min(1e-12)
        a_sub = torch.distributions.Categorical(probs=p_beh, validate_args=False).sample()
        lp_beh_sub = p_beh.gather(1, a_sub.unsqueeze(1)).squeeze(1).clamp_min(1e-12).log()
        lp_pi_all = F.log_softmax(torch.where(legal, lg, torch.full_like(lg, -1e9)), dim=-1)
        lp_pi_sub = lp_pi_all.gather(1, a_sub.unsqueeze(1)).squeeze(1)

    a_out = a_pi.clone()
    lp_beh_out = logp_pi.clone()
    lp_pi_out = logp_pi.clone()
    a_out.index_copy_(0, idx_t, a_sub)
    lp_beh_out.index_copy_(0, idx_t, lp_beh_sub.to(lp_beh_out.dtype))
    lp_pi_out.index_copy_(0, idx_t, lp_pi_sub.to(lp_pi_out.dtype))
    return a_out, lp_beh_out, lp_pi_out


@dataclass(slots=True)
class _FinishedEp:
    r_tot: float
    won: float
    recs: list[_PendingMacro]


class MacroMCTracker:
    """Tracks full-episode non-combat macro decisions for fresh Floor-1 runs and runs unbiased MC / GRPO updates."""

    def __init__(
        self,
        spec: ModelSpec,
        num_envs: int,
        buffers: tuple[str, ...],
        max_rows: int,
        *,
        max_per_ep: int = 96,
        max_ready: int = 16384,
        group_size: int = 1,
        grpo_weight: float = 0.65,
        max_group_wait: int | None = None,
        hp_shaping_coef: float = 0.0,
        on_policy_copies: int = 1,
        unmixed_pg_weight: float = 0.20,
        slot_stride: int | None = None,
        slot_mask: np.ndarray | None = None,
    ) -> None:
        self.num_envs = int(num_envs)
        self.buffers = tuple(buffers)
        self.max_rows = int(max_rows)
        self.max_per_ep = int(max_per_ep)
        self.group_size = max(1, int(group_size))
        self.slot_stride = max(1, int(slot_stride if slot_stride is not None else self.group_size))
        self.on_policy_copies = max(1, min(self.slot_stride, int(on_policy_copies)))
        self.slot_ok = (
            np.asarray(slot_mask, dtype=bool).copy()
            if slot_mask is not None
            else np.ones(self.num_envs, dtype=bool)
        )
        self.grpo_weight = float(np.clip(grpo_weight, 0.0, 1.0))
        self.unmixed_pg_weight = float(np.clip(unmixed_pg_weight, 0.0, 1.0))
        self.max_group_wait = max(2, int(max_group_wait if max_group_wait is not None else max(10, 2 * self.group_size)))
        self.hp_shaping_coef = float(hp_shaping_coef)
        self.strat_spec = StrategicMacroSpec(spec)
        self.is_combat_col = spec.aux_fields.index("is_combat")
        self.hp_col = spec.aux_fields.index("hp") if "hp" in spec.aux_fields else -1
        self.max_hp_col = spec.aux_fields.index("max_hp") if "max_hp" in spec.aux_fields else -1
        gi_cols = (getattr(spec, "cols", None) or {}).get("global_i") or {}
        self._prompt_col = int(gi_cols.get("prompt_option_n", -1))
        self._deck_col = int(gi_cols.get("deck_n", -1))
        self._relic_col = int(gi_cols.get("relic_n", -1))
        self.fresh_ok = np.ones(self.num_envs, dtype=bool)
        self.cum_r = np.zeros(self.num_envs, dtype=np.float64)
        self.ep_buf: list[list[_PendingMacro]] = [[] for _ in range(self.num_envs)]
        self.ready: deque[_ReadyMacro] = deque(maxlen=int(max_ready))
        self._upd_idx = 0
        self._pending_groups: dict[str, list[_FinishedEp]] = {}
        self._group_first_upd: dict[str, int] = {}
        self._ep_done_window = 0
        self._ep_wins_window = 0
        self._grpo_groups_window = 0
        self._grpo_mixed_window = 0
        self._grpo_spread_sum = 0.0
        # Live Copy-0 (pure on-policy) strategic macro telemetry counters
        self._c0_card_pick = 0
        self._c0_card_skip = 0
        self._c0_rest_smith = 0
        self._c0_rest_heal = 0
        # Closed-loop EMA of strategic macro entropy (drives adaptive exploration T_eff/eps_eff!)
        self.last_ment = 0.15
        # Live per-card empirical offer/pick counters (Fool v13.0 Anti-Collapse UCB Card Revival)
        n_cards = max(int(self.strat_spec.num_cards), 64)
        self._card_offered = np.zeros(n_cards, dtype=np.float64)
        self._card_picked = np.zeros(n_cards, dtype=np.float64)
        self._ucb_cache_upd = -1
        self._ucb_cache_tensor: torch.Tensor | None = None
        self._ucb_def_cache_upd = -1
        self._ucb_def_cache_tensor: torch.Tensor | None = None

    def ucb_bonus_tensor(self, boost: float, device: torch.device) -> torch.Tensor | None:
        """Vectorized anti-collapse logit boost for cards with low empirical pick rate (< 25% of offers)."""
        if float(boost) <= 1e-6:
            return None
        if self._ucb_cache_tensor is not None and self._ucb_cache_upd == self._upd_idx and self._ucb_cache_tensor.device == device:
            return self._ucb_cache_tensor
        rate = (self._card_picked + 0.5) / (self._card_offered + 2.0)
        deficit = np.clip((0.25 - rate) / 0.25, 0.0, 1.0)
        bonus = (float(boost) * (deficit ** 1.5)).astype(np.float32)
        bonus[0] = 0.0
        t = torch.from_numpy(bonus).to(device)
        self._ucb_cache_tensor = t
        self._ucb_cache_upd = self._upd_idx
        return t

    def ucb_deficit_tensor(self, device: torch.device) -> torch.Tensor:
        """Per-card normalized pick-rate deficit in [0, 1] for Gap-Aware Relative UCB (0 when picked >= 25% of offers)."""
        if self._ucb_def_cache_tensor is not None and self._ucb_def_cache_upd == self._upd_idx and self._ucb_def_cache_tensor.device == device:
            return self._ucb_def_cache_tensor
        rate = (self._card_picked + 0.5) / (self._card_offered + 2.0)
        deficit = (np.clip((0.25 - rate) / 0.25, 0.0, 1.0) ** 1.25).astype(np.float32)
        deficit[0] = 0.0
        t = torch.from_numpy(deficit).to(device)
        self._ucb_def_cache_tensor = t
        self._ucb_def_cache_upd = self._upd_idx
        return t

    def adaptive_explore_params(
        self,
        base_temp: float,
        base_eps: float,
        *,
        min_temp: float = 1.18,
        min_eps: float = 0.025,
        low_ment: float = 0.12,
        high_ment: float = 0.30,
    ) -> tuple[float, float]:
        """Closed-loop exploration temperature & eps: full thaw when frozen (ment<=0.12), crisp when thawed (ment>=0.30)."""
        span = max(1e-3, float(high_ment) - float(low_ment))
        thaw = float(np.clip((float(high_ment) - self.last_ment) / span, 0.0, 1.0))
        t_lo = min(float(base_temp), float(min_temp))
        e_lo = min(float(base_eps), float(min_eps))
        t_eff = t_lo + (float(base_temp) - t_lo) * thaw
        e_eff = e_lo + (float(base_eps) - e_lo) * thaw
        return t_eff, e_eff

    def reset_all(self, is_anchor: np.ndarray | None = None) -> None:
        self.cum_r.fill(0.0)
        for b in self.ep_buf:
            b.clear()
        self._pending_groups.clear()
        self._group_first_upd.clear()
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
        beh_logp: np.ndarray | None = None,
    ) -> None:
        """Record non-combat branching macro decisions (`is_combat == 0` and `cand_n > 1`) for fresh episodes."""
        is_macro = (
            self.fresh_ok
            & self.slot_ok
            & valid
            & (obs["aux"][:, self.is_combat_col] == 0)
            & (obs["cand_n"] > 1)
        )
        idxs = np.flatnonzero(is_macro)
        if len(idxs) == 0:
            return
        mr = self.max_rows
        bufs = self.buffers
        blp = logp if beh_logp is None else beh_logp
        ss = self.strat_spec
        cand_buf = obs.get("cand")
        rest_buf = obs.get("rest")
        for i in idxs:
            ii = int(i)
            act_i = int(actions[ii])
            is_strat = True
            if cand_buf is not None:
                cn_i = min(int(obs["cand_n"][ii]), cand_buf.shape[1])
                ks_i = cand_buf[ii, :cn_i, ss.kind_col]
                ck_i = int(ks_i[act_i]) if 0 <= act_i < cn_i else -1
                is_strat = ss.is_row_strategic(ks_i, cn_i, ck_i)
                # Copy-0..on_policy_copies pure on-policy behavior telemetry (card skip% & rest smith%)
                if self.slot_stride <= 1 or ((ii % self.slot_stride) < self.on_policy_copies):
                    has_card = bool(np.any(ss._lut_np[np.clip(ks_i, 0, len(ss._lut_np) - 1)] == 1)) if ss.card_only_ids else False
                    has_claim = (ss.claim >= 0) and bool(np.any(ks_i == ss.claim))
                    if has_card and not has_claim:
                        has_cid = (0 <= ss.card_id_col < cand_buf.shape[2])
                        if has_cid:
                            cids_i = cand_buf[ii, :cn_i, ss.card_id_col]
                            c_mask_i = (ks_i == ss.tcard) | (ks_i == ss.pcard)
                            for cid_v in np.unique(cids_i[c_mask_i]):
                                cv = int(cid_v)
                                if 0 < cv < len(self._card_offered):
                                    self._card_offered[cv] += 1.0
                        if ck_i in (ss.tcard, ss.pcard):
                            self._c0_card_pick += 1
                            if has_cid and 0 <= act_i < cn_i:
                                cv_p = int(cids_i[act_i])
                                if 0 < cv_p < len(self._card_picked):
                                    self._card_picked[cv_p] += 1.0
                        elif ck_i in (ss.proceed, ss.talt, ss.ralt):
                            self._c0_card_skip += 1
                    elif ss.rest >= 0 and ck_i == ss.rest and rest_buf is not None:
                        oidx = int(cand_buf[ii, act_i, ss.opt_col])
                        if 0 <= oidx < rest_buf.shape[1]:
                            rid = int(rest_buf[ii, oidx, ss.rest_opt_col])
                            if rid == ss.rest_smith_id:
                                self._c0_rest_smith += 1
                            elif rid == ss.rest_heal_id:
                                self._c0_rest_heal += 1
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
            phi_hp = 0.0
            if self.hp_shaping_coef != 0.0 and self.hp_col >= 0 and self.max_hp_col >= 0:
                mx_h = float(obs["aux"][ii, self.max_hp_col])
                if mx_h > 0.0:
                    phi_hp = self.hp_shaping_coef * (float(obs["aux"][ii, self.hp_col]) / mx_h)
            slot_buf.append(
                _PendingMacro(
                    obs=snap,
                    act=act_i,
                    old_logp=float(logp[ii]),
                    beh_logp=float(blp[ii]),
                    old_val=float(values[ii]),
                    cum_r_before=float(self.cum_r[ii]),
                    phi_hp=phi_hp,
                    is_strategic=is_strat,
                )
            )

    def _flush_group(self, seed_text: str) -> None:
        """Compute seed-luck-free GRPO + critic hybrid advantages for a completed seed group and push to ready."""
        eps = self._pending_groups.pop(seed_text, None)
        self._group_first_upd.pop(seed_text, None)
        if not eps:
            return
        m = len(eps)
        has_group = m >= 2
        if has_group:
            r_vals = [ep.r_tot for ep in eps]
            r_bar = float(np.mean(r_vals))
            r_std = float(np.std(r_vals))
            self._grpo_groups_window += 1
            self._grpo_spread_sum += r_std
            has_w = any(ep.won > 0.5 for ep in eps)
            has_l = any(ep.won <= 0.5 for ep in eps)
            if has_w and has_l:
                self._grpo_mixed_window += 1
        else:
            r_bar = eps[0].r_tot
        gw = self.grpo_weight if has_group else 0.0
        cw = 1.0 - gw
        # Victory-Contrastive PG Weighting (Fool v9.1):
        # Mixed win/loss groups on the EXACT SAME SEED receive full 1.0x PG weight (pure victory counterfactual!).
        # All-loss (0/G) or all-win (G/G) groups keep 1.0x weight on unbiased V(s) & win_prob calibration,
        # while damping macro PG to `unmixed_pg_weight` (0.20) so Act-1 tempo survival doesn't drown out Victory!
        grp_mixed = bool(has_group and has_w and has_l)
        # Adaptive high-spread Act-3-reach credit on early A10 (when wins are still sparse):
        # if a same-seed group has large return spread (r_std >= 0.45, e.g. Act 3 reach vs Act 1 death),
        # lift its PG weight from 0.20 -> 0.45 while keeping Victory-contrastive mixed groups at full 1.0x!
        unmix_w = max(self.unmixed_pg_weight, 0.45) if (has_group and not grp_mixed and r_std >= 0.45) else self.unmixed_pg_weight
        for ep in eps:
            adv_grpo = ep.r_tot - r_bar
            ep_pg_w = 1.0 if grp_mixed else (unmix_w if has_group else (1.0 if ep.won > 0.5 else self.unmixed_pg_weight))
            for rec in ep.recs:
                # Exact shaped remaining return G_shaped = G_unshaped - phi(s_t) so V(s) matches PPO's HpShaping target 100%!
                g_true = ep.r_tot - rec.cum_r_before - rec.phi_hp
                adv_critic = g_true - rec.old_val
                adv_mc = cw * adv_critic + gw * adv_grpo
                self.ready.append(
                    _ReadyMacro(
                        obs=rec.obs,
                        act=rec.act,
                        old_logp=rec.old_logp,
                        beh_logp=rec.beh_logp,
                        old_val=rec.old_val,
                        g_true=g_true,
                        adv_mc=adv_mc,
                        won=ep.won,
                        is_strategic=rec.is_strategic,
                        pg_weight=ep_pg_w,
                    )
                )
            self._ep_done_window += 1
            self._ep_wins_window += int(ep.won > 0.5)

    def _flush_aged_groups(self) -> None:
        if not self._group_first_upd:
            return
        cutoff = self._upd_idx - self.max_group_wait
        stale = [st for st, u0 in self._group_first_upd.items() if u0 <= cutoff]
        for st in stale:
            self._flush_group(st)

    def record_after_step(
        self,
        r_unshaped: np.ndarray,
        term: np.ndarray,
        trunc: np.ndarray,
        fin: list[dict],
        next_is_anchor: np.ndarray | None = None,
    ) -> None:
        """Accumulate unshaped episode rewards; flush terminated fresh episodes (or paired seed groups) into ready."""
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
            if self.fresh_ok[ii] and self.slot_ok[ii] and is_term and slot_buf:
                e = fin_by_slot.get(ii)
                # Double-check start_floor <= 1 if available to guarantee zero anchor leakage
                if e is not None and int(e.get("start_floor", 1)) <= 1:
                    r_tot = float(e.get("return", self.cum_r[ii]))
                    won = 1.0 if bool(e.get("win", False)) else 0.0
                    seed_text = e.get("seed_text")
                    start_kind = e.get("start_kind")
                    if self.group_size > 1 and seed_text and (start_kind in (None, "stream")):
                        grp = self._pending_groups.setdefault(str(seed_text), [])
                        if len(grp) == 0:
                            self._group_first_upd[str(seed_text)] = self._upd_idx
                        grp.append(_FinishedEp(r_tot=r_tot, won=won, recs=list(slot_buf)))
                        if len(grp) >= self.group_size:
                            self._flush_group(str(seed_text))
                    else:
                        for rec in slot_buf:
                            g_true = r_tot - rec.cum_r_before - rec.phi_hp
                            adv_mc = g_true - rec.old_val
                            self.ready.append(
                                _ReadyMacro(
                                    obs=rec.obs,
                                    act=rec.act,
                                    old_logp=rec.old_logp,
                                    beh_logp=rec.beh_logp,
                                    old_val=rec.old_val,
                                    g_true=g_true,
                                    adv_mc=adv_mc,
                                    won=won,
                                    is_strategic=rec.is_strategic,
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
        lr_scale: float = 0.22,
        macro_ent_coef: float = 0.012,
        min_batch: int = 512,
        max_batch: int = 2048,
        max_steps: int = 2,
        combat_anchor: tuple[dict[str, torch.Tensor], torch.Tensor, torch.Tensor] | None = None,
        combat_kl_beta: float = 0.0,
        critic_only: bool = False,
        discovery_is_floor: float = 0.0,
        macro_logit_l2: float = 0.0,
    ) -> dict[str, float] | None:
        """Run 1-2 gentle eager full-horizon PPO+Value+WinProb steps shuffled across ALL newly completed fresh runs."""
        self._upd_idx += 1
        self._card_offered *= 0.992
        self._card_picked *= 0.992
        if self.group_size > 1:
            self._flush_aged_groups()
        if lr_scale <= 0.0 or len(self.ready) < min_batch:
            return None

        items = list(self.ready)
        self.ready.clear()  # strictly fresh on-policy: never carry stale macro transitions across updates!
        ep_cnt = self._ep_done_window
        win_cnt = self._ep_wins_window
        grp_cnt = self._grpo_groups_window
        mix_cnt = self._grpo_mixed_window
        spread_mean = (self._grpo_spread_sum / float(grp_cnt)) if grp_cnt > 0 else 0.0
        c0_sk_tot = self._c0_card_pick + self._c0_card_skip
        c0_skip_rate = (self._c0_card_skip / float(c0_sk_tot)) if c0_sk_tot > 0 else float("nan")
        c0_rs_tot = self._c0_rest_smith + self._c0_rest_heal
        c0_smith_rate = (self._c0_rest_smith / float(c0_rs_tot)) if c0_rs_tot > 0 else float("nan")
        self._ep_done_window = 0
        self._ep_wins_window = 0
        self._grpo_groups_window = 0
        self._grpo_mixed_window = 0
        self._grpo_spread_sum = 0.0
        self._c0_card_pick = 0
        self._c0_card_skip = 0
        self._c0_rest_smith = 0
        self._c0_rest_heal = 0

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
        pg_sum = vl_sum = wb_sum = kl_sum = g_sum = v_sum = wf_sum = ment_sum = lg_spr_sum = 0.0
        disc_pos_tot = 0
        combat_kl_after = float("nan")
        n_tot = 0
        n_done = 0
        use_c_anchor = (not critic_only) and (combat_anchor is not None and float(combat_kl_beta) > 0.0)
        c_xb_all = c_ref_p_all = c_ref_lp_all = None
        c_total = 0
        if use_c_anchor:
            c_xb_all, c_ref_p_all, c_ref_lp_all = combat_anchor
            c_total = int(c_ref_p_all.shape[0])
            if c_total <= 0:
                use_c_anchor = False

        def _combat_slice(step_k: int, sub_n: int = 512):
            if c_total <= sub_n:
                return c_xb_all, c_ref_p_all, c_ref_lp_all
            start = (step_k * sub_n) % c_total
            end = start + sub_n
            if end <= c_total:
                idx = slice(start, end)
                return {k: v[idx] for k, v in c_xb_all.items()}, c_ref_p_all[idx], c_ref_lp_all[idx]
            sel_i = torch.arange(start, end, device=c_ref_p_all.device) % c_total
            return {k: v.index_select(0, sel_i) for k, v in c_xb_all.items()}, c_ref_p_all.index_select(0, sel_i), c_ref_lp_all.index_select(0, sel_i)

        def _forward_combat_kl(c_xb, c_rp, c_rlp) -> torch.Tensor:
            if amp and device.type in ("cuda", "mps"):
                with torch.autocast(device.type, dtype=torch.bfloat16):
                    c_lg, _ = model(c_xb)
            else:
                c_lg, _ = model(c_xb)
            c_lp = F.log_softmax(c_lg.float(), dim=-1)
            c_w = min(c_lp.shape[-1], c_rp.shape[-1])
            rp = c_rp[:, :c_w]
            rlp = c_rlp[:, :c_w]
            lp = c_lp[:, :c_w]
            pos_c = rp > 1e-12
            return torch.where(pos_c, rp * (rlp - lp), torch.zeros_like(lp)).sum(dim=-1).mean()

        try:
            for pg, base_lr in zip(opt.param_groups, orig_lrs):
                pg["lr"] = base_lr * float(lr_scale)
            for step_k, batch in enumerate(chunks):
                xb: dict[str, torch.Tensor] = {}
                c_max = max(1, min(self.max_rows, max(int(r.obs["cand_n"]) for r in batch)))
                has_gi = "global_i" in self.buffers
                p_max = (
                    max(1, min(self.max_rows, max(int(r.obs["global_i"][self._prompt_col]) for r in batch)))
                    if (has_gi and self._prompt_col >= 0) else self.max_rows
                )
                d_max = (
                    max(1, max(int(r.obs["global_i"][self._deck_col]) for r in batch))
                    if (has_gi and self._deck_col >= 0) else None
                )
                r_max = (
                    max(1, max(int(r.obs["global_i"][self._relic_col]) for r in batch))
                    if (has_gi and self._relic_col >= 0) else None
                )
                for k in self.buffers:
                    stacked = np.stack([r.obs[k] for r in batch], axis=0)
                    if k == "cand":
                        stacked = stacked[:, :c_max]
                    elif k == "prompt_options" and p_max < stacked.shape[1]:
                        stacked = stacked[:, :p_max]
                    elif k == "deck" and d_max is not None and d_max < stacked.shape[1]:
                        if d_max == 1 and bool((stacked[:, 1:, 0] != 0).any()):
                            pass
                        else:
                            stacked = stacked[:, :d_max]
                    elif k == "relics" and r_max is not None and r_max < stacked.shape[1]:
                        if r_max == 1 and bool((stacked[:, 1:, 0] != 0).any()):
                            pass
                        else:
                            stacked = stacked[:, :r_max]
                    if not stacked.flags.c_contiguous:
                        stacked = np.ascontiguousarray(stacked)
                    t = torch.from_numpy(stacked)
                    xb[k] = t.to(device, non_blocking=(device.type == "cuda"))

                act = torch.tensor([r.act for r in batch], dtype=torch.long, device=device)
                old_logp = torch.tensor([r.old_logp for r in batch], dtype=torch.float32, device=device)
                beh_logp = torch.tensor([r.beh_logp for r in batch], dtype=torch.float32, device=device)
                g_true = torch.tensor([r.g_true for r in batch], dtype=torch.float32, device=device)
                adv_raw = torch.tensor([r.adv_mc for r in batch], dtype=torch.float32, device=device)
                won = torch.tensor([r.won for r in batch], dtype=torch.float32, device=device)
                is_strat = torch.tensor([1.0 if r.is_strategic else 0.0 for r in batch], dtype=torch.float32, device=device)
                pg_w = torch.tensor([r.pg_weight for r in batch], dtype=torch.float32, device=device)
                w_cal = torch.where(won > 0.5, torch.full_like(won, w_win_val), torch.full_like(won, w_loss_val))

                adv = (adv_raw - adv_mean) / adv_std
                # Pure symmetric IS + exact PG-weight-matched centering (Fool v11.2):
                # - Strictly symmetric w_is = min(1, pi_old / b) eliminates rare-action entropy inflation.
                # - Centering under exact `pg_mask_w = pg_w * is_strat * w_cal` guarantees
                #   sum(adv_eff * pg_mask_w) === 0 identically (zero win-oversampling or pg_w mean shift!).
                w_is = torch.exp((old_logp - beh_logp).clamp(-20.0, 0.0))
                if float(discovery_is_floor) > 0.0:
                    # Strictly SYMMETRIC IS floor (Fool v13.2): flooring BOTH positive and negative advantages
                    # identically guarantees E[w_is * A] === 0 for zero-mean noise (ZERO entropy bloat or deck bloat!)
                    # while keeping live gradient on genuinely winning (+A) AND genuinely losing (-A) revived cards!
                    w_is = torch.clamp(w_is, min=float(discovery_is_floor))
                adv_eff = adv * w_is
                pg_mask_w = pg_w * is_strat * w_cal
                pg_w_sum = pg_mask_w.sum()
                if float(pg_w_sum.item()) > 1e-6:
                    adv_eff = adv_eff - (adv_eff * pg_mask_w).sum() / pg_w_sum
                else:
                    adv_eff = adv_eff - adv_eff.mean()

                opt.zero_grad(set_to_none=True)
                if amp and device.type in ("cuda", "mps"):
                    with torch.autocast(device.type, dtype=torch.bfloat16):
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
                ent_per = -(logp_all.exp() * logp_all.clamp_min(-1e4)).sum(-1)
                # Apply dedicated macro entropy STRICTLY on strategic rows (CardDraft/Shop/Rest/Map/Event/Prompt),
                # NEVER inflating entropy on Free-Loot ClaimReward / Treasure rows!
                strat_den = is_strat.sum()
                ent = (ent_per * is_strat).sum() / strat_den.clamp_min(1.0) if float(strat_den.item()) > 0.5 else ent_per.mean()

                # Margin-Hinge Non-Combat Logit L2 (Fool v13.2):
                # EXACTLY 0.000000 for all healthy logits within |lg - mean| <= 5.0 (ZERO entropy inflation!),
                # gently melting ONLY fossilized -8..-18 A0 logit chasms back toward a plastic [-5, +5] margin!
                lg_raw = logits.float()
                legal_m = lg_raw > -1e8
                legal_f = legal_m.float()
                n_leg = legal_f.sum(dim=-1, keepdim=True).clamp_min(1.0)
                lg_zero = torch.where(legal_m, lg_raw, torch.zeros_like(lg_raw))
                lg_mean = lg_zero.sum(dim=-1, keepdim=True) / n_leg
                lg_c = torch.where(legal_m, lg_zero - lg_mean, torch.zeros_like(lg_raw))
                lg_excess = F.relu(lg_c.abs() - 5.0)
                row_l2 = (lg_excess * lg_excess).sum(dim=-1) / n_leg.squeeze(-1)
                logit_l2_loss = (row_l2 * is_strat).sum() / strat_den.clamp_min(1.0) if float(strat_den.item()) > 0.5 else row_l2.mean()
                with torch.no_grad():
                    lg_hi = torch.where(legal_m, lg_raw, torch.full_like(lg_raw, -1e9)).max(dim=-1).values
                    lg_lo = torch.where(legal_m, lg_raw, torch.full_like(lg_raw, 1e9)).min(dim=-1).values
                    row_spr = (lg_hi - lg_lo).clamp_min(0.0)
                    batch_lg_spr = float(((row_spr * is_strat).sum() / strat_den.clamp_min(1.0)).item()) if float(strat_den.item()) > 0.5 else float(row_spr.mean().item())
                    disc_pos_tot += int(((adv > 0.0) & (old_logp < -3.0) & (is_strat > 0.5)).sum().item())

                v_f = v.float()
                # Huber Smooth-L1 value loss (beta=1.0, weight<=0.15) eliminates binary-win MSE trunk jolts!
                vl = (w_cal * F.smooth_l1_loss(v_f, g_true, beta=1.0, reduction="none")).mean()
                if critic_only:
                    # Critic+Aux-only warmup (Fool v11.1): calibrate V(s) and win_prob on full-horizon Floor-1 MC returns
                    # with ZERO policy gradient so actor logits stay bit-identical (KL === 0.000000)!
                    pg_loss = torch.zeros((), dtype=torch.float32, device=device)
                    loss = vl
                    wb_val = 0.0
                    if heads is not None and "win_logit" in heads:
                        wl = (w_cal * F.binary_cross_entropy_with_logits(heads["win_logit"].float(), won, reduction="none")).mean()
                        loss = loss + max(float(aux_coef), 0.15) * wl
                        wb_val = float(wl.detach().item())
                else:
                    # Exact on-policy ratio anchored at `old_logp` (Fool v13.1 bugfix):
                    # Previously `ref_logp = max(old_logp, beh_logp - 2.0)` put collapsed cards (`old_logp = -12`)
                    # below the -2.5 clamp floor, killing their gradient to EXACT 0.0 even when they won!
                    # Anchoring at `old_logp` keeps ratio === 1.0 at step 1 (100% live gradient on every revived card!)
                    # while PPO clipping [1 - mc_clip, 1 + mc_clip] & clamp(-2.5, 2.5) guarantee bounded updates!
                    logr = (new_logp - old_logp).clamp(-2.5, 2.5)
                    ratio = logr.exp()
                    s1 = ratio * adv_eff
                    s2 = ratio.clamp(1.0 - mc_clip, 1.0 + mc_clip) * adv_eff
                    surr = torch.minimum(s1, s2)
                    if dual_clip > 1.0:
                        surr = torch.where(adv_eff < 0.0, torch.maximum(surr, float(dual_clip) * adv_eff), surr)
                    # Strategic-only Victory-Contrastive PG with exact w_cal population scaling (Fool v11.2):
                    # Divide by `(is_strat * w_cal).sum()` so mixed-group items stay at exact 1.0x unbiased scale
                    # while all-loss groups genuinely damp to 0.20x!
                    cal_strat_den = (is_strat * w_cal).sum()
                    if float(cal_strat_den.item()) > 1e-6:
                        pg_loss = -(surr * pg_mask_w).sum() / cal_strat_den
                    else:
                        pg_loss = -surr.mean() * 0.0

                    mc_vf_w = min(float(vf_coef), 0.15)
                    # Self-regulating strategic macro entropy: thaws frozen habits (< 0.14) at 1.0x, smoothly tapers to 0.0
                    # at golden-zone target_ment=0.26 so Macro-GRPO sharpens around winning builds without over-smearing!
                    mc_ent_base = max(float(macro_ent_coef), float(ent_coef))
                    ent_reg = float(np.clip((0.26 - float(ent.detach().item())) / 0.12, 0.0, 1.0)) if float(macro_ent_coef) > 0.0 else 1.0
                    mc_ent_w = mc_ent_base * ent_reg
                    loss = pg_loss + mc_vf_w * vl - mc_ent_w * ent
                    if float(macro_logit_l2) > 0.0:
                        loss = loss + float(macro_logit_l2) * logit_l2_loss
                    wb_val = 0.0
                    if heads is not None and "win_logit" in heads:
                        wl = (w_cal * F.binary_cross_entropy_with_logits(heads["win_logit"].float(), won, reduction="none")).mean()
                        loss = loss + max(float(aux_coef), 0.15) * wl
                        wb_val = float(wl.detach().item())
                    if use_c_anchor:
                        # Null-Space Combat-KL Preservation Anchor (Fool v11.0):
                        # Penalizes forward KL on live rollout combat states so Macro-GRPO updates project cleanly
                        # into the orthogonal complement of combat (zero Act 2/3 combat forgetting or ent bloat!).
                        c_xb, c_rp, c_rlp = _combat_slice(step_k)
                        c_kl = _forward_combat_kl(c_xb, c_rp, c_rlp)
                        loss = loss + float(combat_kl_beta) * c_kl

                if not torch.isfinite(loss):
                    opt.zero_grad(set_to_none=True)
                    continue

                loss.backward()
                grad_params = [p for p in model.parameters() if p.requires_grad]
                torch.nn.utils.clip_grad_norm_(grad_params, float(max_grad_norm))
                opt.step()

                with torch.no_grad():
                    kl = 0.0 if critic_only else float(((ratio - 1.0) - logr).mean().item())
                n_tot += len(batch)
                n_done += 1
                pg_sum += float(pg_loss.detach().item())
                vl_sum += float(vl.detach().item())
                wb_sum += wb_val
                kl_sum += kl
                g_sum += float(g_true.mean().item())
                v_sum += float(v_f.detach().mean().item())
                wf_sum += float(won.mean().item())
                ment_sum += float(ent.detach().item())
                lg_spr_sum += batch_lg_spr
            if use_c_anchor and n_done > 0:
                # Exact post-update combat drift audit + 1-step proximal Fisher repair if combat KL > 0.001!
                c_xb_chk, c_rp_chk, c_rlp_chk = _combat_slice(0, sub_n=min(512, c_total))
                with torch.no_grad():
                    ckl_now = float(_forward_combat_kl(c_xb_chk, c_rp_chk, c_rlp_chk).item())
                if np.isfinite(ckl_now) and ckl_now > 0.0010:
                    opt.zero_grad(set_to_none=True)
                    c_kl_fix = _forward_combat_kl(c_xb_chk, c_rp_chk, c_rlp_chk)
                    if torch.isfinite(c_kl_fix):
                        (float(combat_kl_beta) * c_kl_fix).backward()
                        torch.nn.utils.clip_grad_norm_(model.parameters(), float(max_grad_norm))
                        opt.step()
                        with torch.no_grad():
                            ckl_now = float(_forward_combat_kl(c_xb_chk, c_rp_chk, c_rlp_chk).item())
                combat_kl_after = ckl_now
        finally:
            for pg, base_lr in zip(opt.param_groups, orig_lrs):
                pg["lr"] = base_lr

        if n_done == 0:
            return None
        inv = 1.0 / float(n_done)
        ment_cur = ment_sum * inv
        self.last_ment = 0.7 * self.last_ment + 0.3 * ment_cur
        off_seen = self._card_offered >= 5.0
        dead_cnt = int(np.sum(off_seen & ((self._card_picked / np.maximum(1.0, self._card_offered)) < 0.02)))
        return {
            "n": float(n_tot),
            "eps": float(ep_cnt),
            "wins": float(win_cnt),
            "groups": float(grp_cnt),
            "mixed": float(mix_cnt),
            "spread": float(spread_mean),
            "pg": pg_sum * inv,
            "vl": vl_sum * inv,
            "wb": wb_sum * inv,
            "kl": kl_sum * inv,
            "g_mean": g_sum * inv,
            "v_mean": v_sum * inv,
            "win_frac": wf_sum * inv,
            "ment": ment_cur,
            "combat_kl": combat_kl_after,
            "c0_skip": c0_skip_rate,
            "c0_smith": c0_smith_rate,
            "dead_cards": float(dead_cnt),
            "logit_spread": lg_spr_sum * inv,
            "disc_pos": float(disc_pos_tot),
        }
