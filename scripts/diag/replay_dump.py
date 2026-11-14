#!/usr/bin/env python3
"""Replay recorded eval games (history_actions of games/*.summary.json) on the live vec library, one game at a time, and
dump per step the observation buffers, the decoded candidate list and the state hash, so two builds can be compared
step by step (old-rules regression bisecting).

    STS2_GAME_VERSION=0.111.0 python scripts/diag/replay_dump.py --games DIR/games --seeds D1A10SI005,D1A10SI006 \
        --macros rest,shop,prompt --out tmp/replay/NAME

Writes OUT/<seed>.npz (one array per obs buffer, stacked over steps; the observation BEFORE each action) and
OUT/<seed>.jsonl (step, action, state hash before the action, candidates).
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from sts2vec.env import VecEnv


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", required=True)
    ap.add_argument("--seeds", required=True)
    ap.add_argument("--macros", default="rest,shop,prompt")
    ap.add_argument("--content", default="ported_only")
    ap.add_argument("--ascension", type=int, default=10)
    ap.add_argument("--out", required=True)
    ap.add_argument("--digest", action="store_true",
                    help="write only OUT/<seed>.jsonl with per-step sha1 digests of the obs buffers and candidates (all seeds)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    macros = [m for m in a.macros.split(",") if m]
    seeds = a.seeds.split(",")
    if seeds == ["all"]:
        seeds = sorted(json.loads(p.read_text())["seed"] for p in Path(a.games).glob("*.summary.json"))
    for seed in seeds:
        g = json.loads(next(Path(a.games).glob(f"*-{seed}.summary.json")).read_text())
        acts = g["history_actions"]
        env = VecEnv(1, threads=1, auto_reset=False, seed_text="EVAL", content=a.content, pool=None, macros=macros)
        try:
            env.pool.add_fresh(g["character"], seed=g["seed"], ascension=a.ascension, content=a.content)
            obs = env.reset(start_ids=np.zeros(1, dtype=np.int32), copy=True)
            stacks: dict[str, list] = {k: [] for k in obs}
            with open(out / f"{seed}.jsonl", "w") as f:
                for t, act in enumerate(acts):
                    h = f"{int(env.state_hash([0])[0]):016x}"
                    if a.digest:
                        dg = hashlib.sha1()
                        for k in sorted(obs):
                            dg.update(k.encode())
                            dg.update(np.ascontiguousarray(obs[k][0]).tobytes())
                        f.write(json.dumps({"t": t, "a": act, "hash": h, "obs": dg.hexdigest()[:16]}) + "\n")
                    else:
                        for k, v in obs.items():
                            stacks[k].append(np.array(v[0]))
                        f.write(json.dumps({"t": t, "a": act, "hash": h, "cand": env.candidates(0)}) + "\n")
                    obs, rew, term, trunc, status, info = env.step(np.array([act], dtype=np.int32), copy=True)
                    if term[0] or trunc[0]:
                        break
            if not a.digest:
                np.savez_compressed(out / f"{seed}.npz", **{k: np.stack(v) for k, v in stacks.items()})
            print(seed, "steps", t + 1, "of", len(acts))
        finally:
            env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
