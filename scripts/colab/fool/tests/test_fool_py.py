#!/usr/bin/env python3
"""Unit tests of the Fool run's Python helpers (standard library only, no torch):
    python3 -I scripts/colab/fool/tests/test_fool_py.py
Covers fool_common (budget, paired, Wilson, eval overview), fool_guard (every rule and its order, state across calls),
fool_alert_push (dry-run path), fool_status, fool_smoke_check (pass and typical failures), fool_report (Chinese
summary on synthetic data and on missing data), and a second session next to a live one (fool_sessions_merge, and
fool_provision.sh new / keepalive / backstop / stage with a stub colab CLI or --dry-run: nothing of the live session's
state, ssh config entry or VM sessions.json entry may change)."""
from __future__ import annotations

import io
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import warnings
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fool_alert_push  # noqa: E402
import fool_cuda_check  # noqa: E402
import fool_common as C  # noqa: E402
import fool_guard  # noqa: E402
import fool_report  # noqa: E402
import fool_search_final  # noqa: E402
import fool_sessions_merge  # noqa: E402
import fool_smoke_check  # noqa: E402
import fool_status  # noqa: E402

NOW = 1_800_000_000


def write_eval(d: Path, seedset: str, mean: float, seed: int = 0, noise: float = 0.15, n: int = 128, shift=None):
    """A protocol eval directory: games/*.summary.json + report.json; per-seed noise fixed by the seed index so two
    evaluations with different means are paired on the same per-seed noise."""
    tag = "D1A0FO" if "a0" in seedset else "D1A10FO"
    (d / "games").mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    raw = [random.Random(1000 + i).uniform(-noise, noise) + rng.uniform(-0.03, 0.03) for i in range(1, n + 1)]
    c = sum(raw) / n                     # centred: the directory's mean is `mean`
    for i in range(1, n + 1):
        p = max(0.0, min(1.0, mean + raw[i - 1] - c + (shift(i) if shift else 0.0)))
        s = {"key": f"FOOL-{tag}{i:03d}", "progress": p, "result": "win" if p > 0.99 else "loss", "act": 1 if p < 0.36 else 2,
             "boss_entry": [{"act": 1, "boss": "X", "floor": 17, "hp": 50, "max_hp": 70}] if p > 0.3 else [],
             "fights": [{"floor": 17, "result": "won" if p > 0.4 else "lost"}]}
        (d / "games" / f"FOOL-{tag}{i:03d}.summary.json").write_text(json.dumps(s))
    (d / "report.json").write_text(json.dumps({"headline": {"progress_mean": mean, "games": n}}))


def env_for(created=NOW - 3600, **kw):
    e = {"CREATED": str(created), "BUDGET_UNITS": "60", "UNITS_PER_HOUR": "6.7", "STOP_MARGIN_S": "900",
         "FINAL_S": "1800", "START_UPDATE": "4440"}
    e.update({k: str(v) for k, v in kw.items()})
    return e


class Run:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Path(self.tmp.name) / "run"
        (self.run / "evals").mkdir(parents=True)
        write_eval(self.run / "evals" / "baseline" / "a0", C.A0_SET, 0.366)
        write_eval(self.run / "evals" / "baseline" / "a10", C.A10_SET, 0.262)

    def add_eval(self, u, seedset, mean, at=False, **kw):
        d = f"evals/u{u:07d}" + ("/greedy-off" if at else "")
        write_eval(self.run / d, seedset, mean, seed=u, **kw)
        with open(self.run / "evals.jsonl", "a") as f:
            f.write(json.dumps({"update": u, "seedset": seedset, "progress_mean": mean, "dir": d, "games": 128,
                                "wins": 0, **({"eval_at": True, "mode": "greedy-off",
                                                "checkpoint": f"checkpoints/pinned-{u:07d}.pt"} if at else {})}) + "\n")

    def add_rows(self, u0, u1, session=1, sps=1000.0, **extra):
        with open(self.run / "metrics.jsonl", "a") as f:
            for u in range(u0, u1 + 1):
                r = {"update": u, "session": session, "env_steps_per_s": sps, "loss": 0.01, "approx_kl": 0.002,
                     "grad_norm": 1.0, "entropy": 0.3, "t_total_s": 17.0, "wall_s": 17.0 * u, "lr": 5e-5,
                     "progress_mean": 0.4}
                r.update(extra)
                f.write(json.dumps(r) + "\n")

    def phase(self, name, start_update, last=False):
        (self.run / "phase.json").write_text(json.dumps({"name": name, "lr": "5e-5", "start_update": start_update,
                                                          "last": last}))

    def decide(self, env=None, now=NOW, state=None):
        st = {} if state is None else state
        return fool_guard.decide(self.run, env or env_for(), now, st), st


class TestCommon(unittest.TestCase):
    def test_budget(self):
        b = C.budget(env_for(created=NOW))
        self.assertEqual(b["money_end"], NOW + int(60 / 6.7 * 3600))
        self.assertEqual(b["hard_end"], b["money_end"] - 900)
        self.assertEqual(b["train_deadline"], b["hard_end"] - 1800)
        self.assertAlmostEqual(C.units_used(env_for(created=NOW), NOW + 3600), 6.7)

    def test_paired_and_wilson(self):
        a = {str(i): 0.5 + 0.01 * (i % 3) for i in range(100)}
        b = {str(i): 0.48 + 0.01 * (i % 3) for i in range(100)}
        p = C.paired(a, b)
        self.assertAlmostEqual(p["mean"], 0.02, places=9)
        self.assertEqual((p["better"], p["worse"], p["same"]), (100, 0, 0))
        self.assertIsNone(C.paired({"x": 1.0}, {"x": 0.5}))
        lo, hi = C.wilson(0, 128)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 0.0291, places=3)

    def test_read_env_and_jsonl(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "line.env"
            p.write_text('# c\nA=1\nLR_PLAN="5e-5:0.5 1e-5:0.5"\nbad line\n')
            self.assertEqual(C.read_env(p), {"A": "1", "LR_PLAN": "5e-5:0.5 1e-5:0.5"})
            q = Path(t) / "x.jsonl"
            q.write_text('{"a": 1}\n{"a": NaN}\n{"broken\n')
            rows = C.read_jsonl(q)
            self.assertEqual(len(rows), 2)
            self.assertTrue(math.isnan(rows[1]["a"]))

    def test_eval_overview(self):
        r = Run()
        ov = C.eval_overview(r.run / "evals" / "baseline" / "a0")
        self.assertEqual(ov["games"], 128)
        self.assertAlmostEqual(ov["mean"], 0.366, delta=0.01)
        self.assertIn("1", ov["boss"])


AB, AB2 = "fool-a10-ab-s512", "fool-a10-ab2-s512"
R3_SETS = {"EVAL_SET": AB, "EVAL_AT_SET": C.A10_SET, "AB_SET": AB2}      # runs fool-a10-10 / -11 (2026-11-16)


class Run3(Run):
    """A run with the layout of fool-a10-10 / -11: periodic fool-a10-ab-s512 (512 games, tag a10ab), watch
    fool-a10-dev-s128 (128 games, tag a10)."""
    def __init__(self, base_p=0.559, base_w=0.564):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Path(self.tmp.name) / "run"
        (self.run / "evals").mkdir(parents=True)
        write_eval(self.run / "evals" / "baseline" / "a10ab", AB, base_p, n=512)
        write_eval(self.run / "evals" / "baseline" / "a10", C.A10_SET, base_w)

    def add_eval(self, u, seedset, mean, at=False, **kw):
        n = C.set_games(seedset) or 128
        d = f"evals/u{u:07d}" + ("/greedy-off" if at else "")
        write_eval(self.run / d, seedset, mean, seed=u, n=n, **kw)
        with open(self.run / "evals.jsonl", "a") as f:
            f.write(json.dumps({"update": u, "seedset": seedset, "progress_mean": mean, "dir": d, "games": n,
                                "wins": 0, **({"eval_at": True, "mode": "greedy-off",
                                                "checkpoint": f"checkpoints/pinned-{u:07d}.pt"} if at else {})}) + "\n")


class TestSetsRun3(unittest.TestCase):
    """Two A10 in-training sets (512-game periodic + 128-game watch) and a separate final-only set."""
    def test_tags_games_refs(self):
        self.assertEqual([C.set_tag(x) for x in (C.A0_SET, C.A10_SET, AB, AB2)], ["a0", "a10", "a10ab", "a10ab2"])
        self.assertEqual([C.set_games(x) for x in (C.A0_SET, AB, "x")], [128, 512, None])
        sets = C.run_sets(R3_SETS)
        self.assertEqual([(x["tag"], x["games"], x["primary"], x["eval_at"]) for x in sets],
                         [("a10ab", 512, True, False), ("a10", 128, False, True)])
        env = dict(R3_SETS, REF_EVAL="0.559", REF_EVAL_AT="0.564", REF_A10="0.9", REF_A0="0.8")
        self.assertEqual(C.ref_knob(env, AB), ("REF_EVAL", 0.559))
        self.assertEqual(C.ref_knob(env, C.A10_SET), ("REF_EVAL_AT", 0.564))      # role knob beats REF_A10
        self.assertEqual(C.ref_knob(dict(R3_SETS, REF_A10="0.9"), C.A10_SET), ("REF_A10", 0.9))
        self.assertEqual(C.ref_knob(dict(R3_SETS, REF_A10="0.9"), AB), (None, None))
        run2 = {"EVAL_SET": C.A10_SET, "EVAL_AT_SET": C.A0_SET, "REF_A10": "0.45", "REF_A0": "0.75"}
        self.assertEqual((C.ref_score(run2, C.A10_SET), C.ref_score(run2, C.A0_SET)), (0.45, 0.75))   # run 2 unchanged
        self.assertEqual(C.ref_score({}, C.A0_SET), C.CPU_REF[C.A0_SET])                               # run 1 unchanged

    def test_guard_regression_on_512_periodic(self):
        r = Run3()
        for u in (9000, 9100):                          # both at least REG_GRACE_U (150) after the start
            r.add_eval(u, AB, 0.52)                     # 0.039 below the start on all 512 games
        d, _ = r.decide(env=env_for(START_UPDATE=8781, **R3_SETS))
        self.assertEqual((d["action"], d["rule"]), ("stop_training", "regression_vs_start"))
        self.assertTrue(d["reason"].startswith(AB + ": updates 9000 and 9100"))
        r2 = Run3()
        for u in (9000, 9100):
            r2.add_eval(u, AB, 0.555)                   # within REG_MIN_DROP (0.01): no stop
        self.assertEqual(r2.decide(env=env_for(START_UPDATE=8781, **R3_SETS))[0]["action"], "ok")

    def test_guard_drop_from_best_uses_512_set(self):
        r = Run3()
        r.phase("M1", 8801)
        for u, m in ((8900, 0.60), (9000, 0.56), (9100, 0.56)):
            r.add_eval(u, AB, m)
        r.add_eval(9000, C.A10_SET, 0.70, at=True)      # the watch set never feeds the drop rule
        d, _ = r.decide(env=env_for(START_UPDATE=8781, **R3_SETS))
        self.assertEqual((d["action"], d["rule"]), ("next_phase", "drop_from_best"))
        self.assertTrue(d["reason"].startswith(AB))

    def test_status_names_sets(self):
        r = Run3()
        r.add_rows(8782, 9100)
        r.add_eval(9000, AB, 0.58)
        r.add_eval(9000, C.A10_SET, 0.57, at=True)
        s = fool_status.build(r.run, env_for(START_UPDATE=8781, **R3_SETS), NOW, "1")
        self.assertEqual(sorted(s["evals"]), ["a10", "a10ab"])
        self.assertEqual(s["evals"]["a10ab"]["paired_vs_start"]["n"], 512)
        t = fool_status.text(s)
        self.assertIn("a10ab (fool-a10-ab-s512, periodic): last u9000 0.5800", t)
        self.assertIn("on 512 games", t)
        self.assertIn("a10 (fool-a10-dev-s128, watch): last u9000 0.5700", t)

    def test_report_names_sets(self):
        r = Run3()
        r.add_rows(8782, 9100)
        write_eval(r.run / "evals" / "final" / "a10ab", AB, 0.60, n=512)
        write_eval(r.run / "evals" / "final" / "a10", C.A10_SET, 0.564)
        write_eval(r.run / "evals" / "final" / "ab-start", AB2, 0.55, n=512)
        write_eval(r.run / "evals" / "final" / "ab-final", AB2, 0.58, n=512)
        env = env_for(START_UPDATE=8781, ASCENSION=10, EVAL_EVERY=100, EVAL_AT_EVERY=300, **R3_SETS)
        res = fool_report.build(r.run, env)
        self.assertEqual(list(res["sets"]), ["a10ab", "a10"])
        self.assertEqual(res["sets"]["a10ab"]["paired"]["n"], 512)
        self.assertEqual(res["ab"]["seedset"], AB2)
        md = fool_report.markdown(res)
        self.assertIn("主结论（最终测试集 fool-a10-ab2-s512，512 个冻结种子，训练中从未使用，只在最后用一次）", md)
        self.assertIn("训练中每 100 次更新在 fool-a10-ab-s512（512 局）上评测", md)
        self.assertIn("fool-a10-dev-s128（128 局）每 300 次更新评测一次", md)
        self.assertIn("最终测试集 fool-a10-ab2-s512 训练中从未使用", md)
        self.assertIn("A10（进阶 10） 512 局集 fool-a10-ab2-s512（最终测试）", md)
        self.assertIn("A10（进阶 10） 512 局集 fool-a10-ab-s512（训练中的定期评测集）", md)
        self.assertIn("A10（进阶 10） 128 局集 fool-a10-dev-s128（训练中的对照集）", md)
        self.assertNotIn("A0（基础难度）", md)
        self.assertNotIn("/ 128，A10", md)


class TestGuard(unittest.TestCase):
    def test_ok(self):
        r = Run()
        r.add_rows(4441, 4460)
        d, _ = r.decide()
        self.assertEqual(d["action"], "ok", d)

    def test_budget_order(self):
        r = Run()
        b = C.budget(env_for())
        self.assertEqual(r.decide(now=b["hard_end"])[0]["action"], "hard_stop")
        self.assertEqual(r.decide(now=b["train_deadline"] + 1)[0]["action"], "stop_training")

    def test_nonfinite_twice(self):
        r = Run()
        r.phase("M1", 4470)
        r.add_rows(4441, 4480)
        r.add_rows(4481, 4481, loss=float("nan"))
        d, st = r.decide()
        self.assertEqual((d["action"], d["rule"]), ("next_phase", "nonfinite"))
        self.assertEqual(r.decide(state=st)[0]["action"], "ok")       # handled: not repeated
        with open(r.run / "alerts.jsonl", "a") as f:
            f.write(json.dumps({"rule": "loss_not_finite", "update": 4490}) + "\n")
        d, st = r.decide(state=st)
        self.assertEqual((d["action"], d["rule"]), ("stop_training", "nonfinite"))

    def test_nonfinite_in_last_phase_stops(self):
        r = Run()
        r.phase("M3", 4470, last=True)
        r.add_rows(4471, 4471, approx_kl=float("inf"))
        self.assertEqual(r.decide()[0]["action"], "stop_training")

    def test_regression_vs_start(self):
        r = Run()
        r.add_rows(4441, 4800)
        r.add_eval(4500, C.A0_SET, 0.30)          # inside the grace window: ignored
        r.add_eval(4600, C.A0_SET, 0.33)
        self.assertEqual(r.decide()[0]["action"], "ok")
        r.add_eval(4700, C.A0_SET, 0.33)
        d, _ = r.decide()
        self.assertEqual((d["action"], d["rule"]), ("stop_training", "regression_vs_start"), d)

    def test_regression_needs_both(self):
        r = Run()
        r.add_rows(4441, 4800)
        r.add_eval(4600, C.A0_SET, 0.33)
        r.add_eval(4700, C.A0_SET, 0.365)
        self.assertEqual(r.decide()[0]["action"], "ok")

    def test_regression_a10(self):
        r = Run()
        r.add_rows(4441, 5100)
        r.add_eval(4740, C.A10_SET, 0.22, at=True)
        r.add_eval(5040, C.A10_SET, 0.22, at=True)
        d, _ = r.decide()
        self.assertEqual(d["rule"], "regression_vs_start", d)
        self.assertIn(C.A10_SET, d["reason"])

    def test_collapse_restart_then_stop(self):
        r = Run()
        r.add_rows(4441, 4500, session=1, sps=1000.0)
        r.add_rows(4501, 4530, session=2, sps=1000.0)
        r.add_rows(4531, 4545, session=2, sps=300.0)
        d, st = r.decide()
        self.assertEqual((d["action"], d["rule"]), ("restart", "throughput_collapse"), d)
        self.assertEqual(r.decide(state=st)[0]["action"], "ok")
        r.add_rows(4546, 4590, session=3, sps=200.0)
        d, st = r.decide(state=st)
        self.assertEqual((d["action"], d["rule"]), ("stop_training", "throughput_collapse"), d)

    def test_drop_from_best(self):
        r = Run()
        r.add_rows(4441, 5000)
        r.add_eval(4600, C.A0_SET, 0.45)
        r.phase("M1", 4650)
        r.add_eval(4700, C.A0_SET, 0.41)
        r.add_eval(4800, C.A0_SET, 0.40)
        d, st = r.decide()
        self.assertEqual((d["action"], d["rule"]), ("next_phase", "drop_from_best"), d)
        r.add_eval(4900, C.A0_SET, 0.40)
        self.assertEqual(r.decide(state=st)[0]["action"], "ok")          # once per phase
        r.phase("M3", 4950, last=True)
        r.add_eval(5000, C.A0_SET, 0.40)
        r.add_eval(5100, C.A0_SET, 0.40)
        self.assertEqual(r.decide(state=st)[0]["action"], "stop_training")

    def test_small_drop_below_threshold_is_ok(self):
        r = Run()
        r.add_rows(4441, 5000)
        r.add_eval(4600, C.A0_SET, 0.45)
        r.phase("M1", 4650)
        r.add_eval(4700, C.A0_SET, 0.43)
        r.add_eval(4800, C.A0_SET, 0.43)
        self.assertEqual(r.decide()[0]["action"], "next_phase")                  # DROP 0: the interval decides
        self.assertEqual(r.decide(env=env_for(DROP=0.03))[0]["action"], "ok")    # an explicit minimum drop

    def test_newest_new_best_never_fires(self):
        # run 1's bug: the newest evaluation was a new best and the two rows before it were compared with it
        r = Run()
        r.add_rows(4441, 5000)
        r.phase("M1", 4470)
        for u, m in ((4500, 0.50), (4600, 0.60), (4700, 0.62), (4800, 0.63), (4900, 0.70)):
            r.add_eval(u, C.A0_SET, m)
        self.assertEqual(r.decide()[0]["action"], "ok")

    def test_needs_two_in_a_row(self):
        r = Run()
        r.add_rows(4441, 5000)
        r.phase("M1", 4470)
        for u, m in ((4500, 0.60), (4600, 0.50), (4700, 0.61), (4800, 0.50)):
            r.add_eval(u, C.A0_SET, m)
        self.assertEqual(r.decide()[0]["action"], "ok")     # 4700 is a new best: only one row below it
        r.add_eval(4900, C.A0_SET, 0.50)
        d, _ = r.decide()
        self.assertEqual((d["action"], d["rule"]), ("next_phase", "drop_from_best"), d)
        self.assertIn("at 4700", d["reason"])

    def test_both_rows_inside_the_phase(self):
        r = Run()
        r.add_rows(4441, 5000)
        for u, m in ((4500, 0.60), (4600, 0.50), (4700, 0.50)):
            r.add_eval(u, C.A0_SET, m)
        r.phase("M2", 4650)
        self.assertEqual(r.decide()[0]["action"], "ok")     # 4600 belongs to the phase before

    def test_primary_set_from_line_env(self):
        # run 2: fool-a10 is the periodic (primary) set, fool-a0 the fixed-endpoint regression watch
        r = Run()
        env = env_for(EVAL_SET=C.A10_SET, EVAL_AT_SET=C.A0_SET)
        r.add_rows(4441, 5000)
        r.phase("M1", 4470)
        for u, m in ((4500, 0.30), (4600, 0.40), (4700, 0.35), (4800, 0.35)):
            r.add_eval(u, C.A10_SET, m)
        d, _ = r.decide(env=env)
        self.assertEqual((d["action"], d["rule"]), ("next_phase", "drop_from_best"), d)
        self.assertIn(C.A10_SET, d["reason"])
        self.assertEqual(r.decide()[0]["action"], "ok")     # run-1 sets: no fool-a0 rows, nothing to judge

    def test_regression_min_drop_per_set(self):
        r = Run()
        env = env_for(EVAL_SET=C.A10_SET, EVAL_AT_SET=C.A0_SET, REG_MIN_DROP_A0=0.05)
        r.add_rows(4441, 5200)
        r.add_eval(4740, C.A0_SET, 0.34, at=True)            # 0.026 below the start: significant, under 0.05
        r.add_eval(5040, C.A0_SET, 0.34, at=True)
        self.assertEqual(r.decide(env=env)[0]["action"], "ok")
        r.add_eval(5100, C.A0_SET, 0.30, at=True)
        r.add_eval(5200, C.A0_SET, 0.30, at=True)
        d, _ = r.decide(env=env)
        self.assertEqual(d["rule"], "regression_vs_start", d)


class TestGuardReplayRun1(unittest.TestCase):
    """The new drop-from-best rule replayed on run 1's real evaluations (tests/data/run1-evals.json: per-seed progress
    of every in-training evaluation of runs/fool-a0-01 and of its start)."""
    DATA = Path(__file__).resolve().parent / "data" / "run1-evals.json"

    def build(self, sset, k):
        d = json.loads(self.DATA.read_text())["sets"][sset]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name)
        tag = C.set_tag(sset)
        rows = []
        for name, games in [("baseline/" + tag, d["baseline"])] + [(f"u{e['update']:07d}", e["games"])
                                                                   for e in d["evals"][:k]]:
            g = run / "evals" / name / "games"
            g.mkdir(parents=True)
            for key, v in games.items():
                (g / f"{key}.summary.json").write_text(json.dumps({"key": key, "progress": v}))
        for e in d["evals"][:k]:
            rows.append({"update": e["update"], "seedset": sset, "progress_mean": e["progress_mean"],
                         "dir": f"evals/u{e['update']:07d}"})
        return run, rows, d

    def test_new_rule_on_run1(self):
        data = json.loads(self.DATA.read_text())
        a0 = data["sets"][C.A0_SET]["evals"]
        self.assertGreaterEqual(len(a0), 13)
        fired = []
        for k in range(3, len(a0) + 1):
            run, rows, _ = self.build(C.A0_SET, k)
            # one phase over the whole run (the plan-only schedule of run 2) ...
            if fool_guard.drop_from_best(run, env_for(), 4440, rows=rows):
                fired.append(("one-phase", rows[-1]["update"]))
            # ... and run 1's real phase starts (M1 4470, M2 4901, M3 5202)
            ps = max([p["start_update"] for p in data["phases"] if p["start_update"] <= rows[-2]["update"]] + [4440])
            if fool_guard.drop_from_best(run, env_for(), ps, rows=rows):
                fired.append(("run1-phases", rows[-1]["update"]))
        self.assertEqual(fired, [], fired)

    def test_old_rule_fired_on_improvements(self):
        # what run 1's guard did: both "drop" decisions came right after a NEW best
        data = json.loads(self.DATA.read_text())
        a0 = {e["update"]: e["progress_mean"] for e in data["sets"][C.A0_SET]["evals"]}
        self.assertEqual(max(v for u, v in a0.items() if u <= 4900), a0[4900])
        self.assertEqual(max(v for u, v in a0.items() if u <= 5200), a0[5200])

    def test_new_rule_on_run1_a10(self):
        data = json.loads(self.DATA.read_text())
        ev = data["sets"][C.A10_SET]["evals"]
        env = env_for(EVAL_SET=C.A10_SET, EVAL_AT_SET=C.A0_SET)
        for k in range(3, len(ev) + 1):
            run, rows, _ = self.build(C.A10_SET, k)
            self.assertIsNone(fool_guard.drop_from_best(run, env, 4440, rows=rows), rows[-1]["update"])

    def test_cli_writes_guard_jsonl(self):
        r = Run()
        r.add_rows(4441, 4442, loss=float("nan"))
        envf = r.run / "line.env"
        envf.write_text("\n".join(f"{k}={v}" for k, v in env_for(created=int(__import__('time').time()) - 60).items()))
        buf = io.StringIO()
        with redirect_stdout(buf):
            fool_guard.main([str(r.run), "--line-env", str(envf), "--dry-run"])
        self.assertIn("next_phase", buf.getvalue())
        self.assertFalse((r.run / "guard.jsonl").exists())
        with redirect_stdout(io.StringIO()):
            fool_guard.main([str(r.run), "--line-env", str(envf)])
        self.assertEqual(len(C.read_jsonl(r.run / "guard.jsonl")), 1)
        self.assertTrue((r.run / "guard_state.json").exists())


class TestAlertStatusReport(unittest.TestCase):
    def test_search_chunk_refuses_mismatched_or_unreplayable_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_eval(out, C.AB_SET, .4, n=2)
            keys = sorted(C.game_progress(out))
            ss = dict(name="unit", games=[dict(character="FOOL", seed=k[5:]) for k in keys])
            config = dict(weights_hash="same", eval_setting=dict(setting="S", preset="S1"), seedset=ss)
            (out / "config.json").write_text(json.dumps(config))
            (out / "report.json").write_text(json.dumps(dict(headline=dict(replayable=2))))
            (out / "fsearch_report.json").write_text(json.dumps(dict(preset="S1")))
            for p in (out / "games").glob("*.json"):
                value = json.loads(p.read_text())
                value["replayable"] = True
                p.write_text(json.dumps(value))
            fool_search_final.validate_chunk(out, keys, "same", "S1")
            with self.assertRaises(ValueError):
                fool_search_final.validate_chunk(out, keys, "different", "S1")
            with self.assertRaises(ValueError):
                fool_search_final.validate_chunk(out, keys[::-1], "same", "S1")
            p = next((out / "games").glob("*.json"))
            value = json.loads(p.read_text())
            value["replayable"] = False
            p.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                fool_search_final.validate_chunk(out, keys, "same", "S1")

    def test_search_row_uses_same_game_network_subset(self):
        r = Run()
        out = r.run / "evals" / "final" / "ab-final-search"
        out.mkdir(parents=True)
        network = dict(games=16, mean=.4, lo=.3, hi=.5, wins=0)
        search = dict(games=16, mean=.5, lo=.4, hi=.6, wins=1)
        p = dict(n=16, mean=.1, lo=.05, hi=.15, better=16, worse=0, same=0)
        (out / "report.json").write_text(json.dumps(dict(preset="S1", games=16, requested_games=128,
            network=network, search=search, paired=p, status="timed_out")))
        res = fool_report.build(r.run, env_for(SEARCH_FINAL="S1"))
        self.assertEqual(res["search_final"]["paired"]["n"], 16)
        md = fool_report.markdown(res)
        self.assertIn("S 带战斗搜索 S1，16 局（同局 N → S）", md)
        self.assertIn("完成 16/128 局", md)
        self.assertIn("0.4000 [0.3000, 0.5000] | 0.5000", md)
        self.assertIsNone(fool_report.build(r.run, env_for())["search_final"])
        p.update(n=1, lo=None, hi=None, better=1)
        (out / "report.json").write_text(json.dumps(dict(preset="S1", games=1, requested_games=1,
            network=network, search=search, paired=p, status="complete")))
        md = fool_report.markdown(fool_report.build(r.run, env_for(SEARCH_FINAL="S1", SEARCH_FINAL_GAMES="1")))
        self.assertIn("+0.1000 [—, —]", md)

    def test_alert_push_dry(self):
        r = Run()
        sys_stdin = sys.stdin
        try:
            sys.stdin = io.StringIO(json.dumps({"rule": "stage0_probe", "update": 4441}))
            with redirect_stdout(io.StringIO()):
                rc = fool_alert_push.main(["--run", str(r.run), "--dry-run"])
        finally:
            sys.stdin = sys_stdin
        self.assertEqual(rc, 0)
        rows = C.read_jsonl(r.run / "alerts-pushed.jsonl")
        self.assertEqual(rows[0]["pushed"], "dry-run")
        self.assertTrue(rows[0]["object"].startswith("runs/run/alerts/"))

    def test_status(self):
        r = Run()
        r.add_rows(4441, 4700)
        r.add_eval(4600, C.A0_SET, 0.40)
        r.phase("M1", 4470)
        s = fool_status.build(r.run, env_for(), NOW, "1")
        self.assertEqual(s["evals"]["a0"]["last_update"], 4600)
        self.assertGreater(s["evals"]["a0"]["paired_vs_start"]["mean"], 0.02)
        self.assertIn("a0 (fool-a0-dev-s128, periodic): last u4600", fool_status.text(s))

    def test_report_full_and_empty(self):
        r = Run()
        r.add_rows(4441, 5900)
        write_eval(r.run / "evals" / "final" / "a0", C.A0_SET, 0.42)
        write_eval(r.run / "evals" / "final" / "a10", C.A10_SET, 0.262)
        with open(r.run / "phases.jsonl", "w") as f:
            f.write(json.dumps({"name": "W", "lr": "1e-5", "start_update": 4440, "end_update": 4470, "why": "target reached"}) + "\n")
        res = fool_report.build(r.run, env_for())
        md = fool_report.markdown(res)
        self.assertIn("高于起点", md)                 # a0: +0.054
        self.assertIn("与起点分不开", md)             # a10: same mean
        self.assertIn("| W | 1e-5 |", md)
        empty = Path(tempfile.mkdtemp()) / "x"
        empty.mkdir()
        md2 = fool_report.markdown(fool_report.build(empty, env_for()))
        self.assertIn("无法比较", md2)


class TestSmokeCheck(unittest.TestCase):
    def make(self, ok=True):
        r = Run()
        sm = Path(str(r.run) + "-smoke")
        (sm / "checkpoints").mkdir(parents=True)
        (r.run / "stage0-cuda.json").write_text(json.dumps({"ok": True, "weights_hash": "x", "checks": []}))
        cfg = {"config": {"characters": ["FOOL"], "ascension": 0, "device": "cuda", "compile": "default"},
               "arch": {"inputs_v2": True, "inputs_effects": True, "inputs_fool": True},
               "sessions": [{"update_start": 4440, "device": "cuda", "amp": True, "compile": "default"},
                            {"update_start": 4446, "device": "cuda", "amp": True, "compile": "default"}]}
        (sm / "config.json").write_text(json.dumps(cfg))
        rows = []
        for u in range(4441, 4450):
            row = {"update": u, "session": 1 if u <= 4446 else 2, "loss": 0.01, "approx_kl": 0.001, "grad_norm": 1.0,
                   "entropy": 0.3, "t_total_s": 60.0 if u in (4441, 4447) else 17.0,
                   "inputs.fool_hand.ablate_kl": 1e-8, "inputs.v2_static.ablate_kl": 1e-6, "upd.in.fool_hand.delta_norm": 1e-4,
                   "by_type.combat.entropy": 0.3, "sys.load1": 1.0, "sys.gpu_util": 90}
            if not ok and u == 4444:
                row["loss"] = float("nan")
            rows.append(json.dumps(row))
        (sm / "metrics.jsonl").write_text("\n".join(rows) + "\n")
        (sm / "status.json").write_text(json.dumps({"update": 4449}))
        (sm / "train.log").write_text("compiled rollout forward vs eager: logits rel 1e-3 OK\n"
                                      "compiled minibatch update vs eager: loss 1 vs 1 OK\n")
        Rsm = Run.__new__(Run)
        Rsm.run = sm
        for u in (4443, 4446, 4449):
            Rsm.add_eval(u, C.A0_SET, 0.37)
        Rsm.add_eval(4446, C.A10_SET, 0.26, at=True)
        (sm / "checkpoints" / "pinned-0004446.pt").write_text("x")
        (sm / "alerts.jsonl").write_text(json.dumps({"rule": "stage0_probe", "update": 4441}) + "\n")
        (sm / "alerts-pushed.jsonl").write_text(json.dumps({"rule": "stage0_probe", "pushed": "uploaded",
                                                            "object": "runs/run-smoke/alerts/x.json"}) + "\n")
        return r, sm

    def test_pass(self):
        r, sm = self.make()
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertTrue(res["pass"], [c for c in res["checks"] if not c["ok"]])
        self.assertEqual(res["s_per_update"], 17.0)
        self.assertGreater(res["projected_updates"], 1000)

    def test_fail_nan_and_marker(self):
        r, sm = self.make(ok=False)
        envf = r.run / "line.env"
        envf.write_text("\n".join(f"{k}={v}" for k, v in env_for(created=NOW - 1800).items()))
        with redirect_stdout(io.StringIO()):
            rc = fool_smoke_check.main(["--smoke", str(sm), "--main", str(r.run), "--line-env", str(envf),
                                        "--now", str(NOW)])
        self.assertEqual(rc, 1)
        self.assertTrue((r.run / "STAGE0_FAIL").exists())
        self.assertFalse((r.run / "STAGE0_PASS").exists())

    def test_inputs_v3(self):
        """INPUTS_V3=1: the CUDA check's v3 assertions, the smoke arch flag and all three outlets in the monitor are
        required; without the knob a v3 smoke run is only a warning."""
        r, sm = self.make()
        env = env_for(created=NOW - 1800, INPUTS_V3="1")
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        self.assertIn("inputs_v3", [c["check"] for c in res["checks"] if not c["ok"]])
        self.assertFalse(res["pass"])
        names = ("arch has inputs_v3", "inputs-v3 outlets v3_enemy / v3_global / v3_pair in the model",
                 "library has the inputs-v3 buffers (checkpoint shapes)")
        (r.run / "stage0-cuda.json").write_text(json.dumps({"ok": True, "weights_hash": "x", "checks": [
            {"check": n, "ok": True, "warn_only": False, "detail": ""} for n in names]}))
        cfg = json.loads((sm / "config.json").read_text())
        cfg["arch"]["inputs_v3"] = True
        (sm / "config.json").write_text(json.dumps(cfg))
        rows = [json.loads(l) for l in (sm / "metrics.jsonl").read_text().splitlines()]

        def write_rows(outlets):
            out = []
            for row in rows:
                row = dict(row)
                for o in outlets:
                    row[f"inputs.{o}.ablate_kl"], row[f"upd.in.{o}.grad_norm"] = 1e-7, 0.1
                out.append(json.dumps(row))
            (sm / "metrics.jsonl").write_text("\n".join(out) + "\n")
        write_rows(("v3_enemy", "v3_global"))                      # v3_pair missing from the monitor
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        bad = [c for c in res["checks"] if not c["ok"]]
        self.assertEqual([c["check"] for c in bad], ["inputs_v3"], bad)
        self.assertIn("v3_pair inputs.NO", bad[0]["detail"])
        write_rows(("v3_enemy", "v3_global", "v3_pair"))
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        self.assertTrue(res["pass"], [c for c in res["checks"] if not c["ok"]])
        (r.run / "stage0-cuda.json").write_text(json.dumps({"ok": True, "weights_hash": "x", "checks": []}))
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)    # an old CUDA check
        self.assertIn("inputs_v3", [c["check"] for c in res["checks"] if not c["ok"]])
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertTrue(res["pass"])                               # knob unset: v3 run only warned about
        self.assertTrue([c for c in res["checks"] if c["check"] == "inputs_v3"][0]["warn_only"])

    def test_inputs_v4(self):
        """INPUTS_V4=1: the CUDA check's v4 assertions, the smoke arch flag and all three outlets in the monitor are
        required; without the knob a v4 smoke run is only a warning."""
        r, sm = self.make()
        env = env_for(created=NOW - 1800, INPUTS_V4="1")
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        self.assertIn("inputs_v4", [c["check"] for c in res["checks"] if not c["ok"]])
        self.assertFalse(res["pass"])
        names = ("arch has inputs_v4", "inputs-v4 outlets v4_hand / v4_pair / v4_offer_pair / v4_relic / v4_power / v4_global in the model",
                 "library has the inputs-v4 buffers (checkpoint shapes)")
        (r.run / "stage0-cuda.json").write_text(json.dumps({"ok": True, "weights_hash": "x", "checks": [
            {"check": n, "ok": True, "warn_only": False, "detail": ""} for n in names]}))
        cfg = json.loads((sm / "config.json").read_text())
        cfg["arch"]["inputs_v4"] = True
        (sm / "config.json").write_text(json.dumps(cfg))
        rows = [json.loads(l) for l in (sm / "metrics.jsonl").read_text().splitlines()]

        def write_rows(outlets):
            out = []
            for row in rows:
                row = dict(row)
                for o in outlets:
                    row[f"inputs.{o}.ablate_kl"], row[f"upd.in.{o}.grad_norm"] = 1e-7, 0.1
                out.append(json.dumps(row))
            (sm / "metrics.jsonl").write_text("\n".join(out) + "\n")
        write_rows(("v4_hand", "v4_global"))                      # v4_pair missing from the monitor
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        bad = [c for c in res["checks"] if not c["ok"]]
        self.assertEqual([c["check"] for c in bad], ["inputs_v4"], bad)
        self.assertIn("v4_pair inputs.NO", bad[0]["detail"])
        write_rows(("v4_hand", "v4_pair", "v4_offer_pair", "v4_relic", "v4_power", "v4_global"))
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        self.assertTrue(res["pass"], [c for c in res["checks"] if not c["ok"]])
        (r.run / "stage0-cuda.json").write_text(json.dumps({"ok": True, "weights_hash": "x", "checks": []}))
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)    # an old CUDA check
        self.assertIn("inputs_v4", [c["check"] for c in res["checks"] if not c["ok"]])
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertTrue(res["pass"])                               # knob unset: v4 run only warned about
        self.assertTrue([c for c in res["checks"] if c["check"] == "inputs_v4"][0]["warn_only"])

    def test_run3_sets(self):
        """Periodic fool-a10-ab-s512 (512 games) + watch fool-a10-dev-s128: the baselines live in a10ab / a10, need 512 /
        128 games, and compare with REF_EVAL / REF_EVAL_AT (a decoy REF_A10 is ignored)."""
        r, sm = self.make()
        r3 = Run3(0.559, 0.564)
        for d in ("evals",):
            shutil.rmtree(r.run / d)
            shutil.copytree(r3.run / d, r.run / d)
        (sm / "evals.jsonl").unlink()
        Rsm = Run3.__new__(Run3)
        Rsm.run = sm
        for u in (4443, 4446, 4449):
            Rsm.add_eval(u, AB, 0.56)
        Rsm.add_eval(4446, C.A10_SET, 0.56, at=True)
        env = env_for(created=NOW - 1800, REF_EVAL="0.559", REF_EVAL_AT="0.564", REF_A10="0.9", **R3_SETS)
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        self.assertTrue(res["pass"], [c for c in res["checks"] if not c["ok"]])
        det = {c["check"]: c["detail"] for c in res["checks"]}
        self.assertIn("fool-a10-ab-s512 (periodic): 512 games (want 512), mean 0.5590 (line.env REF_EVAL 0.559",
                      det["baseline_a10ab"])
        self.assertIn("fool-a10-dev-s128 (watch): 128 games (want 128), mean 0.5640 (line.env REF_EVAL_AT 0.564",
                      det["baseline_a10"])
        self.assertIn("eval_a10ab", det)
        env_old = env_for(created=NOW - 1800, REF_A10="0.564", **R3_SETS)      # no REF_EVAL: the 512 set has no ref
        res = fool_smoke_check.check(sm, r.run, env_old, NOW, "cuda", "default", False)
        self.assertIn("baseline_a10ab", [c["check"] for c in res["checks"] if not c["ok"]])
        shutil.rmtree(r.run / "evals" / "baseline" / "a10ab")
        write_eval(r.run / "evals" / "baseline" / "a10ab", AB, 0.559, n=128)     # a 128-game baseline on the 512 set
        res = fool_smoke_check.check(sm, r.run, env, NOW, "cuda", "default", False)
        self.assertIn("baseline_a10ab", [c["check"] for c in res["checks"] if not c["ok"]])

    def test_fail_baseline_off(self):
        r, sm = self.make()
        write_eval(r.run / "evals" / "baseline" / "a0", C.A0_SET, 0.30)      # 0.066 off the CPU reference
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertFalse(res["pass"])
        self.assertIn("baseline_a0", [c["check"] for c in res["checks"] if not c["ok"]])

    def test_base_tol_knob(self):
        r, sm = self.make()
        write_eval(r.run / "evals" / "baseline" / "a0", C.A0_SET, 0.30)      # 0.066 off the CPU reference
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800, BASE_TOL="0.10"), NOW, "cuda", "default",
                                     False)
        self.assertTrue(res["pass"], [c for c in res["checks"] if not c["ok"]])
        self.assertIn("tolerance 0.1)", [c["detail"] for c in res["checks"] if c["check"] == "baseline_a0"][0])
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800, BASE_TOL="0.05"), NOW, "cuda", "default",
                                     False)
        self.assertIn("baseline_a0", [c["check"] for c in res["checks"] if not c["ok"]])
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertIn("tolerance 0.03)", [c["detail"] for c in res["checks"] if c["check"] == "baseline_a0"][0])

    def test_fail_alert_not_uploaded(self):
        r, sm = self.make()
        (sm / "alerts-pushed.jsonl").write_text(json.dumps({"rule": "stage0_probe", "pushed": "failed: x"}) + "\n")
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertIn("alert", [c["check"] for c in res["checks"] if not c["ok"]])

    def test_fail_too_slow(self):
        r, sm = self.make()
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW + 8 * 3600, "cuda", "default", False)
        self.assertIn("throughput", [c["check"] for c in res["checks"] if not c["ok"]])


FD = Path(__file__).resolve().parents[1]
PROV = FD / "fool_provision.sh"
LIVE_CFG = """Host colab-sts2f2
  User root
  ProxyCommand /x/colab --auth=adc ssh --proxy-mode -s sts2f2
"""
STUB_COLAB = """#!/usr/bin/env python3
import sys, pathlib
f = pathlib.Path(sys.argv[0]).with_name("listed")
names = f.read_text().split() if f.exists() else []
a = [x for x in sys.argv[1:] if x != "--auth=adc"]
if a[0] == "sessions":
    # the real CLI prints its own "[colab] ..." notices on stdout as well (seen 2026-11-16, CLI 0.7.5)
    print("[colab] A new version of Colab CLI is available: 0.8.0 (current: 0.7.5)")
    print("[colab] Run 'colab update' to update.")
    print("[colab] To silence this check, set enable_update_check: false in ~/.config/colab-cli/settings.json")
    print()
    if not names: print("[colab] No active sessions found on server.")
    for n in names: print(f"[{n}] gpu-a100-{n} | Hardware: A100 | Shape: Standard | Variant: GPU")
elif a[0] == "new":
    names.append(a[a.index("-s") + 1]); f.write_text(" ".join(names))
else:
    sys.exit(9)
"""


def run_prov(args, env_extra, cwd=None):
    env = {k: v for k, v in os.environ.items() if k not in ("RUN_NAME", "ASCENSION_MIX", "FOOL_OPS_DIR", "COLAB")}
    env.update(env_extra)
    p = subprocess.run(["bash", str(PROV)] + args, capture_output=True, text=True, env=env, cwd=cwd, timeout=120)
    return p.returncode, p.stdout + p.stderr


def arm_env(*names):
    """the KEY=VALUE pairs of run2.env followed by the given env files (later wins), as the shell would source them"""
    out = subprocess.run(["bash", "-c", "set -a; " + "; ".join(f". {FD / n}" for n in ("run2.env",) + names)
                          + "; env -0"], capture_output=True, text=True, env={"PATH": os.environ["PATH"]}).stdout
    keep = ("RUN_NAME", "LR_PLAN", "BUDGET_UNITS", "UNITS_PER_HOUR", "STOP_MARGIN_S", "FINAL_S", "BACKSTOP_MARGIN_S",
            "START_DESC", "STUDENT_BLOB", "STUDENT_SHA256", "ASCENSION", "WARM_U", "WARM_LR", "EVAL_SET",
            "EVAL_AT_SET", "ASCENSION_MIX", "START_UPDATE", "STUDENT_NAME", "START_MODE")
    return {k: v for k, v in (kv.split("=", 1) for kv in out.split("\0") if "=" in kv) if k in keep}


class SessionsMergeTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.t, self.i = self.d / "sessions.json", self.d / "sessions.json.incoming-sts2f3"

    def test_merges_only_the_new_entry(self):
        self.t.write_text(json.dumps({"sts2f2": {"token": "vm-refreshed"}}))
        self.i.write_text(json.dumps({"sts2f2": {"token": "mac-older"}, "sts2f3": {"token": "new"}}))
        with redirect_stdout(io.StringIO()) as out:
            rc = fool_sessions_merge.main([str(self.t), str(self.i), "sts2f3", "--keep", "sts2f2"])
        self.assertEqual(rc, 0)
        d = json.loads(self.t.read_text())
        self.assertEqual(d, {"sts2f2": {"token": "vm-refreshed"}, "sts2f3": {"token": "new"}})
        self.assertFalse(self.i.exists())
        self.assertEqual(self.t.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("token", out.getvalue())

    def test_session_missing_from_incoming_leaves_target(self):
        self.t.write_text(json.dumps({"sts2f2": {"token": "x"}}))
        self.i.write_text(json.dumps({"sts2f2": {"token": "y"}}))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(fool_sessions_merge.main([str(self.t), str(self.i), "sts2f3"]), 3)
        self.assertEqual(json.loads(self.t.read_text()), {"sts2f2": {"token": "x"}})

    def test_keep_names_must_survive(self):
        self.t.write_text("{}")
        self.i.write_text(json.dumps({"sts2f3": {}}))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(fool_sessions_merge.main([str(self.t), str(self.i), "sts2f3", "--keep", "sts2f2"]), 4)
        self.assertEqual(self.t.read_text(), "{}")

    def test_absent_target_is_created(self):
        self.i.write_text(json.dumps({"sts2f3": {"a": 1}}))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(fool_sessions_merge.main([str(self.t), str(self.i), "sts2f3"]), 0)
        self.assertEqual(json.loads(self.t.read_text()), {"sts2f3": {"a": 1}})


class SecondSessionProvisionTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.ops = self.d / "ops"; self.ops.mkdir()
        (self.ops / "ssh_config").write_text(LIVE_CFG)
        (self.ops / "sts2f2.state").write_text("SESSION=sts2f2\nCREATED=1794720806\nRUN_NAME=fool-a10-02\n")
        self.colab = self.d / "bin" / "colab"; self.colab.parent.mkdir()
        self.colab.write_text(STUB_COLAB); self.colab.chmod(0o755)
        (self.d / "bin" / "listed").write_text("sts2f2")

    def env(self, **kw):
        e = arm_env("arm-c.env"); e.update({"FOOL_OPS_DIR": str(self.ops), "COLAB": str(self.colab)}); e.update(kw)
        return e

    def test_new_second_session_keeps_the_live_entry(self):
        rc, out = run_prov(["new", "sts2f3"], self.env())
        self.assertEqual(rc, 0, out)
        cfg = (self.ops / "ssh_config").read_text()
        self.assertTrue(cfg.startswith(LIVE_CFG), cfg)            # the live block is untouched, the new one appended
        self.assertIn("Host colab-sts2f3\n", cfg)
        self.assertIn("ssh --proxy-mode -s sts2f3\n", cfg)
        self.assertEqual(cfg.count("Host "), 2)
        self.assertEqual((self.ops / "sts2f2.state").read_text(),
                         "SESSION=sts2f2\nCREATED=1794720806\nRUN_NAME=fool-a10-02\n")
        st = (self.ops / "sts2f3.state").read_text()
        self.assertIn("SESSION=sts2f3\n", st); self.assertIn("RUN_NAME=fool-a10-03\n", st)

    def test_new_refuses_the_live_name(self):
        before = (self.ops / "ssh_config").read_text()
        rc, out = run_prov(["new", "sts2f2"], self.env())
        self.assertNotEqual(rc, 0); self.assertIn("already exists", out)
        self.assertEqual((self.ops / "ssh_config").read_text(), before)
        self.assertIn("RUN_NAME=fool-a10-02", (self.ops / "sts2f2.state").read_text())

    def test_new_refuses_a_third_session(self):
        (self.d / "bin" / "listed").write_text("sts2f2 sts2f3")
        before = (self.ops / "ssh_config").read_text()
        rc, out = run_prov(["new", "sts2f4"], self.env())
        self.assertNotEqual(rc, 0); self.assertIn("lists 2 session(s) (limit 2): not creating sts2f4", out)
        self.assertEqual((self.ops / "ssh_config").read_text(), before)
        self.assertFalse((self.ops / "sts2f4.state").exists())
        self.assertEqual((self.d / "bin" / "listed").read_text(), "sts2f2 sts2f3")     # no `colab new` call
        rc, out = run_prov(["new", "sts2f4"], self.env(MAX_SESSIONS="3"))
        self.assertEqual(rc, 0, out); self.assertIn("lists 2 session(s) (limit 3)", out)

    def test_new_does_not_count_the_cli_notices_as_sessions(self):
        # with no session the CLI still prints four "[colab] ..." lines: `new` must count 0 and create the session
        (self.d / "bin" / "listed").write_text("")
        rc, out = run_prov(["new", "sts2f4"], self.env())
        self.assertEqual(rc, 0, out); self.assertIn("lists 0 session(s) (limit 2)", out)
        self.assertEqual((self.d / "bin" / "listed").read_text().split(), ["sts2f4"])
        # one live session plus the notices: 1, so a second machine is still allowed
        (self.d / "bin" / "listed").write_text("sts2f2")
        rc, out = run_prov(["new", "sts2f5"], self.env())
        self.assertEqual(rc, 0, out); self.assertIn("lists 1 session(s) (limit 2)", out)

    def test_dry_keepalive_merges_never_overwrites(self):
        rc, out = run_prov(["--dry-run", "keepalive", "sts2f3"], self.env())
        self.assertEqual(rc, 0, out)
        self.assertIn("sessions.json.incoming-sts2f3", out)
        self.assertIn("sessions_merge_sts2f3.py", out)
        self.assertNotIn(":~/.config/colab-cli/sessions.json ", out)   # no whole-file copy onto the VM's file
        self.assertNotIn("sts2f2", out)

    def test_dry_backstop_is_per_session(self):
        rc, out = run_prov(["--dry-run", "backstop", "sts2f3"], self.env())
        self.assertEqual(rc, 0, out)
        self.assertIn("stop -s sts2f3", out); self.assertIn("sessions.bs-sts2f3.tmp", out)
        self.assertIn("backstop_sts2f3", out); self.assertNotIn("sts2f2", out); self.assertNotIn("fool-a10-02", out)
        self.assertIn("108 units at 6.75/h minus 120 s", out)

    def test_stage_refuses_a_mix_knob_the_chain_does_not_read(self):
        b = self.d / "sts2fool-abc.tar.gz"
        src = self.d / "src" / "sts2fool-abc" / "fool"; src.mkdir(parents=True)
        (src / "fool_chain.sh").write_text("#!/bin/bash\\necho no knob here\\n")
        with tarfile.open(b, "w:gz") as tf:
            tf.add(self.d / "src" / "sts2fool-abc", arcname="sts2fool-abc")
        rc, out = run_prov(["--dry-run", "stage", "sts2f4", str(b)], dict(arm_env("arm-b.env"),
                           FOOL_OPS_DIR=str(self.ops), COLAB=str(self.colab)))
        self.assertNotEqual(rc, 0); self.assertIn("ASCENSION_MIX is set", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(b)], self.env())
        self.assertEqual(rc, 0, out); self.assertNotIn("ASCENSION_MIX", out)


    def test_stage_writes_base_tol_only_when_set(self):
        def bundle(name, smoke_text):
            b = self.d / f"{name}.tar.gz"
            src = self.d / ("src-" + name) / name / "fool"; src.mkdir(parents=True)
            (src / "fool_chain.sh").write_text("#!/bin/bash\\necho chain\\n")
            (src / "fool_smoke_check.py").write_text(smoke_text)
            with tarfile.open(b, "w:gz") as tf:
                tf.add(src.parent, arcname=name)
            return b
        good = bundle("sts2fool-tol", "tol = float(env.get('BASE_TOL', 0.03))\n")
        old = bundle("sts2fool-old", "tol = 0.03\n")
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)], self.env(BASE_TOL="0.10"))
        self.assertEqual(rc, 0, out); self.assertIn('BASE_TOL="0.10"', out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)], self.env())
        self.assertEqual(rc, 0, out); self.assertNotIn("BASE_TOL", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env(BASE_TOL="0.10"))
        self.assertNotEqual(rc, 0); self.assertIn("BASE_TOL is set", out)

    def test_stage_search_knobs_and_old_bundle_refusal(self):
        def bundle(name, new):
            b = self.d / f"{name}.tar.gz"
            src = self.d / ("src-" + name) / name
            (src / "fool").mkdir(parents=True)
            (src / "fool" / "fool_chain.sh").write_text("SEARCH_FINAL SEARCH_FINAL_GAMES SEARCH_FINAL_S\n")
            if new:
                (src / "fool" / "fool_search_final.py").write_text("# chunk runner\n")
                (src / "wheels").mkdir()
                with zipfile.ZipFile(src / "wheels" / "sts2train_smoke-0.2.0-py3-none-any.whl", "w") as z:
                    z.writestr("sts2train/eval_settings.py", "S1\n")
                    z.writestr("sts2train/fsearch_eval.py", "--fight-search-preset\n")
                    z.writestr("sts2train/fsearch_check.py", "# check\n")
            with tarfile.open(b, "w:gz") as tf:
                tf.add(src, arcname=name)
            return b
        good, old = bundle("sts2fool-search", True), bundle("sts2fool-old-search", False)
        env = self.env(SEARCH_FINAL="S1", SEARCH_FINAL_GAMES="128", SEARCH_FINAL_S="900", AB_SET=C.AB_SET)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)], env)
        self.assertEqual(rc, 0, out)
        for line in ('SEARCH_FINAL="S1"', 'SEARCH_FINAL_GAMES="128"', 'SEARCH_FINAL_S="900"'):
            self.assertIn(line, out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], env)
        self.assertNotEqual(rc, 0)
        self.assertIn("require a new bundle", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env())
        self.assertEqual(rc, 0, out)
        self.assertNotIn('SEARCH_FINAL="', out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)], self.env(SEARCH_FINAL="S2"))
        self.assertNotEqual(rc, 0)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)], self.env(SEARCH_FINAL="S1"))
        self.assertNotEqual(rc, 0)
        self.assertIn("needs AB_SET", out)

    def test_stage_inputs_v3_knob(self):
        def bundle(name, knows):
            b = self.d / f"{name}.tar.gz"
            src = self.d / ("src-" + name) / name / "fool"; src.mkdir(parents=True)
            (src / "fool_chain.sh").write_text("INPUTS_V3=0; EFFECT_COLS=\n" if knows else "echo chain\n")
            (src / "fool_cuda_check.py").write_text("ap.add_argument('--inputs-v3')\n" if knows else "x = 1\n")
            (src / "fool_smoke_check.py").write_text("env.get('INPUTS_V3')\n" if knows else "x = 1\n")
            with tarfile.open(b, "w:gz") as tf:
                tf.add(src.parent, arcname=name)
            return b
        good, old = bundle("sts2fool-v3", True), bundle("sts2fool-old3", False)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)],
                           self.env(INPUTS_V3="1", START_MODE="checkpoint", EFFECT_COLS="541"))
        self.assertEqual(rc, 0, out); self.assertIn('INPUTS_V3="1"', out); self.assertIn('EFFECT_COLS="541"', out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env(INPUTS_V3="1", START_MODE="checkpoint"))
        self.assertNotEqual(rc, 0); self.assertIn("INPUTS_V3=1 but", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)], self.env(INPUTS_V3="1", START_MODE="transplant"))
        self.assertNotEqual(rc, 0); self.assertIn("needs START_MODE=checkpoint", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env(EFFECT_COLS="541"))
        self.assertNotEqual(rc, 0); self.assertIn("EFFECT_COLS is set", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env())
        self.assertEqual(rc, 0, out); self.assertNotIn("INPUTS_V3", out)

    def test_stage_inputs_v4_knob(self):
        def bundle(name, knows):
            b = self.d / f"{name}.tar.gz"
            src = self.d / ("src-" + name) / name / "fool"; src.mkdir(parents=True)
            (src / "fool_chain.sh").write_text("INPUTS_V4=0; EFFECT_COLS=\n" if knows else "echo chain\n")
            (src / "fool_cuda_check.py").write_text("ap.add_argument('--inputs-v4')\n" if knows else "x = 1\n")
            (src / "fool_smoke_check.py").write_text("env.get('INPUTS_V4')\n" if knows else "x = 1\n")
            with tarfile.open(b, "w:gz") as tf:
                tf.add(src.parent, arcname=name)
            return b
        good, old = bundle("sts2fool-v4", True), bundle("sts2fool-old3", False)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)],
                           self.env(INPUTS_V4="1", START_MODE="checkpoint", EFFECT_COLS="541"))
        self.assertEqual(rc, 0, out); self.assertIn('INPUTS_V4="1"', out); self.assertIn('EFFECT_COLS="541"', out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env(INPUTS_V4="1", START_MODE="checkpoint"))
        self.assertNotEqual(rc, 0); self.assertIn("INPUTS_V4=1 but", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)], self.env(INPUTS_V4="1", START_MODE="transplant"))
        self.assertNotEqual(rc, 0); self.assertIn("needs START_MODE=checkpoint", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env(EFFECT_COLS="541"))
        self.assertNotEqual(rc, 0); self.assertIn("EFFECT_COLS is set", out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env())
        self.assertEqual(rc, 0, out); self.assertNotIn("INPUTS_V4", out)

    def test_stage_ref_eval_knobs(self):
        def bundle(name, knows):
            b = self.d / f"{name}.tar.gz"
            src = self.d / ("src-" + name) / name / "fool"; src.mkdir(parents=True)
            (src / "fool_chain.sh").write_text("REF_P=${REF_EVAL:-}; REF_W=${REF_EVAL_AT:-}\n" if knows else "echo\n")
            (src / "fool_common.py").write_text("k = ('REF_EVAL', 'REF_EVAL_AT')\n" if knows else "x = 1\n")
            with tarfile.open(b, "w:gz") as tf:
                tf.add(src.parent, arcname=name)
            return b
        good, old = bundle("sts2fool-r3", True), bundle("sts2fool-oldr", False)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(good)],
                           self.env(REF_EVAL="0.559", REF_EVAL_AT="0.564", EVAL_SET=AB, EVAL_AT_SET=C.A10_SET,
                                    AB_SET=AB2))
        self.assertEqual(rc, 0, out)
        for kv in ('REF_EVAL="0.559"', 'REF_EVAL_AT="0.564"', 'EVAL_SET="fool-a10-ab-s512"',
                   'EVAL_AT_SET="fool-a10-dev-s128"', 'AB_SET="fool-a10-ab2-s512"'):
            self.assertIn(kv, out)
        rc, out = run_prov(["--dry-run", "stage", "sts2f3", str(old)], self.env(REF_EVAL="0.559"))
        self.assertNotEqual(rc, 0); self.assertIn("REF_EVAL / REF_EVAL_AT are set but", out)


class CudaCheckV3Tests(unittest.TestCase):
    """fool_cuda_check.v3_checks with fake model / library objects (no torch)."""
    OUT = ("v3_enemy", "v3_global", "v3_pair")
    BUF = ("enemy_forecast", "enemy_forecast_x", "combat_x")

    class Lin:
        def __init__(self, shape):
            self.weight = type("W", (), {"shape": shape})()

    class Spec:
        def __init__(self, shapes):
            self.shapes = shapes

        def to_json(self):
            return {"shapes": self.shapes}

    def model(self, v3=True, outlets=OUT, shapes=None):
        m = type("M", (), {})()
        m.arch = {"inputs_v2": True, "inputs_effects": True, "inputs_fool": True, "inputs_v3": v3}
        for o in outlets:
            setattr(m, o, self.Lin((8, 4)))
        m.named_parameters = lambda: [(f"{o}.weight", None) for o in outlets] + [("trunk.l1.weight", None)]
        m.spec = self.Spec(shapes or {"enemy_forecast": [5, 30], "enemy_forecast_x": [5, 4], "combat_x": [8]})
        return m

    def check3(self, model, want=True, lib=None):
        out = []
        lib = lib or self.Spec({"enemy_forecast": [5, 30], "enemy_forecast_x": [5, 4], "combat_x": [8]})
        fool_cuda_check.v3_checks(model, lib, want, lambda n, ok, d="", warn=False: out.append((n, ok, warn)),
                                  outlets=self.OUT, buffers=self.BUF)
        return out

    def test_v3_ok(self):
        out = self.check3(self.model())
        self.assertEqual(len(out), 3)
        self.assertTrue(all(ok for _, ok, _ in out), out)

    def test_v3_missing(self):
        self.assertFalse(dict((n, ok) for n, ok, _ in self.check3(self.model(v3=False)))["arch has inputs_v3"])
        out = dict((n, ok) for n, ok, _ in self.check3(self.model(outlets=self.OUT[:2])))
        self.assertFalse(out["inputs-v3 outlets v3_enemy / v3_global / v3_pair in the model"])
        out = dict((n, ok) for n, ok, _ in self.check3(self.model(), lib=self.Spec({"combat_x": [8]})))
        self.assertFalse(out["library has the inputs-v3 buffers (checkpoint shapes)"])

    def test_not_required(self):
        self.assertEqual(self.check3(self.model(v3=False), want=False), [])
        out = self.check3(self.model(), want=False)               # a v3 checkpoint without the knob: warning only
        self.assertEqual(len(out), 1); self.assertFalse(out[0][1]); self.assertTrue(out[0][2])

    def test_dry_run_names_v3(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = fool_cuda_check.main(["ck.pt", "--out", "x.json", "--inputs-v3", "--expect-effect-columns", "541",
                                       "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("inputs v3 REQUIRED", buf.getvalue()); self.assertIn("541 columns", buf.getvalue())

class CudaCheckV4Tests(unittest.TestCase):
    """fool_cuda_check.v4_checks with fake model / library objects (no torch)."""
    OUT = ("v4_hand", "v4_pair", "v4_offer_pair", "v4_relic", "v4_power", "v4_global")
    BUF = ("arrows", "enemy_arrows", "hand_calc", "reward_choices")

    class Lin:
        def __init__(self, shape):
            self.weight = type("W", (), {"shape": shape})()

    class Spec:
        def __init__(self, shapes):
            self.shapes = shapes

        def to_json(self):
            return {"shapes": self.shapes}

    def model(self, v4=True, outlets=OUT, shapes=None):
        m = type("M", (), {})()
        m.arch = {"inputs_v2": True, "inputs_effects": True, "inputs_fool": True, "inputs_v4": v4}
        for o in outlets:
            setattr(m, o, self.Lin((8, 4)))
        m.named_parameters = lambda: [(f"{o}.weight", None) for o in outlets] + [("trunk.l1.weight", None)]
        m.spec = self.Spec(shapes or {"arrows": [10], "enemy_arrows": [6, 2], "hand_calc": [10, 3], "reward_choices": [16, 25]})
        return m

    def check3(self, model, want=True, lib=None):
        out = []
        lib = lib or self.Spec({"arrows": [10], "enemy_arrows": [6, 2], "hand_calc": [10, 3], "reward_choices": [16, 25]})
        fool_cuda_check.v4_checks(model, lib, want, lambda n, ok, d="", warn=False: out.append((n, ok, warn)),
                                  outlets=self.OUT, buffers=self.BUF)
        return out

    def test_v4_ok(self):
        out = self.check3(self.model())
        self.assertEqual(len(out), 3)
        self.assertTrue(all(ok for _, ok, _ in out), out)

    def test_v4_missing(self):
        self.assertFalse(dict((n, ok) for n, ok, _ in self.check3(self.model(v4=False)))["arch has inputs_v4"])
        out = dict((n, ok) for n, ok, _ in self.check3(self.model(outlets=self.OUT[:2])))
        self.assertFalse(out["inputs-v4 outlets v4_hand / v4_pair / v4_offer_pair / v4_relic / v4_power / v4_global in the model"])
        out = dict((n, ok) for n, ok, _ in self.check3(self.model(), lib=self.Spec({"combat_x": [8]})))
        self.assertFalse(out["library has the inputs-v4 buffers (checkpoint shapes)"])

    def test_not_required(self):
        self.assertEqual(self.check3(self.model(v4=False), want=False), [])
        out = self.check3(self.model(), want=False)               # a v4 checkpoint without the knob: warning only
        self.assertEqual(len(out), 1); self.assertFalse(out[0][1]); self.assertTrue(out[0][2])

    def test_dry_run_names_v4(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = fool_cuda_check.main(["ck.pt", "--out", "x.json", "--inputs-v4", "--expect-effect-columns", "541",
                                       "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("inputs v4 REQUIRED", buf.getvalue()); self.assertIn("541 columns", buf.getvalue())


class ArmEnvTests(unittest.TestCase):
    def test_arm_c(self):
        a, c = arm_env(), arm_env("arm-c.env")
        self.assertEqual(c["RUN_NAME"], "fool-a10-03"); self.assertEqual(c["LR_PLAN"], "1e-4:0.67 5e-5:0.33")
        self.assertEqual(float(c["BUDGET_UNITS"]) / float(c["UNITS_PER_HOUR"]), 16.0)
        self.assertEqual((c["STOP_MARGIN_S"], c["FINAL_S"], c["BACKSTOP_MARGIN_S"]), ("1067", "2133", "120"))
        for k in ("STUDENT_BLOB", "STUDENT_SHA256", "ASCENSION", "WARM_U", "WARM_LR", "EVAL_SET", "EVAL_AT_SET",
                  "START_UPDATE", "STUDENT_NAME", "START_MODE"):
            self.assertEqual(c[k], a[k], k)
        self.assertEqual(c["STUDENT_BLOB"], "runs/fool-a0-01/checkpoints/pinned-0005700.pt")
        self.assertEqual((c["ASCENSION"], c["WARM_U"], c["WARM_LR"]), ("10", "20", "1.25e-5"))
        self.assertIn("arm C", c["START_DESC"])
        # every arm-A plan rate doubled
        ra = [float(x.split(":")[0]) for x in a["LR_PLAN"].split()]
        rc = [float(x.split(":")[0]) for x in c["LR_PLAN"].split()]
        self.assertEqual(rc, [2 * r for r in ra])

    def test_arm_b(self):
        a, b = arm_env(), arm_env("arm-b.env")
        self.assertEqual(b["RUN_NAME"], "fool-mix-04"); self.assertEqual(b["ASCENSION_MIX"], "10:0.5,5:0.25,0:0.25")
        self.assertEqual(b["LR_PLAN"], a["LR_PLAN"]); self.assertEqual(float(b["BUDGET_UNITS"]) / 6.75, 12.0)
        self.assertEqual(b["STUDENT_SHA256"], a["STUDENT_SHA256"])


import fool_arms_compare as AC  # noqa: E402

# run 1's collected files (scratchpad, not in the repository): the --local tests on real data skip when absent
R1_DIR = Path(os.environ.get("FOOL_R1_DIR") or "/private/tmp/claude-501/-Users-Aincrad-dev-proj-hack-sts2--claude-"
              "worktrees-ml-training-progress-eval-761de3/a52a0893-3d05-4b8f-870b-d96b6d4af287/scratchpad/night/"
              "foolrun2/data/r1")


def arms_cli(argv):
    buf, err = io.StringIO(), io.StringIO()
    from contextlib import redirect_stderr
    with redirect_stdout(buf), redirect_stderr(err):
        rc = AC.main(argv)
    return rc, buf.getvalue()


class ArmsCompareSyntheticTests(unittest.TestCase):
    """fool_arms_compare on synthetic arms through --local (no bucket): known per-game shifts give known differences."""

    def setUp(self):
        self.a, self.c = Run(), Run()          # reference (arm A) and arm C, same games, same per-seed noise
        for u, m in ((5720, 0.44), (5800, 0.45), (5900, 0.46), (6000, 0.47)):
            self.a.add_eval(u, C.A10_SET, m)
            self.c.add_eval(u, C.A10_SET, m, shift=(lambda i: 0.06) if u == 5800 else (lambda i: 0.02))
        self.a.add_eval(6000, C.A0_SET, 0.75, at=True)
        self.c.add_eval(6000, C.A0_SET, 0.75, at=True, shift=lambda i: -0.01)
        self.a.add_eval(5720, C.A0_SET, 0.75, at=True)          # watch row on arm A only
        # arm C's u6100 is still uploading: 100 of 128 games
        write_eval(self.c.run / "evals" / "u0006100", C.A10_SET, 0.5, seed=6100, n=100)
        with open(self.c.run / "evals.jsonl", "a") as f:
            f.write(json.dumps({"update": 6100, "seedset": C.A10_SET, "progress_mean": 0.5, "dir": "evals/u0006100",
                                "games": 128, "wins": 0}) + "\n")
        self.a.add_eval(6100, C.A10_SET, 0.48)
        for r, lr in ((self.a, "5e-5"), (self.c, "1e-4")):
            C.write_json(r.run / "fool-status.json", {"time": "t", "update": 6123, "updates_per_hour": 190.0,
                                                      "phase": {"name": "M1", "lr": lr}, "units_used_est": 12.5,
                                                      "budget_units": 108.0, "last_row": {"update": 6123, "approx_kl": 0.003,
                                                      "entropy": 0.25, "progress_mean": 0.46, "env_steps_per_s": 7400.0}})
        with open(self.c.run / "alerts.jsonl", "w") as f:
            for rule in ("entropy_floor", "entropy_floor", "approx_kl"):
                f.write(json.dumps({"rule": rule, "update": 6000}) + "\n")
        (self.c.run / "guard.jsonl").write_text(json.dumps({"action": "next_phase", "rule": "drop_from_best",
                                                            "update": 6001}) + "\n")
        self.runs = {"A": self.a.run, "C": self.c.run}

    def test_rows_pooled_best_watch(self):
        r = AC.build(self.runs, "A", last_k=3)
        P = r["primary"]
        self.assertEqual(r["primary_set"], C.A10_SET)
        self.assertEqual([x["update"] for x in P["rows"]], [5720, 5800, 5900, 6000, 6100])
        want = {5720: 0.02, 5800: 0.06, 5900: 0.02, 6000: 0.02}
        for x in P["rows"]:
            p = x["paired_vs_ref"]["C"]
            if x["update"] == 6100:                    # incomplete on C: shown, never paired
                self.assertIsNone(p); self.assertFalse(x["runs"]["C"]["complete"])
                continue
            self.assertAlmostEqual(p["mean"], want[x["update"]], places=6)
            self.assertEqual((p["n"], p["better"]), (128, 128))
            self.assertAlmostEqual(p["lo"], p["hi"], places=5)      # constant shift: zero spread
        q = P["pooled"]["C"]
        self.assertEqual(q["updates"], [5800, 5900, 6000])          # the last 3 COMPLETE common updates
        self.assertAlmostEqual(q["paired"]["mean"], (0.06 + 0.02 + 0.02) / 3, places=6)
        self.assertEqual(AC.build(self.runs, "A", last_k=2)["primary"]["pooled"]["C"]["updates"], [5900, 6000])
        b = P["best_so_far"]
        self.assertEqual((b["A"]["update"], b["C"]["update"]), (6100, 6000))   # C's incomplete u6100 not eligible
        self.assertIn("selection-biased", P["best_note"])
        W = r["watch"][C.A0_SET]
        self.assertEqual([x["update"] for x in W["rows"]], [6000])          # u5720 only on A: no row
        self.assertEqual(r["watch_updates"][C.A0_SET], {"A": [5720, 6000], "C": [6000]})
        self.assertAlmostEqual(W["rows"][0]["paired_vs_ref"]["C"]["mean"], -0.01, places=6)
        s = r["status"]["C"]
        self.assertEqual(s["alerts_by_rule"], {"entropy_floor": 2, "approx_kl": 1})
        self.assertEqual((len(s["guard"]), s["lr_phase"], s["units_used_est"]), (1, "1e-4", 12.5))
        self.assertTrue(any("u6100" in w for w in r["warnings"]))
        # vs own start: same per-seed noise as the baseline written by Run() (seed 0) is not assumed; just paired n
        self.assertEqual(s["vs_start"]["update"], 6000); self.assertEqual(s["vs_start"]["paired"]["n"], 128)

    def test_cli_json_and_text(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "cmp.json"
            rc, txt = arms_cli(["A", "C", "--local", f"A={self.a.run}", "--local", f"C={self.c.run}", "--json", str(out),
                                "--cache", str(Path(t) / "cache")])
            self.assertEqual(rc, 0)
            self.assertFalse((Path(t) / "cache").exists())          # --local never touches the cache or the bucket
            j = json.loads(out.read_text())
            self.assertEqual(j["reference"], "A"); self.assertEqual(j["fetch"], [])
            for k in ("a. per update", "b. pooled over the last 3", "c. newest state", "watch set fool-a0-dev-s128",
                      "+0.0333", "selection-biased", "entropy_floor 2", "M1 (lr 1e-4)"):
                self.assertIn(k, txt)

    def test_cli_errors(self):
        with self.assertRaises(SystemExit):
            arms_cli(["A"])
        with self.assertRaises(SystemExit):
            arms_cli(["A", "C", "--local", "A"])

    def test_fetch_is_read_only(self):
        """The gsutil commands: rsync from gs://.../runs/<RUN> into the local cache, never -d, never a gs:// target."""
        calls = []
        orig = AC.gsutil
        AC.gsutil = lambda args, timeout=900: calls.append(args) or 0
        try:
            with tempfile.TemporaryDirectory() as t:
                AC.fetch("fool-a10-02", Path(t))
        finally:
            AC.gsutil = orig
        self.assertEqual(len(calls), 3)                            # top files, metrics fallback (no status), evals
        for a in calls:
            self.assertIn("rsync", a); self.assertNotIn("-d", a)
            self.assertTrue(a[-2].startswith("gs://") and "/runs/fool-a10-02" in a[-2])
            self.assertFalse(a[-1].startswith("gs://"))
        import re
        x = re.compile(AC.EVAL_EXCLUDE)
        for p in ("u0005800/games/FOOL-D1A10FO001.summary.json", "u0005700/greedy-off/games/FOOL-X.summary.json",
                  "baseline/a10/games/FOOL-X.summary.json"):
            self.assertIsNone(x.match(p), p)
        for p in ("u0005800/report.json", "final/ab-final/games/FOOL-X.summary.json", "u0005800/games/x.jsonl"):
            self.assertIsNotNone(x.match(p), p)


@unittest.skipUnless((R1_DIR / "evals.jsonl").is_file(), f"run 1's files not at {R1_DIR}")
class ArmsCompareRun1Tests(unittest.TestCase):
    """Run 1's real files through --local: itself gives exactly 0; a copy with one evaluation perturbed gives the
    expected difference; the vs-start number equals run 1's own fool-status.json."""

    def test_self_zero(self):
        r = AC.build({"r1": R1_DIR, "r1b": R1_DIR}, "r1", last_k=3)
        rows = r["primary"]["rows"]
        self.assertEqual(r["primary_set"], C.A0_SET); self.assertEqual(len(rows), 15)
        for x in rows + r["watch"][C.A10_SET]["rows"]:
            p = x["paired_vs_ref"]["r1b"]
            self.assertEqual((p["mean"], p["lo"], p["hi"], p["n"], p["same"]), (0.0, 0.0, 0.0, 128, 128))
        self.assertEqual(r["primary"]["pooled"]["r1b"]["paired"]["mean"], 0.0)
        self.assertEqual(r["primary"]["pooled"]["r1b"]["updates"], [5600, 5700, 5800])
        own = C.read_json(R1_DIR / "fool-status.json")["evals"]["a0"]["paired_vs_start"]
        mine = r["status"]["r1"]["vs_start"]["paired"]
        for k in ("mean", "lo", "hi"):
            self.assertAlmostEqual(mine[k], own[k], places=6)

    def test_perturbed_copy(self):
        with tempfile.TemporaryDirectory() as t:
            cp = Path(t) / "r1p"
            (cp / "evals").mkdir(parents=True)
            shutil.copy(R1_DIR / "evals.jsonl", cp / "evals.jsonl")
            for d in (R1_DIR / "evals").iterdir():
                if d.name != "u0005800":
                    os.symlink(d, cp / "evals" / d.name)
            src, dst = R1_DIR / "evals" / "u0005800" / "games", cp / "evals" / "u0005800" / "games"
            dst.mkdir(parents=True)
            tot = 0.0
            for f in sorted(src.glob("*.summary.json")):
                s = json.loads(f.read_text())
                if s["progress"] >= 0.05:
                    s["progress"] -= 0.05
                    tot -= 0.05
                (dst / f.name).write_text(json.dumps(s))
            exp = tot / 128
            self.assertLess(exp, -0.04)
            r = AC.build({"r1": R1_DIR, "r1p": cp}, "r1", last_k=3)
            by_u = {x["update"]: x["paired_vs_ref"]["r1p"] for x in r["primary"]["rows"]}
            self.assertAlmostEqual(by_u[5800]["mean"], exp, places=9)
            self.assertEqual(by_u[5700]["mean"], 0.0)
            self.assertAlmostEqual(r["primary"]["pooled"]["r1p"]["paired"]["mean"], exp / 3, places=9)
            self.assertEqual(r["primary"]["best_so_far"]["r1p"]["update"], 5200)


if __name__ == "__main__":
    warnings.simplefilter("ignore", ResourceWarning)
    unittest.main(verbosity=1)
