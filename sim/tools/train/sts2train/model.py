"""Entity-encoder actor-critic over the sts2vec observation tables.

Per table: id embeddings (sizes from the schema vocab) + numeric columns (symlog) -> a small MLP per row -> masked
mean pooling. A global head mixes the pooled tables into the state embedding. Each candidate row (kind, A, B and the
pointers hand_slot / target_slot / potion_slot / option_index / card_id) gathers the row embeddings it points at and is
scored against the state embedding; logits over cand_n with masking. Value head on the state embedding.

Size knobs: ``d`` (d_model: width of every row encoder, the trunk and the candidate scorer), ``s`` (state width),
``depth`` / ``heads`` / ``ff_mult`` (trunk). ``depth = 0`` is the original smoke model (the 17 pooled tables are
concatenated into the state MLP; 948,974 parameters at d = 96, s = 256). ``depth > 0`` adds a pre-LayerNorm transformer
trunk over 17 table tokens (the pooled tables, typed) plus one token per hand card, enemy and potion row (typed and
slot-indexed, padding masked): the state is read from the global token and the mean of all live tokens, and the
contextualised hand / enemy / potion rows feed the candidate pointers. ``PRESETS`` names the standard sizes.

Optional parts (``MODEL_FLAGS``, off by default; with all of them off this is exactly the model above):
``aux_heads`` adds a win-probability head and a combat-hp head on the state embedding (``sts2train.heads``;
``forward(x, aux=True)`` also returns their logits). ``deck_counts`` replaces the mean embedding of the deck and of
the combat piles by a count-aware bag (each distinct card weighted log(1 + copies)), adds deck count features (size,
distinct cards, upgraded / enchanted / afflicted cards) and gives the candidate scorer the number of copies of the
candidate's card in the deck.

Runtime switch (not architecture: no parameters, the state_dict and weights hash are unchanged): ``mask_drop_potion``
(wave 20, ``--mask-drop-potion``; ``Policy.set_mask_drop_potion``) treats the legal DiscardPotion rows as illegal
(logit NEG, like the rows past cand_n) unless the belt is full and a potion is on offer (``drop_potion_masked``).
Every logit consumer goes through ``forward``, so rollout sampling, the PPO update's log-probs / ratio / entropy and
every evaluation see the same masked distribution. Off = the forward above, op for op.

Model inputs version 2 (``inputs_v2``, 2026-11-14, train ``--inputs-v2``; off by default and then op for op the model
above): the network also reads `reward_choices` (the offered cards of the rewards screen through the hand's card
encoder, pooled into the card-reward token and gathered by the TakeRewardCard / TakeRewardAlternative candidates),
the schema's static card table (a residual on every card-id embedding: hand, piles, deck, card rewards, prompt cards,
candidates, shop cards, event items), `map_routes` (per map node into the node encoder, so Travel candidates see their
destination's routes; the current node's routes on the map token), the deck row a rest / shop macro row points at
(B), and `event_option_values` (into the event option encoder). Every new path ends in a zero-initialised linear
outlet (the `V2_OUTLETS`), so a version-1 checkpoint transplanted into it (`transplant_state_dict`,
`sts2train transplant-inputs`) computes exactly the old logits and values until training moves those outlets.
docs/model-inputs-v2-2026-11-14.md.

Effect descriptors (``inputs_effects``, 2026-11-14, train ``--inputs-effects``; off by default and then op for op the
model above; composable with ``inputs_v2``): every card, relic, potion and power id embedding becomes
embedding(id) + P_kind(enc(descriptor[id])) (`sts2train.effects`: one shared encoder over the descriptor tables, which
are persistent buffers and so travel in the checkpoint). The residual tables are computed once per forward
(`id_tables`) and every id read goes through `_emb` / `_table` / `_item` (tests/test_effects_model.py fails on a raw
lookup elsewhere): hand, deck, piles, card rewards, reward choices, candidates, prompt items, shop and reward items
(item_emb by kind), relic rows, the treasure relic, event relics and items, potion rows, player and enemy powers. The
P_kind (`EFFECT_OUTLETS`) are bias-free and zero-initialised, so a transplanted checkpoint (`transplant_effects_state_dict`,
`sts2train transplant-effects`) computes exactly the old logits and values. docs/model-effects-2026-11-14.md.

Inputs for the Fool (``inputs_fool``, 2026-11-14, train ``--inputs-fool``; off by default and then op for op the model
above; composable with ``inputs_v2`` and ``inputs_effects``): the network also reads the Fool observation fields
(sim/VEC.md "Fool fields"): the `arrows` row (arrow slots retrieved / away / destroyed, the lit melody symbols, Encore
plays left, Mythic Form upgraded) into the global (player / state) token, `enemy_arrows` (impaled arrows, hit counter)
into each enemy token, `hand_calc` (hooked hit count, the first calculated var and its value) into each hand card, and
the schema's static card tag table (`card_tags`: Strike / Defend / Shiv / Wah / Cho / Ki / Shoot ...) as a residual on
every card-id read, like the static card table. Every path ends in a bias-free zero-initialised outlet (`FOOL_OUTLETS`),
so a transplanted checkpoint (`transplant_fool_state_dict`, `sts2train transplant-fool`) computes exactly the old logits
and values. docs/fool-training-readiness-2026-11-14.md.

Inputs v3 (``inputs_v3``, 2026-11-15, train ``--inputs-v3``; off by default and then op for op the model above;
composable with every other input set): the network also reads the enemy move forecast (`enemy_forecast`: the intents of
each enemy's next two moves at current modifiers; `enemy_forecast_x`: known flags, intent counts, moves done, cycle
length) and the end-of-turn preview (`combat_x`: damage at the end of this turn and the start of the next, HP left after
the enemy turn), plus python-derived kill / turn-budget features (`sts2train.derived`). Forecast + per-enemy budget enter
each enemy token's pre-activation (`v3_enemy`), combat_x + the global budget the global token's (`v3_global`), the
per-candidate kill features the candidate pre-activation (`v3_pair`). All three are bias-free zero-initialised outlets
(`V3_OUTLETS`), so a transplanted checkpoint (`transplant_v3_state_dict`, `sts2train transplant-v3`) computes exactly the
old logits, values and aux heads. docs/model-inputs-v3-2026-11-15.md.
"""

from __future__ import annotations

import copy
import math

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

from . import derived
from .effects import (D_E, EFFECT_KINDS, EffectEncoder, changed_items, extend_encoder, extend_layout, fit,
                      load_tables, same_layout, table_hash, vocab_hash)
from .features import FOOL_BUFFERS, ROW_TRUNCATED, USED_BUFFERS, V2_BUFFERS, V3_BUFFERS, ModelSpec, input_buffers

NEG = -1e9
HASH_BUCKETS = 1021
N_TABLES = 17

# Architecture presets (d_model, state width, trunk depth / heads / FFN multiplier) -> parameter count on the
# 3b73317739c650bd schema (RunActionKind with the two rewards-screen macro kinds, 23 members): smoke 948,974 (the
# 2026-11-02 smoke model), small 1,175,438, mid 2,827,406 (the self-play v2 line's size; 2,904,208 with --deck-counts
# --aux-heads; +11,792 each since the v0.113.0 pinned vocabularies and +32 more for RestOption EVOLVE / RESTORE, e.g. large 15,816,894), mid-deep 4,161,998 (4,238,800), large 15,805,070 (16,106,128); with 21 kinds (fc2eb34c07bc8513 /
# 5dbfa09dd9dcb5ed) smoke / small / large 948,750 / 1,175,150 / 15,804,270. Above LOCAL_PARAM_LIMIT (3M: mid-deep,
# large) cpu / mps training needs --allow-big-local (sts2train.ppo.check_local_size).
PRESETS = {
    "smoke": {"d": 96, "s": 256, "depth": 0, "heads": 4, "ff_mult": 4},
    "small": {"d": 128, "s": 256, "depth": 2, "heads": 4, "ff_mult": 4},
    "mid": {"d": 192, "s": 384, "depth": 3, "heads": 6, "ff_mult": 4},
    "mid-deep": {"d": 192, "s": 384, "depth": 6, "heads": 6, "ff_mult": 4},
    "large": {"d": 384, "s": 768, "depth": 6, "heads": 8, "ff_mult": 4},
}
ARCH_KEYS = ("d", "s", "depth", "heads", "ff_mult")
ARCH_DEFAULTS = PRESETS["smoke"]
# Optional parts of the architecture (bool, off = the model above): `aux_heads` = win-probability and combat-hp heads
# on the state (sts2train.heads); `deck_counts` = count-aware deck / pile pooling (Policy._deck_bag). A checkpoint's
# "arch" lists the ones that are on; `arch_of` defaults the rest to off.
MODEL_FLAGS = ("aux_heads", "deck_counts", "inputs_v2", "inputs_effects", "inputs_fool", "inputs_v3", "inputs_v4", "cand_synergy")
# --mask-drop-potion (wave 20; `Policy.drop_potion_masked`): the RunActionKind of a potion drop row, the RewardType of a
# potion reward and the ShopCategory of a shop potion. Specs written before 2026-11-04 record no ShopCategory names:
# its members are then Vocab.cs ShopCategoryIds behind the vocabulary convention ("" at 0, "?" at 1), checked by size.
DROP_POTION_KIND = "DiscardPotion"
POTION_REWARD = "Potion"
POTION_SHOP_CATEGORY = "potion"
SHOP_CATEGORY_NAMES = ("", "?", "card", "colorless_card", "relic", "potion", "card_removal")
DECK_STATS = 7      # deck_counts: size / distinct / upgraded / enchanted / afflicted counts of the deck (_deck_stats)
# Model inputs version 2: the zero-initialised outlets of the new input paths (the only parameters through which the
# new inputs reach the logits and the value; `transplant_state_dict` leaves them zero).
V2_OUTLETS = ("v2_static", "v2_rc_cand", "v2_rc_pool", "v2_route", "v2_route_cur", "v2_deck_cand", "v2_event",
              "v2_shop_card")
CS_NUM = ("ported", "cost", "cost_upgraded", "star_cost", "star_cost_upgraded", "max_upgrade", "upgrade_known",
          "damage", "damage_upgraded", "block", "block_upgraded", "hits", "hits_upgraded",
          "var_val_0", "var_val_1", "var_val_2", "var_val_3",
          "var_val_upgraded_0", "var_val_upgraded_1", "var_val_upgraded_2", "var_val_upgraded_3")
CS_KW_BITS = 16     # keyword_mask / keyword_mask_upgraded bits of card_static
ROUTE_COLS = ("elites_min", "elites_max", "rests", "shops", "boss_dist")
N_ROUTE = len(ROUTE_COLS) + 1       # symlog of the five columns + "the boss is reachable" (boss_dist >= 0)
EV_NUM = ("value_n", "value_0", "value_1", "value_2", "item_n")
ITEM_KINDS = ("card", "relic", "potion", "enchantment", "affliction")
DECK_ROW = 48 + 8 + 8 + 2   # a deck row: card embedding, enchantment, affliction, symlog upgrade / enchant amount
# Effect descriptors: the id embedding module of each descriptor kind, and the zero-initialised bias-free outlets (the
# only parameters through which the descriptors reach the logits and the value): one residual per kind on its own
# table, and one per item kind on the aliased item_emb (32 wide; a separate table, so a separate outlet).
ID_EMBEDDINGS = {"cards": "card_emb", "relics": "relic_emb", "potions": "potion_emb", "powers": "power_emb"}
ITEM_KINDS_EFF = ("cards", "relics", "potions")
EFFECT_OUTLETS = tuple(f"eff_out_{k}" for k in EFFECT_KINDS) + tuple(f"eff_out_item_{k}" for k in ITEM_KINDS_EFF)
EFFECT_BUFFERS = tuple(f"eff_{t}_{k}" for k in EFFECT_KINDS for t in ("rows", "text"))
REWARD_ITEM_KINDS = {"SpecialCard": "cards", "Relic": "relics", "Potion": "potions"}   # RewardType -> item_id kind
SHOP_ITEM_KINDS = {"card": "cards", "colorless_card": "cards", "relic": "relics", "potion": "potions"}
# Inputs for the Fool: the zero-initialised bias-free outlets (the only parameters through which the Fool fields reach
# the logits and the value): arrows row -> global token pre-activation, enemy_arrows -> enemy encoder pre-activation,
# hand_calc -> hand card encoder pre-activation, card_tags -> residual on the card table.
FOOL_OUTLETS = ("fool_arrows", "fool_enemy", "fool_hand", "fool_tags")
FOOL_ARROW_COLS = ("slots", "retrieved", "away", "destroyed", "melody_wah", "melody_cho", "melody_ki", "melody_n",
                   "encore_plays_left", "mythic_form_upgraded")
FOOL_TAG_BITS = 16  # card_tags tag_mask bits read (the CardTag enum has 10 members; bits above its size are zero)
# Inputs v3: the zero-initialised bias-free outlets: forecast + per-enemy budget -> enemy encoder pre-activation,
# combat_x + global budget -> global encoder pre-activation, per-candidate kill features -> candidate pre-activation.
V4_OUTLETS = ("v4_hand", "v4_pair", "v4_offer_pair", "v4_relic", "v4_power", "v4_global")
V3_OUTLETS = ("v3_enemy", "v3_global", "v3_pair")
V3_FORECAST_COLS = ("type", "damage", "times", "card_count")
V3_FORECAST_X_COLS = ("known_1", "known_2", "intent_n_1", "intent_n_2", "moves_done", "cycle_len")
V3_COMBAT_X_COLS = ("valid", "eot_blockable", "eot_unblockable", "turn_start_hp_loss", "hp_after_eot",
                    "hp_after_enemy_turn", "eot_sources_n")
V3_STEPS = 2        # enemy_forecast steps (the 1st and 2nd move after the shown one)
V3_ENEMY_X = 2 + 3  # known_1, known_2 raw; symlog(moves_done), symlog(cycle_len), cycle_len > 0
V3_COMBAT = 1 + 6 + 1   # valid raw, symlog of columns 1-6, dies
PILE_STATS = 6      # deck_counts: distinct ids and upgraded copies of each combat pile (_piles)
# Embedding tables sized by an enum the model embeds (features.ENUMS) -> their modules in `Policy`. A checkpoint whose
# enum gained members appended at its end ("widened", features.check_spec_compat) keeps its rows in these tables and
# the new members' rows start at zero (`widen_state_dict`). tests/test_resume_compat.py checks that growing an enum
# resizes exactly these tables (a new enum-sized parameter must be listed here, or widening refuses to load).
ENUM_EMBEDDINGS = {
    "RunPhase": ("phase_emb",), "RunActionKind": ("kind_emb", "c_kind"), "IntentType": ("intent_emb",),
    "MapPointType": ("point_emb",), "RewardType": ("reward_type_emb",), "ChoicePromptKind": ("prompt_kind_emb",),
    "CardType": ("ctype_emb",), "TargetType": ("target_emb",), "CardRarity": ("rarity_emb",),
    "RestOption": ("rest_emb",), "CardRewardAlt": ("alt_emb",), "ShopCategory": ("shop_cat_emb",),
    "PileType": ("pile_emb",), "RelicStatus": ("relic_status_emb",), "PromptItemKind": ("pitem_emb",),
}
# (buffer key, table, columns) read together (`Policy._cols`).
COL_GROUPS = (
    ("relic_num", "relics", ("counter", "used_up", "stack")),
    ("orb_num", "orbs", ("passive", "evoke")),
    ("intent_num", "enemy_intents", ("damage", "times", "card_count")),
    ("enemy_hpv", "enemies", ("hp", "max_hp", "block", "intent_n")),
    ("enemy_flags", "enemies", ("present", "flank", "behind")),
    ("ally_num", "allies", ("present", "hp", "max_hp", "block")),
    ("map_flags", "map_nodes", ("visited", "current", "legal_next")),
    ("reward_num", "rewards", ("amount", "is_card_reward")),
    ("shop_num", "shop", ("upgrade", "price", "stocked", "on_sale", "affordable")),
    ("event_flags", "event_options", ("enabled", "locked", "proceed")),
    ("prompt_num", "prompt_options", ("upgrade", "ordinal")),
)


def symlog(x: torch.Tensor) -> torch.Tensor:
    return torch.sign(x) * torch.log1p(torch.abs(x))


def masked_mean(x: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    """x [B, R, D], mask [B, R] bool -> [B, D] (zeros where no row is present)."""
    m = mask.unsqueeze(-1).to(x.dtype)
    return (x * m).sum(1) / m.sum(1).clamp_min(1.0)


def gather_rows(table: torch.Tensor, idx: torch.Tensor) -> torch.Tensor:
    """table [B, R, D], idx [B, C] (already clamped to 0..R-1) -> [B, C, D]."""
    return torch.gather(table, 1, idx.long().unsqueeze(-1).expand(-1, -1, table.shape[-1]))


def bits(x: torch.Tensor, n: int) -> torch.Tensor:
    """Low n bits of an int tensor as floats, appended as a last axis."""
    shifts = torch.arange(n, device=x.device)
    return ((x.unsqueeze(-1) >> shifts) & 1).to(torch.float32)


class RowMLP(nn.Module):
    def __init__(self, d_in: int, d: int):
        super().__init__()
        self.l1 = nn.Linear(d_in, d)
        self.l2 = nn.Linear(d, d)

    def forward(self, x):
        return F.relu(self.l2(F.relu(self.l1(x))))


class RowLin(nn.Module):
    """One linear layer + ReLU (for the tables with many rows: map nodes, prompt options)."""

    def __init__(self, d_in: int, d: int):
        super().__init__()
        self.l1 = nn.Linear(d_in, d)

    def forward(self, x):
        return F.relu(self.l1(x))


class Block(nn.Module):
    """Pre-LayerNorm transformer block (multi-head self-attention with a key padding mask + GELU MLP), no dropout.

    Written on ``F.scaled_dot_product_attention`` rather than ``nn.TransformerEncoderLayer`` so training and
    inference run the same kernel path (the stored rollout log-probs must reproduce in the update)."""

    def __init__(self, d: int, heads: int, ff_mult: int):
        super().__init__()
        if d % heads:
            raise ValueError(f"d_model {d} is not divisible by heads {heads}")
        self.h = heads
        self.ln1 = nn.LayerNorm(d)
        self.qkv = nn.Linear(d, 3 * d)
        self.proj = nn.Linear(d, d)
        self.ln2 = nn.LayerNorm(d)
        self.ff1 = nn.Linear(d, ff_mult * d)
        self.ff2 = nn.Linear(ff_mult * d, d)

    def forward(self, x: torch.Tensor, keep: torch.Tensor) -> torch.Tensor:
        """x [B, T, d], keep [B, T] bool (True = a real token; every row must keep at least one)."""
        B, T, d = x.shape
        q, k, v = self.qkv(self.ln1(x)).view(B, T, 3, self.h, d // self.h).permute(2, 0, 3, 1, 4)
        a = F.scaled_dot_product_attention(q, k, v, attn_mask=keep[:, None, None, :])
        x = x + self.proj(a.transpose(1, 2).reshape(B, T, d))
        return x + self.ff2(F.gelu(self.ff1(self.ln2(x))))


class CandSynergyBlock(nn.Module):
    """Zero-initialized function-preserving Candidate->Deck+Relic Cross-Attention + Candidate<->Candidate Self-Attention
    (Fool v13.0, inspired by hack-balatro CandJokerCrossAttentionBlock).

    At step 0 `out1` and `out2` are exact zero -> bit-identical `0.00e+00` diff on any transplanted checkpoint, while
    giving every card draft, shop purchase, smith/removal choice, and combat combo play direct pairwise attention over
    every individual deck card, every held relic, and every competing legal action.
    """

    def __init__(self, d: int, heads: int, deck_in: int):
        super().__init__()
        if d % heads:
            raise ValueError(f"d_model {d} is not divisible by heads {heads}")
        self.h = heads
        self.deck_kv_proj = nn.Linear(deck_in, d, bias=False)
        self.kv_type = nn.Parameter(torch.zeros(2, d))
        self.ln_q1 = nn.LayerNorm(d)
        self.ln_kv = nn.LayerNorm(d)
        self.q1 = nn.Linear(d, d)
        self.kv1 = nn.Linear(d, 2 * d)
        self.out1 = nn.Linear(d, d)
        nn.init.zeros_(self.out1.weight)
        nn.init.zeros_(self.out1.bias)

        self.ln_q2 = nn.LayerNorm(d)
        self.qkv2 = nn.Linear(d, 3 * d)
        self.out2 = nn.Linear(d, d)
        nn.init.zeros_(self.out2.weight)
        nn.init.zeros_(self.out2.bias)

    def forward(
        self,
        h: torch.Tensor,
        valid: torch.Tensor,
        drow: torch.Tensor,
        dm: torch.Tensor,
        rel_e: torch.Tensor,
        rel_m: torch.Tensor,
    ) -> torch.Tensor:
        B, C, d = h.shape
        hd = d // self.h
        # Trim trailing empty deck/relic columns outside torch.compile (single GPU->CPU sync instead of 4!)
        if not (hasattr(torch, "compiler") and torch.compiler.is_compiling()):
            d_idx = torch.arange(1, dm.shape[1] + 1, device=dm.device, dtype=torch.int32)
            r_idx = torch.arange(1, rel_m.shape[1] + 1, device=rel_m.device, dtype=torch.int32)
            nd_t = (dm.any(dim=0).to(torch.int32) * d_idx).amax().clamp_min(1)
            nr_t = (rel_m.any(dim=0).to(torch.int32) * r_idx).amax().clamp_min(1)
            nd, nr = torch.stack([nd_t, nr_t]).tolist()
            drow, dm = drow[:, :nd], dm[:, :nd]
            rel_e, rel_m = rel_e[:, :nr], rel_m[:, :nr]

        dk_e = self.deck_kv_proj(drow.to(h.dtype)) + self.kv_type[0]
        rl_e = rel_e.to(h.dtype) + self.kv_type[1]
        kv_tok = torch.cat([dk_e, rl_e], dim=1)                              # [B, K, d]
        kv_m = torch.cat([dm, rel_m], dim=1)                                 # [B, K] bool
        has_kv = kv_m.any(dim=1)                                             # [B]
        kv_m_safe = kv_m.clone()
        kv_m_safe[:, 0] = kv_m_safe[:, 0] | (~has_kv)
        K = kv_tok.shape[1]

        q1 = self.q1(self.ln_q1(h)).view(B, C, self.h, hd).transpose(1, 2)
        k1, v1 = self.kv1(self.ln_kv(kv_tok)).view(B, K, 2, self.h, hd).permute(2, 0, 3, 1, 4)
        a1 = F.scaled_dot_product_attention(q1, k1, v1, attn_mask=kv_m_safe[:, None, None, :])
        a1 = a1.transpose(1, 2).reshape(B, C, d) * (has_kv.view(B, 1, 1) & valid.unsqueeze(-1)).to(h.dtype)
        h = h + self.out1(a1)

        has_c = valid.any(dim=1)
        v_safe = valid.clone()
        v_safe[:, 0] = v_safe[:, 0] | (~has_c)
        q2, k2, v2 = self.qkv2(self.ln_q2(h)).view(B, C, 3, self.h, hd).permute(2, 0, 3, 1, 4)
        a2 = F.scaled_dot_product_attention(q2, k2, v2, attn_mask=v_safe[:, None, None, :])
        a2 = a2.transpose(1, 2).reshape(B, C, d) * (has_c.view(B, 1, 1) & valid.unsqueeze(-1)).to(h.dtype)
        h = h + self.out2(a2)
        return h


class Policy(nn.Module):
    def __init__(self, spec: ModelSpec, d: int = 96, s: int = 256, depth: int = 0, heads: int = 4, ff_mult: int = 4,
                 aux_heads: bool = False, deck_counts: bool = False, inputs_v2: bool = False,
                 inputs_effects: bool = False, inputs_fool: bool = False, inputs_v3: bool = False, inputs_v4: bool = False,
                 cand_synergy: bool = False):
        super().__init__()
        self.spec = spec
        self.d, self.s = d, s
        self.depth, self.heads, self.ff_mult = depth, heads, ff_mult
        self.grad_ckpt = False   # runtime switch (not architecture): recompute trunk blocks in backward
        self.mask_drop_potion = False   # runtime switch (not architecture): set_mask_drop_potion
        V, E = spec.vocab, spec.enums
        self.card_emb = nn.Embedding(V["cards"], 48, padding_idx=0)
        self.relic_emb = nn.Embedding(V["relics"], 32, padding_idx=0)
        self.potion_emb = nn.Embedding(V["potions"], 32, padding_idx=0)
        self.power_emb = nn.Embedding(V["powers"], 32, padding_idx=0)
        self.monster_emb = nn.Embedding(V["monsters"], 32, padding_idx=0)
        self.encounter_emb = nn.Embedding(V["encounters"], 16, padding_idx=0)
        self.event_emb = nn.Embedding(V["events"], 16, padding_idx=0)
        self.orb_emb = nn.Embedding(V["orbs"], 8, padding_idx=0)
        self.enchant_emb = nn.Embedding(V["enchantments"], 8, padding_idx=0)
        self.affliction_emb = nn.Embedding(V["afflictions"], 8, padding_idx=0)
        self.act_emb = nn.Embedding(V["acts"], 4)
        self.char_emb = nn.Embedding(V["characters"], 8)
        self.var_emb = nn.Embedding(spec.card_vars, 8, padding_idx=0)
        self.hash_emb = nn.Embedding(HASH_BUCKETS, 32)
        self.item_emb = nn.Embedding(max(V["cards"], V["relics"], V["potions"]), 32, padding_idx=0)
        ee = lambda name, dim: nn.Embedding(max(E[name], 1), dim)  # noqa: E731
        self.phase_emb = ee("RunPhase", 8)
        self.kind_emb = ee("RunActionKind", 16)
        self.intent_emb = ee("IntentType", 8)
        self.point_emb = ee("MapPointType", 8)
        self.reward_type_emb = ee("RewardType", 8)
        self.prompt_kind_emb = ee("ChoicePromptKind", 8)
        self.ctype_emb = ee("CardType", 8)
        self.target_emb = ee("TargetType", 8)
        self.rarity_emb = ee("CardRarity", 8)
        self.rest_emb = ee("RestOption", 16)
        self.alt_emb = ee("CardRewardAlt", 16)
        self.shop_cat_emb = ee("ShopCategory", 8)
        self.pile_emb = ee("PileType", 4)
        self.relic_status_emb = ee("RelicStatus", 4)
        self.pitem_emb = ee("PromptItemKind", 8)
        self.row_emb = nn.Embedding(spec.shapes["map_nodes"][0], 8)
        self.col_emb = nn.Embedding(spec.shapes["map_nodes"][1], 4)

        C = spec.cols
        gi = C["global_i"]
        self._gi_id_cols = {k: gi[k] for k in ("phase", "decision_kind", "character", "act_id", "boss_id",
                                               "second_boss_id", "prompt_kind", "event_id", "prompt_pile",
                                               "treasure_relic_id")}
        # Multi-column reads as device index buffers (non-persistent: the state_dict is unchanged). Indexing a CUDA
        # tensor with a Python list uploads the list first, a synchronous host->device copy (a stream sync) per call.
        for key, buf, names in COL_GROUPS:
            self.register_buffer(f"_ix_{key}", torch.tensor([C[buf][k] for k in names], dtype=torch.long),
                                 persistent=False)
        skip = set(self._gi_id_cols.values()) | {gi["prompt_site_hash"]}
        self.register_buffer("gi_num_idx", torch.tensor([i for i in range(spec.shapes["global_i"][0]) if i not in skip]),
                             persistent=False)
        n_gnum = len(self.gi_num_idx) + spec.shapes["global_f"][0]
        self.global_mlp = RowMLP(n_gnum + 8 + 8 + 8 + 4 + 16 + 16 + 8 + 16 + 4 + 32, d)

        hand_in = 48 + 8 * 3 + 8 + 8 + 4 * 8 + 4 + 6 + 8 + 8 + spec.shapes["hand_f"][1] + spec.shapes["hand_dmg"][1]
        self.card_mlp = RowMLP(hand_in, d)
        self.deck_proj = nn.Linear(48 + 8 + 8 + 2, d)
        self.pile_proj = nn.Linear(3 * (48 + 2), d)
        self.relic_mlp = RowMLP(32 + 4 + 3, d)
        self.potion_mlp = RowMLP(32 + 8 + 1, d)
        self.power_mlp = RowMLP(32 + 2, d)
        self.orb_mlp = RowMLP(8 + 2, d)
        ni = spec.shapes["enemy_intents"][1]
        self.epower_proj = nn.Linear(32 + 1, 32)
        self.enemy_mlp = RowMLP(32 + 8 + ni * (8 + 3) + 32, d)
        self.ally_mlp = RowMLP(32 + 5, d)
        self.node_mlp = RowLin(8 + 4 + 7 + 8 + 4, 32)
        self.map_proj = nn.Linear(32, d)
        self.reward_mlp = RowMLP(8 + 32 + 2, d)
        self.alt_proj = nn.Linear(16, d)
        self.shop_mlp = RowMLP(8 + 32 + 5, d)
        self.rest_mlp = RowMLP(16 + 1, d)
        self.event_mlp = RowMLP(32 + 32 + 4 + 1, d)
        self.card32 = nn.Linear(48, 32, bias=False)
        self.prompt_mlp = RowLin(32 + 8 + 3, d)

        if depth > 0:
            self.tok_type = nn.Parameter(torch.randn(N_TABLES + 3, d) * 0.02)   # 17 tables + hand/enemy/potion rows
            self.hand_pos = nn.Embedding(spec.shapes["hand"][0], d)
            self.enemy_pos = nn.Embedding(spec.shapes["enemies"][0], d)
            self.potion_pos = nn.Embedding(spec.shapes["potions"][0], d)
            self.blocks = nn.ModuleList(Block(d, heads, ff_mult) for _ in range(depth))
            self.trunk_ln = nn.LayerNorm(d)
            self.state_mlp = nn.Sequential(nn.Linear(2 * d, s), nn.ReLU(), nn.Linear(s, s), nn.ReLU())
        else:
            self.state_mlp = nn.Sequential(nn.Linear(N_TABLES * d, s), nn.ReLU(), nn.Linear(s, s), nn.ReLU())
        self.value_head = nn.Sequential(nn.Linear(s, s // 2), nn.ReLU(), nn.Linear(s // 2, 1))
        # Candidate encoder, first layer factored per source (projected before the gather, summed after):
        # h1 = relu(Wk kind + Wn num + Wh hand[hs] + Wt enemy[ts] + Wp potion[ps] + Wo bank[oi] + Wc card + Ws state)
        self.c_kind = nn.Embedding(max(E["RunActionKind"], 1), d)
        self.c_num = nn.Linear(6, d)
        self.c_hand = nn.Linear(d, d, bias=False)
        self.c_tgt = nn.Linear(d, d, bias=False)
        self.c_pot = nn.Linear(d, d, bias=False)
        self.c_opt = nn.Linear(d, d, bias=False)
        self.c_card = nn.Linear(48, d, bias=False)
        self.c_state = nn.Linear(s, d, bias=False)
        self.c_l2 = nn.Linear(d, d)
        self.q_state = nn.Linear(s, d)
        self.c_bias = nn.Linear(d, 1)

        # option_index wiring: RunActionKind name -> option bank (see _option_bank).
        kinds = spec.enum_names["RunActionKind"]
        self.map_ranks = 8
        sizes = {"map": self.map_ranks, "rewards": spec.shapes["rewards"][0], "card_reward": spec.shapes["card_reward"][0],
                 "alts": spec.shapes["card_reward_alts"][0], "shop": spec.shapes["shop"][0],
                 "rest": spec.shapes["rest"][0], "events": spec.shapes["event_options"][0]}
        self._bank_order = ["map", "rewards", "card_reward", "alts", "shop", "rest", "events"]
        offsets, off = {}, 1
        for b in self._bank_order:
            offsets[b] = off
            off += sizes[b]
        self._prompt_offset = off
        kind_bank = {"Travel": "map", "ClaimReward": "rewards", "PickRewardCard": "card_reward",
                     "RewardAlternative": "alts", "BuyEntry": "shop", "ChooseRestOption": "rest",
                     "ChooseEventOption": "events", "PromptSelect": "prompt"}
        off_t = torch.zeros(len(kinds), dtype=torch.long)
        size_t = torch.zeros(len(kinds), dtype=torch.long)
        is_prompt = torch.zeros(len(kinds), dtype=torch.bool)
        for i, k in enumerate(kinds):
            b = kind_bank.get(k)
            if b == "prompt":
                off_t[i] = self._prompt_offset
                is_prompt[i] = True
            elif b is not None:
                off_t[i], size_t[i] = offsets[b], sizes[b]
        self.register_buffer("kind_off", off_t, persistent=False)
        self.register_buffer("kind_size", size_t, persistent=False)
        self.register_buffer("kind_prompt", is_prompt, persistent=False)
        pik = spec.enum_names["PromptItemKind"]
        self._pik_card, self._pik_relic, self._pik_potion = pik.index("card"), pik.index("relic"), pik.index("potion")
        self._drop_ids = self._drop_potion_ids(spec)     # python ints only (no parameter, no buffer, no RNG draw)

        # MODEL_FLAGS parts come last: with them off this is the model above parameter for parameter, and with them on
        # every other parameter starts from the same values (the same draws of the init RNG).
        self.deck_counts = bool(deck_counts)
        if self.deck_counts:
            self.deck_count_proj = nn.Linear(DECK_STATS, d, bias=False)    # added to deck_proj (count-aware bag)
            self.pile_count_proj = nn.Linear(PILE_STATS, d, bias=False)    # added to pile_proj
            self.c_copies = nn.Linear(1, d, bias=False)       # candidate scorer: copies of the candidate's card in the deck
        self.aux_heads = bool(aux_heads)
        if self.aux_heads:
            ha = max(s // 4, 16)
            self.win_head = nn.Sequential(nn.Linear(s, ha), nn.ReLU(), nn.Linear(ha, 1))
            self.combat_head = nn.Sequential(nn.Linear(s, ha), nn.ReLU(), nn.Linear(ha, 1))
        # model inputs version 2: last of all, so every earlier parameter keeps its init draws
        self.inputs_v2 = bool(inputs_v2)
        self.inputs_fool = bool(inputs_fool)
        self.inputs_v3 = bool(inputs_v3)
        self.inputs_v4 = bool(inputs_v4)
        # the observation buffers forward reads
        self.input_buffers = input_buffers(self.inputs_v2, self.inputs_fool, self.inputs_v3, self.inputs_v4)
        if self.inputs_v2:
            self._init_inputs_v2(spec, d)
        # effect descriptors: after version 2, so every earlier parameter keeps its init draws
        self.inputs_effects = bool(inputs_effects)
        if self.inputs_effects:
            self._init_effects(spec)
        # inputs for the Fool: after the effect descriptors, so every earlier parameter keeps its init draws
        if self.inputs_fool:
            self._init_fool(spec, d)
        # inputs v3: last of all, so every earlier parameter keeps its init draws (transplant_optimizer_state re-indexes)
        if self.inputs_v3:
            self._init_v3(spec, d)
        if self.inputs_v4:
            self._init_v4(spec, d)
        self.cand_synergy = bool(cand_synergy)
        if self.cand_synergy:
            self.cand_syn = CandSynergyBlock(d, heads, self.deck_proj.in_features)

    def _init_v4(self, spec, d):
        from . import resolved
        if spec.resolved_v4 is None:
            raise ValueError("inputs v4 require a frozen rule plan: use transplant-v4")
        self.resolved = resolved.Resolved(spec)
        widths = {"v4_hand": (resolved.N_HAND, self.card_mlp.l1.out_features),
                  "v4_pair": (resolved.N_PAIR, d), "v4_offer_pair": (resolved.N_OFFER, d),
                  "v4_relic": (resolved.N_ROW, self.relic_mlp.l1.out_features),
                  "v4_power": (resolved.N_ROW, self.power_mlp.l1.out_features),
                  "v4_global": (resolved.N_GLOBAL, self.global_mlp.l1.out_features)}
        for name, (n, out) in widths.items():
            layer = nn.Linear(n, out, bias=False)
            nn.init.zeros_(layer.weight)
            setattr(self, name, layer)

    # ------------------------------------------------------------------------------------------------ effects

    def _init_effects(self, spec: ModelSpec) -> None:
        rec = spec.effects
        if not rec:
            raise ValueError("the effect-descriptor model needs a spec with an effects record (a fresh run sets it from "
                             "the library's tables; convert a checkpoint with `sts2train transplant-effects`)")
        V = {k: getattr(self, ID_EMBEDDINGS[k]).num_embeddings for k in EFFECT_KINDS}
        F_, T_ = len(rec["fields"]), int(rec["text_dim"])
        # buffers start from the library's current tables when they fit (a fresh model; the new rows of a widened
        # checkpoint come from here); a loaded checkpoint replaces them with its own (load_state_dict)
        lib = None
        try:
            tl = load_tables()
            if same_layout(rec, tl.layout) and all(tl.rows[k].shape[0] >= V[k] for k in EFFECT_KINDS):
                lib = tl
        except (OSError, ValueError, KeyError):
            lib = None
        self._eff_lib_vocab = {}
        for k in EFFECT_KINDS:
            if lib is not None:
                r, t = fit(lib, k, V[k])
                self._eff_lib_vocab[k] = vocab_hash(lib.vocab[k][: V[k]])
                r, t = torch.as_tensor(r.copy(), dtype=torch.int32), torch.as_tensor(t.copy(), dtype=torch.float32)
            else:
                r, t = torch.zeros(V[k], F_, dtype=torch.int32), torch.zeros(V[k], T_, dtype=torch.float32)
            self.register_buffer(f"eff_rows_{k}", r)
            self.register_buffer(f"eff_text_{k}", t)
        self.eff_enc = EffectEncoder(rec, {"cards": self.card_emb.embedding_dim, "powers": self.power_emb.embedding_dim})
        for k in EFFECT_KINDS:
            setattr(self, f"eff_out_{k}", nn.Linear(D_E, getattr(self, ID_EMBEDDINGS[k]).embedding_dim, bias=False))
        for k in ITEM_KINDS_EFF:
            setattr(self, f"eff_out_item_{k}", nn.Linear(D_E, self.item_emb.embedding_dim, bias=False))
        for name in EFFECT_OUTLETS:
            nn.init.zeros_(getattr(self, name).weight)
        names = spec.enum_names or {}
        rtypes = names.get("RewardType") or []
        self._eff_reward = {k: rtypes.index(n) for n, k in REWARD_ITEM_KINDS.items() if n in rtypes}
        shop = names.get("ShopCategory")
        if shop is None and spec.enums.get("ShopCategory") == len(SHOP_CATEGORY_NAMES):
            shop = list(SHOP_CATEGORY_NAMES)
        self._eff_shop = [(shop.index(n), k) for n, k in SHOP_ITEM_KINDS.items() if n in (shop or [])]
        self._eff_cache = None          # (key, {kind: residual, "item_<kind>": residual}): `_effect_residuals`
        self.eff_cache_enabled = True
        self.sync_effects_spec()
        self.register_load_state_dict_post_hook(Policy._after_load)

    @property
    def zero_outlets(self) -> tuple:
        """The zero-initialised residual input paths besides V2_OUTLETS (diagnostics.find_outlets): the effect
        outlets when the model reads effect descriptors, the Fool outlets when it reads the Fool fields, the v3 outlets
        with inputs v3."""
        return ((EFFECT_OUTLETS if self.inputs_effects else ()) + (FOOL_OUTLETS if self.inputs_fool else ())
                + (V3_OUTLETS if self.inputs_v3 else ()) + (V4_OUTLETS if self.inputs_v4 else ()))

    def effects_record(self) -> dict:
        """The spec record of the tables this model holds (its buffers): the layout, and per kind rows and hash."""
        rec = {k: v for k, v in (self.spec.effects or {}).items() if k != "kinds"}
        old = (self.spec.effects or {}).get("kinds", {})
        rec["kinds"] = {}
        for k in EFFECT_KINDS:
            r, t = getattr(self, f"eff_rows_{k}"), getattr(self, f"eff_text_{k}")
            vh = old.get(k, {}).get("vocab_hash") if old.get(k, {}).get("rows") == r.shape[0] else None
            rec["kinds"][k] = {"rows": int(r.shape[0]), "hash": table_hash(r.cpu().numpy(), t.cpu().numpy()),
                               "vocab_hash": vh or self._eff_lib_vocab.get(k)}
        return rec

    def sync_effects_spec(self) -> None:
        """Make the spec's effects record describe the tables this model holds (after a load or a refresh)."""
        if self.inputs_effects:
            self.spec.effects = self.effects_record()

    def set_effect_tables(self, tables, *, new_layout: bool = False, init_seed: int = 0) -> dict:
        """Replace the model's descriptor tables by `tables` (`effects.EffectTables`; the first rows of each, as many as
        the vocabulary): `sts2train refresh-effects`. Same column layout: only the table buffers change. Another
        layout (e.g. a checkpoint with descriptor-version-2 tables, 349 columns, and the library's version-4 ones, 460)
        is refused unless `new_layout`: then the encoder is rebuilt for the new layout (drawn from `init_seed`; an
        encoder cannot be carried across layouts) and the outlets are set to zero, so the model computes exactly the
        model without effect descriptors again (what it learned through the old encoder is dropped; the record says
        whether the outlets were non-zero). Returns {"layout_changed", "outlets_were_zero"}."""
        info = {"layout_changed": not same_layout(self.spec.effects or {}, tables.layout), "outlets_were_zero": True}
        if info["layout_changed"]:
            if not new_layout:
                raise ValueError(
                    f"the tables of {tables.source} have another column layout than the model's (descriptor version "
                    f"{tables.layout['descriptor_version']} vs {(self.spec.effects or {}).get('descriptor_version')}); "
                    "`sts2train refresh-effects --new-layout` rebuilds the encoder and zeroes the outlets")
            info["outlets_were_zero"] = all(not bool(getattr(self, n).weight.detach().any()) for n in EFFECT_OUTLETS)
            self._rebuild_effect_encoder(tables, init_seed)
            self.invalidate_effect_cache()
            return info
        for k in EFFECT_KINDS:
            b = getattr(self, f"eff_rows_{k}")
            r, t = fit(tables, k, b.shape[0])
            b.copy_(torch.as_tensor(r.copy(), dtype=torch.int32))
            getattr(self, f"eff_text_{k}").copy_(torch.as_tensor(t.copy(), dtype=torch.float32))
            self._eff_lib_vocab[k] = vocab_hash(tables.vocab[k][: b.shape[0]])
        parts = (self.spec.effects or {}).get("encoder_parts")      # an upgraded encoder keeps its input parts
        self.spec.effects = dict(tables.layout, source=tables.source, kinds={})     # vocab hashes: the new tables'
        if parts:
            self.spec.effects["encoder_parts"] = parts
        if tables.enum_names:
            self.spec.effects["enum_names"] = {k: list(v) for k, v in tables.enum_names.items()}
        self.sync_effects_spec()
        self.invalidate_effect_cache()
        return info

    def extend_effect_tables(self, tables, *, old_enum_names: dict | None = None, init_seed: int = 0) -> dict:
        """Upgrade the model to `tables` whose column layout only APPENDS to the model's (`effects.extend_layout`:
        enum members appended, columns appended, row values corrected), keeping everything the model learned:
        `sts2train refresh-effects --extend`.

        Every old encoder tensor is kept; an embedding whose enum grew keeps its rows and gets zero rows for the new
        members; the new columns (and the new bit positions of a grown bits enum) are read by a new input part whose
        first-layer extensions (`eff_enc.clause_ext.<i>` / `eff_enc.item_ext.<i>`) start at zero; a module for a new
        column (an embedding of a new categorical column, a projection of a new id column) is drawn from `init_seed`
        (its output only reaches the model through the zero extension). The outlets and every other weight are
        untouched. So the encoder output of every item whose row did not change is bit-identical, and so is every
        output of the policy on a decision that shows only such items.

        Returns {"summary" (extend_layout's), "changed" {kind: [ids]}, "grown" [param names whose rows grew],
        "new" [param names that are new], "zero" [the zero extensions]}."""
        rec_old = copy.deepcopy(self.spec.effects or {})
        rec_new, summary = extend_layout(rec_old, tables, old_enum_names)
        old_fields = list(rec_old["fields"])
        changed = {}
        for k in EFFECT_KINDS:
            r = getattr(self, f"eff_rows_{k}").cpu().numpy()
            t = getattr(self, f"eff_text_{k}").cpu().numpy()
            changed[k] = [int(i) for i in changed_items(r, t, old_fields, tables, k)]
        dev = self.eff_rows_cards.device
        dt = next(self.eff_enc.parameters()).dtype
        enc, grown, new, zero = extend_encoder(self.eff_enc, rec_new, {"cards": self.card_emb.embedding_dim,
                                                                       "powers": self.power_emb.embedding_dim},
                                               init_seed=init_seed)
        for k in EFFECT_KINDS:
            n = getattr(self, f"eff_rows_{k}").shape[0]
            r, t = fit(tables, k, n)
            self.register_buffer(f"eff_rows_{k}", torch.as_tensor(r.copy(), dtype=torch.int32, device=dev))
            self.register_buffer(f"eff_text_{k}", torch.as_tensor(t.copy(), dtype=torch.float32, device=dev))
            self._eff_lib_vocab[k] = vocab_hash(tables.vocab[k][:n])
        self.eff_enc = enc.to(device=dev, dtype=dt)
        self.spec.effects = dict(rec_new, source=tables.source, kinds={})
        self.sync_effects_spec()
        self.invalidate_effect_cache()
        pre = lambda names: [f"eff_enc.{n}" for n in names]  # noqa: E731
        return {"summary": summary, "changed": changed, "grown": pre(grown), "new": pre(new), "zero": pre(zero)}

    def _rebuild_effect_encoder(self, tables, init_seed: int) -> None:
        """New table buffers (the new layout's widths), a new encoder for that layout, zero outlets (set_effect_tables
        with new_layout)."""
        dev = self.eff_rows_cards.device
        dt = next(self.eff_enc.parameters()).dtype
        for k in EFFECT_KINDS:
            n = getattr(self, f"eff_rows_{k}").shape[0]
            r, t = fit(tables, k, n)
            self.register_buffer(f"eff_rows_{k}", torch.as_tensor(r.copy(), dtype=torch.int32, device=dev))
            self.register_buffer(f"eff_text_{k}", torch.as_tensor(t.copy(), dtype=torch.float32, device=dev))
            self._eff_lib_vocab[k] = vocab_hash(tables.vocab[k][:n])
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(int(init_seed))
            enc = EffectEncoder(tables.layout, {"cards": self.card_emb.embedding_dim,
                                                "powers": self.power_emb.embedding_dim})
        self.eff_enc = enc.to(device=dev, dtype=dt)
        with torch.no_grad():
            for name in EFFECT_OUTLETS:
                getattr(self, name).weight.zero_()
        self.spec.effects = dict(tables.layout, source=tables.source, kinds={})
        if tables.enum_names:
            self.spec.effects["enum_names"] = {k: list(v) for k, v in tables.enum_names.items()}
        self.sync_effects_spec()

    # -------------------------------------------------------------------------- residual cache (effect descriptors)
    # The effect path re-encodes every id of the four tables (about 21 ms on a CPU) although its inputs only change
    # when a parameter or buffer of the path changes (an optimizer step, a load, a refresh, a widening, a move). Without
    # gradients the per-kind residual tables are cached under a key over every tensor of the path (identity, storage,
    # in-place version counter, dtype, device) and the train / eval mode; every explicit change point also clears it.
    # With gradients (a PPO update) the cache is never read nor written. Bit-identical by construction (the cached
    # tensors are the ones the same ops produced); tests/test_effects_model.py checks it.

    def _eff_path_tensors(self) -> list:
        ts = list(self.eff_enc.parameters()) + list(self.eff_enc.buffers())
        ts += [getattr(self, n).weight for n in EFFECT_OUTLETS] + [self.card_emb.weight, self.power_emb.weight]
        ts += [getattr(self, b) for b in EFFECT_BUFFERS]
        return ts

    def _eff_hooked(self) -> bool:
        mods = [self.eff_enc, *self.eff_enc.modules()] + [getattr(self, n) for n in EFFECT_OUTLETS]
        return any(m._forward_hooks or m._forward_pre_hooks for m in mods)

    @staticmethod
    def _after_load(m, _keys) -> None:
        m.sync_effects_spec()
        if getattr(m, "inputs_v4", False):
            for kind, expected in m.spec.resolved_v4["table_hashes"].items():
                if m.spec.effects["kinds"][kind]["hash"] != expected:
                    raise ValueError("v4 rule table mismatch: explicit revalidation required")
        m.invalidate_effect_cache()

    def invalidate_effect_cache(self) -> None:
        if getattr(self, "_eff_cache", None) is not None:
            self._eff_cache = None

    def train(self, mode: bool = True):
        self.invalidate_effect_cache()
        return super().train(mode)

    def _apply(self, fn, *args, **kwargs):
        self.invalidate_effect_cache()
        return super()._apply(fn, *args, **kwargs)

    def _effect_residuals(self) -> dict:
        """{kind: residual [V, d] (padding row zero), "item_<kind>": residual on item_emb} of the effect descriptors;
        cached when no gradient of the path can be needed (see above)."""
        ts = self._eff_path_tensors()
        use = (self.eff_cache_enabled and not self._eff_hooked()
               and (not torch.is_grad_enabled() or not any(t.requires_grad for t in ts)))
        key = None
        if use:
            key = (self.training, tuple((id(t), t.data_ptr(), t._version, t.dtype, t.device) for t in ts))
            c = self._eff_cache
            if c is not None and c[0] == key:
                return c[1]
        refs = {"cards": self.card_emb.weight, "powers": self.power_emb.weight}
        out = {}
        for i, k in enumerate(EFFECT_KINDS):
            enc = self.eff_enc(getattr(self, f"eff_rows_{k}"), getattr(self, f"eff_text_{k}"), i, refs)
            out[k] = self._no_pad(getattr(self, f"eff_out_{k}")(enc))
            if k in ITEM_KINDS_EFF:
                out[f"item_{k}"] = self._no_pad(getattr(self, f"eff_out_item_{k}")(enc))
        if use:
            self._eff_cache = (key, out)
        return out

    def id_tables(self) -> dict:
        """The id embedding tables every card / relic / potion / power read uses, computed once per forward:
        {kind: table or None (= the plain embedding module), "item_<kind>": residual on item_emb or absent}. Cards:
        card_emb, + the static card features (inputs_v2); with inputs_effects every kind's table + P_kind(enc(rows)).
        The residual of the padding row 0 is kept at zero (it means "no item")."""
        T = {"cards": self.card_table() if (self.inputs_v2 or self.inputs_fool) else None, "relics": None,
             "potions": None, "powers": None}
        if not self.inputs_effects:
            return T
        res = self._effect_residuals()
        for k in EFFECT_KINDS:
            base = getattr(self, ID_EMBEDDINGS[k]).weight if T[k] is None else T[k]
            T[k] = base + res[k]
            if k in ITEM_KINDS_EFF:
                T[f"item_{k}"] = res[f"item_{k}"]
        return T

    @staticmethod
    def _no_pad(res: torch.Tensor) -> torch.Tensor:
        return torch.cat([res.new_zeros(1, res.shape[1]), res[1:]], 0)

    def _emb(self, kind: str, ids: torch.Tensor, T: dict) -> torch.Tensor:
        """Embedding of `kind` ids (cards / relics / potions / powers) through the forward's tables `T` (`id_tables`);
        the plain embedding module (the old op) when the kind has no residual."""
        t = T.get(kind)
        if t is None:
            return getattr(self, ID_EMBEDDINGS[kind])(ids)
        return F.embedding(ids.long(), t, padding_idx=0)

    def _table(self, kind: str, T: dict) -> torch.Tensor:
        """The whole embedding table of `kind` (bag / projection reads)."""
        t = T.get(kind)
        return getattr(self, ID_EMBEDDINGS[kind]).weight if t is None else t

    def _item(self, ids: torch.Tensor, kinds: dict, T: dict) -> torch.Tensor:
        """item_emb(ids) (ids already clamped), + for each {kind: bool mask [..]} the kind's residual on the rows of
        that kind (effect descriptors; nothing without them)."""
        out = self.item_emb(ids)
        for k, m in kinds.items():
            r = T.get(f"item_{k}")
            if r is not None:
                out = out + F.embedding(ids.clamp(0, r.shape[0] - 1).long(), r) * m.unsqueeze(-1).to(r.dtype)
        return out

    # ------------------------------------------------------------------------------------------------ inputs v2

    def _init_inputs_v2(self, spec: ModelSpec, d: int) -> None:
        missing = [b for b in V2_BUFFERS + ("card_static",) if b not in spec.cols or b not in spec.shapes]
        if missing or spec.card_static is None:
            raise ValueError(f"model inputs version 2 needs a spec with {missing or ['the card_static rows']} (a "
                             "library from 2026-11-04 on; a version-1 checkpoint's spec is extended by "
                             "`sts2train transplant-inputs`)")
        C, E, names = spec.cols, spec.enums, spec.enum_names
        rc, hc = C["reward_choices"], C["hand"]
        off = rc["reward_index"]
        if [rc["option"], rc["alt_id"]] != [off + 1, off + 2] or any(rc.get(f) != off + 3 + i for f, i in hc.items()):
            raise ValueError("reward_choices columns are not reward_index, option, alt_id + the hand columns")
        self._rc_card0 = off + 3
        kinds = names["RunActionKind"]
        self._k_take = [kinds.index(k) for k in ("TakeRewardCard", "TakeRewardAlternative")]
        self._k_deckrow = [kinds.index(k) for k in ("ChooseRestOption", "BuyEntry")]
        shop = names.get("ShopCategory")
        if shop is None and E.get("ShopCategory") == len(SHOP_CATEGORY_NAMES):
            shop = list(SHOP_CATEGORY_NAMES)
        if shop is None:
            raise ValueError("model inputs version 2 needs the ShopCategory member names in the spec")
        self._shop_card_cats = [shop.index(k) for k in ("card", "colorless_card") if k in shop]
        ik = names.get("ItemKind")
        if ik is None:
            raise ValueError("model inputs version 2 needs the ItemKind member names in the spec")
        self._n_item_kind = len(ik)
        self._ik = {k: ik.index(k) for k in ITEM_KINDS}
        self._n_ctype, self._n_rarity, self._n_target = E["CardType"], E["CardRarity"], E["TargetType"]
        f_static = len(CS_NUM) + self._n_ctype + self._n_rarity + self._n_target + 2 * CS_KW_BITS + 4 * 8
        self.set_card_static(spec.card_static, C["card_static"])
        f_ev = len(EV_NUM) + 2 * (self._n_item_kind + 48 + 32 + 32 + 8 + 8)
        # inner encoder (reached only through the outlets below)
        self.v2_rc_alt = nn.Linear(16 + 2, d)               # reward_choices row: alternative id, reward index, option
        # outlets (zero-initialised)
        self.v2_static = nn.Linear(f_static, 48, bias=False)       # card_static -> residual on the card table
        self.v2_rc_cand = nn.Linear(d, d, bias=False)              # TakeReward* candidate <- its reward_choices row
        self.v2_rc_pool = nn.Linear(d, d, bias=False)              # offered cards (pooled) -> card-reward token
        self.v2_route = nn.Linear(N_ROUTE, 32, bias=False)         # map_routes -> node encoder pre-activation
        self.v2_route_cur = nn.Linear(N_ROUTE + 1, d, bias=False)  # current node's routes -> map token
        self.v2_deck_cand = nn.Linear(DECK_ROW, d, bias=False)     # rest / shop macro row <- deck row B
        self.v2_event = nn.Linear(f_ev, d, bias=False)             # event_option_values -> event encoder pre-act.
        self.v2_shop_card = nn.Linear(48, d, bias=False)           # shop card item -> shop encoder pre-activation
        for name in V2_OUTLETS:
            nn.init.zeros_(getattr(self, name).weight)

    def set_card_static(self, rows, cols: dict[str, int] | None = None) -> None:
        """(Re)load the static card table (rows = cards vocab ids, `cols` = its column map; default the spec's): not
        part of the state_dict, the model reads the table of the library it runs on (`ppo.load_checkpoint`)."""
        cols = cols or self.spec.cols["card_static"]
        t = torch.as_tensor(rows, dtype=torch.long)
        if t.dim() != 2 or t.shape[0] != self.card_emb.num_embeddings:
            raise ValueError(f"card_static {tuple(t.shape)}: expected {self.card_emb.num_embeddings} rows")
        dev = self.card_emb.weight.device
        g = lambda k: t[:, cols[k]]  # noqa: E731
        bufs = {"_cs_num": symlog(torch.stack([g(k) for k in CS_NUM], -1).float()),
                "_cs_cat": torch.stack([g("type").clamp(0, self._n_ctype - 1), g("rarity").clamp(0, self._n_rarity - 1),
                                        g("target").clamp(0, self._n_target - 1)], -1),
                "_cs_kw": torch.stack([g("keyword_mask"), g("keyword_mask_upgraded")], -1),
                "_cs_var": torch.stack([g(f"var_id_{k}") for k in range(4)], -1).clamp(0, self.spec.card_vars - 1)}
        for k, v in bufs.items():
            self.register_buffer(k, v.to(dev), persistent=False)

    def card_table(self) -> torch.Tensor:
        """The card embedding table every card-id read uses: card_emb (version 1); + the zero-initialised projection of
        the static card features (version 2); + the zero-initialised projection of the card tags (inputs for the
        Fool)."""
        out = self.card_emb.weight
        if self.inputs_v2:
            out = out + self.static_residual()
        if self.inputs_fool:
            out = out + self.tags_residual()
        return out

    def static_residual(self) -> torch.Tensor:
        """v2_static(static card features) [V_cards, 48] (model inputs version 2)."""
        cat = self._cs_cat
        st = torch.cat([self._cs_num, F.one_hot(cat[:, 0], self._n_ctype).float(),
                        F.one_hot(cat[:, 1], self._n_rarity).float(), F.one_hot(cat[:, 2], self._n_target).float(),
                        bits(self._cs_kw[:, 0], CS_KW_BITS), bits(self._cs_kw[:, 1], CS_KW_BITS),
                        self.var_emb(self._cs_var).flatten(-2)], -1)
        return self.v2_static(st.to(self.v2_static.weight.dtype))

    def tags_residual(self) -> torch.Tensor:
        """fool_tags(card tag bits) [V_cards, 48] (inputs for the Fool)."""
        return self.fool_tags(bits(self._ct_mask, FOOL_TAG_BITS).to(self.fool_tags.weight.dtype))

    # ------------------------------------------------------------------------------------------------ inputs for the Fool

    def _init_fool(self, spec: ModelSpec, d: int) -> None:
        missing = [b for b in FOOL_BUFFERS + ("card_tags",) if b not in spec.cols or b not in spec.shapes]
        if missing or spec.card_tags is None:
            raise ValueError(f"the inputs for the Fool need a spec with {missing or ['the card_tags rows']} (a library "
                             "from fool/encoder on, 2026-11-14; an existing checkpoint's spec is extended by "
                             "`sts2train transplant-fool`)")
        C = spec.cols
        if list(C["arrows"]) != list(FOOL_ARROW_COLS):
            raise ValueError(f"arrows columns {list(C['arrows'])}: expected {list(FOOL_ARROW_COLS)}")
        for b, want in (("enemy_arrows", ("impaled_arrows", "hit_counter")),
                        ("hand_calc", ("hits_preview", "calc_var_id", "calc_value"))):
            if list(C[b]) != list(want):
                raise ValueError(f"{b} columns {list(C[b])}: expected {list(want)}")
        if spec.shapes["enemy_arrows"][0] != spec.shapes["enemies"][0] or spec.shapes["hand_calc"][0] != spec.shapes["hand"][0]:
            raise ValueError("enemy_arrows / hand_calc rows do not follow the enemies / hand rows")
        n_a = len(FOOL_ARROW_COLS) + 1                          # symlog of the 10 columns + "has arrow slots"
        self.fool_arrows = nn.Linear(n_a, self.global_mlp.l1.out_features, bias=False)   # -> global token
        self.fool_enemy = nn.Linear(3, self.enemy_mlp.l1.out_features, bias=False)      # -> each enemy token
        self.fool_hand = nn.Linear(2 + 8 + 1, self.card_mlp.l1.out_features, bias=False)  # -> each hand card
        self.fool_tags = nn.Linear(FOOL_TAG_BITS, self.card_emb.embedding_dim, bias=False)  # -> card table residual
        for name in FOOL_OUTLETS:
            nn.init.zeros_(getattr(self, name).weight)
        self.set_card_tags(spec.card_tags, C["card_tags"])

    def set_card_tags(self, rows, cols: dict[str, int] | None = None) -> None:
        """(Re)load the static card tag table (rows = cards vocab ids, `cols` = its column map; default the spec's): not
        part of the state_dict, the model reads the table of the library it runs on (`ppo.load_checkpoint`)."""
        cols = cols or self.spec.cols["card_tags"]
        t = torch.as_tensor(rows, dtype=torch.long)
        if t.dim() != 2 or t.shape[0] != self.card_emb.num_embeddings:
            raise ValueError(f"card_tags {tuple(t.shape)}: expected {self.card_emb.num_embeddings} rows")
        self.register_buffer("_ct_mask", t[:, cols["tag_mask"]].to(self.fool_tags.weight.device), persistent=False)

    def _fool_global(self, x) -> torch.Tensor:
        """arrows row -> the global encoder's extra pre-activation [B, d] (zero outlet fool_arrows)."""
        a = x["arrows"].float()
        f = torch.cat([symlog(a), (a[..., :1] > 0).float()], -1)
        return self.fool_arrows(f)

    def _fool_enemy(self, x) -> torch.Tensor:
        """enemy_arrows rows -> the enemy encoder's extra pre-activation [B, E, d] (zero outlet fool_enemy)."""
        e = x["enemy_arrows"].float()
        return self.fool_enemy(torch.cat([symlog(e), (e[..., :1] > 0).float()], -1))

    def _fool_hand(self, x) -> torch.Tensor:
        """hand_calc rows -> the hand card encoder's extra pre-activation [B, H, d] (zero outlet fool_hand)."""
        h, c = x["hand_calc"], self.spec.cols["hand_calc"]
        vid = h[..., c["calc_var_id"]].clamp(0, self.spec.card_vars - 1)
        f = torch.cat([symlog(h[..., c["hits_preview"]].float()).unsqueeze(-1),
                       symlog(h[..., c["calc_value"]].float()).unsqueeze(-1),
                       self.var_emb(vid), (h[..., c["calc_var_id"]] != 0).float().unsqueeze(-1)], -1)
        return self.fool_hand(f)

    @staticmethod
    def _mlp_plus(mlp: RowMLP, x: torch.Tensor, *extras: torch.Tensor) -> torch.Tensor:
        """RowMLP with each of `extras` added, in order, to its first pre-activation (exactly the RowMLP when they are
        zero; with one extra the same ops as before inputs v3)."""
        pre = mlp.l1(x)
        for e in extras:
            pre = pre + e
        return F.relu(mlp.l2(F.relu(pre)))

    # ------------------------------------------------------------------------------------------------ inputs v3

    def _init_v3(self, spec: ModelSpec, d: int) -> None:
        missing = [b for b in V3_BUFFERS if b not in spec.cols or b not in spec.shapes]
        if missing:
            raise ValueError(f"inputs v3 need a spec with {missing} (a library from inputs v3 on, 2026-11-15; an "
                             "existing checkpoint's spec is extended by `sts2train transplant-v3`)")
        C, S = spec.cols, spec.shapes
        for b, want in (("enemy_forecast", V3_FORECAST_COLS), ("enemy_forecast_x", V3_FORECAST_X_COLS),
                        ("combat_x", V3_COMBAT_X_COLS)):
            if list(C[b]) != list(want):
                raise ValueError(f"{b} columns {list(C[b])}: expected {list(want)}")
        n_en, n_int = S["enemies"][0], S["enemy_intents"][1]
        if list(S["enemy_forecast"]) != [n_en, V3_STEPS, n_int, len(V3_FORECAST_COLS)]:
            raise ValueError(f"enemy_forecast shape {S['enemy_forecast']}: expected "
                             f"{[n_en, V3_STEPS, n_int, len(V3_FORECAST_COLS)]} (rows follow the enemies rows)")
        if list(S["enemy_forecast_x"]) != [n_en, len(V3_FORECAST_X_COLS)]:
            raise ValueError(f"enemy_forecast_x shape {S['enemy_forecast_x']}: expected "
                             f"{[n_en, len(V3_FORECAST_X_COLS)]} (rows follow the enemies rows)")
        if list(S["combat_x"]) != [len(V3_COMBAT_X_COLS)]:
            raise ValueError(f"combat_x shape {S['combat_x']}: expected {[len(V3_COMBAT_X_COLS)]}")
        tt = (spec.enum_names or {}).get("TargetType") or []
        if "AllEnemies" not in tt:
            raise ValueError(f"inputs v3: the spec's TargetType members {tt} have no AllEnemies")
        self._v3_target_all = tt.index("AllEnemies")
        n_e = V3_STEPS * n_int * (self.intent_emb.embedding_dim + 3) + V3_ENEMY_X + derived.N_BUDGET_E   # 73
        self.v3_enemy = nn.Linear(n_e, self.enemy_mlp.l1.out_features, bias=False)             # -> each enemy token
        self.v3_global = nn.Linear(V3_COMBAT + derived.N_BUDGET_G, self.global_mlp.l1.out_features, bias=False)  # 12
        self.v3_pair = nn.Linear(derived.N_PAIR, d, bias=False)                                 # -> each candidate
        for name in V3_OUTLETS:
            nn.init.zeros_(getattr(self, name).weight)

    def _v3_forecast(self, x) -> torch.Tensor:
        """enemy_forecast + enemy_forecast_x -> [B, E, 71]: per step and intent slot intent_emb(type) and
        symlog(damage, times, card_count), zero past intent_n_k; known_1 / known_2; symlog(moves_done),
        symlog(cycle_len), cycle_len > 0."""
        fc, c = x["enemy_forecast"], self.spec.cols["enemy_forecast"]
        fx, cx = x["enemy_forecast_x"], self.spec.cols["enemy_forecast_x"]
        n_int = fc.shape[3]
        n_k = torch.stack([fx[..., cx["intent_n_1"]], fx[..., cx["intent_n_2"]]], -1)        # [B, E, 2]
        m = (torch.arange(n_int, device=fc.device).view(1, 1, 1, -1) < n_k.unsqueeze(-1)).float()   # [B, E, 2, I]
        typ = fc[..., c["type"]].clamp(0, self.intent_emb.num_embeddings - 1)
        num = symlog(torch.stack([fc[..., c[k]] for k in ("damage", "times", "card_count")], -1).float())
        f = (torch.cat([self.intent_emb(typ), num], -1) * m.unsqueeze(-1)).flatten(2)      # [B, E, 66]
        cl = fx[..., cx["cycle_len"]].float()
        return torch.cat([f, fx[..., cx["known_1"]].float().unsqueeze(-1), fx[..., cx["known_2"]].float().unsqueeze(-1),
                          symlog(fx[..., cx["moves_done"]].float()).unsqueeze(-1), symlog(cl).unsqueeze(-1),
                          (cl > 0).float().unsqueeze(-1)], -1)

    def _v3_combat(self, x) -> torch.Tensor:
        """combat_x -> [B, 8]: valid raw, symlog of the six amounts, dies (valid and hp_after_enemy_turn <= 0)."""
        cx, c = x["combat_x"], self.spec.cols["combat_x"]
        valid = cx[..., c["valid"]].float()
        amounts = torch.stack([cx[..., c[k]] for k in V3_COMBAT_X_COLS[1:]], -1).float()
        dies = valid * (cx[..., c["hp_after_enemy_turn"]] <= 0).float()
        return torch.cat([valid.unsqueeze(-1), symlog(amounts), dies.unsqueeze(-1)], -1)

    def _v3_extras(self, x) -> tuple[torch.Tensor, torch.Tensor]:
        """-> (the global encoder's extra pre-activation [B, d] (zero outlet v3_global), the enemy encoder's [B, E, d]
        (zero outlet v3_enemy)). The budget features come from `derived.budget_features` (called through the module)."""
        bg, be = derived.budget_features(x, self.spec.cols)
        g = self.v3_global(torch.cat([self._v3_combat(x), bg.float()], -1).to(self.v3_global.weight.dtype))
        e = self.v3_enemy(torch.cat([self._v3_forecast(x), be.float()], -1).to(self.v3_enemy.weight.dtype))
        return g, e

    def _event_extra(self, x, T: dict, ev_m: torch.Tensor) -> torch.Tensor:
        """event_option_values rows -> the event encoder's extra pre-activation [B, 8, d] (zero outlet)."""
        E = self._table("cards", T)
        ev, c = x["event_option_values"], self.spec.cols["event_option_values"]
        parts = [symlog(torch.stack([ev[..., c[k]] for k in EV_NUM], -1).float())]
        for k in range(2):
            kind, iid = ev[..., c[f"item_kind_{k}"]], ev[..., c[f"item_id_{k}"]]
            onk = lambda name: (kind == self._ik[name]).unsqueeze(-1).to(E.dtype)  # noqa: E731
            cl = lambda n: iid.clamp(0, n - 1).long()  # noqa: E731
            parts += [F.one_hot(kind.clamp(0, self._n_item_kind - 1).long(), self._n_item_kind).to(E.dtype),
                      self._emb("cards", cl(E.shape[0]), T) * onk("card"),
                      self._emb("relics", cl(self.relic_emb.num_embeddings), T) * onk("relic"),
                      self._emb("potions", cl(self.potion_emb.num_embeddings), T) * onk("potion"),
                      self.enchant_emb(cl(self.enchant_emb.num_embeddings)) * onk("enchantment"),
                      self.affliction_emb(cl(self.affliction_emb.num_embeddings)) * onk("affliction")]
        return self.v2_event(torch.cat(parts, -1) * ev_m.unsqueeze(-1).to(E.dtype))

    def _v2_cand(self, cand: torch.Tensor, kind: torch.Tensor, tables: dict) -> torch.Tensor:
        """Version-2 candidate features [B, C, d]: a TakeRewardCard / TakeRewardAlternative row gathers its
        reward_choices row (option_index), a rest / shop macro row (B >= 0) its deck row (zero outlets)."""
        cc = self.spec.cols["cand"]
        rc = self.v2_rc_cand(tables["rc"])                              # [B, 16, d]
        oi = cand[..., cc["option_index"]].long()
        take = (kind == self._k_take[0]) | (kind == self._k_take[1])
        ok = take & (oi >= 0) & (oi < rc.shape[1])
        out = gather_rows(rc, torch.where(ok, oi, torch.zeros_like(oi))) * ok.unsqueeze(-1).to(rc.dtype)
        dk = self.v2_deck_cand(tables["drow"])                          # [B, 96, d]
        b = cand[..., cc["B"]].long()
        row = (kind == self._k_deckrow[0]) | (kind == self._k_deckrow[1])
        ok = row & (b >= 0) & (b < dk.shape[1])
        bi = torch.where(ok, b, torch.zeros_like(b))
        ok = ok & torch.gather(tables["deck_m"], 1, bi)
        return out + gather_rows(dk, bi) * ok.unsqueeze(-1).to(dk.dtype)

    # ------------------------------------------------------------------------------------------------ drop mask

    @staticmethod
    def _drop_potion_ids(spec: ModelSpec) -> dict | str:
        """The enum values / columns `drop_potion_masked` reads, or why the spec cannot drive the mask (a string)."""
        names = spec.enum_names or {}
        kinds, rtypes = names.get("RunActionKind") or [], names.get("RewardType") or []
        shop = names.get("ShopCategory")
        if shop is None and spec.enums.get("ShopCategory") == len(SHOP_CATEGORY_NAMES):
            shop = list(SHOP_CATEGORY_NAMES)
        for what, lst, name in (("RunActionKind", kinds, DROP_POTION_KIND), ("RewardType", rtypes, POTION_REWARD),
                                ("ShopCategory", shop or [], POTION_SHOP_CATEGORY)):
            if name not in lst:
                return f"the spec's {what} names do not list {name!r}"
        C = spec.cols
        try:
            return {"kind": kinds.index(DROP_POTION_KIND), "reward": rtypes.index(POTION_REWARD),
                    "shop": list(shop).index(POTION_SHOP_CATEGORY), "kind_col": C["cand"]["kind"],
                    "slots_col": C["global_i"]["potion_slots"], "potion_col": C["potions"]["potion_id"],
                    "reward_col": C["rewards"]["reward_type"], "cat_col": C["shop"]["category"],
                    "stocked_col": C["shop"]["stocked"], "afford_col": C["shop"]["affordable"]}
        except KeyError as e:
            return f"the spec has no column {e}"

    def set_mask_drop_potion(self, on: bool) -> None:
        """Turn the DiscardPotion mask on / off (`drop_potion_masked`; a runtime switch: set it before torch.compile
        traces the forward). Refused when the model's spec cannot express it."""
        on = bool(on)
        if on and isinstance(self._drop_ids, str):
            raise ValueError(f"--mask-drop-potion: {self._drop_ids}")
        self.mask_drop_potion = on

    def drop_potion_masked(self, x: dict[str, torch.Tensor], valid: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """(masked [B, C] bool: the legal rows the DiscardPotion mask removes, fallback [B] bool) for the inputs `x`
        and the legal rows `valid` [B, C] (j < cand_n).

        A legal DiscardPotion row stays only when the belt is full (potions held, rows with a potion id, >= the
        global_i.potion_slots of the run, > 0) and a potion is on offer: an unclaimed Potion reward on the rewards
        screen (the rewards table is written in the Rewards / CardReward phases only; with a full belt the reward's
        ClaimReward row is withheld, so a drop is the only way to take it) or a stocked, affordable potion in the shop
        (likewise: no BuyEntry row with a full belt). Everywhere else (combat, map, rest site, event, treasure) it is
        removed; potions offered by events are not readable from the observation and so never keep a drop row.
        `fallback`: decisions whose legal rows would all be removed; they keep every legal row (nothing masked).
        Per-sample and per-row, so it does not depend on how many candidate rows the batch carries."""
        ids = self._drop_ids
        if isinstance(ids, str):
            raise ValueError(f"--mask-drop-potion: {ids}")
        drop = (x["cand"][..., ids["kind_col"]] == ids["kind"]) & valid
        slots = x["global_i"][:, ids["slots_col"]]
        held = (x["potions"][..., ids["potion_col"]] != 0).sum(1)
        full = (slots > 0) & (held >= slots)
        sh = x["shop"]
        offer = (x["rewards"][..., ids["reward_col"]] == ids["reward"]).any(1) \
            | ((sh[..., ids["cat_col"]] == ids["shop"]) & (sh[..., ids["stocked_col"]] != 0)
               & (sh[..., ids["afford_col"]] != 0)).any(1)
        masked = drop & ~(full & offer).unsqueeze(1)
        fallback = masked.any(1) & ~(valid & ~masked).any(1)
        return masked & ~fallback.unsqueeze(1), fallback

    # ------------------------------------------------------------------------------------------------ tables

    def _cols(self, key: str, table: torch.Tensor) -> torch.Tensor:
        """table[..., [the COL_GROUPS columns of `key`]] through a device index (no host->device copy)."""
        return table.index_select(-1, getattr(self, f"_ix_{key}"))

    def _cards(self, rows: torch.Tensor, extra_f: torch.Tensor | None, T: dict | None = None,
               extra_pre: torch.Tensor | None = None, v4_pre: torch.Tensor | None = None) -> torch.Tensor:
        """hand / card_reward rows [B, R, 22] (+ hand_f/hand_dmg [B, R, 8]) -> [B, R, d]. `T`: the forward's id tables
        (`id_tables`; None = card_emb)."""
        c = self.spec.cols["hand"]
        g = lambda k: rows[..., c[k]]  # noqa: E731
        nvar = 4
        var_ids = torch.stack([g(f"var_id_{k}") for k in range(nvar)], -1).clamp(0, self.spec.card_vars - 1)
        var_vals = torch.stack([g(f"var_val_{k}") for k in range(nvar)], -1).float()
        num = torch.stack([g("upgrade"), g("cost_current"), g("cost_base"), g("enchant_amount"), g("playable"),
                           g("hits")], -1).float()
        cemb = self._emb("cards", g("card_id"), T or {})
        parts = [cemb, self.ctype_emb(g("type").clamp_min(0)),
                 self.target_emb(g("target").clamp_min(0)), self.rarity_emb(g("rarity").clamp_min(0)),
                 self.enchant_emb(g("enchant_id")), self.affliction_emb(g("affliction_id")),
                 self.var_emb(var_ids).flatten(-2), symlog(var_vals), symlog(num),
                 bits(g("keyword_mask"), 8), bits(g("playable_reason_id"), 8)]
        if extra_f is None:
            extra_f = rows.new_zeros(*rows.shape[:-1], self.spec.shapes["hand_f"][1] + self.spec.shapes["hand_dmg"][1],
                                     dtype=torch.float32)
        parts.append(symlog(extra_f))
        if extra_pre is not None or v4_pre is not None:
            extras = ((extra_pre,) if extra_pre is not None else ()) + ((v4_pre,) if v4_pre is not None else ())
            return self._mlp_plus(self.card_mlp, torch.cat(parts, -1), *extras)
        return self.card_mlp(torch.cat(parts, -1))

    def _piles(self, x, T: dict | None = None) -> torch.Tensor:
        """Draw / discard / exhaust piles (card id x {base, upgraded} counts): per pile a bag of card embeddings, its
        size and upgraded share. Default: the bag is the mean embedding; deck_counts: the count-aware bag
        sum_id log(1 + copies) x embedding, plus log(1 + distinct ids) and log(1 + upgraded copies) per pile. `T`: the
        forward's id tables (`id_tables`; None = card_emb)."""
        W = self._table("cards", T or {})
        out, extra = [], []
        for name in ("draw_counts", "discard_counts", "exhaust_counts"):
            cnt = x[name].float().view(x[name].shape[0], -1, 2)
            tot = cnt.sum((1, 2))
            if self.deck_counts:
                per_id = cnt.sum(-1)
                bag = torch.log1p(per_id) @ W
                extra += [torch.log1p((per_id > 0).sum(1).float()), torch.log1p(cnt[..., 1].sum(1))]
            else:
                bag = cnt.sum(-1) @ W / tot.clamp_min(1.0).unsqueeze(-1)
            up = cnt[..., 1].sum(1) / tot.clamp_min(1.0)
            out += [bag, symlog(tot).unsqueeze(-1), up.unsqueeze(-1)]
        if self.deck_counts:
            return self.pile_proj(torch.cat(out, -1)) + self.pile_count_proj(torch.stack(extra, -1))
        return self.pile_proj(torch.cat(out, -1))

    def _deck_counts(self, ids: torch.Tensor, dm: torch.Tensor) -> torch.Tensor:
        """Copies of every card id in the deck: [B, V_cards] float32 (id 0 = padding counts 0)."""
        cnt = torch.zeros(ids.shape[0], self.card_emb.num_embeddings, dtype=torch.float32, device=ids.device)
        return cnt.scatter_add_(1, ids.long(), dm.to(torch.float32))

    @staticmethod
    def _deck_bag(drow: torch.Tensor, k: torch.Tensor, dm: torch.Tensor) -> torch.Tensor:
        """Count-aware embedding bag of the deck rows: sum_r w_r drow_r with w_r = log(1 + k_r) / k_r, k_r = copies of
        row r's card id in the deck, so every distinct card adds log(1 + copies) x the mean of its rows (identity,
        upgrade, enchantment): absolute counts with diminishing returns per copy, not proportions."""
        k = k.clamp_min(1.0)
        w = torch.where(dm, torch.log1p(k) / k, torch.zeros_like(k))
        return (drow * w.unsqueeze(-1).to(drow.dtype)).sum(1)

    def _deck_stats(self, dk: torch.Tensor, dm: torch.Tensor, counts: torch.Tensor) -> torch.Tensor:
        """[B, DECK_STATS]: log(1 + n), n / 32 (n = deck rows), log(1 + distinct ids), log(1 + upgraded cards), upgraded
        share, log(1 + enchanted cards), log(1 + afflicted cards)."""
        dc = self.spec.cols["deck"]
        n = dm.sum(1).float()
        n_up = ((dk[..., dc["upgrade"]] > 0) & dm).sum(1).float()
        n_en = ((dk[..., dc["enchant_id"]] != 0) & dm).sum(1).float()
        n_af = ((dk[..., dc["affliction_id"]] != 0) & dm).sum(1).float()
        distinct = (counts > 0).sum(1).float()
        return torch.stack([torch.log1p(n), n / 32.0, torch.log1p(distinct), torch.log1p(n_up),
                            n_up / n.clamp_min(1.0), torch.log1p(n_en), torch.log1p(n_af)], -1)

    def encode(self, x: dict[str, torch.Tensor]):
        """-> state [B, s], value [B], candidate logits [B, C] (masked), entity tables for pointer gathers."""
        C = self.spec.cols
        T = self.id_tables()            # card / relic / potion / power tables, once per forward
        gi = x["global_i"]
        B = gi.shape[0]
        gc = self._gi_id_cols
        gnum = torch.cat([symlog(gi[:, self.gi_num_idx].float()), x["global_f"].float()], -1)
        glob_x = torch.cat([
            gnum, self.phase_emb(gi[:, gc["phase"]].clamp_min(0)), self.phase_emb(gi[:, gc["decision_kind"]].clamp_min(0)),
            self.char_emb(gi[:, gc["character"]]), self.act_emb(gi[:, gc["act_id"]]),
            self.encounter_emb(gi[:, gc["boss_id"]]), self.encounter_emb(gi[:, gc["second_boss_id"]]),
            self.prompt_kind_emb(gi[:, gc["prompt_kind"]].clamp_min(0)), self.event_emb(gi[:, gc["event_id"]]),
            self.pile_emb(gi[:, gc["prompt_pile"]].clamp_min(0)), self._emb("relics", gi[:, gc["treasure_relic_id"]], T),
        ], -1)
        fool, v3 = self.inputs_fool, self.inputs_v3
        vf = self.resolved(x) if self.inputs_v4 else None
        v3_g, v3_e = self._v3_extras(x) if v3 else (None, None)
        # extras of the global (player / state) token: the arrows row (zero outlet fool_arrows), then combat_x + the
        # global budget (zero outlet v3_global)
        g_extra = ((self._fool_global(x),) if fool else ()) + ((v3_g,) if v3 else ()) + ((self.v4_global(vf["global"]),) if vf is not None else ())
        glob = self._mlp_plus(self.global_mlp, glob_x, *g_extra) if g_extra else self.global_mlp(glob_x)

        # hand (+ effective numbers)
        v2 = self.inputs_v2
        hand = x["hand"]
        hand_e = self._cards(hand, torch.cat([x["hand_f"], x["hand_dmg"]], -1), T,
                             self._fool_hand(x) if fool else None,
                             self.v4_hand(vf["hand"]) if vf is not None else None)
        hand_m = hand[..., C["hand"]["card_id"]] != 0

        # deck: bag of card embeddings (deck_counts: count-aware bag + count features)
        dk, dc = x["deck"], C["deck"]
        dm = dk[..., dc["card_id"]] != 0
        drow = torch.cat([self._emb("cards", dk[..., dc["card_id"]], T),
                          self.enchant_emb(dk[..., dc["enchant_id"]]),
                          self.affliction_emb(dk[..., dc["affliction_id"]]),
                          symlog(dk[..., dc["upgrade"]].float()).unsqueeze(-1),
                          symlog(dk[..., dc["enchant_amount"]].float()).unsqueeze(-1)], -1)
        deck_cnt = None
        if self.deck_counts:
            ids = dk[..., dc["card_id"]].long()
            deck_cnt = self._deck_counts(ids, dm)                       # [B, V_cards]
            deck = F.relu(self.deck_proj(self._deck_bag(drow, deck_cnt.gather(1, ids), dm))
                          + self.deck_count_proj(self._deck_stats(dk, dm, deck_cnt)))
        else:
            deck = F.relu(self.deck_proj(masked_mean(drow, dm)))
        piles = F.relu(self._piles(x, T))

        rl, rc = x["relics"], C["relics"]
        rel_m = rl[..., rc["relic_id"]] != 0
        rel_e = self._mlp_plus(self.relic_mlp, torch.cat([
            self._emb("relics", rl[..., rc["relic_id"]], T), self.relic_status_emb(rl[..., rc["status"]].clamp(0, self.spec.enums["RelicStatus"] - 1)),
            symlog(self._cols("relic_num", rl).float())], -1), *((self.v4_relic(vf["relic"]),) if vf is not None else ()))
        rel = masked_mean(rel_e, rel_m)

        pt, pc = x["potions"], C["potions"]
        pot_m = pt[..., pc["potion_id"]] != 0
        pot_e = self.potion_mlp(torch.cat([self._emb("potions", pt[..., pc["potion_id"]], T),
                                           self.target_emb(pt[..., pc["target_type"]].clamp_min(0)),
                                           pt[..., pc["usable_now"]].float().unsqueeze(-1)], -1))
        pot = masked_mean(pot_e, pot_m)

        pw, wc = x["powers_player"], C["powers_player"]
        pow_ = masked_mean(self._mlp_plus(self.power_mlp, torch.cat([self._emb("powers", pw[..., wc["power_id"]], T),
                                                     symlog(pw[..., wc["amount"]].float()).unsqueeze(-1),
                                                     pw[..., wc["is_debuff"]].float().unsqueeze(-1)], -1),
                           *((self.v4_power(vf["power"]),) if vf is not None else ())),
                           pw[..., wc["power_id"]] != 0)

        ob, oc = x["orbs"], C["orbs"]
        orbs = masked_mean(self.orb_mlp(torch.cat([self.orb_emb(ob[..., oc["orb_id"]]),
                                                   symlog(self._cols("orb_num", ob).float())], -1)),
                           ob[..., oc["orb_id"]] != 0)

        en, ec = x["enemies"], C["enemies"]
        en_m = en[..., ec["present"]] != 0
        it, ic = x["enemy_intents"], C["enemy_intents"]
        n_int = it.shape[2]
        imask = (torch.arange(n_int, device=it.device).view(1, 1, -1) < en[..., ec["intent_n"]].unsqueeze(-1)).float()
        intents = torch.cat([self.intent_emb(it[..., ic["type"]].clamp_min(0)),
                             symlog(self._cols("intent_num", it).float())], -1)
        intents = (intents * imask.unsqueeze(-1)).flatten(-2)
        ep, epc = x["enemy_powers"], C["enemy_powers"]
        epw = F.relu(self.epower_proj(torch.cat([self._emb("powers", ep[..., epc["power_id"]], T),
                                                 symlog(ep[..., epc["amount"]].float()).unsqueeze(-1)], -1)))
        epm = (ep[..., epc["power_id"]] != 0).unsqueeze(-1).float()
        epw = (epw * epm).sum(2) / epm.sum(2).clamp_min(1.0)
        hpv = self._cols("enemy_hpv", en).float()
        frac = (hpv[..., 0] / hpv[..., 1].clamp_min(1.0)).unsqueeze(-1)
        en_x = torch.cat([self.monster_emb(en[..., ec["monster_id"]]), symlog(hpv), frac,
                          self._cols("enemy_flags", en).float(), intents, epw], -1)
        # extras of each enemy token: enemy_arrows (zero outlet fool_enemy), then the forecast + the enemy's budget
        # (zero outlet v3_enemy)
        e_extra = ((self._fool_enemy(x),) if fool else ()) + ((v3_e,) if v3 else ())
        en_e = self._mlp_plus(self.enemy_mlp, en_x, *e_extra) if e_extra else self.enemy_mlp(en_x)
        enemies = masked_mean(en_e, en_m)

        al, ac = x["allies"], C["allies"]
        allies = masked_mean(self.ally_mlp(torch.cat([self.monster_emb(al[..., ac["monster_id"]]),
                                                      symlog(self._cols("ally_num", al).float()),
                                                      (al[..., ac["hp"]].float() / al[..., ac["max_hp"]].float().clamp_min(1.0)).unsqueeze(-1)], -1)),
                             al[..., ac["present"]] != 0)

        mp, mc = x["map_nodes"], C["map_nodes"]
        R, Cc = mp.shape[1], mp.shape[2]
        rows = self.row_emb.weight.view(1, R, 1, -1).expand(B, R, Cc, -1)
        cols = self.col_emb.weight.view(1, 1, Cc, -1).expand(B, R, Cc, -1)
        node_x = torch.cat([
            self.point_emb(mp[..., mc["point_type"]].clamp_min(0)),
            self._cols("map_flags", mp).float(),
            symlog(mp[..., mc["quest"]].float()).unsqueeze(-1),
            bits(mp[..., mc["child_mask"]], 7), rows, cols], -1)
        if v2:                          # map_routes per node into the node encoder (zero outlet v2_route)
            rt, rtc = x["map_routes"], self.spec.cols["map_routes"]
            rt = torch.stack([rt[..., rtc[k]] for k in ROUTE_COLS], -1).float()
            route_x = torch.cat([symlog(rt), (rt[..., -1:] >= 0).float()], -1)          # [B, R, Cc, N_ROUTE]
            node_e = F.relu(self.node_mlp.l1(node_x) + self.v2_route(route_x.to(node_x.dtype)))
        else:
            node_e = self.node_mlp(node_x)                                  # [B, R, Cc, d]
        node_m = mp[..., mc["point_type"]] != 0
        map_e = F.relu(self.map_proj(masked_mean(node_e.flatten(1, 2), node_m.flatten(1, 2))))
        if v2:                          # the current node's routes (zero outlet v2_route_cur)
            cur = (mp[..., mc["current"]] != 0).unsqueeze(-1).float()       # [B, R, Cc, 1]
            cur_x = torch.cat([(route_x * cur).sum((1, 2)), cur.sum((1, 2)).clamp_max(1.0)], -1)
            map_e = map_e + self.v2_route_cur(cur_x.to(map_e.dtype))
        # Travel A = rank of the destination among legal points sorted by (col, row): column-major order.
        legal_cm = (mp[..., mc["legal_next"]] != 0).transpose(1, 2).reshape(B, R * Cc)
        node_cm = node_e.transpose(1, 2).reshape(B, R * Cc, -1)
        order = torch.argsort((~legal_cm).to(torch.int8), dim=1, stable=True)[:, : self.map_ranks]
        n_legal = legal_cm.sum(1, keepdim=True)
        rank_ok = (torch.arange(self.map_ranks, device=mp.device).view(1, -1) < n_legal).unsqueeze(-1).float()
        ranks = F.relu(self.map_proj(gather_rows(node_cm, order))) * rank_ok

        rw, wcol = x["rewards"], C["rewards"]
        rw_m = rw[..., wcol["reward_type"]] != 0
        item_max = self.item_emb.num_embeddings - 1
        rtype = rw[..., wcol["reward_type"]]
        rw_e = self.reward_mlp(torch.cat([self.reward_type_emb(rtype.clamp_min(0)),
                                          self._item(rw[..., wcol["item_id"]].clamp(0, item_max),
                                                     {k: rtype == v for k, v in getattr(self, "_eff_reward", {}).items()},
                                                     T),
                                          symlog(self._cols("reward_num", rw).float())], -1))
        rewards = masked_mean(rw_e, rw_m)

        cr = x["card_reward"]
        cr_e = self._cards(cr, None, T)
        cr_m = cr[..., C["hand"]["card_id"]] != 0
        card_reward = masked_mean(cr_e, cr_m)
        rc_e = None
        if v2:                          # the rewards screen's offered cards (reward_choices) through the card encoder
            rc = x["reward_choices"]
            rcc = self.spec.cols["reward_choices"]
            alt_id = rc[..., rcc["alt_id"]]
            rc_e = self._cards(rc[..., self._rc_card0:], None, T) + self.v2_rc_alt(torch.cat([
                self.alt_emb(alt_id.clamp(0, self.spec.enums["CardRewardAlt"] - 1)),
                symlog(rc[..., rcc["reward_index"]].float()).unsqueeze(-1),
                symlog(rc[..., rcc["option"]].float()).unsqueeze(-1)], -1))
            rc_m = (rc[..., self._rc_card0 + C["hand"]["card_id"]] != 0) | (alt_id != 0)
            card_reward = card_reward + self.v2_rc_pool(masked_mean(rc_e, rc_m))

        alts = x["card_reward_alts"]
        alt_e = F.relu(self.alt_proj(self.alt_emb(alts.clamp(0, self.spec.enums["CardRewardAlt"] - 1))))
        alt = masked_mean(alt_e, alts != 0)

        sh, sc = x["shop"], C["shop"]
        sh_m = sh[..., sc["category"]] != 0
        shc = sh[..., sc["category"]]
        sh_kinds: dict = {}
        for v, k in getattr(self, "_eff_shop", ()):
            sh_kinds[k] = (sh_kinds[k] | (shc == v)) if k in sh_kinds else (shc == v)
        sh_x = torch.cat([self.shop_cat_emb(shc.clamp(0, self.spec.enums["ShopCategory"] - 1)),
                          self._item(sh[..., sc["item_id"]].clamp(0, item_max), sh_kinds, T),
                          symlog(self._cols("shop_num", sh).float())], -1)
        if v2:                          # shop cards read the card table too (zero outlet v2_shop_card)
            cat = sh[..., sc["category"]]
            is_card = torch.zeros_like(sh_m)
            for k in self._shop_card_cats:
                is_card = is_card | (cat == k)
            ccard = self._emb("cards", sh[..., sc["item_id"]].clamp(0, self.card_emb.num_embeddings - 1), T)
            sh_e = self._mlp_plus(self.shop_mlp, sh_x, self.v2_shop_card(ccard * is_card.unsqueeze(-1).to(ccard.dtype)))
        else:
            sh_e = self.shop_mlp(sh_x)
        shop = masked_mean(sh_e, sh_m)

        rs, rsc = x["rest"], C["rest"]
        rs_m = rs[..., rsc["option_id"]] != 0
        rs_e = self.rest_mlp(torch.cat([self.rest_emb(rs[..., rsc["option_id"]].clamp(0, self.spec.enums["RestOption"] - 1)),
                                        rs[..., rsc["enabled"]].float().unsqueeze(-1)], -1))
        rest = masked_mean(rs_e, rs_m)

        ev, evc = x["event_options"], C["event_options"]
        n_ev = gi[:, C["global_i"]["event_option_n"]]
        ev_m = torch.arange(ev.shape[1], device=ev.device).view(1, -1) < n_ev.unsqueeze(-1)
        ev_x = torch.cat([self.hash_emb(torch.remainder(ev[..., evc["key_hash"]], HASH_BUCKETS)),
                          self._emb("relics", ev[..., evc["relic_id"]].clamp(0, self.relic_emb.num_embeddings - 1), T),
                          self._cols("event_flags", ev).float(),
                          symlog(ev[..., evc["ordinal"]].float()).unsqueeze(-1),
                          ev_m.float().unsqueeze(-1)], -1)
        if v2:                          # the numbers and items on the option's button (zero outlet v2_event)
            ev_e = self._mlp_plus(self.event_mlp, ev_x, self._event_extra(x, T, ev_m))
        else:
            ev_e = self.event_mlp(ev_x)
        events = masked_mean(ev_e, ev_m)

        po, poc = x["prompt_options"], C["prompt_options"]
        n_po = gi[:, C["global_i"]["prompt_option_n"]]
        po_m = torch.arange(po.shape[1], device=po.device).view(1, -1) < n_po.unsqueeze(-1)
        kind = po[..., poc["kind_of_item"]].clamp(0, self.spec.enums["PromptItemKind"] - 1)
        iid = po[..., poc["item_id"]]
        is_card, is_relic, is_potion = kind == self._pik_card, kind == self._pik_relic, kind == self._pik_potion
        other = ~(is_card | is_relic | is_potion)
        card32 = self.card32(self._table("cards", T))                   # [V_cards, 32]
        item = torch.where(other.unsqueeze(-1), self.hash_emb(torch.remainder(iid, HASH_BUCKETS)),
                           self._item(iid.clamp(0, self.item_emb.num_embeddings - 1),
                                      {"relics": is_relic, "potions": is_potion}, T))
        # F.embedding, not card32[...]: the gradient of an advanced-indexing read is an index_put_ with accumulate,
        # which CUDA runs as a sort + one serial pass per run of equal indices (indexing_backward_kernel): with
        # most rows at id 0 (no prompt / not a card) that pass was ~half of the A100 update. The embedding backward
        # (embedding_dense_backward: segmented reduction, float accumulation) computes the same gradient.
        item = torch.where(is_card.unsqueeze(-1), F.embedding(iid.clamp(0, card32.shape[0] - 1).long(), card32), item)
        po_e = self.prompt_mlp(torch.cat([item, self.pitem_emb(kind), symlog(self._cols("prompt_num", po).float()),
                                          (po[..., poc["picked"]] > 0).float().unsqueeze(-1)], -1))
        prompt = masked_mean(po_e, po_m)

        pooled = [glob, hand_e.mul(hand_m.unsqueeze(-1)).sum(1) / hand_m.sum(1, keepdim=True).clamp_min(1),
                  deck, piles, rel, pot, pow_, orbs, enemies, allies, map_e, rewards, card_reward, alt, shop, rest,
                  events + prompt]
        if self.depth > 0:
            state, hand_e, en_e, pot_e = self._trunk(pooled, hand_e, hand_m, en_e, en_m, pot_e, pot_m)
        else:
            state = self.state_mlp(torch.cat(pooled, -1))
        tables = {"hand": hand_e, "enemies": en_e, "potions": pot_e,
                  "bank": torch.cat([torch.zeros(B, 1, self.d, device=gi.device, dtype=hand_e.dtype), ranks, rw_e, cr_e,
                                     alt_e, sh_e, rs_e, ev_e, po_e], 1)}
        if deck_cnt is not None:
            tables["deck_counts"] = deck_cnt
        tables["card_table"] = self._table("cards", T)
        if v2:
            tables.update(rc=rc_e, drow=drow, deck_m=dm)
        if self.cand_synergy:
            tables.update(drow=drow, deck_m=dm, rel_e=rel_e, rel_m=rel_m)
        tables["v4"] = vf
        return state, tables

    def _trunk(self, pooled, hand_e, hand_m, en_e, en_m, pot_e, pot_m):
        """Transformer over [17 table tokens | hand rows | enemy rows | potion rows] -> state and contextualised rows."""
        B = hand_e.shape[0]
        H, E, P = hand_e.shape[1], en_e.shape[1], pot_e.shape[1]
        dev = hand_e.device
        tt = self.tok_type
        # slot embeddings read as weight rows (= embedding(arange): same values and gradients, no lookup / scatter;
        # the lookup form gets a wrong compiled backward on the MPS inductor backend, torch 2.15)
        seq = torch.cat([torch.stack(pooled, 1) + tt[:N_TABLES],
                         hand_e + tt[N_TABLES] + self.hand_pos.weight[:H],
                         en_e + tt[N_TABLES + 1] + self.enemy_pos.weight[:E],
                         pot_e + tt[N_TABLES + 2] + self.potion_pos.weight[:P]], 1)
        keep = torch.cat([torch.ones(B, N_TABLES, dtype=torch.bool, device=dev), hand_m, en_m, pot_m], 1)
        h = seq
        ckpt = self.grad_ckpt and self.training and torch.is_grad_enabled()
        for blk in self.blocks:
            h = checkpoint(blk, h, keep, use_reentrant=False) if ckpt else blk(h, keep)
        h = self.trunk_ln(h)
        o = N_TABLES
        state = self.state_mlp(torch.cat([h[:, 0], masked_mean(h, keep)], -1))
        return state, h[:, o:o + H], h[:, o + H:o + H + E], h[:, o + H + E:]

    def forward(self, x: dict[str, torch.Tensor], aux: bool = False):
        """-> (logits [B, C] float32, masked to j < cand_n (and, with mask_drop_potion, the removed DiscardPotion rows),
        value [B] float32); with `aux` (a model with aux_heads) also the heads' logits {"win_logit": [B],
        "combat_logit": [B]} float32 (sts2train.heads: win_prob = sigmoid(win_logit), combat_hp_pred =
        sigmoid(combat_logit))."""
        if aux and not self.aux_heads:
            raise ValueError("forward(aux=True) needs a model built with aux_heads=True")
        state, tables = self.encode(x)
        value = self.value_head(state).squeeze(-1)
        cand, cc = x["cand"], self.spec.cols["cand"]
        Cn = cand.shape[1]
        kind = cand[..., cc["kind"]].clamp(0, self.kind_off.shape[0] - 1).long()

        def ptr(table, col):
            i = cand[..., cc[col]].long()
            ok = (i >= 0) & (i < table.shape[1])
            return gather_rows(table, torch.where(ok, i, torch.zeros_like(i))) * ok.unsqueeze(-1).to(table.dtype), ok

        hand_p, hand_ok = ptr(self.c_hand(tables["hand"]), "hand_slot")
        tgt_p, tgt_ok = ptr(self.c_tgt(tables["enemies"]), "target_slot")
        pot_p, pot_ok = ptr(self.c_pot(tables["potions"]), "potion_slot")
        oi = cand[..., cc["option_index"]].long()
        off = self.kind_off[kind]
        bank = self.c_opt(tables["bank"])
        n_prompt = bank.shape[1] - self._prompt_offset
        size = torch.where(self.kind_prompt[kind], torch.full_like(off, n_prompt), self.kind_size[kind])
        opt_ok = (off > 0) & (oi >= 0) & (oi < size)
        opt_p = gather_rows(bank, torch.where(opt_ok, off + oi, torch.zeros_like(oi))) * opt_ok.unsqueeze(-1).to(bank.dtype)
        cid = cand[..., cc["card_id"]].clamp(0, self.card_emb.num_embeddings - 1).long()
        card_t = self.c_card(tables["card_table"])                      # [V_cards, d]
        # (F.embedding read: see card32)
        num = torch.stack([symlog(cand[..., cc["A"]].float()), symlog(cand[..., cc["B"]].float()),
                           hand_ok.float(), tgt_ok.float(), pot_ok.float(), opt_ok.float()], -1)
        pre = self.c_kind(kind) + self.c_num(num) + hand_p + tgt_p + pot_p + opt_p + F.embedding(cid, card_t) \
            + self.c_state(state).unsqueeze(1)
        if self.deck_counts:        # copies of the candidate's card (picked / bought / selected / played) in the deck
            pre = pre + self.c_copies(torch.log1p(tables["deck_counts"].gather(1, cid)).unsqueeze(-1))
        if self.inputs_v2:          # reward_choices / deck-row pointers (zero outlets)
            pre = pre + self._v2_cand(cand, kind, tables)
        if self.inputs_v3:          # per (hand card, target) kill features (zero outlet v3_pair)
            pre = pre + self.v3_pair(derived.pair_features(x, self.spec.cols, self._v3_target_all).to(pre.dtype))
        if self.inputs_v4:
            pre = pre + self.v4_pair(tables["v4"]["pair"]).to(pre.dtype)
            pre = pre + self.v4_offer_pair(tables["v4"]["offer"]).to(pre.dtype)
        valid = torch.arange(Cn, device=cand.device).view(1, -1) < x["cand_n"].view(-1, 1)
        if self.mask_drop_potion:       # --mask-drop-potion: the removed DiscardPotion rows join the illegal ones
            valid = valid & ~self.drop_potion_masked(x, valid)[0]
        h1 = F.relu(pre)
        if self.cand_synergy:
            h1 = self.cand_syn(h1, valid, tables["drow"], tables["deck_m"], tables["rel_e"], tables["rel_m"])
        h2 = F.relu(self.c_l2(h1))
        logits = (h2 * self.q_state(state).unsqueeze(1)).sum(-1) / math.sqrt(self.d) + self.c_bias(h2).squeeze(-1)
        logits = logits.float().masked_fill(~valid, NEG)          # float32 even under autocast
        if aux:
            return logits, value.float(), {"win_logit": self.win_head(state).squeeze(-1).float(),
                                           "combat_logit": self.combat_head(state).squeeze(-1).float()}
        return logits, value.float()

    @property
    def arch(self) -> dict:
        """Size knobs + the MODEL_FLAGS that are on (a model without them reports exactly the five knobs)."""
        a = {"d": self.d, "s": self.s, "depth": self.depth, "heads": self.heads, "ff_mult": self.ff_mult}
        a.update({k: True for k in MODEL_FLAGS if getattr(self, k)})
        return a


def param_count(m: nn.Module) -> int:
    return sum(p.numel() for p in m.parameters())


# Embedding tables sized by a vocabulary list (features.MODEL_VOCABS, "card_vars") -> their modules. A list that only
# appended ids (pinned prefix, features._vocab_widening) widens these tables like an enum (old rows kept, new rows zero);
# item_emb is sized max(cards, relics, potions).
VOCAB_EMBEDDINGS = {
    "cards": ("card_emb", "item_emb"), "relics": ("relic_emb", "item_emb"), "potions": ("potion_emb", "item_emb"),
    "powers": ("power_emb",), "monsters": ("monster_emb",), "encounters": ("encounter_emb",), "events": ("event_emb",),
    "orbs": ("orb_emb",), "enchantments": ("enchant_emb",), "afflictions": ("affliction_emb",), "acts": ("act_emb",),
    "characters": ("char_emb",), "card_vars": ("var_emb",),
}


def widened_tensors(widened) -> list[str]:
    """state_dict keys of the embedding tables of the `widened` enums / vocabulary lists (names, taken in sorted order;
    each table once)."""
    out: list[str] = []
    for k in sorted(widened):
        for m in (ENUM_EMBEDDINGS.get(k) or VOCAB_EMBEDDINGS[k]):
            if f"{m}.weight" not in out:
                out.append(f"{m}.weight")
    return out


def widen_state_dict(state: dict, model: nn.Module, widened) -> dict:
    """A checkpoint's model `state` for `model`, whose embedded enums `widened` (names; features.check_spec_compat
    "widened") gained members at their end: each of their embedding tables keeps the checkpoint's rows and gets zero
    rows for the new members. Every other tensor is passed through unchanged, so a strict load_state_dict still fails
    on any other shape difference."""
    out = dict(state)
    want = model.state_dict()
    for key in widened_tensors(widened):
        old, new = state[key], want[key]
        if old.dim() != 2 or old.shape[1] != new.shape[1] or old.shape[0] > new.shape[0]:
            raise ValueError(f"{key}: the checkpoint's {tuple(old.shape)} table cannot widen to {tuple(new.shape)}")
        w = old.new_zeros(new.shape)
        w[: old.shape[0]] = old
        out[key] = w
    # effect descriptor tables (buffers, rows = vocabulary ids): the checkpoint's rows kept, the new ids' rows taken from
    # `model` as built (the library's current tables)
    for k in sorted(set(widened) & set(EFFECT_KINDS)):
        for key in (f"eff_rows_{k}", f"eff_text_{k}"):
            if key not in state:
                continue
            old, new = state[key], want[key]
            if old.dim() != 2 or old.shape[1] != new.shape[1] or old.shape[0] > new.shape[0]:
                raise ValueError(f"{key}: the checkpoint's {tuple(old.shape)} table cannot widen to {tuple(new.shape)}")
            w = new.detach().clone().cpu().to(old.dtype)
            w[: old.shape[0]] = old
            out[key] = w
    return out


FLOAT_BUFFERS = ("global_f", "hand_f", "hand_dmg")


def synthetic_batch(spec: ModelSpec, batch: int, rows: int = 64,
                    buffers: tuple[str, ...] = USED_BUFFERS) -> dict[str, torch.Tensor]:
    """Zero-filled model inputs of the worst-case width (`rows` candidate and prompt-option rows), CPU. `buffers`: the
    buffers to make (a model's `input_buffers`)."""
    x = {}
    for name in buffers:
        shape = list(spec.shapes[name])
        if name in ROW_TRUNCATED:
            shape[0] = min(shape[0], rows)
        x[name] = torch.zeros((batch, *shape), dtype=torch.float32 if name in FLOAT_BUFFERS else torch.int32)
    x["cand_n"][:] = x["cand"].shape[1]
    x["global_i"][:, spec.cols["global_i"]["prompt_option_n"]] = x["prompt_options"].shape[1]
    return x


def activation_bytes_per_sample(model: nn.Module, spec: ModelSpec, rows: int = 64, batch: int = 2) -> float:
    """Bytes autograd saves for backward per training sample (float32, worst-case candidate / prompt widths),
    measured with saved-tensor hooks on a tiny synthetic batch on the CPU (each storage counted once, parameters
    excluded). One minibatch needs about `minibatch x this`; the backward pass peaks somewhat higher."""
    x = synthetic_batch(spec, batch, rows, getattr(model, "input_buffers", USED_BUFFERS))
    params = {p.untyped_storage().data_ptr() for p in model.parameters()}
    seen: set[int] = set()
    total = 0

    def pack(t):
        nonlocal total
        st = t.untyped_storage()
        ptr = st.data_ptr()
        if ptr not in params and ptr not in seen:
            seen.add(ptr)
            total += st.nbytes()
        return t

    dev = next(model.parameters()).device
    with torch.enable_grad(), torch.autograd.graph.saved_tensors_hooks(pack, lambda t: t):
        model({k: v.to(dev) for k, v in x.items()})
    return total / batch


def arch_of(config: dict | None) -> dict:
    """The architecture kwargs of ``Policy`` from a (checkpoint) arch / config; missing size keys = the smoke model,
    missing MODEL_FLAGS = off."""
    config = config or {}
    out = {k: int(config.get(k, ARCH_DEFAULTS[k])) for k in ARCH_KEYS}
    out.update({k: bool(config.get(k, False)) for k in MODEL_FLAGS})
    return out


def model_arch(cfg) -> dict:
    """``Policy`` kwargs of a TrainConfig: the size knobs plus the MODEL_FLAGS that are on (the record config.json and
    the log line show)."""
    a = {k: getattr(cfg, k) for k in ARCH_KEYS}
    a.update({k: True for k in MODEL_FLAGS if getattr(cfg, k, False)})
    return a


# ------------------------------------------------------------------------------------------------ transplant (v1 -> v2)


def v2_parameter_names(model: Policy) -> list[str]:
    """state_dict keys of the parameters model inputs version 2 adds (the `v2_*` modules)."""
    return [k for k in model.state_dict() if k.startswith("v2_")]


def transplant_state_dict(old_state: dict, model: Policy) -> tuple[dict, dict]:
    """A version-1 model state (a checkpoint's "model") for `model` (inputs_v2 on, same size knobs and other flags):
    every old tensor copied unchanged, every new tensor (`v2_parameter_names`) taken from `model` as built, i.e. the
    zero outlets (`V2_OUTLETS`) and the inner encoder's init. Refused (ValueError) when the old state is not exactly
    `model`'s version-1 part (a missing or extra key, a shape difference) or `model`'s outlets are not zero.
    -> (state for `model.load_state_dict(strict=True)`, record {"copied", "new", "new_params", "outlets"})."""
    if not getattr(model, "inputs_v2", False):
        raise ValueError("transplant_state_dict: the target model is not built with inputs_v2")
    if any(k.startswith("v2_") for k in old_state):
        raise ValueError("transplant_state_dict: the checkpoint already has model inputs version 2")
    want = model.state_dict()
    new = v2_parameter_names(model)
    extra = sorted(set(old_state) - set(want))
    lacking = sorted(set(want) - set(old_state) - set(new))
    shape = [k for k in old_state if k in want and tuple(old_state[k].shape) != tuple(want[k].shape)]
    if extra or lacking or shape:
        raise ValueError(f"transplant_state_dict: the checkpoint is not this model's version-1 part (extra {extra[:6]}, "
                         f"missing {lacking[:6]}, shape differs {shape[:6]}); build the target with the checkpoint's "
                         "size knobs and flags")
    for name in V2_OUTLETS:
        if bool(want[f"{name}.weight"].abs().max() != 0):
            raise ValueError(f"transplant_state_dict: outlet {name} is not zero")
    out = {k: (old_state[k] if k in old_state else want[k].detach().clone().cpu()) for k in want}
    rec = {"copied": len(old_state), "new": new, "new_params": int(sum(want[k].numel() for k in new)),
           "outlets": list(V2_OUTLETS)}
    return out, rec


def transplant_optimizer_state(opt_state: dict, old_names: list[str], new_names: list[str]) -> dict:
    """An Adam state_dict over `old_names` (the version-1 model's named_parameters order, one parameter group, as
    `ppo.train` builds it) re-indexed for `new_names` (the version-2 model's): every old parameter keeps its moments
    and step; the new parameters get no state (Adam starts them fresh: zero moments, step 0, at their first update)."""
    groups = opt_state.get("param_groups") or []
    if len(groups) != 1 or list(groups[0]["params"]) != list(range(len(old_names))):
        raise ValueError("transplant_optimizer_state: expected one parameter group over all model parameters")
    if [n for n in new_names if n in old_names] != list(old_names):
        raise ValueError("transplant_optimizer_state: the old parameters are not in the same order in the new model")
    pos = {n: i for i, n in enumerate(new_names)}
    state = {pos[old_names[i]]: v for i, v in opt_state.get("state", {}).items()}
    g = dict(groups[0])
    g["params"] = list(range(len(new_names)))
    return {"state": state, "param_groups": [g]}


# ------------------------------------------------------------------------------------------------ transplant (+ effects)


def effects_state_names(model: Policy) -> list[str]:
    """state_dict keys the effect descriptors add (encoder, outlets, table buffers)."""
    return [k for k in model.state_dict() if k.startswith("eff_")]


def transplant_effects_state_dict(old_state: dict, model: Policy) -> tuple[dict, dict]:
    """A model state without effect descriptors (a checkpoint's "model") for `model` (inputs_effects on, otherwise the
    same size knobs and flags): every old tensor copied unchanged, every new one (`effects_state_names`) taken from
    `model` as built: the zero outlets (`EFFECT_OUTLETS`), the encoder's init and the descriptor tables. Refused
    (ValueError) when the old state is not exactly `model` without its effects part, or an outlet is not zero.
    -> (state for `model.load_state_dict(strict=True)`, record {"copied", "new", "new_params", "outlets", "tables"})."""
    if not getattr(model, "inputs_effects", False):
        raise ValueError("transplant_effects_state_dict: the target model is not built with inputs_effects")
    if any(k.startswith("eff_") for k in old_state):
        raise ValueError("transplant_effects_state_dict: the checkpoint already reads effect descriptors")
    want = model.state_dict()
    new = effects_state_names(model)
    extra = sorted(set(old_state) - set(want))
    lacking = sorted(set(want) - set(old_state) - set(new))
    shape = [k for k in old_state if k in want and tuple(old_state[k].shape) != tuple(want[k].shape)]
    if extra or lacking or shape:
        raise ValueError(f"transplant_effects_state_dict: the checkpoint is not this model without effect descriptors "
                         f"(extra {extra[:6]}, missing {lacking[:6]}, shape differs {shape[:6]}); build the target with "
                         "the checkpoint's size knobs and flags")
    for name in EFFECT_OUTLETS:
        if bool(want[f"{name}.weight"].abs().max() != 0):
            raise ValueError(f"transplant_effects_state_dict: outlet {name} is not zero")
    out = {k: (old_state[k] if k in old_state else want[k].detach().clone().cpu()) for k in want}
    params = {n for n, _ in model.named_parameters()}
    rec = {"copied": len(old_state), "new": new, "new_params": int(sum(want[k].numel() for k in new if k in params)),
           "outlets": list(EFFECT_OUTLETS), "tables": {k: dict(v) for k, v in model.spec.effects["kinds"].items()}}
    return out, rec


# ------------------------------------------------------------------------------------------------ transplant (+ Fool)


def fool_state_names(model: Policy) -> list[str]:
    """state_dict keys the inputs for the Fool add (the outlets)."""
    return [k for k in model.state_dict() if k.split(".")[0] in FOOL_OUTLETS]


def transplant_fool_state_dict(old_state: dict, model: Policy) -> tuple[dict, dict]:
    """A model state without the Fool inputs (a checkpoint's "model") for `model` (inputs_fool on, otherwise the same
    size knobs and flags): every old tensor copied unchanged, the new ones (`fool_state_names`: the zero outlets
    `FOOL_OUTLETS`) taken from `model` as built. Refused (ValueError) when the old state is not exactly `model` without
    its Fool part, or an outlet is not zero. -> (state for `model.load_state_dict(strict=True)`, record)."""
    if not getattr(model, "inputs_fool", False):
        raise ValueError("transplant_fool_state_dict: the target model is not built with inputs_fool")
    if any(k.split(".")[0] in FOOL_OUTLETS for k in old_state):
        raise ValueError("transplant_fool_state_dict: the checkpoint already reads the Fool inputs")
    want = model.state_dict()
    new = fool_state_names(model)
    extra = sorted(set(old_state) - set(want))
    lacking = sorted(set(want) - set(old_state) - set(new))
    shape = [k for k in old_state if k in want and tuple(old_state[k].shape) != tuple(want[k].shape)]
    if extra or lacking or shape:
        raise ValueError(f"transplant_fool_state_dict: the checkpoint is not this model without the Fool inputs "
                         f"(extra {extra[:6]}, missing {lacking[:6]}, shape differs {shape[:6]}); build the target with "
                         "the checkpoint's size knobs and flags")
    for name in FOOL_OUTLETS:
        if bool(want[f"{name}.weight"].abs().max() != 0):
            raise ValueError(f"transplant_fool_state_dict: outlet {name} is not zero")
    out = {k: (old_state[k] if k in old_state else want[k].detach().clone().cpu()) for k in want}
    rec = {"copied": len(old_state), "new": new, "new_params": int(sum(want[k].numel() for k in new)),
           "outlets": list(FOOL_OUTLETS)}
    return out, rec


# ------------------------------------------------------------------------------------------------ transplant (+ v3)


def v3_state_names(model: Policy) -> list[str]:
    """state_dict keys inputs v3 add (the outlets)."""
    return [k for k in model.state_dict() if k.split(".")[0] in V3_OUTLETS]


def transplant_v3_state_dict(old_state: dict, model: Policy) -> tuple[dict, dict]:
    """A model state without inputs v3 (a checkpoint's "model") for `model` (inputs_v3 on, otherwise the same size knobs
    and flags): every old tensor copied unchanged, the new ones (`v3_state_names`: the zero outlets `V3_OUTLETS`) taken
    from `model` as built. Refused (ValueError) when the old state is not exactly `model` without its v3 part, or an
    outlet is not zero. -> (state for `model.load_state_dict(strict=True)`, record)."""
    if not getattr(model, "inputs_v3", False):
        raise ValueError("transplant_v3_state_dict: the target model is not built with inputs_v3")
    if any(k.split(".")[0] in V3_OUTLETS for k in old_state):
        raise ValueError("transplant_v3_state_dict: the checkpoint already reads inputs v3")
    want = model.state_dict()
    new = v3_state_names(model)
    extra = sorted(set(old_state) - set(want))
    lacking = sorted(set(want) - set(old_state) - set(new))
    shape = [k for k in old_state if k in want and tuple(old_state[k].shape) != tuple(want[k].shape)]
    if extra or lacking or shape:
        raise ValueError(f"transplant_v3_state_dict: the checkpoint is not this model without inputs v3 "
                         f"(extra {extra[:6]}, missing {lacking[:6]}, shape differs {shape[:6]}); build the target with "
                         "the checkpoint's size knobs and flags")
    for name in V3_OUTLETS:
        if bool(want[f"{name}.weight"].abs().max() != 0):
            raise ValueError(f"transplant_v3_state_dict: outlet {name} is not zero")
    out = {k: (old_state[k] if k in old_state else want[k].detach().clone().cpu()) for k in want}
    rec = {"copied": len(old_state), "new": new, "new_params": int(sum(want[k].numel() for k in new)),
           "outlets": list(V3_OUTLETS)}
    return out, rec


def v4_state_names(model: Policy) -> list[str]:
    """state_dict keys inputs v4 add (the outlets)."""
    return [k for k in model.state_dict() if k.split(".")[0] in V4_OUTLETS or k.startswith("resolved.")]


def transplant_v4_state_dict(old_state: dict, model: Policy) -> tuple[dict, dict]:
    """A model state without inputs v4 (a checkpoint's "model") for `model` (inputs_v4 on, otherwise the same size knobs
    and flags): every old tensor copied unchanged, the new ones (`v4_state_names`: the zero outlets `V4_OUTLETS`) taken
    from `model` as built. Refused (ValueError) when the old state is not exactly `model` without its v4 part, or an
    outlet is not zero. -> (state for `model.load_state_dict(strict=True)`, record)."""
    if not getattr(model, "inputs_v4", False):
        raise ValueError("transplant_v4_state_dict: the target model is not built with inputs_v4")
    if any(k.split(".")[0] in V4_OUTLETS for k in old_state):
        raise ValueError("transplant_v4_state_dict: the checkpoint already reads inputs v4")
    want = model.state_dict()
    new = v4_state_names(model)
    extra = sorted(set(old_state) - set(want))
    lacking = sorted(set(want) - set(old_state) - set(new))
    shape = [k for k in old_state if k in want and tuple(old_state[k].shape) != tuple(want[k].shape)]
    if extra or lacking or shape:
        raise ValueError(f"transplant_v4_state_dict: the checkpoint is not this model without inputs v4 "
                         f"(extra {extra[:6]}, missing {lacking[:6]}, shape differs {shape[:6]}); build the target with "
                         "the checkpoint's size knobs and flags")
    for name in V4_OUTLETS:
        if bool(want[f"{name}.weight"].abs().max() != 0):
            raise ValueError(f"transplant_v4_state_dict: outlet {name} is not zero")
    out = {k: (old_state[k] if k in old_state else want[k].detach().clone().cpu()) for k in want}
    rec = {"copied": len(old_state), "new": new, "new_params": int(sum(want[k].numel() for k in new if k.endswith(".weight"))),
           "outlets": list(V4_OUTLETS)}
    return out, rec


def cand_synergy_state_names(model: Policy) -> list[str]:
    """state_dict keys added by cand_synergy (CandSynergyBlock)."""
    return [k for k in model.state_dict() if k.startswith("cand_syn.")]


def transplant_cand_synergy_state_dict(old_state: dict, model: Policy) -> tuple[dict, dict]:
    """Zero-diff function-preserving expansion adding CandSynergyBlock onto any trained Policy checkpoint."""
    if not getattr(model, "cand_synergy", False):
        raise ValueError("transplant_cand_synergy_state_dict: target model does not have cand_synergy=True")
    if any(k.startswith("cand_syn.") for k in old_state):
        raise ValueError("transplant_cand_synergy_state_dict: checkpoint already has cand_synergy")
    want = model.state_dict()
    new = cand_synergy_state_names(model)
    extra = sorted(set(old_state) - set(want))
    lacking = sorted(set(want) - set(old_state) - set(new))
    shape = [k for k in old_state if k in want and tuple(old_state[k].shape) != tuple(want[k].shape)]
    if extra or lacking or shape:
        raise ValueError(f"transplant_cand_synergy_state_dict mismatch: extra={extra[:6]} lacking={lacking[:6]} shape={shape[:6]}")
    for k in ("cand_syn.out1.weight", "cand_syn.out1.bias", "cand_syn.out2.weight", "cand_syn.out2.bias"):
        if bool(want[k].abs().max() != 0):
            raise ValueError(f"transplant_cand_synergy_state_dict: {k} is not zero")
    out = {k: (old_state[k] if k in old_state else want[k].detach().clone().cpu()) for k in want}
    rec = {"copied": len(old_state), "new": new, "new_params": int(sum(want[k].numel() for k in new))}
    return out, rec
