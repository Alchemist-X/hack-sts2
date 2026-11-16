#!/usr/bin/env python3
"""fool_status.py RUN --line-env FILE [--stage NAME] [--print] [--dry-run]   (VM side; the chain runs it every few minutes)

Writes RUN/fool-status.json (machine-readable) and RUN/fool-status.txt (a few plain lines) describing where the run
stands: stage and learning-rate phase, update, updates per hour, the estimated units spent and left, the deadlines, the
last training row (sampled progress, approx_kl, entropy, env steps/s), the last evaluations on both in-training sets (EVAL_SET periodic, EVAL_AT_SET watch) with
the paired difference against the start, the alert and guard counts with the latest ones, and how much the network uses
the Fool inputs (ablation KL). The chain uploads both files with kick_upload.py, so the bucket always holds a status
that the VM itself wrote. --print also prints the text; --dry-run prints and writes nothing.
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fool_common as C  # noqa: E402


def _t(epoch) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(epoch)) if epoch else "?"


def build(run: Path, env: dict, now: float, stage: str | None = None) -> dict:
    b = C.budget(env)
    st = C.read_json(run / "status.json", {}) or {}
    phase = C.read_json(run / "phase.json", {}) or {}
    metrics = C.read_jsonl(run / "metrics.jsonl")
    last = metrics[-1] if metrics else {}
    # updates per hour over the last hour of rows
    rate = None
    walled = [r for r in metrics if C.num(r.get("wall_s")) is not None]      # trainer wall clock (all sessions)
    if len(walled) >= 2:
        w1 = C.num(walled[-1]["wall_s"])
        tail = [r for r in walled if w1 - C.num(r["wall_s"]) <= 3600]
        if len(tail) >= 2 and w1 > C.num(tail[0]["wall_s"]):
            rate = (len(tail) - 1) / ((w1 - C.num(tail[0]["wall_s"])) / 3600)
    evals = {}
    for st_ in C.run_sets(env):
        tag, sset, at = st_["tag"], st_["seedset"], st_["eval_at"]
        rows = C.eval_rows(run, sset, eval_at=at)
        base = C.game_progress(run / "evals" / "baseline" / tag)
        e = {"n": len(rows), "baseline": (C.eval_overview(run / "evals" / "baseline" / tag) or {}).get("mean")}
        if rows:
            r = rows[-1]
            p = C.paired(C.game_progress(C.eval_dir_of(run, r)), base) if base else None
            best = max(rows, key=lambda x: C.num(x["progress_mean"]))
            e.update(last_update=r.get("update"), last=C.num(r["progress_mean"]), wins=r.get("wins"),
                     paired_vs_start=p, best=C.num(best["progress_mean"]), best_update=best.get("update"),
                     series=[[x.get("update"), round(C.num(x["progress_mean"]), 4)] for x in rows])
        e.update(seedset=sset, role="periodic" if st_["primary"] else "watch")
        evals[tag] = e
    alerts = C.read_jsonl(run / "alerts.jsonl")
    guard = C.read_jsonl(run / "guard.jsonl")
    fool_inputs = {k[len("inputs."):-len(".ablate_kl")]: v for r in metrics[-60:] for k, v in r.items()
                   if k.startswith("inputs.fool_") and k.endswith(".ablate_kl")}
    return {
        "time": _t(now), "epoch": int(now), "stage": stage or env.get("STAGE") or "?",
        "phase": phase, "update": st.get("update"), "trainer_state": st.get("state"),
        "updates_per_hour": round(rate, 1) if rate else None,
        "units_used_est": round(C.units_used(env, now), 1), "budget_units": b["budget_units"],
        "units_per_hour_assumed": b["units_per_hour"], "train_deadline": _t(b["train_deadline"]),
        "hard_end": _t(b["hard_end"]), "money_end": _t(b["money_end"]),
        "last_row": {k: last.get(k) for k in ("update", "lr", "progress_mean", "approx_kl", "entropy",
                                              "explained_variance", "env_steps_per_s", "t_total_s", "loss")},
        "expert_iteration": {k: v for k, v in last.items() if k.startswith("ei_")},
        "evals": evals, "alerts": {"n": len(alerts), "last": alerts[-3:]},
        "guard": {"n": len(guard), "last": guard[-3:]}, "fool_inputs_ablate_kl": fool_inputs,
    }


def _num(v) -> str:
    """A metric for the text lines: "—" when missing or not a number (an old trainer does not log it)."""
    x = C.num(v)
    if x is None or not math.isfinite(x):
        return "—"
    return f"{x:.4g}"


def text(s: dict) -> str:
    L = [f"Fool run status at {s['time']}: stage {s['stage']}, phase {s['phase'].get('name', '-')} "
         f"(lr {s['phase'].get('lr', '-')}), update {s['update']}, {s['updates_per_hour'] or '?'} updates/h",
         f"units: about {s['units_used_est']} of {s['budget_units']:g} used (assumed {s['units_per_hour_assumed']}/h); "
         f"training ends {s['train_deadline']}, chain ends {s['hard_end']}"]
    lr = s["last_row"]
    if lr.get("update") is not None:
        L.append(f"last row u{lr['update']}: sampled progress {lr.get('progress_mean')}, approx_kl {lr.get('approx_kl')}, "
                 f"entropy {lr.get('entropy')}, env steps/s {lr.get('env_steps_per_s')}")
    if s.get("expert_iteration"):
        ei = s["expert_iteration"]
        L.append(f"EI labels/update {ei.get('ei_accepted')}, acceptance {ei.get('ei_acceptance')}, "
                 f"network agreement {ei.get('ei_search_network_agreement')}, "
                 f"audit agreement {ei.get('ei_audit_agreement')}, time share {ei.get('ei_search_share')}")
        v = _num
        gate = "—" if ei.get("ei_gate_off") is None else ("CLOSED" if ei.get("ei_gate_off") else "open")
        L.append(f"EI gain {v(ei.get('ei_independent_gain'))} +- {v(ei.get('ei_independent_gain_se'))} over "
                 f"{v(ei.get('ei_independent_gain_n'))} audited labels, gate {gate}; gradient ratio "
                 f"{v(ei.get('ei_gradient_norm_ratio'))} scale {v(ei.get('ei_gradient_scale'))}, imitation KL "
                 f"{v(ei.get('ei_imitation_kl'))}, label move {v(ei.get('ei_label_move'))}, combat policy KL "
                 f"{v(ei.get('ei_probe_policy_kl_combat'))}, dropped roots {v(ei.get('ei_dropped_roots'))}, "
                 f"search share {v(ei.get('ei_search_share'))}, PPO updates/h {v(ei.get('ei_ppo_updates_per_hour'))}")
    for tag, e in s["evals"].items():
        name = f"{tag} ({e['seedset']}, {e['role']})" if e.get("seedset") else tag
        if e.get("n"):
            p = e.get("paired_vs_start") or {}
            ps = (f"paired vs start {p['mean']:+.4f} [{p['lo']:+.4f}, {p['hi']:+.4f}] on {p['n']} games" if p
                  else "no paired baseline")
            L.append(f"{name}: last u{e['last_update']} {e['last']:.4f} (start {e.get('baseline')}), {ps}; best "
                     f"{e['best']:.4f} at u{e['best_update']}; {e['n']} evals")
        else:
            L.append(f"{name}: no in-training evaluation yet (start {e.get('baseline')})")
    L.append(f"alerts {s['alerts']['n']}, guard actions {s['guard']['n']}"
             + (f"; last guard: {s['guard']['last'][-1].get('action')} {s['guard']['last'][-1].get('reason')}"
                if s["guard"]["last"] else ""))
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--line-env", required=True)
    ap.add_argument("--stage")
    ap.add_argument("--print", dest="show", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    run = Path(a.run)
    s = build(run, C.read_env(a.line_env), time.time(), a.stage)
    t = text(s)
    if not a.dry_run:
        C.write_json(run / "fool-status.json", s)
        (run / "fool-status.txt").write_text(t, encoding="utf-8")
    if a.show or a.dry_run:
        sys.stdout.write(t)
    return 0


if __name__ == "__main__":
    sys.exit(main())
