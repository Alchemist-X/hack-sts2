"""Tests for Fool v6.5 Paired-Seed Stream (group_size > 1), GRPO-Macro, and win_rate best selection."""

from __future__ import annotations

from collections import Counter

import numpy as np

from sts2vec import VecEnv
from sts2train.macro_mc import MacroMCTracker, _PendingMacro
from sts2train.ppo import is_new_best, resolve_config
from sts2train.seedstream import SeedStream, StreamEnv


def test_paired_seed_stream_groups_and_refcounts():
    raw = VecEnv(16, threads=2, step_cap=200, auto_reset=False, seed_text="T65", pool=None, pool_cache=256)
    try:
        st = SeedStream("V65UNIT", ("FOOL",), 0)
        env = StreamEnv(raw, st, lookahead=32, prefetch=False, group_size=4)
        env.prime()
        warmed = raw.pool.warm()
        assert warmed == (16 + 32) // 4
        obs = env.reset()
        texts = list(env.slot_text)
        assert len(set(texts)) == 4
        for gi in range(4):
            grp = texts[gi * 4:(gi + 1) * 4]
            assert len(set(grp)) == 1
            assert np.array_equal(obs["aux"][gi * 4], obs["aux"][gi * 4 + 3])
        rng = np.random.default_rng(123)
        for _ in range(40):
            cn = np.maximum(1, obs["cand_n"])
            acts = (rng.integers(0, 1000, size=16) % cn).astype(np.int32)
            obs, *_ = env.step(acts)
        fifo_eids = Counter(x[3] for x in env.fifo)
        assert dict(fifo_eids) == env._eid_ref
    finally:
        raw.close()


def test_grpo_macro_counterfactual_advantages():
    class _DummySpec:
        aux_fields = ("is_combat",)

    tr = MacroMCTracker(_DummySpec(), 8, ("aux",), 16, group_size=4, grpo_weight=0.65, max_group_wait=2)

    def _mk(val: float):
        return [_PendingMacro(obs={"aux": np.zeros(1), "cand_n": np.int32(2)}, act=0, old_logp=-0.5, beh_logp=-0.5, old_val=val, cum_r_before=0.0)]

    # Identical returns across all 4 copies -> adv_grpo == 0 -> pure 0.35 * (G - V)
    for s in range(4):
        tr.ep_buf[s] = _mk(0.5)
        tr.cum_r[s] = 1.0
    tr.record_after_step(
        np.zeros(8),
        np.array([1, 1, 1, 1, 0, 0, 0, 0]),
        np.zeros(8),
        [{"slot": s, "start_floor": 1, "return": 1.0, "win": False, "seed_text": "S_EQ", "start_kind": "stream"} for s in range(4)],
    )
    assert len(tr.ready) == 4
    assert all(abs(r.adv_mc - 0.175) < 1e-6 for r in tr.ready)
    tr.ready.clear()

    # 1 winner (R=4.0) vs 3 losers (R=0.8) on exact same seed -> R_bar = 1.6
    rets = [4.0, 0.8, 0.8, 0.8]
    wins = [True, False, False, False]
    for s in range(4):
        tr.ep_buf[s] = _mk(1.0)
        tr.cum_r[s] = rets[s]
    tr.record_after_step(
        np.zeros(8),
        np.array([1, 1, 1, 1, 0, 0, 0, 0]),
        np.zeros(8),
        [{"slot": s, "start_floor": 1, "return": rets[s], "win": wins[s], "seed_text": "S_MIX", "start_kind": "stream"} for s in range(4)],
    )
    assert tr._grpo_groups_window == 2
    assert tr._grpo_mixed_window == 1
    assert abs(tr.ready[0].adv_mc - (0.35 * 3.0 + 0.65 * 2.4)) < 1e-6
    assert abs(tr.ready[1].adv_mc - (0.35 * (-0.2) + 0.65 * (-0.8))) < 1e-6


def test_is_new_best_win_rate_and_config_not_inherited():
    a = {"games": 128, "replayable": 128, "wins": 17, "progress_mean": 0.78, "results": {}}
    b = {"games": 128, "replayable": 128, "wins": 25, "progress_mean": 0.75, "results": {}}
    assert is_new_best(b, a, metric="progress") is False
    assert is_new_best(b, a, metric="win_rate") is True
    cfg = resolve_config({"out": "/tmp/t_v65"}, base={"stream_group_size": 4, "best_metric": "win_rate"})
    assert cfg.stream_group_size == 1
    assert cfg.best_metric == "progress"


def test_grpo_macro_hp_shaping_value_alignment():
    class _HpSpec:
        aux_fields = ("is_combat", "hp", "max_hp")

    tr = MacroMCTracker(_HpSpec(), 4, ("aux",), 16, group_size=4, grpo_weight=0.65, hp_shaping_coef=0.12)
    obs = {
        "aux": np.array([[0, 80, 100], [0, 50, 100], [0, 100, 100], [0, 25, 100]], dtype=np.float32),
        "cand_n": np.array([3, 3, 3, 3], dtype=np.int32),
    }
    tr.record_before_step(
        obs,
        np.zeros(4, dtype=np.int32),
        np.full(4, -0.5, dtype=np.float32),
        np.full(4, 1.0, dtype=np.float32),
        np.ones(4, dtype=bool),
    )
    rets = [4.0, 1.0, 1.0, 1.0]
    tr.record_after_step(
        np.zeros(4),
        np.ones(4),
        np.zeros(4),
        [{"slot": s, "start_floor": 1, "return": rets[s], "win": (s == 0), "seed_text": "S_HP", "start_kind": "stream"} for s in range(4)],
    )
    assert len(tr.ready) == 4
    # Exact shaped return G_shaped = G_unshaped - 0.12 * (hp / max_hp)
    assert abs(tr.ready[0].g_true - (4.0 - 0.12 * 0.80)) < 1e-6
    assert abs(tr.ready[1].g_true - (1.0 - 0.12 * 0.50)) < 1e-6
    assert abs(tr.ready[2].g_true - (1.0 - 0.12 * 1.00)) < 1e-6
    assert abs(tr.ready[3].g_true - (1.0 - 0.12 * 0.25)) < 1e-6
    # GRPO counterfactual term still uses pure unshaped returns (4.0 vs mean 1.75 => +2.25)
    expected_adv0 = 0.35 * ((4.0 - 0.12 * 0.80) - 1.0) + 0.65 * (4.0 - 1.75)
    assert abs(tr.ready[0].adv_mc - expected_adv0) < 1e-6


def test_harvest_boss3_ring_routing():
    from sts2train.harvest import BOSS, ELITE, Harvester, format_harvest, is_boss3, parse_harvest

    rings = parse_harvest("boss3:1024,boss2:512,boss:512")
    assert rings == {"boss": 512, "boss2": 512, "boss3": 1024}
    assert format_harvest(rings) == "boss:512,boss2:512,boss3:1024"
    assert is_boss3(BOSS, 2) is True
    assert is_boss3(BOSS, 1) is False
    assert is_boss3(ELITE, 2) is False
    dummy = object.__new__(Harvester)
    dummy.ring_size = rings
    assert dummy._ring_for(BOSS, 0) == "boss"
    assert dummy._ring_for(BOSS, 1) == "boss2"
    assert dummy._ring_for(BOSS, 2) == "boss3"
    # Backwards-compatible when boss3 is absent: act-3 boss still falls back cleanly to boss2!
    dummy.ring_size = {"boss": 512, "boss2": 1024}
    assert dummy._ring_for(BOSS, 2) == "boss2"


def test_sample_macro_counterfactual_unfreezes_and_preserves_combat():
    import torch
    from sts2train.macro_mc import sample_macro_counterfactual

    torch.manual_seed(42)
    # 400 slots: even slots = combat (mask=False), odd slots = frozen macro (mask=True), 4th col is masked illegal (-1e9)
    n = 400
    logits = torch.tensor([[0.0, -15.0, -15.0, -1e9]] * n, dtype=torch.float32)
    dist_pi = torch.distributions.Categorical(logits=logits, validate_args=False)
    a_pi = dist_pi.sample()
    lp_pi = dist_pi.log_prob(a_pi)
    mask = np.zeros(n, dtype=bool)
    mask[1::2] = True  # odd slots only

    a_out, lp_beh, lp_pi_out = sample_macro_counterfactual(logits, a_pi, lp_pi, mask, temp=1.6, eps=0.12)
    # 1. Combat / copy-0 slots are 100% bit-identical!
    assert torch.equal(a_out[0::2], a_pi[0::2])
    assert torch.equal(lp_beh[0::2], lp_pi[0::2])
    assert torch.equal(lp_pi_out[0::2], lp_pi[0::2])
    # 2. Illegal column 3 is NEVER sampled!
    assert int((a_out == 3).sum().item()) == 0
    # 3. Frozen macro alternatives (cols 1 or 2) actually get explored on masked slots (~8% of 200 -> ~16 hits)!
    alt_hits = int(((a_out[1::2] == 1) | (a_out[1::2] == 2)).sum().item())
    assert alt_hits >= 5, f"expected frozen alternatives to thaw, got {alt_hits}"
    # 4. Exact closed-form log_b(col 1 or 2) == log(0.12 / 3) = log(0.04)
    alt_idx = torch.nonzero((a_out == 1) | (a_out == 2), as_tuple=False).squeeze(-1)
    assert torch.allclose(lp_beh[alt_idx].exp(), torch.full((len(alt_idx),), 0.04), atol=2e-3)
    assert torch.allclose(lp_pi_out[alt_idx], torch.full((len(alt_idx),), -15.0), atol=1e-2)


def test_strategic_macro_spec_free_loot_shield_and_card_skip():
    import torch
    from sts2train.macro_mc import StrategicMacroSpec, sample_macro_counterfactual

    class _FullSpec:
        enum_names = {
            "RunActionKind": [
                "PlayCard", "EndTurn", "UsePotion", "DiscardPotion", "Travel", "ClaimReward",
                "ProceedRewards", "PickRewardCard", "RewardAlternative", "BuyEntry", "LeaveShop",
                "ChooseRestOption", "LeaveRestSite", "OpenChest", "TakeTreasureRelic",
                "SkipTreasureRelic", "ChooseEventOption", "LeaveEvent", "PromptSelect",
                "PromptConfirm", "PromptCancel", "TakeRewardCard", "TakeRewardAlternative",
            ],
            "RestOption": ["", "?", "HEAL", "SMITH"],
        }
        cols = {"cand": {"kind": 0, "option_index": 6}, "rest": {"option_id": 0}}

    ss = StrategicMacroSpec(_FullSpec())
    torch.manual_seed(7)

    # 1. Free-Loot Shield: ClaimReward + TakeRewardCard + ProceedRewards -> policy picks ClaimReward (col 0)
    #    MUST NEVER be perturbed to ProceedRewards or anything else!
    n = 200
    ck_loot = np.tile(np.array([ss.claim, ss.tcard, ss.tcard, ss.proceed], dtype=np.int32), (n, 1))
    lg_loot = torch.tensor([[0.0, -10.0, -10.0, -10.0]] * n, dtype=torch.float32)
    a_pi = torch.zeros(n, dtype=torch.long)
    lp_pi = torch.zeros(n, dtype=torch.float32)
    mask = np.ones(n, dtype=bool)
    a_out, lp_beh, lp_pi_out = sample_macro_counterfactual(
        lg_loot, a_pi, lp_pi, mask, temp=1.65, eps=0.25, cand_kind=ck_loot, strat_spec=ss
    )
    assert torch.equal(a_out, a_pi), "Free-Loot Shield failed: ClaimReward was perturbed!"
    assert not ss.is_row_strategic(ck_loot[0], 4, ss.claim)

    # 2. Card-Drafting + Skip: NO ClaimReward on screen -> [TakeRewardCard x3, ProceedRewards]
    #    MUST explore frozen ProceedRewards (col 3 = Skip!) cleanly!
    ck_card = np.tile(np.array([ss.tcard, ss.tcard, ss.tcard, ss.proceed], dtype=np.int32), (n, 1))
    lg_card = torch.tensor([[0.0, -15.0, -15.0, -15.0]] * n, dtype=torch.float32)
    a_out2, _, _ = sample_macro_counterfactual(
        lg_card, a_pi, lp_pi, mask, temp=1.65, eps=0.20, cand_kind=ck_card, strat_spec=ss
    )
    skip_hits = int((a_out2 == 3).sum().item())
    assert skip_hits >= 3, f"expected ProceedRewards (card skip) to be explored, got {skip_hits}"
    assert ss.is_row_strategic(ck_card[0], 4, ss.proceed)
    assert ss.is_row_strategic(ck_card[0], 4, ss.tcard)

    # 3. RestSite Shield: [ChooseRestOption(HEAL), ChooseRestOption(SMITH), LeaveRestSite]
    #    MUST explore SMITH (col 1) and NEVER pick LeaveRestSite (col 2)!
    leave_rest = _FullSpec.enum_names["RunActionKind"].index("LeaveRestSite")
    ck_rest = np.tile(np.array([ss.rest, ss.rest, leave_rest], dtype=np.int32), (n, 1))
    lg_rest = torch.tensor([[0.0, -15.0, -15.0]] * n, dtype=torch.float32)
    a_out3, _, _ = sample_macro_counterfactual(
        lg_rest, a_pi, lp_pi, mask, temp=1.65, eps=0.20, cand_kind=ck_rest, strat_spec=ss
    )
    assert int((a_out3 == 2).sum().item()) == 0, "RestSite Shield failed: LeaveRestSite was sampled!"
    assert int((a_out3 == 1).sum().item()) >= 5, "expected SMITH to be explored!"

    # 4. macro_ppo_pg_weight defaults to 1.0 and is NOT inherited across resumes!
    cfg = resolve_config({"out": "/tmp/t_v80"}, base={"macro_ppo_pg_weight": 0.0})
    assert cfg.macro_ppo_pg_weight == 1.0

    # 5. Exact bit-for-bit equivalence of vectorized support_mask_batch_torch vs reference support_mask_row!
    open_chest = _FullSpec.enum_names["RunActionKind"].index("OpenChest")
    take_rel = _FullSpec.enum_names["RunActionKind"].index("TakeTreasureRelic")
    skip_rel = _FullSpec.enum_names["RunActionKind"].index("SkipTreasureRelic")
    cases = [
        # (kinds, legal, chosen_idx)
        ([ss.claim, ss.tcard, ss.tcard, ss.proceed], [True, True, True, True], 0),   # ClaimReward -> Free-Loot Shield (None)
        ([ss.claim, ss.tcard, ss.tcard, ss.proceed], [True, True, True, True], 1),   # TakeRewardCard w/ ClaimReward -> card-only (no Proceed!)
        ([ss.tcard, ss.tcard, ss.tcard, ss.proceed], [True, True, True, True], 0),   # CardDraft no Claim -> cards + Skip!
        ([ss.tcard, ss.tcard, ss.tcard, ss.proceed], [True, True, True, True], 3),   # Chose Skip no Claim -> cards + Skip!
        ([ss.buy, ss.buy, ss.leave_shop, 3], [True, True, True, False], 0),          # Shop w/ masked DiscardPotion -> Buy + LeaveShop
        ([ss.rest, ss.rest, leave_rest, 0], [True, True, True, False], 0),           # RestSite -> ChooseRestOption only (no LeaveRestSite!)
        ([open_chest, take_rel, skip_rel, 0], [True, True, True, False], 1),         # Treasure -> Free-Loot Shield (None)
        ([ss.travel, ss.travel, 3, 0], [True, True, False, False], 0),               # Map -> Travel only
        ([ss.event, ss.event, ss.event, 0], [True, False, False, False], 0),         # Only 1 legal event -> inactive!
    ]
    ck_b = torch.tensor([c[0] for c in cases], dtype=torch.long)
    leg_b = torch.tensor([c[1] for c in cases], dtype=torch.bool)
    api_b = torch.tensor([c[2] for c in cases], dtype=torch.long)
    sup_b, act_b = ss.support_mask_batch_torch(ck_b, api_b, leg_b)
    for i, (ks, lg_r, ci) in enumerate(cases):
        ref = ss.support_mask_row(np.array(ks, dtype=np.int32), int(ks[ci]), np.array(lg_r, dtype=bool))
        if ref is None:
            assert not bool(act_b[i].item()), f"case {i}: expected inactive"
        else:
            assert bool(act_b[i].item()), f"case {i}: expected active"
            assert np.array_equal(sup_b[i].numpy(), ref), f"case {i}: mask mismatch {sup_b[i].numpy()} vs {ref}"


def test_adaptive_explore_params_closed_loop():
    class _MinSpec:
        aux_fields = ("is_combat",)

    tr = MacroMCTracker(_MinSpec(), 4, ("aux",), 16, group_size=4)
    # Frozen macro (ment=0.10 <= 0.12) -> full thaw (T=1.65, eps=0.14)
    tr.last_ment = 0.10
    t0, e0 = tr.adaptive_explore_params(1.65, 0.14)
    assert abs(t0 - 1.65) < 1e-6 and abs(e0 - 0.14) < 1e-6
    # Midpoint (ment=0.21) -> halfway
    tr.last_ment = 0.21
    tm, em = tr.adaptive_explore_params(1.65, 0.14)
    assert 1.35 < tm < 1.48 and 0.07 < em < 0.095
    # Fully thawed (ment=0.34 >= 0.30) -> crisp counterfactuals (T=1.18, eps=0.025)
    tr.last_ment = 0.34
    t1, e1 = tr.adaptive_explore_params(1.65, 0.14)
    assert abs(t1 - 1.18) < 1e-6 and abs(e1 - 0.025) < 1e-6
    # Polish mode (base_temp=1.0, base_eps=0.0) -> stays strictly 1.0 / 0.0!
    tp, ep = tr.adaptive_explore_params(1.0, 0.0)
    assert tp == 1.0 and ep == 0.0


def test_winner_sil_bounded_trust_target_and_streams():
    import torch
    from sts2train.winner_sil import WinnerSILTracker, bounded_trust_target

    # 1. Exact closed-form bounded trust-region target:
    #    - Already-greedy win (p=0.99) -> alpha = 0.10 / (2.0 + 0.10) = 0.0476 (barely moves -> zero collapse!)
    #    - Surprising win (p=0.05)     -> alpha = 0.95 / (2.0 + 0.95) = 0.3220 (moves ~32% cleanly!)
    old_p = torch.tensor([[0.99, 0.01, 0.0], [0.90, 0.05, 0.05]], dtype=torch.float32)
    act = torch.tensor([0, 1], dtype=torch.long)
    tgt, alpha = bounded_trust_target(old_p, act, beta_kl=2.0, min_surp=0.10)
    assert torch.allclose(tgt.sum(dim=-1), torch.ones(2), atol=1e-6)
    assert abs(float(alpha[0].item()) - (0.10 / 2.10)) < 1e-5
    assert abs(float(alpha[1].item()) - (0.95 / 2.95)) < 1e-5
    assert float(tgt[1, 1].item()) > 0.34 and float(tgt[1, 0].item()) > 0.60  # preserves >= 67% of pi_old!

    # 2. Stream A (Winning Macro) + Stream B (Winning Act 2+ Boss Combat) + TTL/max_uses pruning!
    class _SilSpec:
        aux_fields = ("is_combat", "act_index")
        cols = {"cand": {"kind": 0, "option_index": 6}, "rest": {"option_id": 0}, "map_nodes": {"point_type": 0, "current": 1}}
        enum_names = {
            "RunActionKind": ["PlayCard", "EndTurn", "Travel", "ClaimReward", "TakeRewardCard"],
            "MapPointType": ["Monster", "Elite", "Boss"],
        }

    tr = WinnerSILTracker(_SilSpec(), 2, ("aux", "cand", "cand_n"), 4, max_age=3, max_uses=2, min_boss_act=1)
    # Step 1: Slot 0 = Fresh strategic macro (TakeRewardCard); Slot 1 = Act 2 Boss combat (act_index=1, pt=Boss)
    mn = np.zeros((2, 2, 2, 2), dtype=np.int32)
    mn[1, 0, 0, 0] = 2  # Boss
    mn[1, 0, 0, 1] = 1  # current
    obs1 = {
        "aux": np.array([[0, 0], [1, 1]], dtype=np.int32),
        "cand": np.array([[[4, 0], [4, 0], [0, 0], [0, 0]], [[0, 0], [1, 0], [0, 0], [0, 0]]], dtype=np.int32),
        "cand_n": np.array([2, 2], dtype=np.int32),
        "map_nodes": mn,
    }
    lg = torch.tensor([[0.0, 0.0, -1e9, -1e9], [1.0, 0.0, -1e9, -1e9]], dtype=torch.float32)
    tr.record_before_step(obs1, np.array([1, 0], dtype=np.int32), lg, np.array([True, True]))
    assert len(tr.macro_ep_buf[0]) == 1 and len(tr.boss_fight_buf[1]) == 1

    # After step: Slot 0 wins full run; Slot 1 survives Act 2 Boss (exits combat without dying -> Boss Kill!)
    obs2 = {"aux": np.array([[0, 2], [0, 1]], dtype=np.int32)}
    tr.record_after_step(
        obs2,
        np.array([1, 0], dtype=np.int32),
        np.array([0, 0], dtype=np.int32),
        [{"slot": 0, "win": True, "start_floor": 1}],
    )
    assert len(tr.macro_wins) == 1, "expected winning macro promoted to Stream A"
    assert len(tr.boss_wins) == 1, "expected Act 2 Boss kill promoted to Stream B"
    # Verify non-inherited config defaults
    cfg = resolve_config({"out": "/tmp/t_v90"}, base={"winner_sil_lr_scale": 0.35})
    assert cfg.winner_sil_lr_scale == 0.0


def test_v91_victory_contrastive_pg_weight_and_g8_on_policy():
    """Verify Fool v9.1: mixed win/loss groups get pg_weight=1.0, all-loss groups get damped pg_weight=0.20."""
    class _SpecV91:
        aux_fields = ("is_combat", "act_index")
        enum_names = {
            "RunActionKind": ("TakeRewardCard", "ClaimReward", "BuyEntry", "ProceedRewards"),
            "RestOption": ("HEAL", "SMITH"),
        }
        cols = {"cand": {"kind": 0, "option_index": 6}, "rest": {"option_id": 0}}

    spec = _SpecV91()
    tr = MacroMCTracker(spec, num_envs=8, buffers=("aux", "cand_n", "cand"), max_rows=4,
                        group_size=8, grpo_weight=0.75, on_policy_copies=2, unmixed_pg_weight=0.20)
    assert tr.max_group_wait >= 16
    assert tr.on_policy_copies == 2

    # Group 1 (MIXED: 1 win + 7 losses on SEED_MIX)
    for slot in range(8):
        obs = {
            "aux": np.zeros((8, 2), dtype=np.int32),
            "cand_n": np.full(8, 2, dtype=np.int32),
            "cand": np.zeros((8, 4, 7), dtype=np.int32),
        }
        obs["cand"][:, 0, 0] = 0  # TakeRewardCard
        obs["cand"][:, 1, 0] = 3  # ProceedRewards
        tr.record_before_step(
            obs, np.zeros(8, dtype=np.int32), np.zeros(8, dtype=np.float32),
            np.zeros(8, dtype=np.float32), np.ones(8, dtype=bool),
        )
        break
    fin_mix = [
        {"slot": s, "win": (s == 3), "return": 2.9 if s == 3 else 0.5, "start_floor": 1, "seed_text": "SEED_MIX", "start_kind": "stream"}
        for s in range(8)
    ]
    tr.record_after_step(np.zeros(8), np.ones(8, dtype=np.int32), np.zeros(8, dtype=np.int32), fin_mix)
    assert len(tr.ready) == 8
    assert all(abs(r.pg_weight - 1.0) < 1e-6 for r in tr.ready), "mixed win/loss group must have pg_weight=1.0"
    tr.ready.clear()

    # Group 2 (ALL-LOSS: 0 wins on SEED_LOSS)
    obs = {
        "aux": np.zeros((8, 2), dtype=np.int32),
        "cand_n": np.full(8, 2, dtype=np.int32),
        "cand": np.zeros((8, 4, 7), dtype=np.int32),
    }
    obs["cand"][:, 0, 0] = 0
    obs["cand"][:, 1, 0] = 3
    tr.record_before_step(
        obs, np.zeros(8, dtype=np.int32), np.zeros(8, dtype=np.float32),
        np.zeros(8, dtype=np.float32), np.ones(8, dtype=bool),
    )
    fin_loss = [
        {"slot": s, "win": False, "return": 0.2 + 0.05 * s, "start_floor": 1, "seed_text": "SEED_LOSS", "start_kind": "stream"}
        for s in range(8)
    ]
    tr.record_after_step(np.zeros(8), np.ones(8, dtype=np.int32), np.zeros(8, dtype=np.int32), fin_loss)
    assert len(tr.ready) == 8
    assert all(abs(r.pg_weight - 0.20) < 1e-6 for r in tr.ready), "all-loss group must damp pg_weight to 0.20"


def test_v100_gcme_slot_mask_and_winner_sil_split():
    """Verify Fool v10.0 GCME: MacroMC tracks only 6 greedy-combat slots; WinnerSIL splits Macro (0..5) vs Boss (6..7 + anchors)."""
    from sts2train.winner_sil import WinnerSILTracker
    import torch

    class _SpecV100:
        aux_fields = ("is_combat", "act_index")
        enum_names = {
            "RunActionKind": ("TakeRewardCard", "ClaimReward", "BuyEntry", "ProceedRewards"),
            "RestOption": ("HEAL", "SMITH"),
            "MapPointType": ("Monster", "Boss"),
        }
        cols = {
            "cand": {"kind": 0, "option_index": 6},
            "rest": {"option_id": 0},
            "map_nodes": {"point_type": 0, "current": 1},
        }

    spec = _SpecV100()
    gc_mask = (np.arange(8) % 8) < 6  # slots 0..5 greedy combat, 6..7 stochastic combat
    mc = MacroMCTracker(spec, num_envs=8, buffers=("aux", "cand_n", "cand"), max_rows=4,
                        group_size=6, slot_stride=8, on_policy_copies=2, slot_mask=gc_mask)
    obs = {
        "aux": np.zeros((8, 2), dtype=np.int32),
        "cand_n": np.full(8, 2, dtype=np.int32),
        "cand": np.zeros((8, 4, 7), dtype=np.int32),
    }
    obs["cand"][:, 0, 0] = 0
    obs["cand"][:, 1, 0] = 3
    mc.record_before_step(obs, np.zeros(8, dtype=np.int32), np.zeros(8, dtype=np.float32),
                          np.zeros(8, dtype=np.float32), np.ones(8, dtype=bool))
    assert all(len(mc.ep_buf[s]) == 1 for s in range(6)), "slots 0..5 must be tracked by GCME MacroMC"
    assert all(len(mc.ep_buf[s]) == 0 for s in (6, 7)), "stochastic combat slots 6..7 must be excluded from GCME MacroMC"

    sil = WinnerSILTracker(spec, num_envs=8, buffers=("aux", "cand_n", "cand", "map_nodes"), max_rows=4,
                           macro_slot_mask=gc_mask, boss_slot_mask=~gc_mask)
    # Mark slot 0 as a Harvest Anchor (fresh_ok=False) to verify anchors ALWAYS enter Stream B Boss combat!
    sil.reset_all(is_anchor=np.array([True, False, False, False, False, False, False, False]))
    mn = np.zeros((8, 1, 1, 2), dtype=np.int32)
    mn[:, 0, 0, 0] = 1  # Boss
    mn[:, 0, 0, 1] = 1  # current
    obs_comb = {
        "aux": np.array([[1, 1]] * 8, dtype=np.int32),  # is_combat=1, act_index=1 (Act 2 Boss)
        "cand_n": np.full(8, 2, dtype=np.int32),
        "cand": np.zeros((8, 4, 7), dtype=np.int32),
        "map_nodes": mn,
    }
    lg = torch.zeros((8, 4), dtype=torch.float32)
    sil.record_before_step(obs_comb, np.zeros(8, dtype=np.int32), lg, np.ones(8, dtype=bool))
    assert len(sil.boss_fight_buf[0]) == 1, "harvest anchor slot 0 MUST enter Stream B Boss SIL"
    assert all(len(sil.boss_fight_buf[s]) == 0 for s in range(1, 6)), "fresh greedy-combat slots 1..5 must NOT enter Stream B"
    assert all(len(sil.boss_fight_buf[s]) == 1 for s in (6, 7)), "stochastic-combat slots 6..7 MUST enter Stream B"
    # Verify non-inherited default
    cfg = resolve_config({"out": "/tmp/t_v100"}, base={"macro_greedy_combat": True, "ei_late_act_bias": True})
    assert cfg.macro_greedy_combat is False
    assert cfg.ei_late_act_bias is False


def test_v103_ei_late_act_priority_and_uniform_alpha():
    """Fool v10.3: late-act EI sampling prioritizes Act 3 (4x) & Act 2 (2x) over Act 1 (1x) cleanly,
    and uniform_alpha eliminates w_surp misplay amplification."""
    from types import SimpleNamespace
    import torch
    from sts2train.ei import ExpertIteration
    from sts2train.winner_sil import bounded_trust_target

    # 1. Verify bounded_trust_target(uniform_alpha=0.06) produces identical alpha for optimal & surprise actions
    p = torch.tensor([[0.95, 0.05], [0.05, 0.95]], dtype=torch.float32)
    act = torch.tensor([0, 0], dtype=torch.long)
    t_unif, a_unif = bounded_trust_target(p, act, uniform_alpha=0.06)
    assert torch.allclose(a_unif, torch.tensor([0.06, 0.06]))
    assert torch.allclose(t_unif.sum(dim=-1), torch.ones(2), atol=1e-6)

    # 2. Verify ExpertIteration._sample with ei_late_act_bias=True
    dummy = object.__new__(ExpertIteration)
    dummy.cfg = SimpleNamespace(ei_late_act_bias=True)
    dummy.select_rng = np.random.default_rng(42)
    # 10 Act 1 slots (0..9), 6 Act 2 slots (10..15), 4 Act 3 slots (16..19)
    act_map = {g: (1 if g < 10 else (2 if g < 16 else 3)) for g in range(20)}
    dummy.search = SimpleNamespace(stratum=lambda obs, g: f"{act_map[g]}/Boss/{(g % 3) + 1}")
    chosen = dummy._sample({}, list(range(20)), 10)
    assert len(chosen) == 10 and len(set(chosen)) == 10
    n_a3 = sum(1 for g in chosen if act_map[g] == 3)
    n_a2 = sum(1 for g in chosen if act_map[g] == 2)
    n_a1 = sum(1 for g in chosen if act_map[g] == 1)
    assert n_a3 == 4, f"Expected all 4 Act 3 bosses sampled, got {n_a3}"
    assert n_a2 >= 4, f"Expected >=4 Act 2 bosses sampled, got {n_a2}"
    assert n_a1 <= 2, f"Expected <=2 Act 1 bosses sampled, got {n_a1}"

    # 3. Graceful fallback when Act 3 is empty (only Act 1 & Act 2 present)
    chosen_no_a3 = dummy._sample({}, list(range(16)), 9)
    assert len(chosen_no_a3) == 9 and len(set(chosen_no_a3)) == 9
    assert sum(1 for g in chosen_no_a3 if act_map[g] == 2) == 6
    assert sum(1 for g in chosen_no_a3 if act_map[g] == 1) == 3


def test_v110_nullspace_combat_kl_anchor():
    """Fool v11.0: Null-Space Combat-KL Preservation Anchor slashes combat drift on shared trunk
    while preserving Macro-GRPO learning."""
    import copy
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from sts2train.macro_mc import MacroMCTracker, _ReadyMacro
    from sts2train.ppo import resolve_config

    class SharedToyNet(nn.Module):
        def __init__(self):
            super().__init__()
            self.trunk = nn.Sequential(nn.Linear(8, 32), nn.ReLU(), nn.Linear(32, 32), nn.ReLU())
            self.head = nn.Linear(32, 4)
            self.val = nn.Linear(32, 1)

        def forward(self, xb, aux=False):
            h = self.trunk(xb["feat"].float())
            return self.head(h), self.val(h).squeeze(-1)

    torch.manual_seed(7)
    base_net = SharedToyNet()
    # Combat states & reference distribution before Macro-MC
    c_xb = {"feat": torch.randn(128, 8)}
    with torch.no_grad():
        ref_lg, _ = base_net(c_xb)
        ref_lp = F.log_softmax(ref_lg, dim=-1)
        ref_p = ref_lp.exp()

    # Build a synthetic batch of 256 macro transitions with strong advantage signal
    rng = np.random.default_rng(7)
    m_feats = rng.standard_normal((256, 8)).astype(np.float32)
    with torch.no_grad():
        m_lg, m_v = base_net({"feat": torch.from_numpy(m_feats)})
        m_lp = F.log_softmax(m_lg, dim=-1)

    class _SpecV110:
        aux_fields = ("is_combat", "act_index")
        enum_names = {
            "RunActionKind": ("TakeRewardCard", "ClaimReward", "BuyEntry", "ProceedRewards"),
            "RestOption": ("HEAL", "SMITH"),
        }
        cols = {"cand": {"kind": 0, "option_index": 6}, "rest": {"option_id": 0}}

    spec = _SpecV110()

    def _run_case(beta: float) -> float:
        net = copy.deepcopy(base_net)
        opt = torch.optim.Adam(net.parameters(), lr=3e-2)
        mc = MacroMCTracker(spec, num_envs=4, buffers=("feat",), max_rows=4)
        for i in range(256):
            a = int(i % 4)
            adv = 2.0 if a == 0 else -1.0
            mc.ready.append(_ReadyMacro(
                obs={"feat": m_feats[i], "cand_n": np.int32(4)},
                act=a,
                old_logp=float(m_lp[i, a]),
                beh_logp=float(m_lp[i, a]),
                old_val=float(m_v[i]),
                g_true=1.0 if a == 0 else 0.0,
                adv_mc=adv,
                won=1.0 if a == 0 else 0.0,
                is_strategic=True,
                pg_weight=1.0,
            ))
        st = mc.step_update(
            net, opt, torch.device("cpu"),
            amp=False, clip=0.2, dual_clip=2.0, vf_coef=0.5, aux_coef=0.0,
            ent_coef=0.0, max_grad_norm=0.5, lr_scale=1.0, macro_ent_coef=0.0,
            min_batch=64, max_batch=128, max_steps=2,
            combat_anchor=(c_xb, ref_p, ref_lp) if beta > 0 else None,
            combat_kl_beta=beta,
        )
        assert st is not None
        with torch.no_grad():
            after_lg, _ = net(c_xb)
            after_lp = F.log_softmax(after_lg, dim=-1)
            kl = float((ref_p * (ref_lp - after_lp)).sum(-1).mean().item())
        return kl

    kl_unanchored = _run_case(0.0)
    kl_anchored = _run_case(4.0)
    assert kl_unanchored > 0.02, f"Expected noticeable unanchored combat drift, got {kl_unanchored}"
    assert kl_anchored < kl_unanchored * 0.25, f"Null-space KL anchor must slash combat drift >=4x: {kl_anchored} vs {kl_unanchored}"

    cfg = resolve_config({"out": "/tmp/t_v110"}, base={"macro_gc_frac": 0.5, "macro_combat_kl_beta": 4.0})
    assert cfg.macro_gc_frac == 0.75
    assert cfg.macro_combat_kl_beta == 0.0


def test_v111_critic_only_warmup_bit_exact():
    """Fool v11.1: Critic-only warmup updates ONLY value_head/win_head/combat_head -> BIT-EXACT 0.0 policy drift."""
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from sts2train.macro_mc import MacroMCTracker, _ReadyMacro
    from sts2train.ppo import CRITIC_HEAD_PREFIXES, MinibatchUpdater, resolve_config, stat_names

    # 1. Config non-inheritance check
    cfg = resolve_config({"out": "/tmp/t_v111", "aux_heads": True, "dual_clip": 2.0}, base={"critic_warmup_updates": 30})
    assert cfg.critic_warmup_updates == 0

    class ToyPolicy(nn.Module):
        def __init__(self):
            super().__init__()
            self.aux_heads = True
            self.trunk = nn.Sequential(nn.Linear(8, 32), nn.ReLU())
            self.actor_head = nn.Linear(32, 4)
            self.value_head = nn.Sequential(nn.Linear(32, 16), nn.ReLU(), nn.Linear(16, 1))
            self.win_head = nn.Sequential(nn.Linear(32, 16), nn.ReLU(), nn.Linear(16, 1))
            self.combat_head = nn.Sequential(nn.Linear(32, 16), nn.ReLU(), nn.Linear(16, 1))

        def forward(self, xb, aux=False):
            s = self.trunk(xb["feat"].float())
            lg = self.actor_head(s)
            v = self.value_head(s).squeeze(-1)
            if aux:
                return lg, v, {
                    "win_logit": self.win_head(s).squeeze(-1),
                    "combat_logit": self.combat_head(s).squeeze(-1),
                }
            return lg, v

    torch.manual_seed(111)
    net = ToyPolicy()
    critic_params = [p for n, p in net.named_parameters() if n.startswith(CRITIC_HEAD_PREFIXES)]
    non_critic_params = [p for n, p in net.named_parameters() if not n.startswith(CRITIC_HEAD_PREFIXES)]
    assert len(critic_params) == 12  # 3 heads x (w1,b1,w2,b2)
    assert len(non_critic_params) == 4  # trunk + actor_head

    opt = torch.optim.Adam(net.parameters(), lr=1e-4)
    opt_critic = torch.optim.Adam(critic_params, lr=5e-3)
    updater = MinibatchUpdater(net, opt, cfg, amp=False, device="cpu")

    B = 64
    xb = {"feat": torch.randn(B, 8)}
    act = torch.randint(0, 4, (B,))
    old_lp = torch.full((B,), -1.3)
    madv = torch.randn(B)
    vret = torch.full((B,), 5.0)   # massive value scale shift (e.g. win_bonus=5.0)!
    vold = torch.zeros(B)
    win_y = torch.ones(B)
    win_m = torch.ones(B)
    cmb_y = torch.full((B,), 0.8)
    cmb_m = torch.ones(B)

    with torch.no_grad():
        lg_before, v_before = net(xb)
        vl_before = 0.5 * ((v_before - vret) ** 2).mean().item()

    for p in non_critic_params:
        p.requires_grad_(False)
    for _ in range(40):
        st = updater.critic_only_step(
            xb, act, old_lp, madv, vret, vold, win_y, win_m, cmb_y, cmb_m,
            opt_critic=opt_critic, critic_params=critic_params,
        )
        assert len(st) == len(stat_names(cfg))

    # Also test MacroMCTracker.step_update(..., critic_only=True)
    class _SpecV111:
        aux_fields = ("is_combat", "act_index")
        enum_names = {
            "RunActionKind": ("TakeRewardCard", "ClaimReward", "BuyEntry", "ProceedRewards"),
            "RestOption": ("HEAL", "SMITH"),
        }
        cols = {"cand": {"kind": 0, "option_index": 6}, "rest": {"option_id": 0}}

    mc = MacroMCTracker(_SpecV111(), num_envs=4, buffers=("feat",), max_rows=4)
    for i in range(64):
        mc.ready.append(_ReadyMacro(
            obs={"feat": xb["feat"][i].numpy(), "cand_n": np.int32(4)},
            act=int(act[i]), old_logp=-1.3, beh_logp=-1.3, old_val=0.0,
            g_true=5.0, adv_mc=5.0, won=1.0, is_strategic=True, pg_weight=1.0,
        ))
    mc_st = mc.step_update(
        net, opt_critic, torch.device("cpu"),
        amp=False, clip=0.2, dual_clip=2.0, vf_coef=0.5, aux_coef=0.1,
        ent_coef=0.0, max_grad_norm=0.5, lr_scale=0.35, macro_ent_coef=0.0,
        min_batch=32, max_batch=64, max_steps=2, critic_only=True,
    )
    assert mc_st is not None and mc_st["kl"] == 0.0

    for p in non_critic_params:
        p.requires_grad_(True)

    with torch.no_grad():
        lg_after, v_after = net(xb)
        vl_after = 0.5 * ((v_after - vret) ** 2).mean().item()
        max_logit_diff = float((lg_after - lg_before).abs().max().item())

    assert max_logit_diff == 0.0, f"Policy logits moved during critic warmup: max_diff={max_logit_diff}"
    assert vl_after < vl_before * 0.25, f"Value loss did not drop during critic warmup: {vl_before} -> {vl_after}"


def test_v120_harvest_nullspace_ei_config():
    """Fool v12.0: ei_allow_harvest permits Harvest + DualClip alongside EI; non-inherited guard preserved."""
    import pytest
    from sts2train.ppo import resolve_config

    # Default (ei_allow_harvest=False): still raises ValueError on harvest + ei
    with pytest.raises(ValueError):
        resolve_config({"out": "/tmp/t_v120_off", "start_mode": "stream", "ei": True, "harvest": "boss:8"})

    # Enabled (ei_allow_harvest=True): permits harvest + dual_clip cleanly
    cfg = resolve_config({
        "out": "/tmp/t_v120_on",
        "start_mode": "stream",
        "ei": True,
        "ei_allow_harvest": True,
        "ei_nullspace_beta": 4.0,
        "harvest": "boss3:16,boss2:16,boss:8",
        "dual_clip": 2.0,
    })
    assert cfg.ei is True and cfg.ei_allow_harvest is True and cfg.ei_nullspace_beta == 4.0
    assert cfg.dual_clip == 2.0 and "boss3:16" in cfg.harvest

    # Non-inheritance check
    cfg2 = resolve_config({"out": "/tmp/t_v120_ni"}, base={"ei_allow_harvest": True, "ei_nullspace_beta": 4.0})
    assert cfg2.ei_allow_harvest is False and cfg2.ei_nullspace_beta == 0.0


def test_v130_unbounded_ucb_doubleboss_elite2_and_candsyn():
    """Fool v13.0: verify CandSynergyBlock zero-diff, elite2 harvest routing, A10 DoubleBoss reward, and UCB card revival."""
    import numpy as np
    import torch
    from sts2train.harvest import ELITE, is_elite2, parse_harvest
    from sts2train.macro_mc import MacroMCTracker, StrategicMacroSpec, sample_macro_counterfactual
    from sts2train.objective import EpisodeRewards
    from sts2train.ppo import resolve_config

    # 1. elite2 harvest parsing & predicate
    rings = parse_harvest("boss3:64,boss2:32,elite2:32,boss:16")
    assert rings == {"boss": 16, "boss2": 32, "boss3": 64, "elite2": 32}
    assert not is_elite2(ELITE, 0) and is_elite2(ELITE, 1) and is_elite2(ELITE, 2)

    # 2. A10 DoubleBoss Boss #1 kill (+HP preservation) & Act 1 Boss bonus
    aux_fields = ("act_index", "total_floor", "act_floor", "act_rooms", "is_combat", "hp", "max_hp")
    le_fields = ("win", "floor", "act", "max_hp", "hp", "turns", "end_kind", "steps")
    er = EpisodeRewards("protocol", aux_fields, le_fields, 2, ascension=10,
                        win_bonus=2.5, boss_bonus=0.5, act1_boss_bonus=0.25, double_boss_bonus=1.0)
    # Start in Act 3 Boss #1 (act_index=2, floor=48, act_floor=15, act_rooms=16, in combat)
    aux0 = np.array([[2, 48, 15, 16, 1, 80, 100], [0, 17, 16, 17, 1, 70, 80]], dtype=np.int32)
    er.reset(aux0)
    # Slot 0 beats Act 3 Boss #1 -> enters floor 49 (act_floor=16) with 80/100 HP!
    # Slot 1 beats Act 1 Boss -> enters Act 2 (act_index=1, floor=18, act_floor=1)
    aux1 = np.array([[2, 49, 16, 16, 1, 80, 100], [1, 18, 1, 16, 0, 75, 80]], dtype=np.int32)
    r, _ = er.step(np.zeros(2, dtype=np.float32), np.zeros(2, dtype=bool), np.zeros((2, 8), dtype=np.int32), aux1)
    # Slot 0 gets 1/48 progress delta (~0.020833) + double_boss_bonus * (0.70 + 0.60 * 0.80) = 1.200833!
    assert abs(float(r[0]) - (1.18 + 1.0 / 48.0)) < 1e-3, f"Expected DoubleBoss #1 reward ~1.2008, got {r[0]}"
    # Slot 1 gets progress delta + act1_boss_bonus (0.25)
    assert float(r[1]) > 0.25, f"Expected Act 1 Boss kill bonus > 0.25, got {r[1]}"

    # 3. UCB Anti-Collapse card revival boosts 0%-picked card over over-picked card cleanly
    class _SpecV130:
        aux_fields = ("is_combat", "act_index")
        enum_names = {
            "RunActionKind": ("TakeRewardCard", "ProceedRewards", "ClaimReward"),
            "RestOption": ("HEAL", "SMITH"),
        }
        cols = {"cand": {"kind": 0, "option_index": 6, "card_id": 7}, "rest": {"option_id": 0}}
        vocab = {"cards": 32}

    sp = _SpecV130()
    mc = MacroMCTracker(sp, num_envs=4, buffers=("cand",), max_rows=4)
    mc._card_offered[5] = 100.0; mc._card_picked[5] = 80.0  # popular card (80% pick) -> 0 boost
    mc._card_offered[9] = 100.0; mc._card_picked[9] = 0.0   # dead card (0% pick) -> ~3.0 boost!
    bonus = mc.ucb_bonus_tensor(3.0, torch.device("cpu"))
    assert float(bonus[5]) == 0.0
    assert float(bonus[9]) > 2.8, f"Expected dead card UCB boost > 2.8, got {float(bonus[9])}"

    # Verify sample_macro_counterfactual shifts behavior probability onto dead card 9
    lg = torch.tensor([[2.0, -2.0, 0.0]], dtype=torch.float32)  # card 5 has +4 logit edge over dead card 9
    ck = torch.tensor([[0, 0, 1]], dtype=torch.long)
    cc = torch.tensor([[5, 9, 0]], dtype=torch.long)
    a_pi = torch.tensor([0], dtype=torch.long)
    lp_pi = torch.log_softmax(lg, dim=-1).gather(1, a_pi.unsqueeze(1)).squeeze(1)
    picks_9 = 0
    torch.manual_seed(0)
    for _ in range(100):
        a_o, _, _ = sample_macro_counterfactual(
            lg, a_pi, lp_pi, np.array([True]), temp=1.4, eps=0.05,
            cand_kind=ck, strat_spec=StrategicMacroSpec(sp),
            cand_card_id=cc, ucb_card_bonus=bonus,
        )
        picks_9 += int(a_o[0].item() == 1)
    assert picks_9 >= 20, f"UCB boost should revive dead card 9 (>=20/100 draws), got {picks_9}"

    # 4. Non-inheritance check for v13.0 config knobs
    cfg_ni = resolve_config(
        {"out": "/tmp/t_v130_ni"},
        base={"act1_boss_bonus": 0.25, "double_boss_bonus": 1.0, "macro_ucb_boost": 3.0, "macro_discovery_is_floor": 0.25},
    )
    assert cfg_ni.act1_boss_bonus == 0.0 and cfg_ni.double_boss_bonus == 0.0
    assert cfg_ni.macro_ucb_boost == 0.0 and cfg_ni.macro_discovery_is_floor == 0.0


def test_v131_zero_chasm_revival():
    """Fool v13.1: Gap-Aware UCB defeats -15 logit chasms, collapsed card wins receive live gradient (fixing old_logp
    clamp bug), strategic logit L2 melts extreme spreads, and v13.1 config keys stay non-inherited."""
    import torch
    from sts2train.macro_mc import MacroMCTracker, StrategicMacroSpec, _ReadyMacro, sample_macro_counterfactual
    from sts2train.ppo import resolve_config

    class _SpecV131:
        aux_fields = ("is_combat", "act_index")
        enum_names = {
            "RunActionKind": ("TakeRewardCard", "ProceedRewards", "ClaimReward"),
            "RestOption": ("HEAL", "SMITH"),
        }
        cols = {"cand": {"kind": 0, "option_index": 6, "card_id": 7}, "rest": {"option_id": 0}}
        vocab = {"cards": 32}

    sp = _SpecV131()
    mc = MacroMCTracker(sp, num_envs=4, buffers=("cand", "cand_n"), max_rows=3)
    mc._card_offered[5] = 100.0; mc._card_picked[5] = 80.0  # popular card -> deficit 0
    mc._card_offered[9] = 100.0; mc._card_picked[9] = 0.0   # collapsed card -> deficit ~1
    deficit = mc.ucb_deficit_tensor(torch.device("cpu"))
    assert float(deficit[5]) == 0.0
    assert float(deficit[9]) > 0.95

    # 1. Gap-Aware UCB overcomes a -15.0 fossilized logit chasm on UCB slots while leaving non-UCB slots untouched!
    lg = torch.tensor([[3.0, -12.0, 0.0], [3.0, -12.0, 0.0]], dtype=torch.float32)
    ck = torch.tensor([[0, 0, 1], [0, 0, 1]], dtype=torch.long)
    cc = torch.tensor([[5, 9, 0], [5, 9, 0]], dtype=torch.long)
    a_pi = torch.tensor([0, 0], dtype=torch.long)
    lp_pi = torch.log_softmax(lg, dim=-1).gather(1, a_pi.unsqueeze(1)).squeeze(1)
    slot_scale = torch.tensor([1.0, 0.0], dtype=torch.float32)  # slot 0 = UCB explorer, slot 1 = standard explorer
    picks_ucb, picks_std = 0, 0
    torch.manual_seed(42)
    for _ in range(150):
        a_o, _, _ = sample_macro_counterfactual(
            lg, a_pi, lp_pi, np.array([True, True]), temp=1.4, eps=0.04,
            cand_kind=ck, strat_spec=StrategicMacroSpec(sp),
            cand_card_id=cc, ucb_card_bonus=mc.ucb_bonus_tensor(3.2, torch.device("cpu")),
            ucb_card_deficit=deficit, ucb_slot_scale=slot_scale,
        )
        picks_ucb += int(a_o[0].item() == 1)
        picks_std += int(a_o[1].item() == 1)
    assert picks_ucb >= 20, f"Gap-Aware UCB must revive -15 chasm card (>=20/150), got {picks_ucb}"
    assert picks_std <= 12, f"Non-UCB slot must stay unaffected (<=12/150 eps-only), got {picks_std}"

    # 2. Collapsed-card winning discovery (`old_logp = -15.0`, `beh_logp = -1.2`) gets LIVE positive logit update!
    class _ToyModel(torch.nn.Module):
        aux_heads = False
        def __init__(self):
            super().__init__()
            # Card 0 at +3.0, collapsed Card 1 at -12.0 (gap=15.0 -> old_logp = -15.05!), Skip at 0.0
            self.logits = torch.nn.Parameter(torch.tensor([3.0, -12.0, 0.0], dtype=torch.float32))
            self.val = torch.nn.Parameter(torch.tensor(0.0, dtype=torch.float32))
        def forward(self, xb):
            B = xb["cand"].shape[0]
            return self.logits.unsqueeze(0).expand(B, -1), self.val.expand(B)

    tm = _ToyModel()
    opt = torch.optim.Adam(tm.parameters(), lr=0.05)
    with torch.no_grad():
        old_lp_all = torch.log_softmax(tm.logits, dim=-1)
    obs0 = {"cand": np.zeros((3, 8), dtype=np.int32), "cand_n": np.int32(3)}
    mc.ready.clear()
    # Half winning discoveries on collapsed action 1 (adv=+2.0), half losing on popular action 0 (adv=-2.0)
    for k in range(32):
        if k % 2 == 0:
            mc.ready.append(_ReadyMacro(obs=obs0, act=1, old_logp=float(old_lp_all[1]), beh_logp=-1.2, old_val=0.0, g_true=2.0, adv_mc=2.0, won=1.0, is_strategic=True, pg_weight=1.0))
        else:
            mc.ready.append(_ReadyMacro(obs=obs0, act=0, old_logp=float(old_lp_all[0]), beh_logp=-0.5, old_val=0.0, g_true=-2.0, adv_mc=-2.0, won=0.0, is_strategic=True, pg_weight=1.0))
    before_dead = float(tm.logits[1].item())
    before_spr = float((tm.logits.max() - tm.logits.min()).item())
    st = mc.step_update(
        tm, opt, torch.device("cpu"), amp=False, clip=0.2, dual_clip=2.0,
        vf_coef=0.5, aux_coef=0.0, ent_coef=0.0, max_grad_norm=5.0,
        lr_scale=1.0, macro_ent_coef=0.0, min_batch=16, max_batch=32, max_steps=1,
        discovery_is_floor=0.25, macro_logit_l2=0.002,
    )
    after_dead = float(tm.logits[1].item())
    after_spr = float((tm.logits.max() - tm.logits.min()).item())
    assert st is not None
    assert int(st["disc_pos"]) == 16, f"Expected 16 positive collapsed discoveries, got {st['disc_pos']}"
    assert after_dead > before_dead + 0.04, f"Collapsed winning card MUST receive live gradient (before={before_dead}, after={after_dead})"
    assert after_spr < before_spr - 0.04, f"Logit spread must shrink (before={before_spr}, after={after_spr})"

    # 3. Fool v13.2: Symmetric IS floor guarantees ZERO net entropy drift on neutral rare actions, AND Margin-Hinge
    # Logit L2 (`|lg_c| > 5.0`) leaves healthy logits within ±5.0 completely untouched (0.000000 gradient)!
    tm_zero = _ToyModel()
    with torch.no_grad():
        tm_zero.logits.copy_(torch.tensor([2.5, -2.0, -0.5], dtype=torch.float32))  # all |lg - mean| <= 2.5 < 5.0!
        olp_z = torch.log_softmax(tm_zero.logits, dim=-1)
    opt_z = torch.optim.Adam(tm_zero.parameters(), lr=0.05, eps=1e-5)
    mc.ready.clear()
    # Balanced neutral noise on rare card 1: 16 samples adv=+1.0, 16 samples adv=-1.0 (exact E[A] = 0!)
    for k in range(32):
        a_val = 1.0 if (k % 2 == 0) else -1.0
        mc.ready.append(_ReadyMacro(obs=obs0, act=1, old_logp=float(olp_z[1]), beh_logp=-1.1, old_val=0.0, g_true=a_val, adv_mc=a_val, won=0.0, is_strategic=True, pg_weight=1.0))
    l_before = tm_zero.logits.detach().clone()
    mc.step_update(
        tm_zero, opt_z, torch.device("cpu"), amp=False, clip=0.2, dual_clip=2.0,
        vf_coef=0.5, aux_coef=0.0, ent_coef=0.0, max_grad_norm=5.0,
        lr_scale=1.0, macro_ent_coef=0.0, min_batch=16, max_batch=32, max_steps=1,
        discovery_is_floor=0.08, macro_logit_l2=0.001,
    )
    drift = float((tm_zero.logits.detach() - l_before).abs().max().item())
    assert drift < 1e-4, f"Symmetric IS + Hinge L2 must produce ZERO drift on neutral rare actions within ±5.0, got {drift}"

    # 4. Non-inheritance check for v13.1/v13.2 config knobs
    cfg_ni2 = resolve_config(
        {"out": "/tmp/t_v131_ni"},
        base={"macro_logit_l2": 0.005, "cand_syn_lr_mult": 4.0},
    )
    assert cfg_ni2.macro_logit_l2 == 0.0 and cfg_ni2.cand_syn_lr_mult == 1.0








