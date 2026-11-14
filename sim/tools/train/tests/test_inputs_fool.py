"""Inputs for the Fool (`Policy(inputs_fool=True)`, train --inputs-fool, `sts2train transplant-fool`;
docs/fool-training-readiness-2026-11-14.md). Gates:

(a) off = the model without it: no Fool parameter, buffer or input; the arch dict and the preset sizes are unchanged; the
    same seed draws the same other parameters with it on (it is built last);
(b) transplant equality: a model and its transplant compute bit-identical logits, values and aux heads on real FOOL
    decisions whose Fool fields are NOT zero (arrows, enemy_arrows, hand_calc; random play as the Fool, A0), for a
    plain model and for a model with inputs v2 + effect descriptors; Adam state carries over;
(c) every outlet is live (a non-zero outlet changes the outputs on those decisions) and gets a gradient from a loss on
    them;
(d) refusals: a second transplant, a non-Fool checkpoint resumed with --inputs-fool, a spec without the Fool buffers or
    the card tag table, a non-zero outlet at transplant time;
(e) the monitor lists the four outlets;
(f) a transplanted run on the Fool trains and resumes.
CPU only."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
import torch
from sts2vec import PoolSpec, VecEnv, load, random_actions, schema_of

from sts2train.features import (FOOL_BUFFERS, USED_BUFFERS, V2_BUFFERS, ModelSpec, SpecMismatch, bind_spec,
                                check_spec_compat, input_buffers, obs_to_torch)
from sts2train.model import FOOL_OUTLETS, PRESETS, Policy, fool_state_names, param_count, transplant_fool_state_dict
from sts2train.ppo import (load_checkpoint, make_checkpoint, plan_run, resolve_config, train,
                           transplant_effects_checkpoint, transplant_fool_checkpoint)
from sts2train.runlog import read_jsonl

ARCH = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2, "aux_heads": True, "deck_counts": True}
PER_CAT = 24
RUN = {"envs": 8, "threads": 2, "rollout": 8, "minibatch": 32, "epochs": 1, "eval_every": 0, "ckpt_every": 1,
       "ckpt_every_min": 0, "keep_ckpts": 3, "log_every": 100, "max_hours": 0.5, "torch_threads": 1,
       "characters": ("FOOL",), "ascension": 0, "start_mode": "stream", "seed": 5, "macros": "rest,shop,prompt"}


def _quiet(m):
    pass


@pytest.fixture(scope="module")
def lib():
    s = ModelSpec.from_schema(schema_of(load()))
    bind_spec(s)
    if s.card_tags is None or any(b not in s.shapes for b in FOOL_BUFFERS):
        pytest.skip("the library has no Fool fields (built before fool/encoder)")
    return s


@pytest.fixture(scope="module")
def fool_batch(lib):
    """Real Fool combat decisions (random play, A0) with the buffers of every input set; every Fool buffer is non-zero
    in some rows."""
    bufs = input_buffers(True, True)
    rows: dict[str, list] = {"arrows": [], "enemy_arrows": [], "hand_calc": [], "other": []}
    env = VecEnv(32, threads=2, pool=PoolSpec(characters=("FOOL",), ascension=0, count=32, seed_prefix="TFOOL"),
                 seed_text="TFOOL", macros="rest,shop,prompt")
    try:
        env.pool.warm()
        rng = np.random.default_rng(3)
        obs = env.reset()
        for _ in range(3000):
            for i in range(len(obs["cand_n"])):
                if int(obs["cand_n"][i]) <= 0:
                    continue
                for b in FOOL_BUFFERS:
                    if np.any(obs[b][i] != 0) and len(rows[b]) < PER_CAT:
                        rows[b].append({k: np.array(obs[k][i]) for k in bufs})
                        break
                else:
                    if len(rows["other"]) < 8:
                        rows["other"].append({k: np.array(obs[k][i]) for k in bufs})
            if all(len(v) >= PER_CAT for k, v in rows.items() if k != "other"):
                break
            obs, *_ = env.step(random_actions(rng, obs["cand_n"]))
    finally:
        env.close()
    print({k: len(v) for k, v in rows.items()})
    for b in FOOL_BUFFERS:
        assert rows[b], f"random Fool play produced no decision with a non-zero {b}"
    allr = [r for v in rows.values() for r in v]
    return {k: np.stack([r[k] for r in allr]) for k in bufs}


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


# ------------------------------------------------------------------------------------------------ (a) off


def test_off_is_unchanged(lib):
    torch.manual_seed(0)
    m = Policy(lib, **ARCH)
    assert not m.inputs_fool and m.input_buffers == USED_BUFFERS and "inputs_fool" not in m.arch
    assert not any(k.split(".")[0] in FOOL_OUTLETS or k == "_ct_mask" for k in dict(m.named_buffers()) | m.state_dict())
    sizes = {name: param_count(Policy(lib, **kw)) for name, kw in PRESETS.items()}
    assert sizes == {"smoke": 961_022, "small": 1_187_486, "mid": 2_839_454, "mid-deep": 4_174_046,
                     "large": 15_817_118}, sizes          # test_smoke.test_preset_sizes
    torch.manual_seed(0)
    m2 = Policy(lib, **ARCH, inputs_fool=True)
    sd1, sd2 = m.state_dict(), m2.state_dict()
    assert all(torch.equal(sd1[k], sd2[k]) for k in sd1)
    assert set(sd2) - set(sd1) == set(fool_state_names(m2)) == {f"{n}.weight" for n in FOOL_OUTLETS}
    assert all(not bool(sd2[f"{n}.weight"].any()) for n in FOOL_OUTLETS)
    assert m2.input_buffers == USED_BUFFERS + FOOL_BUFFERS
    assert Policy(lib, **ARCH, inputs_v2=True, inputs_fool=True).input_buffers == USED_BUFFERS + V2_BUFFERS + FOOL_BUFFERS
    # 4 bias-free outlets: arrows (11 -> d), enemy (3 -> d), hand (11 -> d), tags (16 -> 48)
    d = ARCH["d"]
    assert param_count(m2) - param_count(m) == 11 * d + 3 * d + 11 * d + 16 * 48


# ------------------------------------------------------------------------------------------------ (b) equality


@pytest.fixture(scope="module", params=["plain", "v2_effects"])
def pair(request, lib, tmp_path_factory):
    d = tmp_path_factory.mktemp("tfool")
    arch = dict(ARCH, inputs_v2=True) if request.param == "v2_effects" else dict(ARCH)
    _ckpt(lib, d / "base.pt", arch, steps=2)
    src = d / "base.pt"
    if request.param == "v2_effects":
        transplant_effects_checkpoint(src, d / "eff.pt", lib, log=_quiet)
        src = d / "eff.pt"
        # make the effect / v2 outlets non-zero, so equality is tested on a model that uses them
        ck = torch.load(src, map_location="cpu", weights_only=False)
        g = torch.Generator().manual_seed(1)
        for k, v in ck["model"].items():
            if (k.startswith("v2_") or k.startswith("eff_out")) and v.is_floating_point():
                ck["model"][k] = torch.randn(v.shape, generator=g) * 0.01
        torch.save(ck, src)
    rec = transplant_fool_checkpoint(src, d / "fool.pt", lib, log=_quiet)
    old, _, ck1 = load_checkpoint(src, library=lib)
    new, _, ck2 = load_checkpoint(d / "fool.pt", library=lib)
    return old, new, ck1, ck2, rec, d


def test_transplant_record_and_optimizer(pair):
    old, new, ck1, ck2, rec, _ = pair
    assert new.inputs_fool and not old.inputs_fool
    assert ck2["arch"] == {**ck1["arch"], "inputs_fool": True} and ck2["config"]["inputs_fool"] is True
    assert ck2["spec_compat"]["model_inputs"] == "identical"
    assert rec["new_params"] == param_count(new) - param_count(old) > 0 and rec["outlets"] == list(FOOL_OUTLETS)
    names1 = [n for n, _ in old.named_parameters()]
    names2 = [n for n, _ in new.named_parameters()]
    assert names2[:len(names1)] == names1 and all(n.split(".")[0] in FOOL_OUTLETS for n in names2[len(names1):])
    st1, st2 = ck1["optimizer"]["state"], ck2["optimizer"]["state"]
    assert set(st2) == set(st1)            # the old parameters' state (index = position, unchanged); none for the new
    for i in st1:
        assert all(torch.equal(st1[i][k], st2[i][k]) for k in st1[i])
    torch.optim.Adam(new.parameters(), lr=1e-3, eps=1e-5).load_state_dict(ck2["optimizer"])


def test_transplant_bit_equal_on_fool_decisions(pair, fool_batch):
    old, new, *_ = pair
    for b in FOOL_BUFFERS:
        assert np.any(fool_batch[b] != 0), b
    with torch.no_grad():
        l1, v1, h1 = old(obs_to_torch(fool_batch, "cpu", buffers=old.input_buffers), aux=True)
        l2, v2, h2 = new(obs_to_torch(fool_batch, "cpu", buffers=new.input_buffers), aux=True)
    assert torch.equal(l1, l2) and torch.equal(v1, v2)
    assert all(torch.equal(h1[k], h2[k]) for k in h1)


# ------------------------------------------------------------------------------------------------ (c) live + gradient


@pytest.mark.parametrize("outlet", FOOL_OUTLETS)
def test_outlet_is_live_and_gets_gradient(pair, fool_batch, outlet):
    _, new, *_ = pair
    x = obs_to_torch(fool_batch, "cpu", buffers=new.input_buffers)
    new.train()
    new.zero_grad(set_to_none=True)
    logits, value = new(x)
    valid = logits > -1e8
    lp = torch.log_softmax(logits, -1)
    loss = -(lp.masked_fill(~valid, 0) * valid).sum() / valid.sum() + value.pow(2).mean()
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


# ------------------------------------------------------------------------------------------------ (d) refusals


def test_refusals(pair, lib, tmp_path):
    old, new, ck1, ck2, rec, d = pair
    with pytest.raises(ValueError, match="already reads the inputs for the Fool"):
        transplant_fool_checkpoint(d / "fool.pt", tmp_path / "again.pt", lib, log=_quiet)
    # a spec without the Fool buffers / the tag table
    spec = ModelSpec.from_json({**lib.to_json(), "card_tags": None})
    with pytest.raises(ValueError, match="card_tags"):
        Policy(spec, **ARCH, inputs_fool=True)
    d2 = lib.to_json()
    d2["shapes"] = {k: v for k, v in d2["shapes"].items() if k != "arrows"}
    with pytest.raises(ValueError, match="arrows"):
        Policy(ModelSpec.from_json(d2), **ARCH, inputs_fool=True)
    # check_spec_compat: a Fool model's checkpoint spec without the table is refused; values only reported
    no_tags = {**ck2["spec"], "card_tags": None}
    with pytest.raises(SpecMismatch, match="card_tags"):
        check_spec_compat(no_tags, lib, inputs_fool=True)
    other = dict(ck2["spec"])
    other["card_tags"] = [list(r) for r in other["card_tags"]]
    other["card_tags"][2] = [other["card_tags"][2][0] ^ 1]
    rep = check_spec_compat(other, lib, inputs_fool=True)
    assert any("card_tags: 1 card rows differ" in x for x in rep["other_differences"])
    # a non-zero outlet in the target
    torch.manual_seed(0)
    m = Policy(ModelSpec.from_json(ck2["spec"]), **ck2["arch"])
    with torch.no_grad():
        m.fool_tags.weight.fill_(1.0)
    with pytest.raises(ValueError, match="not zero"):
        transplant_fool_state_dict(old.state_dict(), m)
    # resuming a non-Fool checkpoint with --inputs-fool
    run = tmp_path / "run"
    (run / "checkpoints").mkdir(parents=True)
    import shutil
    shutil.copy(d / "base.pt", run / "checkpoints" / "ckpt-0000003.pt")
    with pytest.raises(ValueError, match="transplant-fool"):
        plan_run({"out": str(run), "inputs_fool": True}, "auto", log=_quiet)


# ------------------------------------------------------------------------------------------------ (e) monitor


def test_monitor_lists_the_outlets(pair, fool_batch):
    from sts2train import diagnostics as D

    _, new, *_ = pair
    outs = D.find_outlets(new)
    assert all(o in outs for o in FOOL_OUTLETS), outs
    groups = {D.param_group(n, set(outs)) for n, _ in new.named_parameters()}
    assert {f"in.{o}" for o in FOOL_OUTLETS} <= groups
    r = D.fool_tags_ratio(new)
    assert r["inputs.fool_tags.out_ratio"] == 0.0 and 0 < r["inputs.fool_tags.active_frac"] < 1
    probe = D.OutletProbe(new, outs)
    try:
        with torch.no_grad():
            new(obs_to_torch(fool_batch, "cpu", buffers=new.input_buffers))
    finally:
        probe.close()
    rat = probe.ratios()
    for o in ("fool_arrows", "fool_enemy", "fool_hand"):
        assert rat[f"inputs.{o}.active_frac"] > 0, (o, rat)
        assert rat[f"inputs.{o}.out_ratio"] == 0.0, (o, rat)


# ------------------------------------------------------------------------------------------------ (f) learning


def test_transplanted_fool_run_learns_and_resumes(tmp_path):
    base = tmp_path / "base"
    given = {**RUN, **ARCH, "out": str(base), "max_updates": 1}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    s = train(cfg, log=_quiet, given=given)
    ck = Path(s["last_checkpoint"])
    ck = ck if ck.is_absolute() or ck.exists() else base / ck
    lib = ModelSpec.from_schema(schema_of(load()))
    run = tmp_path / "fool"
    tp = run / "checkpoints" / "ckpt-0000001.pt"
    transplant_fool_checkpoint(ck, tp, lib, log=_quiet)
    before = torch.load(tp, map_location="cpu", weights_only=False)["model"]
    cfg2, ck2, p2 = plan_run({"out": str(run), "max_updates": 3}, "auto", log=_quiet)
    assert cfg2.inputs_fool and int(ck2["updates"]) == 1
    train(cfg2, log=_quiet, resume=ck2, resume_path=p2)
    rows = read_jsonl(run / "metrics.jsonl")
    assert [r["update"] for r in rows] == [2, 3] and all(math.isfinite(r["loss"]) for r in rows)
    after = load_checkpoint(run / "checkpoints" / "ckpt-0000003.pt")[2]["model"]
    moved = {n: float((after[f"{n}.weight"] - before[f"{n}.weight"]).abs().max()) for n in FOOL_OUTLETS}
    print("Fool outlet movement after 2 updates:", moved)
    assert all(v > 0 for v in moved.values()), moved
    cfg3, ck3, p3 = plan_run({"out": str(run), "max_updates": 4}, "auto", log=_quiet)
    assert train(cfg3, log=_quiet, resume=ck3, resume_path=p3)["updates"] == 4
