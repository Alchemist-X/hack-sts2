"""Compacted Fast Greedy Evaluator, Behavioral Autopsy, and Multi-Alpha Checkpoint Soup for Fool v5.

Evaluates strictly on unmodified Sts2Sim.Vec (macros='all', greedy argmax, loop-breaker OFF,
protocol v0.2 exact progress & win rate) on official frozen seedsets or disjoint Ascension val sets.
"""

from __future__ import annotations

from collections import Counter
import copy
import json
import math
import os
import time
import numpy as np
import torch

from sts2vec import VecEnv, PoolSpec, FreshEntry, FLOOR_STEP_CAP
from .pack import ObsPacker, MAX_CANDS
from .env_wrapper import compute_protocol_progress
from .net import FoolNetV5, FoolNetConfig, load_weights_compat


PACK_KEYS = (
    "global_f", "global_ids", "hand_ids", "hand_f", "enemy_ids", "enemy_f",
    "relic_ids", "relic_f", "power_ids", "power_f", "potion_ids", "potion_f",
    "cand_ids", "cand_ptrs", "cand_f", "cand_mask", "deck_bag",
)


def wilson_ci95(k: int, n: int) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 1.0)
    z = 1.959963984540054
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return (max(0.0, center - half), min(1.0, center + half))


def mean_ci95(vals: list[float]) -> tuple[float, float, float]:
    n = len(vals)
    if n == 0:
        return (0.0, 0.0, 0.0)
    arr = np.asarray(vals, dtype=np.float64)
    m = float(arr.mean())
    if n < 2:
        return (m, m, m)
    se = float(arr.std(ddof=1) / math.sqrt(n))
    return (m, m - 1.96 * se, m + 1.96 * se)


def load_seedset_games(seedset_path: str) -> tuple[list[tuple[str, str, int]], dict]:
    with open(seedset_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    asc = int(data.get("ascension", 10))
    games = [(g.get("character", "FOOL"), g["seed"], int(g.get("ascension", asc))) for g in data["games"]]
    return games, data


def make_disjoint_val_games(ascension: int, n_games: int, prefix: str = "V5VAL") -> list[tuple[str, str, int]]:
    return [("FOOL", f"{prefix}A{ascension}S{i:04d}", int(ascension)) for i in range(n_games)]


def load_checkpoint_model(ckpt_path: str, device: torch.device) -> tuple[FoolNetV5, dict]:
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    cfg = FoolNetConfig.from_dict(ckpt["cfg"])
    model = FoolNetV5(cfg).to(device)
    load_weights_compat(model, ckpt["model"])
    model.eval()
    return model, ckpt


def blend_state_dicts(sd_a: dict[str, torch.Tensor], sd_b: dict[str, torch.Tensor], alpha: float) -> dict[str, torch.Tensor]:
    """Return alpha * sd_a + (1 - alpha) * sd_b for floating-point tensors."""
    out: dict[str, torch.Tensor] = {}
    for k, va in sd_a.items():
        vb = sd_b[k]
        if torch.is_floating_point(va):
            out[k] = (va.float() * alpha + vb.float() * (1.0 - alpha)).to(va.dtype)
        else:
            out[k] = va.clone()
    return out


@torch.inference_mode()
def evaluate_policy(
    model: FoolNetV5,
    games: list[tuple[str, str, int]],
    device: torch.device,
    *,
    batch_size: int = 128,
    threads: int = 12,
    greedy: bool = True,
    step_cap: int = 3000,
    floor_step_cap: int = FLOOR_STEP_CAP,
    macros: str = "all",
    amp_dtype: torch.dtype | None = None,
    dll: str | os.PathLike | None = None,
    autopsy: bool = True,
) -> dict:
    """Fast compacted evaluation of FoolNetV5 on a fixed list of (character, seed, ascension) games."""
    t0 = time.perf_counter()
    was_training = model.training
    model.eval()

    n_total = len(games)
    bsz = min(int(batch_size), n_total)
    env = VecEnv(
        bsz,
        threads=threads,
        step_cap=step_cap,
        auto_reset=False,
        pool=PoolSpec(count=0),
        pool_cache=min(n_total, 2048),
        fast_path=True,
        floor_step_cap=floor_step_cap,
        macros=macros,
        dll=dll,
    )
    packer = ObsPacker(env.schema, max_cands=MAX_CANDS)
    le_c = env.schema.cols("last_episode")
    enc_vocab = env.schema.vocab.encounters
    card_vocab = env.schema.vocab.cards

    # Add all games to StartPool and warm in parallel
    entry_ids: list[int] = []
    for char, seed, asc in games:
        entry_ids.append(env.pool.add_fresh(char, seed=seed, ascension=asc, content="ported_only"))
    env.pool.warm()

    wins_list: list[int] = []
    prog_list: list[float] = []
    ext_prog_list: list[float] = []
    floor_list: list[int] = []
    steps_list: list[int] = []
    trunc_n = 0
    act1_boss_entered = 0
    act1_boss_won = 0
    act2_boss_entered = 0
    act2_boss_won = 0
    act3_entered = 0
    act3_boss1_won = 0

    elites_won_list: list[int] = []
    heals_list: list[int] = []
    smiths_list: list[int] = []
    removals_list: list[int] = []
    fizzles_list: list[int] = []
    deck_sizes: list[int] = []
    deck_powers_list: list[int] = []
    unused_pots_loss: list[int] = []
    death_encounters: Counter[str] = Counter()
    final_deck_cards: Counter[str] = Counter()
    per_game_results: list[dict] = []

    use_amp = (amp_dtype is not None) and (device.type == "cuda")

    # Process in chunks of bsz
    for start_idx in range(0, n_total, bsz):
        chunk = games[start_idx : start_idx + bsz]
        m = len(chunk)
        eids = np.full(bsz, -1, dtype=np.int32)
        active = np.zeros(bsz, dtype=bool)
        for j in range(m):
            eids[j] = entry_ids[start_idx + j]
            active[j] = True
        obs = env.reset(mask=active, start_ids=eids)

        prev_act_floor = obs["global_i"][:, 6].copy()
        prev_act_rooms = np.maximum(obs["aux"][:, 13].astype(np.int32), 1)
        prev_bosses = obs["aux"][:, 5].astype(np.int32)
        prev_combats = obs["aux"][:, 6].astype(np.int32)
        prev_is_elite = np.zeros(bsz, dtype=bool)
        prev_is_combat = obs["global_i"][:, 57] != 0
        prev_usable_pots = (obs["potions"][:, :4, 1] > 0).sum(axis=1)
        prev_deck = obs["deck"].copy()
        prev_deck_n = obs["global_i"][:, 19].copy()
        prev_in_boss = np.zeros(bsz, dtype=bool)

        ep_elites = np.zeros(bsz, dtype=np.int32)
        ep_heals = np.zeros(bsz, dtype=np.int32)
        ep_smiths = np.zeros(bsz, dtype=np.int32)
        ep_removals = np.zeros(bsz, dtype=np.int32)
        ep_fizzles = np.zeros(bsz, dtype=np.int32)
        ep_reached_a1_boss = np.zeros(bsz, dtype=bool)
        ep_reached_a2_boss = np.zeros(bsz, dtype=bool)

        actions = np.full(bsz, -1, dtype=np.int32)
        rng_np = np.random.default_rng(12345 + start_idx)

        while active.any():
            act_idx = np.flatnonzero(active)
            # Compact obs to active slots whenever < 75% active!
            if act_idx.size < (bsz * 3) // 4:
                sub_obs = {k: v[act_idx] for k, v in obs.items()}
                packed = packer.pack(sub_obs, compact_k=True)
            else:
                packed = packer.pack(obs, compact_k=True)
                act_idx = None

            t_in = [torch.from_numpy(packed[k]).to(device, non_blocking=(device.type == "cuda")) for k in PACK_KEYS]
            if use_amp:
                with torch.amp.autocast("cuda", dtype=amp_dtype):
                    logits = model.forward_logits(*t_in)
            else:
                logits = model.forward_logits(*t_in)

            if greedy:
                picked = logits.argmax(dim=-1).cpu().numpy().astype(np.int32)
            else:
                probs = torch.softmax(logits.float(), dim=-1).cpu().numpy()
                cdf = np.cumsum(probs, axis=-1)
                u = rng_np.random(probs.shape[0])[:, None]
                picked = (cdf < u).sum(axis=-1).astype(np.int32)
                picked = np.minimum(picked, probs.shape[1] - 1)

            actions[:] = -1
            if act_idx is not None:
                actions[act_idx] = picked
                live_slots = act_idx
            else:
                live_slots = np.flatnonzero(active)
                actions[live_slots] = picked[live_slots]

            # Record pre-step action telemetry for active slots
            if autopsy:
                cand = obs["cand"]
                a_s = np.clip(actions[live_slots], 0, cand.shape[1] - 1)
                kind = cand[live_slots, a_s, 0]
                opt = cand[live_slots, a_s, 6]
                cid = np.clip(cand[live_slots, a_s, 7], 0, packer.n_cards - 1)
                fizz = (kind == 0) & (packer.tag_shoot[cid] > 0.5) & (obs["arrows"][live_slots, 1] == 0)
                ep_fizzles[live_slots] += fizz.astype(np.int32)
                is_r = (kind == 11)
                if is_r.any():
                    rs = live_slots[is_r]
                    ro = obs["rest"][rs, np.clip(opt[is_r], 0, 8), 0]
                    ep_heals[rs] += (ro == packer.rest_heal_id).astype(np.int32)
                    ep_smiths[rs] += (ro == packer.rest_smith_id).astype(np.int32)
                is_b = (kind == 9)
                if is_b.any():
                    bs = live_slots[is_b]
                    sc = obs["shop"][bs, np.clip(opt[is_b], 0, 13), 0]
                    ep_removals[bs] += (sc == 3).astype(np.int32)

            # Save pre-step state for active slots
            gi_pre = obs["global_i"]
            r_pre = np.clip(gi_pre[live_slots, 7], 0, 17)
            c_pre = np.clip(gi_pre[live_slots, 8], 0, 6)
            hc_pre = (gi_pre[live_slots, 7] >= 0) & (gi_pre[live_slots, 8] >= 0)
            rt_pre = np.where(hc_pre, obs["map_nodes"][live_slots, r_pre, c_pre, 0], 0)
            prev_is_elite[live_slots] = (rt_pre == 6)
            prev_in_boss[live_slots] = (rt_pre == 7)
            ep_reached_a1_boss[live_slots] |= (rt_pre == 7) & (gi_pre[live_slots, 3] == 0)
            ep_reached_a2_boss[live_slots] |= (rt_pre == 7) & (gi_pre[live_slots, 3] == 1)
            prev_act_floor[live_slots] = gi_pre[live_slots, 6]
            prev_act_rooms[live_slots] = np.maximum(obs["aux"][live_slots, 13].astype(np.int32), 1)
            prev_bosses[live_slots] = obs["aux"][live_slots, 5].astype(np.int32)
            prev_combats[live_slots] = obs["aux"][live_slots, 6].astype(np.int32)
            prev_is_combat[live_slots] = gi_pre[live_slots, 57] != 0
            prev_usable_pots[live_slots] = (obs["potions"][live_slots, :4, 1] > 0).sum(axis=1)
            prev_deck[live_slots] = obs["deck"][live_slots]
            prev_deck_n[live_slots] = gi_pre[live_slots, 19]

            # Step only active slots (ABI 3 step_masked!)
            obs, _rew, term, trunc, _status, info = env.step_masked(actions, active)
            dones = (term.astype(bool) | trunc.astype(bool)) & active
            still = active & (~dones)
            if still.any():
                st = np.flatnonzero(still)
                d_c = np.maximum(0, obs["aux"][st, 6].astype(np.int32) - prev_combats[st])
                ep_elites[st] += ((d_c > 0) & prev_is_elite[st]).astype(np.int32)

            if dones.any():
                le = info["last_episode"]
                for j in np.flatnonzero(dones):
                    j = int(j)
                    active[j] = False
                    char, seed, asc = chunk[j]
                    win = bool(le[j, le_c["win"]] != 0)
                    ep_floor = int(le[j, le_c["floor"]])
                    ep_act0 = int(le[j, le_c["act"]])
                    ep_steps = int(le[j, le_c["steps"]])
                    is_trunc = bool(trunc[j] != 0)
                    last_enc_id = int(le[j, le_c["last_encounter_id"]])
                    bosses_k = int(prev_bosses[j]) + (1 if win else 0)
                    prog = compute_protocol_progress(win, ep_act0, int(prev_act_floor[j]), int(prev_act_rooms[j]), asc)
                    ext_p = 1.0 if win else (0.985 if (asc >= 10 and bosses_k >= 3) else prog)

                    wins_list.append(1 if win else 0)
                    prog_list.append(prog)
                    ext_prog_list.append(ext_p)
                    floor_list.append(ep_floor)
                    steps_list.append(ep_steps)
                    if is_trunc:
                        trunc_n += 1
                    if ep_reached_a1_boss[j] or bosses_k >= 1:
                        act1_boss_entered += 1
                    if bosses_k >= 1:
                        act1_boss_won += 1
                    if ep_reached_a2_boss[j] or bosses_k >= 2:
                        act2_boss_entered += 1
                    if bosses_k >= 2:
                        act2_boss_won += 1
                        act3_entered += 1
                    if bosses_k >= 3:
                        act3_boss1_won += 1

                    if autopsy:
                        elites_won_list.append(int(ep_elites[j]))
                        heals_list.append(int(ep_heals[j]))
                        smiths_list.append(int(ep_smiths[j]))
                        removals_list.append(int(ep_removals[j]))
                        fizzles_list.append(int(ep_fizzles[j]))
                        deck_sizes.append(int(prev_deck_n[j]))
                        if not win:
                            if prev_is_combat[j]:
                                unused_pots_loss.append(int(prev_usable_pots[j]))
                            if 0 < last_enc_id < len(enc_vocab):
                                death_encounters[enc_vocab[last_enc_id]] += 1
                        n_pwr_d = 0
                        for row_idx in range(min(int(prev_deck_n[j]), 96)):
                            cid_d = int(prev_deck[j, row_idx, 0])
                            if 0 < cid_d < len(card_vocab):
                                if packer.card_is_power[cid_d] > 0.5:
                                    n_pwr_d += 1
                                cname = card_vocab[cid_d]
                                if cname not in ("STRIKE_FOOL", "DEFEND_FOOL", "FOOLISH_SHOT", "ASCENDERS_BANE"):
                                    final_deck_cards[cname] += 1
                        deck_powers_list.append(n_pwr_d)

                    per_game_results.append({
                        "seed": seed, "ascension": asc, "win": int(win),
                        "progress": round(prog, 5), "floor": ep_floor, "act": ep_act0 + 1,
                        "steps": ep_steps, "bosses": bosses_k, "trunc": int(is_trunc),
                    })

    env.close()
    if was_training:
        model.train()

    elapsed = time.perf_counter() - t0
    n_wins = int(sum(wins_list))
    wr = n_wins / max(1, n_total)
    wr_lo, wr_hi = wilson_ci95(n_wins, n_total)
    pm, p_lo, p_hi = mean_ci95(prog_list)

    res = {
        "n_games": n_total,
        "wins": n_wins,
        "win_rate": wr,
        "win_ci95": [wr_lo, wr_hi],
        "mean_progress": pm,
        "progress_ci95": [p_lo, p_hi],
        "mean_ext_progress": float(np.mean(ext_prog_list)) if ext_prog_list else 0.0,
        "mean_floor": float(np.mean(floor_list)) if floor_list else 0.0,
        "mean_steps": float(np.mean(steps_list)) if steps_list else 0.0,
        "truncated": trunc_n,
        "elapsed_s": round(elapsed, 2),
        "funnel": {
            "act1_boss_entered": act1_boss_entered,
            "act1_boss_won": act1_boss_won,
            "act2_boss_entered": act2_boss_entered,
            "act2_boss_won": act2_boss_won,
            "act3_entered": act3_entered,
            "act3_boss1_won": act3_boss1_won,
            "wins": n_wins,
        },
    }
    if autopsy:
        tot_h = sum(heals_list)
        tot_s = sum(smiths_list)
        res["autopsy"] = {
            "elites_won_per_game": round(float(np.mean(elites_won_list)), 3) if elites_won_list else 0.0,
            "heals_per_game": round(float(np.mean(heals_list)), 3) if heals_list else 0.0,
            "smiths_per_game": round(float(np.mean(smiths_list)), 3) if smiths_list else 0.0,
            "smith_ratio": round(tot_s / max(1, tot_h + tot_s), 3),
            "removals_per_game": round(float(np.mean(removals_list)), 3) if removals_list else 0.0,
            "avg_final_deck": round(float(np.mean(deck_sizes)), 2) if deck_sizes else 0.0,
            "avg_powers_per_game": round(float(np.mean(deck_powers_list)), 2) if deck_powers_list else 0.0,
            "shoot_fizzles_per_game": round(float(np.mean(fizzles_list)), 3) if fizzles_list else 0.0,
            "unused_pots_per_combat_death": round(float(np.mean(unused_pots_loss)), 3) if unused_pots_loss else 0.0,
            "top_death_encounters": death_encounters.most_common(10),
            "top_drafted_cards": final_deck_cards.most_common(15),
        }
    return res


def format_eval_line(tag: str, res: dict) -> str:
    f = res["funnel"]
    lo, hi = res["win_ci95"]
    s = (
        f"[{tag}] wr={res['win_rate']:.4f} ({res['wins']}/{res['n_games']}, CI=[{lo:.4f},{hi:.4f}]) "
        f"prog={res['mean_progress']:.4f} flr={res['mean_floor']:.1f} trunc={res['truncated']} "
        f"A1B={f['act1_boss_won']}/{f['act1_boss_entered']} A2B={f['act2_boss_won']}/{f['act2_boss_entered']} "
        f"A3B1={f['act3_boss1_won']} ({res['elapsed_s']:.1f}s)"
    )
    if "autopsy" in res:
        a = res["autopsy"]
        s += (
            f" | elt={a['elites_won_per_game']:.2f} smth={a['smith_ratio']:.2f} "
            f"rem={a['removals_per_game']:.2f} dk={a['avg_final_deck']:.1f} pwr={a.get('avg_powers_per_game', 0.0):.2f} "
            f"fiz={a['shoot_fizzles_per_game']:.2f} potL={a['unused_pots_per_combat_death']:.2f}"
        )
    return s


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Evaluate FoolNetV5 checkpoint on STS2 Fool seedset")
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--seedset", default=None, help="Path to frozen seedset JSON")
    ap.add_argument("--ascension", type=int, default=10)
    ap.add_argument("--n-games", type=int, default=128)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--sampled", action="store_true")
    ap.add_argument("--out-json", default=None)
    args = ap.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu"))
    amp_dtype = None
    if device.type == "cuda":
        cc = torch.cuda.get_device_capability(device)
        amp_dtype = torch.bfloat16 if cc[0] >= 8 else torch.float16

    model, _ = load_checkpoint_model(args.ckpt, device)
    if args.seedset:
        games, meta = load_seedset_games(args.seedset)
        tag = meta.get("name", os.path.basename(args.seedset))
    else:
        games = make_disjoint_val_games(args.ascension, args.n_games)
        tag = f"val-a{args.ascension}-s{args.n_games}"

    res = evaluate_policy(
        model, games, device,
        batch_size=args.batch_size, threads=args.threads,
        greedy=not args.sampled, amp_dtype=amp_dtype, autopsy=True,
    )
    print(format_eval_line(tag, res))
    if "autopsy" in res:
        print("  Top deaths:", res["autopsy"]["top_death_encounters"])
        print("  Top drafted:", res["autopsy"]["top_drafted_cards"][:10])
    if args.out_json:
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=2)


if __name__ == "__main__":
    main()
