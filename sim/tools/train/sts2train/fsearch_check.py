"""Stage-0 CPU/device agreement on four replayed public boss-fight decisions.

Uses the start's ordinary baseline histories, keeping all test-set games untouched.
Requires at least 3/4 identical choices, valid completed rollouts and byte-equal mirrors.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from types import SimpleNamespace


def same_scores(x, y, atol=0.005, rtol=1e-4) -> bool:
    """Candidate values of two searches agree; a candidate without a valid copy (None) must be None in both."""
    if x is None or y is None:
        return x is None and y is None
    return len(x) == len(y) and all((p is None) == (q is None) and (p is None or abs(p - q) <= atol + rtol * abs(q))
                                    for p, q in zip(x, y))


def check(checkpoint, baselines, *, preset="S1", device="cuda", threads=4) -> dict:
    import numpy as np
    import torch
    from sts2vec import load, schema_of
    from sts2vec.evaluate import _make_env
    from .eval_settings import fight_search_preset
    from .features import ModelSpec, bind_spec
    from .fsearch import FightSearcher
    from .ppo import load_checkpoint

    t0 = time.perf_counter()
    # Match the full-precision evaluator, including its effect-table cache and v3/v4 modules.
    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    if torch.device(device).type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
    model, spec, ck = load_checkpoint(checkpoint, "cpu", library=ModelSpec.from_schema(schema_of(load())))
    model.eval()
    bind_spec(spec)
    samples = []
    for directory in map(Path, baselines):
        cfg = json.loads((directory / "config.json").read_text())
        if cfg.get("weights_hash") != ck.get("weights_hash"):
            raise ValueError("stage-0 baseline used different checkpoint weights")
        ss = cfg["seedset"]
        macros = cfg.get("limits", {}).get("macros") or None
        summaries = {s["key"]: s for p in (directory / "games").glob("*.summary.json")
                     for s in [json.loads(p.read_text())] if s.get("boss_entry") and s.get("replayable")}
        for game in ss["games"]:
            key = f"{game['character']}-{game['seed']}"
            summary = summaries.get(key)
            if summary is None:
                continue
            single = dict(ss, games=[game])
            with _make_env(single, threads, 1 << 30, 0, macros=macros) as env:
                obs = env.reset(start_ids=np.array([0], np.int32))
                G, M = env.schema.cols("global_i"), env.schema.cols("map_nodes")
                kinds = env.schema.vocab.enums["MapPointType"]
                for n, action in enumerate(summary["history_actions"]):
                    gi = obs["global_i"][0]
                    row, col = int(gi[G.map_row]), int(gi[G.map_col])
                    boss = (gi[G.is_combat] and row >= 0 and col >= 0 and
                            int(obs["map_nodes"][0, row, col, M.point_type]) == kinds.index_of("Boss"))
                    discard = (int(obs["cand"][0, action, env.schema.cols("cand").kind]) ==
                               env.schema.vocab.enums["RunActionKind"].index_of("DiscardPotion"))
                    if boss and obs["cand_n"][0] >= 2 and not discard:
                        samples.append((key, ss["ascension"], ss["content"], macros,
                                        summary["history_actions"][:n], {k: v.copy() for k, v in obs.items()}))
                        if len(samples) == 4:
                            break
                    obs = env.step(np.array([action], np.int32))[0]
            if len(samples) == 4:
                break
        if len(samples) == 4:
            break
    if len(samples) != 4:
        raise RuntimeError(f"need four public boss decisions in stage-0 baselines, found {len(samples)}")
    results = []
    for target in ("cpu", device):
        model.to(target).eval()
        chosen, stats, searches = [], [], []
        for key, asc, content, macros, history, obs in samples:
            fs = FightSearcher(model, **fight_search_preset(preset), device=target, threads=threads,
                               content=content, macros=macros, log=lambda _: None)
            try:
                fs._init(SimpleNamespace(keys=[key], ascension=asc))
                for action in history:
                    actions = np.full(fs.N, -1, np.int32)
                    actions[0] = action
                    fs.env.step(actions)
                    fs.hist[0].append(action)
                fs._check_sync(obs, np.array([True]))
                fs.cur[0] = (0, 0)
                fs.fights[(0, 0)] = dict(room="Boss", act=1, searched=0, overrides=0, search_s=0)
                action = fs._forward(obs, np.array([0]))[0]
                fs._search(obs, np.array([0]), action)
                if (fs.st["searched"] != 1 or fs.st["rollout_errors"] or fs.st["rollout_capped"] or
                        fs.st["no_valid"]):
                    raise RuntimeError(f"invalid self-check search on {target}: {fs.st}")
                chosen.append(int(action[0]))
                stats.append(dict(fs.st))
                searches.append(dict(fs.records[0]))
            finally:
                fs.close()
        results.append(dict(device=target, choices=chosen, stats=stats, searches=searches))
    agreement = sum(a == b for a, b in zip(results[0]["choices"], results[1]["choices"])) / 4
    # Compare the outcome estimates too. Agreement caused by all-loss ties can hide a broken device path.
    outcome_matches = []
    for cpu, target in zip(results[0]["searches"], results[1]["searches"]):
        outcome_matches.append(cpu["candidates"] == target["candidates"] and
                               cpu["counts"] == target["counts"] and cpu["won"] == target["won"] and
                               same_scores(cpu["scores"], target["scores"]))
    outcome_agreement = sum(outcome_matches) / 4
    return dict(ok=agreement >= 0.75 and outcome_agreement >= 0.75,
                outcome_agreement=outcome_agreement, preset=preset, checkpoint=str(checkpoint),
                weights_hash=ck.get("weights_hash"), device=device, decisions=4, agreement=agreement,
                required_agreement=0.75, seconds=time.perf_counter() - t0, results=results,
                samples=[dict(key=s[0], decision=len(s[4]), room="Boss") for s in samples])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--baseline", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preset", choices=("S1",), required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args(argv)
    try:
        result = check(a.checkpoint, a.baseline, preset=a.preset, device=a.device, threads=a.threads)
    except Exception as exc:
        result = dict(ok=False, preset=a.preset, device=a.device, error=f"{type(exc).__name__}: {exc}")
    Path(a.out).write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "results"}), flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
