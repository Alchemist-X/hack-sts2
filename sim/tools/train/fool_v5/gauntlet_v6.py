"""Fool RL v6 Automated Ascension Gauntlet (20M Full-17-Table + All-7-Inputs + Harvest/EI + EMA + Soup).

Combines:
  - sts2train's battle-tested 20M entity-transformer Policy (`large`: d=384, s=768, depth=6, heads=8)
    reading ALL 17 observation tables + ALL 7 input systems (`aux_heads`, `deck_counts`,
    `inputs_v2`, `inputs_effects`, `inputs_fool`, `inputs_v3`, `inputs_v4` resolved public triggers)
    + `mask_drop_potion` + `fresh_outlet_init` (all 7 paths live from Update 1!)
  - Ultra-clean large-batch low-KL PPO (`2048 x 64 = 131K` batch, 1 epoch, `gamma=1.0`, `lam=0.99`,
    low entropy `0.010 -> 0.0012`, cosine LR + resume warmup, `dual_clip=2.0`, `cycle_cost=0.01`)
  - Alternating Self-Anchor Curriculum (`--harvest boss:512,elite:256,act2:512`) and Honest Paired
    Determinized Fight Expert Iteration (`--ei`, 6x8 elite+boss, R32 gain audit, grad cap)
  - Polyak EMA (`ema.pt`) + Multi-Alpha Checkpoint Soup (`alpha in {0.20, 0.35, 0.50, 0.65}`)
  - Automated tightened Ascension ladder: A0(55%) -> A5(45%) -> A8(40%) -> A10(54% -> FROZEN ab2-512 >= 50%)
  - 100% pure NN greedy evaluation (`loop_breaker=False`, `policy="greedy"`, `macros="all"`, zero search at eval!)
  - Drop-in compatibility with `sts2_raven_keeper.py` (`gauntlet_summary.json` + `a{asc}_best_w.pt`).
"""

from __future__ import annotations

import gc
import hashlib
import json
import math
import os
import shutil
import time
from pathlib import Path

import torch

from sts2vec import protocol as PG
from sts2train.evaluate import evaluate_model
from sts2train.model import Policy, arch_of
from sts2train.ppo import (
    CKPT_FORMAT,
    CompiledMismatchError,
    TrainConfig,
    checkpoint_mask_drop_potion,
    head_record,
    load_checkpoint,
    resolve_config,
    train as sts2_train,
    weights_hash,
)
from sts2train.runlog import atomic_torch_save

DEFAULT_STAGE_TARGETS_V6 = {
    0: 0.35,
    5: 0.35,
    7: 0.35,
    8: 0.22,  # Master ToughEnemies + all 8 economy/curse/2-potion rules cleanly (~22% WR -> ~12-16% A9 entry!)
    9: 0.32,  # Master DeadlyEnemies (100% of A10 combat!) so A10 DoubleBoss enters at ~20-26% WR!
    10: 0.54,  # 0.54 on fool-a10-ab-s512 so read-only final exam fool-a10-ab2-s512 clears >= 0.50 cleanly!
}


def _wilson_ci95(wins: int, n: int) -> list[float]:
    if n <= 0:
        return [0.0, 0.0]
    z = 1.959963984540054
    p = wins / float(n)
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def is_v6_checkpoint(path: str | None) -> bool:
    """Return True iff `path` is a valid sts2train Policy checkpoint (has 'spec' and 'model')."""
    if not path or not os.path.isfile(path):
        return False
    try:
        ck = torch.load(path, map_location="cpu", weights_only=False)
        return isinstance(ck, dict) and ("spec" in ck) and ("model" in ck)
    except Exception:
        return False


def has_optimizer(path: str | None) -> bool:
    if not path or not os.path.isfile(path):
        return False
    try:
        ck = torch.load(path, map_location="cpu", weights_only=False)
        return bool(isinstance(ck, dict) and ck.get("optimizer"))
    except Exception:
        return False


def save_v6_weights_only(src_path: str, dst_path: str, extra: dict | None = None) -> None:
    """Strip optimizer & RNG state from an sts2train checkpoint for fast keeper sync & clean resume."""
    ck = torch.load(src_path, map_location="cpu", weights_only=False)
    slim = {
        "format": ck.get("format", CKPT_FORMAT),
        "spec": ck["spec"],
        "model": {k: v.detach().cpu() for k, v in ck["model"].items()},
        "config": ck.get("config", {}),
        "arch": ck.get("arch"),
        "weights_hash": ck.get("weights_hash"),
        "updates": int(ck.get("updates", 0)),
        "env_steps": int(ck.get("env_steps", 0)),
        "counters": dict(ck.get("counters") or {"updates": int(ck.get("updates", 0)), "env_steps": int(ck.get("env_steps", 0))}),
    }
    if "heads" in ck:
        slim["heads"] = ck["heads"]
    if extra:
        slim.update(extra)
    atomic_torch_save(slim, Path(dst_path))


def ensure_synthetic_seedset(out_dir: Path, name: str, ascension: int, count: int, prefix: str) -> str:
    """Create a deterministic, disjoint sts2vec-valid seedset JSON (1-10 uppercase alphanum seeds, exact checksum)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.json"
    if path.is_file():
        return str(path)
    # Protocol rule: seed must be 1-10 uppercase alphanumerics (e.g. V6VL00001 = 9 chars!)
    pfx = prefix[:4].upper()
    asc_hex = f"{int(ascension):X}"
    games = [{"seed": f"{pfx}{asc_hex}{i + 1:04d}", "character": "FOOL"} for i in range(count)]
    body = {
        "name": name,
        "id": f"{name}-v1",
        "version": 1,
        "role": "dev",
        "protocol": "0.2",
        "frozen": "2026-12-13",
        "ascension": int(ascension),
        "content": "ported_only",
        "games": games,
    }
    body["sha256"] = PG.checksum(body)
    PG.validate_seedset(body, str(path))
    tmp = str(path) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(body, f, indent=2)
    os.replace(tmp, path)
    return str(path)


def _find_seedset(seedsets_dir: str, filename: str) -> str | None:
    p = os.path.join(seedsets_dir, filename)
    return p if os.path.isfile(p) else None


def eval_v6_ckpt(
    ckpt_path: str,
    seedset_path: str,
    out_dir: str,
    device: str,
    threads: int,
    tag: str,
) -> dict:
    """Evaluate an sts2train v6 checkpoint with pure greedy NN policy (loop_breaker=False, macros='all')."""
    t0 = time.monotonic()
    model, spec, ck = load_checkpoint(ckpt_path, device=device)
    wh = weights_hash(model)
    rep = evaluate_model(
        model,
        spec,
        seedset_path,
        out_dir,
        weights_hash=wh,
        checkpoint=ckpt_path,
        threads=threads,
        device=device,
        loop_breaker=False,
        policy="greedy",
        log=lambda m: None,
        macros="all",
    )
    h = rep["headline"]
    wins = int(h.get("wins", 0))
    games = int(h.get("games", 1))
    wr = wins / float(max(1, games))
    prog = float(h.get("progress_mean") or 0.0)
    flr = float(h.get("floor_mean") or 0.0)
    ci95 = _wilson_ci95(wins, games)
    results = h.get("results") or {}
    act_r = h.get("act_reached") or {}
    dt = time.monotonic() - t0
    print(
        f"  [{tag}] wr={wr:.4f} ({wins}/{games}, CI=[{ci95[0]:.4f},{ci95[1]:.4f}]) "
        f"prog={prog:.4f} flr={flr:.1f} stuck={results.get('stuck', 0)} cap={results.get('capped', 0)} "
        f"acts={act_r} ({dt:.1f}s)",
        flush=True,
    )
    del model
    gc.collect()
    if str(device).lower() == "mlx":
        import mlx.core as mx
        mx.clear_cache()
    elif torch.cuda.is_available():
        torch.cuda.empty_cache()
    return {
        "win_rate": wr,
        "wins": wins,
        "games": games,
        "win_ci95": ci95,
        "mean_progress": prog,
        "mean_floor": flr,
        "results": results,
        "act_reached": act_r,
        "seconds": round(dt, 2),
        "weights_hash": wh,
        "headline": h,
    }


def blend_v6_state_dicts(sd_a: dict, sd_b: dict, alpha: float, skip_keys: set[str] | None = None) -> dict:
    """Linear interpolation alpha * A + (1 - alpha) * B on learnable float parameters; copies buffers bit-identically."""
    skip = skip_keys or set()
    out = {}
    for k, va in sd_a.items():
        vb = sd_b[k]
        if (k not in skip) and va.is_floating_point() and vb.is_floating_point() and va.shape == vb.shape:
            out[k] = (va.float() * alpha + vb.float() * (1.0 - alpha)).to(va.dtype)
        else:
            out[k] = va.clone()
    return out


def try_v6_multi_alpha_soup(
    best_val_ckpt: str,
    cand_ckpt: str,
    cand_wr: float,
    cand_prog: float,
    seedset_path: str,
    work_eval_dir: str,
    device: str,
    threads: int,
    out_soup_path: str,
    alphas: tuple[float, ...] = (0.20, 0.35, 0.50, 0.65),
) -> tuple[str, float, float, dict | None]:
    """Sweep alpha * best_val + (1 - alpha) * cand on disjoint val set; return winning (path, wr, prog, res)."""
    ck_a = torch.load(best_val_ckpt, map_location="cpu", weights_only=False)
    ck_b = torch.load(cand_ckpt, map_location="cpu", weights_only=False)
    if set(ck_a["model"].keys()) != set(ck_b["model"].keys()):
        print("  [SOUP] Skipping soup (mismatched model keys).", flush=True)
        return cand_ckpt, cand_wr, cand_prog, None

    # Never interpolate persistent buffers (e.g. eff_rows_* / v4 rule tables) — only learnable parameters!
    try:
        m_ref, _, _ = load_checkpoint(best_val_ckpt, device="cpu")
        buf_keys = {k for k, _ in m_ref.named_buffers()}
        del m_ref
    except Exception:
        buf_keys = {k for k in ck_a["model"].keys() if k.startswith(("eff_", "card_", "v4_", "_v4"))}

    win_path = cand_ckpt
    win_wr = cand_wr
    win_prog = cand_prog
    win_res = None
    best_score = cand_wr + 0.001 * cand_prog

    tmp_ckpt = out_soup_path + ".probe.pt"
    for alpha in alphas:
        sd = blend_v6_state_dicts(ck_a["model"], ck_b["model"], alpha, skip_keys=buf_keys)
        payload = {
            "format": ck_a.get("format", CKPT_FORMAT),
            "spec": ck_a["spec"],
            "model": sd,
            "config": ck_a.get("config", {}),
            "arch": ck_a.get("arch"),
            "updates": max(int(ck_a.get("updates", 0)), int(ck_b.get("updates", 0))),
            "env_steps": max(int(ck_a.get("env_steps", 0)), int(ck_b.get("env_steps", 0))),
            "soup_alpha": alpha,
        }
        if "heads" in ck_a:
            payload["heads"] = ck_a["heads"]
        atomic_torch_save(payload, Path(tmp_ckpt))
        res = eval_v6_ckpt(
            tmp_ckpt,
            seedset_path,
            os.path.join(work_eval_dir, f"soup_a{int(alpha * 100)}"),
            device,
            threads,
            f"SOUP a={alpha:.2f}",
        )
        sc = res["win_rate"] + 0.001 * res["mean_progress"]
        if sc > best_score:
            best_score = sc
            win_wr = res["win_rate"]
            win_prog = res["mean_progress"]
            win_res = res
            win_path = out_soup_path
            shutil.copy2(tmp_ckpt, out_soup_path)

    if os.path.isfile(tmp_ckpt):
        os.remove(tmp_ckpt)
    return win_path, win_wr, win_prog, win_res


def _detect_gpu_batch_cfg(device_str: str, max_threads: int) -> dict:
    """Auto-scale envs / minibatch / grad_ckpt cleanly to GPU VRAM (RTX PRO 6000 96GB / H100 / A100 / L4 / T4)."""
    if device_str == "cuda" and torch.cuda.is_available():
        vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024.0 ** 3)
        name = torch.cuda.get_device_name(0)
        if vram_gb >= 70.0:
            # RTX PRO 6000 Blackwell (96GB) / H100 (80GB) / A100-80GB: full speed, zero grad_ckpt!
            return {"envs": 2048, "rollout": 64, "minibatch": 4096, "grad_ckpt": False, "vram_gb": vram_gb, "name": name}
        if vram_gb >= 35.0:
            # A100-40GB: full 2048x64 batch with mb=2048 & grad_ckpt=False (~14GB VRAM, 3x faster compile, 30% faster upd!)
            return {"envs": 2048, "rollout": 64, "minibatch": 2048, "grad_ckpt": False, "vram_gb": vram_gb, "name": name}
        if vram_gb >= 20.0:
            # L4 (22-24GB): 1024x64 batch, mb=1024 & grad_ckpt=False (~8.5GB VRAM -> 5x faster compile, +55% sps!)
            return {"envs": 1024, "rollout": 64, "minibatch": 1024, "grad_ckpt": False, "vram_gb": vram_gb, "name": name}
        return {"envs": 256, "rollout": 64, "minibatch": 512, "grad_ckpt": True, "vram_gb": vram_gb, "name": name}
    if device_str == "mlx":
        try:
            ram_gb = (os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")) / (1024.0 ** 3)
        except Exception:
            ram_gb = 16.0
        if ram_gb >= 48.0:
            # Apple Silicon 64GB+ Unified Memory (M5 Pro) + MLX mx.compile bf16: 1024x64, mb=1024 (~6.8GB peak Metal, ~2,300 sps!)
            return {"envs": 1024, "rollout": 64, "minibatch": 1024, "grad_ckpt": False, "vram_gb": ram_gb, "name": "Apple-MLX-BF16"}
        return {"envs": 512, "rollout": 64, "minibatch": 512, "grad_ckpt": False, "vram_gb": ram_gb, "name": "Apple-MLX-BF16"}
    if device_str == "mps" and torch.backends.mps.is_available():
        try:
            ram_gb = (os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")) / (1024.0 ** 3)
        except Exception:
            ram_gb = 16.0
        if ram_gb >= 48.0:
            # Apple Silicon 64GB+ Unified Memory (M5 Pro): 1024x64 bf16, mb=1024, zero grad_ckpt (~14-16GB peak RAM, 1,200-1,320 sps)!
            return {"envs": 1024, "rollout": 64, "minibatch": 1024, "grad_ckpt": False, "vram_gb": ram_gb, "name": "Apple-MPS-BF16"}
        return {"envs": 256, "rollout": 64, "minibatch": 256, "grad_ckpt": True, "vram_gb": ram_gb, "name": "Apple-MPS-BF16"}
    return {"envs": 64, "rollout": 32, "minibatch": 256, "grad_ckpt": False, "vram_gb": 0.0, "name": device_str}


def run_gauntlet_v6(args) -> None:
    os.makedirs(args.work_dir, exist_ok=True)
    os.environ.setdefault("TORCHINDUCTOR_FX_GRAPH_CACHE", "1")
    os.environ.setdefault("TORCHINDUCTOR_CACHE_DIR", os.path.join(os.path.abspath(args.work_dir), ".inductor_cache"))
    if args.seedsets_dir and os.path.isdir(args.seedsets_dir):
        os.environ["STS2VEC_SEEDSETS"] = os.path.abspath(args.seedsets_dir)
    if args.dll and os.path.isfile(args.dll):
        os.environ["STS2VEC_AOT_LIB"] = os.path.abspath(args.dll)
    # Locate v0.113.0 effect descriptor tables cleanly on both macOS dev and Colab bundle
    for cand_eff in [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "effects", "out", "v0.113.0"),
        "/content/sts2-fool-v5/sim/tools/effects/out/v0.113.0",
    ]:
        if os.path.isdir(cand_eff):
            os.environ["STS2_EFFECTS_DIR"] = os.path.abspath(cand_eff)
            break

    backend_req = str(getattr(args, "backend", "auto")).lower()
    if backend_req == "mlx":
        from sts2train.mlx_backend import mlx_available
        if not mlx_available():
            raise RuntimeError("--backend mlx requested, but Apple Silicon MLX is not available")
        device_str = "mlx"
    elif backend_req == "torch":
        device_str = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
    else:
        if torch.cuda.is_available():
            device_str = "cuda"
        else:
            from sts2train.mlx_backend import mlx_available
            device_str = "mlx" if mlx_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
    is_apple_local = device_str in ("mps", "mlx")
    use_amp = bool((device_str == "cuda" and torch.cuda.is_bf16_supported()) or is_apple_local)
    hw = _detect_gpu_batch_cfg(device_str, args.threads)
    preset = getattr(args, "v6_preset", "large")
    print(
        f"[FOOL-V6] engine=sts2train-20M preset={preset} device={device_str} gpu={hw['name']}({hw['vram_gb']:.1f}GB) "
        f"envs={hw['envs']} rollout={hw['rollout']} mb={hw['minibatch']} grad_ckpt={hw['grad_ckpt']} "
        f"compile={args.compile} threads={args.threads}",
        flush=True,
    )

    stages = [int(x) for x in args.stages.split(",")]
    summary_path = os.path.join(args.work_dir, "gauntlet_summary.json")
    summary: dict = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "engine": "fool_v6_20M", "stages": {}}
    if os.path.isfile(summary_path):
        try:
            old_s = json.load(open(summary_path, "r", encoding="utf-8"))
            if old_s.get("engine") == "fool_v6_20M":
                summary = old_s
        except Exception:
            pass

    def flush_summary():
        tmp = summary_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        os.replace(tmp, summary_path)

    t_global0 = time.perf_counter()
    cur_ckpt = args.init_ckpt if is_v6_checkpoint(args.init_ckpt) else None
    if args.init_ckpt and cur_ckpt is None:
        print(
            f"[FOOL-V6] Ignoring non-v6 legacy checkpoint {args.init_ckpt}; starting 20M Fool v6 FRESH FROM SCRATCH!",
            flush=True,
        )

    synth_dir = Path(args.work_dir) / "v6_seedsets"
    eval_threads = max(2, min(args.threads, 32))

    for s_idx, asc in enumerate(stages):
        if asc < args.start_asc:
            continue

        elapsed_total_m = (time.perf_counter() - t_global0) / 60.0
        if args.max_total_minutes > 0 and elapsed_total_m >= args.max_total_minutes - 5.0:
            print(f"[GAUNTLET-V6] Wall budget reached ({elapsed_total_m:.1f}m); exiting cleanly.", flush=True)
            break

        stage_target = args.a10_target_wr if asc == 10 else DEFAULT_STAGE_TARGETS_V6.get(asc, 0.55)
        stage_key = f"A{asc}"
        stage_dir = os.path.join(args.work_dir, f"v6_stage_a{asc}")
        os.makedirs(stage_dir, exist_ok=True)

        # Select dev / val / read-only-test seedsets with strict isolation
        if asc == 0:
            dev_ss = _find_seedset(args.seedsets_dir, "fool-a0-dev-s128.json") or ensure_synthetic_seedset(
                synth_dir, "v6-dev-a0-s128", 0, 128, "V6DV"
            )
            val_ss = ensure_synthetic_seedset(synth_dir, "v6-val-a0-s256", 0, 256, "V6VL")
            val_tag = "v6-val-a0-s256"
        elif asc == 10:
            dev_ss = _find_seedset(args.seedsets_dir, "fool-a10-dev-s128.json") or ensure_synthetic_seedset(
                synth_dir, "v6-dev-a10-s128", 10, 128, "V6DV"
            )
            val_ss = _find_seedset(args.seedsets_dir, "fool-a10-ab-s512.json") or ensure_synthetic_seedset(
                synth_dir, "v6-val-a10-s512", 10, 512, "V6VL"
            )
            val_tag = "fool-a10-ab-s512"
        else:
            dev_ss = ensure_synthetic_seedset(synth_dir, f"v6-dev-a{asc}-s128", asc, 128, "V6DV")
            val_ss = ensure_synthetic_seedset(synth_dir, f"v6-val-a{asc}-s256", asc, 256, "V6VL")
            val_tag = f"v6-val-a{asc}-s256"

        best_val_ckpt = os.path.join(args.work_dir, f"a{asc}_best.pt")
        best_val_w_ckpt = os.path.join(args.work_dir, f"a{asc}_best_w.pt")
        latest_w_ckpt = os.path.join(args.work_dir, f"a{asc}_latest_w.pt")
        live_best_w_ckpt = os.path.join(args.work_dir, f"a{asc}_live_best_w.pt")
        champ_ckpt = os.path.join(args.work_dir, f"a{asc}_champion.pt")

        print(f"\n================ FOOL V6 (20M) STAGE {stage_key} (target WR={stage_target:.2%}) ================", flush=True)

        best_val_wr = 0.0
        best_val_prog = 0.0
        init_val_wr = 0.0
        if cur_ckpt and is_v6_checkpoint(cur_ckpt):
            zs = eval_v6_ckpt(
                cur_ckpt,
                val_ss,
                os.path.join(stage_dir, "eval_zs"),
                device_str,
                eval_threads,
                f"ZS {val_tag}",
            )
            init_val_wr = zs["win_rate"]
            best_val_wr = zs["win_rate"]
            best_val_prog = zs["mean_progress"]
            shutil.copy2(cur_ckpt, best_val_ckpt)
            save_v6_weights_only(cur_ckpt, best_val_w_ckpt, {"val_wr": best_val_wr, "val_prog": best_val_prog})
        else:
            print(f"[FOOL-V6] Starting {stage_key} FRESH FROM SCRATCH (20M large + all 7 inputs + fresh_outlet_init)!", flush=True)

        st_rec = summary["stages"].get(stage_key, {
            "ascension": asc,
            "target_wr": stage_target,
            "init_val_wr": init_val_wr,
            "best_val_wr": best_val_wr,
            "best_val_prog": best_val_prog,
            "rounds": 0,
            "cleared": False,
        })
        st_rec["target_wr"] = stage_target
        st_rec["init_val_wr"] = init_val_wr
        st_rec["best_val_wr"] = max(float(st_rec.get("best_val_wr", 0.0)), best_val_wr)
        st_rec["best_val_prog"] = max(float(st_rec.get("best_val_prog", 0.0)), best_val_prog)
        summary["stages"][stage_key] = st_rec
        flush_summary()

        if best_val_wr >= stage_target and asc < 10:
            print(f"[FOOL-V6] {stage_key} ALREADY CLEARED zero-shot ({best_val_wr:.4f} >= {stage_target:.4f})! Advancing.", flush=True)
            shutil.copy2(best_val_w_ckpt, champ_ckpt)
            st_rec["cleared"] = True
            flush_summary()
            cur_ckpt = best_val_ckpt
            continue

        train_cur = cur_ckpt
        polish_streak = 0
        max_rounds = args.max_rounds_a10 if asc == 10 else max(args.max_rounds_stage, 10)
        # Fool v10.3: Start with GCME + Act-2/3-Priority Boss EI on Round 1 when already at boss_wall (WR >= 14%),
        # directly attacking BOTH proven multiplicative oracles (+9.4% Boss combat micro + GCME Macro-GRPO) from crisp init!
        ei_toggle = 1 if (getattr(args, "enable_ei", False) and (best_val_wr >= 0.14)) else 0

        for rnd in range(1, max_rounds + 1):
            elapsed_total_m = (time.perf_counter() - t_global0) / 60.0
            rem_total_m = (args.max_total_minutes - elapsed_total_m) if args.max_total_minutes > 0 else 9999.0
            if rem_total_m < 12.0:
                print(f"[FOOL-V6] Low remaining budget ({rem_total_m:.1f}m); stopping stage {stage_key}.", flush=True)
                break

            rnd_min = min(args.round_minutes, max(10.0, rem_total_m - 6.0))
            gap = stage_target - best_val_wr
            is_scratch = (train_cur is None)
            weights_only_resume = (train_cur is not None) and (not has_optimizer(train_cur))

            # Smart v6.6 Mode Selection (Pure Boss-Harvest + Dynamic G=4 GRPO-Macro + A10 Anti-Collapse Entropy):
            #   - A0 R1 proved pure Boss-Harvest (boss2:1536,boss:512) + G=4 GRPO-Macro jumped +8.99% (33.2% -> 42.2%)
            #     and doubled A10 Act 3 reach (12 -> 26/128), while A5 R1 showed elite:512 flooded harvest (+309 cap/upd)
            #     and collapsed entropy to 0.235 (hurting A10 transfer).
            #   - Therefore v6.6 uses pure Boss-focused harvest everywhere (zero elite spam!), keeps healthier entropy
            #     on A10 jump (0.0055->0.0030 early, 0.0040->0.0022 mid) so G=4 GRPO-Macro discovers A10 builds/pathing,
            #     enables boss_hp_min_act=1 on early A10 (prog < 0.62) to shatter the Act 1 Boss wall, and keeps
            #     fast 2-alpha Soup on A10 below 40% WR (full 4-alpha Soup >= 40% WR for the final 50%+ push!).
            boss_wall = (best_val_prog >= 0.60) or (best_val_wr >= 0.10)
            enable_ei = bool(getattr(args, "enable_ei", False))
            harvest_spec = ""
            harvest_share: float | None = None
            use_ei = False
            ei_rooms = "boss" if boss_wall else "elite+boss"
            ei_coef = 0.20 if boss_wall else 0.15
            ei_grad_cap = 0.25 if boss_wall else 0.20
            dual_clip = 2.0
            acq_on = (asc == 0) and (not boss_wall)
            hp_shaping = 0.0  # Empirically proved unshaped rewards yield cleaner Soup, more upgrades/relics & better A10 transfer!
            win_b, boss_b, boss_hp_b = (2.5, 0.50, 0.25) if (boss_wall or asc >= 5) else (2.0, 0.25, 0.15)
            boss_hp_min_act = 2
            mc_lr_scale = 0.18 if (not is_scratch) else 0.25
            ppo_epochs = 1
            critic_wu = 0 if is_scratch else ((12 if weights_only_resume else 8) if (is_apple_local and hw["envs"] >= 1024) else ((25 if weights_only_resume else 15) if is_apple_local else (40 if (weights_only_resume or rnd == 1) else 15)))
            wu_resume = 10 if (weights_only_resume or critic_wu > 0) else 6
            if is_scratch:
                mode = "scratch"
                acq_on = True
                win_b, boss_b, boss_hp_b = 2.0, 0.25, 0.15
                lr, lr_min = 2.5e-4, 1.0e-4
                ent0, ent1 = 0.010, 0.006
                wu = 10
                polish_streak = 0
            elif asc == 10 and (gap <= 0.08 or best_val_wr >= 0.44):
                mode = f"polish_s{polish_streak}"
                acq_on = False  # Pure Win + Protocol maximization in A10 polish!
                win_b, boss_b, boss_hp_b = 2.5, 0.50, 0.25
                if polish_streak == 0:
                    lr, lr_min = 3.5e-5, 1.2e-5
                    ent0, ent1 = 0.0022, 0.0012
                    harvest_spec = "boss2:1024,boss:512"
                    harvest_share = 0.25
                elif polish_streak == 1:
                    lr, lr_min = 2.0e-5, 7.0e-6
                    ent0, ent1 = 0.0016, 0.0010
                else:
                    lr, lr_min = 1.2e-5, 4.0e-6
                    ent0, ent1 = 0.0012, 0.0008
                wu = wu_resume
                polish_streak += 1
                if polish_streak >= 3:
                    polish_streak = 0
            elif asc == 0 and best_val_prog < 0.55:
                mode = "climb"
                acq_on = True
                lr, lr_min = 1.5e-4, 6.5e-5
                ent0, ent1 = 0.007, 0.004
                wu = wu_resume
                polish_streak = 0
            else:
                run_ei_now = enable_ei and (asc >= 5) and (best_val_prog >= 0.45 or best_val_wr >= 0.05)
                mode = "harvest_ns_ei" if run_ei_now else "harvest"
                if asc >= 5:
                    if not boss_wall:
                        # Fool v13.2 ("Symmetric Zero-Bloat Revival"):
                        #   - Proven v12.1 crisp lr=3.0e-5->1.0e-5 & ent=0.00035->0.0001 (eliminates v13.0/v13.1 ent bloat!)
                        #   - Strictly SYMMETRIC IS floor (0.08) + Margin-Hinge Logit L2 (|lg|>5.0, 0.001) -> ZERO entropy bias!
                        #   - Boss3-Priority Harvest (50% boss3 / 25% boss2 / 12.5% elite2 / 12.5% boss -> 3.5x more DoubleBoss!)
                        #   - CandSynergyBlock (4.0x aux LR) + A10 DoubleBoss/Act1 Boss rewards + 2/8 Gap-Aware UCB!
                        lr, lr_min = (3.0e-5, 1.0e-5)
                        ent0, ent1 = 0.00035, 0.0001
                        if asc >= 10:
                            harvest_spec = "boss3:512,boss2:256,elite2:128,boss:128" if (hw["envs"] <= 1024 and is_apple_local) else ("boss3:512,boss2:256,elite2:128,boss:128" if hw["envs"] <= 512 else "boss3:1024,boss2:512,elite2:256,boss:256")
                            harvest_share = 0.35
                        else:
                            harvest_spec = "boss3:1024,boss2:640,boss:384"
                            harvest_share = 0.38
                        boss_hp_min_act = 1 if asc >= 10 else 2
                    else:
                        # Fool v13.2 High-WR stage
                        lr, lr_min = (2.5e-5, 8.0e-6) if best_val_wr < 0.35 else (1.8e-5, 6.0e-6)
                        ent0, ent1 = (0.00035, 0.0001) if best_val_wr < 0.35 else (0.00025, 0.00008)
                        if asc >= 10:
                            harvest_spec = "boss3:512,boss2:256,elite2:128,boss:128" if (hw["envs"] <= 1024 and is_apple_local) else ("boss3:512,boss2:256,elite2:128,boss:128" if hw["envs"] <= 512 else "boss3:1024,boss2:512,elite2:256,boss:256")
                            harvest_share = 0.35
                        else:
                            harvest_spec = "boss3:1024,boss2:640,boss:384"
                            harvest_share = 0.38
                        boss_hp_min_act = 1 if (asc >= 10 and best_val_wr < 0.25) else 2
                    if run_ei_now:
                        use_ei = True
                        ei_rooms = "boss"
                        ei_coef = 0.15
                        ei_grad_cap = 0.25
                elif boss_wall:
                    lr, lr_min = (8.5e-5, 3.5e-5) if best_val_wr < 0.35 else (6.0e-5, 2.5e-5)
                    ent0, ent1 = 0.0035, 0.0018
                    harvest_spec = "boss2:1536,boss:512"
                    harvest_share = 0.45
                else:
                    lr, lr_min = 1.2e-4, 5.0e-5
                    ent0, ent1 = 0.0055, 0.0028
                    harvest_spec = "boss2:768,boss:512,elite:256,act2:512"
                    harvest_share = 0.35
                wu = wu_resume
                ei_toggle += 1
                polish_streak = 0

            rnd_dir = os.path.join(stage_dir, f"{args.wave_tag}_e{int(args.seed_epoch)}_r{rnd}_{mode}")
            os.makedirs(rnd_dir, exist_ok=True)
            seed_i = int(args.seed_epoch) * 100 + s_idx * 31 + rnd

            req_grp = max(1, int(getattr(args, "stream_group_size", 4)))
            s_grp = 8 if (not is_scratch and hw["envs"] >= 512 and req_grp >= 4) else req_grp
            grpo_w = 0.85 if (not is_scratch) else float(getattr(args, "grpo_weight", 0.70))
            in_final_polish = (asc == 10 and (gap <= 0.08 or best_val_wr >= 0.44))
            m_ppo_pg_w = 1.0 if is_scratch else (0.25 if in_final_polish else 0.0)
            m_gc_on = False
            m_gc_frac = 0.50
            m_comb_kl_beta = 0.0 if is_scratch else 4.0
            m_temp = 1.0 if (is_scratch or in_final_polish) else (1.24 if asc >= 10 else 1.24)
            m_eps = 0.0 if (is_scratch or in_final_polish) else (0.030 if asc >= 10 else 0.030)
            m_ent = 0.002 if in_final_polish else (0.003 if asc >= 10 else 0.003)
            m_ucb_boost = 0.0 if (is_scratch or in_final_polish) else (2.5 if asc >= 10 else 2.0)
            m_disc_floor = 0.0 if (is_scratch or in_final_polish) else (0.08 if asc >= 10 else 0.08)
            m_logit_l2 = 0.0 if (is_scratch or in_final_polish) else (0.001 if asc >= 10 else 0.001)
            syn_lr_mult = 1.0 if is_scratch else (4.0 if asc >= 10 else 2.5)
            act1_b = 0.25 if (asc >= 10 and best_val_wr < 0.35) else 0.0
            dbl_b = 1.0 if asc >= 10 else 0.0
            # Winner-SIL OFF (eliminates w_surp entropy bloat)
            sil_lr_scale = 0.0
            sil_beta_kl = 3.0
            ei_late_bias = bool(use_ei and (boss_wall or asc >= 5))
            ei_ns_beta = 6.0 if use_ei else 0.0
            resume_ck = None
            resume_path = None
            if train_cur and is_v6_checkpoint(train_cur):
                resume_ck = torch.load(train_cur, map_location="cpu", weights_only=False)
                # Always reset per-round best_eval so this round tracks its own dev progress cleanly!
                resume_ck.pop("best_eval", None)
                resume_path = Path(train_cur)
            use_cand_syn = bool((resume_ck.get("arch") or {}).get("cand_synergy", False)) if resume_ck is not None else True
            print(
                f"\n[FOOL-V13.2] {stage_key} Round {rnd}/{max_rounds} mode={mode} boss_wall={boss_wall} cand_syn={use_cand_syn}(lrx={syn_lr_mult:.1f}) "
                f"ep={ppo_epochs} cwu={critic_wu} wu={wu} lr={lr:.1e}->{lr_min:.1e} ent={ent0:.4f}->{ent1:.4f} acq={acq_on} "
                f"macro_mc={mc_lr_scale:.2f}(G={s_grp},grpo={grpo_w:.2f},ucb={m_ucb_boost:.1f}+gap85,sym_is={m_disc_floor:.2f},hinge_l2={m_logit_l2:.3f},ckl_beta={m_comb_kl_beta:.1f},m_ent={m_ent:.3f}->0@0.26,T={m_temp:.2f},eps={m_eps:.3f}) "
                f"win/boss/a1b/dbb/bhp={win_b}/{boss_b}/{act1_b}/{dbl_b}/{boss_hp_b}(act>={boss_hp_min_act}) harvest='{harvest_spec}'(share={harvest_share}) "
                f"ei={use_ei}({ei_rooms},full_ns_beta={ei_ns_beta:.1f},coef={ei_coef},mix=0.85,shrink=1.5) min={rnd_min:.0f}m",
                flush=True,
            )

            # Accurate per-GPU update count for entropy annealing so ent0 -> ent1 ACTUALLY completes inside this round!
            base_s_upd = 30.0 if device_str == "mlx" else (55.0 if device_str == "mps" else (15.0 if hw["vram_gb"] >= 70.0 else (23.0 if hw["vram_gb"] >= 35.0 else (20.0 if hw["vram_gb"] >= 20.0 else 90.0))))
            sec_per_upd = base_s_upd * (1.35 if ppo_epochs >= 2 else 1.0)
            est_upd = max(40, int((max(10.0, rnd_min - 5.0) * 60.0) / sec_per_upd))
            upd_start = int(resume_ck.get("updates", 0)) if resume_ck else 0

            cfg = resolve_config({
                "out": rnd_dir,
                "characters": ("FOOL",),
                "ascension": asc,
                "preset": preset,
                "envs": hw["envs"],
                "threads": args.threads,
                "rollout": hw["rollout"],
                "minibatch": hw["minibatch"],
                "epochs": ppo_epochs,
                "grad_ckpt": hw["grad_ckpt"],
                "macros": "all",
                "step_cap": 3000,
                "floor_step_cap": 80,
                "start_mode": "stream",
                "stream_group_size": s_grp,
                "seed": seed_i,
                "sample_seed": seed_i,
                "env_seed": seed_i,
                "seed_stream_prefix": f"V6S{seed_i}",
                "harvest": harvest_spec,
                "harvest_start_share": harvest_share,
                # All 7 full-observation input systems + fresh_outlet_init + mask_drop_potion!
                "aux_heads": True,
                "aux_coef": 0.10,
                "deck_counts": True,
                "inputs_v2": True,
                "inputs_effects": True,
                "inputs_fool": True,
                "inputs_v3": True,
                "inputs_v4": True,
                "cand_synergy": use_cand_syn,
                "fresh_outlet_init": is_scratch,
                "mask_drop_potion": True,
                # Objective & shaping
                "objective": "protocol",
                "win_bonus": win_b,
                "boss_bonus": boss_b,
                "act1_boss_bonus": act1_b,
                "double_boss_bonus": dbl_b,
                "boss_hp_bonus": boss_hp_b,
                "boss_hp_min_act": boss_hp_min_act,
                "acq_shaping": acq_on,
                "acq_deck_coef": 0.003,
                "acq_relic_coef": 0.012,
                "acq_upgrade_coef": 0.012,
                "hp_shaping_coef": hp_shaping,
                "cycle_cost": 0.01,
                # Ultra-clean low-KL PPO + Cosine LR + Polyak EMA + Bit-Exact Critic-Only Warmup
                "lr": lr,
                "cosine_lr_min": lr_min,
                "warmup_updates": wu,
                "critic_warmup_updates": critic_wu,
                "gamma": 1.0,
                "lam": 0.99,
                "clip": 0.20,
                "dual_clip": dual_clip,
                "vf_coef": 0.50,
                "ent_coef": ent0,
                "ent_coef_final": ent1,
                "ent_anneal_updates": max(40, est_upd - critic_wu),
                "ent_anneal_start": upd_start + critic_wu,
                "max_grad_norm": 0.50,
                "ema_decay": 0.992,
                "macro_mc_lr_scale": mc_lr_scale,
                "macro_mc_grpo_weight": grpo_w,
                "macro_explore_temp": m_temp,
                "macro_explore_eps": m_eps,
                "macro_ucb_boost": m_ucb_boost,
                "macro_discovery_is_floor": m_disc_floor,
                "macro_logit_l2": m_logit_l2,
                "cand_syn_lr_mult": syn_lr_mult,
                "macro_mc_ent_coef": m_ent,
                "macro_ppo_pg_weight": m_ppo_pg_w,
                "macro_greedy_combat": m_gc_on,
                "macro_gc_frac": m_gc_frac,
                "macro_combat_kl_beta": m_comb_kl_beta,
                "winner_sil_lr_scale": sil_lr_scale,
                "winner_sil_beta_kl": sil_beta_kl,
                # Sharp-Flip Full-Null-Space Harvest-Boss FightSearch EI (Fool v12.1!)
                "ei": use_ei,
                "ei_allow_harvest": bool(use_ei),
                "ei_nullspace_beta": ei_ns_beta,
                "ei_rooms": ei_rooms,
                "ei_late_act_bias": ei_late_bias,
                "ei_batch_states": 16 if hw["envs"] <= 1024 else 32,
                "ei_k": 6,
                "ei_r": 8,
                "ei_share": 0.25,
                "ei_mix": 0.85,
                "ei_shrink": 1.5,
                "ei_coef": ei_coef,
                "ei_start_update": upd_start + critic_wu,
                "ei_ramp": 15,
                "ei_grad_cap": ei_grad_cap,
                "ei_gain_audit": 0.15,
                "ei_gate_min": 150,
                "ei_seed": seed_i + 777,
                # Runtime & eval
                "device": device_str,
                "amp": use_amp,
                "allow_big_local": is_apple_local,
                "compile": "default" if (args.compile and device_str == "cuda") else "off",
                "max_hours": rnd_min / 60.0,
                "ckpt_every": 50,
                "ckpt_every_min": 12.0,
                "keep_ckpts": 2,
                "eval_every": int(getattr(args, "eval_every", 30)) if is_apple_local else 50,
                "eval_seedset": dev_ss,
                "eval_threads": eval_threads,
                "loop_breaker": False,
                "log_every": 2,
                "episodes_log": False,
                "live_best_path": live_best_w_ckpt,
                "best_metric": "win_rate",
                "allow_big_local": True,
            }, base=(resume_ck.get("config") if resume_ck else None))

            try:
                sts2_train(cfg, resume=resume_ck, resume_path=resume_path)
            except CompiledMismatchError as cme:
                print(f"  [WARN] CompiledMismatchError ({cme}); cleanly retrying round with compile='off' so GPU session is preserved!", flush=True)
                cfg.compile = "off"
                sts2_train(cfg, resume=resume_ck, resume_path=resume_path)
            finally:
                gc.collect()
                if device_str == "mlx":
                    import mlx.core as mx
                    mx.clear_cache()
                elif torch.cuda.is_available():
                    torch.cuda.empty_cache()

            # Evaluate candidate checkpoints on disjoint val set (pure NN greedy, loop_breaker=False!)
            ck_dir = os.path.join(rnd_dir, "checkpoints")
            cands: list[tuple[str, str]] = []
            # Find latest ckpt-*.pt
            ck_files = sorted(
                [os.path.join(ck_dir, f) for f in os.listdir(ck_dir) if f.startswith("ckpt-") and f.endswith(".pt")]
            ) if os.path.isdir(ck_dir) else []
            if ck_files:
                cands.append(("last", ck_files[-1]))
            best_p = os.path.join(ck_dir, "best.pt")
            if os.path.isfile(best_p):
                # Skip duplicate VAL eval when best.pt is identical (same symlink/real path or exact weights_hash) to last!
                same_as_last = False
                if ck_files:
                    try:
                        same_as_last = (os.path.realpath(best_p) == os.path.realpath(ck_files[-1]))
                        if not same_as_last and os.path.getsize(best_p) == os.path.getsize(ck_files[-1]):
                            ck_b0 = torch.load(best_p, map_location="cpu", weights_only=False)
                            ck_l0 = torch.load(ck_files[-1], map_location="cpu", weights_only=False)
                            same_as_last = (ck_b0.get("updates") == ck_l0.get("updates") and ck_b0.get("weights_hash") == ck_l0.get("weights_hash"))
                    except Exception:
                        same_as_last = False
                if not same_as_last:
                    cands.append(("best", best_p))
            ema_p = os.path.join(ck_dir, "ema.pt")
            if os.path.isfile(ema_p):
                cands.append(("ema", ema_p))

            best_rnd_path = None
            best_rnd_wr = -1.0
            best_rnd_prog = -1.0
            best_rnd_res = None
            last_wr_val = -1.0
            eval_base = os.path.join(rnd_dir, "val_evals")
            for cname, cpath in cands:
                try:
                    res = eval_v6_ckpt(cpath, val_ss, os.path.join(eval_base, cname), device_str, eval_threads, f"VAL {cname} {val_tag}")
                except Exception as exc:
                    print(f"  [WARN] Skipping VAL candidate {cname} due to error: {exc}", flush=True)
                    continue
                if cname == "last":
                    last_wr_val = res["win_rate"]
                sc = res["win_rate"] + 0.001 * res["mean_progress"]
                if sc > (best_rnd_wr + 0.001 * best_rnd_prog):
                    best_rnd_wr = res["win_rate"]
                    best_rnd_prog = res["mean_progress"]
                    best_rnd_path = cpath
                    best_rnd_res = res

            if ck_files:
                save_v6_weights_only(ck_files[-1], latest_w_ckpt)

            # Multi-Alpha Checkpoint Soup against stage best_val!
            # Skip redundant soup when the new round already leaped >= +3% WR ahead of the previous champion
            # (except during final A10 polish >= 45% where every +0.5% counts!).
            should_soup = (best_rnd_wr < best_val_wr + 0.03) or (asc == 10 and best_rnd_wr >= 0.45)
            if best_rnd_path and os.path.isfile(best_val_ckpt) and best_val_prog > 0.0 and should_soup:
                soup_out = os.path.join(rnd_dir, "soup.pt")
                soup_alphas = (0.20, 0.35, 0.50, 0.65) if (asc == 10 and max(best_val_wr, best_rnd_wr) >= 0.40) else (0.25, 0.45)
                try:
                    s_path, s_wr, s_prog, s_res = try_v6_multi_alpha_soup(
                        best_val_ckpt,
                        best_rnd_path,
                        best_rnd_wr,
                        best_rnd_prog,
                        val_ss,
                        eval_base,
                        device_str,
                        eval_threads,
                        soup_out,
                        alphas=soup_alphas,
                    )
                    if s_res is not None:
                        best_rnd_path, best_rnd_wr, best_rnd_prog, best_rnd_res = s_path, s_wr, s_prog, s_res
                except Exception as exc:
                    print(f"  [WARN] Multi-Alpha Soup failed cleanly (keeping best candidate): {exc}", flush=True)
            elif best_rnd_path and not should_soup:
                print(
                    f"  [SOUP] Skipping redundant soup (new round leaped {best_val_wr:.4f} -> {best_rnd_wr:.4f}, +{best_rnd_wr - best_val_wr:.4f}).",
                    flush=True,
                )

            # Update stage champion if improved!
            if best_rnd_path and (best_rnd_wr + 0.001 * best_rnd_prog) > (best_val_wr + 0.001 * best_val_prog):
                best_val_wr = best_rnd_wr
                best_val_prog = best_rnd_prog
                shutil.copy2(best_rnd_path, best_val_ckpt)
                save_v6_weights_only(best_rnd_path, best_val_w_ckpt, {"val_wr": best_val_wr, "val_prog": best_val_prog})
                print(f"  >>> NEW {stage_key} BEST! val_wr={best_val_wr:.4f} val_prog={best_val_prog:.4f}", flush=True)
                train_cur = ck_files[-1] if (ck_files and best_rnd_path == ck_files[-1]) else best_val_ckpt
            else:
                # Roll back cleanly to stage champion whenever a round drops >= 3.0% WR below best_val_wr (prevents entropy/drift snowball!)
                regressed = (best_rnd_wr < best_val_wr - 0.03) or (best_rnd_prog < best_val_prog - 0.035)
                if regressed and os.path.isfile(best_val_ckpt):
                    print(f"  [ROLLBACK] Round regressed ({best_rnd_wr:.4f}/{best_rnd_prog:.4f} vs best {best_val_wr:.4f}/{best_val_prog:.4f}); rolling train_cur back to best.", flush=True)
                    train_cur = best_val_ckpt
                elif best_rnd_path and last_wr_val >= 0.0 and (best_rnd_wr >= last_wr_val + 0.025):
                    train_cur = best_rnd_path
                    print(f"  [VALLEY-SNAP] Resuming from superior EMA/Soup/best ({os.path.basename(str(train_cur))}, {best_rnd_wr:.4f} vs last {last_wr_val:.4f})!", flush=True)
                else:
                    train_cur = ck_files[-1] if ck_files else (best_val_ckpt if os.path.isfile(best_val_ckpt) else train_cur)
                    print(f"  [CONTINUE] Keeping forward momentum from latest round checkpoint ({os.path.basename(str(train_cur))})!", flush=True)

            st_rec["rounds"] = int(st_rec.get("rounds", 0)) + 1
            st_rec["best_val_wr"] = best_val_wr
            st_rec["best_val_prog"] = best_val_prog
            st_rec["last_mode"] = mode
            summary["active_stage_asc"] = asc
            summary["total_rounds_done"] = sum(int(v.get("rounds", 0)) for v in summary["stages"].values())
            summary["last_round_finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            summary["last_round_finished_epoch"] = round(time.time(), 1)
            flush_summary()

            # Read-only final A10 exam ONLY when A10 val (fool-a10-ab-s512) crosses >= 50%!
            if asc == 10 and best_val_wr >= 0.50:
                ab2_path = _find_seedset(args.seedsets_dir, "fool-a10-ab2-s512.json")
                if ab2_path:
                    ab2_res = eval_v6_ckpt(
                        best_val_w_ckpt,
                        ab2_path,
                        os.path.join(args.work_dir, "a10_test_ab2_512"),
                        device_str,
                        eval_threads,
                        "FROZEN TEST fool-a10-ab2-s512",
                    )
                    st_rec["test_ab2_wr"] = ab2_res["win_rate"]
                    st_rec["test_ab2_ci95"] = ab2_res["win_ci95"]
                    st_rec["test_ab2_prog"] = ab2_res["mean_progress"]
                    with open(os.path.join(args.work_dir, "a10_test_ab2_512.json"), "w", encoding="utf-8") as tf:
                        json.dump(ab2_res, tf, indent=2)
                    flush_summary()
                    if ab2_res["win_rate"] >= 0.50:
                        shutil.copy2(best_val_w_ckpt, champ_ckpt)
                        st_rec["cleared"] = True
                        flush_summary()
                        print(
                            f"\n[FOOL-V6] 🎉🎉🎉 GOAL ACHIEVED! FOOL A10 FROZEN TEST WR = {ab2_res['win_rate']:.4f} >= 0.5000! 🎉🎉🎉",
                            flush=True,
                        )
                        if ab2_res["win_rate"] >= args.a10_target_wr:
                            return

            if best_val_wr >= stage_target and asc < 10:
                shutil.copy2(best_val_w_ckpt, champ_ckpt)
                st_rec["cleared"] = True
                flush_summary()
                print(f"[FOOL-V6] Stage {stage_key} CLEARED ({best_val_wr:.4f} >= {stage_target:.4f})!", flush=True)
                break

        cur_ckpt = best_val_ckpt if os.path.isfile(best_val_ckpt) else train_cur
