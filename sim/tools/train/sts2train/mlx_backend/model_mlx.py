"""Pure MLX port of sts2train.model.Policy (all MODEL_FLAGS, CandSynergyBlock, mask_drop_potion, bf16).

Designed for maximum `mx.compile` Metal kernel fusion on Apple Silicon (M5 Pro / M4 / M3):
  - Exact 1-to-1 parameter key parity with PyTorch `Policy` (bijective `.pt` checkpoint bridge).
  - Non-trainable lookup buffers isolated in plain `_Bufs` container (never appear in `parameters()`).
  - Zero-sync forward (`deck` / `relics` / `cand` / `prompt_options` pre-bucketed on CPU).
  - Optional precomputed `eff_res` cache for rollout & eval (eliminates 64x redundant EffectEncoder calls).
  - Optional `bf16` compute (matmul + `mx.fast.scaled_dot_product_attention` in bfloat16; master weights,
    LayerNorm, symlog, logits, value, and aux heads in float32 — matching PyTorch `torch.autocast(..., bfloat16)`).
"""

from __future__ import annotations

import math
import numpy as np
import mlx.core as mx
import mlx.nn as nn

from ..effects import D_E, EFFECT_KINDS, fit, load_tables, same_layout
from ..features import ModelSpec, input_buffers
from ..model import (
    COL_GROUPS,
    CS_KW_BITS,
    CS_NUM,
    DECK_ROW,
    DECK_STATS,
    EFFECT_OUTLETS,
    EV_NUM,
    FOOL_ARROW_COLS,
    FOOL_OUTLETS,
    FOOL_TAG_BITS,
    HASH_BUCKETS,
    ID_EMBEDDINGS,
    ITEM_KINDS,
    ITEM_KINDS_EFF,
    MODEL_FLAGS,
    N_ROUTE,
    N_TABLES,
    NEG,
    PILE_STATS,
    REWARD_ITEM_KINDS,
    ROUTE_COLS,
    SHOP_CATEGORY_NAMES,
    SHOP_ITEM_KINDS,
    V2_OUTLETS,
    V3_COMBAT,
    V3_COMBAT_X_COLS,
    V3_ENEMY_X,
    V3_OUTLETS,
    V3_STEPS,
    V4_OUTLETS,
    Policy as TorchPolicy,
)
from . import derived_mlx
from .effects_mlx import EffectEncoderMLX, Seq2, _Bufs, _lin
from .resolved_mlx import ResolvedMLX


def symlog(x: mx.array) -> mx.array:
    return mx.sign(x) * mx.log1p(mx.abs(x))


def masked_mean(x: mx.array, mask: mx.array) -> mx.array:
    m = mx.expand_dims(mask, -1).astype(x.dtype)
    return (x * m).sum(axis=1) / mx.maximum(m.sum(axis=1), 1.0)


def gather_rows(table: mx.array, idx: mx.array) -> mx.array:
    idx_i = idx.astype(mx.int32)
    idx_exp = mx.broadcast_to(mx.expand_dims(idx_i, -1), (*idx_i.shape, table.shape[-1]))
    return mx.take_along_axis(table, idx_exp, axis=1)


def bits(x: mx.array, n: int, shifts: mx.array) -> mx.array:
    return ((mx.expand_dims(x.astype(mx.int32), -1) >> shifts) & 1).astype(mx.float32)


def _one_hot(idx: mx.array, n: int) -> mx.array:
    return (mx.expand_dims(idx.astype(mx.int32), -1) == mx.arange(n, dtype=mx.int32)).astype(mx.float32)


class PadEmbedding(nn.Module):
    """Embedding with exact PyTorch `padding_idx=0` forward & backward semantics.

    Forward reads the exact `self.weight[0]` (matching PyTorch `F.embedding(..., padding_idx=0)`),
    while `mx.stop_gradient(self.weight[:1])` zeroes row-0 gradients through indexed lookups
    (while still allowing direct table reads like `card_table` / `refs` to match PyTorch identically).
    """

    def __init__(self, num_embeddings: int, dims: int):
        super().__init__()
        self.weight = mx.zeros((num_embeddings, dims), dtype=mx.float32)
        self._num_embeddings = num_embeddings
        self._dims = dims

    def __call__(self, ids: mx.array) -> mx.array:
        w = mx.concatenate([mx.stop_gradient(self.weight[:1]), self.weight[1:]], axis=0)
        return w[ids.astype(mx.int32)]


class RowMLP(nn.Module):
    def __init__(self, d_in: int, d: int):
        super().__init__()
        self.l1 = nn.Linear(d_in, d)
        self.l2 = nn.Linear(d, d)

    def __call__(self, x: mx.array, bf16: bool = False) -> mx.array:
        return nn.relu(_lin(self.l2, nn.relu(_lin(self.l1, x, bf16)), bf16))

    def plus(self, x: mx.array, extras: tuple[mx.array, ...], bf16: bool = False) -> mx.array:
        pre = _lin(self.l1, x, bf16)
        for e in extras:
            pre = pre + e
        return nn.relu(_lin(self.l2, nn.relu(pre), bf16))


class RowLin(nn.Module):
    def __init__(self, d_in: int, d: int):
        super().__init__()
        self.l1 = nn.Linear(d_in, d)

    def __call__(self, x: mx.array, bf16: bool = False) -> mx.array:
        return nn.relu(_lin(self.l1, x, bf16))


class BlockMLX(nn.Module):
    """Pre-LayerNorm transformer block using `mx.fast.layer_norm` + `mx.fast.scaled_dot_product_attention`."""

    def __init__(self, d: int, heads: int, ff_mult: int):
        super().__init__()
        if d % heads:
            raise ValueError(f"d_model {d} is not divisible by heads {heads}")
        self._h = heads
        self._hd = d // heads
        self._scale = 1.0 / math.sqrt(self._hd)
        self.ln1 = nn.LayerNorm(d, eps=1e-5)
        self.qkv = nn.Linear(d, 3 * d)
        self.proj = nn.Linear(d, d)
        self.ln2 = nn.LayerNorm(d, eps=1e-5)
        self.ff1 = nn.Linear(d, ff_mult * d)
        self.ff2 = nn.Linear(ff_mult * d, d)

    def __call__(self, x: mx.array, keep_mask: mx.array, bf16: bool = False) -> mx.array:
        B, T, d = x.shape
        if bf16:
            xb = x if x.dtype == mx.bfloat16 else x.astype(mx.bfloat16)
            h1 = mx.fast.layer_norm(xb, self.ln1.weight.astype(mx.bfloat16), self.ln1.bias.astype(mx.bfloat16), 1e-5)
            qkv = h1 @ self.qkv.weight.astype(mx.bfloat16).T + self.qkv.bias.astype(mx.bfloat16)
            qkv = qkv.reshape(B, T, 3, self._h, self._hd)
            q = mx.transpose(qkv[:, :, 0], (0, 2, 1, 3))
            k = mx.transpose(qkv[:, :, 1], (0, 2, 1, 3))
            v = mx.transpose(qkv[:, :, 2], (0, 2, 1, 3))
            a = mx.fast.scaled_dot_product_attention(q, k, v, scale=self._scale, mask=keep_mask)
            a = mx.transpose(a, (0, 2, 1, 3)).reshape(B, T, d)
            xb = xb + (a @ self.proj.weight.astype(mx.bfloat16).T + self.proj.bias.astype(mx.bfloat16))
            h2 = mx.fast.layer_norm(xb, self.ln2.weight.astype(mx.bfloat16), self.ln2.bias.astype(mx.bfloat16), 1e-5)
            ff = nn.gelu(h2 @ self.ff1.weight.astype(mx.bfloat16).T + self.ff1.bias.astype(mx.bfloat16))
            return xb + (ff @ self.ff2.weight.astype(mx.bfloat16).T + self.ff2.bias.astype(mx.bfloat16))
        h1 = mx.fast.layer_norm(x.astype(mx.float32), self.ln1.weight, self.ln1.bias, 1e-5)
        qkv = self.qkv(h1).reshape(B, T, 3, self._h, self._hd)
        q = mx.transpose(qkv[:, :, 0], (0, 2, 1, 3))
        k = mx.transpose(qkv[:, :, 1], (0, 2, 1, 3))
        v = mx.transpose(qkv[:, :, 2], (0, 2, 1, 3))
        a = mx.fast.scaled_dot_product_attention(q, k, v, scale=self._scale, mask=keep_mask)
        a = mx.transpose(a, (0, 2, 1, 3)).reshape(B, T, d)
        x = x + self.proj(a)
        h2 = mx.fast.layer_norm(x, self.ln2.weight, self.ln2.bias, 1e-5)
        return x + self.ff2(nn.gelu(self.ff1(h2)))


class CandSynergyBlockMLX(nn.Module):
    """Exact MLX port of `CandSynergyBlock` (Candidate->Deck+Relic cross-attn + Candidate self-attn)."""

    def __init__(self, d: int, heads: int, deck_in: int):
        super().__init__()
        if d % heads:
            raise ValueError(f"d_model {d} is not divisible by heads {heads}")
        self._h = heads
        self._hd = d // heads
        self._scale = 1.0 / math.sqrt(self._hd)
        self.deck_kv_proj = nn.Linear(deck_in, d, bias=False)
        self.kv_type = mx.zeros((2, d), dtype=mx.float32)
        self.ln_q1 = nn.LayerNorm(d, eps=1e-5)
        self.ln_kv = nn.LayerNorm(d, eps=1e-5)
        self.q1 = nn.Linear(d, d)
        self.kv1 = nn.Linear(d, 2 * d)
        self.out1 = nn.Linear(d, d)
        self.out1.weight = mx.zeros_like(self.out1.weight)
        self.out1.bias = mx.zeros_like(self.out1.bias)

        self.ln_q2 = nn.LayerNorm(d, eps=1e-5)
        self.qkv2 = nn.Linear(d, 3 * d)
        self.out2 = nn.Linear(d, d)
        self.out2.weight = mx.zeros_like(self.out2.weight)
        self.out2.bias = mx.zeros_like(self.out2.bias)

    def __call__(
        self,
        h: mx.array,
        valid: mx.array,
        drow: mx.array,
        dm: mx.array,
        rel_e: mx.array,
        rel_m: mx.array,
        bf16: bool = False,
    ) -> mx.array:
        B, C, d = h.shape
        if bf16:
            hb = h if h.dtype == mx.bfloat16 else h.astype(mx.bfloat16)
            dk_e = _lin(self.deck_kv_proj, drow, True) + self.kv_type[0].astype(mx.bfloat16)
            rl_e = (rel_e if rel_e.dtype == mx.bfloat16 else rel_e.astype(mx.bfloat16)) + self.kv_type[1].astype(mx.bfloat16)
            kv_tok = mx.concatenate([dk_e, rl_e], axis=1)
            kv_m = mx.concatenate([dm, rel_m], axis=1)
            has_kv = kv_m.any(axis=1)
            kv_m_safe = mx.concatenate([kv_m[:, :1] | (~has_kv)[:, None], kv_m[:, 1:]], axis=1)
            K = kv_tok.shape[1]

            q1_in = mx.fast.layer_norm(hb, self.ln_q1.weight.astype(mx.bfloat16), self.ln_q1.bias.astype(mx.bfloat16), 1e-5)
            kv_in = mx.fast.layer_norm(kv_tok, self.ln_kv.weight.astype(mx.bfloat16), self.ln_kv.bias.astype(mx.bfloat16), 1e-5)
            q1 = q1_in @ self.q1.weight.astype(mx.bfloat16).T + self.q1.bias.astype(mx.bfloat16)
            q1 = mx.transpose(q1.reshape(B, C, self._h, self._hd), (0, 2, 1, 3))
            kv1 = kv_in @ self.kv1.weight.astype(mx.bfloat16).T + self.kv1.bias.astype(mx.bfloat16)
            kv1 = kv1.reshape(B, K, 2, self._h, self._hd)
            k1 = mx.transpose(kv1[:, :, 0], (0, 2, 1, 3))
            v1 = mx.transpose(kv1[:, :, 1], (0, 2, 1, 3))
            a1 = mx.fast.scaled_dot_product_attention(q1, k1, v1, scale=self._scale, mask=kv_m_safe[:, None, None, :])
            a1 = mx.transpose(a1, (0, 2, 1, 3)).reshape(B, C, d)
            a1 = a1 * (has_kv.reshape(B, 1, 1) & valid[..., None]).astype(mx.bfloat16)
            hb = hb + (a1 @ self.out1.weight.astype(mx.bfloat16).T + self.out1.bias.astype(mx.bfloat16))

            has_c = valid.any(axis=1)
            v_safe = mx.concatenate([valid[:, :1] | (~has_c)[:, None], valid[:, 1:]], axis=1)
            q2_in = mx.fast.layer_norm(hb, self.ln_q2.weight.astype(mx.bfloat16), self.ln_q2.bias.astype(mx.bfloat16), 1e-5)
            qkv2 = q2_in @ self.qkv2.weight.astype(mx.bfloat16).T + self.qkv2.bias.astype(mx.bfloat16)
            qkv2 = qkv2.reshape(B, C, 3, self._h, self._hd)
            q2 = mx.transpose(qkv2[:, :, 0], (0, 2, 1, 3))
            k2 = mx.transpose(qkv2[:, :, 1], (0, 2, 1, 3))
            v2 = mx.transpose(qkv2[:, :, 2], (0, 2, 1, 3))
            a2 = mx.fast.scaled_dot_product_attention(q2, k2, v2, scale=self._scale, mask=v_safe[:, None, None, :])
            a2 = mx.transpose(a2, (0, 2, 1, 3)).reshape(B, C, d)
            a2 = a2 * (has_c.reshape(B, 1, 1) & valid[..., None]).astype(mx.bfloat16)
            return hb + (a2 @ self.out2.weight.astype(mx.bfloat16).T + self.out2.bias.astype(mx.bfloat16))

        dk_e = _lin(self.deck_kv_proj, drow, False) + self.kv_type[0]
        rl_e = rel_e + self.kv_type[1]
        kv_tok = mx.concatenate([dk_e, rl_e], axis=1)
        kv_m = mx.concatenate([dm, rel_m], axis=1)
        has_kv = kv_m.any(axis=1)
        kv_m_safe = mx.concatenate([kv_m[:, :1] | (~has_kv)[:, None], kv_m[:, 1:]], axis=1)
        K = kv_tok.shape[1]

        q1_in = mx.fast.layer_norm(h, self.ln_q1.weight, self.ln_q1.bias, 1e-5)
        kv_in = mx.fast.layer_norm(kv_tok, self.ln_kv.weight, self.ln_kv.bias, 1e-5)
        q1 = mx.transpose(self.q1(q1_in).reshape(B, C, self._h, self._hd), (0, 2, 1, 3))
        kv1 = self.kv1(kv_in).reshape(B, K, 2, self._h, self._hd)
        k1 = mx.transpose(kv1[:, :, 0], (0, 2, 1, 3))
        v1 = mx.transpose(kv1[:, :, 1], (0, 2, 1, 3))
        a1 = mx.fast.scaled_dot_product_attention(q1, k1, v1, scale=self._scale, mask=kv_m_safe[:, None, None, :])
        a1 = mx.transpose(a1, (0, 2, 1, 3)).reshape(B, C, d) * (has_kv.reshape(B, 1, 1) & valid[..., None]).astype(mx.float32)
        h = h + self.out1(a1)

        has_c = valid.any(axis=1)
        v_safe = mx.concatenate([valid[:, :1] | (~has_c)[:, None], valid[:, 1:]], axis=1)
        q2_in = mx.fast.layer_norm(h, self.ln_q2.weight, self.ln_q2.bias, 1e-5)
        qkv2 = self.qkv2(q2_in).reshape(B, C, 3, self._h, self._hd)
        q2 = mx.transpose(qkv2[:, :, 0], (0, 2, 1, 3))
        k2 = mx.transpose(qkv2[:, :, 1], (0, 2, 1, 3))
        v2 = mx.transpose(qkv2[:, :, 2], (0, 2, 1, 3))
        a2 = mx.fast.scaled_dot_product_attention(q2, k2, v2, scale=self._scale, mask=v_safe[:, None, None, :])
        a2 = mx.transpose(a2, (0, 2, 1, 3)).reshape(B, C, d) * (has_c.reshape(B, 1, 1) & valid[..., None]).astype(mx.float32)
        return h + self.out2(a2)


class PolicyMLX(nn.Module):
    """Exact MLX port of `sts2train.model.Policy`."""

    def __init__(
        self,
        spec: ModelSpec,
        d: int = 96,
        s: int = 256,
        depth: int = 0,
        heads: int = 4,
        ff_mult: int = 4,
        aux_heads: bool = False,
        deck_counts: bool = False,
        inputs_v2: bool = False,
        inputs_effects: bool = False,
        inputs_fool: bool = False,
        inputs_v3: bool = False,
        inputs_v4: bool = False,
        cand_synergy: bool = False,
    ):
        super().__init__()
        self._spec = spec
        self._d, self._s = d, s
        self._depth, self._heads, self._ff_mult = depth, heads, ff_mult
        self._mask_drop_potion = False
        self._buf = _Bufs()

        V, E = spec.vocab, spec.enums
        self.card_emb = PadEmbedding(V["cards"], 48)
        self.relic_emb = PadEmbedding(V["relics"], 32)
        self.potion_emb = PadEmbedding(V["potions"], 32)
        self.power_emb = PadEmbedding(V["powers"], 32)
        self.monster_emb = PadEmbedding(V["monsters"], 32)
        self.encounter_emb = PadEmbedding(V["encounters"], 16)
        self.event_emb = PadEmbedding(V["events"], 16)
        self.orb_emb = PadEmbedding(V["orbs"], 8)
        self.enchant_emb = PadEmbedding(V["enchantments"], 8)
        self.affliction_emb = PadEmbedding(V["afflictions"], 8)
        self.act_emb = nn.Embedding(V["acts"], 4)
        self.char_emb = nn.Embedding(V["characters"], 8)
        self.var_emb = PadEmbedding(spec.card_vars, 8)
        self.hash_emb = nn.Embedding(HASH_BUCKETS, 32)
        self.item_emb = PadEmbedding(max(V["cards"], V["relics"], V["potions"]), 32)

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
        self._gi_id_cols = {
            k: gi[k]
            for k in (
                "phase", "decision_kind", "character", "act_id", "boss_id",
                "second_boss_id", "prompt_kind", "event_id", "prompt_pile", "treasure_relic_id",
            )
        }
        self._buf.ix = {key: mx.array([C[buf][k] for k in names], dtype=mx.int32) for key, buf, names in COL_GROUPS}
        skip = set(self._gi_id_cols.values()) | {gi["prompt_site_hash"]}
        gi_num = [i for i in range(spec.shapes["global_i"][0]) if i not in skip]
        self._buf.gi_num_idx = mx.array(gi_num, dtype=mx.int32)
        self._buf.ar = mx.arange(256, dtype=mx.int32)
        n_gnum = len(gi_num) + spec.shapes["global_f"][0]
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
            self.tok_type = mx.zeros((N_TABLES + 3, d), dtype=mx.float32)
            self.hand_pos = nn.Embedding(spec.shapes["hand"][0], d)
            self.enemy_pos = nn.Embedding(spec.shapes["enemies"][0], d)
            self.potion_pos = nn.Embedding(spec.shapes["potions"][0], d)
            self.blocks = [BlockMLX(d, heads, ff_mult) for _ in range(depth)]
            self.trunk_ln = nn.LayerNorm(d, eps=1e-5)
            self.state_mlp = Seq2(2 * d, s, s, out_relu=True)
        else:
            self.state_mlp = Seq2(N_TABLES * d, s, s, out_relu=True)
        self.value_head = Seq2(s, s // 2, 1, out_relu=False)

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

        kinds = spec.enum_names["RunActionKind"]
        self._map_ranks = 8
        sizes = {
            "map": self._map_ranks, "rewards": spec.shapes["rewards"][0],
            "card_reward": spec.shapes["card_reward"][0], "alts": spec.shapes["card_reward_alts"][0],
            "shop": spec.shapes["shop"][0], "rest": spec.shapes["rest"][0], "events": spec.shapes["event_options"][0],
        }
        offsets, off = {}, 1
        for b in ("map", "rewards", "card_reward", "alts", "shop", "rest", "events"):
            offsets[b] = off
            off += sizes[b]
        self._prompt_offset = off
        kind_bank = {
            "Travel": "map", "ClaimReward": "rewards", "PickRewardCard": "card_reward",
            "RewardAlternative": "alts", "BuyEntry": "shop", "ChooseRestOption": "rest",
            "ChooseEventOption": "events", "PromptSelect": "prompt",
        }
        off_np = np.zeros(len(kinds), dtype=np.int32)
        size_np = np.zeros(len(kinds), dtype=np.int32)
        is_prompt_np = np.zeros(len(kinds), dtype=np.bool_)
        for i, k in enumerate(kinds):
            b = kind_bank.get(k)
            if b == "prompt":
                off_np[i] = self._prompt_offset
                is_prompt_np[i] = True
            elif b is not None:
                off_np[i], size_np[i] = offsets[b], sizes[b]
        self._buf.kind_off = mx.array(off_np)
        self._buf.kind_size = mx.array(size_np)
        self._buf.kind_prompt = mx.array(is_prompt_np)
        pik = spec.enum_names["PromptItemKind"]
        self._pik_card, self._pik_relic, self._pik_potion = pik.index("card"), pik.index("relic"), pik.index("potion")
        self._drop_ids = TorchPolicy._drop_potion_ids(spec)

        # MODEL_FLAGS
        self._deck_counts = bool(deck_counts)
        if self._deck_counts:
            self.deck_count_proj = nn.Linear(DECK_STATS, d, bias=False)
            self.pile_count_proj = nn.Linear(PILE_STATS, d, bias=False)
            self.c_copies = nn.Linear(1, d, bias=False)
        self._aux_heads = bool(aux_heads)
        if self._aux_heads:
            ha = max(s // 4, 16)
            self.win_head = Seq2(s, ha, 1, out_relu=False)
            self.combat_head = Seq2(s, ha, 1, out_relu=False)

        self._inputs_v2 = bool(inputs_v2)
        self._inputs_effects = bool(inputs_effects)
        self._inputs_fool = bool(inputs_fool)
        self._inputs_v3 = bool(inputs_v3)
        self._inputs_v4 = bool(inputs_v4)
        self._cand_synergy = bool(cand_synergy)
        self._input_buffers = input_buffers(self._inputs_v2, self._inputs_fool, self._inputs_v3, self._inputs_v4)

        if self._inputs_v2:
            self._init_v2(spec, d)
        if self._inputs_effects:
            self._init_effects(spec)
        if self._inputs_fool:
            self._init_fool(spec, d)
        if self._inputs_v3:
            self._init_v3(spec, d)
        if self._inputs_v4:
            self._init_v4(spec, d)
        if self._cand_synergy:
            self.cand_syn = CandSynergyBlockMLX(d, heads, 48 + 8 + 8 + 2)

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    @property
    def input_buffers(self) -> tuple[str, ...]:
        return self._input_buffers

    @property
    def aux_heads(self) -> bool:
        return self._aux_heads

    @property
    def mask_drop_potion(self) -> bool:
        return self._mask_drop_potion

    def set_mask_drop_potion(self, on: bool) -> None:
        on = bool(on)
        if on and isinstance(self._drop_ids, str):
            raise ValueError(f"--mask-drop-potion: {self._drop_ids}")
        self._mask_drop_potion = on

    @property
    def arch(self) -> dict:
        a = {"d": self._d, "s": self._s, "depth": self._depth, "heads": self._heads, "ff_mult": self._ff_mult}
        for k in MODEL_FLAGS:
            if getattr(self, f"_{k}"):
                a[k] = True
        return a

    def _init_v2(self, spec: ModelSpec, d: int) -> None:
        C, E, names = spec.cols, spec.enums, spec.enum_names
        rc = C["reward_choices"]
        self._rc_card0 = rc["reward_index"] + 3
        kinds = names["RunActionKind"]
        self._k_take = [kinds.index(k) for k in ("TakeRewardCard", "TakeRewardAlternative")]
        self._k_deckrow = [kinds.index(k) for k in ("ChooseRestOption", "BuyEntry")]
        shop = names.get("ShopCategory")
        if shop is None and E.get("ShopCategory") == len(SHOP_CATEGORY_NAMES):
            shop = list(SHOP_CATEGORY_NAMES)
        self._shop_card_cats = [shop.index(k) for k in ("card", "colorless_card") if k in (shop or [])]
        ik = names["ItemKind"]
        self._n_item_kind = len(ik)
        self._ik = {k: ik.index(k) for k in ITEM_KINDS}
        self._n_ctype, self._n_rarity, self._n_target = E["CardType"], E["CardRarity"], E["TargetType"]
        f_static = len(CS_NUM) + self._n_ctype + self._n_rarity + self._n_target + 2 * CS_KW_BITS + 4 * 8
        self.set_card_static(spec.card_static, C["card_static"])
        f_ev = len(EV_NUM) + 2 * (self._n_item_kind + 48 + 32 + 32 + 8 + 8)
        self.v2_rc_alt = nn.Linear(16 + 2, d)
        self.v2_static = nn.Linear(f_static, 48, bias=False)
        self.v2_rc_cand = nn.Linear(d, d, bias=False)
        self.v2_rc_pool = nn.Linear(d, d, bias=False)
        self.v2_route = nn.Linear(N_ROUTE, 32, bias=False)
        self.v2_route_cur = nn.Linear(N_ROUTE + 1, d, bias=False)
        self.v2_deck_cand = nn.Linear(DECK_ROW, d, bias=False)
        self.v2_event = nn.Linear(f_ev, d, bias=False)
        self.v2_shop_card = nn.Linear(48, d, bias=False)
        for name in V2_OUTLETS:
            m = getattr(self, name)
            m.weight = mx.zeros_like(m.weight)

    def set_card_static(self, rows, cols: dict[str, int] | None = None) -> None:
        cols = cols or self._spec.cols["card_static"]
        t = np.asarray(rows, dtype=np.int64)
        g = lambda k: t[:, cols[k]]  # noqa: E731
        num_np = np.stack([g(k) for k in CS_NUM], axis=-1).astype(np.float32)
        self._buf.cs_num = symlog(mx.array(num_np))
        cat_np = np.stack(
            [
                np.clip(g("type"), 0, self._n_ctype - 1),
                np.clip(g("rarity"), 0, self._n_rarity - 1),
                np.clip(g("target"), 0, self._n_target - 1),
            ],
            axis=-1,
        ).astype(np.int32)
        self._buf.cs_cat = mx.array(cat_np)
        self._buf.cs_kw = mx.array(np.stack([g("keyword_mask"), g("keyword_mask_upgraded")], axis=-1).astype(np.int32))
        self._buf.cs_var = mx.array(
            np.clip(np.stack([g(f"var_id_{k}") for k in range(4)], axis=-1), 0, self._spec.card_vars - 1).astype(np.int32)
        )

    def _init_effects(self, spec: ModelSpec) -> None:
        rec = spec.effects
        V = {k: getattr(self, ID_EMBEDDINGS[k]).weight.shape[0] for k in EFFECT_KINDS}
        F_, T_ = len(rec["fields"]), int(rec["text_dim"])
        lib = None
        try:
            tl = load_tables()
            if same_layout(rec, tl.layout) and all(tl.rows[k].shape[0] >= V[k] for k in EFFECT_KINDS):
                lib = tl
        except (OSError, ValueError, KeyError):
            lib = None
        self._buf.eff_rows = {}
        self._buf.eff_text = {}
        for k in EFFECT_KINDS:
            if lib is not None:
                r, t = fit(lib, k, V[k])
                self._buf.eff_rows[k] = mx.array(r.copy(), dtype=mx.int32)
                self._buf.eff_text[k] = mx.array(t.copy(), dtype=mx.float32)
            else:
                self._buf.eff_rows[k] = mx.zeros((V[k], F_), dtype=mx.int32)
                self._buf.eff_text[k] = mx.zeros((V[k], T_), dtype=mx.float32)
        self.eff_enc = EffectEncoderMLX(rec, {"cards": 48, "powers": 32})
        for k in EFFECT_KINDS:
            dim = getattr(self, ID_EMBEDDINGS[k]).weight.shape[1]
            lin = nn.Linear(D_E, dim, bias=False)
            lin.weight = mx.zeros_like(lin.weight)
            setattr(self, f"eff_out_{k}", lin)
        for k in ITEM_KINDS_EFF:
            lin = nn.Linear(D_E, 32, bias=False)
            lin.weight = mx.zeros_like(lin.weight)
            setattr(self, f"eff_out_item_{k}", lin)
        names = spec.enum_names or {}
        rtypes = names.get("RewardType") or []
        self._eff_reward = {k: rtypes.index(n) for n, k in REWARD_ITEM_KINDS.items() if n in rtypes}
        shop = names.get("ShopCategory")
        if shop is None and spec.enums.get("ShopCategory") == len(SHOP_CATEGORY_NAMES):
            shop = list(SHOP_CATEGORY_NAMES)
        self._eff_shop = [(shop.index(n), k) for n, k in SHOP_ITEM_KINDS.items() if n in (shop or [])]

    def _init_fool(self, spec: ModelSpec, d: int) -> None:
        n_a = len(FOOL_ARROW_COLS) + 1
        self.fool_arrows = nn.Linear(n_a, d, bias=False)
        self.fool_enemy = nn.Linear(3, d, bias=False)
        self.fool_hand = nn.Linear(2 + 8 + 1, d, bias=False)
        self.fool_tags = nn.Linear(FOOL_TAG_BITS, 48, bias=False)
        for name in FOOL_OUTLETS:
            m = getattr(self, name)
            m.weight = mx.zeros_like(m.weight)
        self.set_card_tags(spec.card_tags, spec.cols["card_tags"])

    def set_card_tags(self, rows, cols: dict[str, int] | None = None) -> None:
        cols = cols or self._spec.cols["card_tags"]
        t = np.asarray(rows, dtype=np.int32)
        self._buf.ct_mask = mx.array(t[:, cols["tag_mask"]])

    def _init_v3(self, spec: ModelSpec, d: int) -> None:
        n_int = spec.shapes["enemy_intents"][1]
        self._v3_target_all = spec.enum_names["TargetType"].index("AllEnemies")
        n_e = V3_STEPS * n_int * (8 + 3) + V3_ENEMY_X + derived_mlx.N_BUDGET_E
        self.v3_enemy = nn.Linear(n_e, d, bias=False)
        self.v3_global = nn.Linear(V3_COMBAT + derived_mlx.N_BUDGET_G, d, bias=False)
        self.v3_pair = nn.Linear(derived_mlx.N_PAIR, d, bias=False)
        for name in V3_OUTLETS:
            m = getattr(self, name)
            m.weight = mx.zeros_like(m.weight)

    def _init_v4(self, spec: ModelSpec, d: int) -> None:
        from .. import resolved
        self._buf.resolved = ResolvedMLX(spec)
        widths = {
            "v4_hand": (resolved.N_HAND, d),
            "v4_pair": (resolved.N_PAIR, d),
            "v4_offer_pair": (resolved.N_OFFER, d),
            "v4_relic": (resolved.N_ROW, d),
            "v4_power": (resolved.N_ROW, d),
            "v4_global": (resolved.N_GLOBAL, d),
        }
        for name, (n, out) in widths.items():
            lin = nn.Linear(n, out, bias=False)
            lin.weight = mx.zeros_like(lin.weight)
            setattr(self, name, lin)

    # ------------------------------------------------------------------ id tables / effect residuals

    @staticmethod
    def _no_pad(res: mx.array) -> mx.array:
        return mx.concatenate([mx.zeros((1, res.shape[1]), dtype=res.dtype), res[1:]], axis=0)

    def compute_effect_residuals(self, bf16: bool = False) -> dict[str, mx.array]:
        """Compute per-kind effect residuals; call once per update for rollout/eval caching."""
        if not self._inputs_effects:
            return {}
        refs = {"cards": self.card_emb.weight, "powers": self.power_emb.weight}
        out = {}
        for i, k in enumerate(EFFECT_KINDS):
            enc = self.eff_enc(self._buf.eff_rows[k], self._buf.eff_text[k], i, refs, bf16=bf16)
            out[k] = self._no_pad(_lin(getattr(self, f"eff_out_{k}"), enc, bf16))
            if k in ITEM_KINDS_EFF:
                out[f"item_{k}"] = self._no_pad(_lin(getattr(self, f"eff_out_item_{k}"), enc, bf16))
        return out

    def _static_residual(self, bf16: bool) -> mx.array:
        cat = self._buf.cs_cat
        st = mx.concatenate(
            [
                self._buf.cs_num,
                _one_hot(cat[:, 0], self._n_ctype),
                _one_hot(cat[:, 1], self._n_rarity),
                _one_hot(cat[:, 2], self._n_target),
                bits(self._buf.cs_kw[:, 0], CS_KW_BITS, self._buf.ar[:CS_KW_BITS]),
                bits(self._buf.cs_kw[:, 1], CS_KW_BITS, self._buf.ar[:CS_KW_BITS]),
                self.var_emb(self._buf.cs_var).reshape(cat.shape[0], -1),
            ],
            axis=-1,
        )
        return _lin(self.v2_static, st, bf16)

    def _tags_residual(self, bf16: bool) -> mx.array:
        return _lin(self.fool_tags, bits(self._buf.ct_mask, FOOL_TAG_BITS, self._buf.ar[:FOOL_TAG_BITS]), bf16)

    def id_tables(self, eff_res: dict[str, mx.array] | None = None, bf16: bool = False) -> dict[str, mx.array]:
        card_t = self.card_emb.weight
        if self._inputs_v2:
            card_t = card_t + self._static_residual(bf16)
        if self._inputs_fool:
            card_t = card_t + self._tags_residual(bf16)
        T = {
            "cards": card_t,
            "relics": self.relic_emb.weight,
            "potions": self.potion_emb.weight,
            "powers": self.power_emb.weight,
        }
        if not self._inputs_effects:
            return T
        res = self.compute_effect_residuals(bf16=bf16) if eff_res is None else eff_res
        for k in EFFECT_KINDS:
            T[k] = T[k] + res[k]
            if k in ITEM_KINDS_EFF:
                T[f"item_{k}"] = res[f"item_{k}"]
        return T

    def _emb(self, kind: str, ids: mx.array, T: dict[str, mx.array]) -> mx.array:
        t = T[kind]
        w = mx.concatenate([mx.stop_gradient(t[:1]), t[1:]], axis=0)
        return w[ids.astype(mx.int32)]

    def _item(self, ids: mx.array, kinds: dict, T: dict[str, mx.array]) -> mx.array:
        ids_i = ids.astype(mx.int32)
        out = self.item_emb(ids_i)
        for k, m in kinds.items():
            r = T.get(f"item_{k}")
            if r is not None:
                out = out + r[mx.clip(ids_i, 0, r.shape[0] - 1)] * mx.expand_dims(m, -1).astype(mx.float32)
        return out

    # ------------------------------------------------------------------ sub-encoders

    def _cols(self, key: str, table: mx.array) -> mx.array:
        return mx.take(table, self._buf.ix[key], axis=-1)

    def _fool_global(self, x: dict, bf16: bool) -> mx.array:
        a = x["arrows"].astype(mx.float32)
        return _lin(self.fool_arrows, mx.concatenate([symlog(a), (a[..., :1] > 0).astype(mx.float32)], axis=-1), bf16)

    def _fool_enemy(self, x: dict, bf16: bool) -> mx.array:
        e = x["enemy_arrows"].astype(mx.float32)
        return _lin(self.fool_enemy, mx.concatenate([symlog(e), (e[..., :1] > 0).astype(mx.float32)], axis=-1), bf16)

    def _fool_hand(self, x: dict, bf16: bool) -> mx.array:
        h, c = x["hand_calc"], self._spec.cols["hand_calc"]
        vid = mx.clip(h[..., c["calc_var_id"]].astype(mx.int32), 0, self._spec.card_vars - 1)
        f = mx.concatenate(
            [
                symlog(h[..., c["hits_preview"]].astype(mx.float32))[..., None],
                symlog(h[..., c["calc_value"]].astype(mx.float32))[..., None],
                self.var_emb(vid),
                (h[..., c["calc_var_id"]] != 0).astype(mx.float32)[..., None],
            ],
            axis=-1,
        )
        return _lin(self.fool_hand, f, bf16)

    def _v3_forecast(self, x: dict) -> mx.array:
        fc, c = x["enemy_forecast"], self._spec.cols["enemy_forecast"]
        fx, cx = x["enemy_forecast_x"], self._spec.cols["enemy_forecast_x"]
        n_int = fc.shape[3]
        n_k = mx.stack([fx[..., cx["intent_n_1"]], fx[..., cx["intent_n_2"]]], axis=-1)
        m = (self._buf.ar[:n_int].reshape(1, 1, 1, -1) < n_k[..., None]).astype(mx.float32)
        typ = mx.clip(fc[..., c["type"]].astype(mx.int32), 0, self.intent_emb.weight.shape[0] - 1)
        num = symlog(mx.stack([fc[..., c[k]] for k in ("damage", "times", "card_count")], axis=-1).astype(mx.float32))
        f = (mx.concatenate([self.intent_emb(typ), num], axis=-1) * m[..., None])
        f = f.reshape(fc.shape[0], fc.shape[1], -1)
        cl = fx[..., cx["cycle_len"]].astype(mx.float32)
        return mx.concatenate(
            [
                f,
                fx[..., cx["known_1"]].astype(mx.float32)[..., None],
                fx[..., cx["known_2"]].astype(mx.float32)[..., None],
                symlog(fx[..., cx["moves_done"]].astype(mx.float32))[..., None],
                symlog(cl)[..., None],
                (cl > 0).astype(mx.float32)[..., None],
            ],
            axis=-1,
        )

    def _v3_combat(self, x: dict) -> mx.array:
        cx, c = x["combat_x"], self._spec.cols["combat_x"]
        valid = cx[..., c["valid"]].astype(mx.float32)
        amounts = mx.stack([cx[..., c[k]] for k in V3_COMBAT_X_COLS[1:]], axis=-1).astype(mx.float32)
        dies = valid * (cx[..., c["hp_after_enemy_turn"]] <= 0).astype(mx.float32)
        return mx.concatenate([valid[..., None], symlog(amounts), dies[..., None]], axis=-1)

    def _v3_extras(self, x: dict, bf16: bool) -> tuple[mx.array, mx.array]:
        bg, be = derived_mlx.budget_features(x, self._spec.cols)
        g = _lin(self.v3_global, mx.concatenate([self._v3_combat(x), bg], axis=-1), bf16)
        e = _lin(self.v3_enemy, mx.concatenate([self._v3_forecast(x), be], axis=-1), bf16)
        return g, e

    def _event_extra(self, x: dict, T: dict, ev_m: mx.array, bf16: bool) -> mx.array:
        ev, c = x["event_option_values"], self._spec.cols["event_option_values"]
        parts = [symlog(mx.stack([ev[..., c[k]] for k in EV_NUM], axis=-1).astype(mx.float32))]
        n_cards = T["cards"].shape[0]
        n_rel = self.relic_emb.weight.shape[0]
        n_pot = self.potion_emb.weight.shape[0]
        n_enc = self.enchant_emb.weight.shape[0]
        n_aff = self.affliction_emb.weight.shape[0]
        for k in range(2):
            kind = ev[..., c[f"item_kind_{k}"]].astype(mx.int32)
            iid = ev[..., c[f"item_id_{k}"]].astype(mx.int32)
            onk = lambda name: (kind == self._ik[name])[..., None].astype(mx.float32)  # noqa: E731
            parts += [
                _one_hot(mx.clip(kind, 0, self._n_item_kind - 1), self._n_item_kind),
                self._emb("cards", mx.clip(iid, 0, n_cards - 1), T) * onk("card"),
                self._emb("relics", mx.clip(iid, 0, n_rel - 1), T) * onk("relic"),
                self._emb("potions", mx.clip(iid, 0, n_pot - 1), T) * onk("potion"),
                self.enchant_emb(mx.clip(iid, 0, n_enc - 1)) * onk("enchantment"),
                self.affliction_emb(mx.clip(iid, 0, n_aff - 1)) * onk("affliction"),
            ]
        return _lin(self.v2_event, mx.concatenate(parts, axis=-1) * ev_m[..., None].astype(mx.float32), bf16)

    def _v2_cand(self, cand: mx.array, kind: mx.array, tables: dict, bf16: bool) -> mx.array:
        cc = self._spec.cols["cand"]
        rc = _lin(self.v2_rc_cand, tables["rc"], bf16)
        oi = cand[..., cc["option_index"]].astype(mx.int32)
        take = (kind == self._k_take[0]) | (kind == self._k_take[1])
        ok = take & (oi >= 0) & (oi < rc.shape[1])
        out = gather_rows(rc, mx.where(ok, oi, 0)) * ok[..., None].astype(mx.float32)

        dk = _lin(self.v2_deck_cand, tables["drow"], bf16)
        b = cand[..., cc["B"]].astype(mx.int32)
        row = (kind == self._k_deckrow[0]) | (kind == self._k_deckrow[1])
        ok = row & (b >= 0) & (b < dk.shape[1])
        bi = mx.where(ok, b, 0)
        ok = ok & mx.take_along_axis(tables["deck_m"], bi, axis=1)
        return out + gather_rows(dk, bi) * ok[..., None].astype(mx.float32)

    def drop_potion_masked(self, x: dict[str, mx.array], valid: mx.array) -> tuple[mx.array, mx.array]:
        ids = self._drop_ids
        drop = (x["cand"][..., ids["kind_col"]] == ids["kind"]) & valid
        slots = x["global_i"][:, ids["slots_col"]]
        held = (x["potions"][..., ids["potion_col"]] != 0).sum(axis=1)
        full = (slots > 0) & (held >= slots)
        sh = x["shop"]
        offer = (x["rewards"][..., ids["reward_col"]] == ids["reward"]).any(axis=1) | (
            (sh[..., ids["cat_col"]] == ids["shop"])
            & (sh[..., ids["stocked_col"]] != 0)
            & (sh[..., ids["afford_col"]] != 0)
        ).any(axis=1)
        masked = drop & (~(full & offer))[:, None]
        fallback = masked.any(axis=1) & (~(valid & (~masked)).any(axis=1))
        return masked & (~fallback)[:, None], fallback

    def _cards(
        self,
        rows: mx.array,
        extra_f: mx.array | None,
        T: dict,
        extra_pre: mx.array | None = None,
        v4_pre: mx.array | None = None,
        bf16: bool = False,
    ) -> mx.array:
        c = self._spec.cols["hand"]
        g = lambda k: rows[..., c[k]]  # noqa: E731
        var_ids = mx.clip(mx.stack([g(f"var_id_{k}") for k in range(4)], axis=-1).astype(mx.int32), 0, self._spec.card_vars - 1)
        var_vals = mx.stack([g(f"var_val_{k}") for k in range(4)], axis=-1).astype(mx.float32)
        num = mx.stack([g("upgrade"), g("cost_current"), g("cost_base"), g("enchant_amount"), g("playable"), g("hits")], axis=-1).astype(mx.float32)
        cemb = self._emb("cards", g("card_id"), T)
        parts = [
            cemb,
            self.ctype_emb(mx.maximum(g("type").astype(mx.int32), 0)),
            self.target_emb(mx.maximum(g("target").astype(mx.int32), 0)),
            self.rarity_emb(mx.maximum(g("rarity").astype(mx.int32), 0)),
            self.enchant_emb(g("enchant_id")),
            self.affliction_emb(g("affliction_id")),
            self.var_emb(var_ids).reshape(*rows.shape[:-1], -1),
            symlog(var_vals),
            symlog(num),
            bits(g("keyword_mask"), 8, self._buf.ar[:8]),
            bits(g("playable_reason_id"), 8, self._buf.ar[:8]),
        ]
        if extra_f is None:
            w_ef = self._spec.shapes["hand_f"][1] + self._spec.shapes["hand_dmg"][1]
            extra_f = mx.zeros((*rows.shape[:-1], w_ef), dtype=mx.float32)
        parts.append(symlog(extra_f.astype(mx.float32)))
        cat_in = mx.concatenate(parts, axis=-1)
        if extra_pre is not None or v4_pre is not None:
            extras = ((extra_pre,) if extra_pre is not None else ()) + ((v4_pre,) if v4_pre is not None else ())
            return self.card_mlp.plus(cat_in, extras, bf16)
        return self.card_mlp(cat_in, bf16)

    def _piles(self, x: dict, T: dict, bf16: bool) -> mx.array:
        W = T["cards"]
        out, extra = [], []
        for name in ("draw_counts", "discard_counts", "exhaust_counts"):
            arr = x[name].astype(mx.float32)
            cnt = arr.reshape(arr.shape[0], -1, 2)
            tot = cnt.sum(axis=(1, 2))
            if self._deck_counts:
                per_id = cnt.sum(axis=-1)
                if bf16:
                    bag = (mx.log1p(per_id).astype(mx.bfloat16) @ W.astype(mx.bfloat16)).astype(mx.float32)
                else:
                    bag = mx.log1p(per_id) @ W
                extra += [mx.log1p((per_id > 0).sum(axis=1).astype(mx.float32)), mx.log1p(cnt[..., 1].sum(axis=1))]
            else:
                bag = (cnt.sum(axis=-1) @ W) / mx.maximum(tot, 1.0)[:, None]
            up = cnt[..., 1].sum(axis=1) / mx.maximum(tot, 1.0)
            out += [bag, symlog(tot)[:, None], up[:, None]]
        y = _lin(self.pile_proj, mx.concatenate(out, axis=-1), bf16)
        if self._deck_counts:
            y = y + _lin(self.pile_count_proj, mx.stack(extra, axis=-1), bf16)
        return y

    def _deck_counts_tbl(self, ids: mx.array, dm: mx.array) -> mx.array:
        B = ids.shape[0]
        V = self.card_emb.weight.shape[0]
        cnt = mx.zeros((B, V), dtype=mx.float32)
        return cnt.at[mx.arange(B, dtype=mx.int32)[:, None], ids].add(dm.astype(mx.float32))

    @staticmethod
    def _deck_bag(drow: mx.array, k: mx.array, dm: mx.array) -> mx.array:
        k = mx.maximum(k, 1.0)
        w = mx.where(dm, mx.log1p(k) / k, 0.0)
        return (drow * w[..., None]).sum(axis=1)

    def _deck_stats(self, dk: mx.array, dm: mx.array, counts: mx.array) -> mx.array:
        dc = self._spec.cols["deck"]
        n = dm.sum(axis=1).astype(mx.float32)
        n_up = ((dk[..., dc["upgrade"]] > 0) & dm).sum(axis=1).astype(mx.float32)
        n_en = ((dk[..., dc["enchant_id"]] != 0) & dm).sum(axis=1).astype(mx.float32)
        n_af = ((dk[..., dc["affliction_id"]] != 0) & dm).sum(axis=1).astype(mx.float32)
        distinct = (counts > 0).sum(axis=1).astype(mx.float32)
        return mx.stack(
            [
                mx.log1p(n), n / 32.0, mx.log1p(distinct), mx.log1p(n_up),
                n_up / mx.maximum(n, 1.0), mx.log1p(n_en), mx.log1p(n_af),
            ],
            axis=-1,
        )

    # ------------------------------------------------------------------ encode & forward

    def encode(self, x: dict[str, mx.array], eff_res: dict[str, mx.array] | None = None, bf16: bool = False):
        C = self._spec.cols
        T = self.id_tables(eff_res=eff_res, bf16=bf16)
        gi = x["global_i"]
        B = gi.shape[0]
        gc = self._gi_id_cols
        gnum = mx.concatenate([symlog(mx.take(gi, self._buf.gi_num_idx, axis=1).astype(mx.float32)), x["global_f"].astype(mx.float32)], axis=-1)
        glob_x = mx.concatenate(
            [
                gnum,
                self.phase_emb(mx.maximum(gi[:, gc["phase"]].astype(mx.int32), 0)),
                self.phase_emb(mx.maximum(gi[:, gc["decision_kind"]].astype(mx.int32), 0)),
                self.char_emb(gi[:, gc["character"]].astype(mx.int32)),
                self.act_emb(gi[:, gc["act_id"]].astype(mx.int32)),
                self.encounter_emb(gi[:, gc["boss_id"]]),
                self.encounter_emb(gi[:, gc["second_boss_id"]]),
                self.prompt_kind_emb(mx.maximum(gi[:, gc["prompt_kind"]].astype(mx.int32), 0)),
                self.event_emb(gi[:, gc["event_id"]]),
                self.pile_emb(mx.maximum(gi[:, gc["prompt_pile"]].astype(mx.int32), 0)),
                self._emb("relics", gi[:, gc["treasure_relic_id"]], T),
            ],
            axis=-1,
        )
        fool, v3 = self._inputs_fool, self._inputs_v3
        vf = self._buf.resolved(x) if self._inputs_v4 else None
        v3_g, v3_e = self._v3_extras(x, bf16) if v3 else (None, None)
        g_extra = (
            ((self._fool_global(x, bf16),) if fool else ())
            + ((v3_g,) if v3 else ())
            + ((_lin(self.v4_global, vf["global"], bf16),) if vf is not None else ())
        )
        glob = self.global_mlp.plus(glob_x, g_extra, bf16) if g_extra else self.global_mlp(glob_x, bf16)

        v2 = self._inputs_v2
        hand = x["hand"]
        hand_e = self._cards(
            hand,
            mx.concatenate([x["hand_f"], x["hand_dmg"]], axis=-1),
            T,
            self._fool_hand(x, bf16) if fool else None,
            _lin(self.v4_hand, vf["hand"], bf16) if vf is not None else None,
            bf16=bf16,
        )
        hand_m = hand[..., C["hand"]["card_id"]] != 0

        dk, dc = x["deck"], C["deck"]
        dm = dk[..., dc["card_id"]] != 0
        drow = mx.concatenate(
            [
                self._emb("cards", dk[..., dc["card_id"]], T),
                self.enchant_emb(dk[..., dc["enchant_id"]]),
                self.affliction_emb(dk[..., dc["affliction_id"]]),
                symlog(dk[..., dc["upgrade"]].astype(mx.float32))[..., None],
                symlog(dk[..., dc["enchant_amount"]].astype(mx.float32))[..., None],
            ],
            axis=-1,
        )
        deck_cnt = None
        if self._deck_counts:
            ids = dk[..., dc["card_id"]].astype(mx.int32)
            deck_cnt = self._deck_counts_tbl(ids, dm)
            k_per_row = mx.take_along_axis(deck_cnt, ids, axis=1)
            deck = nn.relu(
                _lin(self.deck_proj, self._deck_bag(drow, k_per_row, dm), bf16)
                + _lin(self.deck_count_proj, self._deck_stats(dk, dm, deck_cnt), bf16)
            )
        else:
            deck = nn.relu(_lin(self.deck_proj, masked_mean(drow, dm), bf16))
        piles = nn.relu(self._piles(x, T, bf16))

        rl, rc = x["relics"], C["relics"]
        rel_m = rl[..., rc["relic_id"]] != 0
        rel_in = mx.concatenate(
            [
                self._emb("relics", rl[..., rc["relic_id"]], T),
                self.relic_status_emb(mx.clip(rl[..., rc["status"]].astype(mx.int32), 0, self._spec.enums["RelicStatus"] - 1)),
                symlog(self._cols("relic_num", rl).astype(mx.float32)),
            ],
            axis=-1,
        )
        rel_e = self.relic_mlp.plus(rel_in, (_lin(self.v4_relic, vf["relic"], bf16),), bf16) if vf is not None else self.relic_mlp(rel_in, bf16)
        rel = masked_mean(rel_e, rel_m)

        pt, pc = x["potions"], C["potions"]
        pot_m = pt[..., pc["potion_id"]] != 0
        pot_e = self.potion_mlp(
            mx.concatenate(
                [
                    self._emb("potions", pt[..., pc["potion_id"]], T),
                    self.target_emb(mx.maximum(pt[..., pc["target_type"]].astype(mx.int32), 0)),
                    pt[..., pc["usable_now"]].astype(mx.float32)[..., None],
                ],
                axis=-1,
            ),
            bf16,
        )
        pot = masked_mean(pot_e, pot_m)

        pw, wc = x["powers_player"], C["powers_player"]
        pow_in = mx.concatenate(
            [
                self._emb("powers", pw[..., wc["power_id"]], T),
                symlog(pw[..., wc["amount"]].astype(mx.float32))[..., None],
                pw[..., wc["is_debuff"]].astype(mx.float32)[..., None],
            ],
            axis=-1,
        )
        pow_e = self.power_mlp.plus(pow_in, (_lin(self.v4_power, vf["power"], bf16),), bf16) if vf is not None else self.power_mlp(pow_in, bf16)
        pow_ = masked_mean(pow_e, pw[..., wc["power_id"]] != 0)

        ob, oc = x["orbs"], C["orbs"]
        orbs = masked_mean(
            self.orb_mlp(
                mx.concatenate([self.orb_emb(ob[..., oc["orb_id"]]), symlog(self._cols("orb_num", ob).astype(mx.float32))], axis=-1),
                bf16,
            ),
            ob[..., oc["orb_id"]] != 0,
        )

        en, ec = x["enemies"], C["enemies"]
        en_m = en[..., ec["present"]] != 0
        it, ic = x["enemy_intents"], C["enemy_intents"]
        n_int = it.shape[2]
        imask = (self._buf.ar[:n_int].reshape(1, 1, -1) < en[..., ec["intent_n"]][..., None]).astype(mx.float32)
        intents = mx.concatenate(
            [
                self.intent_emb(mx.maximum(it[..., ic["type"]].astype(mx.int32), 0)),
                symlog(self._cols("intent_num", it).astype(mx.float32)),
            ],
            axis=-1,
        )
        intents = (intents * imask[..., None]).reshape(B, en.shape[1], -1)
        ep, epc = x["enemy_powers"], C["enemy_powers"]
        epw = nn.relu(
            _lin(
                self.epower_proj,
                mx.concatenate([self._emb("powers", ep[..., epc["power_id"]], T), symlog(ep[..., epc["amount"]].astype(mx.float32))[..., None]], axis=-1),
                bf16,
            )
        )
        epm = (ep[..., epc["power_id"]] != 0)[..., None].astype(mx.float32)
        epw = (epw * epm).sum(axis=2) / mx.maximum(epm.sum(axis=2), 1.0)
        hpv = self._cols("enemy_hpv", en).astype(mx.float32)
        frac = (hpv[..., 0] / mx.maximum(hpv[..., 1], 1.0))[..., None]
        en_x = mx.concatenate(
            [self.monster_emb(en[..., ec["monster_id"]]), symlog(hpv), frac, self._cols("enemy_flags", en).astype(mx.float32), intents, epw],
            axis=-1,
        )
        e_extra = ((self._fool_enemy(x, bf16),) if fool else ()) + ((v3_e,) if v3 else ())
        en_e = self.enemy_mlp.plus(en_x, e_extra, bf16) if e_extra else self.enemy_mlp(en_x, bf16)
        enemies = masked_mean(en_e, en_m)

        al, ac = x["allies"], C["allies"]
        allies = masked_mean(
            self.ally_mlp(
                mx.concatenate(
                    [
                        self.monster_emb(al[..., ac["monster_id"]]),
                        symlog(self._cols("ally_num", al).astype(mx.float32)),
                        (al[..., ac["hp"]].astype(mx.float32) / mx.maximum(al[..., ac["max_hp"]].astype(mx.float32), 1.0))[..., None],
                    ],
                    axis=-1,
                ),
                bf16,
            ),
            al[..., ac["present"]] != 0,
        )

        mp, mc = x["map_nodes"], C["map_nodes"]
        R, Cc = mp.shape[1], mp.shape[2]
        rows = mx.broadcast_to(self.row_emb.weight.reshape(1, R, 1, -1), (B, R, Cc, 8))
        cols = mx.broadcast_to(self.col_emb.weight.reshape(1, 1, Cc, -1), (B, R, Cc, 4))
        node_x = mx.concatenate(
            [
                self.point_emb(mx.maximum(mp[..., mc["point_type"]].astype(mx.int32), 0)),
                self._cols("map_flags", mp).astype(mx.float32),
                symlog(mp[..., mc["quest"]].astype(mx.float32))[..., None],
                bits(mp[..., mc["child_mask"]], 7, self._buf.ar[:7]),
                rows,
                cols,
            ],
            axis=-1,
        )
        if v2:
            rt, rtc = x["map_routes"], self._spec.cols["map_routes"]
            rt_f = mx.stack([rt[..., rtc[k]] for k in ROUTE_COLS], axis=-1).astype(mx.float32)
            route_x = mx.concatenate([symlog(rt_f), (rt_f[..., -1:] >= 0).astype(mx.float32)], axis=-1)
            node_e = nn.relu(_lin(self.node_mlp.l1, node_x, bf16) + _lin(self.v2_route, route_x, bf16))
        else:
            node_e = self.node_mlp(node_x, bf16)
        node_m = mp[..., mc["point_type"]] != 0
        map_e = nn.relu(_lin(self.map_proj, masked_mean(node_e.reshape(B, R * Cc, -1), node_m.reshape(B, R * Cc)), bf16))
        if v2:
            cur = (mp[..., mc["current"]] != 0)[..., None].astype(mx.float32)
            cur_x = mx.concatenate([(route_x * cur).sum(axis=(1, 2)), mx.minimum(cur.sum(axis=(1, 2)), 1.0)], axis=-1)
            map_e = map_e + _lin(self.v2_route_cur, cur_x, bf16)
        # Column-major legal destinations: exact deterministic stable argsort via tie-breaking index
        legal_cm = mx.swapaxes(mp[..., mc["legal_next"]] != 0, 1, 2).reshape(B, R * Cc)
        node_cm = mx.swapaxes(node_e, 1, 2).reshape(B, R * Cc, -1)
        sort_key = (~legal_cm).astype(mx.int32) * 1024 + mx.arange(R * Cc, dtype=mx.int32)[None, :]
        order = mx.argsort(sort_key, axis=1)[:, : self._map_ranks]
        n_legal = legal_cm.sum(axis=1, keepdims=True)
        rank_ok = (self._buf.ar[: self._map_ranks][None, :] < n_legal)[..., None].astype(mx.float32)
        ranks = nn.relu(_lin(self.map_proj, gather_rows(node_cm, order), bf16)) * rank_ok

        rw, wcol = x["rewards"], C["rewards"]
        rw_m = rw[..., wcol["reward_type"]] != 0
        item_max = self.item_emb.weight.shape[0] - 1
        rtype = rw[..., wcol["reward_type"]]
        rw_e = self.reward_mlp(
            mx.concatenate(
                [
                    self.reward_type_emb(mx.maximum(rtype.astype(mx.int32), 0)),
                    self._item(
                        mx.clip(rw[..., wcol["item_id"]].astype(mx.int32), 0, item_max),
                        {k: rtype == v for k, v in getattr(self, "_eff_reward", {}).items()},
                        T,
                    ),
                    symlog(self._cols("reward_num", rw).astype(mx.float32)),
                ],
                axis=-1,
            ),
            bf16,
        )
        rewards = masked_mean(rw_e, rw_m)

        cr = x["card_reward"]
        cr_e = self._cards(cr, None, T, bf16=bf16)
        cr_m = cr[..., C["hand"]["card_id"]] != 0
        card_reward = masked_mean(cr_e, cr_m)
        rc_e = None
        if v2:
            rc = x["reward_choices"]
            rcc = self._spec.cols["reward_choices"]
            alt_id = rc[..., rcc["alt_id"]]
            rc_e = self._cards(rc[..., self._rc_card0 :], None, T, bf16=bf16) + _lin(
                self.v2_rc_alt,
                mx.concatenate(
                    [
                        self.alt_emb(mx.clip(alt_id.astype(mx.int32), 0, self._spec.enums["CardRewardAlt"] - 1)),
                        symlog(rc[..., rcc["reward_index"]].astype(mx.float32))[..., None],
                        symlog(rc[..., rcc["option"]].astype(mx.float32))[..., None],
                    ],
                    axis=-1,
                ),
                bf16,
            )
            rc_m = (rc[..., self._rc_card0 + C["hand"]["card_id"]] != 0) | (alt_id != 0)
            card_reward = card_reward + _lin(self.v2_rc_pool, masked_mean(rc_e, rc_m), bf16)

        alts = x["card_reward_alts"]
        alt_e = nn.relu(_lin(self.alt_proj, self.alt_emb(mx.clip(alts.astype(mx.int32), 0, self._spec.enums["CardRewardAlt"] - 1)), bf16))
        alt = masked_mean(alt_e, alts != 0)

        sh, sc = x["shop"], C["shop"]
        sh_m = sh[..., sc["category"]] != 0
        shc = sh[..., sc["category"]]
        sh_kinds = {}
        for v_cat, k_cat in getattr(self, "_eff_shop", ()):
            sh_kinds[k_cat] = (sh_kinds[k_cat] | (shc == v_cat)) if k_cat in sh_kinds else (shc == v_cat)
        sh_x = mx.concatenate(
            [
                self.shop_cat_emb(mx.clip(shc.astype(mx.int32), 0, self._spec.enums["ShopCategory"] - 1)),
                self._item(mx.clip(sh[..., sc["item_id"]].astype(mx.int32), 0, item_max), sh_kinds, T),
                symlog(self._cols("shop_num", sh).astype(mx.float32)),
            ],
            axis=-1,
        )
        if v2:
            is_card = mx.zeros(sh_m.shape, dtype=mx.bool_)
            for k_cat in self._shop_card_cats:
                is_card = is_card | (shc == k_cat)
            ccard = self._emb("cards", mx.clip(sh[..., sc["item_id"]].astype(mx.int32), 0, self.card_emb.weight.shape[0] - 1), T)
            sh_e = self.shop_mlp.plus(sh_x, (_lin(self.v2_shop_card, ccard * is_card[..., None].astype(mx.float32), bf16),), bf16)
        else:
            sh_e = self.shop_mlp(sh_x, bf16)
        shop = masked_mean(sh_e, sh_m)

        rs, rsc = x["rest"], C["rest"]
        rs_m = rs[..., rsc["option_id"]] != 0
        rs_e = self.rest_mlp(
            mx.concatenate(
                [
                    self.rest_emb(mx.clip(rs[..., rsc["option_id"]].astype(mx.int32), 0, self._spec.enums["RestOption"] - 1)),
                    rs[..., rsc["enabled"]].astype(mx.float32)[..., None],
                ],
                axis=-1,
            ),
            bf16,
        )
        rest = masked_mean(rs_e, rs_m)

        ev, evc = x["event_options"], C["event_options"]
        n_ev = gi[:, C["global_i"]["event_option_n"]]
        ev_m = self._buf.ar[: ev.shape[1]][None, :] < n_ev[:, None]
        ev_x = mx.concatenate(
            [
                self.hash_emb(mx.remainder(ev[..., evc["key_hash"]].astype(mx.int32), HASH_BUCKETS)),
                self._emb("relics", mx.clip(ev[..., evc["relic_id"]].astype(mx.int32), 0, self.relic_emb.weight.shape[0] - 1), T),
                self._cols("event_flags", ev).astype(mx.float32),
                symlog(ev[..., evc["ordinal"]].astype(mx.float32))[..., None],
                ev_m.astype(mx.float32)[..., None],
            ],
            axis=-1,
        )
        if v2:
            ev_e = self.event_mlp.plus(ev_x, (self._event_extra(x, T, ev_m, bf16),), bf16)
        else:
            ev_e = self.event_mlp(ev_x, bf16)
        events = masked_mean(ev_e, ev_m)

        po, poc = x["prompt_options"], C["prompt_options"]
        n_po = gi[:, C["global_i"]["prompt_option_n"]]
        po_ar = self._buf.ar[: po.shape[1]] if po.shape[1] <= 256 else mx.arange(po.shape[1], dtype=mx.int32)
        po_m = po_ar[None, :] < n_po[:, None]
        kind = mx.clip(po[..., poc["kind_of_item"]].astype(mx.int32), 0, self._spec.enums["PromptItemKind"] - 1)
        iid = po[..., poc["item_id"]].astype(mx.int32)
        is_card = kind == self._pik_card
        is_relic = kind == self._pik_relic
        is_potion = kind == self._pik_potion
        other = ~(is_card | is_relic | is_potion)
        card32 = _lin(self.card32, T["cards"], bf16)
        item = mx.where(
            other[..., None],
            self.hash_emb(mx.remainder(iid, HASH_BUCKETS)),
            self._item(mx.clip(iid, 0, item_max), {"relics": is_relic, "potions": is_potion}, T),
        )
        item = mx.where(is_card[..., None], card32[mx.clip(iid, 0, card32.shape[0] - 1)], item)
        po_e = self.prompt_mlp(
            mx.concatenate(
                [
                    item,
                    self.pitem_emb(kind),
                    symlog(self._cols("prompt_num", po).astype(mx.float32)),
                    (po[..., poc["picked"]] > 0).astype(mx.float32)[..., None],
                ],
                axis=-1,
            ),
            bf16,
        )
        prompt = masked_mean(po_e, po_m)

        dt = mx.bfloat16 if bf16 else mx.float32
        hand_pool = (hand_e * hand_m[..., None].astype(dt)).sum(axis=1) / mx.maximum(hand_m.sum(axis=1, keepdims=True).astype(dt), 1.0)
        pooled = [
            glob, hand_pool, deck, piles, rel, pot, pow_, orbs, enemies, allies,
            map_e, rewards, card_reward, alt, shop, rest, events + prompt,
        ]
        if self._depth > 0:
            state, hand_e, en_e, pot_e = self._trunk(pooled, hand_e, hand_m, en_e, en_m, pot_e, pot_m, bf16)
        else:
            state = self.state_mlp(mx.concatenate(pooled, axis=-1), bf16)

        tables = {
            "hand": hand_e,
            "enemies": en_e,
            "potions": pot_e,
            "bank": mx.concatenate(
                [mx.zeros((B, 1, self._d), dtype=hand_e.dtype), ranks.astype(hand_e.dtype), rw_e, cr_e, alt_e, sh_e, rs_e, ev_e, po_e],
                axis=1,
            ),
            "card_table": T["cards"],
            "v4": vf,
        }
        if deck_cnt is not None:
            tables["deck_counts"] = deck_cnt
        if v2:
            tables.update(rc=rc_e, drow=drow, deck_m=dm)
        if self._cand_synergy:
            tables.update(drow=drow, deck_m=dm, rel_e=rel_e, rel_m=rel_m)
        return state, tables

    def _trunk(self, pooled, hand_e, hand_m, en_e, en_m, pot_e, pot_m, bf16: bool):
        B = hand_e.shape[0]
        H, E, P = hand_e.shape[1], en_e.shape[1], pot_e.shape[1]
        dt = mx.bfloat16 if bf16 else mx.float32
        tt = self.tok_type.astype(dt)
        seq = mx.concatenate(
            [
                mx.stack([p.astype(dt) for p in pooled], axis=1) + tt[:N_TABLES],
                hand_e.astype(dt) + tt[N_TABLES] + self.hand_pos.weight[:H].astype(dt),
                en_e.astype(dt) + tt[N_TABLES + 1] + self.enemy_pos.weight[:E].astype(dt),
                pot_e.astype(dt) + tt[N_TABLES + 2] + self.potion_pos.weight[:P].astype(dt),
            ],
            axis=1,
        )
        keep = mx.concatenate([mx.ones((B, N_TABLES), dtype=mx.bool_), hand_m, en_m, pot_m], axis=1)
        keep_4d = keep[:, None, None, :]
        h = seq
        for blk in self.blocks:
            h = blk(h, keep_4d, bf16=bf16)
        h = mx.fast.layer_norm(h, self.trunk_ln.weight.astype(dt), self.trunk_ln.bias.astype(dt), 1e-5)
        o = N_TABLES
        state = self.state_mlp(mx.concatenate([h[:, 0], masked_mean(h, keep)], axis=-1), bf16)
        return state, h[:, o : o + H], h[:, o + H : o + H + E], h[:, o + H + E :]

    def __call__(
        self,
        x: dict[str, mx.array],
        aux: bool = False,
        *,
        eff_res: dict[str, mx.array] | None = None,
        bf16: bool = False,
    ):
        if aux and not self._aux_heads:
            raise ValueError("forward(aux=True) needs aux_heads=True")
        state, tables = self.encode(x, eff_res=eff_res, bf16=bf16)
        value = self.value_head(state, bf16).squeeze(-1).astype(mx.float32)

        cand, cc = x["cand"], self._spec.cols["cand"]
        Cn = cand.shape[1]
        kind = mx.clip(cand[..., cc["kind"]].astype(mx.int32), 0, self._buf.kind_off.shape[0] - 1)

        def ptr(table: mx.array, col: str):
            i = cand[..., cc[col]].astype(mx.int32)
            ok = (i >= 0) & (i < table.shape[1])
            return gather_rows(table, mx.where(ok, i, 0)) * ok[..., None].astype(mx.float32), ok

        hand_p, hand_ok = ptr(_lin(self.c_hand, tables["hand"], bf16), "hand_slot")
        tgt_p, tgt_ok = ptr(_lin(self.c_tgt, tables["enemies"], bf16), "target_slot")
        pot_p, pot_ok = ptr(_lin(self.c_pot, tables["potions"], bf16), "potion_slot")

        oi = cand[..., cc["option_index"]].astype(mx.int32)
        off = self._buf.kind_off[kind]
        bank = _lin(self.c_opt, tables["bank"], bf16)
        n_prompt = bank.shape[1] - self._prompt_offset
        size = mx.where(self._buf.kind_prompt[kind], n_prompt, self._buf.kind_size[kind])
        opt_ok = (off > 0) & (oi >= 0) & (oi < size)
        opt_p = gather_rows(bank, mx.where(opt_ok, off + oi, 0)) * opt_ok[..., None].astype(mx.float32)

        cid = mx.clip(cand[..., cc["card_id"]].astype(mx.int32), 0, self.card_emb.weight.shape[0] - 1)
        card_t = _lin(self.c_card, tables["card_table"], bf16)
        num = mx.stack(
            [
                symlog(cand[..., cc["A"]].astype(mx.float32)),
                symlog(cand[..., cc["B"]].astype(mx.float32)),
                hand_ok.astype(mx.float32),
                tgt_ok.astype(mx.float32),
                pot_ok.astype(mx.float32),
                opt_ok.astype(mx.float32),
            ],
            axis=-1,
        )
        pre = (
            self.c_kind(kind)
            + _lin(self.c_num, num, bf16)
            + hand_p + tgt_p + pot_p + opt_p
            + card_t[cid]
            + _lin(self.c_state, state, bf16)[:, None, :]
        )
        if self._deck_counts:
            copies = mx.take_along_axis(tables["deck_counts"], cid, axis=1)
            pre = pre + _lin(self.c_copies, mx.log1p(copies)[..., None], bf16)
        if self._inputs_v2:
            pre = pre + self._v2_cand(cand, kind, tables, bf16)
        if self._inputs_v3:
            pre = pre + _lin(self.v3_pair, derived_mlx.pair_features(x, self._spec.cols, self._v3_target_all), bf16)
        if self._inputs_v4:
            pre = pre + _lin(self.v4_pair, tables["v4"]["pair"], bf16)
            pre = pre + _lin(self.v4_offer_pair, tables["v4"]["offer"], bf16)

        c_ar = self._buf.ar[:Cn] if Cn <= 256 else mx.arange(Cn, dtype=mx.int32)
        valid = c_ar[None, :] < x["cand_n"].reshape(-1, 1)
        if self._mask_drop_potion:
            valid = valid & (~self.drop_potion_masked(x, valid)[0])
        h1 = nn.relu(pre)
        if self._cand_synergy:
            h1 = self.cand_syn(h1, valid, tables["drow"], tables["deck_m"], tables["rel_e"], tables["rel_m"], bf16=bf16)
        h2 = nn.relu(_lin(self.c_l2, h1, bf16))
        logits = (h2 * _lin(self.q_state, state, bf16)[:, None, :]).sum(axis=-1) / math.sqrt(self._d) + _lin(self.c_bias, h2, bf16).squeeze(-1)
        logits = mx.where(valid, logits.astype(mx.float32), NEG)
        if aux:
            return logits, value, {
                "win_logit": self.win_head(state, bf16).squeeze(-1).astype(mx.float32),
                "combat_logit": self.combat_head(state, bf16).squeeze(-1).astype(mx.float32),
            }
        return logits, value
