"""Network-only protocol evaluator with optional honest fight search. No external services."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--seedset", required=True)
    ap.add_argument("--chunk", metavar="I/N")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fight-search", choices=("off", "boss", "elite+boss", "all"), default="off")
    ap.add_argument("--fs-k", type=int, default=6)
    ap.add_argument("--fs-r", type=int, default=8)
    ap.add_argument("--fs-when", choices=("always", "unsure"), default="always")
    ap.add_argument("--fs-unsure-p", type=float, default=0.9)
    ap.add_argument("--fs-seed", type=int, default=0)
    ap.add_argument("--threads", type=int, default=4, help="environment and torch intra-op threads")
    ap.add_argument("--device", default="cpu")
    a = ap.parse_args(argv)
    if min(a.threads, a.fs_k, a.fs_r) < 1 or not 0 <= a.fs_unsure_p <= 1:
        ap.error("threads, K and R must be positive; unsure-p must be in [0, 1]")
    import torch

    from .evaluate import evaluate

    torch.set_num_threads(a.threads)
    torch.set_num_interop_threads(1)
    cfg = None if a.fight_search == "off" else dict(rooms=a.fight_search, K=a.fs_k, R=a.fs_r,
                                                 when=a.fs_when, unsure_p=a.fs_unsure_p, seed=a.fs_seed)
    t0 = time.perf_counter()
    # Load outside inference_mode: the effect-table cache reads parameter version counters.
    # Search forwards themselves use inference_mode after model construction.
    rep = evaluate(a.seedset, a.checkpoint, a.out, chunk=a.chunk, threads=a.threads,
                   device=a.device, fight_search=cfg, log=lambda message: print(message, flush=True))
    wall = time.perf_counter() - t0
    out = Path(a.out)
    if cfg is None:
        (out / "fsearch.jsonl").write_text("", encoding="utf-8")
        (out / "fsearch_report.json").write_text(json.dumps({"mode": "off", "searched": 0,
                                                           "overrides": 0, "per_fight": []}), encoding="utf-8")
    p = out / "fsearch_report.json"
    fs = json.loads(p.read_text(encoding="utf-8"))
    fs.update(wall_s=wall, games=rep["headline"]["games"], threads=a.threads, device=a.device)
    p.write_text(json.dumps(fs, indent=1), encoding="utf-8")
    print(json.dumps({"headline": rep["headline"], "searched": fs["searched"],
                      "overrides": fs["overrides"], "wall_s": wall}), flush=True)
    return int(rep["headline"]["replayable"] != rep["headline"]["games"])


if __name__ == "__main__":
    raise SystemExit(main())
