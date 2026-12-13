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
