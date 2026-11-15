"""Model inputs v3 (docs/model-inputs-v3-2026-11-15.md): evidence on a real checkpoint.

  python scripts/analysis/inputs_v3_check.py equal ORIG.pt V3.pt --out OUT.json [--per-cat 64] [--threads 3]
      real observations of every decision type from a Fool A10 random-play VecEnv (macros of the checkpoint):
      logits / values / aux heads of ORIG and of its transplant V3 (`sts2train transplant-v3`), bit equality per
      type; how many rows carry non-zero v3 inputs (forecast known, combat_x valid, pair / budget features);
      CPU forward time of both on the same batches.
  python scripts/analysis/inputs_v3_check.py sanity CKPT.pt --seedset fool-a10-dev-s128 --games 16 --out OUT.json
      plays the first GAMES games greedily (loop breaker off, the checkpoint's macros) and checks the new buffers
      against what then happens:
        forecast: for every enemy (by uid) and every move count n, the forecast of the LAST decision with
          moves_done = n is compared with the intents the enemy shows at the FIRST decision with moves_done = n + k
          (k = 1, 2), for every row marked known_k (player-side decisions only, combat_x.valid = 1). Structure (intent count, types, times, card counts) must agree;
          damage is compared too and a damage difference is split by whether the enemy's or the player's powers
          changed in between (forecast damage is at the current modifiers, SPEC §1.1).
        combat_x: at every EndTurn decision with valid = 1, hp_after_enemy_turn against the HP at the next decision
          of the next player turn of the same combat (overall, and on turns where every live enemy's shown intents
          are attacks only).
      Reports the share of live enemy rows whose step 1 / step 2 are known, for boss fights and for all fights.
  python scripts/analysis/inputs_v3_check.py timing ORIG.pt V3.pt --out OUT.json [--batch 256] [--reps 15]
      CPU forward time, flag off (ORIG) against on (its transplant), on the same real Fool A10 batches.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

CATS = ("combat", "rewards_macro", "map", "shop", "shop_remove", "rest", "rest_smith", "event", "prompt")


def _lib():
    from sts2vec import load, schema_of

    from sts2train.features import ModelSpec, bind_spec

    lib = ModelSpec.from_schema(schema_of(load()))
    bind_spec(lib)
    return lib


# ------------------------------------------------------------------------------------------------------------ equal
def collect(spec, macros: str, per_cat: int, threads: int, steps: int = 8000) -> dict:
    from sts2vec import PoolSpec, VecEnv, random_actions

    from sts2train.features import input_buffers

    sys.path.insert(0, str(Path(__file__).parent))
    from inputs_v2_check import classify

    bufs = input_buffers(True, True, True)
    got: dict[str, list] = {}
    env = VecEnv(128, threads=threads, pool=PoolSpec(characters=("FOOL",), ascension=10, count=128,
                                                      seed_prefix="IV3CHK"), seed_text="IV3CHK", macros=macros or None)
    try:
        env.pool.warm()
        rng = np.random.default_rng(13)
        obs = env.reset()
        for _ in range(steps):
            for i, cs in enumerate(classify(obs, spec)):
                for c in cs:
                    lst = got.setdefault(c, [])
                    if len(lst) < per_cat:
                        lst.append({b: np.array(obs[b][i]) for b in bufs})
            if all(len(got.get(c, [])) >= per_cat for c in CATS):
                break
            obs, *_ = env.step(random_actions(rng, obs["cand_n"]))
    finally:
        env.close()
    return {c: {b: np.stack([r[b] for r in rows]) for b in bufs} for c, rows in got.items() if rows}


def cmd_equal(a) -> int:
    import torch

    from sts2train import derived
    from sts2train.features import obs_to_torch
    from sts2train.model import param_count
    from sts2train.ppo import load_checkpoint

    torch.set_num_threads(a.threads)
    lib = _lib()
    m1, _, ck1 = load_checkpoint(a.orig, library=lib)
    m2, _, ck2 = load_checkpoint(a.v3, library=lib)
    assert getattr(m2, "inputs_v3", False), "the second checkpoint must have inputs_v3"
    macros = (ck1.get("config") or {}).get("macros") or ""
    batches = collect(lib, macros, a.per_cat, a.threads)
    res = {"orig": a.orig, "v3": a.v3, "orig_params": param_count(m1), "v3_params": param_count(m2),
           "orig_weights_hash": ck1.get("weights_hash"), "v3_weights_hash": ck2.get("weights_hash"),
           "macros": macros, "transplant": (ck2.get("transplant_v3") or {}), "per_type": {}}
    all_equal = True
    tot = Counter()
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
            pf = derived.pair_features(x2, m2.spec.cols, m2._v3_target_all)
            bg, be = derived.budget_features(x2, m2.spec.cols)
        fx = b["enemy_forecast_x"]
        nz = {"rows": int(l1.shape[0]),
              "enemy_rows_known_1": int((fx[..., 0] == 1).sum()), "enemy_rows_known_2": int((fx[..., 1] == 1).sum()),
              "samples_combat_x_valid": int((b["combat_x"][:, 0] == 1).sum()),
              "cand_rows_pair_nonzero": int((pf.abs().sum(-1) > 0).sum()),
              "samples_budget_g_nonzero": int((bg.abs().sum(-1) > 0).sum()),
              "enemy_rows_budget_e_nonzero": int((be.abs().sum(-1) > 0).sum())}
        tot.update(nz)
        valid = l1 > -1e8
        eq = bool(torch.equal(l1, l2) and torch.equal(v1, v2) and set(h1) == set(h2)
                  and all(torch.equal(h1[k], h2[k]) for k in h1))
        all_equal &= eq
        res["per_type"][cat] = {
            "n": int(l1.shape[0]), "cand_rows": int(valid.sum()), "bit_equal": eq,
            "max_abs_logit_diff": float((l1 - l2)[valid].abs().max()) if valid.any() else 0.0,
            "max_abs_value_diff": float((v1 - v2).abs().max()),
            "same_argmax": bool(torch.equal(l1.argmax(-1), l2.argmax(-1))), "v3_nonzero": nz,
            "forward_ms_orig": round(1000 * (t1 - t0) / reps, 2), "forward_ms_v3": round(1000 * (t2 - t1) / reps, 2)}
        print(cat, json.dumps(res["per_type"][cat]), flush=True)
    res["v3_nonzero_total"] = dict(tot)
    res["all_bit_equal"] = all_equal
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print("totals", json.dumps(dict(tot)))
    print("ALL BIT-EQUAL" if all_equal else "DIFFERENCES FOUND", flush=True)
    return 0 if all_equal else 1


def cmd_timing(a) -> int:
    """CPU forward time of ORIG and its v3 transplant on the same real batches (combat only, and every decision type
    mixed), `reps` alternating timed calls each; median ms."""
    import torch

    from sts2vec import PoolSpec, VecEnv, random_actions

    from sts2train.features import input_buffers, obs_to_torch
    from sts2train.ppo import load_checkpoint

    torch.set_num_threads(a.threads)
    lib = _lib()
    m1, _, ck1 = load_checkpoint(a.orig, library=lib)
    m2, _, _ = load_checkpoint(a.v3, library=lib)
    bufs = input_buffers(True, True, True)
    gi = lib.cols["global_i"]["is_combat"]
    rows = {"combat": [], "mixed": []}
    env = VecEnv(128, threads=a.threads, pool=PoolSpec(characters=("FOOL",), ascension=10, count=128,
                                                       seed_prefix="IV3TIME"), seed_text="IV3TIME",
                 macros=(ck1.get("config") or {}).get("macros") or None)
    try:
        env.pool.warm()
        rng = np.random.default_rng(5)
        obs = env.reset()
        while len(rows["combat"]) < a.batch or len(rows["mixed"]) < a.batch:
            for i in range(len(obs["cand_n"])):
                if obs["cand_n"][i] <= 0:
                    continue
                r = {b: np.array(obs[b][i]) for b in bufs}
                if len(rows["mixed"]) < a.batch:
                    rows["mixed"].append(r)
                if obs["global_i"][i, gi] and len(rows["combat"]) < a.batch:
                    rows["combat"].append(r)
            obs, *_ = env.step(random_actions(rng, obs["cand_n"]))
    finally:
        env.close()
    res = {"threads": a.threads, "batch": a.batch, "reps": a.reps}
    for name, rs in rows.items():
        b = {k: np.stack([r[k] for r in rs]) for k in bufs}
        x1 = obs_to_torch(b, "cpu", buffers=m1.input_buffers)
        x2 = obs_to_torch(b, "cpu", buffers=m2.input_buffers)
        t1, t2 = [], []
        with torch.no_grad():
            m1(x1), m2(x2)                     # warm-up
            for _ in range(a.reps):
                s = time.perf_counter(); m1(x1); t1.append(time.perf_counter() - s)
                s = time.perf_counter(); m2(x2); t2.append(time.perf_counter() - s)
        res[name] = {"off_ms_median": round(1000 * float(np.median(t1)), 2),
                     "on_ms_median": round(1000 * float(np.median(t2)), 2),
                     "ratio": round(float(np.median(t2) / np.median(t1)), 4)}
        print(name, res[name], flush=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    return 0


# ----------------------------------------------------------------------------------------------------------- sanity
KEEP = ("global_i", "relics", "enemies", "enemy_intents", "enemy_powers", "powers_player", "enemy_forecast", "enemy_forecast_x",
        "combat_x", "map_nodes", "cand", "cand_n")


def cmd_sanity(a) -> int:
    import torch

    from sts2vec.evaluate import evaluate as vec_evaluate
    from sts2vec import protocol as PG

    from sts2train.evaluate import checkpoint_macros, greedy_policy
    from sts2train.ppo import load_checkpoint

    torch.set_num_threads(a.threads)
    lib = _lib()
    model, spec, ck = load_checkpoint(a.ckpt, library=lib)
    model.eval()
    macros = checkpoint_macros(ck) or None
    ss = PG.load_seedset(a.seedset)
    ss = PG.validate_seedset({"name": f"{ss['name']}-first{a.games}", "ascension": ss["ascension"],
                              "content": ss["content"], "games": ss["games"][:a.games]})   # a path copy, no id
    act = greedy_policy(model, "cpu", None, None)
    recs: dict[str, list] = defaultdict(list)

    def policy(obs, ctx):
        out = act(obs, ctx)
        for i in np.flatnonzero(ctx.live):
            recs[ctx.keys[i]].append({**{b: np.array(obs[b][i]) for b in KEEP}, "a": int(out[i])})
        return out

    t0 = time.time()
    rep = vec_evaluate(ss, policy, a.run_dir, threads=a.threads, policy_name=f"nn:{Path(a.ckpt).name}:v3sanity",
                       policy_hash=f"weights:{ck.get('weights_hash')}", log=lambda s: None, macros=macros)
    from sts2vec import load, schema_of

    voc = schema_of(load()).vocab
    res = analyse(recs, lib, names={"power": voc.powers.name, "relic": voc.relics.name})
    res.update(checkpoint=a.ckpt, games=a.games, seedset=ss["name"], progress_mean=rep["headline"].get("progress_mean"),
               wall_s=round(time.time() - t0, 1), decisions=sum(len(v) for v in recs.values()))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: v for k, v in res.items() if k != "examples"}, indent=1, default=str))
    bad = res["forecast"].get("structure_disagree", 0) + res["forecast"].get("damage_disagree_same_powers", 0)
    return 0 if bad == 0 else 1


def analyse(recs: dict, lib, names: dict | None = None) -> dict:
    C = lib.cols
    gi, en, ei, fx_c, cx = C["global_i"], C["enemies"], C["enemy_intents"], C["enemy_forecast_x"], C["combat_x"]
    it_names = lib.enum_names["IntentType"]
    attack_types = {i for i, n in enumerate(it_names) if "Attack" in n}
    kinds = lib.enum_names["RunActionKind"]
    k_end = kinds.index("EndTurn")
    mt = lib.enum_names["MapPointType"]
    pt_boss = mt.index("Boss")
    mn = C["map_nodes"]
    F = Counter()
    X = Counter()
    ex: list = []
    share = {"boss": Counter(), "all": Counter()}
    x_diffs: Counter = Counter()

    pp = C["powers_player"]

    def pnames(r):
        rows = r["powers_player"]
        nm = (names or {}).get("power", str)
        return [f"{nm(int(x[pp['power_id']]))}:{int(x[pp['amount']])}" for x in rows if x[pp["power_id"]] != 0]

    def live_uids(r):
        e = r["enemies"]
        return {int(e[j, en["uid"]]) for j in range(e.shape[0]) if e[j, en["present"]] and e[j, en["hp"]] > 0}

    def events_between(cb, t, t2, uid) -> list[str]:
        """Visible events between the forecast (decision t) and its realisation (t2) that the walker's 'if nothing
        changes' cannot know: this enemy shown stunned, an enemy dying (e.g. CORPSE_SLUG's Ravenous stun), an enemy
        joining (summons / respawns)."""
        out = set()
        u0 = live_uids(cb[t])
        for q in cb[t + 1:t2 + 1]:
            if not q["combat_x"][cx["valid"]]:
                continue
            for j in range(q["enemies"].shape[0]):
                if int(q["enemies"][j, en["uid"]]) == uid and q["enemies"][j, en["present"]]:
                    n, sh = shown(q, j)
                    if any(it_names[int(sh[i, 0])] == "Stun" for i in range(n)):
                        out.add("stun_shown")
            u = live_uids(q)
            if u0 - u:
                out.add("enemy_died")
            if u - u0:
                out.add("enemy_joined")
        return sorted(out)

    def shown(r, j):
        n = int(r["enemies"][j, en["intent_n"]])
        n = min(n, r["enemy_intents"].shape[1])
        return n, r["enemy_intents"][j, :n]

    for key, rs in recs.items():
        # split into combats (contiguous is_combat records)
        combats, cur = [], []
        for r in rs:
            if r["global_i"][gi["is_combat"]]:
                cur.append(r)
            elif cur:
                combats.append(cur)
                cur = []
        if cur:
            combats.append(cur)
        for cb in combats:
            m = cb[0]["map_nodes"]
            curcell = m[..., mn["current"]] != 0
            is_boss = bool(curcell.sum() == 1 and int(m[..., mn["point_type"]][curcell][0]) == pt_boss)
            fights = ("boss", "all") if is_boss else ("all",)
            # per uid: md -> (first rec index, last rec index, row j at those)
            first: dict = defaultdict(dict)
            last: dict = defaultdict(dict)
            for t, r in enumerate(cb):
                if not r["combat_x"][cx["valid"]]:
                    continue        # enemy-side prompts (e.g. a curse choice mid enemy turn): intents may be stale
                for j in range(r["enemies"].shape[0]):
                    if not r["enemies"][j, en["present"]] or r["enemies"][j, en["hp"]] <= 0:
                        continue
                    uid = int(r["enemies"][j, en["uid"]])
                    md = int(r["enemy_forecast_x"][j, fx_c["moves_done"]])
                    first[uid].setdefault(md, (t, j))
                    last[uid][md] = (t, j)
                    for f in fights:
                        share[f]["rows"] += 1
                        share[f]["known_1"] += int(r["enemy_forecast_x"][j, fx_c["known_1"]])
                        share[f]["known_2"] += int(r["enemy_forecast_x"][j, fx_c["known_2"]])
            for uid, lmap in last.items():
                for md, (t, j) in lmap.items():
                    r = cb[t]
                    for k in (1, 2):
                        if not r["enemy_forecast_x"][j, fx_c[f"known_{k}"]]:
                            continue
                        tag = f"{'boss' if is_boss else 'other'}_step{k}"
                        if md + k not in first[uid]:
                            F[f"{tag}_unrealised"] += 1      # died / combat over before
                            continue
                        t2, j2 = first[uid][md + k]
                        r2 = cb[t2]
                        n2, sh = shown(r2, j2)
                        nk = int(r["enemy_forecast_x"][j, fx_c[f"intent_n_{k}"]])
                        fc = r["enemy_forecast"][j, k - 1, :nk]
                        F["checks"] += 1
                        F[f"{tag}_checks"] += 1
                        stunned = n2 >= 1 and any(it_names[int(sh[q, 0])] == "Stun" for q in range(n2))
                        same_struct = (nk == n2 and np.array_equal(fc[:, [0, 2, 3]], sh[:, [0, 2, 3]]))
                        if not same_struct:
                            ev = events_between(cb, t, t2, uid)
                            cls = "stunned" if stunned else ("after_visible_event" if ev else "structure")
                            F["structure_disagree" if cls == "structure" else f"{cls}_disagree"] += 1
                            F[f"{tag}_{cls}_disagree"] += 1
                            for e in ev:
                                F[f"event_{e}"] += 1
                            if len(ex) < 40 or (cls == "structure" and len(ex) < 80):
                                ex.append({"game": key, "uid": uid, "md": md, "k": k, "class": cls, "events": ev,
                                           "monster_id": int(r["enemies"][j, en["monster_id"]]),
                                           "forecast": fc.tolist(), "shown": sh.tolist(),
                                           "turns": [int(r["global_i"][gi["turn"]]), int(r2["global_i"][gi["turn"]])]})
                            continue
                        if np.array_equal(fc[:, 1], sh[:, 1]):
                            F["agree"] += 1
                            F[f"{tag}_agree"] += 1
                            continue
                        powers_changed = not (np.array_equal(r["enemy_powers"][j], r2["enemy_powers"][j2])
                                              and np.array_equal(r["powers_player"], r2["powers_player"]))
                        if powers_changed:
                            F["agree_structure_damage_moved_with_powers"] += 1
                            F[f"{tag}_damage_powers_changed"] += 1
                        else:
                            F["damage_disagree_same_powers"] += 1
                            F[f"{tag}_damage_disagree_same_powers"] += 1
                            if len(ex) < 40:
                                ex.append({"game": key, "uid": uid, "md": md, "k": k, "class": "damage",
                                           "forecast": fc.tolist(), "shown": sh.tolist()})
            # combat_x at EndTurn decisions
            for t, r in enumerate(cb):
                cand = r["cand"]
                if r["a"] < 0 or r["a"] >= int(r["cand_n"]) or int(cand[r["a"], C["cand"]["kind"]]) != k_end:
                    continue
                row = r["combat_x"]
                if not row[cx["valid"]]:
                    X["endturn_not_valid"] += 1
                    continue
                turn = int(r["global_i"][gi["turn"]])
                nxt = next((q for q in cb[t + 1:] if int(q["global_i"][gi["turn"]]) > turn), None)
                if nxt is None:
                    X["no_next_turn_in_combat"] += 1
                    continue
                pred = int(row[cx["hp_after_enemy_turn"]])
                actual = int(nxt["global_i"][gi["hp"]])
                attack_only = True
                for j in range(r["enemies"].shape[0]):
                    if not r["enemies"][j, en["present"]] or r["enemies"][j, en["hp"]] <= 0:
                        continue
                    n, sh = shown(r, j)
                    if n == 0 or any(int(sh[q, 0]) not in attack_types for q in range(n)):
                        attack_only = False
                sub = ("attack_only",) if attack_only else ("other",)
                for s in ("all",) + sub:
                    X[f"{s}_checks"] += 1
                    X[f"{s}_exact"] += int(pred == actual)
                if pred != actual:
                    x_diffs[f"{'attack_only' if attack_only else 'other'} actual-pred={actual - pred:+d}"] += 1
                    if attack_only and len(ex) < 60:
                        ex.append({"game": key, "class": "combat_x", "turn": turn, "pred": pred, "actual": actual,
                                   "row": row.tolist(), "hp": int(r["global_i"][gi["hp"]]),
                                   "block": int(r["global_i"][gi["block"]]),
                                   "next_hp": actual, "next_block": int(nxt["global_i"][gi["block"]]),
                                   "player_powers": pnames(r), "next_player_powers": pnames(nxt),
                                   "relics": [(names or {}).get("relic", str)(int(x[0])) for x in r["relics"] if x[0]],
                                   "intents": [shown(r, j)[1].tolist() for j in range(r["enemies"].shape[0])
                                               if r["enemies"][j, en["present"]] and r["enemies"][j, en["hp"]] > 0]})
    out_share = {f: {"rows": s["rows"], "known_1_share": round(s["known_1"] / max(1, s["rows"]), 4),
                     "known_2_share": round(s["known_2"] / max(1, s["rows"]), 4)} for f, s in share.items()}
    X_rates = {s: f"{X[f'{s}_exact']}/{X[f'{s}_checks']}" for s in ("all", "attack_only", "other")}
    return {"forecast": dict(F), "known_share": out_share, "combat_x": dict(X), "combat_x_exact": X_rates,
            "combat_x_mismatch_classes": dict(x_diffs.most_common(30)), "examples": ex}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("equal")
    e.add_argument("orig")
    e.add_argument("v3")
    e.add_argument("--out", required=True)
    e.add_argument("--per-cat", type=int, default=64)
    e.add_argument("--threads", type=int, default=3)
    s = sub.add_parser("sanity")
    s.add_argument("ckpt")
    s.add_argument("--seedset", default="fool-a10-dev-s128")
    s.add_argument("--games", type=int, default=16)
    s.add_argument("--threads", type=int, default=3)
    s.add_argument("--run-dir", required=True)
    s.add_argument("--out", required=True)
    t = sub.add_parser("timing")
    t.add_argument("orig")
    t.add_argument("v3")
    t.add_argument("--out", required=True)
    t.add_argument("--batch", type=int, default=256)
    t.add_argument("--reps", type=int, default=15)
    t.add_argument("--threads", type=int, default=2)
    a = ap.parse_args(argv)
    return {"equal": cmd_equal, "sanity": cmd_sanity, "timing": cmd_timing}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
