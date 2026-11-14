"""Training monitor (sts2train.monitor / diagnostics / alerts / wandb_sink; docs/training-monitoring-2026-11-14.md).

Gates:
(a) read-only: a run with no monitor, with every group off and with every group on (v2 inputs model, a reference
    checkpoint, the kick teacher, plasticity, every-update probes) produce bit-identical weights and identical PPO
    statistics; the diagnostics fields are present when on and absent when off;
(b) the decision-type mapping on hand-made columns, the stratified sampler, the per-type aggregation;
(c) group D's grad probe and update ratios on a toy model; group E's ablation restores the exact weights;
(d) the alert rules (thresholds, streaks, cooldown, the type floor, the paired eval regression, --alert-cmd, the stop
    on NaN only when asked);
(e) the W&B sink against a fake module: keys / sections, the id file, tables, alerts, no key read; a missing package
    is one log line.
CPU only."""

from __future__ import annotations

import json
import math
import sys
import types as pytypes
from pathlib import Path

import numpy as np
import pytest
import torch

from sts2train import diagnostics as D
from sts2train.alerts import AlertEngine, CmdNotifier, load_rules, paired, t_quantile
from sts2train.monitor import GROUPS, MonitorConfig
from sts2train.ppo import plan_run, train
from sts2train.runlog import read_jsonl
from sts2train.wandb_sink import WandbSink, flat_scalars, wandb_key

ARCH = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2, "aux_heads": True, "deck_counts": True,
        "inputs_v2": True}
RUN = {"envs": 8, "threads": 2, "rollout": 16, "minibatch": 32, "epochs": 2, "eval_every": 0, "ckpt_every": 1,
       "ckpt_every_min": 0, "keep_ckpts": 3, "log_every": 100, "max_hours": 0.5, "torch_threads": 1,
       "characters": ("SILENT",), "ascension": 10, "start_mode": "stream", "seed": 5, "macros": "rest,shop,prompt"}
VOLATILE = ("time", "wall_s", "session_s", "env_steps_per_s", "env_steps_per_s_session", "t_", "gpu_mem")


def _quiet(m):
    pass


def _run(out: Path, monitor, updates=3, extra=None):
    given = {**RUN, **ARCH, "out": str(out), "max_updates": updates, **(extra or {})}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    s = train(cfg, log=_quiet, given=given, monitor=monitor)
    return s, read_jsonl(out / "metrics.jsonl")


def _stable(row: dict) -> dict:
    return {k: v for k, v in row.items() if not k.startswith(VOLATILE) and not k.startswith(
        ("by_type.", "adv.", "ret.", "probe.", "ref.", "upd.", "inputs.", "plast.", "sys.", "diag_"))}


@pytest.fixture(scope="module")
def ref_ckpt(tmp_path_factory):
    d = tmp_path_factory.mktemp("ref")
    s, _ = _run(d / "r", None, updates=1, extra={"seed": 11})
    p = Path(s["last_checkpoint"])
    return p if p.is_absolute() else d / "r" / p


def test_read_only_bit_identical(tmp_path, ref_ckpt):
    s0, m0 = _run(tmp_path / "none", None)
    s1, m1 = _run(tmp_path / "off", MonitorConfig.all_off())
    on = MonitorConfig(by_type=True, adv=True, ref=True, update=True, inputs=True, plasticity=True, sys=True,
                       alerts=True, wandb=False, probe_every=1, diag_every=1, ref_every=1, probe_states=256,
                       ref_states=256, ablate_states=64, plast_states=64, ref_checkpoint=str(ref_ckpt),
                       alert_cmd=f"{sys.executable} -c \"import sys; open(r'{tmp_path / 'cmd.txt'}', 'a')"
                                 f".write(sys.stdin.read())\"",
                       alert_rules='[{"name": "approx_kl_high", "threshold": -1, "for": 1}]')
    s2, m2 = _run(tmp_path / "on", on)
    assert s0["weights_hash"] == s1["weights_hash"] == s2["weights_hash"]
    assert [_stable(r) for r in m0] == [_stable(r) for r in m1] == [_stable(r) for r in m2]
    assert not any(k.startswith(("by_type.", "upd.", "sys.")) for k in m1[0])
    r = m2[-1]
    for k in ("by_type.combat.share", "by_type.combat_play.entropy", "probe.approx_kl", "adv.p95", "ret.std",
              "upd.ratio", "upd.policy.grad_norm", "upd.trunk.ratio", "ref.kl", "ref.agree",
              "inputs.v2_static.w_norm", "inputs.v2_route.ablate_kl", "inputs.v2_route.out_ratio",
              "plast.dormant_frac", "plast.srank", "sys.load1", "t_diag_s"):
        assert k in r and r[k] is not None, k
    assert "diag_error" not in r, r.get("diag_error")
    assert abs(sum(v for k, v in r.items() if k.startswith("by_type.") and k.endswith(".share")
                   and not k.startswith("by_type.combat.")) - 1.0) < 1e-9
    al = read_jsonl(tmp_path / "on" / "alerts.jsonl")
    assert al and al[0]["rule"] == "approx_kl_high"          # threshold -1 fires at once, then the cooldown holds
    assert len([a for a in al if a["rule"] == "approx_kl_high"]) == 1
    assert (tmp_path / "on" / "monitor.json").exists() and (tmp_path / "on" / "diag_probe.pt").exists()


def test_kick_teacher_is_default_reference(tmp_path, ref_ckpt):
    kick = {"teacher": str(ref_ckpt), "kick_coef": 1.0, "kick_value_coef": 0.5, "kick_hold_updates": 1,
            "kick_anneal_updates": 1}
    s0, m0 = _run(tmp_path / "a", None, updates=3, extra=kick)
    s1, m1 = _run(tmp_path / "b", MonitorConfig(ref_every=1, probe_states=128, ref_states=128), updates=3, extra=kick)
    assert s0["weights_hash"] == s1["weights_hash"]
    assert [_stable(r) for r in m0] == [_stable(r) for r in m1]
    assert all("ref.kl" in r for r in m1)
    assert m1[-1]["kick_coef"] == 0.0 and math.isfinite(m1[-1]["ref.kl"])    # keeps running after the kick ends
    assert json.loads((tmp_path / "b" / "monitor.json").read_text())["reference"]["source"].startswith("kick")


# ------------------------------------------------------------------------------------------------ (b) types


class _Spec:
    cols = {"global_i": {"decision_kind": 0, "is_combat": 1, "prompt_kind": 2}, "cand": {"kind": 0}}
    enum_names = {"RunPhase": ["Map", "Combat", "Rewards", "CardReward", "Shop", "RestSite", "Treasure", "Event",
                               "Prompt", "Victory", "Defeat"],
                  "RunActionKind": ["PlayCard", "EndTurn", "UsePotion", "DiscardPotion", "Travel", "ClaimReward",
                                    "ProceedRewards", "PickRewardCard", "RewardAlternative", "BuyEntry", "LeaveShop",
                                    "ChooseRestOption", "LeaveRestSite", "OpenChest", "TakeTreasureRelic",
                                    "SkipTreasureRelic", "ChooseEventOption", "LeaveEvent", "PromptSelect",
                                    "PromptConfirm", "PromptCancel", "TakeRewardCard", "TakeRewardAlternative"],
                  "ChoicePromptKind": ["HandSelect", "HandUpgrade", "PileSelect", "ChooseCard", "SimpleGrid",
                                       "DeckUpgrade", "DeckTransform", "DeckEnchant", "DeckRemove", "DeckGeneric",
                                       "RewardsGrid", "Bundle", "CardReward"]}


def test_decision_types():
    t = D.DecisionTyper(_Spec)
    rows = [  # dk, is_combat, prompt_kind, chosen_kind, has_pick -> type
        (1, 1, 0, 0, 0, "combat_play"), (1, 1, 0, 1, 0, "combat_end"), (1, 1, 0, 2, 0, "combat_potion"),
        (1, 1, 0, 3, 0, "combat_potion"), (8, 1, 0, 18, 0, "combat_prompt"), (8, 0, 12, 18, 0, "card_reward"),
        (8, 0, 8, 18, 0, "prompt"), (3, 0, 0, 7, 0, "card_reward"), (2, 0, 0, 5, 1, "card_reward"),
        (2, 0, 0, 5, 0, "reward_other"), (6, 0, 0, 13, 0, "reward_other"), (0, 0, 0, 4, 0, "map"),
        (5, 0, 0, 11, 0, "rest"), (4, 0, 0, 9, 0, "shop"), (7, 0, 0, 16, 0, "event"), (9, 0, 0, 0, 0, "other"),
        (1, 1, 0, 4, 0, "other")]
    a = np.array([r[:5] for r in rows])
    got = t.classify(*a.T)
    assert [D.PART_TYPES[i] for i in got] == [r[5] for r in rows]
    m = D.type_masks(got)
    assert m["combat"].sum() == 4


def test_stratified_and_weighting():
    rng = np.random.default_rng(0)
    types = np.array([0] * 900 + [4] * 30 + [6] * 70, dtype=np.int8)
    idx = np.arange(1000) * 3
    s = D.stratified_sample(types, idx, 120, rng)
    got = {i: int((types[np.searchsorted(idx, s)] == i).sum()) for i in (0, 4, 6)}
    assert got == {0: 45, 4: 30, 6: 45} and len(s) == 120 and np.all(np.diff(s) > 0)
    st = types[np.searchsorted(idx, s)]
    vals = {"x": np.where(st == 0, 1.0, np.where(st == 4, 10.0, 100.0))}
    shares = {"combat_play": 0.9, "card_reward": 0.03, "map": 0.07}
    out = D.per_type_means(st, vals, shares, "", "probe")
    assert out["by_type.card_reward.x"] == 10.0 and out["by_type.combat.x"] == 1.0
    assert abs(out["probe.x"] - (0.9 * 1 + 0.03 * 10 + 0.07 * 100)) < 1e-9


def test_basic_and_dist_stats():
    types = np.array([0, 0, 4, 6], dtype=np.int8)
    adv = np.array([1.0, -3.0, 2.0, 0.5])
    out = D.by_type_basic(types, adv, adv + 1, adv + 1, np.array([3, 5, 4, 2]), np.log(np.array([.5, .5, .25, 1.])))
    assert out["by_type.combat_play.adv_abs_mean"] == 2.0 and out["by_type.combat_play.share"] == 0.5
    assert out["by_type.card_reward.cand_n"] == 4 and abs(out["by_type.card_reward.p_old"] - 0.25) < 1e-6
    assert out["by_type.combat_play.ev"] == 1.0
    d = D.dist_stats("adv", adv)
    assert d["adv.min"] == -3.0 and d["adv.max"] == 2.0


# ------------------------------------------------------------------------------------------------ (c) D / E


class _Toy(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.card_emb = torch.nn.Embedding(4, 3)
        self.state_mlp = torch.nn.Sequential(torch.nn.Linear(3, 4), torch.nn.ReLU())
        self.value_head = torch.nn.Linear(4, 1)
        self.c_l2 = torch.nn.Linear(4, 2)
        self.v2_new = torch.nn.Linear(3, 4, bias=False)
        torch.nn.init.zeros_(self.v2_new.weight)

    def forward(self, x):
        h = self.state_mlp(self.card_emb(x)) + self.v2_new(self.card_emb(x))
        return self.c_l2(h), self.value_head(h).squeeze(-1)


def test_update_size_and_ablation():
    torch.manual_seed(0)
    m = _Toy()
    assert D.find_outlets(m) == ["v2_new"]
    us = D.UpdateSize(m, {"v2_new"})
    assert set(us.group_names) == {"encoders", "trunk", "value", "policy", "in.v2_new"}
    opt = torch.optim.SGD(m.parameters(), lr=0.1)
    us.snapshot()
    before = {n: p.detach().clone() for n, p in m.named_parameters()}
    x = torch.tensor([1, 2, 3])
    logits, v = m(x)
    (logits.sum() + v.sum()).backward()
    us.grad_probe(m)
    g_pol = math.sqrt(sum(float(p.grad.pow(2).sum()) for n, p in m.named_parameters() if n.startswith("c_l2")))
    opt.step()
    st = us.stats()
    assert abs(st["upd.policy.grad_norm"] - g_pol) < 1e-5
    d = math.sqrt(sum(float((p.detach() - before[n]).pow(2).sum()) for n, p in m.named_parameters()))
    w = math.sqrt(sum(float(b.pow(2).sum()) for b in before.values()))
    assert abs(st["upd.ratio"] - d / w) < 1e-6
    assert st["upd.in.v2_new.ratio"] is None and st["upd.in.v2_new.delta_norm"] > 0
    w0 = m.v2_new.weight.detach().clone()
    with D.ablated(m, "v2_new"):
        assert float(m.v2_new.weight.detach().abs().sum()) == 0
    assert torch.equal(m.v2_new.weight, w0)


def test_effect_outlets_in_group_e():
    """Group E lists the effect-descriptor outlets next to the v2 ones; w_norm, out_ratio and the ablation work on them
    (the ablation is undone exactly, and the residual cache of the effect path follows it)."""
    import copy as _copy

    from sts2vec import load, schema_of

    from sts2train import effects as E
    from sts2train.bench import random_obs
    from sts2train.features import ModelSpec, bind_spec, obs_to_torch
    from sts2train.model import EFFECT_OUTLETS, V2_OUTLETS, Policy

    lib = ModelSpec.from_schema(schema_of(load()))
    bind_spec(lib)
    spec = ModelSpec.from_json(_copy.deepcopy(lib.to_json()))
    tables = E.load_tables()
    spec.effects = E.spec_record(tables, {k: spec.vocab[k] for k in E.EFFECT_KINDS})
    torch.manual_seed(0)
    m = Policy(spec, **ARCH, inputs_effects=True).eval()
    outs = D.find_outlets(m)
    assert outs[:len(V2_OUTLETS)] == list(V2_OUTLETS) and outs[len(V2_OUTLETS):] == list(EFFECT_OUTLETS)
    us = D.UpdateSize(m, set(outs))
    assert {f"in.{o}" for o in EFFECT_OUTLETS} | {"in.eff_inner", "in.v2_inner"} <= set(us.group_names)
    norms = D.outlet_weight_norms(m, outs)
    assert all(norms[f"inputs.{o}.w_norm"] == 0.0 for o in EFFECT_OUTLETS)
    r0 = D.effect_outlet_ratios(m)
    assert set(r0) == {f"inputs.{o}.{f}" for o in EFFECT_OUTLETS for f in ("out_ratio", "active_frac")}
    assert all(r0[f"inputs.{o}.out_ratio"] == 0.0 for o in EFFECT_OUTLETS)
    assert 0 < r0["inputs.eff_out_cards.active_frac"] <= 1
    with torch.no_grad():
        for o in EFFECT_OUTLETS:
            getattr(m, o).weight.normal_(0, 0.3)
    r1 = D.effect_outlet_ratios(m)
    assert all(r1[f"inputs.{o}.out_ratio"] > 0 for o in EFFECT_OUTLETS)
    # the probe's forward hooks skip the id-table outlets (their rows are ids, not samples)
    probe = D.OutletProbe(m, outs)
    assert not any(o.startswith("eff_out") for o in probe.outlets)
    probe.close()
    bufs = m.input_buffers
    x = obs_to_torch(random_obs(spec, 6, np.random.default_rng(0), max_cand=16, max_prompt=16, buffers=bufs), "cpu",
                     buffers=bufs)
    with torch.no_grad():
        base_l, base_v = m(x)
        for o in EFFECT_OUTLETS:
            w0 = getattr(m, o).weight.detach().clone()
            with D.ablated(m, o):
                assert D.effect_outlet_ratios(m)[f"inputs.{o}.out_ratio"] == 0.0
                al, av = m(x)
                m.eff_cache_enabled = False
                al2, av2 = m(x)
                m.eff_cache_enabled = True
                assert torch.equal(al, al2) and torch.equal(av, av2), o     # the cache followed the ablation
            assert torch.equal(getattr(m, o).weight, w0), o
            l2, v2 = m(x)
            assert torch.equal(l2, base_l) and torch.equal(v2, base_v), o
        ab_l, _ = None, None
        with D.ablated(m, "eff_out_cards"):
            ab_l, _ = m(x)
        assert not torch.equal(ab_l, base_l)                                # the cards outlet is live


def test_effect_outlets_in_a_monitored_run(tmp_path):
    on = MonitorConfig(by_type=True, adv=False, ref=False, update=True, inputs=True, plasticity=False, sys=False,
                       alerts=False, wandb=False, probe_every=1, diag_every=1, ablate_states=32)
    s, rows = _run(tmp_path / "eff", on, updates=2, extra={"inputs_effects": True})
    r = rows[-1]
    assert "diag_error" not in r, r.get("diag_error")
    for o in ("eff_out_cards", "eff_out_relics", "eff_out_powers", "eff_out_item_potions"):
        for f in ("w_norm", "ablate_kl", "ablate_dv", "out_ratio", "active_frac"):
            assert f"inputs.{o}.{f}" in r and r[f"inputs.{o}.{f}"] is not None, (o, f)
    assert "inputs.v2_route.ablate_kl" in r
    assert r["upd.in.eff_inner.delta_norm"] is not None and r["upd.in.eff_out_cards.delta_norm"] > 0


# ------------------------------------------------------------------------------------------------ (d) alerts


class _Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_alert_rules(tmp_path):
    rules, cd = load_rules('{"cooldown_s": 100, "rules": [{"name": "approx_kl_high", "threshold": 0.1, "for": 2},'
                           ' {"name": "disk_low", "enabled": false}]}')
    assert cd == 100 and "disk_low" not in [r["name"] for r in rules]
    with pytest.raises(ValueError):
        load_rules('[{"name": "x", "type": "nope"}]')
    clk = _Clock()
    got = []
    eng = AlertEngine(tmp_path, rules, cooldown_s=cd, notifiers=[got.append], log=_quiet, clock=clk)
    eng.on_metrics({"update": 1, "approx_kl": 0.2})
    assert not got
    eng.on_metrics({"update": 2, "approx_kl": 0.2})
    assert [a["rule"] for a in got] == ["approx_kl_high"]
    eng.on_metrics({"update": 3, "approx_kl": 0.2})      # cooldown
    clk.t = 200
    eng.on_metrics({"update": 4, "approx_kl": 0.2})
    assert len(got) == 2
    for u in range(5):      # entropy floor: only measurements with enough probe states count
        eng.on_metrics({"update": 10 + u, "by_type.card_reward.entropy": 0.001, "by_type.card_reward.probe_n": 64,
                        "by_type.map.entropy": 0.001, "by_type.map.probe_n": 4})
    assert [a["key"] for a in got if a["rule"] == "entropy_floor"] == ["card_reward"]
    for u in range(25):     # sps drop vs the session median
        eng.on_metrics({"update": 20 + u, "env_steps_per_s": 1000.0 if u < 20 else 100.0})
    assert any(a["rule"] == "sps_drop" for a in got)
    eng.on_metrics({"update": 50, "ref.kl": 2.0, "kick_coef": 0.5})
    eng.on_metrics({"update": 51, "ref.kl": 2.0, "kick_coef": 0.5})
    eng.on_metrics({"update": 52, "ref.kl": 2.0, "kick_coef": 0.5})
    assert not any(a["rule"] == "ref_kl_high" for a in got)
    for u in range(3):
        eng.on_metrics({"update": 53 + u, "ref.kl": 2.0, "kick_coef": 0.0})
    assert any(a["rule"] == "ref_kl_high" for a in got)
    eng.on_metrics({"update": 60, "loss": float("nan")})             # reported, no stop without the flag
    assert got[-1]["rule"] == "loss_not_finite"
    (tmp_path / "s").mkdir()
    stopper = AlertEngine(tmp_path / "s", rules, log=_quiet, stop_on_nan=True)
    with pytest.raises(FloatingPointError):
        stopper.on_metrics({"update": 1, "grad_norm": float("inf")})
    assert len(read_jsonl(tmp_path / "alerts.jsonl")) == len(got)


def _eval_dir(root: Path, name: str, progress: dict) -> Path:
    d = root / name / "games"
    d.mkdir(parents=True)
    for k, v in progress.items():
        (d / f"{k}.summary.json").write_text(json.dumps({"key": k, "seed": k, "progress": v}))
    return root / name


def test_eval_regression(tmp_path):
    rules, _ = load_rules(None)
    got = []
    eng = AlertEngine(tmp_path, rules, notifiers=[got.append], log=_quiet)
    rng = np.random.default_rng(1)
    base = {f"g{i}": float(x) for i, x in enumerate(rng.uniform(0.3, 0.6, 40))}
    best = {k: v + 0.05 for k, v in base.items()}
    worse = {k: v - 0.08 + float(rng.normal(0, 0.01)) for k, v in base.items()}
    rows = [(1, base), (2, best), (3, worse), (4, worse)]
    for u, g in rows:
        d = _eval_dir(tmp_path, f"e{u}", g)
        eng.on_eval({"update": u, "seedset": "dev", "progress_mean": float(np.mean(list(g.values()))),
                     "dir": str(d)})
    fired = [a for a in got if a["rule"] == "eval_regression"]
    assert len(fired) == 1 and fired[0]["update"] == 4 and fired[0]["values"]["upper"] < 0
    pr = paired({"a": 1.0, "b": 2.0, "c": 3.0}, {"a": 0.0, "b": 0.0, "c": 0.0})
    assert pr["n"] == 3 and pr["mean"] == 2.0
    assert abs(t_quantile(0.975, 10) - 2.228) < 0.01 and abs(t_quantile(0.975, 1000) - 1.962) < 0.01


def test_alert_cmd(tmp_path):
    out = tmp_path / "got.json"
    n = CmdNotifier(f"{sys.executable} -c \"import sys; open(r'{out}', 'w').write(sys.stdin.read())\"", log=_quiet)
    n({"rule": "x", "update": 3})
    import time
    for _ in range(100):
        if out.exists() and out.read_text():
            break
        time.sleep(0.05)
    assert json.loads(out.read_text()) == {"rule": "x", "update": 3}


# ------------------------------------------------------------------------------------------------ (e) W&B


def _fake_wandb(calls: list):
    m = pytypes.ModuleType("wandb")

    class Run:
        id, name = "abc123", "run"
        summary: dict = {}

        def finish(self):
            calls.append(("finish",))

    m.init = lambda **kw: calls.append(("init", kw)) or Run()
    m.log = lambda d: calls.append(("log", d))
    m.define_metric = lambda *a, **k: calls.append(("define_metric", a, k))
    m.alert = lambda **kw: calls.append(("alert", kw))
    m.Table = lambda columns, data: ("table", columns, data)
    m.util = pytypes.SimpleNamespace(generate_id=lambda: "abc123")
    m.AlertLevel = pytypes.SimpleNamespace(WARN="WARN")
    return m


def test_wandb_sink_fake(tmp_path, monkeypatch):
    monkeypatch.delenv("WANDB_API_KEY", raising=False)
    calls = []
    s = WandbSink.create(tmp_path, project="p", config={"a": 1}, log=_quiet, module=_fake_wandb(calls))
    assert s is not None and (tmp_path / "wandb_run_id").read_text().strip() == "abc123"
    init = calls[0][1]
    assert init["id"] == "abc123" and init["resume"] == "allow" and init["save_code"] is False
    s.log_metrics({"update": 7, "entropy": 1.5, "by_type.card_reward.entropy": 0.2, "results": {"win": 1},
                   "note": "x", "bad": float("nan")})
    logged = [c[1] for c in calls if c[0] == "log"][-1]
    assert logged == {"update": 7, "train/entropy": 1.5, "by_type/card_reward.entropy": 0.2, "train/results.win": 1}
    d = _eval_dir(tmp_path, "ev", {"g1": 0.5})
    s.log_eval({"update": 7, "seedset": "dev-128", "progress_mean": 0.5}, d)
    ev = [c[1] for c in calls if c[0] == "log"][-1]
    assert ev["eval/dev-128/select/progress_mean"] == 0.5 and ev["eval_games/dev-128/select"][0] == "table"
    s.alert({"rule": "r", "update": 7, "message": "m"})
    assert calls[-1][0] == "alert" and calls[-1][1]["level"] == "WARN"
    s.finish()
    calls2 = []
    WandbSink.create(tmp_path, project="p", log=_quiet, module=_fake_wandb(calls2))
    assert calls2[0][1]["id"] == "abc123"          # resume keeps the id
    msgs = []
    monkeypatch.setitem(sys.modules, "wandb", None)  # import fails -> one line, no sink
    assert WandbSink.create(tmp_path, project="p", log=msgs.append) is None and len(msgs) == 1
    assert wandb_key("upd.policy.ratio") == "upd/policy.ratio" and flat_scalars({"a": True}) == {"a": 1}


def test_monitor_config_groups():
    off = MonitorConfig.all_off()
    assert not any(getattr(off, g) for g in GROUPS)
    from sts2train.cli import monitor_config
    g = {"mon_off": True, "mon_sys": True, "x": 1}
    mc = monitor_config(g)
    assert g == {"x": 1} and mc.sys and not mc.by_type
    assert monitor_config({}).by_type and not monitor_config({}).wandb


def test_eval_hooks_in_training(tmp_path, monkeypatch):
    """Evaluation rows inside a real (tiny) training run reach the alert engine and the W&B sink: a scripted
    evaluate_model writes per-game summaries whose progress falls; eval_regression fires once, at the 2nd low eval."""
    import sts2train.evaluate as E
    two_games = {"name": "t2", "ascension": 0, "content": "ported_only",
                 "games": [{"seed": "E1A0IC01", "character": "IRONCLAD"}, {"seed": "E1A0SI01", "character": "SILENT"}]}

    levels = {1: 0.5, 2: 0.6, 3: 0.45, 4: 0.44}
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 0.01, 12)

    def scripted(model, spec, seedset, out_dir, *, weights_hash, checkpoint=None, **kw):
        u = int(Path(out_dir).name[1:])
        g = Path(out_dir) / "games"
        g.mkdir(parents=True, exist_ok=True)
        prog = [levels[u] + float(noise[i]) for i in range(12)]
        for i, p in enumerate(prog):
            (g / f"k{i}.summary.json").write_text(json.dumps({"key": f"k{i}", "seed": f"S{i}", "progress": p,
                                                              "result": "loss", "act": 1, "floor": 10, "deck": 20,
                                                              "relics": 3, "boss_entry": [{"hp": 30, "max_hp": 60}]}))
        h = {"progress_mean": float(np.mean(prog)), "progress_ci95": [None, None], "progress_median": None, "wins": 0,
             "games": 12, "floor_mean": 10.0, "results": {"loss": 12, "crashed": 0, "error": 0},
             "act_reached": {"1": 12}, "replayable": 12}
        return {"headline": h}

    monkeypatch.setattr(E, "evaluate_model", scripted)
    calls = []
    monkeypatch.setitem(sys.modules, "wandb", _fake_wandb(calls))
    ss = tmp_path / "t2.json"
    ss.write_text(json.dumps(two_games))
    run = tmp_path / "run"
    given = {**RUN, **ARCH, "out": str(run), "max_updates": 4, "eval_every": 1, "eval_seedset": str(ss),
             "no_best": True}
    cfg, _, _ = plan_run(given, None, log=_quiet)
    train(cfg, log=_quiet, given=given, monitor=MonitorConfig(wandb=True, wandb_mode="offline"))
    fired = [a for a in read_jsonl(run / "alerts.jsonl") if a["rule"] == "eval_regression"]
    assert [a["update"] for a in fired] == [4], fired
    tables = [c[1] for c in calls if c[0] == "log" and any(k.startswith("eval_games/") for k in c[1])]
    assert len(tables) == 4 and tables[0]["update"] == 1
    tab = next(v for k, v in tables[0].items() if k.startswith("eval_games/"))
    assert len(tab[2]) == 12 and tab[2][0][-1] == 0.5          # boss-entry HP fraction
    assert any(c[0] == "alert" for c in calls)
    assert (run / "wandb_run_id").exists()
    metric_logs = [c[1] for c in calls if c[0] == "log" and "train/loss" in c[1]]
    assert len(metric_logs) == 4 and "by_type/combat.share" in metric_logs[0]
