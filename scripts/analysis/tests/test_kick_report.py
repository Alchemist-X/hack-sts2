"""Tests of scripts/analysis/kick_report.py (stdlib unittest; `python3 -I tests/test_kick_report.py` or pytest)."""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import kick_report as KR  # noqa: E402

TOOL = os.path.join(os.path.dirname(HERE), "kick_report.py")


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        if isinstance(obj, list):
            f.write("".join(json.dumps(r) + "\n" for r in obj))
        elif isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f)


def load(path, js=True):
    with open(path) as f:
        return json.load(f) if js else f.read()


def report(progress, acts, causes=None, seeds=None):
    seeds = seeds or [f"S-{i}" for i in range(len(progress))]
    games = [{"seed": s, "progress": p, "act": a, "result": "loss", "cause": (causes or ["X"])[i % len(causes or ["X"])]}
             for i, (s, p, a) in enumerate(zip(seeds, progress, acts))]
    m = statistics.fmean(progress)
    return {"headline": {"games": len(games), "progress_mean": m, "progress_ci95": [m - 0.01, m + 0.01], "wins": 0,
                         "act_reached": {"1": acts.count(1), "2": acts.count(2), "3": acts.count(3)}},
            "games": games, "policy": "nn:x.pt"}


def synth_run(root, complete=True):
    run = os.path.join(root, "k20-kick")
    hold, anneal = 100, 200
    metrics = []
    for u in range(1, 1001):
        coef = 1.0 if u <= hold else max(0.0, 1.0 - (u - hold) / anneal)
        r = {"update": u, "env_steps": u * 131072, "wall_s": u * 20.0, "session": 1 + u // 400,
             "time": "2026-11-12T10:00:00+00:00" if u == 1000 else "2026-11-12T00:00:00+00:00",
             "t_total_s": 20.0, "t_env_s": 8.0, "t_infer_s": 4.0, "t_update_s": 7.0, "t_ckpt_s": 0.1,
             "fresh_progress_mean": 0.30 + 0.0001 * u, "gpu_mem_peak_mb": 30000.0}
        if u <= hold + anneal:
            r.update(kick_coef=coef, kick_kl=1.0 / u, kick_agree=min(0.9, 0.3 + u / 500))
        metrics.append(r)
    write(os.path.join(run, "metrics.jsonl"), metrics)
    evals = [{"update": u, "seedset": "silent-a10-dev-v1", "mode": "greedy-off", "eval_at": True,
              "progress_mean": 0.30 + 0.0002 * u, "progress_ci95": [0, 1], "act_reached": {"1": 64, "2": 64},
              "wins": 0, "games": 128} for u in range(100, 1001, 100)]
    evals.append({"update": 500, "seedset": "silent-a10-v1", "progress_mean": 0.99})   # a non-dev row: ignored
    write(os.path.join(run, "evals.jsonl"), evals)
    write(os.path.join(run, "status.json"), {"update": 1000, "env_steps": 131072000, "wall_s": 20000.0,
                                              "state": "finished", "stop_reason": "max_hours", "params": 19700000})
    write(os.path.join(run, "config.json"), {"config": {"kick_coef": 0.0, "teacher": None}})
    write(os.path.join(run, "line.env"), 'KICK_COEF=1.0\nKICK_VALUE_COEF=0.5\nKICK_HOLD=100\nKICK_ANNEAL="200"\n'
                                         "DEADLINE_EPOCH=1762945200\nTEACHER=/content/sts2/teacher/pinned-0013164.pt\n")
    n = 16
    t_prog = [0.40 + 0.01 * (i % 4) for i in range(n)]
    s_prog = [p + 0.02 for p in t_prog]
    s_prog[0] -= 0.04  # one worse game
    acts_t = [1 + i % 2 for i in range(n)]
    acts_s = [2] * n
    F = os.path.join(run, "evals", "final")
    write(os.path.join(F, "teacher-ab512", "report.json"), report(t_prog, acts_t))
    write(os.path.join(F, "student-ab512", "report.json"),
          report(s_prog, acts_s, causes=["BOSS_A", "BOSS_A", "ELITE_B", "HALLWAY"]))
    write(os.path.join(F, "teacher-dev128", "report.json"), report([0.46] * 8, [2] * 8))
    if complete:
        write(os.path.join(F, "student-dev128", "report.json"), report([0.47] * 8, [2] * 8))
    return run, t_prog, s_prog


class TestStats(unittest.TestCase):
    def test_t975(self):
        self.assertAlmostEqual(KR.t975(127), 1.978815, places=4)
        self.assertAlmostEqual(KR.t975(15), 2.131450, places=3)
        self.assertAlmostEqual(KR.t975(511), 1.9646, places=3)

    def test_ols_exact_line(self):
        f = KR.ols([0, 1, 2, 3], [1.0, 1.5, 2.0, 2.5])
        self.assertAlmostEqual(f["slope"], 0.5)
        self.assertAlmostEqual(f["ci95"][0], 0.5)
        self.assertIsNone(KR.ols([1, 2], [1, 2]))


class TestReport(unittest.TestCase):
    def test_full_run(self):
        with tempfile.TemporaryDirectory() as d:
            run, t_prog, s_prog = synth_run(d)
            out = os.path.join(d, "final")
            p = subprocess.run([sys.executable, "-I", TOOL, run, "--out", out], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            S = load(os.path.join(out, "summary.json"))
            md = load(os.path.join(out, "summary.md"), js=False)
        self.assertEqual(S["status"]["status"], "complete", S["status"])
        T = S["totals"]
        self.assertEqual(T["updates"], 1000)
        self.assertAlmostEqual(T["wall_hours"], 20000 / 3600)
        self.assertAlmostEqual(T["updates_per_hour"], 180.0)
        self.assertAlmostEqual(T["time_split_s"]["t_env_s"]["mean"], 8.0)
        self.assertEqual(T["gpu_memory_last_row"], {"gpu_mem_peak_mb": 30000.0})
        I = S["imitation"]
        self.assertEqual(I["kick_end_update"], 300)
        self.assertEqual(I["params"]["hold"], 100)
        self.assertEqual(I["params"]["anneal"], 200)
        self.assertEqual(I["schedule_as_run"]["last_update_with_coef_above_0"], 299)
        ups = [q["update"] for q in I["kick_points"]]
        self.assertEqual(ups[0], 1)
        self.assertIn(100, ups)
        self.assertEqual(ups[-1], 300)
        # teacher dev-128 0.46: first periodic eval >= 0.45 is 0.30 + 0.0002 u >= 0.45 -> u = 750 -> eval at u800
        self.assertEqual(I["first_update_dev128_within_0.01_of_teacher"], 800)
        self.assertEqual(len(S["dev128_series"]), 10)
        P = S["final"]["ab512"]["paired_student_minus_teacher"]
        d_ = [s - t for s, t in zip(s_prog, t_prog)]
        self.assertEqual(P["n_pairs"], 16)
        self.assertAlmostEqual(P["delta_mean"], statistics.fmean(d_))
        self.assertEqual(P["worse"], 1)
        self.assertAlmostEqual(P["act_delta_mean"], 0.5)
        self.assertLess(P["ci95"][0], P["delta_mean"])
        tr = S["trend"]
        self.assertAlmostEqual(tr["dev128"]["slope_per_1000"], 0.2, places=6)        # 0.0002 per update
        self.assertEqual(tr["dev128"]["n_points"], 7)                                 # u400..u1000 (after u300)
        self.assertAlmostEqual(tr["training"]["slope_per_1000"], 0.1, places=3)
        self.assertEqual(tr["training"]["metric"], "fresh_progress_mean")
        deaths = S["deaths_student_ab512"]
        self.assertEqual(deaths[0]["cause"], "BOSS_A")
        self.assertEqual(deaths[0]["games"], 8)
        self.assertIn("0.03", S["verdict"])
        self.assertIn("学生", md)
        self.assertIn("ab-512", md)

    def test_partial_run(self):
        with tempfile.TemporaryDirectory() as d:
            run, _, _ = synth_run(d, complete=False)
            S = KR.build(run)
        self.assertEqual(S["status"]["status"], "partial")
        self.assertTrue(any("student dev-128" in r for r in S["status"]["reasons"]))
        self.assertEqual(S["final"]["dev128"]["paired_student_minus_teacher"], KR.NA)
        self.assertIsInstance(S["final"]["ab512"]["paired_student_minus_teacher"], dict)

    def test_empty_and_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            run = os.path.join(d, "empty")
            os.makedirs(run)
            out = os.path.join(d, "o1")
            self.assertEqual(KR.main([run, "--out", out]), 0)
            S = load(os.path.join(out, "summary.json"))
            self.assertEqual(S["status"]["status"], "partial")
            self.assertEqual(S["trend"]["dev128"], KR.NA)
            self.assertEqual(S["deaths_student_ab512"], KR.NA)
            self.assertEqual(S["imitation"]["kick_points"], KR.NA)
            self.assertIn(KR.NA, load(os.path.join(out, "summary.md"), js=False))
            # malformed inputs: garbage lines, a list as status.json, a report without games
            run2 = os.path.join(d, "bad")
            write(os.path.join(run2, "metrics.jsonl"), 'not json\n{"update": 3, "t_total_s": "x"}\n[1,2]\n')
            write(os.path.join(run2, "status.json"), "[1, 2]")
            write(os.path.join(run2, "evals.jsonl"), "{broken\n")
            write(os.path.join(run2, "evals", "final", "student-ab512", "report.json"), {"headline": {}})
            write(os.path.join(run2, "line.env"), "# comment\nKICK_HOLD=abc\n")
            self.assertEqual(KR.main([run2, "--out", os.path.join(d, "o2")]), 0)
            # review findings: a list as headline, a string update in evals, mixed str / int updates in metrics
            run3 = os.path.join(d, "bad3")
            write(os.path.join(run3, "metrics.jsonl"), '{"update": "7"}\n{"update": 3}\n{"update": "x"}\n')
            write(os.path.join(run3, "evals.jsonl"), '{"update": "u100", "seedset": "silent-a10-dev-v1", "eval_at": true}\n'
                  '{"update": "200", "seedset": "silent-a10-dev-v1", "eval_at": true, "progress_mean": 0.4}\n')
            write(os.path.join(run3, "evals", "final", "student-ab512", "report.json"), {"headline": [1, 2], "games": []})
            out3 = os.path.join(d, "o3")
            self.assertEqual(KR.main([run3, "--out", out3]), 0)
            self.assertEqual([p["update"] for p in load(os.path.join(out3, "summary.json"))["dev128_series"]], [200])
            # a failure inside build() still leaves both summary files
            orig = KR.build
            try:
                KR.build = lambda run: (_ for _ in ()).throw(RuntimeError("boom"))
                out4 = os.path.join(d, "o4")
                self.assertEqual(KR.main([run3, "--out", out4]), 0)
                self.assertIn("boom", load(os.path.join(out4, "summary.md"), js=False))
                self.assertEqual(load(os.path.join(out4, "summary.json"))["status"]["status"], "partial")
            finally:
                KR.build = orig


ORIG = os.environ.get("KICK_REPORT_ORIG", os.path.join(os.path.dirname(HERE), "orig", "kick_report.py"))
# run a copy of the script with time.gmtime frozen, so generated_at is the same in two runs
FROZEN = ("import sys, time, runpy; t = time.gmtime(0); time.gmtime = lambda *a: t; sys.argv = sys.argv[1:]; "
          "runpy.run_path(sys.argv[0], run_name='__main__')")


def run_frozen(tool, run, out):
    p = subprocess.run([sys.executable, "-I", "-c", FROZEN, tool, run, "--out", out], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    with open(os.path.join(out, "summary.md"), "rb") as f, open(os.path.join(out, "summary.json"), "rb") as g:
        return f.read(), g.read()


class TestOperatorNote(unittest.TestCase):
    NOTE = "第 900 次更新处回退并降低学习率：\n- 回退到 u900 的检查点\n- 学习率减半"

    def test_note_present(self):
        with tempfile.TemporaryDirectory() as d:
            run, _, _ = synth_run(d)
            write(os.path.join(run, "operator-note.md"), "\n\n" + self.NOTE + "\n\n  \n")
            out = os.path.join(d, "o")
            self.assertEqual(KR.main([run, "--out", out]), 0)
            S = load(os.path.join(out, "summary.json"))
            md = load(os.path.join(out, "summary.md"), js=False)
        self.assertEqual(S["operator_note"], self.NOTE)
        self.assertIn("## 运行中的调整\n\n" + self.NOTE + "\n\n## 名词说明", md)
        self.assertLess(md.index("## 结论"), md.index("## 运行中的调整"))

    def test_unreadable_note(self):
        with tempfile.TemporaryDirectory() as d:
            run, _, _ = synth_run(d)
            with open(os.path.join(run, "operator-note.md"), "wb") as f:
                f.write(b"\xff\xfe bad utf-8 \xc3")
            out = os.path.join(d, "o")
            self.assertEqual(KR.main([run, "--out", out]), 0)
            S = load(os.path.join(out, "summary.json"))
            md = load(os.path.join(out, "summary.md"), js=False)
        self.assertNotIn("operator_note", S)
        self.assertNotIn("## 运行中的调整", md)
        self.assertIn("（operator-note.md 无法读取）\n\n## 名词说明", md)

    @unittest.skipUnless(os.path.exists(ORIG), "original kick_report.py not found")
    def test_note_absent_or_blank_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as d:
            run, _, _ = synth_run(d)
            ref = run_frozen(ORIG, run, os.path.join(d, "ref"))
            self.assertEqual(run_frozen(TOOL, run, os.path.join(d, "new")), ref)
            write(os.path.join(run, "operator-note.md"), " \n\n\t\n")
            self.assertEqual(run_frozen(TOOL, run, os.path.join(d, "blank")), ref)


if __name__ == "__main__":
    unittest.main()
