"""Inputs v3, package 1 (`Policy(inputs_v3=True)`, train --inputs-v3, `sts2train transplant-v3`;
docs/model-inputs-v3-2026-11-15.md). Gates (SPEC §7.3):

(a) off = the model without it: no v3 parameter, buffer or input; the arch dict and the preset sizes are unchanged; the
    same seed draws the same other parameters with it on (it is built last); +(73 + 12 + 5) x d parameters;
(b) transplant equality: a model and its transplant compute bit-identical logits, values and aux heads on real Fool
    decisions whose v3 buffers are NOT zero (forecast known_1 = 1, combat_x.valid = 1) and whose derived features are
    not zero, for a plain model and for the live arch (v2 + effects + Fool + deck_counts + aux_heads + depth > 0, with
    those outlets made non-zero); Adam state carries over;
(c) every outlet is live (a non-zero outlet changes the outputs) and gets a gradient;
(d) refusals: a second transplant, a non-v3 checkpoint resumed with --inputs-v3 and the reverse, a spec without the v3
    buffers, a non-zero outlet at transplant time, a library without the buffers;
(e) the monitor lists the three outlets;
(f) a transplanted run trains 2 updates (the outlets move) and resumes;
(g) a pre-v3 checkpoint spec passes check_spec_compat against the v3 library unchanged;
(h) the flag combinations v3, v3 + Fool, v3 + v2 + effects + Fool build and run forward.

Where the v3 data come from. The C# encoders of buffers 46-48 (owners F / X) and the derived features (owner D) live on
other branches: on a branch where the library's v3 buffers are all zero, `v3_batch` writes synthetic values that follow
the buffer contract (SPEC §1) into the real Fool decisions (printed: "v3 source synthetic"); once the encoders are merged
the library's own values are used ("v3 source library"). `derived` is the skeleton stub (zeros) until owner D's code is
merged, so the tests that need non-zero derived features monkeypatch `sts2train.derived` with constant non-zero outputs
(`patched_derived`); the bit-equality test runs with both the module as it is and the patched one. CPU only."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
import pytest
import torch
from sts2vec import PoolSpec, VecEnv, load, random_actions, schema_of

from sts2train import derived
from sts2train import effects as E
from sts2train.features import (FOOL_BUFFERS, USED_BUFFERS, V2_BUFFERS, V3_BUFFERS, ModelSpec, SpecMismatch,
                                bind_spec, check_spec_compat, input_buffers, obs_to_torch)
from sts2train.model import (PRESETS, V3_OUTLETS, Policy, param_count, transplant_v3_state_dict, v3_state_names)
from sts2train.ppo import (load_checkpoint, make_checkpoint, plan_run, resolve_config, train,
                           transplant_effects_checkpoint, transplant_fool_checkpoint, transplant_v3_checkpoint,
                           v3_spec)
from sts2train.runlog import read_jsonl

ARCH = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2, "aux_heads": True, "deck_counts": True}
N_COMBAT = 48
RUN = {"envs": 8, "threads": 2, "rollout": 8, "minibatch": 32, "epochs": 1, "eval_every": 0, "ckpt_every": 1,
       "ckpt_every_min": 0, "keep_ckpts": 3, "log_every": 100, "max_hours": 0.5, "torch_threads": 1,
       "characters": ("FOOL",), "ascension": 10, "start_mode": "stream", "seed": 5, "macros": "rest,shop,prompt"}
ALL_BUFS = input_buffers(True, True, True)


def _quiet(m):
    pass


# ------------------------------------------------------------------------------------------------ derived stand-in


def _fake_budget(x, cols):
    """Constant non-zero budget features of derived.budget_features' shapes."""
    en = x["enemies"]
    B, Ee = en.shape[0], en.shape[1]
    g = torch.tensor([0.5, -0.25, 1.0, 0.75], dtype=torch.float32, device=en.device).expand(B, derived.N_BUDGET_G)
    e = torch.tensor([1.0, 0.4], dtype=torch.float32, device=en.device).expand(B, Ee, derived.N_BUDGET_E)
    return g.contiguous(), e.contiguous()


def _fake_pair(x, cols, target_all):
    """Constant non-zero kill features of derived.pair_features' shape."""
    c = x["cand"]
    return torch.tensor([0.3, 1.2, 1.0, 0.6, 0.0], dtype=torch.float32,
                        device=c.device).expand(c.shape[0], c.shape[1], derived.N_PAIR).contiguous()


@pytest.fixture
def patched_derived(monkeypatch):
    monkeypatch.setattr(derived, "budget_features", _fake_budget)
    monkeypatch.setattr(derived, "pair_features", _fake_pair)


# ------------------------------------------------------------------------------------------------ fixtures


@pytest.fixture(scope="module")
def lib():
    s = ModelSpec.from_schema(schema_of(load()))
    bind_spec(s)
    if any(b not in s.shapes for b in V3_BUFFERS + FOOL_BUFFERS) or s.card_tags is None:
        pytest.skip("the library has no v3 buffers (built before inputs v3)")
    return s


def _synth_v3(batch: dict, spec: ModelSpec, rng: np.random.Generator) -> None:
    """Write v3 buffers that follow the buffer contract (SPEC §1) into `batch` in place: per live enemy of a combat
    decision known_1 (70 %) / known_2 (60 % of those), intent rows only below intent_n_k, moves_done, cycle_len; combat_x
    on combat decisions with valid = 1 and consistent HP columns (some lethal)."""
    gi, en = batch["global_i"], batch["enemies"]
    combat = gi[:, spec.cols["global_i"]["is_combat"]] == 1
    present = en[..., spec.cols["enemies"]["present"]] != 0
    fc, fx, cx = batch["enemy_forecast"], batch["enemy_forecast_x"], batch["combat_x"]
    c, cxx, cc = spec.cols["enemy_forecast"], spec.cols["enemy_forecast_x"], spec.cols["combat_x"]
    n_types, n_int = spec.enums["IntentType"], fc.shape[3]
    for i in range(len(gi)):
        if not combat[i]:
            continue
        for j in range(en.shape[1]):
            if not present[i, j]:
                continue
            k1 = rng.random() < 0.7
            k2 = k1 and rng.random() < 0.6
            for k, known in enumerate((k1, k2)):
                n = int(rng.integers(1, n_int + 1)) if known else 0
                for t in range(n):
                    fc[i, j, k, t, c["type"]] = rng.integers(0, n_types)
                    fc[i, j, k, t, c["damage"]] = rng.integers(0, 30)
                    fc[i, j, k, t, c["times"]] = rng.integers(1, 4)
                    fc[i, j, k, t, c["card_count"]] = rng.integers(0, 3)
                fx[i, j, cxx[f"known_{k + 1}"]] = int(known)
                fx[i, j, cxx[f"intent_n_{k + 1}"]] = n
            fx[i, j, cxx["moves_done"]] = rng.integers(0, 9)
            fx[i, j, cxx["cycle_len"]] = rng.choice([0, 0, 3, 4, 5]) if k1 else 0
        hp = int(gi[i, spec.cols["global_i"]["hp"]])
        eb, eu, ts = (int(v) for v in rng.integers(0, 8, size=3))
        after_eot = max(0, hp - eb - eu)
        after_enemy = 0 if rng.random() < 0.2 else max(0, after_eot - int(rng.integers(0, 20)) - ts)
        for k, v in (("valid", 1), ("eot_blockable", eb), ("eot_unblockable", eu), ("turn_start_hp_loss", ts),
                     ("hp_after_eot", after_eot), ("hp_after_enemy_turn", after_enemy),
                     ("eot_sources_n", int(eb > 0) + int(eu > 0) + int(ts > 0))):
            cx[i, cc[k]] = v


@pytest.fixture(scope="module")
def v3_batch(lib):
    """Real Fool decisions (random play, A10) with the buffers of every input set: N_COMBAT combat decisions and 8
    others. The v3 buffers are the library's when it writes them, else synthetic (`_synth_v3`)."""
    combat, other = [], []
    env = VecEnv(32, threads=2, pool=PoolSpec(characters=("FOOL",), ascension=10, count=32, seed_prefix="TV3"),
                 seed_text="TV3", macros="rest,shop,prompt")
    ic = lib.cols["global_i"]["is_combat"]
    try:
        env.pool.warm()
        rng = np.random.default_rng(3)
        obs = env.reset()
        for _ in range(3000):
            for i in range(len(obs["cand_n"])):
                if int(obs["cand_n"][i]) <= 0:
                    continue
                dst = combat if int(obs["global_i"][i, ic]) == 1 else other
                if len(dst) < (N_COMBAT if dst is combat else 8):
                    dst.append({k: np.array(obs[k][i]) for k in ALL_BUFS})
            if len(combat) >= N_COMBAT and len(other) >= 8:
                break
            obs, *_ = env.step(random_actions(rng, obs["cand_n"]))
    finally:
        env.close()
    assert len(combat) >= 16, f"random Fool play produced only {len(combat)} combat decisions"
    rows = combat + other
    batch = {k: np.stack([r[k] for r in rows]) for k in ALL_BUFS}
    real = any(np.any(batch[b] != 0) for b in V3_BUFFERS)
    if not real:
        _synth_v3(batch, lib, np.random.default_rng(7))
    fx, cx = batch["enemy_forecast_x"], batch["combat_x"]
    k1 = fx[..., lib.cols["enemy_forecast_x"]["known_1"]] == 1
    valid = cx[..., lib.cols["combat_x"]["valid"]] == 1
    print(f"v3 source {'library' if real else 'synthetic'}: {len(combat)} combat + {len(other)} other decisions, "
          f"{int(k1.any(-1).sum())} with a known_1 enemy, {int(valid.sum())} with combat_x valid")
    assert k1.any() and valid.any()
    return batch


def _ckpt(lib, path, arch, seed=0, steps=1):
    torch.manual_seed(seed)
    cfg = resolve_config({**arch, "macros": "rest,shop,prompt"})
    model = Policy(lib, **arch)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3, eps=1e-5)
    for _ in range(steps):
        opt.zero_grad()
        sum((p * torch.randn_like(p)).sum() for p in model.parameters()).backward()
        opt.step()
    torch.save(make_checkpoint(model, opt, lib, cfg, {"updates": 3, "env_steps": 100}, np.random.default_rng(0),
                               torch.device("cpu")), path)
    return model


def _without_v3(spec: ModelSpec) -> ModelSpec:
    d = spec.to_json()
    d["shapes"] = {k: v for k, v in d["shapes"].items() if k not in V3_BUFFERS}
    d["cols"] = {k: v for k, v in d["cols"].items() if k not in V3_BUFFERS}
    return ModelSpec.from_json(d)


# ------------------------------------------------------------------------------------------------ (a) off


def test_off_is_unchanged(lib):
    torch.manual_seed(0)
    m = Policy(lib, **ARCH)
    assert not m.inputs_v3 and m.input_buffers == USED_BUFFERS and "inputs_v3" not in m.arch
    assert not any(k.split(".")[0] in V3_OUTLETS for k in dict(m.named_buffers()) | m.state_dict())
    assert not any(k.startswith("v3_") for k, _ in m.named_modules())
    assert input_buffers() == USED_BUFFERS and input_buffers(True, True) == USED_BUFFERS + V2_BUFFERS + FOOL_BUFFERS
    sizes = {name: param_count(Policy(lib, **kw)) for name, kw in PRESETS.items()}
    assert sizes == {"smoke": 961_022, "small": 1_187_486, "mid": 2_839_454, "mid-deep": 4_174_046,
                     "large": 15_817_118}, sizes          # test_smoke.test_preset_sizes
    torch.manual_seed(0)
    m2 = Policy(lib, **ARCH, inputs_v3=True)
    sd1, sd2 = m.state_dict(), m2.state_dict()
    assert all(torch.equal(sd1[k], sd2[k]) for k in sd1)
    assert set(sd2) - set(sd1) == set(v3_state_names(m2)) == {f"{n}.weight" for n in V3_OUTLETS}
    assert all(not bool(sd2[f"{n}.weight"].any()) for n in V3_OUTLETS)
    assert m2.input_buffers == USED_BUFFERS + V3_BUFFERS and m2.arch == {**m.arch, "inputs_v3": True}
    assert Policy(lib, **ARCH, inputs_v2=True, inputs_fool=True, inputs_v3=True).input_buffers == ALL_BUFS
    # 3 bias-free outlets: enemy (71 + 2 -> d), global (8 + 4 -> d), pair (5 -> d)
    d = ARCH["d"]
    assert param_count(m2) - param_count(m) == (73 + 12 + 5) * d
    assert (m2.v3_enemy.in_features, m2.v3_global.in_features, m2.v3_pair.in_features) == (73, 12, 5)


# ------------------------------------------------------------------------------------------------ (b) equality


@pytest.fixture(scope="module", params=["plain", "live"])
def pair(request, lib, tmp_path_factory):
    d = tmp_path_factory.mktemp("tv3")
    arch = dict(ARCH, inputs_v2=True) if request.param == "live" else dict(ARCH)
    _ckpt(lib, d / "base.pt", arch, steps=2)
    src = d / "base.pt"
    if request.param == "live":
        transplant_effects_checkpoint(src, d / "eff.pt", lib, log=_quiet)
        transplant_fool_checkpoint(d / "eff.pt", d / "fool.pt", lib, log=_quiet)
        src = d / "fool.pt"
        # make the v2 / effect / Fool outlets non-zero, so equality is tested on a model that uses them
        ck = torch.load(src, map_location="cpu", weights_only=False)
        g = torch.Generator().manual_seed(1)
        for k, v in ck["model"].items():
            if k.split("_")[0] in ("v2", "fool") or k.startswith("eff_out"):
                if v.is_floating_point():
                    ck["model"][k] = torch.randn(v.shape, generator=g) * 0.01
        torch.save(ck, src)
    rec = transplant_v3_checkpoint(src, d / "v3.pt", lib, log=_quiet)
    old, _, ck1 = load_checkpoint(src, library=lib)
    new, _, ck2 = load_checkpoint(d / "v3.pt", library=lib)
    if request.param == "live":
        assert old.inputs_v2 and old.inputs_effects and old.inputs_fool and old.depth > 0
        for o in old.zero_outlets:
            assert bool(getattr(old, o).weight.any()), f"{o} is still zero"
    return old, new, ck1, ck2, rec, d


def test_transplant_record_and_optimizer(pair):
    old, new, ck1, ck2, rec, _ = pair
    assert new.inputs_v3 and not old.inputs_v3
    assert ck2["arch"] == {**ck1["arch"], "inputs_v3": True} and ck2["config"]["inputs_v3"] is True
    assert ck2["spec_compat"]["model_inputs"] == "identical" and "transplant_v3" in ck2
    assert rec["new_params"] == param_count(new) - param_count(old) == (73 + 12 + 5) * ARCH["d"]
    assert rec["outlets"] == list(V3_OUTLETS)
    names1 = [n for n, _ in old.named_parameters()]
    names2 = [n for n, _ in new.named_parameters()]
    assert names2[:len(names1)] == names1 and all(n.split(".")[0] in V3_OUTLETS for n in names2[len(names1):])
    st1, st2 = ck1["optimizer"]["state"], ck2["optimizer"]["state"]
    assert set(st2) == set(st1)            # the old parameters' state (index = position, unchanged); none for the new
    for i in st1:
        assert all(torch.equal(st1[i][k], st2[i][k]) for k in st1[i])
    torch.optim.Adam(new.parameters(), lr=1e-3, eps=1e-5).load_state_dict(ck2["optimizer"])


@pytest.mark.parametrize("deriv", ["module", "patched"])
def test_transplant_bit_equal_on_v3_decisions(pair, v3_batch, lib, deriv, monkeypatch):
    old, new, *_ = pair
    if deriv == "patched":
        monkeypatch.setattr(derived, "budget_features", _fake_budget)
        monkeypatch.setattr(derived, "pair_features", _fake_pair)
    x2 = obs_to_torch(v3_batch, "cpu", buffers=new.input_buffers)
    bg, be = derived.budget_features(x2, lib.cols)
    pf = derived.pair_features(x2, lib.cols, new._v3_target_all)
    if deriv == "patched":
        assert bg.any() and be.any() and pf.any()      # non-zero derived rows reach the outlets
    print(f"derived {deriv}: non-zero budget rows {int(bg.any(-1).sum())}, pair rows {int(pf.any(-1).sum())}")
    with torch.no_grad():
        l1, v1, h1 = old(obs_to_torch(v3_batch, "cpu", buffers=old.input_buffers), aux=True)
        l2, v2, h2 = new(x2, aux=True)
    assert torch.equal(l1, l2) and torch.equal(v1, v2)
    assert all(torch.equal(h1[k], h2[k]) for k in h1)


# ------------------------------------------------------------------------------------------------ (c) live + gradient


@pytest.mark.parametrize("outlet", V3_OUTLETS)
def test_outlet_is_live_and_gets_gradient(pair, v3_batch, outlet, patched_derived):
    _, new, *_ = pair
    x = obs_to_torch(v3_batch, "cpu", buffers=new.input_buffers)
    new.train()
    new.zero_grad(set_to_none=True)
    logits, value, aux = new(x, aux=True)
    valid = logits > -1e8
    lp = torch.log_softmax(logits, -1)
    loss = (-(lp.masked_fill(~valid, 0) * valid).sum() / valid.sum() + value.pow(2).mean()
            + sum(v.pow(2).mean() for v in aux.values()))
    loss.backward()
    g = getattr(new, outlet).weight.grad
    new.eval()
    assert g is not None and float(g.abs().sum()) > 0, f"{outlet}: no gradient"
    with torch.no_grad():
        l0, v0 = new(x)
        w = getattr(new, outlet).weight
        saved = w.detach().clone()
        w.copy_(torch.randn_like(w) * 0.5)
        try:
            l1, v1 = new(x)
        finally:
            w.copy_(saved)
    assert not torch.equal(l0, l1) or not torch.equal(v0, v1), f"{outlet}: a non-zero outlet changes nothing"


def test_forecast_and_combat_inputs_reach_the_outlets(pair, v3_batch, lib):
    """Without any derived feature, the forecast alone feeds v3_enemy and combat_x alone feeds v3_global: their input
    rows are non-zero exactly on the decisions with v3 data, and zero elsewhere."""
    _, new, *_ = pair
    x = obs_to_torch(v3_batch, "cpu", buffers=new.input_buffers)
    f = new._v3_forecast(x)
    cxf = new._v3_combat(x)
    assert f.shape[-1] == 71 and cxf.shape[-1] == 8 and torch.isfinite(f).all() and torch.isfinite(cxf).all()
    fx = x["enemy_forecast_x"]
    assert torch.equal(f.abs().sum(-1) > 0, fx.abs().sum(-1) > 0)
    assert torch.equal(cxf.abs().sum(-1) > 0, x["combat_x"].abs().sum(-1) > 0)
    # a slot past intent_n_k is masked even when the buffer holds a value there
    x2 = {k: v.clone() for k, v in x.items()}
    c = lib.cols["enemy_forecast_x"]
    x2["enemy_forecast_x"][..., c["intent_n_1"]] = 0
    x2["enemy_forecast_x"][..., c["intent_n_2"]] = 0
    assert not new._v3_forecast(x2)[..., :66].any()
    # dies = valid & hp_after_enemy_turn <= 0
    cc = lib.cols["combat_x"]
    dies = (x["combat_x"][:, cc["valid"]] == 1) & (x["combat_x"][:, cc["hp_after_enemy_turn"]] <= 0)
    assert torch.equal(cxf[:, -1] > 0, dies)


# ------------------------------------------------------------------------------------------------ (d) refusals


def test_refusals(pair, lib, tmp_path):
    old, new, ck1, ck2, rec, d = pair
    with pytest.raises(ValueError, match="already reads inputs v3"):
        transplant_v3_checkpoint(d / "v3.pt", tmp_path / "again.pt", lib, log=_quiet)
    # a spec without the v3 buffers
    with pytest.raises(ValueError, match="transplant-v3"):
        Policy(_without_v3(lib), **ARCH, inputs_v3=True)
    bad = lib.to_json()
    bad["cols"] = dict(bad["cols"], combat_x={**bad["cols"]["combat_x"], "extra": 7})
    with pytest.raises(ValueError, match="combat_x columns"):
        Policy(ModelSpec.from_json(bad), **ARCH, inputs_v3=True)
    # check_spec_compat: a v3 model's checkpoint spec without the buffers is refused, with the transplant hint
    with pytest.raises(SpecMismatch, match="transplant-v3"):
        check_spec_compat(_without_v3(ModelSpec.from_json(ck2["spec"])), lib, inputs_v3=True)
    other = ModelSpec.from_json(ck2["spec"]).to_json()
    other["cols"]["enemy_forecast_x"] = dict(reversed(list(other["cols"]["enemy_forecast_x"].items())))
    other["cols"]["enemy_forecast_x"] = {k: i for i, k in enumerate(other["cols"]["enemy_forecast_x"])}
    with pytest.raises(SpecMismatch, match="enemy_forecast_x"):
        check_spec_compat(other, lib, inputs_v3=True)
    # a library without the buffers: transplant and load refuse
    nolib = _without_v3(lib)
    with pytest.raises(SpecMismatch, match="inputs v3 need a library"):
        v3_spec(ModelSpec.from_json(ck1["spec"]), nolib)
    with pytest.raises(SpecMismatch):
        transplant_v3_checkpoint(d / "base.pt", tmp_path / "nolib.pt", nolib, log=_quiet)
    with pytest.raises(SpecMismatch, match="library has no"):
        load_checkpoint(d / "v3.pt", library=nolib)
    # a non-zero outlet in the target
    torch.manual_seed(0)
    m = Policy(ModelSpec.from_json(ck2["spec"]), **ck2["arch"])
    with torch.no_grad():
        m.v3_pair.weight.fill_(1.0)
    with pytest.raises(ValueError, match="not zero"):
        transplant_v3_state_dict(old.state_dict(), m)
    with pytest.raises(ValueError, match="not built with inputs_v3"):
        transplant_v3_state_dict(old.state_dict(), old)
    # resuming a non-v3 checkpoint with --inputs-v3
    run = tmp_path / "run"
    (run / "checkpoints").mkdir(parents=True)
    shutil.copy(d / "base.pt", run / "checkpoints" / "ckpt-0000003.pt")
    with pytest.raises(ValueError, match="transplant-v3"):
        plan_run({"out": str(run), "inputs_v3": True}, "auto", log=_quiet)
    # ... and a v3 checkpoint resumed with --no-inputs-v3
    run2 = tmp_path / "run2"
    (run2 / "checkpoints").mkdir(parents=True)
    shutil.copy(d / "v3.pt", run2 / "checkpoints" / "ckpt-0000003.pt")
    with pytest.raises(ValueError, match="architecture mismatch"):
        plan_run({"out": str(run2), "inputs_v3": False}, "auto", log=_quiet)


def test_cli_transplant_v3(pair, tmp_path, capsys):
    from sts2train.cli import main

    *_, d = pair
    assert main(["transplant-v3", str(d / "base.pt"), str(tmp_path / "a.pt")]) == 0
    assert main(["transplant-v3", str(d / "base.pt"), "--out", str(tmp_path / "b.pt")]) == 0
    a = torch.load(tmp_path / "a.pt", map_location="cpu", weights_only=False)
    b = torch.load(tmp_path / "b.pt", map_location="cpu", weights_only=False)
    assert a["weights_hash"] == b["weights_hash"] and a["arch"]["inputs_v3"] is True
    assert main(["transplant-v3", str(tmp_path / "a.pt"), str(tmp_path / "c.pt")]) == 2
    assert "already reads inputs v3" in capsys.readouterr().out
    assert main(["transplant-v3", str(d / "base.pt")]) == 2


# ------------------------------------------------------------------------------------------------ (e) monitor


def test_monitor_lists_the_outlets(pair, v3_batch, patched_derived):
    from sts2train import diagnostics as D

    _, new, *_ = pair
    outs = D.find_outlets(new)
    assert all(o in outs for o in V3_OUTLETS), outs
    groups = {D.param_group(n, set(outs)) for n, _ in new.named_parameters()}
    assert {f"in.{o}" for o in V3_OUTLETS} <= groups
    assert all(o in D.OUTLET_BASE for o in V3_OUTLETS) and "v3_pair" in D.PROXY_BASE
    probe = D.OutletProbe(new, outs)
    try:
        with torch.no_grad():
            new(obs_to_torch(v3_batch, "cpu", buffers=new.input_buffers))
    finally:
        probe.close()
    rat = probe.ratios()
    for o in V3_OUTLETS:
        assert rat[f"inputs.{o}.active_frac"] > 0, (o, rat)
        assert rat[f"inputs.{o}.out_ratio"] == 0.0, (o, rat)


# ------------------------------------------------------------------------------------------------ (f) learning


def test_transplanted_v3_run_learns_and_resumes(tmp_path, patched_derived):
    base = tmp_path / "base"
    given = {**RUN, **ARCH, "out": str(base), "max_updates": 1}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    s = train(cfg, log=_quiet, given=given)
    ck = Path(s["last_checkpoint"])
    ck = ck if ck.is_absolute() or ck.exists() else base / ck
    lib = ModelSpec.from_schema(schema_of(load()))
    run = tmp_path / "v3"
    tp = run / "checkpoints" / "ckpt-0000001.pt"
    transplant_v3_checkpoint(ck, tp, lib, log=_quiet)
    before = torch.load(tp, map_location="cpu", weights_only=False)["model"]
    cfg2, ck2, p2 = plan_run({"out": str(run), "max_updates": 3}, "auto", log=_quiet)
    assert cfg2.inputs_v3 and int(ck2["updates"]) == 1
    train(cfg2, log=_quiet, resume=ck2, resume_path=p2)
    rows = read_jsonl(run / "metrics.jsonl")
    assert [r["update"] for r in rows] == [2, 3] and all(math.isfinite(r["loss"]) for r in rows)
    after = load_checkpoint(run / "checkpoints" / "ckpt-0000003.pt")[2]["model"]
    moved = {n: float((after[f"{n}.weight"] - before[f"{n}.weight"]).abs().max()) for n in V3_OUTLETS}
    print("v3 outlet movement after 2 updates:", moved)
    assert all(v > 0 for v in moved.values()), moved
    cfg3, ck3, p3 = plan_run({"out": str(run), "max_updates": 4}, "auto", log=_quiet)
    assert train(cfg3, log=_quiet, resume=ck3, resume_path=p3)["updates"] == 4


# ------------------------------------------------------------------------------------------------ (g) old specs


def test_pre_v3_spec_passes_unchanged(lib):
    old = _without_v3(lib)
    for kw in ({}, {"inputs_v2": True}, {"inputs_fool": True}, {"inputs_v2": True, "inputs_fool": True}):
        rep = check_spec_compat(old, lib, **kw)
        assert rep["model_inputs"] == "identical" and not rep["widened_enums"], (kw, rep)
        assert not any(b in x for x in rep["other_differences"] for b in V3_BUFFERS), rep
    assert check_spec_compat(lib, lib, inputs_v3=True)["model_inputs"] == "identical"


# ------------------------------------------------------------------------------------------------ (h) flag combinations


@pytest.mark.parametrize("flags", ["v3", "v3_fool", "v3_v2_effects_fool"])
@pytest.mark.parametrize("deriv", ["module", "patched"])
def test_flag_combinations_forward(lib, v3_batch, flags, deriv, monkeypatch):
    if deriv == "patched":
        monkeypatch.setattr(derived, "budget_features", _fake_budget)
        monkeypatch.setattr(derived, "pair_features", _fake_pair)
    kw = {"inputs_v3": True, "inputs_fool": "fool" in flags, "inputs_v2": "v2" in flags,
          "inputs_effects": "effects" in flags}
    spec = lib
    if kw["inputs_effects"]:
        spec = ModelSpec.from_json(lib.to_json())
        spec.effects = E.spec_record(E.load_tables(), {k: spec.vocab[k] for k in E.EFFECT_KINDS})
    torch.manual_seed(0)
    m = Policy(spec, **ARCH, **kw).eval()
    assert m.input_buffers == input_buffers(kw["inputs_v2"], kw["inputs_fool"], True)
    with torch.no_grad():
        logits, value, aux = m(obs_to_torch(v3_batch, "cpu", buffers=m.input_buffers), aux=True)
    valid = logits > -1e8
    assert torch.isfinite(logits[valid]).all() and torch.isfinite(value).all()
    assert all(torch.isfinite(v).all() for v in aux.values())
