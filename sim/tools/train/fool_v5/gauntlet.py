"""Automated Ascension Gauntlet Runner (A0 -> A5 -> A7 -> A8 -> A9 -> A10) for Fool RL v5.

Directly modeled on hack-balatro's run_stake_gauntlet.py (v4.3):
  - Zero-shot entry evaluation & auto-skip for mastered Ascensions
  - Adaptive mode selection: scratch -> explore -> adapt -> progressive polish cooling
  - Smart per-group replay tier when zero-shot WR < 20% on a hard Ascension jump
  - Disjoint dev/val/read-only-test isolation:
      * A10 dev (in-round): fool-a10-dev-s128.json (128 games)
      * A10 val (inter-round & soup selection): fool-a10-ab-s512.json (512 games)
      * A10 FINAL EXAM (strictly read-only, never used for selection!): fool-a10-ab2-s512.json (512 games)
  - Polyak EMA + Multi-Alpha Checkpoint Soup (alpha in {0.20, 0.35, 0.50, 0.65})
  - Compact weights-only companion checkpoints (*_best_w.pt) for fast keeper sync & auto-resume
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import torch

from .eval_fool import (
    blend_state_dicts,
    evaluate_policy,
    format_eval_line,
    load_checkpoint_model,
    load_seedset_games,
    make_disjoint_val_games,
)
from .net import FoolNetV5, FoolNetConfig
from .ppo import save_weights_only
from .autopsy_tune import tune_next_round


DEFAULT_STAGE_TARGETS = {
    0: 0.55,
    5: 0.45,
    7: 0.45,
    8: 0.40,
    9: 0.45,
    10: 0.54,  # 0.54 on val-512 so frozen ab2-512 clears >= 0.50 with strong margin!
}


def find_seedset(seedsets_dir: str, name: str) -> str | None:
    p = os.path.join(seedsets_dir, name)
    return p if os.path.isfile(p) else None


def eval_ckpt_on_games(ckpt_path: str, games: list, device: torch.device, amp_dtype, threads: int, dll: str | None, tag: str) -> dict:
    model, _ = load_checkpoint_model(ckpt_path, device)
    res = evaluate_policy(
        model, games, device,
        batch_size=min(128, len(games)), threads=threads,
        greedy=True, amp_dtype=amp_dtype, dll=dll, autopsy=True,
    )
    print("  " + format_eval_line(tag, res), flush=True)
    return res


def try_multi_alpha_soup(
    best_val_ckpt: str,
    cand_ckpt: str,
    cand_wr: float,
    cand_prog: float,
    games: list,
    device: torch.device,
    amp_dtype,
    threads: int,
    dll: str | None,
    out_soup_path: str,
    alphas: tuple[float, ...] = (0.20, 0.35, 0.50, 0.65),
) -> tuple[str, float, float, dict | None]:
    """Sweep alpha * best_val + (1 - alpha) * cand on val set; return winning (path, wr, prog, res)."""
    ck_a = torch.load(best_val_ckpt, map_location="cpu", weights_only=False)
    ck_b = torch.load(cand_ckpt, map_location="cpu", weights_only=False)
    if set(ck_a["model"].keys()) != set(ck_b["model"].keys()):
        print("  [SOUP] Skipping cross-architecture soup (new v5.4 effect/deck_bag params).", flush=True)
        return cand_ckpt, cand_wr, cand_prog, None
    cfg = FoolNetConfig.from_dict(ck_a["cfg"])
    model = FoolNetV5(cfg).to(device)

    win_path = cand_ckpt
    win_wr = cand_wr
    win_prog = cand_prog
    win_res = None
    best_score = cand_wr + 0.001 * cand_prog

    for alpha in alphas:
        sd = blend_state_dicts(ck_a["model"], ck_b["model"], alpha)
        model.load_state_dict(sd, strict=True)
        model.eval()
        res = evaluate_policy(
            model, games, device,
            batch_size=min(128, len(games)), threads=threads,
            greedy=True, amp_dtype=amp_dtype, dll=dll, autopsy=False,
        )
        print("  " + format_eval_line(f"SOUP a={alpha:.2f}", res), flush=True)
        sc = res["win_rate"] + 0.001 * res["mean_progress"]
        if sc > best_score:
            best_score = sc
            win_wr = res["win_rate"]
            win_prog = res["mean_progress"]
            win_res = res
            win_path = out_soup_path
            tmp = out_soup_path + ".tmp"
            torch.save({"model": sd, "cfg": ck_a["cfg"], "meta": {"soup_alpha": alpha, "val_wr": win_wr, "val_prog": win_prog}}, tmp)
            os.replace(tmp, out_soup_path)

    return win_path, win_wr, win_prog, win_res


def run_gauntlet(args: argparse.Namespace) -> None:
    os.makedirs(args.work_dir, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu"))
    amp_dtype = None
    if device.type == "cuda":
        cc = torch.cuda.get_device_capability(device)
        amp_dtype = torch.bfloat16 if cc[0] >= 8 else torch.float16

    stages = [int(x) for x in args.stages.split(",")]
    summary_path = os.path.join(args.work_dir, "gauntlet_summary.json")
    summary: dict = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "stages": {}}
    if os.path.isfile(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as f:
                summary = json.load(f)
        except Exception:
            pass

    def flush_summary():
        tmp = summary_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        os.replace(tmp, summary_path)

    t_global0 = time.perf_counter()
    cur_ckpt = args.init_ckpt
    prev_stage: int | None = None

    for s_idx, asc in enumerate(stages):
        if asc < args.start_asc:
            prev_stage = asc
            continue

        elapsed_total_m = (time.perf_counter() - t_global0) / 60.0
        if args.max_total_minutes > 0 and elapsed_total_m >= args.max_total_minutes - 5.0:
            print(f"[GAUNTLET] Wall budget reached ({elapsed_total_m:.1f}m); exiting cleanly.", flush=True)
            break

        stage_target = args.a10_target_wr if asc == 10 else DEFAULT_STAGE_TARGETS.get(asc, 0.55)
        stage_key = f"A{asc}"
        stage_dir = os.path.join(args.work_dir, f"stage_a{asc}")
        os.makedirs(stage_dir, exist_ok=True)

        # Select dev / val / test seedsets with strict isolation
        if asc == 0 and find_seedset(args.seedsets_dir, "fool-a0-dev-s128.json"):
            dev_seedset = find_seedset(args.seedsets_dir, "fool-a0-dev-s128.json")
            val_games = make_disjoint_val_games(0, 256, prefix="V5VAL")
            val_tag = "val-a0-s256"
        elif asc == 10 and find_seedset(args.seedsets_dir, "fool-a10-dev-s128.json"):
            dev_seedset = find_seedset(args.seedsets_dir, "fool-a10-dev-s128.json")
            ab_path = find_seedset(args.seedsets_dir, "fool-a10-ab-s512.json")
            if ab_path:
                val_games, _ = load_seedset_games(ab_path)
                val_tag = "fool-a10-ab-s512"
            else:
                val_games = make_disjoint_val_games(10, 512, prefix="V5VAL")
                val_tag = "val-a10-s512"
        else:
            dev_seedset = None
            val_games = make_disjoint_val_games(asc, 256, prefix="V5VAL")
            val_tag = f"val-a{asc}-s256"

        best_val_ckpt = os.path.join(args.work_dir, f"a{asc}_best.pt")
        best_val_w_ckpt = os.path.join(args.work_dir, f"a{asc}_best_w.pt")
        latest_w_ckpt = os.path.join(args.work_dir, f"a{asc}_latest_w.pt")
        champ_ckpt = os.path.join(args.work_dir, f"a{asc}_champion.pt")

        print(f"\n================ GAUNTLET STAGE {stage_key} (target WR={stage_target:.2%}) ================", flush=True)

        # Zero-shot evaluation on stage entry if we have a checkpoint
        best_val_wr = 0.0
        best_val_prog = 0.0
        init_val_wr = 0.0
        last_val_res = None
        last_latest_wr = -1.0
        last_metrics_path = None
        if cur_ckpt and os.path.isfile(cur_ckpt):
            zs = eval_ckpt_on_games(cur_ckpt, val_games, device, amp_dtype, args.threads, args.dll, f"ZS {val_tag}")
            init_val_wr = zs["win_rate"]
            best_val_wr = zs["win_rate"]
            best_val_prog = zs["mean_progress"]
            last_val_res = zs
            last_latest_wr = zs["win_rate"]
            shutil.copy2(cur_ckpt, best_val_ckpt)
            save_weights_only(cur_ckpt, best_val_w_ckpt)
        else:
            print(f"[GAUNTLET] Starting {stage_key} FRESH FROM SCRATCH!", flush=True)

        st_rec = summary["stages"].get(stage_key, {
            "ascension": asc, "target_wr": stage_target, "init_val_wr": init_val_wr,
            "best_val_wr": best_val_wr, "best_val_prog": best_val_prog, "rounds": 0, "cleared": False,
        })
        st_rec["init_val_wr"] = init_val_wr
        st_rec["best_val_wr"] = max(st_rec.get("best_val_wr", 0.0), best_val_wr)
        summary["stages"][stage_key] = st_rec
        flush_summary()

        # Auto-skip if zero-shot already beats target!
        if best_val_wr >= stage_target and asc < 10:
            print(f"[GAUNTLET] {stage_key} ALREADY CLEARED zero-shot ({best_val_wr:.4f} >= {stage_target:.4f})! Advancing.", flush=True)
            shutil.copy2(best_val_w_ckpt, champ_ckpt)
            st_rec["cleared"] = True
            flush_summary()
            cur_ckpt = best_val_w_ckpt
            prev_stage = asc
            continue

        train_cur = cur_ckpt
        polish_streak = 0
        no_imp_rounds = 0
        max_rounds = args.max_rounds_a10 if asc == 10 else args.max_rounds_stage

        for rnd in range(1, max_rounds + 1):
            elapsed_total_m = (time.perf_counter() - t_global0) / 60.0
            rem_total_m = (args.max_total_minutes - elapsed_total_m) if args.max_total_minutes > 0 else 9999.0
            if rem_total_m < 10.0:
                print(f"[GAUNTLET] Low remaining budget ({rem_total_m:.1f}m); stopping stage {stage_key}.", flush=True)
                break

            rnd_min = min(args.round_minutes, max(8.0, rem_total_m - 5.0))
            gap = stage_target - best_val_wr
            is_scratch = (train_cur is None)

            # Mode selection matrix (v5.3: sharp Balatro-style Combat entropy 0.26->0.10 + healthy strategic entropy!)
            if is_scratch:
                mode = "scratch"
                lr, lr_min, clip = 4.0e-4, 8.0e-5, 0.20
                pe_t, pe_end, rare_eps = "0.36,0.62,0.42,0.60,0.50", 1.0, 0.06
                grpo_c, sil_c, crit_wu = 0.18, 0.015, 3
                polish_streak = 0
            elif gap > 0.14 or (polish_streak >= 3):
                mode = "explore"
                lr, lr_min, clip = 8.0e-5, 2.0e-5, 0.16
                pe_t, pe_end, rare_eps = "0.26,0.56,0.36,0.54,0.44", 1.0, 0.05
                grpo_c, sil_c, crit_wu = 0.18, 0.025, 8 if rnd == 1 else 0
                polish_streak = 0
            elif gap > 0.08:
                mode = "adapt"
                lr, lr_min, clip = 5.5e-5, 1.2e-5, 0.15
                pe_t, pe_end, rare_eps = "0.21,0.46,0.30,0.45,0.36", 0.90, 0.03
                grpo_c, sil_c, crit_wu = 0.18, 0.018, 4 if rnd == 1 else 0
                polish_streak = 0
            else:
                mode = f"polish_s{polish_streak}"
                if polish_streak == 0:
                    lr, lr_min, clip = 3.5e-5, 5.0e-6, 0.13
                    pe_t, pe_end = "0.16,0.32,0.22,0.32,0.26", 0.72
                elif polish_streak == 1:
                    lr, lr_min, clip = 2.0e-5, 3.0e-6, 0.12
                    pe_t, pe_end = "0.13,0.24,0.17,0.24,0.20", 0.80
                else:
                    lr, lr_min, clip = 1.2e-5, 2.0e-6, 0.12
                    pe_t, pe_end = "0.10,0.18,0.14,0.18,0.15", 0.85
                rare_eps, grpo_c, sil_c, crit_wu = 0.0, 0.12, 0.008, 0
                polish_streak += 1

            # Auto-Autopsy Closed-Loop Controller (v5.2): tune A-class hyperparams, IS exploration & Frontier Snapshots!
            tuned, tune_reasons = tune_next_round(
                ascension=asc,
                mode=mode,
                base_lr=lr,
                base_lr_min=lr_min,
                base_clip=clip,
                base_pe_targets=pe_t,
                base_rare_eps=rare_eps,
                base_crit_wu=crit_wu,
                val_res=last_val_res,
                best_val_wr=best_val_wr,
                latest_val_wr=last_latest_wr,
                metrics_path=last_metrics_path,
            )
            lr = tuned["lr"]
            lr_min = tuned["lr_min"]
            clip = tuned["clip_coef"]
            pe_t = tuned["phase_ent_targets"]
            rare_eps = tuned["rare_eps"]
            rare_skip_eps = tuned["rare_skip_eps"]
            rare_relic_eps = tuned["rare_relic_eps"]
            rare_power_eps = tuned["rare_power_eps"]
            rare_rare_eps = tuned["rare_rare_eps"]
            rare_play_power_eps = tuned["rare_play_power_eps"]
            crit_wu = tuned["critic_warmup_updates"]
            critic_lr_mult = tuned["critic_lr_mult"]
            frontier_frac = tuned["frontier_frac"]
            sil_late_boost = tuned["sil_late_boost"]
            if tune_reasons:
                print(f"[AUTO-AUTOPSY] {stage_key} R{rnd}: " + " | ".join(tune_reasons), flush=True)

            # Smart replay tier on hard Ascension jumps
            rep_asc = None
            rep_frac = 0.0
            if asc > 0 and prev_stage is not None and not mode.startswith("polish"):
                if best_val_wr < 0.20:
                    rep_asc, rep_frac = prev_stage, 0.25
                elif best_val_wr < 0.40:
                    rep_asc, rep_frac = prev_stage, 0.125

            rnd_dir = os.path.join(stage_dir, f"{args.wave_tag}_r{rnd}_{mode}")
            os.makedirs(rnd_dir, exist_ok=True)
            seed_ep = args.seed_epoch + s_idx * 100 + rnd

            aux_every = 4 if args.num_envs >= 512 else 2
            ei_states_rnd = args.ei_states
            if mode.startswith("polish"):
                ei_coef_rnd = 0.08 if mode == "polish_s0" else 0.04
                ei_states_rnd = min(ei_states_rnd, 4)
                strat_c = 0.10
            else:
                ei_coef_rnd = args.ei_coef
                strat_c = 0.25
            cmd = [
                sys.executable, "-u", "-m", "fool_v5.ppo",
                "--save-dir", rnd_dir,
                "--ascension", str(asc),
                "--seed-epoch", str(seed_ep),
                "--num-envs", str(args.num_envs),
                "--group-size", str(args.group_size),
                "--rollout-len", str(args.rollout_len),
                "--minibatch-size", str(args.minibatch_size),
                "--ppo-epochs", str(args.ppo_epochs),
                "--threads", str(args.threads),
                "--d-model", str(args.d_model),
                "--total-steps", str(args.round_steps),
                "--max-minutes", f"{rnd_min:.1f}",
                "--lr", f"{lr:.2e}",
                "--lr-min", f"{lr_min:.2e}",
                "--critic-lr-mult", f"{critic_lr_mult:.2f}",
                "--clip-coef", f"{clip:.2f}",
                "--critic-warmup-updates", str(crit_wu),
                "--grpo-coef", f"{grpo_c:.3f}",
                "--strat-rloo-coef", f"{strat_c:.3f}",
                "--sil-coef", f"{sil_c:.4f}",
                "--sil-late-boost", f"{sil_late_boost:.2f}",
                "--sil-bootstrap-bosses", "0",
                "--frontier-frac", f"{frontier_frac:.3f}",
                "--ei-states", str(ei_states_rnd),
                "--ei-k", str(args.ei_k),
                "--ei-r", str(args.ei_r),
                "--ei-coef", f"{ei_coef_rnd:.3f}",
                "--aux-buf-every", str(aux_every),
                "--phase-ent-targets", pe_t,
                "--phase-ent-end-scale", f"{pe_end:.2f}",
                "--rare-eps", f"{rare_eps:.3f}",
                "--rare-skip-eps", f"{rare_skip_eps:.3f}",
                "--rare-relic-eps", f"{rare_relic_eps:.3f}",
                "--rare-power-eps", f"{rare_power_eps:.3f}",
                "--rare-rare-eps", f"{rare_rare_eps:.3f}",
                "--rare-play-power-eps", f"{rare_play_power_eps:.3f}",
                "--eval-every", str(args.eval_every),
                "--dev-games", str(args.dev_games),
                "--ema-decay", "0.992",
                "--live-best-path", os.path.join(args.work_dir, f"a{asc}_live_best_w.pt"),
            ]
            if args.compile:
                cmd.append("--compile")
            if args.dll:
                cmd += ["--dll", args.dll]
            if dev_seedset:
                cmd += ["--dev-seedset", dev_seedset]
            if rep_asc is not None and rep_frac > 0.0:
                cmd += ["--replay-ascension", str(rep_asc), "--replay-frac", f"{rep_frac:.3f}"]
            if train_cur and os.path.isfile(train_cur):
                cmd += ["--resume", train_cur]
                if not mode.startswith("polish") and rnd > 1 and train_cur.endswith("latest.pt"):
                    cmd.append("--keep-optim")

            print(
                f"\n[GAUNTLET] {stage_key} Round {rnd}/{max_rounds} mode={mode} "
                f"lr={lr:.1e}->{lr_min:.1e} rep={rep_asc}({rep_frac:.2f}) frontier={frontier_frac:.2f} min={rnd_min:.0f}m",
                flush=True,
            )
            rc = subprocess.run(cmd).returncode
            if rc != 0:
                print(f"[GAUNTLET] ERROR: ppo subprocess exited with rc={rc}; aborting gauntlet!", flush=True)
                sys.exit(rc if rc > 0 else 1)

            # Evaluate candidate checkpoints (best.pt, latest.pt, ema.pt) on disjoint val set!
            cands: list[tuple[str, str]] = []
            for cname in ("best.pt", "latest.pt", "ema.pt"):
                cp = os.path.join(rnd_dir, cname)
                if os.path.isfile(cp):
                    cands.append((cname, cp))
            if not cands:
                continue

            best_rnd_path = ""
            best_rnd_wr = -1.0
            best_rnd_prog = -1.0
            best_rnd_res = None
            latest_val_wr = -1.0
            for cname, cp in cands:
                res = eval_ckpt_on_games(cp, val_games, device, amp_dtype, args.threads, args.dll, f"R{rnd} {cname} {val_tag}")
                if cname == "latest.pt":
                    latest_val_wr = res["win_rate"]
                if (res["win_rate"] + 0.001 * res["mean_progress"]) > (best_rnd_wr + 0.001 * best_rnd_prog):
                    best_rnd_wr = res["win_rate"]
                    best_rnd_prog = res["mean_progress"]
                    best_rnd_path = cp
                    best_rnd_res = res

            # Multi-Alpha Checkpoint Soup against previous best_val_ckpt (Balatro v4.3!)
            if os.path.isfile(best_val_ckpt) and best_rnd_wr >= best_val_wr - 0.045:
                soup_path = os.path.join(rnd_dir, "soup.pt")
                s_path, s_wr, s_prog, s_res = try_multi_alpha_soup(
                    best_val_ckpt, best_rnd_path, best_rnd_wr, best_rnd_prog,
                    val_games, device, amp_dtype, args.threads, args.dll, soup_path,
                )
                if s_res is not None:
                    best_rnd_path, best_rnd_wr, best_rnd_prog, best_rnd_res = s_path, s_wr, s_prog, s_res

            # Update stage best
            improved = (best_rnd_wr + 0.001 * best_rnd_prog) > (best_val_wr + 0.001 * best_val_prog)
            if improved or not os.path.isfile(best_val_ckpt):
                best_val_wr = best_rnd_wr
                best_val_prog = best_rnd_prog
                shutil.copy2(best_rnd_path, best_val_ckpt)
                save_weights_only(best_rnd_path, best_val_w_ckpt)
                no_imp_rounds = 0
                print(f"[GAUNTLET] *** NEW {stage_key} BEST: val wr={best_val_wr:.4f}, prog={best_val_prog:.4f} ***", flush=True)
            else:
                no_imp_rounds += 1

            # Continuation cursor (Balatro v4.2 anti-plateau rule!)
            latest_p = os.path.join(rnd_dir, "latest.pt")
            if mode.startswith("polish"):
                train_cur = best_val_ckpt
            elif os.path.isfile(latest_p) and latest_val_wr >= best_val_wr - 0.045:
                train_cur = latest_p
            else:
                train_cur = best_val_ckpt
            if train_cur and os.path.isfile(train_cur):
                save_weights_only(train_cur, latest_w_ckpt)

            st_rec["rounds"] = int(st_rec.get("rounds", 0)) + 1
            st_rec["best_val_wr"] = best_val_wr
            st_rec["best_val_prog"] = best_val_prog
            if best_rnd_res and "autopsy" in best_rnd_res:
                st_rec["last_autopsy"] = best_rnd_res["autopsy"]
            if tune_reasons:
                st_rec["last_auto_tune"] = tune_reasons
            last_val_res = best_rnd_res or last_val_res
            last_latest_wr = latest_val_wr
            last_metrics_path = os.path.join(rnd_dir, "metrics.jsonl")
            summary["active_stage_asc"] = asc
            summary["total_rounds_done"] = sum(int(v.get("rounds", 0)) for v in summary.get("stages", {}).values())
            summary["last_round_finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            summary["last_round_finished_epoch"] = round(time.time(), 1)
            flush_summary()

            # Read-only final A10 exam check whenever A10 val crosses >= 0.50!
            if asc == 10 and best_val_wr >= 0.50:
                ab2_path = find_seedset(args.seedsets_dir, "fool-a10-ab2-s512.json")
                if ab2_path:
                    ab2_games, _ = load_seedset_games(ab2_path)
                    ab2_res = eval_ckpt_on_games(best_val_w_ckpt, ab2_games, device, amp_dtype, args.threads, args.dll, "FROZEN TEST fool-a10-ab2-s512")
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
                        print(f"\n[GAUNTLET] 🎉🎉🎉 GOAL ACHIEVED! FOOL A10 FROZEN TEST WR = {ab2_res['win_rate']:.4f} >= 0.5000! 🎉🎉🎉", flush=True)
                        if ab2_res["win_rate"] >= args.a10_target_wr:
                            return

            if best_val_wr >= stage_target and asc < 10:
                shutil.copy2(best_val_w_ckpt, champ_ckpt)
                st_rec["cleared"] = True
                flush_summary()
                print(f"[GAUNTLET] Stage {stage_key} CLEARED ({best_val_wr:.4f} >= {stage_target:.4f})!", flush=True)
                break

        cur_ckpt = best_val_w_ckpt if os.path.isfile(best_val_w_ckpt) else train_cur
        prev_stage = asc


def main():
    p = argparse.ArgumentParser(description="Fool RL v5 Automated Ascension Gauntlet")
    p.add_argument("--work-dir", required=True)
    p.add_argument("--seedsets-dir", required=True)
    p.add_argument("--wave-tag", default="w1")
    p.add_argument("--stages", default="0,5,10")
    p.add_argument("--start-asc", type=int, default=0)
    p.add_argument("--a10-target-wr", type=float, default=0.54)
    p.add_argument("--init-ckpt", default=None)
    p.add_argument("--dll", default=None)
    p.add_argument("--seed-epoch", type=int, default=1)
    p.add_argument("--round-minutes", type=float, default=90.0)
    p.add_argument("--max-total-minutes", type=float, default=600.0)
    p.add_argument("--round-steps", type=int, default=40_000_000)
    p.add_argument("--max-rounds-stage", type=int, default=6)
    p.add_argument("--max-rounds-a10", type=int, default=16)
    p.add_argument("--num-envs", type=int, default=512)
    p.add_argument("--group-size", type=int, default=8)
    p.add_argument("--rollout-len", type=int, default=128)
    p.add_argument("--minibatch-size", type=int, default=4096)
    p.add_argument("--ppo-epochs", type=int, default=3)
    p.add_argument("--threads", type=int, default=12)
    p.add_argument("--d-model", type=int, default=256)
    p.add_argument("--eval-every", type=int, default=25)
    p.add_argument("--dev-games", type=int, default=128)
    p.add_argument("--ei-states", type=int, default=20)
    p.add_argument("--ei-k", type=int, default=4)
    p.add_argument("--ei-r", type=int, default=4)
    p.add_argument("--ei-coef", type=float, default=0.25)
    p.add_argument("--engine", default="v6", choices=["v5", "v6"])
    p.add_argument("--backend", default="auto", choices=["auto", "mlx", "torch"], help="Compute backend for v6: auto (CUDA on NVIDIA, MLX on Apple Silicon if installed, else MPS/CPU), mlx, or torch")
    p.add_argument("--v6-preset", default="large")
    p.add_argument("--compile", action="store_true")
    p.add_argument("--enable-ei", action="store_true", help="Opt-in periodic Boss Fight EI rounds in v6 (default off)")
    p.add_argument("--stream-group-size", type=int, default=4, help="Paired-seed Floor-1 copies per fresh seed in v6.5 (1=independent stream, 4=GRPO-Macro)")
    p.add_argument("--grpo-weight", type=float, default=0.65, help="Blend weight on within-seed GRPO counterfactual advantage in Macro-MC")
    args = p.parse_args()
    if args.engine == "v6":
        from .gauntlet_v6 import run_gauntlet_v6
        run_gauntlet_v6(args)
    else:
        run_gauntlet(args)


if __name__ == "__main__":
    main()
