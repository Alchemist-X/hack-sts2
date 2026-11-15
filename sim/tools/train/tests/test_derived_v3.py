"""Inputs v3, derived features (sts2train/derived.py; SPEC §4 / §7.4): hand-made tensors, no library needed.

Hand-computed cases for card_hits, pair_features, turn_budget and budget_features, a random-state consistency check
against a slow loop reference written straight from the spec text, shapes / dtype / finiteness, batch independence and
a CPU timing bound. The column lists below are checked against sim/Sts2Sim.Vec/Schema.cs, so the hand-made tensors use
the real layout.
"""

from __future__ import annotations

import math
import random
import re
import time
from pathlib import Path

import pytest
import torch

from sts2train import derived

# ---- the schema's columns (checked against Schema.cs in test_columns_match_schema) ----

GLOBAL_I = [
    "phase", "character", "ascension", "act_index", "act_id", "total_floor", "act_floor", "map_row", "map_col",
    "hp", "max_hp", "gold", "energy", "max_energy", "stars", "block", "turn", "round", "potion_slots",
    "deck_n", "draw_n", "discard_n", "exhaust_n", "orb_slots", "relic_n", "hand_n", "enemy_n", "ally_n",
    "boss_id", "second_boss_id", "card_removals_used", "removal_price", "incoming_damage", "incoming_hits",
    "prompt_kind", "prompt_min", "prompt_max", "prompt_picked", "prompt_needs_confirm", "prompt_can_cancel",
    "prompt_can_skip", "prompt_ordered", "prompt_option_n", "prompt_pile", "prompt_site_hash",
    "reward_n", "card_reward_can_skip", "card_reward_skip_consumes", "treasure_opened", "treasure_relic_id",
    "treasure_claimed", "event_id", "event_finished", "event_option_n", "rest_option_n", "shop_entry_n",
    "decision_kind", "is_combat",
]
HAND = [
    "card_id", "upgrade", "cost_current", "cost_base", "type", "target", "rarity", "keyword_mask",
    "enchant_id", "enchant_amount", "affliction_id", "playable", "playable_reason_id", "hits",
    "var_id_0", "var_id_1", "var_id_2", "var_id_3", "var_val_0", "var_val_1", "var_val_2", "var_val_3",
]
HAND_F = ["block_eff", "damage_eff_self_or_all"]
ENEMIES = ["present", "uid", "monster_id", "hp", "max_hp", "block", "flank", "behind", "intent_n"]
CAND = ["kind", "A", "B", "hand_slot", "target_slot", "potion_slot", "option_index", "card_id", "target_uid"]
HAND_CALC = ["hits_preview", "calc_var_id", "calc_value"]
COMBAT_X = ["valid", "eot_blockable", "eot_unblockable", "turn_start_hp_loss", "hp_after_eot", "hp_after_enemy_turn",
            "eot_sources_n"]
SCHEMA_LISTS = {"GlobalIFields": GLOBAL_I, "HandFields": HAND, "HandFFields": HAND_F, "EnemyFields": ENEMIES,
                "CandFields": CAND, "HandCalcFields": HAND_CALC, "CombatXFields": COMBAT_X}

H, E = 10, 6
ALL = 3          # TargetType AllEnemies (spec.enum_names["TargetType"] at 509d552)
ANY = 1          # a single-target TargetType value (only "== ALL or not" matters here)
PLAY, END_TURN, POTION = 0, 1, 2   # RunActionKind values (cand.kind)


def _cols(hand_calc=True, combat_x=True) -> dict:
    c = {"global_i": GLOBAL_I, "hand": HAND, "hand_f": HAND_F, "enemies": ENEMIES, "cand": CAND,
         "hand_dmg": [f"vs_enemy_{j}" for j in range(E)]}
    if hand_calc:
        c["hand_calc"] = HAND_CALC
    if combat_x:
        c["combat_x"] = COMBAT_X
    return {b: {f: i for i, f in enumerate(fs)} for b, fs in c.items()}


COLS = _cols()


class S:
    """A hand-made batch of observation tensors (int32 tables, float32 hand_f / hand_dmg)."""

    def __init__(self, B=1, C=8, hand_calc=True, combat_x=True):
        self.B, self.C = B, C
        self.x = {
            "global_i": torch.zeros(B, len(GLOBAL_I), dtype=torch.int32),
            "hand": torch.zeros(B, H, len(HAND), dtype=torch.int32),
            "hand_f": torch.zeros(B, H, len(HAND_F), dtype=torch.float32),
            "hand_dmg": torch.zeros(B, H, E, dtype=torch.float32),
            "enemies": torch.zeros(B, E, len(ENEMIES), dtype=torch.int32),
            "cand": torch.zeros(B, C, len(CAND), dtype=torch.int32),
            "cand_n": torch.zeros(B, dtype=torch.int32),
        }
        if hand_calc:
            self.x["hand_calc"] = torch.zeros(B, H, len(HAND_CALC), dtype=torch.int32)
        if combat_x:
            self.x["combat_x"] = torch.zeros(B, len(COMBAT_X), dtype=torch.int32)
        self.cols = _cols(hand_calc, combat_x)
        for b in range(B):
            self.combat(b)

    def gi(self, b, **kv):
        for k, v in kv.items():
            self.x["global_i"][b, GLOBAL_I.index(k)] = v
        return self

    def cx(self, b, **kv):
        for k, v in kv.items():
            self.x["combat_x"][b, COMBAT_X.index(k)] = v
        return self

    def combat(self, b, energy=3, block=0, incoming=0, eot=0):
        self.gi(b, is_combat=1, energy=energy, block=block, incoming_damage=incoming)
        if "combat_x" in self.x:
            self.cx(b, valid=1, eot_blockable=eot)
        return self

    def card(self, b, i, *, cid=7, cost=1, target=ANY, playable=1, hits=1, preview=None, dmg=None, block=0.0):
        h = self.x["hand"][b, i]
        h[HAND.index("card_id")] = cid
        h[HAND.index("cost_current")] = cost
        h[HAND.index("target")] = target
        h[HAND.index("playable")] = playable
        h[HAND.index("hits")] = hits
        if "hand_calc" in self.x:
            self.x["hand_calc"][b, i, 0] = hits if preview is None else preview
        if dmg is not None:
            d = dmg if isinstance(dmg, (list, tuple)) else [dmg] * E
            self.x["hand_dmg"][b, i] = torch.tensor(list(d) + [0.0] * (E - len(d)))
        self.x["hand_f"][b, i, 0] = block
        return self

    def enemy(self, b, j, hp, block=0, present=1):
        r = self.x["enemies"][b, j]
        r[ENEMIES.index("present")] = present
        r[ENEMIES.index("hp")] = hp
        r[ENEMIES.index("block")] = block
        return self

    def cand(self, b, c, kind=PLAY, hs=-1, ts=-1, potion=-1):
        r = self.x["cand"][b, c]
        r[CAND.index("kind")] = kind
        r[CAND.index("hand_slot")] = hs
        r[CAND.index("target_slot")] = ts
        r[CAND.index("potion_slot")] = potion
        self.x["cand_n"][b] = max(int(self.x["cand_n"][b]), c + 1)
        return self


def pair(s: S) -> torch.Tensor:
    return derived.pair_features(s.x, s.cols, ALL)


def sl(v: float) -> float:
    return math.copysign(math.log1p(abs(v)), v)


# ---- the column layout ----

def test_columns_match_schema():
    src = (Path(__file__).resolve().parents[3] / "Sts2Sim.Vec" / "Schema.cs").read_text()
    for name, fields in SCHEMA_LISTS.items():
        m = re.search(r"string\[\]\s+" + name + r"\s*=\s*\{(.*?)\};", src, re.S)
        assert m, name
        assert re.findall(r'"([^"]+)"', m.group(1)) == fields, name


# ---- card_hits ----

def test_card_hits_preview_fallback_and_floor():
    s = S()
    s.card(0, 0, hits=2, preview=3)      # hand_calc preferred
    s.card(0, 1, hits=0, preview=0)      # X cost: 0 hits -> 1
    s.card(0, 2, hits=4, preview=4)
    got = derived.card_hits(s.x, s.cols)[0]
    assert got.tolist() == [3.0, 1.0, 4.0] + [0.0] * (H - 3)          # empty rows 0
    s2 = S(hand_calc=False)
    s2.card(0, 0, hits=2).card(0, 1, hits=0)
    assert derived.card_hits(s2.x, s2.cols)[0, :3].tolist() == [2.0, 1.0, 0.0]
    # hand_calc in x but not in cols (or the reverse): not used
    cols = _cols(hand_calc=False)
    assert derived.card_hits(s.x, cols)[0, :2].tolist() == [2.0, 1.0]


# ---- pair_features ----

def test_pair_kill_threshold_and_hits_and_block():
    s = S(C=4)
    s.enemy(0, 0, hp=10).enemy(0, 1, hp=11).enemy(0, 2, hp=15, block=2)
    s.card(0, 0, dmg=10).card(0, 1, hits=3, dmg=6)
    s.cand(0, 0, hs=0, ts=0)             # 10 vs ehp 10: kill
    s.cand(0, 1, hs=0, ts=1)             # 10 vs 11: no kill
    s.cand(0, 2, hs=1, ts=2)             # 6 x 3 = 18 vs 15 + 2 = 17: kill
    s.cand(0, 3, hs=1, ts=0)             # 18 vs 10: ratio 1.8
    f = pair(s)[0]
    assert f.shape == (4, derived.N_PAIR)
    torch.testing.assert_close(f[0], torch.tensor([sl(10), sl(10), 1.0, 1.0, 0.0]))
    torch.testing.assert_close(f[1], torch.tensor([sl(10), sl(11), 0.0, 10 / 11, 0.0]))
    torch.testing.assert_close(f[2], torch.tensor([sl(18), sl(17), 1.0, 18 / 17, 0.0]))
    torch.testing.assert_close(f[3], torch.tensor([sl(18), sl(10), 1.0, 1.8, 0.0]))
    # block counted: the same 18 against hp 15 + block 4 = 19 is not a kill
    s.enemy(0, 2, hp=15, block=4)
    assert pair(s)[0, 2, 2].item() == 0.0


def test_pair_zero_rows():
    s = S(C=6)
    s.enemy(0, 0, hp=10).enemy(0, 1, hp=0, present=0)
    s.card(0, 0, dmg=12)
    s.cand(0, 0, hs=0, ts=1)                         # dead target
    s.cand(0, 1, kind=POTION, ts=0, potion=0)        # potion row on a live enemy
    s.cand(0, 2, kind=END_TURN)                      # end turn
    s.cand(0, 3, hs=-1, ts=0)                        # hand_slot -1
    s.cand(0, 4, hs=5, ts=0)                         # empty hand row
    s.cand(0, 5, hs=0, ts=0)                         # the one live row
    f = pair(s)[0]
    assert torch.count_nonzero(f[:5]) == 0
    assert f[5, 2].item() == 1.0
    # rows at or past cand_n (zero padding reads as PlayCard hand 0 on enemy 0) are zero
    s.x["cand_n"][0] = 5
    assert torch.count_nonzero(pair(s)[0]) == 0


def test_pair_aoe_counts_kills():
    s = S(C=3)
    s.enemy(0, 0, hp=8).enemy(0, 1, hp=9, block=1).enemy(0, 2, hp=20).enemy(0, 3, hp=1, present=0)
    s.card(0, 0, target=ALL, hits=2, dmg=[5, 5, 5, 5])   # 10 each: kills 8 and 9 + 1, not 20; the dead one ignored
    s.card(0, 1, target=ANY, dmg=[50, 50, 50])
    s.cand(0, 0, hs=0, ts=-1)
    s.cand(0, 1, hs=1, ts=-1)                             # untargeted, not an AllEnemies card: zero
    s.cand(0, 2, hs=0, ts=0)                              # an AllEnemies card with a slot: the single-target branch
    f = pair(s)[0]
    torch.testing.assert_close(f[0], torch.tensor([0, 0, 0, 0, sl(2)], dtype=torch.float32))
    assert torch.count_nonzero(f[1]) == 0
    assert f[2, 4].item() == 0.0 and f[2, 2].item() == 1.0


def test_pair_ratio_cap_and_zero_ehp():
    s = S(C=3)
    s.enemy(0, 0, hp=3).enemy(0, 1, hp=0)                 # an alive enemy with ehp 0 (guarded, no NaN)
    s.card(0, 0, dmg=100).card(0, 1, dmg=0, block=5)
    s.cand(0, 0, hs=0, ts=0).cand(0, 1, hs=0, ts=1).cand(0, 2, hs=1, ts=1)
    f = pair(s)[0]
    assert torch.isfinite(f).all()
    assert f[0, 3].item() == derived.RATIO_CAP and f[1, 3].item() == derived.RATIO_CAP
    assert f[1, 2].item() == 1.0                          # 100 >= 0 and > 0
    assert f[2, 2].item() == 0.0 and f[2, 3].item() == 0.0   # 0 damage never kills
    assert f[2, 1].item() == 0.0                          # symlog(ehp 0)


def test_pair_masked_outside_player_combat():
    s = S(C=1)
    s.enemy(0, 0, hp=5).card(0, 0, dmg=9).cand(0, 0, hs=0, ts=0)
    assert torch.count_nonzero(pair(s)) > 0
    s.cx(0, valid=0)                                      # enemy side / prompt: combat_x row zero
    assert torch.count_nonzero(pair(s)) == 0
    s2 = S(C=1, combat_x=False)
    s2.enemy(0, 0, hp=5).card(0, 0, dmg=9).cand(0, 0, hs=0, ts=0)
    assert torch.count_nonzero(pair(s2)) > 0
    s2.gi(0, is_combat=0)
    assert torch.count_nonzero(pair(s2)) == 0


# ---- turn_budget / budget_features ----

def test_budget_greedy_order_prefix():
    s = S()
    s.combat(0, energy=3)
    s.enemy(0, 0, hp=30).enemy(0, 1, hp=30)
    # attacks on enemy 0: [cost 2: 12, cost 1: 7, cost 1: 5, cost 0: 3] -> order 3, 7, 12, 5; cum cost 0, 1, 3, 4 -> 22
    for i, (c, d) in enumerate([(2, 12), (1, 7), (1, 5), (0, 3)]):
        s.card(0, i, cost=c, dmg=[d, 0])
    t = derived.turn_budget(s.x, s.cols)
    assert t["max_dmg"][0, 0].item() == 22.0
    assert t["max_dmg"][0, 1].item() == 0.0
    # the prefix stops at the first card that does not fit: [cost 0: 3, cost 1: 7, cost 3: 21, cost 1: 1] at energy 3:
    # keys 1e9+3, 7, 7, 1 -> 3, then 7 (hand order before the tied 21), 21 does not fit (cum 4) -> stop: 10, not 11
    s2 = S()
    s2.combat(0, energy=3).enemy(0, 0, hp=99)
    for i, (c, d) in enumerate([(0, 3), (1, 7), (3, 21), (1, 1)]):
        s2.card(0, i, cost=c, dmg=[d])
    assert derived.turn_budget(s2.x, s2.cols)["max_dmg"][0, 0].item() == 10.0


def test_budget_skips_unplayable_and_x_cost():
    s = S()
    s.combat(0, energy=3).enemy(0, 0, hp=99)
    s.card(0, 0, cost=1, dmg=[50], playable=0)            # not playable
    s.card(0, 1, cost=-2, dmg=[40])                       # unplayable cost
    s.card(0, 2, cost=1, dmg=[4])
    s.card(0, 3, cost=4, dmg=[60])                        # too expensive
    assert derived.turn_budget(s.x, s.cols)["max_dmg"][0, 0].item() == 4.0
    # X cost: costs all the energy; its key is v / energy (here 30 / 3 = 10 > 4): taken first, then nothing fits
    s.card(0, 4, cost=-1, dmg=[30])
    assert derived.turn_budget(s.x, s.cols)["max_dmg"][0, 0].item() == 30.0
    # zero energy: an X card costs 0 and is taken; the cost-1 card is not
    s.combat(0, energy=0)
    assert derived.turn_budget(s.x, s.cols)["max_dmg"][0, 0].item() == 30.0
    s.card(0, 4, cid=0, cost=0, dmg=[0])                  # remove the X card: nothing left at 0 energy
    t = derived.turn_budget(s.x, s.cols)
    assert t["max_dmg"][0, 0].item() == 0.0 and t["lethal"][0, 0].item() == 0.0


def test_budget_multi_hit_uses_hits():
    s = S()
    s.combat(0, energy=2).enemy(0, 0, hp=20)
    s.card(0, 0, cost=1, hits=3, preview=4, dmg=[5])      # hits_preview 4 -> 20
    t = derived.turn_budget(s.x, s.cols)
    assert t["max_dmg"][0, 0].item() == 20.0 and t["lethal"][0, 0].item() == 1.0


def test_budget_block_shortfall_lethal():
    s = S()
    s.combat(0, energy=3, block=4, incoming=20, eot=6)
    s.enemy(0, 0, hp=9, block=3).enemy(0, 1, hp=30).enemy(0, 2, hp=5, present=0)
    s.card(0, 0, cost=1, block=5.0)
    s.card(0, 1, cost=1, block=5.0)
    s.card(0, 2, cost=2, block=8.0)                       # key 4 < 5: after the two 5s, does not fit
    s.card(0, 3, cost=1, dmg=[12, 12, 12])
    t = derived.turn_budget(s.x, s.cols)
    assert t["max_block"][0].item() == 10.0
    assert t["shortfall"][0].item() == 12.0               # 20 + 6 - 4 - 10
    assert t["ehp"][0, :3].tolist() == [12.0, 30.0, 0.0]
    assert t["lethal"][0].tolist() == [1.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    assert t["max_dmg"][0, :3].tolist() == [12.0, 12.0, 0.0]   # the dead enemy gets nothing
    g, e = derived.budget_features(s.x, s.cols)
    torch.testing.assert_close(g[0], torch.tensor([sl(10), sl(12), 1.0, 1.0]))
    torch.testing.assert_close(e[0, 0], torch.tensor([1.0, 1.0]))
    torch.testing.assert_close(e[0, 1], torch.tensor([0.0, 0.4]))
    assert torch.count_nonzero(e[0, 2:]) == 0
    # negative shortfall: kept, flag 0
    s.combat(0, energy=3, block=40, incoming=20, eot=6)
    g, _ = derived.budget_features(s.x, s.cols)
    assert g[0, 1].item() == pytest.approx(sl(-24)) and g[0, 2].item() == 0.0
    # without combat_x: eot_blockable = 0, mask from is_combat
    s2 = S(combat_x=False)
    s2.combat(0, energy=3, block=4, incoming=20)
    s2.card(0, 0, cost=1, block=5.0)
    assert derived.turn_budget(s2.x, s2.cols)["shortfall"][0].item() == 11.0


def test_budget_masked_and_absent():
    s = S(B=3)
    for b in range(3):
        s.combat(b, energy=3, incoming=10).enemy(b, 0, hp=5)
        s.card(b, 0, cost=1, dmg=[9], block=3.0)
    s.cx(1, valid=0)                                      # player-side row missing
    s.gi(2, is_combat=0).cx(2, valid=0)                   # out of combat
    t = derived.turn_budget(s.x, s.cols)
    g, e = derived.budget_features(s.x, s.cols)
    for b in (1, 2):
        assert all(torch.count_nonzero(v[b]) == 0 for v in t.values())
        assert torch.count_nonzero(g[b]) == 0 and torch.count_nonzero(e[b]) == 0
    assert t["lethal"][0, 0].item() == 1.0 and torch.count_nonzero(t["max_dmg"][0, 1:]) == 0


# ---- the slow reference (straight from SPEC §4) and random states ----

def ref_all(x: dict, cols: dict, target_all: int):
    B, C = x["cand"].shape[:2]
    g = lambda buf, b, f, *i: float(x[buf][(b,) + i + (cols[buf][f],)])  # noqa: E731
    use_cx = "combat_x" in x and "combat_x" in cols
    use_hc = "hand_calc" in x and "hand_calc" in cols
    pairs = torch.zeros(B, C, 5)
    bud = {"max_dmg": torch.zeros(B, E), "max_block": torch.zeros(B), "shortfall": torch.zeros(B),
           "ehp": torch.zeros(B, E), "lethal": torch.zeros(B, E)}
    hits_all = torch.zeros(B, H)
    for b in range(B):
        mask = (g("combat_x", b, "valid") == 1) if use_cx else (g("global_i", b, "is_combat") == 1)
        present = [g("hand", b, "card_id", i) != 0 for i in range(H)]
        hits = [max(1.0, g("hand_calc", b, "hits_preview", i) if use_hc else g("hand", b, "hits", i)) if present[i]
                else 0.0 for i in range(H)]
        hits_all[b] = torch.tensor(hits)
        alive = [g("enemies", b, "present", j) != 0 for j in range(E)]
        ehp = [g("enemies", b, "hp", j) + g("enemies", b, "block", j) for j in range(E)]
        dmg = [[float(x["hand_dmg"][b, i, j]) * hits[i] for j in range(E)] for i in range(H)]
        if not mask:
            continue
        for c in range(C):
            if c >= int(x["cand_n"][b]):
                continue
            hs, ts = int(g("cand", b, "hand_slot", c)), int(g("cand", b, "target_slot", c))
            if not (0 <= hs < H and present[hs]):
                continue
            if 0 <= ts < E:
                if alive[ts]:
                    d, eh = dmg[hs][ts], ehp[ts]
                    pairs[b, c] = torch.tensor([sl(d), sl(eh), float(d >= eh and d > 0),
                                                min(max(d / max(eh, 1.0), 0.0), 4.0), 0.0])
            elif g("hand", b, "target", hs) == target_all:
                k = sum(1 for j in range(E) if alive[j] and dmg[hs][j] >= ehp[j] and dmg[hs][j] > 0)
                pairs[b, c, 4] = sl(k)
        e0 = g("global_i", b, "energy")
        cards = []
        for i in range(H):
            cc = g("hand", b, "cost_current", i)
            if not (present[i] and g("hand", b, "playable", i) == 1 and cc != -2):
                continue
            cards.append((i, e0 if cc == -1 else cc))

        def greedy(v):
            el = [(i, cost) for i, cost in cards if v[i] > 0 and cost <= e0]
            key = lambda ic: (1e9 + v[ic[0]]) if ic[1] == 0 else v[ic[0]] / ic[1]  # noqa: E731
            el = sorted(el, key=lambda ic: -key(ic))                               # stable: ties keep hand order
            tot, cum = 0.0, 0.0
            for i, cost in el:
                cum += cost
                if cum > e0:
                    break
                tot += v[i]
            return tot

        for j in range(E):
            if alive[j]:
                md = greedy([dmg[i][j] for i in range(H)])
                bud["max_dmg"][b, j] = md
                bud["ehp"][b, j] = ehp[j]
                bud["lethal"][b, j] = float(ehp[j] > 0 and md >= ehp[j])
        mb = greedy([float(x["hand_f"][b, i, 0]) for i in range(H)])
        bud["max_block"][b] = mb
        eot = g("combat_x", b, "eot_blockable") if use_cx else 0.0
        bud["shortfall"][b] = g("global_i", b, "incoming_damage") + eot - g("global_i", b, "block") - mb
    return hits_all, pairs, bud


def random_batch(rng: random.Random, B: int, C: int, hand_calc=True, combat_x=True) -> S:
    s = S(B=B, C=C, hand_calc=hand_calc, combat_x=combat_x)
    for b in range(B):
        r = rng.random()
        s.combat(b, energy=rng.randint(0, 5), block=rng.choice([0, 0, 3, 12]), incoming=rng.randint(0, 40),
                 eot=rng.choice([0, 0, 2, 6]))
        if combat_x and r < 0.1:
            s.cx(b, valid=0)
        if r > 0.93:
            s.gi(b, is_combat=0)
            if combat_x:
                s.cx(b, valid=0)
        alive = [rng.random() < 0.6 for _ in range(E)]
        for j in range(E):
            if alive[j]:
                s.enemy(b, j, hp=rng.randint(0, 40), block=rng.choice([0, 0, 2, 7]))
        for i in range(rng.randint(0, H)):
            if rng.random() < 0.1:
                continue                                  # a hole in the hand table
            dmg = [float(rng.choice([0, 0, 3, 5, 6, 8, 12, 18])) if alive[j] else 0.0 for j in range(E)]
            hits = rng.choice([0, 1, 1, 1, 2, 3])
            s.card(b, i, cost=rng.choice([-2, -1, 0, 0, 1, 1, 1, 2, 3]), playable=int(rng.random() < 0.85),
                   target=rng.choice([ANY, ANY, ALL, 0]), hits=hits, preview=hits + rng.choice([0, 0, 1]),
                   dmg=dmg, block=float(rng.choice([0, 0, 5, 8, 11])))
        for c in range(C):
            kind = rng.choice([PLAY, PLAY, PLAY, END_TURN, POTION])
            if kind == PLAY:
                s.cand(b, c, hs=rng.randint(-1, H), ts=rng.randint(-1, E))
            elif kind == POTION:
                s.cand(b, c, kind=POTION, ts=rng.randint(-1, E - 1), potion=0)
            else:
                s.cand(b, c, kind=END_TURN)
        s.x["cand_n"][b] = rng.randint(0, C)
    return s


@pytest.mark.parametrize("hand_calc,combat_x", [(True, True), (False, True), (True, False), (False, False)])
def test_random_states_match_reference(hand_calc, combat_x):
    rng = random.Random(20261115 + 2 * hand_calc + combat_x)
    n = 0
    for _ in range(4):
        s = random_batch(rng, 48, 24, hand_calc, combat_x)
        hits, pairs, bud = ref_all(s.x, s.cols, ALL)
        torch.testing.assert_close(derived.card_hits(s.x, s.cols), hits, rtol=0, atol=0)
        torch.testing.assert_close(pair(s), pairs, rtol=1e-6, atol=1e-6)
        t = derived.turn_budget(s.x, s.cols)
        for k in bud:
            torch.testing.assert_close(t[k], bud[k], rtol=1e-6, atol=1e-5, msg=k)
        g, e = derived.budget_features(s.x, s.cols)
        sf = bud["shortfall"]
        g_ref = torch.stack([torch.sign(bud["max_block"]) * torch.log1p(bud["max_block"].abs()),
                             torch.sign(sf) * torch.log1p(sf.abs()), (sf > 0).float(), bud["lethal"].amax(-1)], -1)
        e_ref = torch.stack([bud["lethal"], (bud["max_dmg"] / bud["ehp"].clamp(min=1)).clamp(0, 4)], -1)
        torch.testing.assert_close(g, g_ref)
        torch.testing.assert_close(e, e_ref)
        n += int((pairs != 0).any(-1).sum()) + int((bud["max_dmg"] != 0).sum())
    assert n > 200          # the random states exercise non-zero rows
    print(f"\n[derived] reference check hand_calc={hand_calc} combat_x={combat_x}: {n} non-zero rows compared")


# ---- shapes, dtype, finiteness, batch independence, determinism, speed ----

def test_shapes_dtype_finite_batch_independent():
    rng = random.Random(7)
    s = random_batch(rng, 4, 16)
    outs4 = [derived.card_hits(s.x, s.cols), pair(s), *derived.budget_features(s.x, s.cols),
             *derived.turn_budget(s.x, s.cols).values()]
    shapes = [(4, H), (4, 16, derived.N_PAIR), (4, derived.N_BUDGET_G), (4, E, derived.N_BUDGET_E)] + \
             [(4, E), (4,), (4,), (4, E), (4, E)]
    for o, shp in zip(outs4, shapes):
        assert o.dtype == torch.float32 and tuple(o.shape) == shp and torch.isfinite(o).all()
    for b in range(4):
        x1 = {k: v[b:b + 1] for k, v in s.x.items()}
        outs1 = [derived.card_hits(x1, s.cols), derived.pair_features(x1, s.cols, ALL),
                 *derived.budget_features(x1, s.cols), *derived.turn_budget(x1, s.cols).values()]
        for o4, o1 in zip(outs4, outs1):
            assert torch.equal(o4[b:b + 1], o1)
    again = [derived.card_hits(s.x, s.cols), pair(s), *derived.budget_features(s.x, s.cols),
             *derived.turn_budget(s.x, s.cols).values()]
    assert all(torch.equal(a, b) for a, b in zip(outs4, again))


def test_no_model_import():
    src = Path(derived.__file__).read_text()
    assert not re.search(r"^\s*(from\s+\.model|from\s+sts2train\.model|import\s+.*\bmodel\b)", src, re.M)


def test_runtime_cpu():
    rng = random.Random(3)
    s = random_batch(rng, 256, 192)

    def run():
        derived.pair_features(s.x, s.cols, ALL)
        derived.budget_features(s.x, s.cols)

    for _ in range(3):
        run()
    ts = []
    for _ in range(10):
        t0 = time.perf_counter()
        run()
        ts.append(time.perf_counter() - t0)
    ms = sorted(ts)[len(ts) // 2] * 1e3
    print(f"\n[derived] B=256 C=192 pair_features + budget_features on CPU: median {ms:.2f} ms "
          f"(threads {torch.get_num_threads()})")
    # SPEC 7.4 asks for < 20 ms (3.4 ms on the Mac); the shared team server under load 16 measured 27 ms, so the hard
    # bound is a guard against a per-sample / per-candidate Python loop (seconds at this size), not a benchmark.
    assert ms < 100.0
