#!/usr/bin/env python3
"""sim_step_trace.py RUN_DIR OUT_DIR [--seeds S1,S2,...] [--threads N]

Replays the recorded games of an evaluation run directory (``config.json`` + ``games/*.summary.json`` written by
``sts2train eval`` / ``sts2vec eval``) on the simulator library of the CURRENT Python environment and writes one
gzipped JSON-lines trace per game to ``OUT_DIR/<SEED>.trace.jsonl.gz``.

Run it with the ``python`` of the worktree whose simulator you want to trace (``sim/tools/train/.venv/bin/python``
after ``dotnet build`` + ``uv sync``); set ``STS2_GAME_VERSION`` as the evaluation did. ``drift_finder.py`` runs it in
two worktrees and compares the traces.

One line per decision ``t`` (the state BEFORE ``history_actions[t]`` is applied), then one ``"end"`` line:
  {"t", "hash" (state hash, 16 hex), "act", "floor", "cand_n", "cands" (decoded candidate labels), "action",
   "obs" {buffer: rows of non-empty int rows | dict for the *_counts buffers}, "status"}
Only integer observation buffers are written (the float buffers are derived from them). Rows that are all zero are
dropped; vocabulary ids stay numeric (the vocabularies are append-only) and ``names`` maps the ids that occur.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from pathlib import Path

import numpy as np
from sts2vec import VecEnv

SKIP = {"reward", "terminated", "truncated", "status", "episode", "last_episode", "cand", "cand_n"}
ID_VOCAB = {"card_id": "cards", "relic_id": "relics", "potion_id": "potions", "power_id": "powers",
            "monster_id": "monsters", "enchant_id": "enchantments", "affliction_id": "afflictions",
            "orb_id": "orbs", "event_id": "events", "ancient_id": "events", "act_id": "acts",
            "boss_id": "encounters", "second_boss_id": "encounters", "treasure_relic_id": "relics"}


def canonical_fn(env: VecEnv):
    """ctypes function for Sts2Sim.Vec.DebugCanonical.Write (sim/Sts2Sim.Vec/DebugCanonical.cs) of the CLR that
    already hosts `env`'s library: a second hostfxr context on the running runtime resolves it from the same assembly
    path, i.e. the same load context and the same env registry. None when the build lacks the class."""
    import ctypes
    from ctypes import POINTER, byref, c_int32, c_int64, c_void_p
    from sts2vec import loader as L
    lib = env.lib
    if lib.mode != "hostfxr":
        return None
    fxr = ctypes.CDLL(str(lib.hostfxr))
    fxr.hostfxr_initialize_for_runtime_config.argtypes = [ctypes.c_char_p, POINTER(L._InitParams), POINTER(c_void_p)]
    fxr.hostfxr_initialize_for_runtime_config.restype = c_int32
    fxr.hostfxr_get_runtime_delegate.argtypes = [c_void_p, c_int32, POINTER(c_void_p)]
    fxr.hostfxr_get_runtime_delegate.restype = c_int32
    fxr.hostfxr_close.argtypes = [c_void_p]
    params = L._InitParams(ctypes.sizeof(L._InitParams), None, str(lib.dotnet_root).encode())
    h = c_void_p()
    rc = fxr.hostfxr_initialize_for_runtime_config(str(lib.runtimeconfig).encode(), byref(params), byref(h))
    if rc < 0 or not h:
        return None
    ptr = c_void_p()
    try:
        rc = fxr.hostfxr_get_runtime_delegate(h, L.HDT_LOAD_ASSEMBLY_AND_GET_FUNCTION_POINTER, byref(ptr))
    finally:
        fxr.hostfxr_close(h)
    if rc < 0 or not ptr:
        return None
    out = c_void_p()
    rc = L._LOAD_FN(ptr.value)(str(lib.path).encode(), b"Sts2Sim.Vec.DebugCanonical, Sts2Sim.Vec", b"Write",
                               L.UNMANAGEDCALLERSONLY_METHOD, None, byref(out))
    if rc != 0 or not out:
        return None
    fn = ctypes.CFUNCTYPE(c_int32, c_int64, c_int32, c_void_p, c_int32)(out.value)

    def dump(slot: int) -> bytes:
        n = fn(env.handle, slot, None, 0)
        if n <= 0:
            return b""
        buf = ctypes.create_string_buffer(n)
        fn(env.handle, slot, buf, n)
        return buf.raw[:n]
    return dump


def decode_counts(arr: np.ndarray) -> dict:
    nz = np.nonzero(arr)[0]
    return {str(int(i)): int(arr[i]) for i in nz}


def rows_of(name: str, fields, arr: np.ndarray):
    """Non-empty rows of an int buffer as lists (flattened inner dims) with their index path."""
    if arr.ndim == 0:
        return int(arr)
    if fields is None:
        return [int(x) for x in arr.ravel()]
    if arr.ndim == 1:
        return dict(zip(fields, (int(x) for x in arr)))
    flat = arr.reshape(-1, arr.shape[-1])
    out = []
    for k, r in enumerate(flat):
        if np.any(r):
            out.append([k] + [int(x) for x in r])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--seeds", default="", help="comma-separated seeds (default: every game of the run)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--canonical-at", default="",
                    help="SEED:STEP,... also write the canonical state bytes (the input of the state hash) before "
                         "those decisions to OUT_DIR/<SEED>.<STEP>.canon (needs sim/Sts2Sim.Vec/DebugCanonical.cs)")
    a = ap.parse_args()
    d = Path(a.run_dir)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((d / "config.json").read_text())
    ss = cfg["seedset"]
    lim = cfg.get("limits") or {}
    want = [s for s in a.seeds.split(",") if s]
    games = [g for g in ss["games"] if not want or g["seed"] in want]
    hist, end_hash = [], []
    for g in games:
        s = json.loads((d / "games" / f"{g['character']}-{g['seed']}.summary.json").read_text())
        hist.append([int(x) for x in s.get("history_actions") or []])
        end_hash.append(s.get("final_state_hash"))
    n = len(games)
    macros = lim.get("macros")
    env = VecEnv(n, threads=a.threads, step_cap=lim.get("step_cap", 1200), floor_step_cap=lim.get("floor_step_cap", 80),
                 auto_reset=False, seed_text="EVAL", content=ss["content"], pool=None,
                 **({"macros": macros} if macros else {}))
    sch = env.schema
    kinds = sch.vocab.enums["RunActionKind"]
    phases = sch.vocab.enums["RunPhase"]
    bufs = [b for b in sch.buffers if b.name not in SKIP and b.dtype.kind in "iu"]
    ax = sch.cols("aux")
    voc = {k: list(v) for k, v in sch.vocab.lists.items()}
    voc["enums"] = {k: list(v) for k, v in sch.vocab.enums.items()}
    voc["card_vars"] = list(sch.card_vars)
    voc["fields"] = {b.name: list(b.fields) if b.fields else None for b in sch.buffers}
    voc["shapes"] = {b.name: list(b.shape) for b in sch.buffers}
    voc["card_static_fields"] = list(sch.card_static_fields)
    voc["card_static"] = sch.card_static.tolist()
    (out / "vocab.json").write_text(json.dumps(voc))
    files = []
    canon_at: dict[str, set[int]] = {}
    for tok in filter(None, a.canonical_at.split(",")):
        sd, st = tok.rsplit(":", 1)
        canon_at.setdefault(sd, set()).add(int(st))
    dump = canonical_fn(env) if canon_at else None
    if canon_at and dump is None:
        raise SystemExit("this build has no Sts2Sim.Vec.DebugCanonical (copy sim/Sts2Sim.Vec/DebugCanonical.cs in, rebuild)")
    try:
        for g in games:
            env.pool.add_fresh(g["character"], seed=g["seed"], ascension=ss["ascension"], content=ss["content"])
        obs = env.reset(start_ids=np.arange(n, dtype=np.int32))
        files = [gzip.open(out / f"{g['seed']}.trace.jsonl.gz", "wt", encoding="utf-8") for g in games]
        ended = [False] * n
        T = max((len(h) for h in hist), default=0)
        for t in range(T + 1):
            live = [i for i in range(n) if not ended[i]]
            if not live:
                break
            hashes = env.state_hash(live)
            acts = np.full(n, -1, dtype=np.int32)
            for k, i in enumerate(live):
                h = f"{int(hashes[k]):016x}"
                if t in canon_at.get(games[i]["seed"], ()):
                    (out / f"{games[i]['seed']}.{t}.canon").write_bytes(dump(i))
                if t >= len(hist[i]):
                    files[i].write(json.dumps({"t": t, "end": True, "hash": h, "recorded_final_hash": end_hash[i],
                                               "status": int(env.status[i])}) + "\n")
                    ended[i] = True
                    continue
                cands = []
                for c in env.candidates(i):
                    lab = [c["kind"]]
                    if "card" in c:
                        lab.append(c["card"])
                    lab += [f"{f}={c[f]}" for f in ("A", "B", "hand_slot", "target_slot", "potion_slot", "option_index")
                            if c.get(f, -1) != -1]
                    cands.append(" ".join(dict.fromkeys(lab)))
                o = {}
                for b in bufs:
                    arr = obs[b.name][i]
                    if b.name.endswith("_counts"):
                        o[b.name] = decode_counts(arr)
                    else:
                        o[b.name] = rows_of(b.name, b.fields, arr)
                gi = o.get("global_i", {})
                row = {"t": t, "hash": h, "phase": phases.name(gi.get("decision_kind", 0)),
                       "act": int(obs["aux"][i, ax.act_index]) + 1, "floor": int(obs["aux"][i, ax.total_floor]),
                       "cand_n": int(obs["cand_n"][i]), "cands": cands, "action": hist[i][t],
                       "status": int(env.status[i]), "obs": o}
                files[i].write(json.dumps(row, separators=(",", ":")) + "\n")
                acts[i] = hist[i][t]
            if all(ended):
                break
            obs, _, term, trunc, _, _ = env.step(acts)
            for i in range(n):
                if not ended[i] and (term[i] or trunc[i]):
                    h = f"{int(env.state_hash([i])[0]):016x}"
                    files[i].write(json.dumps({"t": t + 1, "end": True, "terminal": True, "hash": h,
                                               "recorded_final_hash": end_hash[i], "status": int(env.status[i]),
                                               "unplayed": len(hist[i]) - t - 1}) + "\n")
                    ended[i] = True
    finally:
        for f in files:
            f.close()
        env.close()
    print(f"traced {n} games -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
