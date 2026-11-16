"""Stage-0 check of the actual training workspace, search, replay and optimizer path."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import time

import numpy as np
import torch
from sts2vec import VecEnv

from .ei import ExpertIteration, scratch_slots
from .ei_env import TrainingView
from .features import bind_spec, obs_to_torch
from .ppo import MinibatchUpdater, load_checkpoint, resolve_config
from .runlog import atomic_write_json
from .seedstream import SeedStream, StreamEnv
from .isolation import IsolationGuard


def check(checkpoint, out, *, device="cuda", threads=4, settings=None, limit_s=360.0):
    torch.set_num_threads(min(4, threads))
    model, spec, ck = load_checkpoint(checkpoint, device=device)
    bind_spec(spec)
    settings = settings or {}
    cfg = resolve_config(dict(settings, ei=True, start_mode="stream", overlap="off",
                              start_saves=None, harvest="", teacher="", kick_coef=0, kick_value_coef=0,
                              explore_push=0, explore_push_step=0, dual_clip=0, envs=16, threads=threads,
                              ei_start_update=int(ck.get("updates", 0)), compile="off"), base=ck.get("config", {}))
    cfg.ei_states = min(cfg.ei_states, 4)
    cfg.ei_share = 0
    # Stage 0 tests the machinery, not label quality: accept on any gap (the first label rule) so that a label
    # is found quickly, and skip the R32 re-valuation of accepted labels.
    cfg.ei_shrink = 0.0
    cfg.ei_mix = 0.0          # the mixing rule needs shrink > 0
    cfg.ei_gain_audit = 0.0
    cfg.ei_batch_states = min(cfg.ei_batch_states, 4)
    raw = VecEnv(cfg.envs + scratch_slots(cfg), threads=threads, step_cap=cfg.step_cap, auto_reset=False,
                 pool=None, macros=cfg.macros or None)
    report = dict(ok=False, device=str(device), version="ei-stage0-v1", checkpoint=str(checkpoint),
                  masked_step=raw.supports_step_masked, settings=settings, weights_hash=ck["weights_hash"])
    started = time.perf_counter()
    try:
        env = StreamEnv(TrainingView(raw, cfg.envs), SeedStream("EI_STAGE0", cfg.characters, cfg.ascension,
                        guard=IsolationGuard.from_seedsets()), lookahead=0, prefetch=False)
        env.reset()
        amp = cfg.amp and torch.device(device).type == "cuda"
        probe_dir = Path(out).parent / "stage0-ei-probe"      # keep the probe's records out of RUN/ei-outcomes.jsonl.gz
        probe_dir.mkdir(parents=True, exist_ok=True)
        ei = ExpertIteration(raw, cfg.envs, model, cfg, torch.device(device), amp, probe_dir)
        model.eval()
        searched = seconds = 0
        rejected = Counter()
        for step in range(1200):
            if ei.search.eligible(raw.obs):
                seconds += ei.phase(env, int(ck.get("updates", 0)) + 1)
                searched += ei.phase_metrics["ei_searched"]
                rejected.update(ei.phase_metrics["ei_rejected"])
                if ei.replay.rows:
                    break
            actions, _ = ei.search._forward(raw.obs, np.arange(cfg.envs))
            env.step(actions)
            if time.perf_counter() - started > limit_s:
                break
        if not searched or not ei.replay.rows:
            # what the probe did, for the diagnosis of a failed stage 0
            report.update(searched=searched, search_seconds=seconds, probe_steps=step + 1, totals=dict(ei.totals),
                          probe_rejected=dict(rejected), diagnostic_labels=len(ei.diagnostic_rows),
                          elapsed_seconds=time.perf_counter() - started)
            raise RuntimeError("EI stage0 found no accepted stream label in the bounded search probe")
        ids = list(range(min(cfg.ei_batch_size, len(ei.replay.rows))))
        batch = ei.learn_batch(ids)
        with torch.no_grad():
            logits, value = model(batch["obs"])
            actions = logits.argmax(-1)
            logp = logits.log_softmax(-1).gather(1, actions[:, None]).squeeze(1)
        opt = torch.optim.Adam(model.parameters(), lr=cfg.lr, eps=1e-5)
        updater = MinibatchUpdater(model, opt, cfg, amp, torch.device(device))    # bf16 on the GPU, as in training
        # The existing PPO updater performs both backward calls, combined clipping and one Adam step.
        args = [batch["obs"], actions, logp, torch.zeros_like(value), value, value]
        if cfg.aux_heads:
            args.extend([torch.zeros_like(value)] * 4)
        model.train()
        updater(*args, compiled=False, ei_batch=batch, ei_coef=max(cfg.ei_coef, 1e-6), ei_cap=cfg.ei_grad_cap)
        ei.replay.consume(ids)
        restored = ExpertIteration(raw, cfg.envs, model, cfg, torch.device(device), amp,
                                   probe_dir, state=ei.state_dict())
        assert len(restored.replay.rows) == len(ei.replay.rows)
        report.update(ok=True, searched=searched, labels=len(ei.replay.rows), search_seconds=seconds,
                      seconds_per_searched_state=seconds / searched, first_imitation_loss=updater.ei_loss,
                      replay_resume=True, elapsed_seconds=time.perf_counter() - started,
                      fingerprint=ei.fingerprint, last_phase=ei.phase_metrics)
    except Exception as exc:
        import traceback
        report["traceback"] = traceback.format_exc()
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        raw.close()
        atomic_write_json(Path(out), report)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--settings", default="{}")
    ap.add_argument("--seconds", type=float, default=360.0, help="time allowed to find a first label")
    a = ap.parse_args(argv)
    import json
    report = check(a.checkpoint, a.out, device=a.device, threads=a.threads, settings=json.loads(a.settings),
                   limit_s=a.seconds)
    print(json.dumps({k: v for k, v in report.items() if k != "last_phase"}))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
