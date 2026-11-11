"""Teacher-guided start (wave 22, kickstarting): `--teacher CKPT --kick-coef B0 --kick-value-coef BV0
--kick-hold-updates H --kick-anneal-updates N`. A frozen teacher of another architecture runs on every update minibatch
and the loss adds kick_coef x KL(teacher || student) + kick_value_coef x 0.5 (v_S - v_T)^2, annealed to 0 by update.
Gates here:
(a) the schedule: B0 / BV0 for updates <= H, linear to exactly 0 at H + N, 0 afterwards;
(b) ppo_loss: a teacher equal to the student gives kick_kl ~ 0, kick_v = 0 and the no-kick gradient; another teacher
    gives kick_kl > 0 and a plain step on the kick term alone lowers it; the compiled-vs-eager scale takes the kick terms;
(c) masked candidate rows contribute exactly 0 and never nan / inf (also with -inf teacher log-probabilities);
(d) a real stream run: a tiny teacher (2 updates), a student of another architecture with --aux-heads --deck-counts
    for 6 updates over a resume (the schedule continues, the teacher is reloaded), then a resumed session with
    --kick-coef 0 --kick-value-coef 0 --teacher none that loads no teacher and logs no kick keys;
(e) the config / teacher refusals.
CPU only."""

from __future__ import annotations

import copy
import json
import math

import numpy as np
import pytest
import torch
import torch.nn.functional as F

from sts2train import ppo
from sts2train.bench import load_spec, random_obs
from sts2train.features import ModelSpec, SpecMismatch, bind_spec, obs_to_device
from sts2train.model import Policy
from sts2train.ppo import (KICK_STAT_NAMES, STAT_NAMES, MinibatchUpdater, check_compiled, kick_coef_at, kick_on,
                           load_checkpoint, load_teacher, loss_scale, plan_run, ppo_loss, resolve_config, stat_names,
                           teacher_targets, train)
from sts2train.runlog import read_jsonl

MAX_ROWS = 64
CLIP, VF, ENT = 0.2, 0.5, 0.01
STUDENT = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2}
TEACHER = {"d": 48, "s": 96, "depth": 0, "heads": 2, "ff_mult": 2}
KICK = {"teacher": "teacher.pt", "kick_coef": 0.5, "kick_value_coef": 0.2, "kick_hold_updates": 2,
        "kick_anneal_updates": 4}
RUN = {"envs": 8, "threads": 2, "rollout": 8, "minibatch": 32, "epochs": 2, "eval_every": 0, "ckpt_every": 1,
       "ckpt_every_min": 0, "keep_ckpts": 2, "log_every": 100, "max_hours": 0.5, "torch_threads": 1,
       "characters": ("SILENT",), "ascension": 10, "start_mode": "stream", "seed": 3}


def _quiet(m):
    pass


@pytest.fixture(scope="module")
def spec():
    s, dtypes = load_spec()
    bind_spec(s)
    return s, dtypes


@pytest.fixture
def one_thread():
    n = torch.get_num_threads()
    torch.set_num_threads(1)
    yield
    torch.set_num_threads(n)


def _batch(spec, n=48, seed=3, max_cand=40, static=False):
    s, dtypes = spec
    rng = np.random.default_rng(seed)
    x = obs_to_device(random_obs(s, n, rng, dtypes=dtypes, max_cand=max_cand, max_prompt=30), "cpu",
                      max_rows=MAX_ROWS, static=static)
    legal = torch.clamp(x["cand_n"].long(), 1, MAX_ROWS)
    act = torch.from_numpy(np.floor(rng.random(n) * legal.numpy()).astype(np.int64))
    oldlogp = -torch.log(legal.float())
    adv = torch.from_numpy(rng.standard_normal(n).astype(np.float32))
    madv = (adv - adv.mean()) / (adv.std() + 1e-8)
    vret = torch.from_numpy(rng.standard_normal(n).astype(np.float32))
    vold = torch.from_numpy(rng.standard_normal(n).astype(np.float32))
    return x, act, oldlogp, madv, vret, vold


def _grads(model, loss):
    model.zero_grad(set_to_none=True)
    loss.backward()
    return {k: p.grad.clone() for k, p in model.named_parameters() if p.grad is not None}


# ------------------------------------------------------------------------------------------------ (a) schedule
def test_schedule_hold_linear_zero():
    cfg = resolve_config(KICK)
    assert kick_on(cfg)
    got = [kick_coef_at(cfg, u) for u in range(1, 9)]
    assert [g[0] for g in got] == pytest.approx([0.5, 0.5, 0.375, 0.25, 0.125, 0.0, 0.0, 0.0], abs=1e-12)
    assert [g[1] for g in got] == pytest.approx([0.2, 0.2, 0.15, 0.1, 0.05, 0.0, 0.0, 0.0], abs=1e-12)
    assert got[5] == (0.0, 0.0) and kick_coef_at(cfg, 10_000) == (0.0, 0.0), "exactly 0 at H + N and after"
    hold_only = resolve_config({**KICK, "kick_hold_updates": 3, "kick_anneal_updates": 0})
    assert [kick_coef_at(hold_only, u)[0] for u in (1, 3, 4, 50)] == [0.5, 0.5, 0.0, 0.0]
    anneal_only = resolve_config({**KICK, "kick_hold_updates": 0, "kick_anneal_updates": 2})
    assert [kick_coef_at(anneal_only, u)[0] for u in (1, 2, 3)] == pytest.approx([0.25, 0.0, 0.0])
    off = resolve_config({})
    assert not kick_on(off) and off.teacher == "" and kick_coef_at(off, 1) == (0.0, 0.0)
    assert stat_names(cfg)[-3:] == KICK_STAT_NAMES and KICK_STAT_NAMES[0] not in stat_names(off)
    assert stat_names(resolve_config({**KICK, "aux_heads": True}))[-3:] == KICK_STAT_NAMES


def test_off_variants_and_resume_turn_off():
    for g in ({"teacher": "t.pt"}, {"teacher": "none", "kick_coef": 0.0}, {"teacher": "off"}):
        cfg = resolve_config(g)
        assert not kick_on(cfg)
    assert resolve_config({"teacher": "none"}).teacher == ""
    base = ppo.config_dict(resolve_config(KICK))
    on = resolve_config({}, base)                       # a resume inherits the kick
    assert kick_on(on) and on.teacher == "teacher.pt" and on.kick_anneal_updates == 4
    off = resolve_config({"kick_coef": 0.0, "kick_value_coef": 0.0, "teacher": "none"}, base)
    assert not kick_on(off) and off.teacher == "" and stat_names(off) == STAT_NAMES


# ------------------------------------------------------------------------------------------------ (e) refusals
@pytest.mark.parametrize("given, msg", [
    ({"kick_coef": 0.5, "kick_hold_updates": 3}, "needs --teacher"),
    ({"kick_value_coef": 0.5, "kick_anneal_updates": 3, "teacher": "none"}, "needs --teacher"),
    ({**KICK, "kick_hold_updates": 0, "kick_anneal_updates": 0}, "--kick-hold-updates H and / or"),
    ({**KICK, "kick_coef": -0.1}, "finite number >= 0"),
    ({**KICK, "kick_value_coef": math.inf}, "finite number >= 0"),
    ({**KICK, "kick_hold_updates": -1}, ">= 0"),
    ({**KICK, "kick_anneal_updates": -2}, ">= 0"),
    ({**KICK, "overlap": "double"}, "--overlap double"),
    ({**KICK, "dual_clip": 3.0}, "--dual-clip"),
    ({**KICK, "explore_kinds": "ChooseRestOption", "explore_eps": 0.1, "explore_logp": "policy",
      "explore_push": 1.0}, "--explore-push"),
])
def test_config_errors(given, msg):
    with pytest.raises(ValueError, match=msg):
        resolve_config(given)


def test_cli_flags_parse():
    import argparse

    from sts2train.cli import _train_parser

    ap = argparse.ArgumentParser()
    _train_parser(ap.add_subparsers(dest="cmd"))
    d = vars(ap.parse_args(["train", "--teacher", "x.pt", "--kick-coef", "0.5", "--kick-value-coef", "0.25",
                            "--kick-hold-updates", "100", "--kick-anneal-updates", "400"]))
    assert (d["teacher"], d["kick_coef"], d["kick_value_coef"], d["kick_hold_updates"], d["kick_anneal_updates"]) \
        == ("x.pt", 0.5, 0.25, 100, 400)
    assert "teacher" not in vars(ap.parse_args(["train"])), "unset flags stay out of `given` (resume inheritance)"


# ------------------------------------------------------------------------------------------------ (b) the loss
def test_self_teacher_is_a_no_op(spec, one_thread):
    """Teacher targets = the student's own detached log-probabilities and values: kick_kl ~ 0, kick_v = 0, and loss /
    gradient equal the no-kick ones (the forward KL's gradient -sum p_T grad log p_S = -grad sum p_S = 0)."""
    torch.manual_seed(0)
    m = Policy(spec[0], **STUDENT)
    args = _batch(spec)
    with torch.no_grad():
        lg, v = m(args[0])
    t = (F.log_softmax(lg.float(), -1), v.float())
    l0, s0 = ppo_loss(m, *args, clip=CLIP, vf_coef=VF, ent_coef=ENT)
    g0 = _grads(m, l0)
    l1, s1 = ppo_loss(m, *args, clip=CLIP, vf_coef=VF, ent_coef=ENT, kick=t, kick_coef=0.7, kick_value_coef=0.3)
    g1 = _grads(m, l1)
    assert len(s1) == len(s0) + 3 and torch.equal(s1[:5], s0[:5])
    kkl, kv, agree = s1[-3:].tolist()
    assert abs(kkl) < 1e-5 and kv == 0.0 and agree == 1.0
    assert torch.allclose(l1, l0, atol=1e-5)
    assert sorted(g1) == sorted(g0)
    for k in g0:
        assert torch.allclose(g1[k], g0[k], rtol=1e-4, atol=1e-6), k


def test_other_teacher_kl_positive_and_descends(spec, one_thread):
    """A teacher of another architecture: kick_kl > 0, kick_v > 0; with every other term off (advantages 0, vf / ent
    coefficients 0) the loss is exactly kick_kl and one plain gradient step on it lowers it."""
    torch.manual_seed(1)
    student = Policy(spec[0], **STUDENT)
    torch.manual_seed(2)
    teacher = Policy(spec[0], **TEACHER).eval()
    with torch.no_grad():                   # a sharper teacher than a fresh init
        for p in teacher.parameters():
            p.mul_(2.0)
    x, act, oldlogp, madv, vret, vold = _batch(spec, seed=5)
    t = teacher_targets(teacher, x, False)
    assert t[0].dtype == torch.float32 and t[0].shape == (len(act), x["cand"].shape[1]) and not t[0].requires_grad
    zero = torch.zeros_like(madv)
    kw = dict(clip=CLIP, vf_coef=0.0, ent_coef=0.0, kick=t, kick_coef=1.0, kick_value_coef=0.0)
    loss, st = ppo_loss(student, x, act, oldlogp, zero, vret, vold, **kw)
    assert st[-3] > 1e-3 and st[-2] > 0 and torch.allclose(loss, st[-3])
    _grads(student, loss)
    with torch.no_grad():
        for p in student.parameters():
            if p.grad is not None:
                p.sub_(0.01 * p.grad)
    loss2, st2 = ppo_loss(student, x, act, oldlogp, zero, vret, vold, **kw)
    assert st2[-3] < st[-3], (float(st[-3]), float(st2[-3]))


def test_updater_variants_and_gate_scale(spec, one_thread):
    """MinibatchUpdater with kick (with and without --aux-heads): the extra tensors follow the aux targets, the kick
    statistics come last (after grad_norm and the aux statistics) and set_kick_coef changes the coefficients in place;
    check_compiled's scale (eager twice here) includes the kick terms."""
    s, _ = spec
    x, act, oldlogp, madv, vret, vold = _batch(spec, n=32, seed=7)
    torch.manual_seed(2)
    teacher = Policy(s, **TEACHER).eval()
    t = teacher_targets(teacher, x, False)
    n = len(act)
    aux = (torch.zeros(n), torch.ones(n), torch.zeros(n), torch.zeros(n))
    for aux_on in (False, True):
        cfg = resolve_config({**STUDENT, **KICK, "aux_heads": aux_on, "deck_counts": True})
        torch.manual_seed(0)
        m = Policy(s, **ppo.model_arch(cfg))
        up = MinibatchUpdater(m, torch.optim.Adam(m.parameters()), cfg, False, "cpu")
        assert up.kick and up.kick_coefs == (0.5, 0.2) and up.split
        args = (x, act, oldlogp, madv, vret, vold, *(aux if aux_on else ()), *t)
        chk = check_compiled(up, args, amp=False)
        assert chk["ok"]
        _, st_e = up.loss(*args, compiled=False)
        base = loss_scale(loss=chk["loss_eager"], policy_loss=float(st_e[2]), value_loss=float(st_e[1]),
                          entropy=float(st_e[0]), adv_abs_mean=float(madv.abs().mean()), vf_coef=VF, ent_coef=ENT)
        assert chk["scale_terms"] == pytest.approx(base["scale_terms"] + 0.5 * float(st_e[-3]) + 0.2 * float(st_e[-2]))
        up.set_kick_coef(0.0, 0.0)
        l0, _ = up.loss(*args, compiled=False)
        ref, _ = ppo_loss(m, x, act, oldlogp, madv, vret, vold, clip=CLIP, vf_coef=VF, ent_coef=ENT,
                          aux=aux if aux_on else None, aux_coef=cfg.aux_coef)
        assert torch.equal(l0, ref), "coefficients 0: the kick adds exactly 0"
        up.set_kick_coef(0.5, 0.2)
        out = up(*args)
        names = stat_names(cfg)
        assert len(out) == len(names) and names[-3:] == KICK_STAT_NAMES
        assert torch.isfinite(out).all() and 0.0 <= float(out[-1]) <= 1.0
    off = MinibatchUpdater(m, torch.optim.Adam(m.parameters()), resolve_config(STUDENT), False, "cpu")
    assert not off.kick and off.kick_t is None
    with pytest.raises(RuntimeError):
        off.set_kick_coef(0.1, 0.1)
    # loss_scale without kick arguments: the pre-wave-22 scale
    a = loss_scale(loss=0.1, policy_loss=0.2, value_loss=0.3, entropy=0.4, adv_abs_mean=0.8, vf_coef=VF, ent_coef=ENT)
    b = loss_scale(loss=0.1, policy_loss=0.2, value_loss=0.3, entropy=0.4, adv_abs_mean=0.8, vf_coef=VF, ent_coef=ENT,
                   kick_kl=5.0, kick_v=5.0, kick_coef=0.0, kick_value_coef=0.0)
    assert a == b


# ------------------------------------------------------------------------------------------------ (c) masked rows
def test_masked_rows_contribute_zero(spec, one_thread):
    """Batches with few legal rows (cand_n <= 5 of 64): kick_kl is finite and equals the KL over the legal rows only;
    teacher log-probabilities of -inf on the masked rows give the same value; the gradient is finite."""
    torch.manual_seed(1)
    student = Policy(spec[0], **STUDENT)
    torch.manual_seed(2)
    teacher = Policy(spec[0], **TEACHER).eval()
    x, act, oldlogp, madv, vret, vold = _batch(spec, n=24, seed=11, max_cand=5, static=True)   # 64 rows wide
    t_logp, t_v = teacher_targets(teacher, x, False)
    live = torch.arange(t_logp.shape[1]).view(1, -1) < x["cand_n"].view(-1, 1)
    assert (~live).sum() > 10 * len(act) and torch.equal(t_logp.exp()[~live], torch.zeros(int((~live).sum())))
    kw = dict(clip=CLIP, vf_coef=VF, ent_coef=ENT, kick_coef=1.0, kick_value_coef=0.5)
    loss, st = ppo_loss(student, x, act, oldlogp, madv, vret, vold, kick=(t_logp, t_v), **kw)
    with torch.no_grad():
        s_logp = F.log_softmax(student(x)[0], -1)
        want = torch.where(live, t_logp.exp() * (t_logp - s_logp), torch.zeros_like(t_logp)).sum(-1).mean()
    assert torch.isfinite(st).all() and float(st[-3]) == pytest.approx(float(want), rel=1e-5, abs=1e-7)
    g = _grads(student, loss)
    assert all(torch.isfinite(v_).all() for v_ in g.values())
    t_inf = torch.where(live, t_logp, torch.full_like(t_logp, -math.inf))
    loss_i, st_i = ppo_loss(student, x, act, oldlogp, madv, vret, vold, kick=(t_inf, t_v), **kw)
    assert torch.isfinite(st_i).all() and float(st_i[-3]) == pytest.approx(float(st[-3]), rel=1e-6, abs=1e-8)
    g_i = _grads(student, loss_i)
    assert all(torch.isfinite(v_).all() for v_ in g_i.values())


# ------------------------------------------------------------------------------------------------ (d) real runs
@pytest.fixture(scope="module")
def teacher_ckpt(tmp_path_factory):
    run = tmp_path_factory.mktemp("teacher") / "run"
    given = {**RUN, **TEACHER, "out": str(run), "max_updates": 2}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    s = train(cfg, log=_quiet, given=given)
    assert s["updates"] == 2
    return s["last_checkpoint"]


def test_teacher_refusals(teacher_ckpt, tmp_path):
    from sts2vec import load, schema_of

    lib = ModelSpec.from_schema(schema_of(load()))
    t, rec = load_teacher(teacher_ckpt, lib, resolve_config({}))
    assert not t.training and not any(p.requires_grad for p in t.parameters())
    assert rec["arch"] == {**TEACHER} and rec["max_rows"] == 64 and rec["macros"] == ""
    assert rec["weights_hash"] == rec["checkpoint_weights_hash"]
    with pytest.raises(SpecMismatch, match="max_rows 64"):
        load_teacher(teacher_ckpt, lib, resolve_config({"max_rows": 32}))
    with pytest.raises(SpecMismatch, match="macros off.*rest,shop"):
        load_teacher(teacher_ckpt, lib, resolve_config({"macros": "rest,shop"}))
    with pytest.raises(SpecMismatch, match="no such checkpoint"):
        load_teacher(str(tmp_path / "missing.pt"), lib, resolve_config({}))
    # a teacher whose model inputs the library cannot take (an embedded enum shrunk): check_spec_compat refuses
    ck = torch.load(teacher_ckpt, map_location="cpu", weights_only=False)
    sp = copy.deepcopy(ck["spec"])
    cols = sp["cols"]["hand"]
    a, b = sorted(cols)[:2]
    cols[a], cols[b] = cols[b], cols[a]             # permuted hand columns: a model-input difference
    ck["spec"] = sp
    bad = tmp_path / "bad.pt"
    torch.save(ck, bad)
    with pytest.raises(SpecMismatch, match=r"(?s)--teacher .*buffer hand: columns"):
        load_teacher(str(bad), lib, resolve_config({}))


def test_kick_run_resume_and_turn_off(teacher_ckpt, tmp_path, monkeypatch):
    run = tmp_path / "student"
    # a strong pull (20) so the distillation dominates the tiny PPO steps and kick_kl falls within 6 updates
    kick = {"teacher": teacher_ckpt, "kick_coef": 20.0, "kick_value_coef": 1.0, "kick_hold_updates": 2,
            "kick_anneal_updates": 4, "lr": 3e-3}
    given = {**RUN, **STUDENT, **kick, "aux_heads": True, "deck_counts": True, "out": str(run), "max_updates": 3}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    logs: list[str] = []
    train(cfg, log=logs.append, given=given)
    assert any("teacher-guided start" in m_ for m_ in logs)
    cfg2, ck2, p2 = plan_run({"out": str(run), "max_updates": 6}, "auto", log=_quiet)
    assert kick_on(cfg2) and cfg2.teacher == teacher_ckpt and int(ck2["updates"]) == 3
    assert not any(k.startswith("teacher") for k in ck2["model"]) and "teacher" not in ck2
    train(cfg2, log=_quiet, resume=ck2, resume_path=p2)
    rows = read_jsonl(run / "metrics.jsonl")
    assert [r["update"] for r in rows] == [1, 2, 3, 4, 5, 6]
    assert [r["kick_coef"] for r in rows] == pytest.approx([20.0, 20.0, 15.0, 10.0, 5.0, 0.0])
    assert [r["kick_value_coef"] for r in rows] == pytest.approx([1.0, 1.0, 0.75, 0.5, 0.25, 0.0])
    kl = [r["kick_kl"] for r in rows]
    assert all(math.isfinite(v_) and v_ >= 0 for v_ in kl) and kl[-1] < kl[0], kl
    assert all(0.0 <= r["kick_agree"] <= 1.0 and math.isfinite(r["kick_v"]) for r in rows)
    assert all("aux_win_loss" in r for r in rows)
    print("kick_kl trajectory:", [round(v_, 5) for v_ in kl], "agree:", [round(r["kick_agree"], 3) for r in rows])
    conf = json.loads((run / "config.json").read_text())
    s1, s2 = conf["sessions"][0], conf["sessions"][1]
    th = load_checkpoint(teacher_ckpt)[2]["weights_hash"]
    assert s1["teacher"]["weights_hash"] == s2["teacher"]["weights_hash"] == th
    assert s2["teacher"]["path"] == teacher_ckpt

    def no_teacher(*a, **k):
        raise AssertionError("the turned-off session must not load a teacher")

    monkeypatch.setattr(ppo, "load_teacher", no_teacher)
    cfg3, ck3, p3 = plan_run({"out": str(run), "max_updates": 7, "kick_coef": 0.0, "kick_value_coef": 0.0,
                              "teacher": "none"}, "auto", log=_quiet)
    assert not kick_on(cfg3) and cfg3.teacher == ""
    s = train(cfg3, log=_quiet, resume=ck3, resume_path=p3)
    assert s["updates"] == 7 and "teacher" not in s
    last = read_jsonl(run / "metrics.jsonl")[-1]
    assert last["update"] == 7 and not any(k.startswith("kick_") for k in last)
    conf = json.loads((run / "config.json").read_text())
    assert "teacher" not in conf["sessions"][2] and conf["config"]["teacher"] == ""


def test_kick_off_rows_and_config_unchanged(tmp_path):
    """Without the flags: no kick keys in the metrics rows / session record, the five config fields at their off
    defaults."""
    run = tmp_path / "run"
    given = {**RUN, **STUDENT, "out": str(run), "max_updates": 1}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    train(cfg, log=_quiet, given=given)
    (row,) = read_jsonl(run / "metrics.jsonl")
    assert not any(k.startswith("kick_") for k in row)
    conf = json.loads((run / "config.json").read_text())
    assert "teacher" not in conf["sessions"][0]
    assert {k: conf["config"][k] for k in ("teacher", "kick_coef", "kick_value_coef", "kick_hold_updates",
                                           "kick_anneal_updates")} == {"teacher": "", "kick_coef": 0.0,
                                                                       "kick_value_coef": 0.0,
                                                                       "kick_hold_updates": 0,
                                                                       "kick_anneal_updates": 0}
