"""CPU pilot of the Expert-Iteration labels with a real checkpoint: no learning, no GPU.

Run: plays training-stream games with the SAMPLED policy (as the trainer's collection does), searches the elite /
boss decisions it meets with the trainer's own search phase (``ExpertIteration.phase``), and re-values EVERY searched
root on fresh R32 copies with their own seeds. All records go to ``<out>/ei-outcomes.jsonl.gz``.

Report (``--report DIR``): scores label rules offline on those records. For a rule (temperature, shrink) and a root,
the label is what ``policy_target`` builds from the R8 copies; its INDEPENDENT gain is the value of that target minus
the value of the prior on the R32 copies (leaf units: about one per won fight). A rule is worth using only if the
mean independent gain of its accepted labels is above zero; ``per searched root`` = mean over all roots (0 where the
rule refuses), the number that says how much teaching a second of search buys. The mixing rule (``mix``, the
trainer's default) is scored first, overall and per act and room type; the exponential tilt grid follows.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import time
from pathlib import Path

import numpy as np

GRID = [(t, s) for s in (0.0, 0.5, 1.0, 1.5, 2.0) for t in (0.1, 0.2, 0.4)]
MIX_GRID = [(m, s) for m in (0.3, 0.5) for s in (1.0, 2.0, 3.0)]


def run(a) -> int:
    import torch
    from sts2vec import VecEnv

    from .ei import ExpertIteration, scratch_slots
    from .ei_env import TrainingView
    from .features import bind_spec
    from .isolation import IsolationGuard
    from .ppo import load_checkpoint, resolve_config
    from .seedstream import SeedStream, StreamEnv

    torch.set_num_threads(a.threads)
    torch.set_num_interop_threads(1)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    model, spec, ck = load_checkpoint(a.checkpoint, device="cpu")
    bind_spec(spec)
    update = int(ck.get("updates", 0))
    cfg = resolve_config(dict(ei=True, start_mode="stream", overlap="off", start_saves=None, harvest="", teacher="",
                              kick_coef=0, kick_value_coef=0, explore_push=0, explore_push_step=0, dual_clip=0,
                              envs=a.envs, threads=a.threads, ei_start_update=update, compile="off", ei_share=0,
                              ei_states=a.batch, ei_batch_states=a.batch, ei_k=a.k, ei_r=a.r, ei_rooms=a.rooms,
                              ei_audit_fraction=1.0, ei_gain_audit=0.0, ei_gate_min=0, ei_seed=a.seed),
                         base=ck.get("config", {}))
    raw = VecEnv(cfg.envs + scratch_slots(cfg), threads=a.threads, step_cap=cfg.step_cap, auto_reset=False, pool=None,
                 macros=cfg.macros or None)
    try:
        env = StreamEnv(TrainingView(raw, cfg.envs), SeedStream(a.seed_text, cfg.characters, cfg.ascension,
                                                                guard=IsolationGuard.from_seedsets()),
                        lookahead=0, prefetch=False)
        env.reset()
        ei = ExpertIteration(raw, cfg.envs, model, cfg, torch.device("cpu"), False, out)
        model.eval()
        rng = np.random.default_rng(a.seed)
        searched = accepted = step = phases = 0
        last, t0 = -a.gap, time.time()
        print(json.dumps(dict(event="start", checkpoint=str(a.checkpoint), update=update, weights=ck.get("weights_hash"),
                              envs=cfg.envs, k=cfg.ei_k, r=cfg.ei_r, rooms=cfg.ei_rooms, ascension=cfg.ascension)),
              flush=True)
        while searched < a.roots and time.time() - t0 < a.hours * 3600:
            if step - last >= a.gap and ei.search.eligible(raw.obs):
                ei.phase(env, update + 1)
                m = ei.phase_metrics
                searched += m["ei_searched"]
                accepted += m["ei_accepted"]
                phases += 1
                last = step
                print(json.dumps(dict(event="phase", searched=searched, accepted=accepted, steps=step,
                                      minutes=round((time.time() - t0) / 60, 1), strata=m["ei_sample_strata"],
                                      rejected=m["ei_rejected"], audit_agreement=m["ei_audit_agreement"])), flush=True)
            _, chunks = ei.search._forward(raw.obs, np.arange(cfg.envs))
            lg = np.concatenate(chunks).astype(np.float64)
            p = np.exp(lg - lg.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            env.step(np.array([rng.choice(p.shape[1], p=row) for row in p], np.int32))
            step += 1
        done = dict(event="done", searched=searched, accepted=accepted, steps=step, phases=phases,
                    minutes=round((time.time() - t0) / 60, 1))
        print(json.dumps(done), flush=True)
        (out / "pilot.json").write_text(json.dumps(done))
    finally:
        raw.close()
    print(report(out), flush=True)
    return 0


def load(directory):
    """(prior, candidates, R8 leaves, R8 valid, R32 means, stratum) of every root whose R32 audit is usable."""
    roots = []
    with gzip.open(Path(directory) / "ei-outcomes.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            audit = r.get("audit")
            if not audit:
                continue
            fresh = np.array(audit["leaf"], dtype=np.float64)
            ok = np.isfinite(fresh).all(1)
            if ok.sum() < 24:
                continue
            roots.append((np.array(r["old_prob"], np.float32), np.array(r["candidate_indices"]),
                          np.array(r["leaf"], dtype=np.float64), np.array(r["valid"], bool), fresh[ok].mean(0),
                          r["provenance"]["stratum"]))
    return roots


def stat(values):
    v = np.asarray(values, np.float64)
    if len(v) < 2:
        return (float(v.mean()) if len(v) else float("nan")), float("nan")
    return float(v.mean()), float(v.std(ddof=1) / math.sqrt(len(v)))


def mix_line(roots, mix, shrink):
    """One row of the mixing-rule table over ``roots``; the gain is unweighted, as the trainer's gain audit has it."""
    from .ei import policy_target

    gains, moves = [], []
    for prior, c, leaves, valid, fresh, _ in roots:
        target, _ = policy_target(prior, c, np.where(valid, leaves, np.nan).astype(np.float32), valid,
                                  shrink=shrink, mix=mix)
        if target is None:
            continue
        gains.append(float((target["target_prob"][c].astype(np.float64) - prior[c]) @ fresh) / float(prior[c].sum()))
        moves.append(target["label_move"])
    n = len(roots)
    m, se = stat(gains)
    per_root, per_root_se = stat(gains + [0.0] * (n - len(gains)))
    return (f"{len(gains):4d}/{n} | {np.mean(moves) if moves else float('nan'):.3f} | {m:+.5f} +- {se:.5f} "
            f"({m - 1.96 * se:+.5f}) | {per_root:+.5f} +- {per_root_se:.5f} | {sum(g < 0 for g in gains)}")


def report(directory) -> str:
    from .ei import policy_target

    roots = load(directory)
    n = len(roots)
    lines = [f"label pilot: {n} searched roots with a usable R32 audit"]
    if not n:
        return lines[0]
    best, own, override = [], [], 0
    for prior, c, leaves, valid, fresh, _ in roots:
        common = valid.all(1)
        if common.sum() < 2:
            continue
        hi = int(np.nanmean(np.where(valid, leaves, np.nan)[common], 0).argmax())
        best.append(fresh[hi] - fresh[0])
        own.append(fresh[0])
        override += hi != 0
    m, se = stat(best)
    lines.append(f"playing the search's best move instead of the network's own: independent gain {m:+.4f} +- {se:.4f} "
                 f"per root (network's own choice is worth {np.mean(own):.3f}); the search changes the move on "
                 f"{override}/{len(best)} roots")
    lines.append("mixing rule: mix shrink | accepted/roots | mean label_move | independent gain per accepted label "
                 "(lower 95%) | gain per searched root | accepted with negative gain")
    for mix, shrink in MIX_GRID:
        lines.append(f"  {mix:3.1f} {shrink:3.1f} | " + mix_line(roots, mix, shrink))
    lines.append("mixing rule mix 0.3 shrink 2.0 by act/room: same columns")
    groups = {}
    for root in roots:
        groups.setdefault("/".join(root[5].split("/")[:2]), []).append(root)
    for key in sorted(groups):
        lines.append(f"  {key:12s} | " + mix_line(groups[key], 0.3, 2.0))
    lines.append("temperature shrink | accepted | gain per accepted label | gain per searched root")
    for temperature, shrink in GRID:
        gains = []
        for prior, c, leaves, valid, fresh, _ in roots:
            target, _ = policy_target(prior, c, np.where(valid, leaves, np.nan).astype(np.float32), valid,
                                      temperature=temperature, shrink=shrink)
            if target is None:
                continue
            mass = float(prior[c].sum())
            gains.append(target["weight"] * float((target["target_prob"][c].astype(np.float64) - prior[c]) @ fresh) / mass)
        m, se = stat(gains)
        per_root = float(np.sum(gains)) / n
        per_root_se = float(np.std(gains + [0.0] * (n - len(gains)), ddof=1) / math.sqrt(n)) if n > 1 else float("nan")
        lines.append(f"  {temperature:4.2f}  {shrink:3.1f} | {len(gains):4d}/{n} | {m:+.5f} +- {se:.5f} | "
                     f"{per_root:+.5f} +- {per_root_se:.5f}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", metavar="DIR", help="score label rules on an existing pilot directory and exit")
    ap.add_argument("--checkpoint")
    ap.add_argument("--out")
    ap.add_argument("--roots", type=int, default=400)
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--envs", type=int, default=64)
    ap.add_argument("--batch", type=int, default=8, help="roots searched per phase")
    ap.add_argument("--gap", type=int, default=4, help="environment steps between two search phases")
    ap.add_argument("--k", type=int, default=6)
    ap.add_argument("--r", type=int, default=8)
    ap.add_argument("--rooms", default="elite+boss")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--seed-text", default="EI_PILOT")
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args(argv)
    if a.report:
        print(report(a.report))
        return 0
    if not a.checkpoint or not a.out:
        ap.error("--checkpoint and --out are required for a run")
    return run(a)


if __name__ == "__main__":
    raise SystemExit(main())
