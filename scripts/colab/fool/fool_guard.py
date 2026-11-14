#!/usr/bin/env python3
"""fool_guard.py RUN --line-env FILE [--now EPOCH] [--dry-run]   (VM side; fool_chain.sh calls it every minute)

The stop rules of the Fool run, decided on the VM from the run's own files (nothing depends on a laptop). Prints ONE
line of JSON: {"action": A, "rule": R, "reason": "..."} and, for every action other than "ok", appends the same row
(with time and update) to RUN/guard.jsonl. State that must survive restarts lives in RUN/guard_state.json.

Actions, checked in this order (the first that applies wins):
  hard_stop      now >= hard end of the unit budget (created + BUDGET_UNITS / UNITS_PER_HOUR h - STOP_MARGIN_S): the
                 chain stops everything and ends at once (the final stage had its own budget before this)
  stop_training  now >= training deadline (hard end - FINAL_S): go to the final stage
  next_phase     first non-finite loss (alerts.jsonl rule loss_not_finite, or a metrics row with a non-finite loss /
  stop_training  approx_kl / grad_norm): resume from the last checkpoint at the next, lower learning rate; the second one
                 ends training
  stop_training  regression against the start: the last two periodic evaluations on fool-a0-dev-s128 (or the last two
                 fixed-endpoint evaluations on fool-a10-dev-s128), both at least REG_GRACE_U updates after the start,
                 each have a paired per-seed difference against the start's own evaluation (same seeds, same bundle,
                 same device) whose 95 % t interval lies entirely below 0 and whose mean is at most -REG_MIN_DROP
  restart        throughput collapse: the median env_steps_per_s of the last 10 rows of the current session is under
  stop_training  COLLAPSE_FRAC (0.4) of the reference (median of rows 15..45 of the first session that has 45 rows);
                 the first collapse restarts the session (fresh env pool), the second ends training
  next_phase     drop from the best: the last two periodic fool-a0 evaluations of the current learning-rate phase are each
                 more than DROP (0.03) below the best evaluation so far AND each is significantly below it paired on the
                 same seeds (95 % interval entirely below 0): the learning rate goes down a step early (k20's lesson:
                 the level only held and rose at lower rates); in the last phase this ends training
  ok             none of the above

RUN/phase.json (written by the chain): {"name", "lr", "start_update", "index", "last"}. Thresholds come from line.env
(REG_GRACE_U 150, REG_MIN_DROP 0.01, DROP 0.03, COLLAPSE_FRAC 0.4) and the baselines from RUN/evals/baseline/{a0,a10}.
--dry-run: the same decision, but nothing is written (guard.jsonl / guard_state.json untouched).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fool_common as C  # noqa: E402

NONFINITE_FIELDS = ("loss", "policy_loss", "value_loss", "approx_kl", "grad_norm", "entropy")


def _median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def decide(run: Path, env: dict, now: float, state: dict) -> dict:
    """The decision (pure function of the files, `now` and `state`; mutates `state` for what must be remembered)."""
    b = C.budget(env)
    handled = set(state.get("handled", []))
    phase = C.read_json(run / "phase.json", {}) or {}
    p_start = int(phase.get("start_update") or 0)
    last_phase = bool(phase.get("last"))
    start_u = int(env.get("START_UPDATE", C.START_UPDATE))

    def act(action, rule, reason, key=None):
        if key:
            handled.add(key)
        state["handled"] = sorted(handled)
        return {"action": action, "rule": rule, "reason": reason}

    if b["created"] and now >= b["hard_end"]:
        return act("hard_stop", "budget", f"unit budget: hard end {b['hard_end']} reached "
                   f"(about {C.units_used(env, now):.1f} of {b['budget_units']:g} units)")
    if b["created"] and now >= b["train_deadline"]:
        return act("stop_training", "deadline", "training deadline reached (final stage next)")

    # ---- non-finite loss
    bad = []
    for r in C.read_jsonl(run / "alerts.jsonl"):
        if r.get("rule") == "loss_not_finite":
            bad.append(int(r.get("update") or 0))
    metrics = C.read_jsonl(run / "metrics.jsonl")
    for r in metrics:
        for f in NONFINITE_FIELDS:
            v = r.get(f)
            if v is not None and C.num(v) is not None and not math.isfinite(C.num(v)):
                bad.append(int(r.get("update") or 0))
                break
    new_bad = sorted({u for u in bad if f"nan:{u}" not in handled})
    if new_bad:
        u = new_bad[-1]
        for x in new_bad:
            handled.add(f"nan:{x}")
        state["nan_events"] = int(state.get("nan_events", 0)) + 1
        if state["nan_events"] >= 2 or last_phase:
            return act("stop_training", "nonfinite", f"non-finite loss at update {u} (event {state['nan_events']})")
        return act("next_phase", "nonfinite", f"non-finite loss at update {u}: lower learning rate from the last "
                   "checkpoint")

    # ---- regression against the start
    grace = int(env.get("REG_GRACE_U", 150))
    for tag, sset, at in (("a0", C.A0_SET, False), ("a10", C.A10_SET, True)):
        base = C.game_progress(run / "evals" / "baseline" / tag)
        if not base:
            continue
        rows = [r for r in C.eval_rows(run, sset, eval_at=at) if int(r.get("update") or 0) >= start_u + grace]
        if len(rows) < 2:
            continue
        last2 = rows[-2:]
        prs = [C.paired(C.game_progress(C.eval_dir_of(run, r)), base) for r in last2]
        min_drop = float(env.get("REG_MIN_DROP", 0.01))
        if all(p is not None and p["n"] >= 32 and p["hi"] < 0 and p["mean"] <= -min_drop for p in prs):
            key = f"reg:{tag}:{last2[-1]['update']}"
            if key not in handled:
                return act("stop_training", "regression_vs_start",
                           f"{sset}: updates {last2[0]['update']} and {last2[1]['update']} both below the start "
                           f"(paired {prs[0]['mean']:+.4f} [{prs[0]['lo']:+.4f}, {prs[0]['hi']:+.4f}] and "
                           f"{prs[1]['mean']:+.4f} [{prs[1]['lo']:+.4f}, {prs[1]['hi']:+.4f}])", key)

    # ---- throughput collapse
    frac = float(env.get("COLLAPSE_FRAC", 0.4))
    by_s = {}
    for r in metrics:
        if C.finite(r.get("env_steps_per_s")) and r.get("session") is not None:
            by_s.setdefault(r["session"], []).append(float(r["env_steps_per_s"]))
    if state.get("sps_ref") is None:
        for s in sorted(by_s, key=lambda x: (str(type(x)), x)):
            if len(by_s[s]) >= 45:
                state["sps_ref"] = _median(by_s[s][15:45])
                state["sps_ref_session"] = s
                break
    ref = state.get("sps_ref")
    if ref and by_s:
        cur = max(by_s, key=lambda x: (str(type(x)), x))
        xs = by_s[cur][15:]
        if len(xs) >= 10:
            med = _median(xs[-10:])
            key = f"collapse:{cur}"
            if med < frac * ref and key not in handled:
                state["collapses"] = int(state.get("collapses", 0)) + 1
                why = f"env steps/s {med:.0f} < {frac:g} x reference {ref:.0f} (session {cur})"
                if state["collapses"] >= 2:
                    return act("stop_training", "throughput_collapse", why + ": second collapse", key)
                return act("restart", "throughput_collapse", why + ": restarting the session", key)

    # ---- drop from the best (paired) inside the current phase
    drop = float(env.get("DROP", 0.03))
    rows = C.eval_rows(run, C.A0_SET, eval_at=False)
    if len(rows) >= 3:
        best = max(rows, key=lambda r: C.num(r["progress_mean"]))
        cur = [r for r in rows if int(r.get("update") or 0) > p_start and r is not best]
        if len(cur) >= 2:
            last2 = cur[-2:]
            bg = C.game_progress(C.eval_dir_of(run, best))
            ok_drop = True
            for r in last2:
                if C.num(r["progress_mean"]) >= C.num(best["progress_mean"]) - drop:
                    ok_drop = False
                    break
                p = C.paired(C.game_progress(C.eval_dir_of(run, r)), bg)
                if p is None or p["n"] < 32 or p["hi"] >= 0:
                    ok_drop = False
                    break
            key = f"drop:{phase.get('name', '?')}:{last2[-1]['update']}"
            if ok_drop and key not in handled and not any(h.startswith(f"drop:{phase.get('name', '?')}:")
                                                          for h in handled):
                why = (f"{C.A0_SET}: updates {last2[0]['update']} / {last2[1]['update']} at "
                       f"{C.num(last2[0]['progress_mean']):.4f} / {C.num(last2[1]['progress_mean']):.4f}, best "
                       f"{C.num(best['progress_mean']):.4f} at {best['update']}")
                if last_phase:
                    return act("stop_training", "drop_from_best", why + " (last phase)", key)
                return act("next_phase", "drop_from_best", why + ": next, lower learning rate", key)

    state["handled"] = sorted(handled)
    return {"action": "ok", "rule": "", "reason": ""}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("run")
    ap.add_argument("--line-env", required=True)
    ap.add_argument("--now", type=float, default=None)
    ap.add_argument("--dry-run", action="store_true", help="decide only; write nothing")
    a = ap.parse_args(argv)
    run = Path(a.run)
    env = C.read_env(a.line_env)
    now = a.now if a.now is not None else time.time()
    sp = run / "guard_state.json"
    state = C.read_json(sp, {}) or {}
    try:
        d = decide(run, env, now, state)
    except Exception as e:      # a guard bug must never stop a run by itself
        d = {"action": "ok", "rule": "guard_error", "reason": f"{type(e).__name__}: {e}"}
    if not a.dry_run:
        C.write_json(sp, state)
        if d["action"] != "ok":
            st = C.read_json(run / "status.json", {}) or {}
            row = dict(d, time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), update=st.get("update"))
            with open(run / "guard.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps(d, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
