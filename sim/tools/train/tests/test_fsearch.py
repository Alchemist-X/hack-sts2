"""Outcome search gates: information boundary, sync, ordering, model inputs and lazy off path."""
from __future__ import annotations

import builtins
import json
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from sts2vec import load, schema_of

from sts2train.features import ModelSpec, bind_spec
from sts2train.fsearch import Desync, FightSearcher, outcome_leaf
from sts2train.model import Policy


def test_outcome_leaf():
    np.testing.assert_array_equal(outcome_leaf([False, True, True, True], [1, 0, 0.5, 1]),
                                  [0, 1, 1.1, 1.2])


def test_candidate_order_cap_and_no_drop():
    fs = FightSearcher(None, K=4, R=1)
    fs.CC = SimpleNamespace(kind=0)
    fs.END_TURN, fs.DISCARD = 1, 2
    obs = {"cand_n": np.array([7]), "cand": np.array([[[0], [0], [1], [0], [2], [0], [0]]])}
    logits = [1, 3, -1, 8, 100, 8, 0]
    assert fs._candidates(obs, 0, 1, logits) == [1, 2, 3, 5]
    fs.K = 20
    assert fs._candidates(obs, 0, 2, logits) == [2, 3, 5, 1, 0, 6]
    assert fs._candidates(obs, 0, 4, logits) == []
    fs.K = 1
    assert fs._candidates(obs, 0, 1, logits) == [1]


def test_exact_branch_from_game_slot_raises_and_only_current_roots_allowed():
    fs = FightSearcher(None)
    fs.M = 2
    calls = []
    fs.env = SimpleNamespace(branch=lambda *a, **kw: calls.append((a, kw)))
    fs._searching = True
    with pytest.raises(PermissionError, match="hidden state"):
        fs._branch(0, [3], determinized=False)
    with pytest.raises(PermissionError):
        fs._branch(9, [3], determinized=False)
    fs._branch(0, [2], determinized=True, seed=17)
    fs._branch(2, [3], determinized=False)
    with pytest.raises(PermissionError):
        fs._branch(3, [4], determinized=False)
    with pytest.raises(RuntimeError, match="into a game"):
        fs._branch(2, [1], determinized=False)
    assert len(calls) == 2


@pytest.fixture
def mirror():
    fs = FightSearcher(None, K=2, R=1, threads=2)
    fs._init(SimpleNamespace(keys=["FOOL-FSUNIT1"], ascension=10))
    yield fs
    fs.close()


def test_sync_checks_every_buffer_and_raises_on_tamper(mirror):
    obs = {k: v[:1].copy() for k, v in mirror.env.obs.items()}
    live = np.array([True])
    mirror._check_sync(obs, live)
    for name, value in obs.items():
        if not value.size:
            continue
        old = value.flat[0]
        value.flat[0] = old + 1
        with pytest.raises(Desync, match=name):
            mirror._check_sync(obs, live)
        value.flat[0] = old


@pytest.mark.parametrize("v3", [False, True])
@pytest.mark.parametrize("v4", [False, True])
def test_forward_uses_model_buffers(mirror, v3, v4):
    for _ in range(40):
        if mirror.env.obs["global_i"][0, mirror.G.is_combat] and mirror.env.obs["cand_n"][0] >= 2:
            break
        actions = np.full(mirror.N, -1, np.int32)
        actions[0] = 0
        mirror.env.step(actions)
    assert mirror.env.obs["global_i"][0, mirror.G.is_combat]
    spec = ModelSpec.from_schema(mirror.env.schema)
    if v4:
        from sts2train.ppo import v4_spec
        spec = v4_spec(spec, spec)
    bind_spec(spec)
    model = Policy(spec, d=32, s=64, depth=1, heads=4, ff_mult=2,
                   inputs_fool=True, inputs_v3=v3, inputs_v4=v4).eval()
    with torch.no_grad():
        for name, parameter in model.named_parameters():
            if name.startswith(("v3_", "v4_")):
                parameter.normal_(std=0.01)
    mirror.model, mirror.spec = model, spec
    got = []
    hook = model.register_forward_pre_hook(lambda _, args: got.append(set(args[0])))
    try:
        acts, _ = mirror._forward(mirror.env.obs, np.array([0]))
    finally:
        hook.remove()
    assert got == [set(model.input_buffers)]
    assert 0 <= acts[0] < mirror.env.obs["cand_n"][0]
    from sts2train.features import obs_to_torch

    with torch.inference_mode():
        expected, _ = model(obs_to_torch(mirror.env.obs, index=np.array([0]), buffers=model.input_buffers))
    np.testing.assert_allclose(mirror._forward(mirror.env.obs, np.array([0]))[1][0],
                               expected.numpy(), rtol=1e-5, atol=1e-5)


def test_preset_is_fixed_and_model_device_is_checked():
    from sts2train.eval_settings import fight_search_preset, S1
    cfg = fight_search_preset("S1")
    assert cfg == dict(preset="S1", rooms="elite+boss", K=6, R=8, when="always", seed=0)
    assert FightSearcher(None, **cfg).preset == "S1"
    cfg["K"] = 7
    with pytest.raises(ValueError, match="differ"):
        FightSearcher(None, **cfg)
    assert S1["K"] == 6
    with pytest.raises(TypeError):
        S1["K"] = 7
    with pytest.raises(ValueError, match="tensors must be on cpu"):
        FightSearcher(torch.nn.Linear(1, 1, device="meta"), device="cpu")


def test_preset_cli_disallows_overrides_and_turns_breaker_off(tmp_path, monkeypatch):
    import sts2train.evaluate as E
    from sts2train.fsearch_eval import main
    from sts2train.eval_settings import fight_search_preset

    monkeypatch.setattr(torch, "set_num_interop_threads", lambda _: None)
    def evaluate(*args, **kw):
        assert kw["fight_search"] == fight_search_preset("S1")
        assert not kw["loop_breaker"]
        assert kw["macros"] == "all"
        (tmp_path / "fsearch_report.json").write_text(json.dumps(dict(preset="S1", searched=1, overrides=0)))
        return {"headline": {"games": 1, "replayable": 1}}
    monkeypatch.setattr(E, "evaluate", evaluate)
    argv = ["--checkpoint", "unused", "--seedset", "unused", "--out", str(tmp_path),
            "--fight-search-preset", "S1", "--macros", "all"]
    assert main(argv) == 0
    for flags in (["--fs-k", "6"], ["--fight-search=elite+boss"], ["--loop-breaker=on"]):
        with pytest.raises(SystemExit) as exc:
            main(argv + flags)
        assert exc.value.code == 2


def test_off_does_not_import_search_and_matches_evaluator(tmp_path, monkeypatch):
    from sts2train.evaluate import evaluate_model

    spec = ModelSpec.from_schema(schema_of(load()))
    bind_spec(spec)
    torch.manual_seed(123)
    model = Policy(spec, d=32, s=64, depth=1, heads=4, ff_mult=2)
    importer = builtins.__import__

    def forbid(name, *args, **kw):
        if name.endswith("fsearch"):
            raise AssertionError("search off imported fsearch")
        return importer(name, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", forbid)
    ss = {"name": "fs-off", "ascension": 10, "content": "ported_only",
          "games": [{"character": "FOOL", "seed": "FSOFF"}]}
    rep = evaluate_model(model, spec, ss, str(tmp_path), weights_hash="unit", threads=2,
                         step_cap=8, fight_search=None, log=lambda *a, **kw: None)
    assert rep["headline"]["replayable"] == 1


def test_off_command_is_lazy_and_loads_outside_inference_mode(tmp_path, monkeypatch):
    import sts2train.evaluate as E
    from sts2train.fsearch_eval import main

    monkeypatch.setattr(torch, "set_num_interop_threads", lambda _: None)

    def evaluate(*args, **kw):
        assert kw["fight_search"] is None
        assert not torch.is_inference_mode_enabled()
        return {"headline": {"games": 1, "replayable": 1}}

    monkeypatch.setattr(E, "evaluate", evaluate)
    importer = builtins.__import__

    def forbid(name, *args, **kw):
        if name.endswith("fsearch"):
            raise AssertionError("off command imported fsearch")
        return importer(name, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", forbid)
    assert main(["--checkpoint", "unused", "--seedset", "unused", "--out", str(tmp_path),
                 "--threads", "2", "--fight-search", "off"]) == 0
    assert (tmp_path / "fsearch.jsonl").read_text() == ""


def test_rollout_latches_losses_wins_errors_and_cap(monkeypatch):
    import sts2train.fsearch as F

    fs = FightSearcher(None)
    fs.N = 6
    fs.G = SimpleNamespace(is_combat=0, hp=1, max_hp=2)
    gi = np.array([[0, 0, 1], [0, 0, 10], [0, 5, 10], [1, 5, 10], [1, 5, 10], [1, 8, 10]])
    fs.env = SimpleNamespace(step=lambda _: (
        {"global_i": gi}, np.array([0, 0, 0, 0, 0, 1]), np.array([0, 1, 0, 0, 0, 1]),
        np.array([0, 0, 0, 1, 0, 0]), np.zeros(6, np.int32), {}))
    monkeypatch.setattr(F, "ROLL_CAP", 1)
    res, hpf = fs._rollouts(np.arange(1, 6), np.zeros(5, np.int32))
    assert res.tolist() == [F.R_LOST, F.R_WON, F.R_ERR, F.R_CAP, F.R_WON]
    assert hpf.tolist() == [0, 0.5, 0, 0, 0.8]


@pytest.mark.parametrize("res,hpf,want", [
    ([2, 2, 2, 2], [0.5, 0.5, 0.5, 0.5], 0),   # tie retains network
    ([3, 4, 3, 4], [0, 0, 0, 0], 0),           # all invalid retains network
    ([2, 3, 1, 2], [1, 0, 0, 0.5], 1),         # mean over valid copies, not over R
])
def test_search_means_invalid_copies_and_ties(res, hpf, want):
    fs = FightSearcher(None, K=2, R=2, log=lambda *a, **kw: None)
    fs.M, fs.N = 1, 5
    fs.keys, fs.hist = ["FOOL-TEST"], [[]]
    fs.G, fs.CC = SimpleNamespace(total_floor=0), SimpleNamespace(kind=0)
    fs.kind_names = ["PlayCard"]
    obs = {"cand_n": np.full(5, 2), "cand": np.zeros((5, 2, 1), np.int32),
           "global_i": np.ones((5, 1), np.int32)}
    fs.env = SimpleNamespace(obs=obs)
    fs._branch = lambda *a, **kw: None
    fs._rollouts = lambda *a: (np.array(res), np.array(hpf))
    fs.cur = {0: (0, 0)}
    fs.fights = {(0, 0): {"room": "Boss", "act": 1, "searched": 0, "overrides": 0, "search_s": 0}}
    a = np.array([0])
    fs._search_chunk(obs, [(0, [0, 1], np.zeros(2))], a)
    assert a[0] == want


def test_compare_matching_partial_seedsets_and_reject_mismatches(tmp_path):
    from sts2train.compare import compare, render
    from sts2train.evaluate import slice_seedset

    ss = {"name": "fs-subset", "ascension": 10, "content": "ported_only",
          "games": [{"character": "FOOL", "seed": x} for x in ("ONE", "TWO")]}
    for name, chunk in (("a", "0/2"), ("b", "0/2"), ("c", "1/2")):
        sub, parent = slice_seedset(ss, chunk)
        d = tmp_path / name
        (d / "games").mkdir(parents=True)
        (d / "config.json").write_text(json.dumps({"seedset": sub, "parent_seedset": parent}))
        key = "FOOL-" + sub["games"][0]["seed"]
        (d / "games" / f"{key}.summary.json").write_text(json.dumps({
            "progress": 0.3, "result": "loss", "act": 1, "floor": 17, "steps": 10,
            "history_actions": [0], "replayable": True}))
    result = compare([str(tmp_path / "a"), str(tmp_path / "b")])
    assert result["seedset"]["games"] == 2
    assert result["seedset"]["compared_games"] == 1
    assert result["pairs"][0]["t_ci95"] == [None, None]
    assert result["pairs"][0]["bootstrap_ci95"] == [None, None]
    assert "unknown" in render(result)
    assert "matched subset: 1/2 games" in render(result)
    with pytest.raises(ValueError, match="different games"):
        compare([str(tmp_path / "a"), str(tmp_path / "c")])


@pytest.mark.parametrize("enemies", [2, 3, 4, 5])
def test_v4_forward_with_trimmed_multiple_enemies(mirror, enemies):
    from sts2train.features import obs_to_torch
    from sts2train.ppo import v4_spec

    spec = ModelSpec.from_schema(mirror.env.schema)
    spec = v4_spec(spec, spec)
    bind_spec(spec)
    model = Policy(spec, d=32, s=64, depth=1, heads=4, ff_mult=2,
                   inputs_fool=True, inputs_v3=True, inputs_v4=True).eval()
    with torch.no_grad():
        for name, parameter in model.named_parameters():
            if name.startswith(("v3_", "v4_")):
                parameter.normal_(std=0.01)
    obs = {name: value[:1].copy() for name, value in mirror.env.obs.items()}
    col = spec.cols["enemies"]
    obs["enemies"][:] = 0
    obs["enemies"][:, :enemies, col["present"]] = 1
    obs["enemies"][:, :enemies, col["hp"]] = 40
    mirror.model, mirror.spec = model, spec
    with torch.inference_mode():
        expected, _ = model(obs_to_torch(obs, buffers=model.input_buffers))
    actual = mirror._forward(obs, np.array([0]))[1][0]
    np.testing.assert_allclose(actual, expected.numpy(), rtol=1e-5, atol=1e-5)
