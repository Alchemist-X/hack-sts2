#!/usr/bin/env python3
"""Last, budget-bounded S1 evaluation. Publish only complete, replay-audited chunks.

The N evaluation's ordered seedset, checkpoint hash and macros define the paired games.
Every completed chunk is durable before the next subprocess starts. A retry keeps them.
Only the standard library is needed here. The evaluator uses the installed trainer wheel.
"""
from __future__ import annotations

import argparse
import json
import math
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import fool_common as C

CHUNK_GAMES = 16


def write_json(path: Path, value) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def game_key(game) -> str:
    return f"{game['character']}-{game['seed']}"


def validate_chunk(path: Path, keys: list[str], weights_hash: str, preset: str) -> None:
    cfg = C.read_json(path / "config.json", {})
    report = C.read_json(path / "report.json", {})
    fs = C.read_json(path / "fsearch_report.json", {})
    if cfg.get("weights_hash") != weights_hash or cfg.get("eval_setting") != dict(setting="S", preset=preset):
        raise ValueError("chunk checkpoint or setting differs from N / requested S preset")
    if [game_key(g) for g in cfg.get("seedset", {}).get("games", [])] != keys:
        raise ValueError("chunk games differ from the ordered N subset")
    summaries = C.game_summaries(path)
    if (len(summaries) != len(keys) or {s["key"] for s in summaries} != set(keys) or
            not all(s.get("replayable") and C.finite(s.get("progress")) for s in summaries)):
        raise ValueError("chunk summaries are incomplete or fail replay")
    if report.get("headline", {}).get("replayable") != len(keys) or fs.get("preset") != preset:
        raise ValueError("chunk report fails replay or preset check")
    if any(report.get("headline", {}).get("results", {}).get(k, 0) for k in ("error", "crashed", "aborted")):
        raise ValueError("chunk has failed games")


def run(a) -> int:
    started = time.monotonic()
    deadline = started + a.seconds
    out, baseline = Path(a.out), Path(a.baseline)
    out.mkdir(parents=True, exist_ok=True)
    cfg = C.read_json(baseline / "config.json", {})
    ss = cfg["seedset"]
    if cfg.get("greedy") is not True or cfg.get("loop_breaker", {}).get("mode") != "off" or cfg.get("fight_search"):
        raise ValueError("paired baseline must be N (greedy, breaker off)")
    weights_hash = cfg["weights_hash"]
    if not weights_hash or Path(cfg["checkpoint"]).resolve() != Path(a.checkpoint).resolve():
        raise ValueError("paired baseline used a different final checkpoint")
    ck_stat = Path(a.checkpoint).stat()
    identity = dict(checkpoint=str(Path(a.checkpoint).resolve()), weights_hash=weights_hash,
                    checkpoint_size=ck_stat.st_size, checkpoint_mtime_ns=ck_stat.st_mtime_ns,
                    preset=a.preset, seedset=ss, macros=cfg.get("limits", {}).get("macros"), device=a.device,
                    threads=a.threads, requested_games=a.games, chunk_games=CHUNK_GAMES)
    previous = C.read_json(out / "identity.json")
    if previous is not None and previous != identity:
        raise ValueError("search output belongs to another checkpoint, subset or configuration")
    write_json(out / "identity.json", identity)
    games = ss["games"][:a.games]
    wanted = [game_key(g) for g in games]
    base_progress = C.game_progress(baseline)
    if any(k not in base_progress or not C.finite(base_progress[k]) for k in wanted):
        raise ValueError("N summaries missing for requested games")
    selected = {s["key"]: s for s in C.game_summaries(baseline) if s["key"] in wanted}
    if not all(s.get("replayable") for s in selected.values()):
        raise ValueError("N subset fails replay")
    completed = []
    status, error = "running", None
    chunks = math.ceil(len(games) / CHUNK_GAMES)
    (out / "games").mkdir(exist_ok=True)

    def publish():
        keys = [game_key(g) for g in games[:sum(n for _, n in completed)]]
        keyset = set(keys)
        network = C.eval_overview(baseline, keys=keyset)
        search = C.eval_overview(out, keys=keyset)
        paired = C.paired({k: v for k, v in C.game_progress(out).items() if k in keyset},
                          {k: base_progress[k] for k in keys})
        if len(keys) == 1:
            delta = C.game_progress(out)[keys[0]] - base_progress[keys[0]]
            paired = dict(n=1, mean=delta, lo=None, hi=None,
                          better=int(delta > 1e-12), worse=int(delta < -1e-12), same=int(abs(delta) <= 1e-12))
        result = dict(setting="S", preset=a.preset, status=status, error=error, requested_games=a.games,
                      available_games=len(games), games=len(keys), keys=keys, chunks=len(completed),
                      total_chunks=chunks, network=network, search=search, paired=paired,
                      weights_hash=weights_hash, wall_s=round(time.monotonic() - started, 3))
        counters = ("searched", "overrides", "rollouts", "rollout_errors", "rollout_capped", "no_valid",
                    "fwd_rows", "fwd_calls", "sync_checks", "t_forward", "t_features", "t_env_rollout", "wall_s")
        costs = [C.read_json(out / "chunks" / f"{i:03d}" / "fsearch_report.json", {}) for i, _ in completed]
        result["cost"] = {k: sum(c.get(k, 0) for c in costs) for k in counters}
        write_json(out / "report.json", result)
        write_json(out / "paired.json", dict(preset=a.preset, settings=["N", "S"], keys=keys,
                                             network=network, search=search, paired=paired))

    publish()
    for i in range(chunks):
        group = games[i * CHUNK_GAMES:(i + 1) * CHUNK_GAMES]
        keys = [game_key(g) for g in group]
        part = out / "chunks" / f"{i:03d}"
        try:
            if not (part / "COMPLETE.json").exists():
                left = deadline - time.monotonic() - 5
                if left < 1:
                    status = "timed_out"
                    break
                # An interrupted chunk is replaceable. Finished chunks are never removed.
                if part.exists():
                    shutil.rmtree(part)
                part.parent.mkdir(parents=True, exist_ok=True)
                seedfile = part.parent / f"{i:03d}-seedset.json"
                sub = {k: v for k, v in ss.items() if k not in ("games", "sha256", "id", "frozen", "version")}
                sub.update(name=f"{ss['name']}-search-{i:03d}", games=group)
                write_json(seedfile, sub)
                macros = cfg.get("limits", {}).get("macros") or "none"
                if isinstance(macros, list):
                    macros = ",".join(macros)
                command = shlex.split(a.evaluator) + ["--checkpoint", a.checkpoint, "--seedset", str(seedfile),
                    "--out", str(part), "--fight-search-preset", a.preset, "--device", a.device,
                    "--threads", str(a.threads), "--loop-breaker", "off", "--macros", macros]
                with (out / f"chunk-{i:03d}.log").open("a") as log:
                    subprocess.run(command, timeout=left, check=True, stdout=log, stderr=subprocess.STDOUT)
                validate_chunk(part, keys, weights_hash, a.preset)
                write_json(part / "COMPLETE.json", dict(preset=a.preset, keys=keys))
            else:
                validate_chunk(part, keys, weights_hash, a.preset)
            for key in keys:
                shutil.copy2(part / "games" / f"{key}.summary.json", out / "games" / f"{key}.summary.json")
            completed.append((i, len(keys)))
            publish()
        except subprocess.TimeoutExpired:
            status = "timed_out"
            break
        except Exception as exc:
            status, error = "failed", f"{type(exc).__name__}: {exc}"
            break
    else:
        status = "complete"
    publish()
    print(f"final search {a.preset} {status}, {sum(n for _, n in completed)}/{len(games)} games", flush=True)
    return 0 if status == "complete" else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for flag in ("checkpoint", "baseline", "out"):
        ap.add_argument("--" + flag, required=True)
    ap.add_argument("--preset", choices=("S1",), required=True)
    ap.add_argument("--games", type=int, default=128)
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--evaluator", default="python3 -m sts2train.fsearch_eval")
    a = ap.parse_args(argv)
    if a.games < 1 or a.seconds <= 0 or a.threads < 1:
        ap.error("games, seconds and threads must be positive")
    try:
        return run(a)
    except Exception as exc:
        print(f"final search failed: {type(exc).__name__}: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
