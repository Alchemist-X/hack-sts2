#!/usr/bin/env python3
"""Unit tests of the Fool run's Python helpers (standard library only, no torch):
    python3 -I scripts/colab/fool/tests/test_fool_py.py
Covers fool_common (budget, paired, Wilson, eval overview), fool_guard (every rule and its order, state across calls),
fool_alert_push (dry-run path), fool_status, fool_smoke_check (pass and typical failures) and fool_report (Chinese
summary on synthetic data and on missing data)."""
from __future__ import annotations

import io
import json
import math
import random
import sys
import tempfile
import unittest
import warnings
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fool_alert_push  # noqa: E402
import fool_common as C  # noqa: E402
import fool_guard  # noqa: E402
import fool_report  # noqa: E402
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

    def test_small_drop_is_ok(self):
        r = Run()
        r.add_rows(4441, 5000)
        r.add_eval(4600, C.A0_SET, 0.45)
        r.phase("M1", 4650)
        r.add_eval(4700, C.A0_SET, 0.43)
        r.add_eval(4800, C.A0_SET, 0.43)
        self.assertEqual(r.decide()[0]["action"], "ok")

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
        self.assertIn("a0: last u4600", fool_status.text(s))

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

    def test_fail_baseline_off(self):
        r, sm = self.make()
        write_eval(r.run / "evals" / "baseline" / "a0", C.A0_SET, 0.30)      # 0.066 off the CPU reference
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertFalse(res["pass"])
        self.assertIn("baseline_a0", [c["check"] for c in res["checks"] if not c["ok"]])

    def test_fail_alert_not_uploaded(self):
        r, sm = self.make()
        (sm / "alerts-pushed.jsonl").write_text(json.dumps({"rule": "stage0_probe", "pushed": "failed: x"}) + "\n")
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW, "cuda", "default", False)
        self.assertIn("alert", [c["check"] for c in res["checks"] if not c["ok"]])

    def test_fail_too_slow(self):
        r, sm = self.make()
        res = fool_smoke_check.check(sm, r.run, env_for(created=NOW - 1800), NOW + 8 * 3600, "cuda", "default", False)
        self.assertIn("throughput", [c["check"] for c in res["checks"] if not c["ok"]])


if __name__ == "__main__":
    warnings.simplefilter("ignore", ResourceWarning)
    unittest.main(verbosity=1)
