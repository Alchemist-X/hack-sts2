"""Trace what a game observes, decision by decision, in a form that compares across libraries (2026-11-14).

  python scripts/analysis/obs_trace.py dump SUMMARY.json [SUMMARY.json ...] --out OUT.json [--steps 60] [--macros rest,shop,prompt]
      replays each game's recorded actions (games/<KEY>.summary.json of an eval: seed, character, ascension, content,
      history_actions) on a fresh env of the library in use, and records per decision every named observation field
      (rows that are all zero dropped; *_id fields also as vocabulary names) and the candidate list.
  python scripts/analysis/obs_trace.py diff A.json B.json --out OUT.json [--ignore BUF,BUF]
      first decision where two traces differ, on the fields both libraries have, with the differing rows; --ignore
      skips buffers (e.g. reward_choices,map_routes,event_option_values: the inputs-v2 buffers a version-1 model does
      not read).

Standard library + the binding only (no torch): run it under each library (old tree / new tree) and diff the outputs.
The env's rules version follows STS2SIM_GAME_VERSION on libraries that have the switch.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _names(schema):
    lists = schema.vocab.lists

    def name_of(field: str, v: int):
        if v <= 0 or not field.endswith("_id"):
            return None
        base = field[:-3].split("_")[-1]
        for k in (base + "s", base, base + "es"):
            if k in lists:
                try:
                    return lists[k].name(v)
                except Exception:   # noqa: BLE001
                    return None
        return None
    return name_of


def _dump_obs(env, i: int, name_of) -> dict:
    import numpy as np

    out = {}
    for b in env.schema.buffers:
        if b.fields is None or b.name not in env.buffers:
            continue
        a = np.asarray(env.buffers[b.name][i])
        rows = a.reshape(-1, len(b.fields)) if a.ndim >= 1 and a.size % len(b.fields) == 0 else None
        if rows is None:
            continue
        keep = []
        for r, row in enumerate(rows):
            if not row.any():
                continue
            d = {"_row": r}
            for f, x in zip(b.fields, row.tolist()):
                d[f] = round(x, 5) if isinstance(x, float) else x
                n = name_of(f, int(x)) if isinstance(x, int) else None
                if n:
                    d[f + "_name"] = n
            keep.append(d)
        out[b.name] = keep
    return out


def cmd_dump(a) -> int:
    import numpy as np
    from sts2vec import VecEnv

    games = [json.loads(Path(p).read_text()) for p in a.summaries]
    res = {"library": None, "games": {}}
    for g in games:
        env = VecEnv(1, threads=1, step_cap=100000, floor_step_cap=100000, auto_reset=False, seed_text="EVAL",
                     content=g["content"], pool=None, macros=a.macros or None)
        try:
            res["library"] = env.schema.encoder_version
            env.pool.add_fresh(g["character"], seed=g["seed"], ascension=g["ascension"], content=g["content"])
            env.reset(start_ids=np.arange(1, dtype=np.int32))
            name_of = _names(env.schema)
            acts = g["history_actions"]
            steps = []
            for t in range(min(a.steps, len(acts))):
                steps.append({"t": t, "action": acts[t], "obs": _dump_obs(env, 0, name_of),
                              "cand": env.candidates(0)})
                _, _, term, trunc, _, _ = env.step(np.array([acts[t]], dtype=np.int32))
                if term[0] or trunc[0]:
                    break
            res["games"][g["key"]] = steps
        finally:
            env.close()
        print(g["key"], len(steps), "decisions traced", flush=True)
    Path(a.out).write_text(json.dumps(res))
    return 0


def _strip(rows: list, fields: set) -> list:
    return [{k: v for k, v in r.items() if k in fields} for r in rows]


def cmd_diff(a) -> int:
    A, B = json.loads(Path(a.a).read_text()), json.loads(Path(a.b).read_text())
    ignore = set(filter(None, a.ignore.split(",")))
    out = {"a": a.a, "b": a.b, "ignored": sorted(ignore), "library_a": A["library"], "library_b": B["library"], "games": {}}
    for key in sorted(set(A["games"]) & set(B["games"])):
        sa, sb = A["games"][key], B["games"][key]
        first = None
        for x, y in zip(sa, sb):
            diffs = {}
            for buf in sorted((set(x["obs"]) & set(y["obs"])) - ignore):
                fa = set().union(*[r.keys() for r in x["obs"][buf]]) if x["obs"][buf] else set()
                fb = set().union(*[r.keys() for r in y["obs"][buf]]) if y["obs"][buf] else set()
                common = (fa & fb) or (fa | fb)
                ra, rb = _strip(x["obs"][buf], common), _strip(y["obs"][buf], common)
                if ra != rb:
                    da = [r for r in ra if r not in rb]
                    db = [r for r in rb if r not in ra]
                    diffs[buf] = {"only_a": da[:8], "only_b": db[:8]}
            ca = [{k: v for k, v in c.items() if k in ("kind", "card", "target", "index")} for c in x["cand"]]
            cb = [{k: v for k, v in c.items() if k in ("kind", "card", "target", "index")} for c in y["cand"]]
            if ca != cb:
                diffs["cand"] = {"a": ca, "b": cb}
            if diffs:
                first = {"t": x["t"], "action_a": x["action"], "action_b": y["action"], "diffs": diffs}
                break
        out["games"][key] = {"traced": [len(sa), len(sb)], "first_difference": first}
        print(key, "first difference at decision", None if first is None else first["t"],
              sorted(first["diffs"]) if first else "", flush=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dump")
    d.add_argument("summaries", nargs="+")
    d.add_argument("--out", required=True)
    d.add_argument("--steps", type=int, default=60)
    d.add_argument("--macros", default="rest,shop,prompt")
    f = sub.add_parser("diff")
    f.add_argument("a")
    f.add_argument("b")
    f.add_argument("--out", required=True)
    f.add_argument("--ignore", default="")
    a = ap.parse_args(argv)
    return cmd_dump(a) if a.cmd == "dump" else cmd_diff(a)


if __name__ == "__main__":
    sys.exit(main())
