"""Model inputs version 2: evidence on a real checkpoint (docs/model-inputs-v2-2026-11-14.md).

  python scripts/analysis/inputs_v2_check.py equal ORIG.pt V2.pt --out OUT.json [--per-cat 64] [--threads 3]
      real observations of every decision type from a random-play VecEnv (Silent A10, macros of the checkpoint):
      logits / values / aux heads of ORIG and of its transplant V2, max abs difference and bit equality per type;
      CPU forward time of both on the same batches.
  python scripts/analysis/inputs_v2_check.py compare EVAL_A EVAL_B [EVAL_C ...] --out OUT.json
      per-seed (result, act, floor, progress) of `sts2train eval` run directories (report.json "games"): identical?
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

CATS = ("combat", "rewards_macro", "card_reward", "map", "shop", "shop_remove", "rest", "rest_smith", "event",
        "prompt", "treasure")


def classify(obs, spec) -> list[set[str]]:
    gi, gc = obs["global_i"], spec.cols["global_i"]
    names = spec.enum_names["RunPhase"]
    kinds = spec.enum_names["RunActionKind"]
    cc = spec.cols["cand"]
    k = {n: kinds.index(n) for n in ("TakeRewardCard", "BuyEntry", "ChooseRestOption")}
    out = []
    for i in range(len(gi)):
        n = int(obs["cand_n"][i])
        c: set[str] = set()
        if n > 0:
            dk = names[int(gi[i, gc["decision_kind"]])]
            cand = obs["cand"][i, :n]
            macro = cand[:, cc["B"]] >= 0
            kind = cand[:, cc["kind"]]
            c.add({"Combat": "combat", "Map": "map", "CardReward": "card_reward", "Shop": "shop", "RestSite": "rest",
                   "Event": "event", "Prompt": "prompt", "Treasure": "treasure", "Rewards": "rewards"}.get(dk, dk))
            if dk == "Rewards" and (kind == k["TakeRewardCard"]).any():
                c.add("rewards_macro")
            if dk == "Shop" and ((kind == k["BuyEntry"]) & macro).any():
                c.add("shop_remove")
            if dk == "RestSite" and ((kind == k["ChooseRestOption"]) & macro).any():
                c.add("rest_smith")
        out.append(c)
    return out


def collect(spec, macros: str, per_cat: int, threads: int, steps: int = 6000, character: str = "SILENT",
            ascension: int = 10) -> dict:
    """Real observations per decision type from random play (`character` at `ascension`; the default is the Silent A10
    collection every earlier check used). Collects the buffers of model inputs v2 and, when the library has them, of
    the inputs for the Fool."""
    from sts2vec import PoolSpec, VecEnv, random_actions

    from sts2train.features import input_buffers

    bufs = input_buffers(True, all(b in spec.shapes for b in ("arrows", "enemy_arrows", "hand_calc")))
    got: dict[str, list] = {}
    pre = "IV2CHK" if character == "SILENT" else f"IV2CHK{character[:4]}"
    env = VecEnv(128, threads=threads, pool=PoolSpec(characters=(character,), ascension=ascension, count=128,
                                                      seed_prefix=pre), seed_text=pre, macros=macros or None)
    try:
        env.pool.warm()
        rng = np.random.default_rng(11)
        obs = env.reset()
        for _ in range(steps):
            for i, cs in enumerate(classify(obs, spec)):
                for c in cs:
                    lst = got.setdefault(c, [])
                    if len(lst) < per_cat:
                        lst.append({b: np.array(obs[b][i]) for b in bufs})
            if all(len(got.get(c, [])) >= per_cat for c in CATS if c not in ("card_reward", "treasure")):
                break
            obs, *_ = env.step(random_actions(rng, obs["cand_n"]))
    finally:
        env.close()
    return {c: {b: np.stack([r[b] for r in rows]) for b in bufs} for c, rows in got.items() if rows}


def cmd_equal(a) -> int:
    import torch
    from sts2vec import load, schema_of

    from sts2train.features import ModelSpec, bind_spec, obs_to_torch
    from sts2train.model import param_count
    from sts2train.ppo import load_checkpoint

    torch.set_num_threads(a.threads)
    lib = ModelSpec.from_schema(schema_of(load()))
    bind_spec(lib)
    m1, _, ck1 = load_checkpoint(a.orig, library=lib)
    m2, _, ck2 = load_checkpoint(a.v2, library=lib)
    macros = (ck1.get("config") or {}).get("macros") or ""
    batches = collect(lib, macros, a.per_cat, a.threads)
    res = {"orig": a.orig, "v2": a.v2, "orig_params": param_count(m1), "v2_params": param_count(m2),
           "orig_weights_hash": ck1.get("weights_hash"), "v2_weights_hash": ck2.get("weights_hash"),
           "macros": macros, "transplant": ck2.get("transplant", {}).get("new"), "per_type": {}}
    all_equal = True
    for cat, b in sorted(batches.items()):
        x1 = obs_to_torch(b, "cpu", buffers=m1.input_buffers)
        x2 = obs_to_torch(b, "cpu", buffers=m2.input_buffers)
        with torch.no_grad():
            l1, v1, h1 = m1(x1, aux=True)
            l2, v2, h2 = m2(x2, aux=True)
            reps = 3
            t0 = time.perf_counter()
            for _ in range(reps):
                m1(x1)
            t1 = time.perf_counter()
            for _ in range(reps):
                m2(x2)
            t2 = time.perf_counter()
        valid = l1 > -1e8
        eq = bool(torch.equal(l1, l2) and torch.equal(v1, v2) and all(torch.equal(h1[k], h2[k]) for k in h1))
        all_equal &= eq
        res["per_type"][cat] = {
            "n": int(l1.shape[0]), "cand_rows": int(valid.sum()), "bit_equal": eq,
            "max_abs_logit_diff": float((l1 - l2)[valid].abs().max()) if valid.any() else 0.0,
            "max_abs_value_diff": float((v1 - v2).abs().max()),
            "same_argmax": bool(torch.equal(l1.argmax(-1), l2.argmax(-1))),
            "forward_ms_orig": round(1000 * (t1 - t0) / reps, 2), "forward_ms_v2": round(1000 * (t2 - t1) / reps, 2)}
        print(cat, res["per_type"][cat], flush=True)
    res["all_bit_equal"] = all_equal
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print("ALL BIT-EQUAL" if all_equal else "DIFFERENCES FOUND", flush=True)
    return 0 if all_equal else 1


def cmd_compare(a) -> int:
    runs = []
    for d in a.evals:
        r = json.loads((Path(d) / "report.json").read_text())
        runs.append({(g["character"], g["seed"]): g for g in r["games"]})
    keys = sorted(runs[0])
    out = {"evals": a.evals, "games": len(keys), "progress_mean": [], "pairs": []}
    for r in runs:
        out["progress_mean"].append(sum(g["progress"] for g in r.values()) / len(r))
    ok = True
    for j in range(1, len(runs)):
        diff = [k for k in keys if k not in runs[j] or any(
            runs[0][k][f] != runs[j][k][f] for f in ("result", "act", "floor", "progress"))]
        if set(runs[j]) != set(runs[0]):
            diff += sorted(set(runs[j]) - set(runs[0]))
        out["pairs"].append({"a": a.evals[0], "b": a.evals[j], "differing_games": [list(k) for k in diff]})
        ok &= not diff
    out["identical"] = ok
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("games", "progress_mean", "identical")}),
          [len(p["differing_games"]) for p in out["pairs"]], flush=True)
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("equal")
    e.add_argument("orig")
    e.add_argument("v2")
    e.add_argument("--out", required=True)
    e.add_argument("--per-cat", type=int, default=64)
    e.add_argument("--threads", type=int, default=3)
    c = sub.add_parser("compare")
    c.add_argument("evals", nargs="+")
    c.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    return cmd_equal(a) if a.cmd == "equal" else cmd_compare(a)


if __name__ == "__main__":
    sys.exit(main())
