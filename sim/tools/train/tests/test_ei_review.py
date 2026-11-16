"""Checks written by the reviewer of the Expert-Iteration code, not by its author (2026-11-16).

1. Row alignment: a label built at a live training state, fitted through the replay batch path, must raise the
   probability of exactly the row the search preferred when the policy is then read through the LIVE forward path
   (raw observation of the same slot), and must leave the mass outside the searched candidates alone.
2. Known answer of the target: one candidate always wins, the others always lose.
3. Partial mask: the one stepped slot ends in the same state, with the same buffers, as under the plain step.
4. (2026-11-16, second review) The mixing label rule, the two-standard-error gate, the label rule in the replay
   fingerprint, and a split R32 root dropped whole when one of its parts had an unfaithful copy.
"""
import dataclasses
import types

import numpy as np
import pytest
import torch
from sts2vec import PoolSpec, VecEnv

from sts2train.ei import MIX_REF, ExpertIteration, batch_rows, imitation_loss, policy_target, scratch_slots
from sts2train.fsearch import R_ERR, R_LOST, R_WON
from sts2train.ei_env import TrainingView
from sts2train.features import ModelSpec, bind_spec
from sts2train.model import Policy
from sts2train.ppo import resolve_config
from sts2train.seedstream import SeedStream, StreamEnv


@pytest.fixture
def live(tmp_path):
    cfg = resolve_config(dict(ei=True, ei_states=2, ei_share=0, ei_batch_states=1, ei_k=4, ei_r=8,
                              ei_rooms="elite+boss", ei_audit_fraction=0, ei_start_update=0, start_mode="stream",
                              stream_lookahead=0, stream_prefetch=False, envs=2, threads=2, torch_threads=2, d=16, s=32,
                              heads=2, device="cpu", amp=False, compile="off", rollout=16, minibatch=16, epochs=1,
                              eval_every=0, max_updates=2, seed=77))
    raw = VecEnv(cfg.envs + scratch_slots(cfg), threads=2, pool=None, auto_reset=False)
    env = StreamEnv(TrainingView(raw, cfg.envs), SeedStream("EIREVIEW", ("FOOL",), 0), lookahead=0, prefetch=False)
    env.reset()
    spec = ModelSpec.from_schema(raw.schema)
    bind_spec(spec)
    torch.manual_seed(11)
    model = Policy(spec, d=16, s=32)
    ei = ExpertIteration(raw, cfg.envs, model, cfg, torch.device("cpu"), False, tmp_path)
    ei.search.sel_pt = set(range(len(ei.search.pt_names)))     # any fight is eligible in this test
    try:
        for _ in range(60):
            if ei.search.eligible(raw.obs):
                break
            env.step([0, 0])
        assert ei.search.eligible(raw.obs)
        yield cfg, raw, model, ei, env
    finally:
        env.close()


def live_probs(ei, raw, g):
    _, chunks = ei.search._forward(raw.obs, np.array([g]))
    lg = torch.tensor(chunks[0][0])
    return torch.softmax(lg, 0).numpy(), chunks[0][0]


def test_fitted_label_moves_the_preferred_row_of_the_live_policy(live):
    cfg, raw, model, ei, _ = live
    g = ei.search.eligible(raw.obs)[0]
    model.eval()
    before, lg = live_probs(ei, raw, g)
    c = ei.search._candidates(raw.obs, g, int(lg.argmax()), lg)
    c = [j for j in c if lg[j] > -1e8]
    assert len(c) >= 3
    winner = c[-1]                                   # the candidate the network likes least
    leaves = np.zeros((8, len(c)), np.float32)
    leaves[:, -1] = 1.2                              # it wins every copy with full HP, the others always lose
    target, reason = policy_target(before, c, leaves, np.ones_like(leaves, dtype=bool))
    assert reason == "accepted" and target["search_choice"] == winner and target["weight"] == 1.0
    outside = np.setdiff1d(np.arange(len(before)), c)
    np.testing.assert_array_equal(target["target_prob"][outside], before[outside])
    assert target["target_prob"][winner] > 0.99 * before[c].sum()
    row = dict(obs={k: raw.obs[k][g].copy() for k in model.input_buffers}, **target)
    batch = batch_rows([row], model, torch.device("cpu"), cfg.max_rows)
    model.train()
    opt = torch.optim.Adam(model.parameters(), lr=3e-3)
    for _ in range(60):
        opt.zero_grad()
        imitation_loss(model, batch).backward()
        opt.step()
    model.eval()
    after, _ = live_probs(ei, raw, g)
    # 60 Adam steps on a tiny model: most of the way to the target, and at least three times the old probability
    assert after[winner] > 3 * before[winner], (before[c], after[c])
    assert after[winner] > 0.8 * target["target_prob"][winner], (target["target_prob"][winner], after[winner])
    assert int(np.argmax(after)) == winner or after[winner] == after[c].max()
    for j in c[:-1]:                                 # every losing candidate went down
        assert after[j] < before[j], (j, before[c], after[c])
    # the mass outside the searched candidates stays where the target left it (within fitting error)
    assert abs(after[outside].sum() - before[outside].sum()) < 0.1


def test_target_is_flat_when_values_are_equal_and_sharp_when_one_wins():
    prior = np.array([0.5, 0.3, 0.15, 0.05], np.float32)
    won = np.zeros((8, 3), np.float32)
    won[:, 1] = 1.0
    t, reason = policy_target(prior, [0, 1, 2], won, np.ones((8, 3), bool))
    assert reason == "accepted" and t["search_choice"] == 1
    assert t["target_prob"][1] > 0.94 and t["target_prob"][3] == prior[3]
    assert t["mc_best_gain"] == pytest.approx(1.0) and t["weight"] == 1.0
    # the network's own choice loses ONE copy of eight: exactly one standard error, not a signal
    one = np.ones((8, 3), np.float32)
    one[0, 0] = 0.0
    assert policy_target(prior, [0, 1, 2], one, np.ones((8, 3), bool))[1] == "no_signal"
    # the first version (shrink 0) accepted it, with a weight below 1
    t, reason = policy_target(prior, [0, 1, 2], one, np.ones((8, 3), bool), shrink=0)
    assert reason == "accepted" and t["target_prob"][0] < prior[0] and 0.0 < t["weight"] < 1.0
    # it loses THREE of eight: accepted, and the tilt uses the advantage minus one standard error
    three = np.ones((8, 3), np.float32)
    three[:3, 0] = 0.0
    t, reason = policy_target(prior, [0, 1, 2], three, np.ones((8, 3), bool))
    d = np.array([1, 1, 1, 0, 0, 0, 0, 0], float)
    expect = d.mean() - d.std(ddof=1) / np.sqrt(8)
    assert reason == "accepted" and t["weight"] == 1.0 and t["target_prob"][0] < prior[0]
    np.testing.assert_allclose(t["signal"], [0, expect, expect], rtol=1e-6)
    # with two standard errors (the trainer's default since the independent review) two of eight is refused
    # (0.25 against 2 x 0.164) and three of eight passes with almost nothing left (0.375 - 2 x 0.183)
    two = np.ones((8, 3), np.float32)
    two[:2, 0] = 0.0
    assert policy_target(prior, [0, 1, 2], two, np.ones((8, 3), bool), shrink=2.0)[1] == "no_signal"
    t, reason = policy_target(prior, [0, 1, 2], three, np.ones((8, 3), bool), shrink=2.0)
    assert reason == "accepted"
    np.testing.assert_allclose(t["signal"], [0, d.mean() - 2 * d.std(ddof=1) / np.sqrt(8)] * 1 + [d.mean() - 2 * d.std(ddof=1) / np.sqrt(8)], rtol=1e-5)
    # a candidate the search did not move keeps its prior share exactly, however small (no floor for it)
    tiny = np.array([0.7, 0.29999, 1e-7, 0.00999], np.float32)
    lost = np.ones((8, 3), np.float32)
    lost[:, 1] = 0.0                                              # candidate 1 always loses; candidate 2 equals the choice
    t, reason = policy_target(tiny, [0, 1, 2], lost, np.ones((8, 3), bool), shrink=2.0)
    assert reason == "accepted" and t["target_prob"][1] < 1e-4 * tiny[1]      # exp(-0.99 / 0.1) of its share
    ratio_before, ratio_after = tiny[2] / tiny[0], t["target_prob"][2] / t["target_prob"][0]
    np.testing.assert_allclose(ratio_after, ratio_before, rtol=1e-4)
    # pure noise around equal values: on average the target must stay close to the prior (no flattening)
    rng = np.random.default_rng(3)
    p2 = np.array([0.9, 0.1], np.float32)
    kept = []
    for _ in range(400):
        noise = (rng.random((8, 2)) < 0.5).astype(np.float32) * 1.1
        t, reason = policy_target(p2, [0, 1], noise, np.ones((8, 2), bool), temperature=0.2)
        kept.append(t["target_prob"][0] if t is not None else p2[0])
    assert np.mean(kept) > 0.85, np.mean(kept)
    # the same noise at the sharp temperature the pilot asks for: one standard error lets the noise through,
    # two standard errors keep the mean target near the prior
    for shrink, bound in ((1.0, None), (2.0, 0.85)):
        rng = np.random.default_rng(3)
        kept, accepted = [], 0
        for _ in range(400):
            noise = (rng.random((8, 2)) < 0.5).astype(np.float32) * 1.1
            t, reason = policy_target(p2, [0, 1], noise, np.ones((8, 2), bool), temperature=0.01, shrink=shrink)
            accepted += t is not None
            kept.append(t["target_prob"][0] if t is not None else p2[0])
        if bound is None:
            loose = (np.mean(kept), accepted)
        else:
            assert np.mean(kept) > bound and accepted < 0.5 * loose[1], (np.mean(kept), accepted, loose)


def test_partial_mask_equals_plain_step_of_that_slot():
    kw = dict(threads=2, step_cap=50, auto_reset=False, pool=PoolSpec(count=3))
    with VecEnv(3, **kw) as a, VecEnv(3, **kw) as b:
        a.reset()
        b.reset()
        start = a.state_hash().copy()
        for _ in range(6):
            a.step_masked(np.zeros(3, np.int32), [0, 1, 0])
            b.step(np.array([-1, 0, -1], np.int32))
            for k in a.buffers.arrays:
                assert a.buffers[k][1].tobytes() == b.buffers[k][1].tobytes(), k
            np.testing.assert_array_equal(a.state_hash(), b.state_hash())
        assert a.state_hash()[1] != start[1]
        np.testing.assert_array_equal(a.state_hash()[[0, 2]], start[[0, 2]])


def dummy_ppo_args(cfg, model, batch):
    with torch.no_grad():
        logits, value = model(batch["obs"])
        actions = logits.argmax(-1)
        logp = logits.log_softmax(-1).gather(1, actions[:, None]).squeeze(1)
    args = [batch["obs"], actions, logp, torch.zeros_like(value), value, value]
    if cfg.aux_heads:
        args.extend([torch.zeros_like(value)] * 4)
    return args


def test_imitation_gradient_is_capped_against_the_ppo_gradient(live):
    from sts2train.ppo import MinibatchUpdater
    cfg, raw, model, ei, _ = live
    g = ei.search.eligible(raw.obs)[0]
    model.eval()
    before, lg = live_probs(ei, raw, g)
    c = [j for j in ei.search._candidates(raw.obs, g, int(lg.argmax()), lg) if lg[j] > -1e8]
    leaves = np.zeros((8, len(c)), np.float32)
    leaves[:, -1] = 1.2
    target, _ = policy_target(before, c, leaves, np.ones_like(leaves, dtype=bool))
    row = dict(obs={k: raw.obs[k][g].copy() for k in model.input_buffers}, **target)
    batch = batch_rows([row], model, torch.device("cpu"), cfg.max_rows)
    model.train()
    opt = torch.optim.Adam(model.parameters(), lr=0.0)            # the weights stay put: three gradients, one point
    updater = MinibatchUpdater(model, opt, cfg, False, torch.device("cpu"))
    seen = {}
    updater.grad_probe = lambda m: seen.update(g=[None if p.grad is None else p.grad.detach().clone()
                                                  for p in m.parameters()])
    args = dummy_ppo_args(cfg, model, batch)
    updater(*args, compiled=False)
    ppo = seen["g"]
    updater(*args, compiled=False, ei_batch=batch, ei_coef=0.2, ei_cap=0.0)
    free, ratio = seen["g"], updater.ei_grad_metrics["ei_gradient_norm_ratio"]
    assert updater.ei_grad_metrics["ei_gradient_scale"] == 1.0 and ratio > 0
    updater(*args, compiled=False, ei_batch=batch, ei_coef=0.2, ei_cap=ratio / 4)
    capped = seen["g"]
    assert updater.ei_grad_metrics["ei_gradient_scale"] == pytest.approx(0.25, rel=1e-4)

    def part(full):          # the imitation part = total minus the PPO gradient, on the shared parameters
        return torch.cat([(f - p).flatten() for f, p in zip(full, ppo) if f is not None and p is not None])
    a, b = part(free), part(capped)
    shared = torch.cat([p.flatten() for f, p in zip(free, ppo) if f is not None and p is not None])
    touched = torch.cat([(f - p).abs().sum().reshape(1) for f, p in zip(free, ppo) if f is not None and p is not None])
    assert float(a.norm()) > 0 and float(touched.max()) > 0
    np.testing.assert_allclose(float(b.norm() / a.norm()), 0.25, rtol=1e-3)
    assert float(torch.dot(a, b) / (a.norm() * b.norm())) > 0.9999
    assert float(a.norm()) <= ratio * float(shared.norm()) * 1.001   # the logged ratio is the uncapped size


def test_gain_audit_fills_the_gate_statistic_and_the_gate_stops_learning(live):
    cfg, raw, model, ei, env = live
    cfg.ei_gain_audit, cfg.ei_gate_min = 1.0, 3
    cfg.ei_shrink, cfg.ei_mix = 0.0, 0.0      # the first rule accepts on any gap: audited labels come quickly
    rows = []
    for _ in range(40):
        if ei.search.eligible(raw.obs):
            ei.phase(env, 1)
            rows = [r for r in ei.replay.rows + ei.diagnostic_rows if "independent_soft_gain" in r]
            if rows:
                break
        env.step([0, 0])
    assert rows, "no accepted label was audited in 40 steps"
    assert len(ei.gains) == len(rows) == ei.phase_metrics["ei_independent_gain_n"]
    # the same gains by act and room type, with the same total count and mean, kept across a resume
    by = ei.phase_metrics["ei_gain_by_stratum"]
    assert sum(v["n"] for v in by.values()) == len(rows) and all(len(k.split("/")) == 2 for k in by)
    np.testing.assert_allclose(sum(v["n"] * v["mean"] for v in by.values()), sum(ei.gains), rtol=1e-9, atol=1e-12)
    assert ei.state_dict()["gain_strata"] == {k: list(v) for k, v in ei.gain_strata.items()}
    from sts2train.ppo import TrainConfig
    used = cfg.ei_shrink, cfg.ei_mix
    cfg.ei_shrink, cfg.ei_mix = TrainConfig().ei_shrink, TrainConfig().ei_mix     # the rule `ei` was created with
    again = ExpertIteration(raw, cfg.envs, model, cfg, torch.device("cpu"), False, ei.run, state=ei.state_dict())
    assert again.gain_by_stratum() == ei.gain_by_stratum()
    cfg.ei_shrink, cfg.ei_mix = used
    for r in rows:
        assert np.isfinite(r["independent_soft_gain"]) and abs(r["independent_soft_gain"]) <= 1.2
        assert r["independent_q"].shape == r["candidate_indices"].shape
    # the gate: enough audits with a mean below zero by two standard errors -> no imitation batches, coefficient 0
    ei.gains = [-0.02, -0.01, -0.03, -0.02]
    assert ei.gate()
    ei.gate_off = True
    assert ei.learning_plan(5, 8) == {} and ei.coef == 0.0
    state = ei.state_dict()
    assert state["gate_off"] and state["gains"] == ei.gains
    ei.gains = [0.02, 0.01, 0.03, -0.01]
    assert not ei.gate()
    ei.gate_off = False
    ei.learning_plan(5, 8)
    assert ei.coef > 0
    ei.gains = [-0.02, -0.01]                                     # fewer than the minimum: the gate stays open
    assert not ei.gate()


def test_a_copy_that_is_not_a_faithful_public_copy_drops_its_root_not_the_session(live):
    cfg, raw, model, ei, env = live
    search = ei.search
    real, hp = search._branch, raw.schema.col("global_i", "hp")

    def tampered(src, dsts, *, determinized, seed=0):
        out = real(src, dsts, determinized=determinized, seed=seed)
        if determinized:                     # the copy's observation now shows another HP than its training slot
            raw.buffers["global_i"][np.atleast_1d(dsts)[0], hp] += 1
        return out

    search._branch = tampered
    ei.phase(env, 1)                         # no exception; the phase's own checks of the training slots still pass
    m = ei.phase_metrics
    assert m["ei_searched"] > 0 and m["ei_dropped_roots"] == m["ei_searched"]
    assert m["ei_accepted"] == 0 and m["ei_rejected"] == {"common_roots": m["ei_searched"]}
    assert m["ei_rollout_errors"] == m["ei_rollout_total"] > 0
    search._branch = real
    for _ in range(3):
        env.step([0, 0])
    if ei.search.eligible(raw.obs):
        ei.phase(env, 1)
        assert ei.phase_metrics["ei_dropped_roots"] == 0


PRIOR = np.array([0.6, 0.25, 0.1, 0.05], np.float32)


def test_mixing_label_on_known_outcomes():
    ones = np.ones((8, 3), bool)
    # the network's own choice is best: nothing to teach
    own = np.zeros((8, 3), np.float32)
    own[:, 0] = 1.0
    assert policy_target(PRIOR, [0, 1, 2], own, ones, shrink=2.0, mix=0.3) == (None, "agrees")
    with pytest.raises(ValueError):
        policy_target(PRIOR, [0, 1, 2], own, ones, shrink=0.0, mix=0.3)
    # candidate 1 is better by 0.03 on every copy: se 0 -> floor 0.005, signal 0.03 - 2 x 0.005 = 0.02;
    # candidate 2 is better by 0.01, which shrinks to nothing
    small = np.full((8, 3), 0.5, np.float32)
    small[:, 1] += 0.03
    small[:, 2] += 0.01
    # candidate 1 wins every copy: the move is capped at mix
    big = np.zeros((8, 3), np.float32)
    big[:, 1] = 1.0
    for leaves, expect_a in ((small, 0.3 * 0.02 / MIX_REF), (big, 0.3)):
        t, reason = policy_target(PRIOR, [0, 1, 2], leaves, ones, shrink=2.0, mix=0.3)
        assert reason == "accepted" and t["search_choice"] == 1 and t["weight"] == 1.0
        assert t["label_move"] == pytest.approx(expect_a, rel=1e-4)
        expect = (1 - expect_a) * PRIOR.astype(np.float64)
        expect[1] += expect_a
        np.testing.assert_allclose(t["target_prob"], expect, rtol=1e-5, atol=1e-7)
        assert t["target_prob"].sum() == pytest.approx(1.0, abs=2e-6)
        assert t["target_prob"][0] >= 0.7 * PRIOR[0] * (1 - 1e-6)
        assert t["target_prob"][2] <= PRIOR[2] and t["target_prob"][3] <= PRIOR[3]
        assert t["mc_soft_gain"] == pytest.approx(float((t["target_prob"][[0, 1, 2]] - PRIOR[[0, 1, 2]]) @ leaves.mean(0)),
                                                  rel=1e-4)
    # a noisy candidate with the best raw mean but no shrunk advantage gets no mass; the label moves toward the
    # steady one, and search_choice names it
    noisy = np.full((8, 3), 0.5, np.float32)
    noisy[:, 1] += 0.04
    noisy[:, 2] += np.tile([0.3, -0.1], 4)
    t, reason = policy_target(PRIOR, [0, 1, 2], noisy, ones, shrink=2.0, mix=0.3)
    assert reason == "accepted" and int(noisy.mean(0).argmax()) == 2 and t["search_choice"] == 1
    assert t["target_prob"][2] < PRIOR[2] and t["signal"][2] == 0
    # the tilt rule reports its own move: half the L1 distance from the prior
    t, _ = policy_target(PRIOR, [0, 1, 2], big, ones, shrink=2.0)
    assert t["label_move"] == pytest.approx(0.5 * np.abs(t["target_prob"] - PRIOR).sum(), rel=1e-5)


def test_mixing_label_on_pure_paired_noise_keeps_the_own_choice():
    rng = np.random.default_rng(5)
    prior = np.array([0.9, 0.04, 0.03, 0.02, 0.006, 0.004], np.float32)
    kept = []
    for _ in range(400):
        won = rng.random((8, 1)) < 0.5                      # one draw shared by every candidate of a copy
        flip = rng.random((8, 6)) < 0.1
        leaves = ((won ^ flip) * 1.1).astype(np.float32)
        t, _ = policy_target(prior, list(range(6)), leaves, np.ones((8, 6), bool), shrink=2.0, mix=0.3)
        own = prior[0] if t is None else t["target_prob"][0]
        assert own >= 0.7 * prior[0] * (1 - 1e-6)
        kept.append(own)
    assert np.mean(kept) > 0.97 * prior[0], np.mean(kept)


def test_gate_needs_two_standard_errors():
    z = np.tile([-1.0, 1.0], 50)
    se = z.std(ddof=1) / np.sqrt(len(z))
    ei = ExpertIteration.__new__(ExpertIteration)
    ei.cfg = types.SimpleNamespace(ei_gate_min=10)
    ei.gains = list(z - 1.5 * se)
    assert not ei.gate()
    ei.gains = list(z - 2.5 * se)
    assert ei.gate()


def test_resume_with_another_label_rule_is_refused(live):
    cfg, raw, model, ei, _ = live
    state = ei.state_dict()
    ExpertIteration(raw, cfg.envs, model, cfg, torch.device("cpu"), False, ei.run, state=state)
    for change in (dict(ei_mix=0.5), dict(ei_shrink=1.0), dict(ei_temperature=0.2)):
        other = dataclasses.replace(cfg, **change)
        with pytest.raises(ValueError, match="provenance"):
            ExpertIteration(raw, cfg.envs, model, other, torch.device("cpu"), False, ei.run, state=state)


def test_split_root_is_dropped_whole_when_one_part_has_an_unfaithful_copy(live):
    cfg, raw, model, ei, _ = live
    search = ei.search
    assert search.cap == 32
    g = search.eligible(raw.obs)[0]
    _, chunks = search._forward(raw.obs, np.array([g]))
    lg = chunks[0][0]
    c = [j for j in search._candidates(raw.obs, g, int(lg.argmax()), lg) if lg[j] > -1e8]
    max_r = search.cap // len(c)
    assert len(c) >= 2 and max_r < 32                       # R32 needs several calls
    real, hp = search._branch, raw.schema.col("global_i", "hp")
    search.dropped_roots = 0
    (o, leaf, _, _), = search.outcomes([(g, c, "split/clean")], 32)
    assert o.shape == (32, len(c)) and search.dropped_roots == 0
    assert np.isin(o, (R_WON, R_LOST)).all(1).sum() >= 24
    calls = []

    def tampered(src, dsts, *, determinized, seed=0):
        out = real(src, dsts, determinized=determinized, seed=seed)
        if determinized:
            calls.append(1)
            if len(calls) == max_r + 2:                     # the second copy of the second part only
                raw.buffers["global_i"][np.atleast_1d(dsts)[0], hp] += 1
        return out

    search._branch = tampered
    try:
        (o, leaf, _, _), = search.outcomes([(g, c, "split/tampered")], 32)
    finally:
        search._branch = real
    assert len(calls) == 32 and search.dropped_roots == 1
    assert (o == R_ERR).all() and np.isnan(leaf).all()
