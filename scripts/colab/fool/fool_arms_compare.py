#!/usr/bin/env python3
"""fool_arms_compare.py REF RUN [RUN ...] [--cache DIR] [--local RUN=DIR] [--last K] [--json OUT] [--set SEEDSET]
                        [--no-fetch]      (Mac side, read-only; standard library + the gsutil CLI)

Compares training arms that start from the same checkpoint and evaluate the same fixed games at the same update numbers
(run 2: fool-a10-02 = arm A, fool-a10-03 = arm C, fool-mix-04 = arm B). The first run named is the reference.

Data: for each run not given with --local, the Mac's gsutil login copies from gs://$BUCKET/runs/<RUN>/ into
CACHE/<RUN>/ (gsutil rsync: only what is missing or changed is downloaded; the bucket is only read, nothing is ever
deleted locally): evals.jsonl, fool-status.json (the VM's own status: update, rate, phase, last training row, unit
estimate; metrics.jsonl is fetched only when that file is missing), phase.json, guard.jsonl, alerts.jsonl, and the
per-game results (games/*.summary.json) of every in-training evaluation (evals/u<update>/..., both seed sets) and of the
start (evals/baseline/<tag>). --local RUN=DIR reads RUN from DIR instead (tests, or run 1's collected files);
--no-fetch reads the cache as it is.

Prints
  a. one row per update number that at least two runs evaluated on the primary seed set (the periodic set; default:
     the reference's, fool-a10-dev-s128 in run 2): mean progress and wins per run, and for each other run the paired
     difference against the reference on the same games with a 95 % interval;
  b. the pooled comparison over the last K update numbers both runs have: per game the mean over those K evaluations,
     then the paired difference (the number to decide on); the best-so-far of each run as a side note (selected on the
     same games: selection-biased);
  c. each run's newest state side by side (from fool-status.json), the paired difference of its newest evaluation
     against its own start, alerts by rule, guard actions, and the watch set (fool-a0-dev-s128) rows;
  d. --json OUT: everything above as JSON (for charts).
An evaluation whose games are not all present yet (an upload in progress) is shown but left out of every paired number.

Paired intervals: fool_common.paired, the method of the runs' own status and report (fool_status.py, fool_report.py):
per-game difference over the common game keys, mean +- t(0.975, n-1) * sd / sqrt(n), t quantile by the Cornish-Fisher
expansion (fool_common.t_quantile, as alerts.py).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fool_common as C  # noqa: E402

BUCKET = os.environ.get("BUCKET") or "gomoku-zero-20260816-ai-sts2train"
DEFAULT_CACHE = ("/private/tmp/claude-501/-Users-Aincrad-dev-proj-hack-sts2--claude-worktrees-ml-training-progress-"
                 "eval-761de3/a52a0893-3d05-4b8f-870b-d96b6d4af287/scratchpad/night/arms/cmp")
TOP_FILES = ("evals.jsonl", "fool-status.json", "phase.json", "guard.jsonl", "alerts.jsonl")
# under evals/: only per-game summaries of in-training evaluations (u<update>/games, u<update>/<mode>/games) and of the
# start (baseline/<tag>/games); everything else (reports, final/, A/B sets) is excluded
EVAL_EXCLUDE = r"^(?!(u\d+/([^/]+/)?games|baseline/[^/]+/games)/[^/]+\.summary\.json$).*$"


def _exclude_top(names) -> str:
    return r"^(?!(" + "|".join(n.replace(".", r"\.") for n in names) + r")$).*$"


def gsutil(args: list[str], timeout: int = 900) -> int:
    cmd = [os.environ.get("GSUTIL", "gsutil")] + args
    try:
        p = subprocess.run(cmd, timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if p.returncode != 0:          # gsutil's crcmod warning on every rsync is noise; show stderr only on failure
            print(f"[fetch] gsutil rc {p.returncode}: " + "\n".join(p.stderr.strip().splitlines()[-5:]), file=sys.stderr)
        return p.returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"[fetch] {' '.join(cmd[:4])} ...: {type(e).__name__}", file=sys.stderr)
        return 1


def _count(d: Path) -> int:
    return sum(1 for _ in d.rglob("*") if _.is_file()) if d.is_dir() else 0


def fetch(run: str, cache: Path) -> dict:
    """Bucket -> CACHE/RUN (read-only on the bucket: the destination is always a local directory, no -d)."""
    dst = (cache / run).resolve()
    assert "://" not in str(dst)
    dst.mkdir(parents=True, exist_ok=True)
    src = f"gs://{BUCKET}/runs/{run}"
    before = _count(dst)
    t0 = time.time()
    rc1 = gsutil(["-m", "-q", "rsync", "-x", _exclude_top(TOP_FILES), src, str(dst)])
    rc_m = None
    if not (dst / "fool-status.json").is_file():          # older runs: compute the status from the metrics instead
        rc_m = gsutil(["-q", "rsync", "-x", _exclude_top(["metrics.jsonl"]), src, str(dst)])
    (dst / "evals").mkdir(exist_ok=True)
    rc2 = gsutil(["-m", "-q", "rsync", "-r", "-x", EVAL_EXCLUDE, src + "/evals", str(dst / "evals")])
    return {"run": run, "dir": str(dst), "rc": [rc1, rc2] + ([rc_m] if rc_m is not None else []),
            "new_files": _count(dst) - before, "seconds": round(time.time() - t0, 1)}


# ------------------------------------------------------------------------------------------------ reading a run
def eval_dir(run_dir: Path, row: dict):
    d = C.eval_dir_of(run_dir, row)
    if d is not None and not d.is_dir() and os.path.isabs(str(row.get("dir"))) and "/evals/" in str(row.get("dir")):
        d = run_dir / ("evals/" + str(row["dir"]).split("/evals/", 1)[1])     # a VM path: map into this copy
    return d


def primary_set(run_dir: Path) -> str | None:
    """The periodic (not eval_at) seed set with the most rows: the run's primary curve."""
    cnt = {}
    for r in C.read_jsonl(run_dir / "evals.jsonl"):
        if not r.get("eval_at") and not r.get("error") and r.get("seedset"):
            cnt[r["seedset"]] = cnt.get(r["seedset"], 0) + 1
    return max(cnt, key=lambda s: (cnt[s], s)) if cnt else None


def watch_sets(run_dir: Path, primary: str) -> list[str]:
    return sorted({r["seedset"] for r in C.read_jsonl(run_dir / "evals.jsonl")
                   if r.get("seedset") and r["seedset"] != primary and not r.get("error")})


def evals_of(run_dir: Path, seedset: str) -> dict:
    """{update: {mean, wins, games_expected, games (key -> progress), complete}} of one seed set (both kinds of row)."""
    out = {}
    for r in C.eval_rows(run_dir, seedset):
        g = C.game_progress(eval_dir(run_dir, r))
        exp = int(r.get("games") or 0) or None
        out[int(r["update"])] = {"mean": C.num(r["progress_mean"]), "wins": r.get("wins"), "games_expected": exp,
                                 "games_found": len(g), "complete": bool(g) and (exp is None or len(g) >= exp),
                                 "games": g}
    return out


def status_of(run_dir: Path) -> dict:
    s = C.read_json(run_dir / "fool-status.json")
    src = "fool-status.json"
    if not isinstance(s, dict):
        import fool_status                                # noqa: E402  (fallback: compute it from metrics.jsonl)
        s = fool_status.build(run_dir, {}, time.time())
        s["units_used_est"] = None
        src = "metrics.jsonl"
    alerts = C.read_jsonl(run_dir / "alerts.jsonl")
    by_rule = {}
    for a in alerts:
        by_rule[a.get("rule")] = by_rule.get(a.get("rule"), 0) + 1
    guard = [{k: g.get(k) for k in ("time", "update", "action", "rule", "reason")}
             for g in C.read_jsonl(run_dir / "guard.jsonl")]
    lr = s.get("last_row") or {}
    ph = s.get("phase") or C.read_json(run_dir / "phase.json", {}) or {}
    return {"source": src, "status_time": s.get("time"), "update": s.get("update"), "trainer_state": s.get("trainer_state"),
            "updates_per_hour": s.get("updates_per_hour"), "phase": ph.get("name"), "lr_phase": ph.get("lr"),
            "lr_row": lr.get("lr"), "last_row_update": lr.get("update"), "approx_kl": lr.get("approx_kl"),
            "entropy": lr.get("entropy"), "sampled_progress": lr.get("progress_mean"),
            "env_steps_per_s": lr.get("env_steps_per_s"), "units_used_est": s.get("units_used_est"),
            "budget_units": s.get("budget_units"), "alerts_by_rule": by_rule, "alerts_n": len(alerts),
            "guard": guard}


# ------------------------------------------------------------------------------------------------ comparisons
def pooled(evs: list[dict]) -> dict:
    """Per game key the mean over several evaluations (keys present in all of them)."""
    keys = set(evs[0]["games"])
    for e in evs[1:]:
        keys &= set(e["games"])
    return {k: sum(e["games"][k] for e in evs) / len(evs) for k in keys}


def _rnd(p):
    return p             # full precision, so the numbers equal fool_status.py's exactly


def compare(runs: dict, ref: str, seedset: str, last_k: int) -> dict:
    """runs: {name: run_dir}. Sections a and b on `seedset`."""
    ev = {n: evals_of(d, seedset) for n, d in runs.items()}
    others = [n for n in runs if n != ref]
    ups = sorted(u for u in set().union(*[set(e) for e in ev.values()])
                 if sum(u in e for e in ev.values()) >= 2)
    rows = []
    for u in ups:
        row = {"update": u, "runs": {}, "paired_vs_ref": {}}
        for n in runs:
            e = ev[n].get(u)
            row["runs"][n] = None if e is None else {"mean": e["mean"], "wins": e["wins"], "complete": e["complete"],
                                                     "games_found": e["games_found"]}
        r0 = ev[ref].get(u)
        for n in others:
            e = ev[n].get(u)
            row["paired_vs_ref"][n] = (_rnd(C.paired(e["games"], r0["games"]))
                                       if e and r0 and e["complete"] and r0["complete"] else None)
        rows.append(row)
    pool, best = {}, {}
    for n in others:
        common = sorted(u for u in ev[n] if u in ev[ref] and ev[n][u]["complete"] and ev[ref][u]["complete"])
        sel = common[-last_k:] if last_k > 0 else []
        if sel:
            a, b = pooled([ev[n][u] for u in sel]), pooled([ev[ref][u] for u in sel])
            pool[n] = {"updates": sel, "k": len(sel), "mean_run": sum(a.values()) / len(a) if a else None,
                       "mean_ref": sum(b.values()) / len(b) if b else None, "paired": _rnd(C.paired(a, b))}
        else:
            pool[n] = {"updates": [], "k": 0, "mean_run": None, "mean_ref": None, "paired": None}
    for n in runs:
        done = [u for u in ev[n] if ev[n][u]["complete"] and ev[n][u]["mean"] is not None]
        bu = max(done, key=lambda u: (ev[n][u]["mean"], -u)) if done else None
        best[n] = {"update": bu, "mean": ev[n][bu]["mean"] if bu is not None else None}
    for n in others:
        bn, br = best[n]["update"], best[ref]["update"]
        best[n]["paired_vs_ref_best"] = (_rnd(C.paired(ev[n][bn]["games"], ev[ref][br]["games"]))
                                         if bn is not None and br is not None else None)
    return {"seedset": seedset, "rows": rows, "pooled": pool, "best_so_far": best,
            "best_note": "selection-biased: each run's best is chosen on these same games"}


def vs_start(run_dir: Path, seedset: str) -> dict | None:
    """The run's newest complete evaluation on `seedset` against its own start (evals/baseline/<tag>), paired."""
    base = C.game_progress(run_dir / "evals" / "baseline" / C.set_tag(seedset))
    ev = evals_of(run_dir, seedset)
    done = [u for u in sorted(ev) if ev[u]["complete"]]
    if not base or not done:
        return {"baseline_games": len(base), "update": done[-1] if done else None, "paired": None}
    return {"baseline_games": len(base), "baseline_mean": sum(base.values()) / len(base), "update": done[-1],
            "paired": _rnd(C.paired(ev[done[-1]]["games"], base))}


def build(runs: dict, ref: str, last_k: int = 3, seedset: str | None = None) -> dict:
    p = seedset or primary_set(runs[ref])
    res = {"generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "reference": ref, "runs": list(runs),
           "primary_set": p, "last_k": last_k,
           "method": "fool_common.paired: per-game paired difference over common game keys, mean +- t(0.975, n-1)*sd/sqrt(n), "
                     "t quantile by Cornish-Fisher (same as fool_status.py / fool_report.py)",
           "warnings": []}
    for n, d in runs.items():
        q = primary_set(d)
        if q and p and q != p:
            res["warnings"].append(f"{n}: primary set {q} differs from {p}; compared on {p}")
    res["primary"] = compare(runs, ref, p, last_k) if p else None
    ws = sorted(set().union(*[set(watch_sets(d, p)) for d in runs.values()])) if p else []
    res["watch"] = {s: compare(runs, ref, s, last_k) for s in ws}
    res["watch_updates"] = {s: {n: sorted(evals_of(d, s)) for n, d in runs.items()} for s in ws}
    res["status"] = {n: status_of(d) for n, d in runs.items()}
    for n, d in runs.items():
        res["status"][n]["vs_start"] = vs_start(d, p) if p else None
    for n, d in runs.items():
        inc = [u for u, e in evals_of(d, p).items() if not e["complete"]] if p else []
        if inc:
            res["warnings"].append(f"{n}: evaluations with games missing (left out of paired numbers): "
                                   + ", ".join(f"u{u}" for u in inc))
    return res


# ------------------------------------------------------------------------------------------------ text
def _f(x, nd=4, sign=False):
    if x is None:
        return "-"
    return f"{x:+.{nd}f}" if sign else f"{x:.{nd}f}"


def _p(p):
    return "-" if not p else f"{p['mean']:+.4f} [{p['lo']:+.4f}, {p['hi']:+.4f}] n={p['n']} b/w/s {p['better']}/{p['worse']}/{p['same']}"


def _g(x):
    if x is None:
        return "-"
    if isinstance(x, float):
        return f"{x:.4g}"
    return str(x)


def table_rows(cmp_: dict, runs: list[str], ref: str) -> list[str]:
    L = []
    hdr = "update  " + "  ".join(f"{n:>22}" for n in runs) + "".join(f"  {n + ' - ' + ref:>58}" for n in runs if n != ref)
    L.append(hdr)
    for r in cmp_["rows"]:
        cells = []
        for n in runs:
            e = r["runs"][n]
            cells.append(f"{'-':>22}" if e is None else
                         f"{_f(e['mean']) + ' w' + str(e['wins']) + ('' if e['complete'] else ' (part)'):>22}")
        diffs = [f"  {_p(r['paired_vs_ref'][n]):>58}" for n in runs if n != ref]
        L.append(f"u{r['update']:<6} " + "  ".join(cells) + "".join(diffs))
    return L


def text(res: dict) -> str:
    runs, ref = res["runs"], res["reference"]
    L = [f"Arms comparison at {res['generated']}; reference {ref}; primary set {res['primary_set']}; "
         f"paired 95% intervals: {res['method']}"]
    for w in res["warnings"]:
        L.append(f"warning: {w}")
    P = res["primary"]
    if not P:
        L.append("no evaluations on any primary set yet")
        return "\n".join(L) + "\n"
    L += ["", f"a. per update on {P['seedset']} (mean progress, wins; paired difference against {ref}):"]
    L += table_rows(P, runs, ref) if P["rows"] else ["  no update evaluated by two runs yet"]
    L += ["", f"b. pooled over the last {res['last_k']} common updates (per game mean over those evaluations, then paired):"]
    for n in runs:
        if n == ref:
            continue
        q = P["pooled"][n]
        if q["k"]:
            L.append(f"  {n} - {ref}: {_p(q['paired'])}   ({n} {_f(q['mean_run'])} vs {ref} {_f(q['mean_ref'])}; "
                     f"updates {', '.join('u' + str(u) for u in q['updates'])}"
                     + (f"; only {q['k']} of {res['last_k']} available" if q["k"] < res["last_k"] else "") + ")")
        else:
            L.append(f"  {n} - {ref}: no common complete evaluation yet")
    bs = P["best_so_far"]
    L.append("  side note, best so far (" + P["best_note"] + "): "
             + "; ".join(f"{n} {_f(bs[n]['mean'])} at u{bs[n]['update']}" for n in runs))
    for n in runs:
        if n != ref and bs[n].get("paired_vs_ref_best"):
            L.append(f"    best {n} - best {ref}: {_p(bs[n]['paired_vs_ref_best'])}")
    L += ["", "c. newest state of each run:"]
    keys = [("status time", "status_time"), ("trainer state", "trainer_state"), ("update", "update"),
            ("updates per hour", "updates_per_hour"), ("lr phase", None), ("approx_kl", "approx_kl"),
            ("entropy", "entropy"), ("sampled progress", "sampled_progress"), ("env steps/s", "env_steps_per_s"),
            ("units used (run est.)", None), ("vs own start", None), ("alerts by rule", None), ("guard actions", None)]
    grid = []
    for label, k in keys:
        cells = []
        for n in runs:
            s = res["status"][n]
            if k:
                v = _g(s.get(k))
            elif label == "lr phase":
                v = f"{s.get('phase') or '-'} (lr {s.get('lr_phase') or s.get('lr_row') or '-'})"
            elif label == "units used (run est.)":
                v = f"{_g(s.get('units_used_est'))} of {_g(s.get('budget_units'))}"
            elif label == "vs own start":
                vs = s.get("vs_start") or {}
                p = vs.get("paired")
                v = f"u{vs.get('update')} {p['mean']:+.4f} [{p['lo']:+.4f}, {p['hi']:+.4f}]" if p else "-"
            elif label == "alerts by rule":
                v = ", ".join(f"{r} {c}" for r, c in sorted(s["alerts_by_rule"].items(), key=lambda x: str(x[0]))) or "none"
            else:
                v = str(len(s["guard"])) + ("" if not s["guard"] else
                                            f" (last u{s['guard'][-1].get('update')} {s['guard'][-1].get('action')})")
            cells.append(v)
        grid.append((label, cells))
    w = max([len(n) for n in runs] + [len(c) for _, cs in grid for c in cs]) + 2
    L.append(f"  {'':<22}" + "".join(f"{n:<{w}}" for n in runs))
    L += [f"  {label:<22}" + "".join(f"{c:<{w}}" for c in cells) for label, cells in grid]
    if not res["watch"]:
        L += ["", "   watch set: no evaluation of another seed set yet (fool-a0-dev-s128 runs every 300 updates)"]
    for sset, W in res["watch"].items():
        L += ["", f"   watch set {sset}:"]
        L += (["   " + x for x in table_rows(W, runs, ref)] if W["rows"] else ["   no update evaluated by two runs yet"])
        solo = res["watch_updates"][sset]
        L.append("   evaluated per run: " + "; ".join(f"{n} {', '.join('u' + str(u) for u in solo[n]) or 'none'}"
                                                       for n in runs))
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+", help="run names; the first is the reference")
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--local", action="append", default=[], metavar="RUN=DIR")
    ap.add_argument("--last", type=int, default=3)
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--set", dest="seedset", help="primary seed set (default: the reference's periodic set)")
    ap.add_argument("--no-fetch", action="store_true")
    a = ap.parse_args(argv)
    if len(a.runs) < 2 or len(set(a.runs)) != len(a.runs):
        ap.error("name at least two different runs")
    local = {}
    for x in a.local:
        if "=" not in x:
            ap.error(f"--local wants RUN=DIR, got {x!r}")
        k, v = x.split("=", 1)
        local[k] = Path(v)
    cache = Path(a.cache)
    runs, fetched = {}, []
    for n in a.runs:
        if n in local:
            runs[n] = local[n]
        else:
            if not a.no_fetch:
                fetched.append(fetch(n, cache))
            runs[n] = cache / n
    res = build(runs, a.runs[0], a.last, a.seedset)
    res["fetch"] = fetched
    res["sources"] = {n: str(d) for n, d in runs.items()}
    for f in fetched:
        print(f"[fetch] {f['run']}: {f['new_files']} new files in {f['seconds']} s (gsutil rc {f['rc']})", file=sys.stderr)
    sys.stdout.write(text(res))
    if a.json_out:
        out = Path(a.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    bad = [f for f in fetched if any(rc not in (0, None) for rc in f["rc"])]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
