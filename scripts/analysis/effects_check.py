"""Effect descriptors: evidence on a real checkpoint (docs/model-effects-2026-11-14.md).

  python scripts/analysis/effects_check.py equal BASE.pt NAME=CK.pt [NAME=CK.pt ...] --out OUT.json
          [--pairs A:B,C:D] [--per-cat 64] [--reps 10] [--threads 3]
      real observations of every decision type from a random-play VecEnv (Silent A10, macros of BASE; the same
      collector as inputs_v2_check.py): logits / values / aux heads of each named checkpoint against BASE (and of the
      extra --pairs), max abs difference and bit equality per type; CPU forward time per type of every model, on the
      type's whole batch and on single decisions (batch 1), median of --reps.
  python scripts/analysis/effects_check.py cost NAME=CK.pt NAME=CK.pt [...] --out OUT.json [--per-cat 32] [--reps 40]
      forward cost per decision type, models interleaved rep by rep (less sensitive to load drift than `equal`):
      median ms on the type's batch and on single decisions; plus the per-forward table step alone (Policy.id_tables:
      the effect encoder over every id), without gradient and as forward + backward.
  python scripts/analysis/effects_check.py compare BASE_EVAL EVAL [EVAL ...] --out OUT.json
      per-seed comparison of `sts2train eval` run directories against BASE_EVAL: (result, act, floor, progress) of
      report.json, and from games/*.summary.json the first decision where the action histories part, the first
      decision where the win_prob head differs (bit), and the final state hash.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inputs_v2_check import collect  # noqa: E402  (same decision-type collector)


def _time(model, x, reps: int) -> float:
    import torch

    ts = []
    with torch.no_grad():
        model(x)                                    # warm-up
        for _ in range(reps):
            t0 = time.perf_counter()
            model(x)
            ts.append(time.perf_counter() - t0)
    return round(1000 * statistics.median(ts), 3)


def cmd_equal(a) -> int:
    import torch
    from sts2vec import load, schema_of

    from sts2train.features import ModelSpec, bind_spec, obs_to_torch
    from sts2train.model import param_count
    from sts2train.ppo import load_checkpoint

    torch.set_num_threads(a.threads)
    lib = ModelSpec.from_schema(schema_of(load()))
    bind_spec(lib)
    named = [("base", a.base)] + [tuple(s.split("=", 1)) for s in a.models]
    models, cks = {}, {}
    for name, path in named:
        models[name], _, cks[name] = load_checkpoint(path, library=lib)
    pairs = [("base", n) for n, _ in named[1:]]
    for p in filter(None, (a.pairs or "").split(",")):
        x, y = p.split(":")
        pairs.append((x, y))
    macros = (cks["base"].get("config") or {}).get("macros") or ""
    batches = collect(lib, macros, a.per_cat, a.threads, character=a.character, ascension=a.ascension)
    res = {"character": a.character, "ascension": a.ascension,
           "fool_fields_nonzero": {cat: {bf: int((b[bf] != 0).any(axis=tuple(range(1, b[bf].ndim))).sum())
                                         for bf in ("arrows", "enemy_arrows", "hand_calc") if bf in b}
                                   for cat, b in batches.items()},
           "models": {n: {"path": p, "params": param_count(models[n]), "weights_hash": cks[n].get("weights_hash"),
                          "inputs_v2": bool(getattr(models[n], "inputs_v2", False)),
                          "inputs_effects": bool(getattr(models[n], "inputs_effects", False)),
                          "inputs_fool": bool(getattr(models[n], "inputs_fool", False)),
                          "effects_report": cks[n].get("effects_report")} for n, p in named},
           "macros": macros, "threads": a.threads, "reps": a.reps, "per_type": {}, "pairs": [f"{x}:{y}" for x, y in pairs]}
    all_equal = True
    for cat, b in sorted(batches.items()):
        row: dict = {"n": None, "equal": {}, "forward_ms_batch": {}, "forward_ms_single": {}}
        outs = {}
        for n, m in models.items():
            x = obs_to_torch(b, "cpu", buffers=m.input_buffers)
            with torch.no_grad():
                outs[n] = m(x, aux=True)
            row["forward_ms_batch"][n] = _time(m, x, a.reps)
            x1 = {k: v[:1] for k, v in x.items()}
            row["forward_ms_single"][n] = _time(m, x1, a.reps)
        l0 = outs["base"][0]
        valid = l0 > -1e8
        row["n"], row["cand_rows"] = int(l0.shape[0]), int(valid.sum())
        for x, y in pairs:
            (lx, vx, hx), (ly, vy, hy) = outs[x], outs[y]
            eq = bool(torch.equal(lx, ly) and torch.equal(vx, vy) and hx.keys() == hy.keys()
                      and all(torch.equal(hx[k], hy[k]) for k in hx))
            all_equal &= eq
            row["equal"][f"{x}:{y}"] = {
                "bit_equal": eq,
                "max_abs_logit_diff": float((lx - ly)[valid].abs().max()) if valid.any() else 0.0,
                "max_abs_value_diff": float((vx - vy).abs().max()),
                "max_abs_aux_diff": max((float((hx[k] - hy[k]).abs().max()) for k in hx if k in hy), default=0.0),
                "same_argmax": bool(torch.equal(lx.argmax(-1), ly.argmax(-1)))}
        res["per_type"][cat] = row
        print(cat, json.dumps(row), flush=True)
    res["all_bit_equal"] = all_equal
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print("ALL BIT-EQUAL" if all_equal else "DIFFERENCES FOUND", flush=True)
    return 0 if all_equal else 1


def cmd_cost(a) -> int:
    import torch
    from sts2vec import load, schema_of

    from sts2train.features import ModelSpec, bind_spec, obs_to_torch
    from sts2train.ppo import load_checkpoint

    torch.set_num_threads(a.threads)
    lib = ModelSpec.from_schema(schema_of(load()))
    bind_spec(lib)
    named = [tuple(s.split("=", 1)) for s in a.models]
    models = {}
    for name, path in named:
        models[name], _, ck = load_checkpoint(path, library=lib)
        macros = (ck.get("config") or {}).get("macros") or ""
    batches = collect(lib, macros, a.per_cat, a.threads)
    res = {"models": dict(named), "threads": a.threads, "reps": a.reps, "per_cat": a.per_cat, "per_type": {},
           "id_tables": {}}

    def med(f, reps):
        ts = {n: [] for n in models}
        for _ in range(reps):
            for n, m in models.items():
                t0 = time.perf_counter()
                f(n, m)
                ts[n].append(time.perf_counter() - t0)
        return {n: round(1000 * statistics.median(v), 3) for n, v in ts.items()}

    with torch.no_grad():
        for m in models.values():
            m.id_tables()
        res["id_tables"]["no_grad_ms"] = med(lambda n, m: m.id_tables(), a.reps)

    def fb(n, m):
        m.zero_grad(set_to_none=True)
        T = m.id_tables()
        sum(t.sum() for t in T.values() if t is not None).backward() if any(
            t is not None and t.requires_grad for t in T.values()) else None
    res["id_tables"]["fwd_bwd_ms"] = med(fb, max(5, a.reps // 4))
    for m in models.values():
        m.zero_grad(set_to_none=True)
    print("id_tables", json.dumps(res["id_tables"]), flush=True)
    for cat, b in sorted(batches.items()):
        xs = {n: obs_to_torch(b, "cpu", buffers=m.input_buffers) for n, m in models.items()}
        x1 = {n: {k: v[:1] for k, v in x.items()} for n, x in xs.items()}
        with torch.no_grad():
            for n, m in models.items():
                m(xs[n])
            row = {"n": len(next(iter(b.values()))),
                   "batch_ms": med(lambda n, m: m(xs[n]), a.reps),
                   "single_ms": med(lambda n, m: m(x1[n]), a.reps)}
        res["per_type"][cat] = row
        print(cat, json.dumps(row), flush=True)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    return 0


def _summaries(d: Path) -> dict:
    out = {}
    for f in sorted((d / "games").glob("*.summary.json")):
        s = json.loads(f.read_text())
        out[(s["character"], s["seed"])] = s
    return out


def _first_diff(x: list, y: list):
    for i, (p, q) in enumerate(zip(x, y)):
        if p != q:
            return i
    return None if len(x) == len(y) else min(len(x), len(y))


def cmd_compare(a) -> int:
    base = Path(a.base)
    rb = json.loads((base / "report.json").read_text())
    gb = {(g["character"], g["seed"]): g for g in rb["games"]}
    sb = _summaries(base)
    out = {"base": a.base, "games": len(gb), "base_progress_mean": sum(g["progress"] for g in gb.values()) / len(gb),
           "evals": []}
    ok = True
    for d in a.evals:
        r = json.loads((Path(d) / "report.json").read_text())
        g = {(x["character"], x["seed"]): x for x in r["games"]}
        s = _summaries(Path(d))
        per = []
        for k in sorted(gb):
            if k not in g:
                per.append({"seed": k[1], "missing": True})
                continue
            fields = [f for f in ("result", "act", "floor", "progress") if gb[k][f] != g[k][f]]
            row = {"seed": k[1], "outcome_differs": fields}
            if k in sb and k in s:
                ha, hb = sb[k].get("history_actions") or [], s[k].get("history_actions") or []
                row["first_action_diff"] = _first_diff(ha, hb)
                row["first_win_prob_diff"] = _first_diff(sb[k].get("win_prob") or [], s[k].get("win_prob") or [])
                row["same_final_state_hash"] = sb[k].get("final_state_hash") == s[k].get("final_state_hash")
                row["decisions"] = [len(ha), len(hb)]
                i = row["first_action_diff"]
                if i is not None:
                    row["at_first_action_diff"] = {"base": ha[i] if i < len(ha) else None,
                                                   "other": hb[i] if i < len(hb) else None}
            per.append(row)
        differ = [p for p in per if p.get("missing") or p["outcome_differs"]
                  or p.get("first_action_diff") is not None]
        value_only = [p["seed"] for p in per if not p.get("missing") and p.get("first_action_diff") is None
                      and p.get("first_win_prob_diff") is not None]
        ok &= not differ
        e = {"eval": d, "games": len(g), "progress_mean": sum(x["progress"] for x in g.values()) / max(1, len(g)),
             "identical_games": len(gb) - len(differ), "differing_games": len(differ),
             "outcome_differs": sum(1 for p in per if p.get("outcome_differs")),
             "first_differing_seed": differ[0] if differ else None,
             "same_actions_but_win_prob_differs": value_only, "per_seed": per}
        out["evals"].append(e)
        print(json.dumps({k: e[k] for k in ("eval", "progress_mean", "identical_games", "differing_games",
                                            "outcome_differs")}), flush=True)
        if differ:
            print("first differing seed:", json.dumps(differ[0]), flush=True)
    out["identical"] = ok
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("equal")
    e.add_argument("base")
    e.add_argument("models", nargs="+", help="NAME=CHECKPOINT")
    e.add_argument("--pairs", default="", help="extra comparisons NAME:NAME,... (base:NAME is always compared)")
    e.add_argument("--out", required=True)
    e.add_argument("--per-cat", type=int, default=64)
    e.add_argument("--reps", type=int, default=10)
    e.add_argument("--threads", type=int, default=3)
    e.add_argument("--character", default="SILENT", help="random-play character of the collected decisions "
                   "(FOOL: decisions with non-zero Fool fields; default SILENT)")
    e.add_argument("--ascension", type=int, default=10, help="(default 10)")
    k = sub.add_parser("cost")
    k.add_argument("models", nargs="+", help="NAME=CHECKPOINT")
    k.add_argument("--out", required=True)
    k.add_argument("--per-cat", type=int, default=32)
    k.add_argument("--reps", type=int, default=40)
    k.add_argument("--threads", type=int, default=3)
    c = sub.add_parser("compare")
    c.add_argument("base")
    c.add_argument("evals", nargs="+")
    c.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    return {"equal": cmd_equal, "cost": cmd_cost, "compare": cmd_compare}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
