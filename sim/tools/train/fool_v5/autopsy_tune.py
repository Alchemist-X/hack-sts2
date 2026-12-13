"""Auto-Autopsy Closed-Loop Controller for Fool RL v5.2.

Inspects the just-finished round's validation behavioral autopsy and trailing training
telemetry (metrics.jsonl) and applies bounded, Critic-safe (A-class) adjustments for the
next round:
  - Step-size / KL guard (prevents under-stepping when kl < 0.007 or overshoot when kl > 0.032)
  - Critic health guard (boosts critic_lr_mult / warmup if explained variance < 0.60)
  - Unbiased rare-action IS exploration nudges (Smith, Elite, SkipCard on bloated decks, ShopRelic)
  - Adaptive Frontier Snapshot Curriculum (oversamples real Act 2/3 snapshots when Act 1 is
    mastered but Act 2/3 Bosses are the funnel bottleneck; cleanly disables in polish mode)
  - Anti-collapse per-phase entropy target nudges

Never modifies reward weights or network architecture mid-wave (B-class changes remain explicit).
"""

from __future__ import annotations

import json
import os
from typing import Any


def _read_tail_metrics(metrics_path: str | None, tail_n: int = 20) -> dict[str, Any]:
    if not metrics_path or not os.path.isfile(metrics_path):
        return {}
    rows: list[dict[str, Any]] = []
    try:
        with open(metrics_path, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    rows.append(json.loads(ln))
    except Exception:
        return {}
    if not rows:
        return {}
    sub = rows[-tail_n:]
    n = float(len(sub))
    mean_kl = sum(float(r.get("kl", 0.015)) for r in sub) / n
    mean_ev = sum(float(r.get("ev", 0.75)) for r in sub) / n
    pe_lists = [r.get("pe") for r in sub if isinstance(r.get("pe"), list) and len(r["pe"]) == 5]
    mean_pe = [sum(float(p[i]) for p in pe_lists) / len(pe_lists) for i in range(5)] if pe_lists else None
    return {"mean_kl": mean_kl, "mean_ev": mean_ev, "mean_pe": mean_pe, "n_rows": len(rows)}


def tune_next_round(
    *,
    ascension: int,
    mode: str,
    base_lr: float,
    base_lr_min: float,
    base_clip: float,
    base_pe_targets: str,
    base_rare_eps: float,
    base_crit_wu: int,
    val_res: dict[str, Any] | None,
    best_val_wr: float,
    latest_val_wr: float,
    metrics_path: str | None,
) -> tuple[dict[str, Any], list[str]]:
    """Compute bounded A-class closed-loop adjustments for the next round."""
    is_polish = mode.startswith("polish")
    is_scratch = (mode == "scratch")

    lr = float(base_lr)
    lr_min = float(base_lr_min)
    clip = float(base_clip)
    pe = [float(x) for x in base_pe_targets.split(",")]
    rare_eps = float(base_rare_eps)
    rare_skip_eps = 0.0
    rare_relic_eps = 0.0 if (is_polish or is_scratch) else 0.08
    rare_power_eps = 0.0 if is_polish else (0.12 if is_scratch else 0.14)
    rare_rare_eps = 0.0 if is_polish else (0.06 if is_scratch else 0.08)
    rare_play_power_eps = 0.0 if is_polish else (0.12 if is_scratch else 0.14)
    crit_wu = int(base_crit_wu)
    critic_lr_mult = 1.5
    frontier_frac = 0.0
    sil_late_boost = 1.8

    reasons: list[str] = []
    tail = _read_tail_metrics(metrics_path, tail_n=20)
    aut = (val_res or {}).get("autopsy") or {}

    # 1. Step-size / KL closed-loop guard
    if tail:
        m_kl = float(tail["mean_kl"])
        m_ev = float(tail["mean_ev"])
        if not is_polish and not is_scratch:
            if m_kl < 0.0075 and latest_val_wr >= best_val_wr - 0.02:
                lr = min(1.8e-4, lr * 1.25)
                lr_min = min(5.0e-5, lr_min * 1.40)
                reasons.append(f"low_kl({m_kl:.4f})->lr={lr:.1e}->{lr_min:.1e}")
            elif m_kl > 0.032:
                lr = max(4.0e-5, lr * 0.78)
                clip = max(0.12, clip - 0.015)
                reasons.append(f"high_kl({m_kl:.4f})->lr={lr:.1e},clip={clip:.2f}")
        if m_ev < 0.60:
            critic_lr_mult = 2.0
            crit_wu = max(crit_wu, 2)
            reasons.append(f"low_ev({m_ev:.2f})->critic_mult=2.0,wu={crit_wu}")
        # Anti-collapse phase entropy nudge
        m_pe = tail.get("mean_pe")
        if m_pe and not is_polish:
            for pid in range(5):
                if m_pe[pid] < 0.55 * pe[pid]:
                    pe[pid] = min(0.75, pe[pid] + 0.04)
                    reasons.append(f"pe[{pid}]_low({m_pe[pid]:.2f})->{pe[pid]:.2f}")

    if latest_val_wr >= 0.0 and best_val_wr > 0.05 and (latest_val_wr < best_val_wr - 0.035) and not is_polish:
        lr = max(3.0e-5, lr * 0.80)
        reasons.append(f"latest_drop({latest_val_wr:.3f}<{best_val_wr:.3f})->lr={lr:.1e}")

    # 2. Behavioral autopsy -> unbiased IS exploration nudges (non-polish only)
    if aut and not is_polish:
        sm_rat = float(aut.get("smith_ratio", 0.25))
        avg_dk = float(aut.get("avg_final_deck", 20.0))
        avg_pwr = float(aut.get("avg_powers_per_game", 0.5))
        elt_g = float(aut.get("elites_won_per_game", 1.3))
        if sm_rat < 0.22:
            rare_eps = max(rare_eps, 0.065)
            pe[3] = min(0.62, pe[3] + 0.04)
            reasons.append(f"low_smith({sm_rat:.2f})->rare_eps={rare_eps:.3f},pe3={pe[3]:.2f}")
        if elt_g < 1.15:
            rare_eps = max(rare_eps, 0.060)
            reasons.append(f"low_elites({elt_g:.2f})->rare_eps={rare_eps:.3f}")
        if avg_dk > 21.5:
            rare_skip_eps = 0.140 if avg_dk > 23.0 else 0.090
            pe[1] = min(0.64, pe[1] + 0.03)
            reasons.append(f"deck_bloat({avg_dk:.1f})->rare_skip={rare_skip_eps:.3f},pe1={pe[1]:.2f}")
        if avg_pwr < 2.2:
            rare_power_eps = 0.15
            rare_play_power_eps = 0.12
            rare_rare_eps = 0.06
            reasons.append(f"low_powers({avg_pwr:.2f})->pwr_is=0.15,play_pwr=0.12,rare_is=0.06")
        else:
            rare_power_eps = 0.05
            rare_play_power_eps = 0.05
            rare_rare_eps = 0.03

    # 3. Frontier Snapshot Curriculum (Act 2/3 mid-run snapshots!)
    # Activates automatically once Act 1 is being cleared reasonably (>=35%) and WR hasn't entered polish!
    if not is_polish and not is_scratch:
        fun = (val_res or {}).get("funnel") or (val_res or {})
        a1_ent = int(fun.get("act1_boss_entered", 0))
        a1_won = int(fun.get("act1_boss_won", 0))
        a1_rate = (a1_won / float(a1_ent)) if a1_ent >= 10 else (0.5 if best_val_wr >= 0.05 else 0.0)
        if best_val_wr < 0.25 and (a1_rate >= 0.35 or ascension >= 5):
            frontier_frac = 0.30
            sil_late_boost = 2.2
            reasons.append(f"act23_funnel(A1B={a1_rate:.2f},wr={best_val_wr:.2f})->frontier=0.30,sil_late=2.2")
        elif best_val_wr < 0.45:
            frontier_frac = 0.20
            sil_late_boost = 2.0
            reasons.append(f"act3_push(wr={best_val_wr:.2f})->frontier=0.20,sil_late=2.0")
        else:
            frontier_frac = 0.125
            sil_late_boost = 1.8
            reasons.append(f"late_mix(wr={best_val_wr:.2f})->frontier=0.125")

    out = {
        "lr": lr,
        "lr_min": lr_min,
        "clip_coef": clip,
        "phase_ent_targets": ",".join(f"{x:.2f}" for x in pe),
        "rare_eps": rare_eps,
        "rare_skip_eps": rare_skip_eps,
        "rare_relic_eps": rare_relic_eps,
        "rare_power_eps": rare_power_eps,
        "rare_rare_eps": rare_rare_eps,
        "rare_play_power_eps": rare_play_power_eps,
        "critic_warmup_updates": crit_wu,
        "critic_lr_mult": critic_lr_mult,
        "frontier_frac": frontier_frac,
        "sil_late_boost": sil_late_boost,
    }
    return out, reasons
