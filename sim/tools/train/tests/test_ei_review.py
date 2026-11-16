"""Checks written by the reviewer of the Expert-Iteration code, not by its author (2026-11-16).

1. Row alignment: a label built at a live training state, fitted through the replay batch path, must raise the
   probability of exactly the row the search preferred when the policy is then read through the LIVE forward path
   (raw observation of the same slot), and must leave the mass outside the searched candidates alone.
2. Known answer of the target: one candidate always wins, the others always lose.
3. Partial mask: the one stepped slot ends in the same state, with the same buffers, as under the plain step.
"""
import numpy as np
import pytest
import torch
from sts2vec import PoolSpec, VecEnv

from sts2train.ei import ExpertIteration, batch_rows, imitation_loss, policy_target, scratch_slots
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
        yield cfg, raw, model, ei
    finally:
        env.close()


def live_probs(ei, raw, g):
    _, chunks = ei.search._forward(raw.obs, np.array([g]))
    lg = torch.tensor(chunks[0][0])
    return torch.softmax(lg, 0).numpy(), chunks[0][0]


def test_fitted_label_moves_the_preferred_row_of_the_live_policy(live):
    cfg, raw, model, ei = live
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
    # one copy of eight differs: the label is accepted, tilted, and its weight is below 1
    one = np.ones((8, 3), np.float32)
    one[0, 0] = 0.0
    t, reason = policy_target(prior, [0, 1, 2], one, np.ones((8, 3), bool))
    assert reason == "accepted" and t["target_prob"][0] < prior[0]
    assert 0.0 < t["weight"] < 1.0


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
