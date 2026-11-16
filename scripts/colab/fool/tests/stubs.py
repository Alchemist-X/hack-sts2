#!/usr/bin/env python3
"""Stand-ins for the stub test of fool_chain.sh (no torch, no GPU, no bucket):
  stubs.py train RUN THREADS ENVS FLAGS...   the trainer (run_train.sh + sts2train train)
  stubs.py ev SUBCOMMAND ARGS...             `python3 -m sts2train.cli` (transplant-*, eval, compare)
  stubs.py cuda CHECKPOINT --out F ...       fool_cuda_check.py
Knobs (environment): STUB_N (updates per session without --max-updates, 40), STUB_SLEEP (s per update, 0.01),
STUB_SLOPE (eval progress per update, +0.0002), STUB_STEP (a constant
shift of eval progress after update 4450, 0), STUB_NAN ("U1 U2": a non-finite loss at these updates, once each),
STUB_COLLAPSE_AT (env steps/s drop to 20 % from this update on), STUB_CUDA_OK (1), STUB_EV_HANG (1 = transplant
hangs), STUB_CALLS (file: one line per trainer session), STUB_CUDA_V3 (1: with --inputs-v3 the CUDA check reports the
inputs-v3 assertions; 0 = an old check that does not know them), STUB_EI_ROWS (with --ei: the EI metrics in each
row; ok, nosearch, nolabel or noimitation).
With --inputs-v3 on its command line the trainer stub records v3=1, writes arch inputs_v3 and the v3 monitor keys."""
import json
import os
import random
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

A0, A10, AB, AB2 = "fool-a0-dev-s128", "fool-a10-dev-s128", "fool-a10-ab-s512", "fool-a10-ab2-s512"
SEED_PREFIX = {A0: "D1A0FO", A10: "D1A10FO", AB: "E1A10FA", AB2: "F1A10FB"}


def n_games(seedset: str) -> int:
    """Games of a seed set by its name's -s<N> suffix (fool-a10-ab-s512 -> 512), else 128."""
    m = re.search(r"-s(\d+)$", seedset or "")
    return int(m.group(1)) if m else 128


def progress_for(u: int) -> float:
    step = float(os.environ.get("STUB_STEP", "0")) if u > 4450 else 0.0
    return 0.366 + float(os.environ.get("STUB_SLOPE", "0.0002")) * (u - 4440) + step


def write_eval(d: Path, seedset: str, mean: float, seed: int):
    tag = SEED_PREFIX.get(seedset, "D1A10FO")
    base = mean if seedset == A0 else mean - 0.104
    n = n_games(seedset)
    (d / "games").mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    raw = [random.Random(1000 + i).uniform(-0.15, 0.15) + rng.uniform(-0.03, 0.03) for i in range(n)]
    c = sum(raw) / n
    for i in range(n):
        p = max(0.0, min(1.0, base + raw[i] - c))
        (d / "games" / f"FOOL-{tag}{i + 1:03d}.summary.json").write_text(json.dumps(
            {"key": f"FOOL-{tag}{i + 1:03d}", "progress": p, "result": "loss", "act": 1 if p < 0.36 else 2,
             "boss_entry": [{"act": 1, "boss": "X", "floor": 17, "hp": 50, "max_hp": 70}], "fights": [],
             "replayable": True}))
    (d / "report.json").write_text(json.dumps({"headline": {"progress_mean": base, "games": n}}))
    return base


def flag(args, name, default=None):
    v = default
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            v = args[i + 1]
    return v


def train(argv):
    run, args = Path(argv[0]), argv[3:]
    (run / "checkpoints").mkdir(parents=True, exist_ok=True)
    print("== python3 -m sts2train.cli train --out %s --resume auto (stub)" % run, flush=True)
    calls = os.environ.get("STUB_CALLS")
    ei = False
    for arg in args:
        if arg == "--ei":
            ei = True
        elif arg == "--no-ei":
            ei = False
    mu = int(flag(args, "--max-updates", "0"))
    lr = flag(args, "--lr")
    if calls:
        with open(calls, "a") as f:
            f.write(f"run={run.name} mu={mu} lr={lr} compile={flag(args, '--compile')} mh={flag(args, '--max-hours')} "
                    f"asc={flag(args, '--ascension')} ev={flag(args, '--eval-seedset')} at={flag(args, '--eval-at-seedset')} "
                    f"v3={int('--inputs-v3' in args)} v4={int('--inputs-v4' in args)} ei={int(ei)}\n")
    st = {}
    try:
        st = json.load(open(run / "status.json"))
    except Exception:
        pass
    u0 = int(st.get("update") or 0)
    if not u0:
        ns = [int(re.sub(r"\D", "", p.name)) for p in (run / "checkpoints").glob("ckpt-*.pt")]
        u0 = max(ns) if ns else 0
    cfgp = run / "config.json"
    cfg = json.load(open(cfgp)) if cfgp.exists() else {"sessions": []}
    dev, comp = flag(args, "--device", "cpu"), flag(args, "--compile", "default")
    for k in range(len(args)):          # the last --compile wins
        if args[k] == "--compile":
            comp = args[k + 1]
    cfg["config"] = {"characters": ["FOOL"], "ascension": int(flag(args, "--ascension", "0")), "device": dev,
                     "compile": comp, "ei": ei}
    v3 = "--inputs-v3" in args
    v4 = "--inputs-v4" in args
    cfg["arch"] = {"inputs_v2": True, "inputs_effects": True, "inputs_fool": True, "inputs_v3": v3, "inputs_v4": v4}
    cfg["sessions"].append({"update_start": u0, "device": dev, "amp": True, "compile": comp})
    sess = len(cfg["sessions"])
    json.dump(cfg, open(cfgp, "w"))
    if comp != "off":
        with open(run / "train.log", "a") as f:
            f.write("compiled minibatch update vs eager: loss 1 vs 1 OK\n")
    target = mu if mu > 0 else u0 + int(os.environ.get("STUB_N", "40"))
    ee, ea = int(flag(args, "--eval-every", "0")), int(flag(args, "--eval-at-every", "0"))
    rules = flag(args, "--alert-rules", "") or ""
    cmd = flag(args, "--alert-cmd")
    nan_set = {int(x) for x in os.environ.get("STUB_NAN", "").split()}
    fired_p = run.parent / (run.name + ".stub_nan_fired")
    fired = set(int(x) for x in fired_p.read_text().split()) if fired_p.exists() else set()
    coll = int(os.environ.get("STUB_COLLAPSE_AT", "0") or 0)
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__("flag", True))
    u = u0
    for u in range(u0 + 1, target + 1):
        time.sleep(float(os.environ.get("STUB_SLEEP", "0.01")))
        nan = u in nan_set and u not in fired
        row = {"update": u, "session": sess, "env_steps_per_s": 200.0 if (coll and u >= coll) else 1000.0,
               "loss": float("nan") if nan else 0.01, "approx_kl": 0.002, "grad_norm": 1.0, "entropy": 0.3,
               "t_total_s": 17.0, "wall_s": 17.0 * u, "lr": float(lr or 0), "progress_mean": progress_for(u),
               "inputs.fool_hand.ablate_kl": 1e-7 * (u - 4440), "inputs.v2_static.ablate_kl": 1e-6,
               "upd.in.fool_hand.delta_norm": 1e-4, "by_type.combat.entropy": 0.3, "sys.load1": 1.0}
        if ei:      # STUB_EI_ROWS: ok (default), nosearch, nolabel, noimitation
            mode = os.environ.get("STUB_EI_ROWS", "ok")
            row.update(ei_searched=0 if mode == "nosearch" else 3, ei_accepted=0 if mode in ("nosearch", "nolabel") else 1,
                       ei_active_step_share=0.0 if mode != "ok" else 0.5, ei_imitation_kl=0.01 if mode == "ok" else None,
                       ei_independent_gain=0.02, ei_independent_gain_se=0.01, ei_independent_gain_n=u - u0,
                       ei_gate_off=False, ei_search_share=0.3)
        if v4:
            for o in ("v4_hand", "v4_pair", "v4_offer_pair", "v4_relic", "v4_power", "v4_global"):
                row[f"inputs.{o}.ablate_kl"], row[f"upd.in.{o}.grad_norm"] = 1e-7, 0.1
        if v3:
            for o in ("v3_enemy", "v3_global", "v3_pair"):
                row[f"inputs.{o}.ablate_kl"], row[f"upd.in.{o}.grad_norm"] = 1e-7, 0.1
        with open(run / "metrics.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
        if u == u0 + 1 and "stage0_probe" in rules:
            a = {"rule": "stage0_probe", "key": "", "update": u, "message": "probe"}
            with open(run / "alerts.jsonl", "a") as f:
                f.write(json.dumps(a) + "\n")
            if cmd:
                subprocess.run(shlex.split(cmd), input=json.dumps(a), text=True, capture_output=True, timeout=30)
        if nan:
            fired.add(u)
            fired_p.write_text(" ".join(map(str, sorted(fired))))
            with open(run / "alerts.jsonl", "a") as f:
                f.write(json.dumps({"rule": "loss_not_finite", "update": u}) + "\n")
            print("FloatingPointError: --alert-stop-on-nan: non-finite metrics at update %d" % u, flush=True)
            sys.exit(1)
        evs = []
        if ee and u % ee == 0:
            d = f"evals/u{u:07d}"
            evs.append({"update": u, "seedset": flag(args, "--eval-seedset"), "dir": d,
                        "games": n_games(flag(args, "--eval-seedset")), "wins": 0,
                        "progress_mean": write_eval(run / d, flag(args, "--eval-seedset"), progress_for(u), u),
                        "seconds": 1.0})
        if ea and u % ea == 0:
            d = f"evals/u{u:07d}/greedy-off"
            (run / "checkpoints" / f"pinned-{u:07d}.pt").write_text("x")
            evs.append({"update": u, "seedset": flag(args, "--eval-at-seedset"), "dir": d,
                        "games": n_games(flag(args, "--eval-at-seedset")), "wins": 0,
                        "eval_at": True, "mode": "greedy-off", "checkpoint": f"checkpoints/pinned-{u:07d}.pt",
                        "progress_mean": write_eval(run / d, flag(args, "--eval-at-seedset"), progress_for(u), u)})
        with open(run / "evals.jsonl", "a") as f:
            for e in evs:
                f.write(json.dumps(e) + "\n")
        (run / "checkpoints" / f"ckpt-{u:07d}.pt").write_text("x")
        if u % 50 == 0:
            (run / "checkpoints" / "best.pt").write_text(str(u))
        json.dump({"update": u, "state": "running"}, open(run / "status.json", "w"))
        if stop["flag"]:
            print("stub: SIGTERM: checkpoint and exit 0", flush=True)
            break
    json.dump({"update": u, "state": "finished"}, open(run / "status.json", "w"))
    return 0


def ev(argv):
    sub, args = argv[0], argv[1:]
    if sub.startswith("transplant-"):
        if os.environ.get("STUB_EV_HANG") == "1":
            parent = os.getppid()
            while os.getppid() == parent:
                time.sleep(0.1)
            return 124
        out = flag(args, "--out")
        Path(out).write_bytes(Path(args[0]).read_bytes() + sub.encode())
        return 0
    if sub == "eval":
        ck, out, s = flag(args, "--checkpoint"), Path(flag(args, "--out")), flag(args, "--seedset")
        m = re.search(r"(\d{7})", Path(ck).name)
        u = int(m.group(1)) if m else 4440
        if Path(ck).name == "best.pt":
            u = int(Path(ck).read_text() or 4440)
        write_eval(out, s, progress_for(u), u)
        games = [{"character": "FOOL", "seed": f"{SEED_PREFIX.get(s, 'D1A10FO')}{i + 1:03d}"}
                 for i in range(n_games(s))]
        (out / "config.json").write_text(json.dumps(dict(
            checkpoint=ck, weights_hash="stub", greedy=True, loop_breaker=dict(mode="off"),
            limits=dict(macros=["rest", "shop", "prompt"]),
            seedset=dict(name=s, ascension=10, content="ported_only", games=games))))
        return 0
    if sub == "compare":
        j = flag(args, "--json")
        if j:
            Path(j).write_text("{}")
        print("stub compare", args[:2])
        return 0
    return 2


def cuda(argv):
    out = flag(argv, "--out")
    ok = os.environ.get("STUB_CUDA_OK", "1") == "1"
    checks = []
    if "--inputs-v3" in argv and os.environ.get("STUB_CUDA_V3", "1") == "1":
        checks = [{"check": n, "ok": True, "warn_only": False, "detail": "stub"} for n in (
            "arch has inputs_v3", "inputs-v3 outlets v3_enemy / v3_global / v3_pair in the model",
            "library has the inputs-v3 buffers (checkpoint shapes)")]
    if "--inputs-v4" in argv and os.environ.get("STUB_CUDA_V4", "1") == "1":
        checks += [{"check": n, "ok": True, "warn_only": False, "detail": "stub"} for n in (
            "arch has inputs_v4", "inputs-v4 outlets v4_hand / v4_pair / v4_offer_pair / v4_relic / v4_power / v4_global in the model",
            "library has the inputs-v4 buffers (checkpoint shapes)")]
    if os.environ.get("STUB_CUDA_ARGS"):
        with open(os.environ["STUB_CUDA_ARGS"], "a") as f:
            f.write(" ".join(argv) + "\n")
    Path(out).write_text(json.dumps({"ok": ok, "weights_hash": "stub", "checks": checks}, indent=1))
    return 0 if ok else 1


def search_check(argv):
    ok = os.environ.get("STUB_SEARCH_CHECK_OK", "1") == "1"
    Path(flag(argv, "--out")).write_text(json.dumps(dict(ok=ok, preset=flag(argv, "--preset"),
                                                          device=flag(argv, "--device"))))
    return 0 if ok else 1


def search(argv):
    out = Path(flag(argv, "--out"))
    baseline = out.parents[2] / "ab-final"
    run = out.parents[4]
    assert (run / "final" / "summary.md").exists(), "normal summary must precede search"
    assert (baseline / "report.json").exists()
    cfg = json.loads((baseline / "config.json").read_text())
    assert flag(argv, "--macros") == "rest,shop,prompt"
    assert flag(argv, "--fight-search-preset") == "S1"
    if out.name == "001":
        mode = os.environ.get("STUB_SEARCH_SECOND", "ok")
        if mode == "fail":
            return 1
        if mode == "timeout":
            time.sleep(30)
    out.mkdir(parents=True, exist_ok=True)
    (out / "games").mkdir(exist_ok=True)
    ss = json.loads(Path(flag(argv, "--seedset")).read_text())
    cfg.update(seedset=ss, eval_setting=dict(setting="S", preset="S1"))
    for game in ss["games"]:
        key = f"{game['character']}-{game['seed']}"
        s = json.loads((baseline / "games" / f"{key}.summary.json").read_text())
        s["progress"] += 0.01
        (out / "games" / f"{key}.summary.json").write_text(json.dumps(s))
    (out / "config.json").write_text(json.dumps(cfg))
    (out / "report.json").write_text(json.dumps(dict(headline=dict(replayable=len(ss["games"])))))
    (out / "fsearch_report.json").write_text(json.dumps(dict(preset="S1")))
    return 0


def ei_check(argv):
    out = Path(flag(argv, "--out"))
    out.parent.mkdir(parents=True, exist_ok=True)
    ok = os.environ.get("STUB_EI_OK", "1") == "1"
    result = dict(ok=ok, masked_step=ok, device=flag(argv, "--device"),
                  settings=json.loads(flag(argv, "--settings")), searched=2, labels=1,
                  seconds_per_searched_state=.123, first_imitation_loss=.01, replay_resume=True)
    out.write_text(json.dumps(result))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit({"train": train, "ev": ev, "cuda": cuda, "search": search, "search-check": search_check, "ei-check": ei_check}[sys.argv[1]](sys.argv[2:]))
