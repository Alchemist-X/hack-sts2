#!/usr/bin/env python3
"""eval_seed_diff.py BASE_DIR NEW_DIR [--json OUT] [--list CATEGORY]

Per-seed comparison of two evaluation run directories (``games/*.summary.json`` of ``sts2train eval`` /
``sts2vec eval``) that played the same seed set with the same deterministic policy.

Each seed falls in one category:
  identical   same history_actions, result, act, floor, progress and final_state_hash
  hash-only   same history_actions (and therefore the same decisions), different final_state_hash
              (and possibly a different result / floor if the run ended for a different reason)
  actions     history_actions differ; "first" = index of the first differing action (or the shorter length
              when one history is a prefix of the other)
  missing     the seed has a summary on one side only

Prints one line per non-identical seed and the totals; ``--json`` writes everything; ``--list CAT`` prints only the
seeds of one category, comma-separated (for scripts). Standard library only.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics
import sys


def load(d: str) -> dict:
    g = {}
    for f in sorted(glob.glob(os.path.join(d, "games", "*.summary.json"))):
        with open(f, encoding="utf-8") as fh:
            j = json.load(fh)
        g[j["seed"]] = j
    return g


def first_diff(a: list, b: list) -> int:
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i
    return min(len(a), len(b))


def compare(base: dict, new: dict) -> list[dict]:
    rows = []
    for seed in sorted(set(base) | set(new)):
        a, b = base.get(seed), new.get(seed)
        if a is None or b is None:
            rows.append({"seed": seed, "cat": "missing", "side": "base" if a is None else "new"})
            continue
        ha, hb = a.get("history_actions") or [], b.get("history_actions") or []
        r = {"seed": seed, "steps_base": len(ha), "steps_new": len(hb),
             "progress_base": a.get("progress"), "progress_new": b.get("progress"),
             "result_base": a.get("result"), "result_new": b.get("result"),
             "floor_base": a.get("floor"), "floor_new": b.get("floor"),
             "hash_base": a.get("final_state_hash"), "hash_new": b.get("final_state_hash")}
        if ha == hb:
            same_end = all(a.get(k) == b.get(k) for k in ("final_state_hash", "result", "act", "floor", "progress"))
            r["cat"] = "identical" if same_end else "hash-only"
        else:
            r["cat"] = "actions"
            r["first"] = first_diff(ha, hb)
        rows.append(r)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("base")
    ap.add_argument("new")
    ap.add_argument("--json")
    ap.add_argument("--list", choices=["identical", "hash-only", "actions", "missing", "nonidentical"])
    a = ap.parse_args()
    base, new = load(a.base), load(a.new)
    rows = compare(base, new)
    if a.list:
        sel = [r["seed"] for r in rows if r["cat"] == a.list or (a.list == "nonidentical" and r["cat"] != "identical")]
        print(",".join(sel))
        return 0
    cats = {c: [r for r in rows if r["cat"] == c] for c in ("identical", "hash-only", "actions", "missing")}
    for r in rows:
        if r["cat"] == "identical":
            continue
        if r["cat"] == "missing":
            print(f"{r['seed']:12s} missing on {r['side']} side")
            continue
        extra = f"first differing step {r['first']:4d}" if r["cat"] == "actions" else "same actions"
        print(f"{r['seed']:12s} {r['cat']:9s} {extra}  steps {r['steps_base']}->{r['steps_new']}  "
              f"{r['result_base']}/F{r['floor_base']}->{r['result_new']}/F{r['floor_new']}  "
              f"progress {r['progress_base']}->{r['progress_new']}  hash {r['hash_base']}->{r['hash_new']}")
    pb = [r["progress_base"] for r in rows if r["cat"] != "missing"]
    pn = [r["progress_new"] for r in rows if r["cat"] != "missing"]
    print(f"\nseeds {len(rows)}: identical {len(cats['identical'])}, hash-only {len(cats['hash-only'])}, "
          f"actions {len(cats['actions'])}, missing {len(cats['missing'])}")
    if cats["actions"]:
        f = [r["first"] for r in cats["actions"]]
        print(f"first differing action: min {min(f)}, median {statistics.median(f)}, max {max(f)}")
    if pb:
        print(f"mean progress base {statistics.fmean(pb):.12g}  new {statistics.fmean(pn):.12g}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"rows": rows, "totals": {k: len(v) for k, v in cats.items()}}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
