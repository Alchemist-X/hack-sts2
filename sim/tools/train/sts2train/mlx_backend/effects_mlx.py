"""Pure MLX port of sts2train.effects.EffectEncoder.

Character-for-character parameter-name compatible with PyTorch `EffectEncoder`,
supporting multi-part upgraded layouts (`clause_ext`, `item_ext`) and `mx.compile`.
"""

from __future__ import annotations

import mlx.core as mx
import mlx.nn as nn

from ..effects import (
    CLAUSE_EMB,
    CLAUSE_H,
    D_E,
    EFFECT_KINDS,
    ITEM_CAT_EMB,
    ITEM_H,
    KIND_EMB,
    REF_DIM,
    canonical_part,
    clause_columns,
    encoder_parts,
    _bit_width,
)


def _symlog(x: mx.array) -> mx.array:
    return mx.sign(x) * mx.log1p(mx.abs(x))


def _bits(x: mx.array, n: int) -> mx.array:
    shifts = mx.arange(n, dtype=mx.int32)
    return ((mx.expand_dims(x.astype(mx.int32), -1) >> shifts) & 1).astype(mx.float32)


class _Bufs:
    """Plain non-dict/non-list container for non-trainable MLX buffer arrays (excluded from module.parameters())."""
    pass


class Seq2(nn.Module):
    """2-layer Sequential matching PyTorch `nn.Sequential(Linear, ReLU, Linear[, ReLU])` (`l0`/`l2` <-> `0`/`2`)."""

    def __init__(self, d_in: int, d_hid: int, d_out: int, out_relu: bool = False):
        super().__init__()
        self.l0 = nn.Linear(d_in, d_hid)
        self.l2 = nn.Linear(d_hid, d_out)
        self._out_relu = out_relu

    def __call__(self, x: mx.array, bf16: bool = False) -> mx.array:
        l0, l2 = self.l0, self.l2
        if bf16:
            xb = x.astype(mx.bfloat16)
            h = nn.relu(xb @ l0.weight.astype(mx.bfloat16).T + l0.bias.astype(mx.bfloat16))
            y = h @ l2.weight.astype(mx.bfloat16).T + l2.bias.astype(mx.bfloat16)
            return nn.relu(y) if self._out_relu else y
        h = nn.relu(l0(x))
        y = l2(h)
        return nn.relu(y) if self._out_relu else y

    def from_pre(self, pre: mx.array, bf16: bool = False) -> mx.array:
        l2 = self.l2
        h = nn.relu(pre)
        if bf16:
            y = h.astype(mx.bfloat16) @ l2.weight.astype(mx.bfloat16).T + l2.bias.astype(mx.bfloat16)
            return nn.relu(y) if self._out_relu else y
        y = l2(h)
        return nn.relu(y) if self._out_relu else y


def _lin(layer: nn.Linear, x: mx.array, bf16: bool = False) -> mx.array:
    if bf16:
        xb = x if x.dtype == mx.bfloat16 else x.astype(mx.bfloat16)
        y = xb @ layer.weight.astype(mx.bfloat16).T
        if "bias" in layer:
            y = y + layer.bias.astype(mx.bfloat16)
        return y
    return layer(x)


class EffectEncoderMLX(nn.Module):
    """Exact MLX port of `sts2train.effects.EffectEncoder`."""

    def __init__(self, layout: dict, ref_dims: dict, d_e: int = D_E):
        super().__init__()
        f = {name: i for i, name in enumerate(layout["fields"])}
        K = int(layout["max_clauses"])
        enums = layout["enums"]
        self._K = K
        self._d_e = d_e
        self._columns = clause_columns(layout)
        self._parts = encoder_parts(layout)
        canon = canonical_part(layout)

        cat, ref, bit, num = [], [], [], []
        bit_w = {}
        for cf in layout["clause_fields"]:
            idx = [f[f"c{k}.{cf}"] for k in range(K)]
            how, arg = self._columns[cf]
            if how == "ref":
                ref.append((cf, idx))
            elif how in ("bits", "source_bits"):
                bit_w[cf] = _bit_width(layout, how, arg)
                bit.append((cf, idx))
            elif how == "enum":
                cat.append((cf, idx))
            else:
                num.append((cf, idx))

        self._buf = _Bufs()
        self._buf.ix_c = {name: mx.array(idx, dtype=mx.int32) for name, idx in (cat + ref + bit + num)}
        self._buf.k_ar = mx.arange(K, dtype=mx.int32)[None, :]

        self.cat_emb = {name: nn.Embedding(max(enums[self._columns[name][1]], 1), CLAUSE_EMB) for name, _ in cat}
        self._ref_kind = {name: self._columns[name][1] for name, _ in ref}
        self.ref_proj = {name: nn.Linear(ref_dims[self._ref_kind[name]], REF_DIM, bias=False) for name, _ in ref}
        self.clause_mlp = Seq2(self._clause_width(self._parts[0]), CLAUSE_H, CLAUSE_H, out_relu=True)

        self._buf.ix_multi = [mx.array([f[n] for n in p["multi"]], dtype=mx.int32) for p in self._parts]
        self._buf.ix_inum = [mx.array([f[n] for n in p["item_num"]], dtype=mx.int32) for p in self._parts]
        self._ix_icat = {n: f[n] for n in canon["item_cat"]}
        self.item_cat_emb = {n: nn.Embedding(max(enums[n], 1), ITEM_CAT_EMB) for n in canon["item_cat"]}
        self._n_clauses = f["n_clauses"]
        self.kind_emb = nn.Embedding(len(EFFECT_KINDS), KIND_EMB)
        item_in = 2 * CLAUSE_H + self._item_width(self._parts[0]) + int(layout["text_dim"]) + KIND_EMB
        self.item_mlp = Seq2(item_in, ITEM_H, d_e, out_relu=False)

        self.clause_ext = {}
        self.item_ext = {}
        for i, p in enumerate(self._parts[1:], 1):
            cw, iw = self._clause_width(p), self._item_width(p)
            if cw:
                self.clause_ext[f"p{i}"] = nn.Linear(cw, CLAUSE_H, bias=False)
            if iw:
                self.item_ext[f"p{i}"] = nn.Linear(iw, ITEM_H, bias=False)

    @staticmethod
    def _clause_width(p: dict) -> int:
        return (
            len(p["cat"]) * CLAUSE_EMB
            + len(p["ref"]) * REF_DIM
            + sum(hi - lo for _, lo, hi in p["bits"])
            + 2 * len(p["num"])
        )

    @staticmethod
    def _item_width(p: dict) -> int:
        return len(p["multi"]) + len(p["item_cat"]) * ITEM_CAT_EMB + 2 * len(p["item_num"])

    def _clause_x(self, p: dict, rows: mx.array, refs: dict, bf16: bool) -> mx.array:
        ix_c = self._buf.ix_c
        parts = []
        for name in p["cat"]:
            e = self.cat_emb[name]
            ids = mx.clip(mx.take(rows, ix_c[name], axis=1).astype(mx.int32), 0, e.weight.shape[0] - 1)
            parts.append(e(ids))
        for name in p["ref"]:
            table = refs[self._ref_kind[name]]
            ids = mx.take(rows, ix_c[name], axis=1).astype(mx.int32)
            ids = mx.where((ids >= 0) & (ids < table.shape[0]), ids, 1)
            parts.append(_lin(self.ref_proj[name], table[ids], bf16))
        for name, lo, hi in p["bits"]:
            b = _bits(mx.take(rows, ix_c[name], axis=1), hi)
            parts.append(b if lo == 0 else b[..., lo:])
        if p["num"]:
            x = mx.stack([mx.take(rows, ix_c[name], axis=1) for name in p["num"]], axis=-1).astype(mx.float32)
            parts += [_symlog(x), (x != 0).astype(mx.float32)]
        return mx.concatenate([q.astype(mx.float32) for q in parts], axis=-1)

    def _item_x(self, i: int, p: dict, rows: mx.array) -> list[mx.array]:
        item = [mx.clip(mx.take(rows, self._buf.ix_multi[i], axis=1).astype(mx.float32), 0.0, 1.0)]
        for name in p["item_cat"]:
            e = self.item_cat_emb[name]
            ids = mx.clip(rows[:, self._ix_icat[name]].astype(mx.int32), 0, e.weight.shape[0] - 1)
            item.append(e(ids).astype(mx.float32))
        if p["item_num"]:
            x = mx.take(rows, self._buf.ix_inum[i], axis=1).astype(mx.float32)
            item += [_symlog(x), (x != 0).astype(mx.float32)]
        return item

    def __call__(self, rows: mx.array, text: mx.array, kind: int, refs: dict, bf16: bool = False) -> mx.array:
        V = rows.shape[0]
        x0 = self._clause_x(self._parts[0], rows, refs, bf16)
        if self.clause_ext:
            pre = _lin(self.clause_mlp.l0, x0, bf16)
            for i_str, lin in self.clause_ext.items():
                pre = pre + _lin(lin, self._clause_x(self._parts[int(i_str[1:])], rows, refs, bf16), bf16)
            h = self.clause_mlp.from_pre(pre, bf16)
        else:
            h = self.clause_mlp(x0, bf16)

        n = rows[:, self._n_clauses].astype(mx.int32)
        m = (self._buf.k_ar < n[:, None])[..., None].astype(mx.float32)
        hm = h * m
        mean = hm.sum(axis=1) / mx.maximum(m.sum(axis=1), 1.0)
        mx_v = mx.max(hm, axis=1)

        item = [mean, mx_v] + self._item_x(0, self._parts[0], rows)
        k_emb = mx.broadcast_to(self.kind_emb.weight[kind].astype(mx.float32)[None, :], (V, KIND_EMB))
        item += [text.astype(mx.float32), k_emb]
        y0 = mx.concatenate(item, axis=-1)
        if self.item_ext:
            pre = _lin(self.item_mlp.l0, y0, bf16)
            for i_str, lin in self.item_ext.items():
                pre = pre + _lin(lin, mx.concatenate(self._item_x(int(i_str[1:]), self._parts[int(i_str[1:])], rows), axis=-1), bf16)
            return self.item_mlp.from_pre(pre, bf16)
        return self.item_mlp(y0, bf16)
