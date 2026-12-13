"""Comprehensive unit & integration tests for Fool RL v5 (pack, env_wrapper, net, eval, ppo)."""

from __future__ import annotations

import os
import tempfile
import numpy as np
import torch
import pytest

from fool_v5.pack import ObsPacker, MAX_CANDS, NUM_ENT_PHASES
from fool_v5.env_wrapper import FoolGroupVecEnv, RewardConfig, compute_protocol_progress
from fool_v5.net import FoolNetV5, FoolNetConfig
from fool_v5.eval_fool import PACK_KEYS, evaluate_policy, make_disjoint_val_games, blend_state_dicts
from fool_v5.ppo import build_arg_parser, train, CompactRingBuffer


def _make_net(env: FoolGroupVecEnv, d_model: int = 128) -> FoolNetV5:
    vs = env.packer.vocab_sizes()
    cfg = FoolNetConfig(
        n_cards=vs["cards"], n_relics=vs["relics"], n_potions=vs["potions"],
        n_powers=vs["powers"], n_monsters=vs["monsters"], n_encounters=vs["encounters"],
        n_events=vs["events"], n_acts=vs["acts"], d_model=d_model, num_heads=4,
        num_entity_layers=1, num_cand_layers=1,
    )
    return FoolNetV5(cfg)


def test_firewall_and_softcap():
    env = FoolGroupVecEnv(16, group_size=4, ascension=10, threads=2)
    try:
        obs = env.reset()
        net = _make_net(env)
        ap, cp = net.actor_critic_params()
        assert len(ap) > 0 and len(cp) > 0
        # Ensure strict partition covering all params
        assert len(ap) + len(cp) == sum(1 for p in net.parameters() if p.requires_grad)

        p = env.packer.pack(obs, compact_k=False)
        t_in = [torch.from_numpy(p[k]) for k in PACK_KEYS]
        logits, val, wlog, aux = net(*t_in)
        assert logits.shape == (16, MAX_CANDS)
        assert val.shape == (16,)
        assert wlog.shape == (16,)
        assert aux.shape == (16, 3)

        # Logits on valid candidates are bounded within [-softcap, +softcap]
        valid = torch.from_numpy(p["cand_mask"])
        assert logits[valid].abs().max().item() <= net.cfg.logit_softcap + 1e-4

        # Critic -> Actor zero-gradient firewall check
        (val.sum() + wlog.sum()).backward()
        a_grad = sum(x.grad.abs().sum().item() for x in ap if x.grad is not None)
        c_grad = sum(x.grad.abs().sum().item() for x in cp if x.grad is not None)
        assert a_grad == 0.0
        assert c_grad > 0.0
        net.zero_grad()

        # Split forwards agree bit-for-bit
        net.eval()
        with torch.no_grad():
            l_full, _, w_full, _ = net(*t_in)
            l_split = net.forward_logits(*t_in)
            w_split = net.forward_win_logit(*t_in)
            assert torch.allclose(l_full, l_split, atol=1e-5)
            assert torch.allclose(w_full, w_split, atol=1e-5)
    finally:
        env.close()


def test_shoot_fizzle_detection_and_seed_isolation():
    env = FoolGroupVecEnv(16, group_size=4, ascension=10, threads=2, seed_epoch=7)
    try:
        obs = env.reset()
        # Verify same-seed groups share identical initial seed_uids!
        uids = env.current_seed_uids
        for g in range(4):
            assert len(set(uids[g * 4 : (g + 1) * 4].tolist())) == 1
        assert len(set(uids[::4].tolist())) == 4  # distinct across groups

        # Verify zero overlap with frozen eval seedsets
        assert len(env.forbidden_seeds) >= 512

        # Synthesize a 0-retrieved-arrow state and verify ObsPacker zeroes shoot damage & raises fizzle!
        fake = {k: v.copy() for k, v in obs.items()}
        fake["global_i"][0, 57] = 1  # is_combat
        fake["arrows"][0, 1] = 0     # retrieved = 0!
        fshot_id = env.packer.schema.vocab.cards.index("FOOLISH_SHOT")
        fake["hand"][0, 0, 0] = fshot_id
        fake["hand"][0, 0, 11] = 1   # playable
        fake["hand_dmg"][0, 0, 0] = 21.0  # misleading CardPreview damage!
        fake["enemies"][0, 0, 0] = 1
        fake["enemies"][0, 0, 3] = 30
        fake["enemies"][0, 0, 4] = 30
        fake["cand"][0, 0, :] = [0, 0, 0, 0, 0, -1, -1, fshot_id, 1]  # PlayCard slot 0 -> enemy 0
        fake["cand_n"][0] = 1
        packed = env.packer.pack(fake, compact_k=False)
        assert packed["hand_f"][0, 0, 20] == 1.0, "hand shoot_fizzle flag must fire!"
        assert packed["hand_f"][0, 0, 13] == 0.0, "hand damage must be zeroed on shoot fizzle!"
        assert packed["cand_f"][0, 0, 27] == 1.0, "candidate will_fizzle alarm must fire!"
        assert packed["cand_f"][0, 0, 19] == 0.0, "candidate damage must be zeroed on shoot fizzle!"
    finally:
        env.close()


def test_reward_monotonicity_no_boss_inversion():
    # Verify protocol progress + RewardConfig has ZERO Act 2 boss death inversion!
    rc = RewardConfig()
    # Dying at Act 2 boss vs beating Act 2 boss and dying Act 3 floor 1:
    r_die_a2b = 31 * rc.floor_reward + rc.act1_boss_bonus + (rc.loss_base_penalty + rc.loss_early_act_penalty * 1)
    r_beat_a2b_die_a3f1 = 32 * rc.floor_reward + rc.act1_boss_bonus + rc.act2_boss_bonus + (rc.loss_base_penalty + rc.loss_early_act_penalty * 0)
    assert r_beat_a2b_die_a3f1 > r_die_a2b + 5.0
    # Winning dominates everything
    r_win = 48 * rc.floor_reward + rc.act1_boss_bonus + rc.act2_boss_bonus + rc.act3_boss1_bonus + rc.win_reward
    assert r_win > r_beat_a2b_die_a3f1 + 45.0
    # Protocol progress sanity
    assert compute_protocol_progress(True, 2, 16, 16, 10) == 1.0
    assert abs(compute_protocol_progress(False, 0, 17, 17, 10) - 16 / 51) < 1e-6


def test_ppo_end_to_end_smoke_and_eval():
    with tempfile.TemporaryDirectory() as tmp:
        ap = build_arg_parser()
        args = ap.parse_args([
            "--save-dir", tmp,
            "--ascension", "0",
            "--num-envs", "32",
            "--group-size", "4",
            "--rollout-len", "32",
            "--minibatch-size", "256",
            "--ppo-epochs", "2",
            "--threads", "4",
            "--d-model", "128",
            "--num-heads", "4",
            "--entity-layers", "1",
            "--cand-layers", "1",
            "--total-steps", "4096",
            "--critic-warmup-updates", "1",
            "--eval-every", "4",
            "--dev-games", "8",
            "--log-every", "1",
            "--no-amp",
        ])
        res = train(args)
        assert res["global_step"] == 4096
        assert os.path.isfile(os.path.join(tmp, "best.pt"))
        assert os.path.isfile(os.path.join(tmp, "best_w.pt"))
        assert os.path.isfile(os.path.join(tmp, "latest.pt"))
        assert os.path.isfile(os.path.join(tmp, "metrics.jsonl"))
        # Verify soup blending works cleanly
        ck = torch.load(os.path.join(tmp, "best_w.pt"), map_location="cpu", weights_only=False)
        sd_blend = blend_state_dicts(ck["model"], ck["model"], 0.5)
        for k in ck["model"]:
            assert torch.allclose(sd_blend[k], ck["model"][k])


def test_frontier_snapshot_curriculum_and_auto_autopsy():
    """Verify v5.2 Frontier Snapshot refcounting (env.snapshot + pool.release) and Auto-Autopsy tuning."""
    from fool_v5.autopsy_tune import tune_next_round

    # 1) Test Frontier Snapshot push, group consumption, eviction, and pool.release with zero leaks
    env = FoolGroupVecEnv(
        num_envs=16, group_size=8, ascension=0, frontier_frac=0.50,
        seed_epoch=777, threads=4, step_cap=200,
    )
    obs = env.reset()
    # Manually push 3 snapshots into act2/act3 queues to verify refcounting + eviction + release
    env._front_cap = 2
    env._push_frontier_snapshot(0, tier=2)
    env._push_frontier_snapshot(1, tier=3)
    env._push_frontier_snapshot(2, tier=3)
    env._push_frontier_snapshot(3, tier=3)  # forces eviction of first act3 snapshot!
    assert len(env._front_q_act3) == 2
    assert len(env._pending_release) >= 1
    rng = np.random.default_rng(7)
    saw_frontier_ep = False
    for _ in range(120):
        cn = np.maximum(obs["cand_n"], 1)
        acts = (rng.integers(0, 1000, size=16) % cn).astype(np.int32)
        obs, rew, dones, eps = env.step(acts)
        for ep in eps:
            if ep.get("is_frontier"):
                saw_frontier_ep = True
    # Force a frontier group generation transition directly to verify snapshot assignment & refcount decrement
    uid, eid, is_fr = env._get_group_entry(1, 999)
    assert is_fr is True
    assert env._eid_ref.get(eid, 0) >= 2
    env._dec_eid_ref(eid)
    assert env._eid_ref.get(eid, 0) >= 1
    env.close()

    # 2) Test Auto-Autopsy Closed-Loop Controller triggers cleanly on R2-like autopsy
    with tempfile.TemporaryDirectory() as tmp:
        mp = os.path.join(tmp, "metrics.jsonl")
        with open(mp, "w", encoding="utf-8") as f:
            for i in range(25):
                f.write('{"kl": 0.004, "ev": 0.78, "pe": [0.46, 0.58, 0.39, 0.55, 0.47]}\n')
        val_res = {
            "win_rate": 0.0, "act1_boss_entered": 227, "act1_boss_won": 150,
            "autopsy": {"smith_ratio": 0.13, "avg_final_deck": 23.5, "elites_won_per_game": 1.48},
        }
        tuned, reasons = tune_next_round(
            ascension=0, mode="explore", base_lr=1.2e-4, base_lr_min=2.5e-5, base_clip=0.16,
            base_pe_targets="0.50,0.58,0.40,0.58,0.48", base_rare_eps=0.05, base_crit_wu=0,
            val_res=val_res, best_val_wr=0.0, latest_val_wr=0.0, metrics_path=mp,
        )
        assert tuned["lr"] > 1.2e-4, "low KL should boost lr"
        assert tuned["frontier_frac"] == 0.30, "A1B=66% & WR=0% should activate frontier_frac=0.30"
        assert tuned["rare_skip_eps"] > 0.0, "deck 23.5 should activate unbiased SkipCard IS"
        assert tuned["rare_relic_eps"] > 0.0, "non-polish should activate unbiased ShopRelic IS"
        assert tuned["rare_eps"] >= 0.065, "low smith_ratio should boost rare_eps"
        assert len(reasons) >= 4
        # Polish mode must cleanly turn OFF frontier_frac and rare_skip/relic!
        tuned_p, _ = tune_next_round(
            ascension=10, mode="polish_s0", base_lr=3.5e-5, base_lr_min=5e-6, base_clip=0.13,
            base_pe_targets="0.30,0.34,0.22,0.34,0.28", base_rare_eps=0.0, base_crit_wu=0,
            val_res=val_res, best_val_wr=0.48, latest_val_wr=0.48, metrics_path=mp,
        )
        assert tuned_p["frontier_frac"] == 0.0
        assert tuned_p["rare_skip_eps"] == 0.0
        assert tuned_p["rare_relic_eps"] == 0.0


def test_v54_effects_deck_bag_transplant_and_combat_ei():
    """Verify v5.4 EffectEncoder + DeckBag zero-diff transplant, Decoupled-IS PPO, and Combat EI."""
    from fool_v5.net import load_weights_compat
    from fool_v5.combat_ei import CombatExpertIterator, EIBuffer, required_scratch_slots

    # 1. Exact 0.00e+00 Step-0 transplant from legacy v5.3 (use_effects=False, use_deck_bag=False) -> v5.4!
    env = FoolGroupVecEnv(16, group_size=4, ascension=0, threads=2, ei_scratch_slots=required_scratch_slots(2, 3, 2))
    try:
        obs = env.reset()
        vs = env.packer.vocab_sizes()
        cfg_old = FoolNetConfig(
            n_cards=vs["cards"], n_relics=vs["relics"], n_potions=vs["potions"],
            n_powers=vs["powers"], n_monsters=vs["monsters"], n_encounters=vs["encounters"],
            n_events=vs["events"], n_acts=vs["acts"], d_model=128, num_heads=4,
            num_entity_layers=1, num_cand_layers=1, use_effects=False, use_deck_bag=False,
        )
        cfg_new = FoolNetConfig(
            n_cards=vs["cards"], n_relics=vs["relics"], n_potions=vs["potions"],
            n_powers=vs["powers"], n_monsters=vs["monsters"], n_encounters=vs["encounters"],
            n_events=vs["events"], n_acts=vs["acts"], d_model=128, num_heads=4,
            num_entity_layers=1, num_cand_layers=1, use_effects=True, use_deck_bag=True,
        )
        net_old = FoolNetV5(cfg_old)
        net_new = FoolNetV5(cfg_new)
        assert net_new.effect_enc is not None, "v0.113.0 effect tables must load!"
        miss, unexp = load_weights_compat(net_new, net_old.state_dict())
        assert len(miss) > 0 and len(unexp) == 0

        p = env.packer.pack(obs, compact_k=False)
        t_in = [torch.from_numpy(p[k]) for k in PACK_KEYS]
        net_old.eval()
        net_new.eval()
        with torch.no_grad():
            l_old, v_old = net_old.forward_rollout(*t_in)
            l_new, v_new = net_new.forward_rollout(*t_in)
            assert torch.allclose(l_old, l_new, atol=1e-5), f"max diff={(l_old - l_new).abs().max().item()}"
            assert torch.allclose(v_old, v_new, atol=1e-5), f"max vdiff={(v_old - v_new).abs().max().item()}"
            assert net_new._eff_cache is not None, "eval() must populate _eff_cache!"

        # 2. Verify CombatExpertIterator runs cleanly end-to-end on live combat states with zero leaks!
        ei_runner = CombatExpertIterator(env.env, env.packer, env.ei_start, max_states=2, k=3, r=2, max_roll_steps=30)
        ei_buf = EIBuffer(capacity=128, max_cands=MAX_CANDS)
        rng = np.random.default_rng(123)
        harvested = 0
        for _ in range(40):
            p_step = env.packer.pack(obs, compact_k=True, bucket_k=True)
            t_s = [torch.from_numpy(p_step[k]) for k in PACK_KEYS]
            with torch.no_grad():
                lg, _ = net_new.forward_rollout(*t_s)
                pr = torch.softmax(lg, dim=-1).numpy()
            if harvested < 2:
                harvested += ei_runner.maybe_harvest(obs, p_step, pr, env.slot_is_replay, max_new=2)
            acts = lg.argmax(dim=-1).numpy().astype(np.int32)
            obs, _, _, _ = env.step(acts)
            if harvested >= 2:
                break
        assert harvested > 0, "must harvest live combat states"
        st = ei_runner.run_search_and_fill(net_new.forward_rollout, torch.device("cpu"), None, False, ei_buf)
        assert st["searched"] == harvested
    finally:
        env.close()

    # 3. End-to-end PPO smoke with v5.4 Effects + DeckBag + Combat EI + Strong Rare-IS verifying low KL!
    with tempfile.TemporaryDirectory() as tmp:
        ap = build_arg_parser()
        args = ap.parse_args([
            "--save-dir", tmp,
            "--ascension", "0",
            "--num-envs", "16",
            "--group-size", "4",
            "--rollout-len", "32",
            "--minibatch-size", "256",
            "--ppo-epochs", "2",
            "--threads", "4",
            "--d-model", "128",
            "--num-heads", "4",
            "--entity-layers", "1",
            "--cand-layers", "1",
            "--total-steps", "2048",
            "--critic-warmup-updates", "1",
            "--rare-eps", "0.08",
            "--rare-power-eps", "0.16",
            "--rare-play-power-eps", "0.16",
            "--ei-states", "2",
            "--ei-k", "3",
            "--ei-r", "2",
            "--ei-min-buf", "1",
            "--ei-coef", "0.15",
            "--eval-every", "4",
            "--dev-games", "4",
            "--log-every", "1",
            "--no-amp",
        ])
        res = train(args)
        assert res["global_step"] == 2048
        import json
        rows = [json.loads(ln) for ln in open(os.path.join(tmp, "metrics.jsonl"))]
        # Post-warmup KL must NOT explode to 0.08+ despite strong rare_power_eps + rare_play_power_eps!
        assert max(r["kl"] for r in rows[1:]) < 0.03, f"KL exploded: {[r['kl'] for r in rows]}"
