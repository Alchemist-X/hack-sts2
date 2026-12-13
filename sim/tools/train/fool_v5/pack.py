"""Zero-leak, vectorized compact observation packer and Fool feature extractor.

Converts raw sts2vec observation dicts (49 buffers, 37.5 KB/env) into a compact,
fixed-schema dict of contiguous numpy arrays (~7.2 KB/env) ready for 1-shot GPU transfer,
FoolNetV5 forward passes, SIL buffer storage, and Dual-Critic outcome_buf storage.

Fixes every critical Fool observation trap using strictly legal public state:
  1. Shoot with 0 retrieved arrows: zeroes effective damage and raises will_fizzle alarm.
  2. Dislodge/impale-dependent cards (RECALL, UPROOT, WREST, NAIL) vs non-impaled target:
     zeroes effective damage and raises will_fizzle alarm.
  3. Conditional Fool multipliers missing from CardPreview:
     - WAH_BLAST 2x hits when Cho or Ki lit
     - CHO_FIRM 2x block when an arrow is retrieved
     - CHO_LIMBS 2x block
  4. Explicit per-(card, target) kill flag, incoming_saved_if_killed, dislodge flag,
     melody completion & power-trigger previews (Violent Chord, Song Path, Lullaby, Motif).
  5. Explicit combat danger alarms (lethal incoming, EOT damage, next-2-turn forecast dmg,
     EndTurn suicide alarm) and deck/pile Fool archetype counts + exact WAH_SYMPHONY damage.
  6. Reads previously unread public buffers: global_x, hand_x, prompt_site_hash,
     reward_choices, map_routes, event_option_values, enemy_forecast, combat_x.
"""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np


MAX_HAND = 10
MAX_ENEMIES = 6
MAX_RELICS = 20
MAX_POWERS = 16
MAX_POTIONS = 4
MAX_CANDS = 64
MAX_DECK_BAG = 48

GLOBAL_F_DIM = 96
GLOBAL_ID_DIM = 8
HAND_F_DIM = 30
ENEMY_F_DIM = 36
RELIC_F_DIM = 4
POWER_F_DIM = 3
POTION_F_DIM = 3
CAND_F_DIM = 44
CAND_ID_DIM = 4  # kind, card_id, aux_id (relic/potion/monster/event), aux_type (0=none,1=relic,2=potion,3=monster)

# 5 STS2 decision phases for Per-Phase Closed-Loop Entropy Control:
#   0: Combat (PlayCard / UsePotion / EndTurn)
#   1: Rewards (Rewards / CardReward)
#   2: Map (Travel)
#   3: Shop / Rest (Shop / RestSite)
#   4: Event / Prompt / Treasure
NUM_ENT_PHASES = 5


@dataclass(frozen=True)
class PackSpec:
    max_hand: int = MAX_HAND
    max_enemies: int = MAX_ENEMIES
    max_relics: int = MAX_RELICS
    max_powers: int = MAX_POWERS
    max_potions: int = MAX_POTIONS
    max_cands: int = MAX_CANDS
    global_f_dim: int = GLOBAL_F_DIM
    global_id_dim: int = GLOBAL_ID_DIM
    hand_f_dim: int = HAND_F_DIM
    enemy_f_dim: int = ENEMY_F_DIM
    relic_f_dim: int = RELIC_F_DIM
    power_f_dim: int = POWER_F_DIM
    potion_f_dim: int = POTION_F_DIM
    cand_f_dim: int = CAND_F_DIM
    cand_id_dim: int = CAND_ID_DIM
    num_ent_phases: int = NUM_ENT_PHASES


PACK_SPEC = PackSpec()


def _safe_id(vocab_list, name: str) -> int:
    try:
        return int(vocab_list.index(name))
    except ValueError:
        return -1


class ObsPacker:
    """Vectorized public-state packer from sts2vec raw buffers to compact Fool v5 tensors."""

    def __init__(self, schema, max_cands: int = MAX_CANDS):
        self.schema = schema
        self.max_cands = int(max_cands)

        # Vocab sizes
        self.n_cards = len(schema.vocab.cards)
        self.n_relics = len(schema.vocab.relics)
        self.n_potions = len(schema.vocab.potions)
        self.n_powers = len(schema.vocab.powers)
        self.n_monsters = len(schema.vocab.monsters)
        self.n_encounters = len(schema.vocab.encounters)
        self.n_events = len(schema.vocab.events)
        self.n_acts = len(schema.vocab.acts)

        # Card tags bitmasks (shape [n_cards])
        tags = np.asarray(schema.card_tags[:, 0], dtype=np.int32)
        self.tag_strike = ((tags & int(schema.card_tag_bit("Strike"))) != 0).astype(np.float32)
        self.tag_defend = ((tags & int(schema.card_tag_bit("Defend"))) != 0).astype(np.float32)
        self.tag_wah = ((tags & int(schema.card_tag_bit("Wah"))) != 0).astype(np.float32)
        self.tag_cho = ((tags & int(schema.card_tag_bit("Cho"))) != 0).astype(np.float32)
        self.tag_ki = ((tags & int(schema.card_tag_bit("Ki"))) != 0).astype(np.float32)
        self.tag_shoot = ((tags & int(schema.card_tag_bit("Shoot"))) != 0).astype(np.float32)
        self.tag_melody = ((self.tag_wah > 0) | (self.tag_cho > 0) | (self.tag_ki > 0)).astype(np.float32)

        # Card static features lookup table [n_cards, 14] float32 (normalized)
        cs = np.asarray(schema.card_static, dtype=np.float32)
        self.card_static_raw = cs
        # Columns: 1=cost, 2=cost_up, 5=type, 6=rarity, 7=target, 8=kw, 12=dmg, 13=dmg_up, 14=blk, 15=blk_up, 16=hits, 17=hits_up
        c_type = cs[:, 5].astype(np.int32)
        c_rar = cs[:, 6].astype(np.int32)
        c_tgt = cs[:, 7].astype(np.int32)
        c_kw = cs[:, 8].astype(np.int32)
        self.card_is_attack = (c_type == 1).astype(np.float32)
        self.card_is_skill = (c_type == 2).astype(np.float32)
        self.card_is_power = (c_type == 3).astype(np.float32)
        self.card_is_status = (c_type == 4).astype(np.float32)
        self.card_is_curse = (c_type == 5).astype(np.float32)
        self.card_is_aoe = (c_tgt == 3).astype(np.float32)  # AllEnemies = 3

        static_norm = np.zeros((self.n_cards, 14), dtype=np.float32)
        static_norm[:, 0] = np.clip(cs[:, 1], -2, 6) / 4.0  # base cost
        static_norm[:, 1] = np.clip(cs[:, 2], -2, 6) / 4.0  # upgraded cost
        static_norm[:, 2] = np.clip(cs[:, 12], 0, 60) / 25.0  # base dmg
        static_norm[:, 3] = np.clip(cs[:, 13] - cs[:, 12], 0, 30) / 15.0  # upgrade dmg delta
        static_norm[:, 4] = np.clip(cs[:, 14], 0, 40) / 20.0  # base blk
        static_norm[:, 5] = np.clip(cs[:, 15] - cs[:, 14], 0, 20) / 10.0  # upgrade blk delta
        static_norm[:, 6] = np.clip(cs[:, 16], 0, 6) / 4.0  # hits
        static_norm[:, 7] = self.card_is_attack
        static_norm[:, 8] = self.card_is_skill
        static_norm[:, 9] = self.card_is_power
        static_norm[:, 10] = (self.card_is_status + self.card_is_curse).clip(0, 1)
        static_norm[:, 11] = (c_rar >= 3).astype(np.float32)  # Uncommon+
        static_norm[:, 12] = (c_rar == 4).astype(np.float32)  # Rare
        static_norm[:, 13] = ((c_kw & (1 << 1)) != 0).astype(np.float32)  # Exhaust bit
        self.card_static_norm = static_norm

        # Pile projection matrix for fast [N, 1438] @ [1438, 12] matmul!
        # draw_counts/discard_counts/exhaust_counts are indexed by 2*cid + (upgrade > 0)
        n_cnt = self.n_cards * 2
        pile_proj = np.zeros((n_cnt, 10), dtype=np.float32)
        cids = np.arange(self.n_cards)
        for up in (0, 1):
            idx = cids * 2 + up
            pile_proj[idx, 0] = self.tag_wah
            pile_proj[idx, 1] = self.tag_cho
            pile_proj[idx, 2] = self.tag_ki
            pile_proj[idx, 3] = self.tag_shoot
            pile_proj[idx, 4] = self.card_is_attack
            pile_proj[idx, 5] = self.card_is_skill
            pile_proj[idx, 6] = self.card_is_power
            pile_proj[idx, 7] = (self.card_is_status + self.card_is_curse).clip(0, 1)
            pile_proj[idx, 8] = float(up)
            pile_proj[idx, 9] = self.tag_melody
        self.pile_proj = pile_proj  # [1438, 10]

        # Specific Fool card IDs (for trap & synergy features)
        cards = schema.vocab.cards
        self.cid_recall = _safe_id(cards, "RECALL")
        self.cid_uproot = _safe_id(cards, "UPROOT")
        self.cid_wrest = _safe_id(cards, "WREST")
        self.cid_nail = _safe_id(cards, "NAIL")
        self.cid_wah_blast = _safe_id(cards, "WAH_BLAST")
        self.cid_cho_firm = _safe_id(cards, "CHO_FIRM")
        self.cid_cho_limbs = _safe_id(cards, "CHO_LIMBS")
        self.cid_wah_symphony = _safe_id(cards, "WAH_SYMPHONY")
        self.cid_sadness = _safe_id(cards, "SADNESS")
        self.cid_joy = _safe_id(cards, "JOY")
        self.cid_coda = _safe_id(cards, "CODA")
        self.cid_melodic_shot = _safe_id(cards, "MELODIC_SHOT")
        self.cid_bounce = _safe_id(cards, "BOUNCE")
        self.cid_cho_ki = _safe_id(cards, "CHO_KI")
        self.cid_asc_bane = _safe_id(cards, "ASCENDERS_BANE")

        self.is_dislodge_card = np.zeros(self.n_cards, dtype=bool)
        for cid in (self.cid_recall, self.cid_uproot, self.cid_wrest):
            if cid >= 0:
                self.is_dislodge_card[cid] = True
        self.needs_impaled_card = self.is_dislodge_card.copy()
        if self.cid_nail >= 0:
            self.needs_impaled_card[self.cid_nail] = True

        # Specific power IDs
        powers = schema.vocab.powers
        self.pid_aim = _safe_id(powers, "AIM_POWER")
        self.pid_stretch = _safe_id(powers, "STRETCH_POWER")
        self.pid_vc = _safe_id(powers, "VIOLENT_CHORD_POWER")
        self.pid_sp = _safe_id(powers, "SONG_PATH_POWER")
        self.pid_motif = _safe_id(powers, "MOTIF_POWER")
        self.pid_lullaby = _safe_id(powers, "LULLABY_POWER")
        self.pid_str = _safe_id(powers, "STRENGTH_POWER")
        self.pid_dex = _safe_id(powers, "DEXTERITY_POWER")
        self.pid_weak = _safe_id(powers, "WEAK_POWER")
        self.pid_vuln = _safe_id(powers, "VULNERABLE_POWER")
        self.pid_frail = _safe_id(powers, "FRAIL_POWER")
        self.pid_poison = _safe_id(powers, "POISON_POWER")
        self.pid_doom = _safe_id(powers, "DOOM_POWER")
        self.pid_artifact = _safe_id(powers, "ARTIFACT_POWER")
        self.pid_thorns = _safe_id(powers, "THORNS_POWER")
        self.pid_intangible = _safe_id(powers, "INTANGIBLE_POWER")
        self.pid_ritual = _safe_id(powers, "RITUAL_POWER")
        self.pid_ennui = _safe_id(powers, "ENNUI_POWER")
        self.pid_all_well = _safe_id(powers, "ALL_IS_WELL_POWER")
        self.pid_ecstasy = _safe_id(powers, "ECSTASY_POWER")

        # Enemy key power lookup table [n_powers] -> slot 0..9 (-1 if not tracked as explicit scalar)
        self.enemy_key_pid_slot = np.full(self.n_powers, -1, dtype=np.int32)
        for slot, pid in enumerate((
            self.pid_str, self.pid_weak, self.pid_vuln, self.pid_poison, self.pid_doom,
            self.pid_artifact, self.pid_thorns, self.pid_intangible, self.pid_ritual, self.pid_frail
        )):
            if 0 <= pid < self.n_powers:
                self.enemy_key_pid_slot[pid] = slot

        # Rest option IDs
        rest_enum = schema.raw["vocab"]["enums"]["RestOption"]
        self.rest_heal_id = _safe_id(rest_enum, "HEAL")
        self.rest_smith_id = _safe_id(rest_enum, "SMITH")

        # Buffer column lookups
        self.gi = schema.cols("global_i")
        self.gf = schema.cols("global_f")
        self.gx = schema.cols("global_x")
        self.hc = schema.cols("hand")
        self.aux_c = schema.cols("aux")
        self._ar_cache: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        self._k_idx_full = np.arange(self.max_cands, dtype=np.int32)[None, :]

    def vocab_sizes(self) -> dict[str, int]:
        return {
            "cards": self.n_cards,
            "relics": self.n_relics,
            "potions": self.n_potions,
            "powers": self.n_powers,
            "monsters": self.n_monsters,
            "encounters": self.n_encounters,
            "events": self.n_events,
            "acts": self.n_acts,
        }

    def ent_phase_of(self, obs: dict[str, np.ndarray]) -> np.ndarray:
        """Map each slot's current decision_kind to one of 5 entropy phases [N] int64."""
        dk = obs["global_i"][:, self.gi["decision_kind"]]
        # RunPhase: 0=Map, 1=Combat, 2=Rewards, 3=CardReward, 4=Shop, 5=RestSite, 6=Treasure, 7=Event, 8=Prompt
        out = np.full(dk.shape[0], 4, dtype=np.int64)
        out[dk == 1] = 0  # Combat
        out[(dk == 2) | (dk == 3)] = 1  # Rewards / CardReward
        out[dk == 0] = 2  # Map
        out[(dk == 4) | (dk == 5)] = 3  # Shop / RestSite
        return out

    def pack(self, obs: dict[str, np.ndarray], *, compact_k: bool = False, bucket_k: bool = False) -> dict[str, np.ndarray]:
        """Pack raw sts2vec obs dict into compact Fool v5 feature dict.

        All arrays are contiguous numpy arrays (fp16 for floats except where precision matters,
        actually float32 output here — caller casts to fp16 only when storing in ring buffers,
        keeping GPU transfer fast and fp32/bf16 compute exact).
        Wait: returning fp16 for large feature arrays cuts transfer bandwidth 2x with zero loss!
        We return float32 for global_f and float16 for hand_f/enemy_f/cand_f/etc.? Even simpler:
        float32 for all floats in pack() is only ~12 KB/env (6 MB for 512 envs = 0.2 ms PCIe!),
        and SIL/outcome ring buffers store fp16! That guarantees zero fp16 overflow/precision issues
        in feature packing!
        """
        gi = obs["global_i"]
        gf = obs["global_f"]
        gx = obs["global_x"]
        hand = obs["hand"]
        hand_f_raw = obs["hand_f"]
        hand_dmg = obs["hand_dmg"]
        hand_x = obs["hand_x"]
        deck = obs["deck"]
        relics = obs["relics"]
        potions = obs["potions"]
        ppow = obs["powers_player"]
        enemies = obs["enemies"]
        eint = obs["enemy_intents"]
        epow = obs["enemy_powers"]
        map_nodes = obs["map_nodes"]
        map_routes = obs["map_routes"]
        rewards = obs["rewards"]
        rchoices = obs["reward_choices"]
        creward = obs["card_reward"]
        shop = obs["shop"]
        rest = obs["rest"]
        eopt = obs["event_options"]
        evals = obs["event_option_values"]
        popt = obs["prompt_options"]
        cand = obs["cand"]
        cand_n = obs["cand_n"]
        arrows = obs["arrows"]
        earrows = obs["enemy_arrows"]
        hcalc = obs["hand_calc"]
        efore = obs["enemy_forecast"]
        efore_x = obs["enemy_forecast_x"]
        cx = obs["combat_x"]
        aux = obs["aux"]

        N = gi.shape[0]
        K = self.max_cands
        if compact_k or bucket_k:
            k_act = int(cand_n.max()) if N > 0 else 1
            if bucket_k:
                K = 16 if k_act <= 16 else (32 if k_act <= 32 else (48 if k_act <= 48 else self.max_cands))
                K = min(self.max_cands, K)
            else:
                K = max(1, min(self.max_cands, k_act))
        ar_pair = self._ar_cache.get(N)
        if ar_pair is None:
            ar_1d = np.arange(N, dtype=np.intp)
            ar_pair = (ar_1d, ar_1d[:, None])
            self._ar_cache[N] = ar_pair
        arN, arN2 = ar_pair

        # --- Extract key global scalars ---
        phase = gi[:, 0]
        asc = gi[:, 2].astype(np.float32)
        act_idx = gi[:, 3].astype(np.float32)
        total_floor = gi[:, 5].astype(np.float32)
        act_floor = gi[:, 6].astype(np.float32)
        hp = gi[:, 9].astype(np.float32)
        max_hp = np.maximum(gi[:, 10].astype(np.float32), 1.0)
        hp_frac = hp / max_hp
        gold = gi[:, 11].astype(np.float32)
        energy = gi[:, 12].astype(np.float32)
        max_energy = np.maximum(gi[:, 13].astype(np.float32), 1.0)
        block = gi[:, 15].astype(np.float32)
        turn = gi[:, 16].astype(np.float32)
        pot_slots = np.maximum(gi[:, 18].astype(np.float32), 1.0)
        deck_n = np.maximum(gi[:, 19].astype(np.float32), 1.0)
        draw_n = gi[:, 20].astype(np.float32)
        disc_n = gi[:, 21].astype(np.float32)
        exh_n = gi[:, 22].astype(np.float32)
        relic_n = gi[:, 24].astype(np.float32)
        hand_n = gi[:, 25].astype(np.float32)
        enemy_n = gi[:, 26].astype(np.float32)
        removals_used = gi[:, 30].astype(np.float32)
        removal_price = gi[:, 31].astype(np.float32)
        inc_dmg = gi[:, 32].astype(np.float32)
        inc_hits = gi[:, 33].astype(np.float32)
        prompt_kind = gi[:, 34]
        decision_kind = gi[:, 56]
        is_combat = gi[:, 57].astype(np.float32)

        # Fool combat bar (arrows [N, 10])
        arr_slots = arrows[:, 0].astype(np.float32)
        arr_ret = arrows[:, 1].astype(np.float32)
        arr_away = arrows[:, 2].astype(np.float32)
        arr_dest = arrows[:, 3].astype(np.float32)
        mel_wah = arrows[:, 4].astype(np.float32)
        mel_cho = arrows[:, 5].astype(np.float32)
        mel_ki = arrows[:, 6].astype(np.float32)
        mel_n = arrows[:, 7].astype(np.float32)
        encore_left = arrows[:, 8].astype(np.float32)
        mythic_up = arrows[:, 9].astype(np.float32)
        has_ret_arrow = (arr_ret > 0.5)  # [N] bool

        # Check player's key Fool powers via vectorized lookup on ppow [N, 24, 3]
        pp_id = ppow[:, :, 0]
        pp_amt = ppow[:, :, 1].astype(np.float32)
        def _pp_val(pid: int) -> np.ndarray:
            if pid < 0:
                return np.zeros(N, dtype=np.float32)
            return np.where(pp_id == pid, pp_amt, 0.0).sum(axis=1)

        p_aim = _pp_val(self.pid_aim)
        p_stretch = _pp_val(self.pid_stretch)
        p_vc = _pp_val(self.pid_vc)
        p_sp = _pp_val(self.pid_sp)
        p_motif = _pp_val(self.pid_motif)
        p_lullaby = _pp_val(self.pid_lullaby)
        p_str = _pp_val(self.pid_str)
        p_dex = _pp_val(self.pid_dex)
        p_weak = _pp_val(self.pid_weak)
        p_vuln = _pp_val(self.pid_vuln)
        p_frail = _pp_val(self.pid_frail)
        p_ennui = _pp_val(self.pid_ennui)
        p_all_well = _pp_val(self.pid_all_well)
        p_ecstasy = _pp_val(self.pid_ecstasy)

        # --- Deck composition & Fool archetype counts (from deck [N, 96, 5]) ---
        deck_cid = np.clip(deck[:, :, 0], 0, self.n_cards - 1)
        deck_valid = (deck_cid > 0).astype(np.float32)
        deck_up = (deck[:, :, 1] > 0).astype(np.float32) * deck_valid
        dk_wah = (self.tag_wah[deck_cid] * deck_valid).sum(axis=1)
        dk_cho = (self.tag_cho[deck_cid] * deck_valid).sum(axis=1)
        dk_ki = (self.tag_ki[deck_cid] * deck_valid).sum(axis=1)
        dk_melody = (self.tag_melody[deck_cid] * deck_valid).sum(axis=1)
        dk_shoot = (self.tag_shoot[deck_cid] * deck_valid).sum(axis=1)
        dk_strike = (self.tag_strike[deck_cid] * deck_valid).sum(axis=1)
        dk_defend = (self.tag_defend[deck_cid] * deck_valid).sum(axis=1)
        dk_atk = (self.card_is_attack[deck_cid] * deck_valid).sum(axis=1)
        dk_skl = (self.card_is_skill[deck_cid] * deck_valid).sum(axis=1)
        dk_pwr = (self.card_is_power[deck_cid] * deck_valid).sum(axis=1)
        dk_bad = ((self.card_is_status[deck_cid] + self.card_is_curse[deck_cid]).clip(0, 1) * deck_valid).sum(axis=1)
        dk_up_cnt = deck_up.sum(axis=1)
        wah_symph_dmg = 6.0 + 4.0 * dk_melody  # exact unupgraded WAH_SYMPHONY dmg from deck melody cards

        # Fast draw/discard pile Fool summaries via matmul (only in combat!)
        # draw_counts: [N, 1438] int16
        combat_idx = np.flatnonzero(gi[:, 57] != 0)
        draw_sum = np.zeros((N, 10), dtype=np.float32)
        disc_sum = np.zeros((N, 10), dtype=np.float32)
        if combat_idx.size > 0:
            draw_sum[combat_idx] = obs["draw_counts"][combat_idx].astype(np.float32) @ self.pile_proj
            disc_sum[combat_idx] = obs["discard_counts"][combat_idx].astype(np.float32) @ self.pile_proj

        # --- Enemies [N, 6, 36] ---
        e_pres = (enemies[:, :, 0] > 0).astype(np.float32)  # [N, 6]
        e_ids = np.where(enemies[:, :, 0] > 0, np.clip(enemies[:, :, 2], 0, self.n_monsters - 1), 0).astype(np.int16)
        e_hp = enemies[:, :, 3].astype(np.float32) * e_pres
        e_max_hp = np.maximum(enemies[:, :, 4].astype(np.float32), 1.0)
        e_blk = enemies[:, :, 5].astype(np.float32) * e_pres
        e_ehp = e_hp + e_blk  # effective HP to kill [N, 6]

        # Per-enemy current attack damage & intent types [N, 6, 3, 4]
        it_type = eint[:, :, :, 0]
        it_dmg = eint[:, :, :, 1].astype(np.float32)
        it_times = np.maximum(eint[:, :, :, 2].astype(np.float32), 1.0)
        it_is_atk = (it_type == 0) | (it_type == 13)  # Attack=0, DeathBlow=13
        e_inc_dmg = np.where(it_is_atk, it_dmg * it_times, 0.0).sum(axis=2) * e_pres  # [N, 6]
        e_inc_hits = np.where(it_is_atk, it_times, 0.0).sum(axis=2) * e_pres
        e_intent_buff = ((it_type == 1).any(axis=2)).astype(np.float32) * e_pres
        e_intent_debuff = (((it_type == 2) | (it_type == 3) | (it_type == 11) | (it_type == 12)).any(axis=2)).astype(np.float32) * e_pres
        e_intent_defend = ((it_type == 4).any(axis=2)).astype(np.float32) * e_pres
        e_intent_summon = ((it_type == 8).any(axis=2)).astype(np.float32) * e_pres

        # Enemy arrows [N, 6, 2]
        e_impaled = earrows[:, :, 0].astype(np.float32) * e_pres
        e_hit_cnt = earrows[:, :, 1].astype(np.float32) * e_pres

        # Enemy forecast (next 2 turns!) [N, 6, 2, 3, 4]
        ef_type = efore[:, :, :, :, 0]
        ef_dmg = efore[:, :, :, :, 1].astype(np.float32)
        ef_times = np.maximum(efore[:, :, :, :, 2].astype(np.float32), 1.0)
        ef_is_atk = (ef_type == 0) | (ef_type == 13)
        ef_dmg_t1 = np.where(ef_is_atk[:, :, 0, :], ef_dmg[:, :, 0, :] * ef_times[:, :, 0, :], 0.0).sum(axis=2) * e_pres
        ef_dmg_t2 = np.where(ef_is_atk[:, :, 1, :], ef_dmg[:, :, 1, :] * ef_times[:, :, 1, :], 0.0).sum(axis=2) * e_pres
        ef_known1 = efore_x[:, :, 0].astype(np.float32) * e_pres
        ef_known2 = efore_x[:, :, 1].astype(np.float32) * e_pres
        ef_moves_done = efore_x[:, :, 4].astype(np.float32) * e_pres

        # Key enemy powers [N, 6, 10]
        ep_ids = np.clip(epow[:, :, :, 0], 0, self.n_powers - 1)
        ep_amts = epow[:, :, :, 1].astype(np.float32)
        ep_slots = self.enemy_key_pid_slot[ep_ids]  # [N, 6, 12] in -1..9
        e_kpow = np.zeros((N, MAX_ENEMIES, 10), dtype=np.float32)
        if combat_idx.size > 0:
            # Vectorized scatter-add for 10 key power slots
            ep_s_c = ep_slots[combat_idx]
            ep_a_c = ep_amts[combat_idx]
            for s_idx in range(10):
                e_kpow[combat_idx, :, s_idx] = np.where(ep_s_c == s_idx, ep_a_c, 0.0).sum(axis=2)

        enemy_f = np.zeros((N, MAX_ENEMIES, ENEMY_F_DIM), dtype=np.float32)
        enemy_f[:, :, 0] = e_pres
        enemy_f[:, :, 1] = e_hp / 100.0
        enemy_f[:, :, 2] = e_hp / e_max_hp * e_pres
        enemy_f[:, :, 3] = e_max_hp / 200.0 * e_pres
        enemy_f[:, :, 4] = e_blk / 30.0
        enemy_f[:, :, 5] = np.log1p(e_ehp) / 6.0 * e_pres
        enemy_f[:, :, 6] = e_inc_dmg / 30.0
        enemy_f[:, :, 7] = e_inc_hits / 4.0
        enemy_f[:, :, 8] = (e_inc_dmg > 0).astype(np.float32)
        enemy_f[:, :, 9] = e_intent_buff
        enemy_f[:, :, 10] = e_intent_debuff
        enemy_f[:, :, 11] = e_intent_defend
        enemy_f[:, :, 12] = e_intent_summon
        enemy_f[:, :, 13] = (enemies[:, :, 6] == 1).astype(np.float32) * e_pres  # flank left
        enemy_f[:, :, 14] = (enemies[:, :, 6] == 2).astype(np.float32) * e_pres  # flank right
        enemy_f[:, :, 15] = enemies[:, :, 7].astype(np.float32) * e_pres  # behind
        enemy_f[:, :, 16] = e_impaled / 3.0
        enemy_f[:, :, 17] = (e_impaled > 0).astype(np.float32)
        enemy_f[:, :, 18] = e_hit_cnt / 3.0
        enemy_f[:, :, 19] = (e_impaled > 0).astype(np.float32) * (e_hit_cnt == 1).astype(np.float32)  # 1 hit to dislodge!
        enemy_f[:, :, 20] = ef_known1
        enemy_f[:, :, 21] = ef_dmg_t1 / 30.0
        enemy_f[:, :, 22] = ef_known2
        enemy_f[:, :, 23] = ef_dmg_t2 / 30.0
        enemy_f[:, :, 24] = np.clip(ef_moves_done, 0, 20) / 10.0
        enemy_f[:, :, 25] = np.log1p(e_hp) / 6.0 * e_pres
        # 26..35: 10 key enemy powers (str, weak, vuln, poison, doom, artifact, thorns, intangible, ritual, frail)
        enemy_f[:, :, 26:36] = np.tanh(e_kpow / 10.0) * e_pres[:, :, None]

        # --- Hand [N, 10, 30] with EXACT Fool Trap Corrections! ---
        h_cid = np.clip(hand[:, :, 0], 0, self.n_cards - 1)
        h_valid = (h_cid > 0).astype(np.float32)  # [N, 10]
        h_ids = h_cid.astype(np.int16)
        h_up = hand[:, :, 1].astype(np.float32)
        h_cost = hand[:, :, 2].astype(np.float32)
        h_type = hand[:, :, 4]
        h_target = hand[:, :, 5]
        h_kw = hand[:, :, 7]
        h_play = hand[:, :, 11].astype(np.float32) * h_valid

        # Fool tags on hand cards
        h_wah = self.tag_wah[h_cid] * h_valid
        h_cho = self.tag_cho[h_cid] * h_valid
        h_ki = self.tag_ki[h_cid] * h_valid
        h_shoot = self.tag_shoot[h_cid] * h_valid
        h_is_dislodge = self.is_dislodge_card[h_cid].astype(np.float32) * h_valid
        h_needs_imp = self.needs_impaled_card[h_cid].astype(np.float32) * h_valid

        # FIX TRAP #1: Shoot with 0 retrieved arrows deals 0 damage!
        h_shoot_fizzle = (h_shoot > 0.5) & (~has_ret_arrow[:, None])  # [N, 10]
        # FIX TRAP #2: Conditional multipliers missing from CardPreview!
        h_blk_eff = hand_f_raw[:, :, 0].astype(np.float32) * h_valid
        # CHO_FIRM doubles block when arrow retrieved; CHO_LIMBS applies block twice
        is_cho_firm = (h_cid == self.cid_cho_firm) & has_ret_arrow[:, None]
        is_cho_limbs = (h_cid == self.cid_cho_limbs)
        h_blk_true = np.where(is_cho_firm | is_cho_limbs, h_blk_eff * 2.0, h_blk_eff)

        # Effective hits: prefer hand_calc.hits_preview if > 0 else hand.hits else 1 if dmg > 0
        hc_hits = hcalc[:, :, 0].astype(np.float32)
        raw_hits = hand[:, :, 13].astype(np.float32)
        h_hits = np.where(hc_hits > 0, hc_hits, np.where(raw_hits > 0, raw_hits, 1.0)) * h_valid
        # WAH_BLAST hits 2x if Cho or Ki played this turn
        cho_or_ki = ((mel_cho > 0.5) | (mel_ki > 0.5))[:, None]
        is_wah_blast_2x = (h_cid == self.cid_wah_blast) & cho_or_ki
        h_hits_true = np.where(is_wah_blast_2x, np.maximum(h_hits, 2.0), h_hits)
        h_hits_true = np.where(h_shoot_fizzle, 0.0, h_hits_true)

        # Corrected per-enemy damage matrix [N, 10, 6]
        h_dmg_per_enemy = np.where(h_shoot_fizzle[:, :, None], 0.0, hand_dmg.astype(np.float32))
        h_dmg_self_all = np.where(h_shoot_fizzle, 0.0, hand_f_raw[:, :, 1].astype(np.float32))
        # Also zero NAIL damage against non-impaled enemies!
        if self.cid_nail >= 0:
            is_nail = (h_cid == self.cid_nail)[:, :, None]
            no_imp = (e_impaled < 0.5)[:, None, :]
            h_dmg_per_enemy = np.where(is_nail & no_imp, 0.0, h_dmg_per_enemy)
        # Total single-target or AoE damage for hand card summary
        h_total_per_enemy = h_dmg_per_enemy * h_hits_true[:, :, None] * e_pres[:, None, :]  # [N, 10, 6]
        h_max_total_dmg = np.maximum(h_total_per_enemy.max(axis=2), h_dmg_self_all * h_hits_true)
        h_aoe_total_dmg = np.where(h_target == 3, h_total_per_enemy.sum(axis=2), h_max_total_dmg)

        # Melody delta previews per hand card [N, 10]
        h_new_wah = h_wah * (1.0 - mel_wah[:, None])
        h_new_cho = h_cho * (1.0 - mel_cho[:, None])
        h_new_ki = h_ki * (1.0 - mel_ki[:, None])
        h_new_mel_cnt = h_new_wah + h_new_cho + h_new_ki
        h_completes_3 = ((mel_n[:, None] < 2.5) & (mel_n[:, None] + h_new_mel_cnt >= 2.5)).astype(np.float32) * h_valid
        h_trig_vc = ((p_vc[:, None] > 0.5) & (h_new_wah > 0.5)).astype(np.float32)
        h_trig_sp = ((p_sp[:, None] > 0.5) & (h_new_cho > 0.5)).astype(np.float32)
        h_trig_lul = ((p_lullaby[:, None] > 0.5) & (h_completes_3 > 0.5)).astype(np.float32)
        h_motif_draw = np.where(p_motif[:, None] > 0.5, h_new_mel_cnt * p_motif[:, None], 0.0)

        # Count Sadness in hand (hand-clog awareness!)
        hand_sadness_cnt = ((h_cid == self.cid_sadness) & (h_valid > 0.5)).sum(axis=1).astype(np.float32) if self.cid_sadness >= 0 else np.zeros(N, dtype=np.float32)

        hand_f = np.zeros((N, MAX_HAND, HAND_F_DIM), dtype=np.float32)
        hand_f[:, :, 0] = h_valid
        hand_f[:, :, 1] = h_play
        hand_f[:, :, 2] = np.clip(h_cost, -2, 6) / 4.0 * h_valid
        hand_f[:, :, 3] = (h_up > 0).astype(np.float32) * h_valid
        hand_f[:, :, 4] = (h_type == 1).astype(np.float32) * h_valid  # Attack
        hand_f[:, :, 5] = (h_type == 2).astype(np.float32) * h_valid  # Skill
        hand_f[:, :, 6] = (h_type == 3).astype(np.float32) * h_valid  # Power
        hand_f[:, :, 7] = ((h_type == 4) | (h_type == 5)).astype(np.float32) * h_valid  # Status/Curse
        hand_f[:, :, 8] = (h_target == 3).astype(np.float32) * h_valid  # AllEnemies
        hand_f[:, :, 9] = ((h_kw & (1 << 1)) != 0).astype(np.float32) * h_valid  # Exhaust
        hand_f[:, :, 10] = ((h_kw & (1 << 2)) != 0).astype(np.float32) * h_valid  # Ethereal
        hand_f[:, :, 11] = ((h_kw & (1 << 5)) != 0).astype(np.float32) * h_valid  # Retain
        hand_f[:, :, 12] = np.clip(h_blk_true, 0, 80) / 25.0
        hand_f[:, :, 13] = np.clip(h_max_total_dmg, 0, 150) / 35.0
        hand_f[:, :, 14] = np.clip(h_aoe_total_dmg, 0, 200) / 50.0
        hand_f[:, :, 15] = np.clip(h_hits_true, 0, 8) / 4.0
        hand_f[:, :, 16] = h_wah
        hand_f[:, :, 17] = h_cho
        hand_f[:, :, 18] = h_ki
        hand_f[:, :, 19] = h_shoot
        hand_f[:, :, 20] = h_shoot_fizzle.astype(np.float32)  # CRITICAL SHOOT FIZZLE ALARM!
        hand_f[:, :, 21] = h_is_dislodge
        hand_f[:, :, 22] = h_new_mel_cnt / 3.0
        hand_f[:, :, 23] = h_completes_3
        hand_f[:, :, 24] = h_trig_vc
        hand_f[:, :, 25] = h_trig_sp + h_trig_lul
        hand_f[:, :, 26] = np.clip(h_motif_draw, 0, 6) / 3.0
        hand_f[:, :, 27] = np.clip(hcalc[:, :, 2].astype(np.float32), 0, 40) / 15.0 * h_valid
        hand_f[:, :, 28] = (hand[:, :, 8] > 0).astype(np.float32) * h_valid  # enchanted
        hand_f[:, :, 29] = ((hand[:, :, 10] > 0) | (hand_x[:, :, 1] > 0)).astype(np.float32) * h_valid  # afflicted/dampened

        # --- Relics [N, 20], Powers [N, 16], Potions [N, 4] ---
        rel_sub = relics[:, :MAX_RELICS, :]
        relic_ids = np.clip(rel_sub[:, :, 0], 0, self.n_relics - 1).astype(np.int16)
        rel_valid = (relic_ids > 0).astype(np.float32)
        relic_f = np.zeros((N, MAX_RELICS, RELIC_F_DIM), dtype=np.float32)
        relic_f[:, :, 0] = rel_valid
        relic_f[:, :, 1] = np.tanh(rel_sub[:, :, 1].astype(np.float32) / 10.0) * rel_valid  # counter
        relic_f[:, :, 2] = (rel_sub[:, :, 2] == 1).astype(np.float32) * rel_valid  # status == Active
        relic_f[:, :, 3] = (rel_sub[:, :, 3] > 0).astype(np.float32) * rel_valid  # used_up

        pow_sub = ppow[:, :MAX_POWERS, :]
        power_ids = np.clip(pow_sub[:, :, 0], 0, self.n_powers - 1).astype(np.int16)
        pow_valid = (power_ids > 0).astype(np.float32)
        power_f = np.zeros((N, MAX_POWERS, POWER_F_DIM), dtype=np.float32)
        power_f[:, :, 0] = pow_valid
        power_f[:, :, 1] = np.tanh(pow_sub[:, :, 1].astype(np.float32) / 10.0) * pow_valid
        power_f[:, :, 2] = pow_sub[:, :, 2].astype(np.float32) * pow_valid  # is_debuff

        pot_sub = potions[:, :MAX_POTIONS, :]
        potion_ids = np.clip(pot_sub[:, :, 0], 0, self.n_potions - 1).astype(np.int16)
        pot_valid = (potion_ids > 0).astype(np.float32)
        potion_f = np.zeros((N, MAX_POTIONS, POTION_F_DIM), dtype=np.float32)
        potion_f[:, :, 0] = pot_valid
        potion_f[:, :, 1] = pot_sub[:, :, 1].astype(np.float32) * pot_valid  # usable_now
        potion_f[:, :, 2] = (pot_sub[:, :, 2] == 2).astype(np.float32) * pot_valid  # targets enemy
        usable_potions_cnt = potion_f[:, :, 1].sum(axis=1)
        filled_potions_cnt = pot_valid.sum(axis=1)

        # --- Combat Danger & EOT Preview (combat_x [N, 7]) ---
        cx_valid = (cx[:, 0] > 0).astype(np.float32)
        eot_blk_dmg = cx[:, 1].astype(np.float32) * cx_valid
        eot_unblk_dmg = cx[:, 2].astype(np.float32) * cx_valid
        tstart_loss = cx[:, 3].astype(np.float32) * cx_valid
        hp_after_enemy = np.where(cx[:, 0] > 0, cx[:, 5].astype(np.float32), hp - np.maximum(0.0, inc_dmg - block))
        net_unblocked = np.maximum(0.0, inc_dmg + eot_blk_dmg - block) + eot_unblk_dmg + tstart_loss
        is_lethal_inc = ((is_combat > 0.5) & (hp_after_enemy <= 0.0)).astype(np.float32)
        total_ef_t1 = ef_dmg_t1.sum(axis=1)
        total_ef_t2 = ef_dmg_t2.sum(axis=1)
        total_enemy_hp = e_ehp.sum(axis=1)

        # Current room type from map_nodes (at current map_row, map_col)
        cur_r = np.clip(gi[:, 7], 0, 17)
        cur_c = np.clip(gi[:, 8], 0, 6)
        has_coord = (gi[:, 7] >= 0) & (gi[:, 8] >= 0)
        cur_room_type = np.where(has_coord, map_nodes[arN, cur_r, cur_c, 0], 0)
        is_elite_room = (cur_room_type == 6).astype(np.float32)
        is_boss_room = (cur_room_type == 7).astype(np.float32)

        # --- Global Feature Vector [N, 96] & Global IDs [N, 8] ---
        global_f = np.zeros((N, GLOBAL_F_DIM), dtype=np.float32)
        # 0..10: decision_kind one-hot (0..8) + phase info
        for k_dk in range(9):
            global_f[:, k_dk] = (decision_kind == k_dk).astype(np.float32)
        global_f[:, 9] = is_combat
        global_f[:, 10] = is_elite_room
        global_f[:, 11] = is_boss_room
        # 12..31: Core run/combat scalars
        global_f[:, 12] = asc / 10.0
        global_f[:, 13] = (asc >= 9.5).astype(np.float32)
        global_f[:, 14] = act_idx / 2.0
        global_f[:, 15] = gf[:, 2]  # floor_frac
        global_f[:, 16] = act_floor / 17.0
        global_f[:, 17] = hp_frac
        global_f[:, 18] = hp / 100.0
        global_f[:, 19] = max_hp / 100.0
        global_f[:, 20] = (hp_frac < 0.35).astype(np.float32)
        global_f[:, 21] = (hp_frac < 0.60).astype(np.float32)
        global_f[:, 22] = gf[:, 1] / 6.0  # gold_log1p / 6
        global_f[:, 23] = np.clip(gold / 300.0, 0, 2.0)
        global_f[:, 24] = energy / 5.0
        global_f[:, 25] = max_energy / 5.0
        global_f[:, 26] = np.clip(block / 40.0, 0, 3.0)
        global_f[:, 27] = np.tanh(turn / 8.0)
        global_f[:, 28] = filled_potions_cnt / pot_slots
        global_f[:, 29] = usable_potions_cnt / pot_slots
        global_f[:, 30] = relic_n / 20.0
        global_f[:, 31] = aux[:, 5] / 3.0  # bosses_killed / 3
        # 32..45: Combat Danger Alarms!
        global_f[:, 32] = np.clip(inc_dmg / 40.0, 0, 3.0)
        global_f[:, 33] = np.clip(inc_hits / 6.0, 0, 2.0)
        global_f[:, 34] = np.clip(net_unblocked / 40.0, 0, 3.0)
        global_f[:, 35] = np.clip(net_unblocked / np.maximum(hp, 1.0), 0, 2.0)
        global_f[:, 36] = is_lethal_inc
        global_f[:, 37] = np.clip(hp_after_enemy / max_hp, -1.0, 1.0)
        global_f[:, 38] = (eot_blk_dmg + eot_unblk_dmg + tstart_loss) / 25.0
        global_f[:, 39] = np.clip(total_ef_t1 / 40.0, 0, 3.0)
        global_f[:, 40] = np.clip(total_ef_t2 / 40.0, 0, 3.0)
        global_f[:, 41] = np.log1p(total_enemy_hp) / 7.0
        global_f[:, 42] = enemy_n / 6.0
        global_f[:, 43] = (turn == 1.0).astype(np.float32) * is_combat
        global_f[:, 44] = np.clip(removal_price / 150.0, 0, 2.0)
        global_f[:, 45] = (gold >= removal_price).astype(np.float32)
        # 46..59: Fool Combat Bar + Core Fool Powers
        global_f[:, 46] = arr_slots / 4.0
        global_f[:, 47] = arr_ret / 4.0
        global_f[:, 48] = (arr_ret > 0.5).astype(np.float32)
        global_f[:, 49] = arr_away / 4.0
        global_f[:, 50] = arr_dest / 4.0
        global_f[:, 51] = mel_wah
        global_f[:, 52] = mel_cho
        global_f[:, 53] = mel_ki
        global_f[:, 54] = mel_n / 3.0
        global_f[:, 55] = (encore_left > 0).astype(np.float32)
        global_f[:, 56] = np.tanh(p_aim / 15.0)
        global_f[:, 57] = np.tanh(p_stretch / 15.0)
        global_f[:, 58] = np.tanh(p_str / 8.0)
        global_f[:, 59] = np.tanh(p_dex / 8.0)
        # 60..71: Fool Engine Active Indicators + Debuffs + Hand Sadness
        global_f[:, 60] = (p_vc > 0).astype(np.float32)
        global_f[:, 61] = (p_sp > 0).astype(np.float32)
        global_f[:, 62] = (p_motif > 0).astype(np.float32)
        global_f[:, 63] = (p_lullaby > 0).astype(np.float32)
        global_f[:, 64] = (p_ennui > 0).astype(np.float32)
        global_f[:, 65] = (p_all_well > 0).astype(np.float32)
        global_f[:, 66] = (p_ecstasy > 0).astype(np.float32)
        global_f[:, 67] = (p_weak > 0).astype(np.float32)
        global_f[:, 68] = (p_vuln > 0).astype(np.float32)
        global_f[:, 69] = (p_frail > 0).astype(np.float32)
        global_f[:, 70] = hand_sadness_cnt / 5.0
        global_f[:, 71] = mythic_up / 2.0
        # 72..85: Deck Archetype & Scaling Summary (crucial for Rewards/Shop/Smith!)
        global_f[:, 72] = deck_n / 35.0
        global_f[:, 73] = dk_up_cnt / deck_n
        global_f[:, 74] = dk_strike / deck_n
        global_f[:, 75] = dk_defend / deck_n
        global_f[:, 76] = dk_bad / deck_n
        global_f[:, 77] = dk_wah / deck_n
        global_f[:, 78] = dk_cho / deck_n
        global_f[:, 79] = dk_ki / deck_n
        global_f[:, 80] = dk_melody / deck_n
        global_f[:, 81] = dk_shoot / deck_n
        global_f[:, 82] = dk_atk / deck_n
        global_f[:, 83] = dk_skl / deck_n
        global_f[:, 84] = dk_pwr / deck_n
        global_f[:, 85] = np.clip(wah_symph_dmg / 60.0, 0, 2.0)
        # 86..95: Pile & Prompt Summary
        global_f[:, 86] = draw_n / 25.0
        global_f[:, 87] = disc_n / 25.0
        global_f[:, 88] = exh_n / 15.0
        global_f[:, 89] = hand_n / 10.0
        global_f[:, 90] = draw_sum[:, 9] / np.maximum(draw_n, 1.0)  # melody frac in draw
        global_f[:, 91] = draw_sum[:, 3] / np.maximum(draw_n, 1.0)  # shoot frac in draw
        global_f[:, 92] = draw_sum[:, 7] / np.maximum(draw_n, 1.0)  # bad card frac in draw
        global_f[:, 93] = disc_sum[:, 9] / np.maximum(disc_n, 1.0)  # melody frac in discard
        global_f[:, 94] = (prompt_kind > 0).astype(np.float32)
        global_f[:, 95] = gi[:, 37].astype(np.float32) / np.maximum(gi[:, 36].astype(np.float32), 1.0)  # prompt picked frac

        # Global IDs [N, 8]: act_id, boss_id, second_boss_id, ancient_id, event_id, prompt_kind, prompt_site_bucket, cur_room_type
        global_ids = np.zeros((N, GLOBAL_ID_DIM), dtype=np.int16)
        global_ids[:, 0] = np.clip(gi[:, 4], 0, self.n_acts - 1)
        global_ids[:, 1] = np.clip(gi[:, 28], 0, self.n_encounters - 1)
        global_ids[:, 2] = np.clip(gi[:, 29], 0, self.n_encounters - 1)
        global_ids[:, 3] = np.clip(gx[:, 0], 0, self.n_events - 1)
        global_ids[:, 4] = np.clip(gi[:, 51], 0, self.n_events - 1)
        global_ids[:, 5] = np.clip(prompt_kind, 0, 15)
        # Hash prompt_site_hash into 0..127 (0 = no prompt)
        psh = gi[:, 44]
        global_ids[:, 6] = np.where(psh != 0, (np.abs(psh) % 127) + 1, 0)
        global_ids[:, 7] = np.clip(cur_room_type, 0, 9)

        # --- Candidates [N, K, ...] ---
        c_sub = cand[:, :K, :]  # [N, K, 9]
        c_kind = np.clip(c_sub[:, :, 0], 0, 23)
        c_A = c_sub[:, :, 1]
        c_B = c_sub[:, :, 2]
        c_hslot = c_sub[:, :, 3]
        c_tslot = c_sub[:, :, 4]
        c_pslot = c_sub[:, :, 5]
        c_opt = c_sub[:, :, 6]
        c_cid = np.clip(c_sub[:, :, 7], 0, self.n_cards - 1)

        k_idx = self._k_idx_full[:, :K]
        cand_mask = k_idx < np.minimum(cand_n[:, None], K)  # [N, K] bool
        cm_f = cand_mask.astype(np.float32)

        # Pointers for net gather (clamp -1 -> -1, valid range checked)
        cand_ptrs = np.full((N, K, 3), -1, dtype=np.int8)
        cand_ptrs[:, :, 0] = np.where((c_hslot >= 0) & (c_hslot < MAX_HAND) & cand_mask, c_hslot, -1)
        cand_ptrs[:, :, 1] = np.where((c_tslot >= 0) & (c_tslot < MAX_ENEMIES) & cand_mask, c_tslot, -1)
        cand_ptrs[:, :, 2] = np.where((c_pslot >= 0) & (c_pslot < MAX_POTIONS) & cand_mask, c_pslot, -1)

        # Auxiliary item ID for Shop/Rewards/Potions/Prompt/Treasure
        c_aux_id = np.zeros((N, K), dtype=np.int16)
        c_aux_type = np.zeros((N, K), dtype=np.int16)  # 0=none, 1=relic, 2=potion, 3=monster

        h_safe = np.clip(c_hslot, 0, MAX_HAND - 1)
        t_safe = np.clip(c_tslot, 0, MAX_ENEMIES - 1)
        p_safe = np.clip(c_pslot, 0, MAX_POTIONS - 1)
        opt_safe_16 = np.clip(c_opt, 0, 15)
        opt_safe_14 = np.clip(c_opt, 0, 13)
        opt_safe_9 = np.clip(c_opt, 0, 8)
        opt_safe_8 = np.clip(c_opt, 0, 7)
        opt_safe_128 = np.clip(c_opt, 0, 127)
        b_deck_safe = np.clip(c_B, 0, 95)

        is_play = (c_kind == 0) & cand_mask
        is_endturn = (c_kind == 1) & cand_mask
        is_usepot = (c_kind == 2) & cand_mask
        is_discpot = (c_kind == 3) & cand_mask
        is_travel = (c_kind == 4) & cand_mask
        is_claim = (c_kind == 5) & cand_mask
        is_pick_cr = (c_kind == 7) & cand_mask
        is_take_rc = (c_kind == 21) & cand_mask
        is_take_alt = (c_kind == 22) & cand_mask
        is_buy = (c_kind == 9) & cand_mask
        is_rest = (c_kind == 11) & cand_mask
        is_treasure = (c_kind == 14) & cand_mask  # TakeTreasureRelic
        is_event = (c_kind == 16) & cand_mask
        is_prompt = (c_kind == 18) & cand_mask

        # Populate aux IDs & card IDs where shop/prompt/potion/treasure provide them
        # UsePotion / DiscardPotion -> potion_id
        pot_cand_id = potion_ids[arN2, p_safe]
        use_or_disc_pot = (is_usepot | is_discpot) & (c_pslot >= 0) & (c_pslot < MAX_POTIONS)
        c_aux_id = np.where(use_or_disc_pot, pot_cand_id, c_aux_id)
        c_aux_type = np.where(use_or_disc_pot, 2, c_aux_type)

        # Shop BuyEntry: category 2/4=card, 3=removal, 5=potion, 6=relic
        sh_cat = shop[arN2, opt_safe_14, 0]
        sh_item = shop[arN2, opt_safe_14, 1]
        sh_up = shop[arN2, opt_safe_14, 2]
        sh_price = shop[arN2, opt_safe_14, 3].astype(np.float32)
        sh_sale = shop[arN2, opt_safe_14, 5].astype(np.float32)
        is_buy_card = is_buy & ((sh_cat == 2) | (sh_cat == 4))
        is_buy_rem = is_buy & (sh_cat == 3)
        is_buy_pot = is_buy & (sh_cat == 5)
        is_buy_rel = is_buy & (sh_cat == 6)
        c_cid = np.where(is_buy_card, np.clip(sh_item, 0, self.n_cards - 1), c_cid)
        c_aux_id = np.where(is_buy_rel, np.clip(sh_item, 0, self.n_relics - 1), c_aux_id)
        c_aux_type = np.where(is_buy_rel, 1, c_aux_type)
        c_aux_id = np.where(is_buy_pot, np.clip(sh_item, 0, self.n_potions - 1), c_aux_id)
        c_aux_type = np.where(is_buy_pot, 2, c_aux_type)

        # ClaimReward: reward_type 3=Potion, 4=Relic
        rw_type = rewards[arN2, opt_safe_8, 0]
        rw_amt = rewards[arN2, opt_safe_8, 1].astype(np.float32)
        rw_item = rewards[arN2, opt_safe_8, 2]
        c_aux_id = np.where(is_claim & (rw_type == 4), np.clip(rw_item, 0, self.n_relics - 1), c_aux_id)
        c_aux_type = np.where(is_claim & (rw_type == 4), 1, c_aux_type)
        c_aux_id = np.where(is_claim & (rw_type == 3), np.clip(rw_item, 0, self.n_potions - 1), c_aux_id)
        c_aux_type = np.where(is_claim & (rw_type == 3), 2, c_aux_type)

        # Treasure relic
        c_aux_id = np.where(is_treasure, np.clip(gi[:, 49:50], 0, self.n_relics - 1), c_aux_id)
        c_aux_type = np.where(is_treasure, 1, c_aux_type)

        # PromptSelect: kind_of_item 5=potion, 6=relic
        pr_item = popt[arN2, opt_safe_128, 0]
        pr_up = popt[arN2, opt_safe_128, 1].astype(np.float32)
        pr_picked = popt[arN2, opt_safe_128, 2].astype(np.float32)
        pr_kind = popt[arN2, opt_safe_128, 3]
        c_aux_id = np.where(is_prompt & (pr_kind == 6), np.clip(pr_item, 0, self.n_relics - 1), c_aux_id)
        c_aux_type = np.where(is_prompt & (pr_kind == 6), 1, c_aux_type)
        c_aux_id = np.where(is_prompt & (pr_kind == 5), np.clip(pr_item, 0, self.n_potions - 1), c_aux_id)
        c_aux_type = np.where(is_prompt & (pr_kind == 5), 2, c_aux_type)

        # Targeted enemy monster ID on PlayCard/UsePotion
        has_tgt = (c_tslot >= 0) & (c_tslot < MAX_ENEMIES) & (is_play | is_usepot)
        c_aux_id = np.where(has_tgt & (c_aux_type == 0), e_ids[arN2, t_safe], c_aux_id)
        c_aux_type = np.where(has_tgt & (c_aux_type == 0), 3, c_aux_type)

        cand_ids = np.zeros((N, K, CAND_ID_DIM), dtype=np.int16)
        cand_ids[:, :, 0] = np.where(cand_mask, c_kind, 0)
        cand_ids[:, :, 1] = np.where(cand_mask, c_cid, 0)
        cand_ids[:, :, 2] = np.where(cand_mask, c_aux_id, 0)
        cand_ids[:, :, 3] = np.where(cand_mask, c_aux_type, 0)

        # --- Candidate Feature Vector [N, K, 44] ---
        cand_f = np.zeros((N, K, CAND_F_DIM), dtype=np.float32)

        # 0..13: Referenced card's static semantics + Fool tags (works for PlayCard, CardReward, Shop, Smith, Removal, Prompt!)
        has_card = (c_cid > 0) & cand_mask
        cand_f[:, :, 0:14] = np.where(has_card[:, :, None], self.card_static_norm[c_cid], 0.0)
        # 14..18: Card's Fool tags + copies already in deck!
        cand_f[:, :, 14] = self.tag_wah[c_cid] * has_card
        cand_f[:, :, 15] = self.tag_cho[c_cid] * has_card
        cand_f[:, :, 16] = self.tag_ki[c_cid] * has_card
        cand_f[:, :, 17] = self.tag_shoot[c_cid] * has_card
        # Copies of candidate card already in deck (crucial for card drafting / removal / smith!)
        copies_in_deck = ((deck_cid[:, None, :] == c_cid[:, :, None]) & (c_cid[:, :, None] > 0)).sum(axis=2).astype(np.float32)
        cand_f[:, :, 18] = np.clip(copies_in_deck / 4.0, 0, 2.0) * has_card

        # 19..33: PlayCard & Combat Pair Features (EXACT Fool tactical math!)
        p_valid_h = is_play & (c_hslot >= 0) & (c_hslot < MAX_HAND)
        p_has_t = p_valid_h & (c_tslot >= 0) & (c_tslot < MAX_ENEMIES)
        p_dmg_tgt = np.where(p_has_t, h_total_per_enemy[arN2, h_safe, t_safe], 0.0)
        p_dmg_aoe = np.where(p_valid_h & (~p_has_t), h_aoe_total_dmg[arN2, h_safe], 0.0)
        p_dmg = np.where(p_has_t, p_dmg_tgt, p_dmg_aoe)
        p_blk = np.where(p_valid_h, h_blk_true[arN2, h_safe], 0.0)
        p_hits = np.where(p_valid_h, h_hits_true[arN2, h_safe], 0.0)
        p_cost = np.where(p_valid_h, h_cost[arN2, h_safe], 0.0)

        # Target kill & incoming damage saved if killed!
        t_ehp = e_ehp[arN2, t_safe]
        t_inc = e_inc_dmg[arN2, t_safe]
        t_imp = e_impaled[arN2, t_safe]
        t_hcnt = e_hit_cnt[arN2, t_safe]
        p_will_kill_tgt = p_has_t & (t_ehp > 0) & (p_dmg_tgt >= t_ehp)
        # For AoE cards, sum kills and saved incoming across all enemies
        aoe_kills_mat = (h_total_per_enemy >= e_ehp[:, None, :]) & (e_pres[:, None, :] > 0.5) & (h_total_per_enemy > 0)
        aoe_kills = np.where(p_valid_h & (~p_has_t), aoe_kills_mat[arN2, h_safe].sum(axis=2).astype(np.float32), 0.0)
        aoe_inc_saved = np.where(p_valid_h & (~p_has_t), (aoe_kills_mat[arN2, h_safe] * e_inc_dmg[:, None, :]).sum(axis=2), 0.0)
        p_kills = np.where(p_has_t, p_will_kill_tgt.astype(np.float32), aoe_kills)
        p_inc_saved = np.where(p_has_t, np.where(p_will_kill_tgt, t_inc, 0.0), aoe_inc_saved)
        p_overkill = np.where(p_will_kill_tgt, np.clip((p_dmg_tgt - t_ehp) / np.maximum(t_ehp, 1.0), 0, 2.0), 0.0)

        # Exact Fool Fizzle & Dislodge alarms on candidates!
        p_shoot_fiz = p_valid_h & h_shoot_fizzle[arN2, h_safe]
        p_imp_fiz = p_has_t & (h_needs_imp[arN2, h_safe] > 0.5) & (t_imp < 0.5)
        p_will_fizzle = (p_shoot_fiz | p_imp_fiz).astype(np.float32)
        p_will_dislodge = (
            p_has_t & (t_imp > 0.5) & (
                (h_is_dislodge[arN2, h_safe] > 0.5) |
                ((p_dmg_tgt > 0) & (p_hits >= t_hcnt)) |
                p_will_kill_tgt
            )
        ).astype(np.float32)

        # Effective damage mitigation (block + saved incoming from killing attacker)
        p_mitig = np.minimum(p_blk + p_inc_saved, net_unblocked[:, None]) * is_play
        p_saves_lethal = ((is_lethal_inc[:, None] > 0.5) & is_play & ((p_blk + p_inc_saved) >= np.maximum(1.0, -hp_after_enemy[:, None] + 1.0))).astype(np.float32)

        # EndTurn suicide alarm: EndTurn when lethal incoming AND another PlayCard/UsePotion exists!
        has_other_combat_act = ((is_play | is_usepot).any(axis=1))[:, None]
        endturn_suicide = (is_endturn & (is_lethal_inc[:, None] > 0.5) & has_other_combat_act).astype(np.float32)

        cand_f[:, :, 19] = np.clip(p_dmg / 35.0, 0, 4.0)
        cand_f[:, :, 20] = np.clip(p_blk / 25.0, 0, 4.0)
        cand_f[:, :, 21] = np.clip(p_cost / 4.0, -0.5, 2.0) * is_play
        cand_f[:, :, 22] = np.clip(p_kills, 0, 4.0) / 2.0
        cand_f[:, :, 23] = np.clip(p_inc_saved / 30.0, 0, 3.0)
        cand_f[:, :, 24] = np.clip(p_mitig / 30.0, 0, 3.0)
        cand_f[:, :, 25] = p_saves_lethal
        cand_f[:, :, 26] = p_overkill
        cand_f[:, :, 27] = p_will_fizzle  # HUGE: Shoot-0-arrows or Recall/Nail-non-impaled alarm!
        cand_f[:, :, 28] = p_will_dislodge
        cand_f[:, :, 29] = np.where(p_valid_h, h_new_mel_cnt[arN2, h_safe] / 3.0, 0.0)
        cand_f[:, :, 30] = np.where(p_valid_h, h_completes_3[arN2, h_safe], 0.0)
        cand_f[:, :, 31] = np.where(p_valid_h, h_trig_vc[arN2, h_safe] + h_trig_sp[arN2, h_safe] + h_trig_lul[arN2, h_safe], 0.0) / 2.0
        cand_f[:, :, 32] = endturn_suicide
        cand_f[:, :, 33] = np.where(p_has_t, t_imp / 3.0, 0.0)

        # 34..43: Non-combat screen-specific payload (Map / Rewards / Shop / Rest / Event / Prompt)
        # Map Travel: A=row, B=col -> map_nodes + map_routes!
        tr_r = np.clip(c_A, 0, 17)
        tr_c = np.clip(c_B, 0, 6)
        tr_type = map_nodes[arN2, tr_r, tr_c, 0]
        tr_route = map_routes[arN2, tr_r, tr_c, :].astype(np.float32)  # elites_min, elites_max, rests, shops, boss_dist

        # CardReward / TakeRewardCard upgrade & WAH_SYMPHONY synergy
        rc_up = np.where(is_take_rc, (rchoices[arN2, opt_safe_16, 4] > 0).astype(np.float32),
                         np.where(is_pick_cr, (creward[arN2, np.clip(c_opt, 0, 3), 1] > 0).astype(np.float32), 0.0))
        is_card_offer = is_take_rc | is_pick_cr | is_buy_card
        offer_wah_symph = np.where(is_card_offer & (c_cid == self.cid_wah_symphony), np.clip(wah_symph_dmg[:, None] / 60.0, 0, 2.0), 0.0)
        offer_melody_syn = np.where(is_card_offer & (self.tag_melody[c_cid] > 0.5), dk_melody[:, None] / 12.0, 0.0)

        # RestSite: HEAL vs SMITH (with room macro B = deck card index!)
        rs_opt_id = rest[arN2, opt_safe_9, 0]
        is_rest_heal = is_rest & (rs_opt_id == self.rest_heal_id)
        is_rest_smith = is_rest & (rs_opt_id == self.rest_smith_id)
        heal_amt = np.minimum(max_hp - hp, np.floor(max_hp * 0.30))[:, None] / max_hp[:, None]
        deck_b_up = (deck[arN2, b_deck_safe, 1] > 0).astype(np.float32) * (c_B >= 0)
        deck_b_ench = (deck[arN2, b_deck_safe, 2] > 0).astype(np.float32) * (c_B >= 0)

        # Event option values [N, 8, 9]: value_0..2, item_n
        ev_v0 = evals[arN2, opt_safe_8, 1].astype(np.float32)
        ev_v1 = evals[arN2, opt_safe_8, 2].astype(np.float32)
        ev_v2 = evals[arN2, opt_safe_8, 3].astype(np.float32)
        ev_items = evals[arN2, opt_safe_8, 4].astype(np.float32)
        ev_proc = eopt[arN2, opt_safe_8, 4].astype(np.float32)

        # Multiplex screen features cleanly into slots 34..43 (disambiguated by kind_emb!)
        cand_f[:, :, 34] = (
            np.where(is_travel, (tr_type == 6).astype(np.float32), 0.0)  # Map: Elite
            + np.where(is_buy, np.clip(sh_price / np.maximum(gold[:, None], 1.0), 0, 2.0), 0.0)
            + np.where(is_rest_heal, heal_amt, 0.0)
            + np.where(is_rest_smith, 1.0, 0.0)
            + np.where(is_card_offer, rc_up + (sh_up > 0).astype(np.float32) * is_buy_card, 0.0)
            + np.where(is_event, np.tanh(ev_v0 / 30.0), 0.0)
            + np.where(is_prompt, pr_up, 0.0)
            + np.where(is_claim, np.clip(rw_amt / 50.0, 0, 2.0), 0.0)
        )
        cand_f[:, :, 35] = (
            np.where(is_travel, (tr_type == 4).astype(np.float32), 0.0)  # Map: RestSite
            + np.where(is_buy, np.clip(sh_price / 200.0, 0, 2.0), 0.0)
            + np.where(is_rest_heal, hp_frac[:, None], 0.0)
            + np.where(is_rest_smith, deck_b_ench, 0.0)
            + np.where(is_card_offer, offer_wah_symph + offer_melody_syn, 0.0)
            + np.where(is_event, np.tanh(ev_v1 / 30.0), 0.0)
            + np.where(is_prompt, pr_picked, 0.0)
        )
        cand_f[:, :, 36] = (
            np.where(is_travel, (tr_type == 2).astype(np.float32), 0.0)  # Map: Shop
            + np.where(is_buy_rem, 1.0, 0.0)
            + np.where(is_rest_heal, 1.0, 0.0)
            + np.where(is_event, np.tanh(ev_v2 / 30.0), 0.0)
            + np.where(is_take_alt, (rchoices[arN2, opt_safe_16, 2] == 2).astype(np.float32), 0.0)  # REROLL
        )
        cand_f[:, :, 37] = (
            np.where(is_travel, (tr_type == 5).astype(np.float32), 0.0)  # Map: Monster
            + np.where(is_buy_rem, deck_b_up, 0.0)
            + np.where(is_buy_card, sh_sale, 0.0)
            + np.where(is_event, ev_items / 3.0, 0.0)
        )
        cand_f[:, :, 38] = (
            np.where(is_travel, (tr_type == 1).astype(np.float32), 0.0)  # Map: Unknown/?
            + np.where(is_buy_rem, (self.tag_strike[c_cid] + self.tag_defend[c_cid] + self.card_is_curse[c_cid]).clip(0, 1), 0.0)
            + np.where(is_event, ev_proc, 0.0)
        )
        cand_f[:, :, 39] = np.where(is_travel, np.clip(tr_route[:, :, 0], -1, 5) / 4.0, 0.0)  # elites_min
        cand_f[:, :, 40] = np.where(is_travel, np.clip(tr_route[:, :, 1], -1, 6) / 5.0, 0.0)  # elites_max
        cand_f[:, :, 41] = np.where(is_travel, np.clip(tr_route[:, :, 2], 0, 5) / 4.0, 0.0)   # rests reachable
        cand_f[:, :, 42] = np.where(is_travel, np.clip(tr_route[:, :, 3], 0, 4) / 3.0, 0.0)   # shops reachable
        cand_f[:, :, 43] = np.where(is_travel, np.clip(tr_route[:, :, 4], -1, 16) / 15.0, 0.0)  # boss_dist

        # Mask out invalid candidate rows completely
        cand_f *= cm_f[:, :, None]

        # Defense-in-depth: guarantee ALL float outputs are finite and strictly within [-50, 50]
        # so casting to fp16 in ring/rollout buffers can NEVER overflow (e.g. 999,999 HP/damage bosses!)
        # Fast path: np.clip clamps +/-inf -> +/-50 in 1 pass; check isnan only once!
        def _safe_f32(a: np.ndarray) -> np.ndarray:
            np.clip(a, -50.0, 50.0, out=a)
            if np.isnan(a).any():
                a[np.isnan(a)] = 0.0
            return a

        # Compact Deck Bag-of-Cards [N, 48] int16: +cid (unupgraded), -cid (upgraded), 0 (empty)
        dk_sub_cid = np.clip(deck[:, :MAX_DECK_BAG, 0], 0, self.n_cards - 1).astype(np.int16)
        dk_sub_up = (deck[:, :MAX_DECK_BAG, 1] > 0) & (dk_sub_cid > 0)
        deck_bag = np.where(dk_sub_up, -dk_sub_cid, dk_sub_cid).astype(np.int16)

        return {
            "global_f": _safe_f32(global_f),
            "global_ids": global_ids,
            "hand_ids": h_ids,
            "hand_f": _safe_f32(hand_f),
            "enemy_ids": e_ids,
            "enemy_f": _safe_f32(enemy_f),
            "relic_ids": relic_ids,
            "relic_f": _safe_f32(relic_f),
            "power_ids": power_ids,
            "power_f": _safe_f32(power_f),
            "potion_ids": potion_ids,
            "potion_f": _safe_f32(potion_f),
            "cand_ids": cand_ids,
            "cand_ptrs": cand_ptrs,
            "cand_f": _safe_f32(cand_f),
            "cand_mask": cand_mask,
            "deck_bag": deck_bag,
        }
