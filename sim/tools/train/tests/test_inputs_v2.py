"""Model inputs version 2 (`Policy(inputs_v2=True)`, train --inputs-v2, `sts2train transplant-inputs`;
docs/model-inputs-v2-2026-11-14.md). Gates:

(a) off = version 1: no v2 parameter, buffer or input; the arch dict and the preset sizes are unchanged;
(b) transplant equality: a version-1 model and its transplant compute bit-identical logits, values and aux heads on
    real observations of every decision type (combat, rewards screen with the TakeRewardCard macros, opened card reward,
    map, shop with removal macros, rest site with SMITH macros, event, prompt), collected from a random-play VecEnv with
    macros rest,shop,prompt; the optimizer state carries over (old parameters), the new ones start without state;
(c) the new inputs are live: a non-zero outlet changes the outputs at the decision types it serves;
(d) the checks: a v2 checkpoint passes check_spec_compat and loads; a v1 checkpoint resumed with --inputs-v2, a v2
    spec without the v2 buffers and a second transplant are refused;
(e) learning: a transplanted run resumes, the outlets get gradients and move, the loss stays finite, it resumes again;
    the teacher-guided start works with a v1 teacher for a v2 student and a v2 teacher for a v1 student.
CPU only."""

from __future__ import annotations

import copy
import math
import shutil
from pathlib import Path

import numpy as np
import pytest
import torch
from sts2vec import PoolSpec, VecEnv, load, random_actions, schema_of

from sts2train.features import (USED_BUFFERS, V2_BUFFERS, ModelSpec, SpecMismatch, bind_spec, check_spec_compat,
                                input_buffers, obs_to_torch)
from sts2train.model import PRESETS, V2_OUTLETS, Policy, param_count, v2_parameter_names
from sts2train.ppo import (TrainConfig, load_checkpoint, make_checkpoint, plan_run, resolve_config,
                           transplant_checkpoint, train)
from sts2train.runlog import read_jsonl

ARCH = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2, "aux_heads": True, "deck_counts": True}
CATS = ("combat", "rewards_macro", "card_reward", "map", "shop_remove", "rest_smith", "event", "prompt")
PER_CAT = 16
OPTIONAL = ("card_reward",)     # the opened card screen: reached only after a REROLL (Driftwood) or from a save
RUN = {"envs": 8, "threads": 2, "rollout": 8, "minibatch": 32, "epochs": 1, "eval_every": 0, "ckpt_every": 1,
       "ckpt_every_min": 0, "keep_ckpts": 3, "log_every": 100, "max_hours": 0.5, "torch_threads": 1,
       "characters": ("SILENT",), "ascension": 10, "start_mode": "stream", "seed": 5, "macros": "rest,shop,prompt"}


def _quiet(m):
    pass


@pytest.fixture(scope="module")
def lib():
    s = ModelSpec.from_schema(schema_of(load()))
    bind_spec(s)
    return s


def _classify(obs, spec) -> list[set[str]]:
    gi, gc = obs["global_i"], spec.cols["global_i"]
    names = spec.enum_names["RunPhase"]
    kinds = spec.enum_names["RunActionKind"]
    cc = spec.cols["cand"]
    k = {n: kinds.index(n) for n in ("TakeRewardCard", "BuyEntry", "ChooseRestOption")}
    out = []
    for i in range(len(gi)):
        n = int(obs["cand_n"][i])
        if n <= 0:
            out.append(set())
            continue
        dk = names[int(gi[i, gc["decision_kind"]])]
        cand = obs["cand"][i, :n]
        macro = cand[:, cc["B"]] >= 0
        c = set()
        if dk == "Combat":
            c.add("combat")
        elif dk == "Map":
            c.add("map")
        elif dk == "Rewards" and (cand[:, cc["kind"]] == k["TakeRewardCard"]).any():
            c.add("rewards_macro")
        elif dk == "CardReward":
            c.add("card_reward")
        elif dk == "Shop" and ((cand[:, cc["kind"]] == k["BuyEntry"]) & macro).any():
            c.add("shop_remove")
        elif dk == "RestSite" and ((cand[:, cc["kind"]] == k["ChooseRestOption"]) & macro).any():
            c.add("rest_smith")
        elif dk == "Event":
            c.add("event")
        elif dk == "Prompt":
            c.add("prompt")
        out.append(c)
    return out


@pytest.fixture(scope="module")
def batches(lib):
    """{category: numpy obs batch (the v2 input buffers) of up to PER_CAT real decisions}."""
    bufs = input_buffers(True)
    got: dict[str, list] = {c: [] for c in CATS}
    env = VecEnv(64, threads=2, pool=PoolSpec(characters=("SILENT",), ascension=0, count=64, seed_prefix="TV2"),
                 seed_text="TV2", macros="rest,shop,prompt")
    try:
        env.pool.warm()
        rng = np.random.default_rng(7)
        obs = env.reset()
        for _ in range(4000):
            for i, cs in enumerate(_classify(obs, lib)):
                for c in cs:
                    if len(got[c]) < PER_CAT:
                        got[c].append({b: np.array(obs[b][i]) for b in bufs})
            if all(len(v) >= PER_CAT for c, v in got.items() if c not in OPTIONAL):
                break
            obs, *_ = env.step(random_actions(rng, obs["cand_n"]))
    finally:
        env.close()
    print({c: len(v) for c, v in got.items()})
    missing = [c for c, v in got.items() if not v and c not in OPTIONAL]
    assert not missing, f"random play reached no {missing} decision"
    return {c: {b: np.stack([r[b] for r in rows]) for b in bufs} for c, rows in got.items() if rows}


def _x(batch, bufs):
    return obs_to_torch(batch, "cpu", buffers=bufs)


def _v1_checkpoint(lib, path, seed=0, steps=1):
    """A training checkpoint of a version-1 model (ARCH) with Adam state (`steps` random-gradient steps)."""
    torch.manual_seed(seed)
    cfg = resolve_config({**ARCH, "macros": "rest,shop,prompt"})
    model = Policy(lib, **{k: v for k, v in ARCH.items()})
    opt = torch.optim.Adam(model.parameters(), lr=1e-3, eps=1e-5)
    for _ in range(steps):
        opt.zero_grad()
        sum((p * torch.randn_like(p)).sum() for p in model.parameters()).backward()
        opt.step()
    ck = make_checkpoint(model, opt, lib, cfg, {"updates": 3, "env_steps": 100}, np.random.default_rng(0),
                         torch.device("cpu"))
    torch.save(ck, path)
    return model


# ------------------------------------------------------------------------------------------------ (a) off


def test_off_is_version_one(lib):
    torch.manual_seed(0)
    m = Policy(lib, **ARCH)
    assert not m.inputs_v2 and m.input_buffers == USED_BUFFERS
    assert m.arch == {**{k: ARCH[k] for k in ("d", "s", "depth", "heads", "ff_mult")}, "aux_heads": True,
                      "deck_counts": True}
    assert not any(k.startswith("v2_") or k.startswith("_cs_") for k in dict(m.named_buffers()) | m.state_dict())
    sizes = {name: param_count(Policy(lib, **kw)) for name, kw in PRESETS.items()}
    # the same numbers as test_smoke.test_preset_sizes: RestOption +EVOLVE, +RESTORE (wave 2) added 32 to each preset
    # (960,766 / 1,187,230 / 2,839,198 / 4,173,790 / 15,816,862 before) and the 28 Fool card_vars (fool/int: +224 each)
    assert sizes == {"smoke": 961_022, "small": 1_187_486, "mid": 2_839_454, "mid-deep": 4_174_046,
                     "large": 15_817_118}, sizes
    # the same seed draws the same version-1 parameters with the v2 part on (it is built last)
    torch.manual_seed(0)
    m2 = Policy(lib, **ARCH, inputs_v2=True)
    sd1, sd2 = m.state_dict(), m2.state_dict()
    assert all(torch.equal(sd1[k], sd2[k]) for k in sd1)
    assert set(sd2) - set(sd1) == set(v2_parameter_names(m2))
    assert all(not bool(sd2[f"{n}.weight"].any()) for n in V2_OUTLETS)
    assert m2.input_buffers == USED_BUFFERS + V2_BUFFERS
    assert TrainConfig().inputs_v2 is False


# ------------------------------------------------------------------------------------------------ (b) equality


@pytest.fixture(scope="module")
def pair(lib, tmp_path_factory):
    d = tmp_path_factory.mktemp("tp")
    _v1_checkpoint(lib, d / "v1.pt", steps=2)
    rec = transplant_checkpoint(d / "v1.pt", d / "v2.pt", lib, log=_quiet)
    old, _, ck1 = load_checkpoint(d / "v1.pt", library=lib)
    new, nspec, ck2 = load_checkpoint(d / "v2.pt", library=lib)
    return old, new, ck1, ck2, rec, d


def test_transplant_record_and_optimizer(pair):
    old, new, ck1, ck2, rec, _ = pair
    assert new.inputs_v2 and not old.inputs_v2
    assert ck2["arch"] == {**ck1["arch"], "inputs_v2": True} and ck2["config"]["inputs_v2"] is True
    assert ck2["spec_compat"]["model_inputs"] == "identical"
    assert rec["new_params"] == param_count(new) - param_count(old) > 0
    assert ck2["updates"] == ck1["updates"] and ck2["transplant"]["from_weights_hash"] == ck1["weights_hash"]
    names1 = [n for n, _ in old.named_parameters()]
    names2 = [n for n, _ in new.named_parameters()]
    assert names2[:len(names1)] == names1 and all(n.startswith("v2_") for n in names2[len(names1):])
    st1, st2 = ck1["optimizer"]["state"], ck2["optimizer"]["state"]
    assert set(st2) == set(range(len(names1)))      # the new parameters have no state yet
    for i in range(len(names1)):
        assert all(torch.equal(st1[i][k], st2[i][k]) for k in st1[i])
    opt = torch.optim.Adam(new.parameters(), lr=1e-3, eps=1e-5)
    opt.load_state_dict(ck2["optimizer"])           # loads into the trainer's optimizer layout


@pytest.mark.parametrize("cat", CATS)
def test_transplant_equal_on_real_decisions(pair, batches, cat):
    old, new, *_ = pair
    if cat not in batches:
        pytest.skip(f"random play reached no {cat} decision")
    b = batches[cat]
    with torch.no_grad():
        l1, v1, h1 = old(_x(b, old.input_buffers), aux=True)
        l2, v2, h2 = new(_x(b, new.input_buffers), aux=True)
    assert torch.equal(l1, l2), (l1 - l2).abs().max()
    assert torch.equal(v1, v2) and all(torch.equal(h1[k], h2[k]) for k in h1)
    if cat == "rewards_macro":   # the offered cards are in the observation the v2 model reads
        assert (b["reward_choices"][..., 3 + new.spec.cols["hand"]["card_id"]] != 0).any()


# ------------------------------------------------------------------------------------------------ (c) live inputs

# outlet -> decision types where a non-zero outlet must change the logits or the value
LIVE = {"v2_static": ("combat", "rewards_macro", "map"), "v2_rc_cand": ("rewards_macro",),
        "v2_rc_pool": ("rewards_macro",), "v2_route": ("map",), "v2_route_cur": ("map", "combat"),
        "v2_deck_cand": ("shop_remove", "rest_smith"), "v2_event": ("event",), "v2_shop_card": ("shop_remove",)}


@pytest.mark.parametrize("outlet", V2_OUTLETS)
def test_new_inputs_are_live(pair, batches, outlet):
    _, new, *_ = pair
    m = copy.deepcopy(new)
    torch.manual_seed(1)
    with torch.no_grad():
        getattr(m, outlet).weight.normal_(0, 0.5)
    for cat in LIVE[outlet]:
        b = _x(batches[cat], m.input_buffers)
        with torch.no_grad():
            l0, v0 = new(b)
            l1, v1 = m(b)
        assert torch.isfinite(l1[l1 > -1e8]).all() and torch.isfinite(v1).all()
        dl = (l1 - l0).abs().max().item()
        dv = (v1 - v0).abs().max().item()
        assert dl > 0 or dv > 0, (outlet, cat)
    if outlet == "v2_rc_cand":     # only the TakeReward* rows move (other rows of the screen keep their pre-activation)
        b = _x(batches["rewards_macro"], m.input_buffers)
        kinds = m.spec.enum_names["RunActionKind"]
        k = b["cand"][..., m.spec.cols["cand"]["kind"]]
        take = (k == kinds.index("TakeRewardCard")) | (k == kinds.index("TakeRewardAlternative"))
        with torch.no_grad():
            s0, s1 = new.encode(b)[0], m.encode(b)[0]
        assert torch.equal(s0, s1) and take.any()


# ------------------------------------------------------------------------------------------------ (d) checks


def test_compat_and_refusals(pair, lib, tmp_path):
    _, new, ck1, ck2, _, d = pair
    assert check_spec_compat(ck2["spec"], lib, inputs_v2=True)["model_inputs"] == "identical"
    bad = copy.deepcopy(ck2["spec"])
    del bad["shapes"]["map_routes"], bad["cols"]["map_routes"]
    with pytest.raises(SpecMismatch, match="map_routes"):
        check_spec_compat(bad, lib, inputs_v2=True)
    # the v1 check ignores the v2 parts: an old spec without them still passes as version 1
    assert check_spec_compat(bad, lib)["model_inputs"] == "identical"
    bad2 = copy.deepcopy(ck2["spec"])
    bad2["card_static"] = None
    with pytest.raises(SpecMismatch, match="card_static"):
        check_spec_compat(bad2, lib, inputs_v2=True)
    changed = copy.deepcopy(ck2["spec"])
    changed["card_static"][5] = [v + 1 for v in changed["card_static"][5]]
    rec = check_spec_compat(changed, lib, inputs_v2=True)
    assert rec["model_inputs"] == "identical" and any("card_static" in o for o in rec["other_differences"])
    grown = copy.deepcopy(lib.to_json())          # an appended CardType member: v1 widens, v2 refuses
    grown["enums"]["CardType"] += 1
    grown["enum_names"]["CardType"] = grown["enum_names"]["CardType"] + ["NewType"]
    assert check_spec_compat(ck1["spec"], grown)["widened_enums"]
    with pytest.raises(SpecMismatch, match="CardType widened"):
        check_spec_compat(ck2["spec"], grown, inputs_v2=True)
    with pytest.raises(ValueError, match="already has model inputs version 2"):
        transplant_checkpoint(d / "v2.pt", tmp_path / "again.pt", lib, log=_quiet)
    with pytest.raises(ValueError, match="transplant-inputs"):
        plan_run({"out": str(tmp_path / "r"), "inputs_v2": True}, str(d / "v1.pt"), log=_quiet)


# ------------------------------------------------------------------------------------------------ (e) learning


def test_transplanted_run_learns_and_resumes(tmp_path):
    base = tmp_path / "base"
    given = {**RUN, **ARCH, "out": str(base), "max_updates": 2}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    s = train(cfg, log=_quiet, given=given)
    v1 = Path(s["last_checkpoint"])
    v1 = v1 if v1.is_absolute() or v1.exists() else base / v1
    assert v1.exists(), v1
    lib = ModelSpec.from_schema(schema_of(load()))
    tp = tmp_path / "v2" / "checkpoints" / "ckpt-0000002.pt"
    transplant_checkpoint(v1, tp, lib, log=_quiet)
    before = torch.load(tp, map_location="cpu", weights_only=False)["model"]
    v2_teacher = tmp_path / "v2-teacher.pt"         # the run prunes old checkpoints: a copy outside it
    shutil.copy(tp, v2_teacher)
    # resume the transplanted checkpoint in its own run directory, with a v1 teacher (kick) on the v2 student
    run = tmp_path / "v2"
    cfg2, ck2, p2 = plan_run({"out": str(run), "max_updates": 4, "teacher": str(v1), "kick_coef": 1.0,
                              "kick_value_coef": 0.5, "kick_hold_updates": 1, "kick_anneal_updates": 2}, "auto",
                             log=_quiet)
    assert cfg2.inputs_v2 and int(ck2["updates"]) == 2
    train(cfg2, log=_quiet, resume=ck2, resume_path=p2)
    rows = read_jsonl(run / "metrics.jsonl")
    assert [r["update"] for r in rows] == [3, 4]
    assert all(math.isfinite(r["loss"]) and math.isfinite(r["kick_kl"]) for r in rows)
    after = load_checkpoint(run / "checkpoints" / "ckpt-0000004.pt")[2]["model"]
    moved = {n: float((after[f"{n}.weight"] - before[f"{n}.weight"]).abs().max()) for n in V2_OUTLETS}
    print("outlet movement after 2 updates:", moved)
    # every outlet whose input occurs in these short Silent runs moves (shop / event / rest may not be reached; on the
    # v0.113.0 library the 16 steps per env of this run reach the Neow event but no rewards screen, so v2_rc_pool may
    # stay: one of the two must move)
    for n in ("v2_static", "v2_route", "v2_route_cur"):
        assert moved[n] > 0, moved
    assert moved["v2_rc_pool"] > 0 or moved["v2_event"] > 0, moved
    # resume again (plain PPO)
    cfg3, ck3, p3 = plan_run({"out": str(run), "max_updates": 5, "kick_coef": 0.0, "kick_value_coef": 0.0,
                              "teacher": "none"}, "auto", log=_quiet)
    s3 = train(cfg3, log=_quiet, resume=ck3, resume_path=p3)
    assert s3["updates"] == 5
    # a v1 student with a v2 teacher (each reads its own buffers from the shared store)
    run4 = tmp_path / "v1-student"
    given4 = {**RUN, **ARCH, "out": str(run4), "max_updates": 1, "teacher": str(v2_teacher), "kick_coef": 1.0,
              "kick_value_coef": 0.0, "kick_hold_updates": 1}
    cfg4, _, _ = plan_run(given4, None, log=_quiet)
    train(cfg4, log=_quiet, given=given4)
    (row,) = read_jsonl(run4 / "metrics.jsonl")
    assert math.isfinite(row["kick_kl"])
