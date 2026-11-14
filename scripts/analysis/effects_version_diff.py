#!/usr/bin/env python3
"""Effect descriptors across a game update: do the old ids keep their rows, and does a row change only where the game
changed the item? (standard library; run from the repo root)

    python3 scripts/analysis/effects_version_diff.py [--old v0.111.0] [--new v0.113.0] [--old-rev 06a2c25]

For each kind: the new table's vocabulary must start with the old one (pinned order), the columns must be equal; then
every old id whose descriptor row or text vector changed is listed with the evidence of a game change: its official
text (knowledge/source/<version>/<kind>.jsonl, English title + description) differs, and / or a sim/Sts2Sim.Core file
named after it changed between --old-rev and HEAD. A changed row with neither is reported as UNEXPLAINED (exit 1).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

KINDS = ("cards", "relics", "potions", "powers")


def knowledge(version: str, kind: str) -> dict:
    out = {}
    path = os.path.join("knowledge", "source", version, f"{kind}.jsonl")
    for line in open(path, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            eng = json.dumps(r.get("localized", {}).get("eng", {}), sort_keys=True)
            out[r["id"]] = eng
            if r.get("model_id"):
                out[r["model_id"]] = eng
    return out


def camel(iid: str) -> str:
    return "".join(w.capitalize() for w in iid.split("_"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--old", default="v0.111.0")
    ap.add_argument("--new", default="v0.113.0")
    ap.add_argument("--old-rev", default="06a2c25", help="the commit of the old game version's sim/Sts2Sim.Core")
    ap.add_argument("--out-root", default="sim/tools/effects/out")
    ap.add_argument("--json", default=None)
    ap.add_argument("--vocab-pins", default="sim/Sts2Sim.Vec/VocabPins.g.cs",
                    help="pinned vocabularies: block 0 = the ids the old game version had (split of the counts)")
    a = ap.parse_args()
    pins = {}
    if os.path.exists(a.vocab_pins):
        sys.path.insert(0, os.path.join("sim", "tools", "effects"))
        from gen_effects import read_vocab_pins  # noqa: E402
        pins = read_vocab_pins(a.vocab_pins) or {}
    files = subprocess.run(["git", "diff", "--name-only", a.old_rev, "HEAD", "--", "sim/Sts2Sim.Core"],
                           capture_output=True, text=True, check=True).stdout.split()
    stems = {}
    for f in files:
        stems.setdefault(os.path.splitext(os.path.basename(f))[0], []).append(f)
    report, bad = {}, 0
    for kind in KINDS:
        ld = lambda v, s="": json.load(open(os.path.join(a.out_root, v, f"{kind}{s}.json"), encoding="utf-8"))  # noqa
        o, n, ot, nt = ld(a.old), ld(a.new), ld(a.old, "_text"), ld(a.new, "_text")
        ov, nv = o["vocab"], n["vocab"]
        prefix = nv[: len(ov)] == ov
        cols = o["fields"] == n["fields"]
        ko, kn = knowledge(a.old, kind), knowledge(a.new, kind)
        changed = []
        for i, iid in enumerate(ov):
            if i < 2 or (o["rows"][i] == n["rows"][i] and ot["rows"][i] == nt["rows"][i]):
                continue
            base = iid[:-len("_POWER")] if iid.endswith("_POWER") else iid
            src = sorted({f for s in (camel(base), camel(base) + "Power", camel(iid)) for f in stems.get(s, [])})
            text = ko.get(iid) != kn.get(iid)
            what = [w for w, c in (("row", o["rows"][i] != n["rows"][i]), ("text_vector", ot["rows"][i] != nt["rows"][i]))
                    if c]
            ev = (["official text changed"] if text else []) + [f"source changed: {os.path.basename(f)}" for f in src]
            if not ev:
                bad += 1
            changed.append({"id": iid, "changed": what, "evidence": ev or ["UNEXPLAINED"]})
        first = set((pins.get(kind) or [[]])[0])
        for c in changed:
            c["in_old_game"] = c["id"] in first
        n_old_game = sum(c["in_old_game"] for c in changed)
        report[kind] = {"old_ids": len(ov), "new_ids": len(nv), "old_ids_are_prefix": prefix, "same_columns": cols,
                        "old_ids_changed": len(changed), "old_game_ids": len(first),
                        "old_game_ids_changed": n_old_game, "added_ids_changed": len(changed) - n_old_game,
                        "changed": changed}
        bad += (not prefix) + (not cols)
        print(f"{kind}: {len(ov)} -> {len(nv)} ids, old ids a prefix: {prefix}, same columns: {cols}, "
              f"{len(changed)} old ids changed ({n_old_game} of the {len(first)} ids the old game had (pin block 0), "
              f"{len(changed) - n_old_game} ids the new game added)")
        for c in changed:
            print(f"  {c['id']}{'' if c['in_old_game'] else ' (added)'}: {'+'.join(c['changed'])} <- "
                  f"{'; '.join(c['evidence'])}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1)
    print("OK" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
