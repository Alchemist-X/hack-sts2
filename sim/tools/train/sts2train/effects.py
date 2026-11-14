"""Effect descriptors as a model input (``Policy(inputs_effects=True)``, train ``--inputs-effects``; off by default).

The descriptor tables (sim/tools/effects, docs/effect-descriptors-2026-11-14.md) give every card, relic, potion and
power id a fixed row of int32 columns (up to `max_clauses` clauses of trigger / filter / frequency / condition / effect /
scope / referenced power / referenced card / pile / amounts / ..., plus item-level keyword and flag columns) and a
64-number text vector, one row per vocabulary id in the library's pinned vocabulary order.

The model reads them through one shared `EffectEncoder` (per-clause embeddings of the categorical columns, the
referenced power / card ids through a linear map of the model's own power / card embedding rows, symlog + presence of
the numeric columns, bit columns as multi-hot, a clause MLP, masked mean and max over the real clauses, the item-level
columns, the text vector and a learned kind embedding -> an MLP to `D_E`). Its output enters the model only through
zero-initialised bias-free linear outlets that add a residual to the id embedding tables (model.EFFECT_OUTLETS), so a
transplanted checkpoint computes exactly the old logits and values (docs/model-effects-2026-11-14.md).

Every column is read BY NAME from the tables' manifest (`layout`); no position or width is hard-coded. The tables
travel with the model: they are persistent buffers (in the state dict, so in every checkpoint) and the checkpoint's
spec records their descriptor version, game version and a hash per table (`ModelSpec.effects`). Loading a checkpoint
keeps its tables; `table_report` lists where they differ from the library's current tables, and
`sts2train refresh-effects` replaces them explicitly.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

EFFECT_KINDS = ("cards", "relics", "potions", "powers")
# The game version of the descriptor tables the library built from this tree reads (sim/Sts2Sim.Core is ported from
# it; sim/tools/effects/gen_effects.py --version default). STS2_EFFECTS_DIR overrides the directory.
EFFECTS_GAME_VERSION = "v0.113.0"
D_E = 128                   # encoder output width
CLAUSE_EMB = 8              # per categorical clause column
REF_DIM = 16                # referenced power / card id -> linear map of the model's own embedding row
ITEM_CAT_EMB = 4            # per categorical item-level column (parse_status)
KIND_EMB = 8
CLAUSE_H = 64
ITEM_H = 128
# Clause columns that hold a reference to another vocabulary id (-> the model's own embedding table of that kind).
REF_FIELDS = {"power_id": "powers", "card_id": "cards"}
# Clause bit-mask columns -> how their width is read from the manifest: an enum (one bit per member) or the
# "source_bits" record (bit values).
BIT_FIELDS = {"filter_mask": ("enum", "trig_filter"), "source": ("source_bits", None)}
_CLAUSE_COL = re.compile(r"^c(\d+)\.(.+)$")


def effects_dir() -> Path:
    """The library's current descriptor tables: $STS2_EFFECTS_DIR, else sim/tools/effects/out/<EFFECTS_GAME_VERSION>."""
    env = os.environ.get("STS2_EFFECTS_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "effects" / "out" / EFFECTS_GAME_VERSION


@dataclass(frozen=True)
class EffectTables:
    layout: dict                      # `layout_of(manifest)`
    rows: dict                        # kind -> int32 [V, F]
    text: dict                        # kind -> float32 [V, T]
    vocab: dict                       # kind -> list of ids (row order)
    source: str


def layout_of(manifest: dict) -> dict:
    """What the encoder's shape depends on (the manifest's column names, enum sizes, text width) + provenance."""
    return {"descriptor_version": manifest["descriptor_version"], "game_version": manifest["game_version"],
            "fields": list(manifest["fields"]), "max_clauses": int(manifest["max_clauses"]),
            "clause_fields": list(manifest["clause_fields"]) + list(manifest.get("clause_fields_v2", [])),
            "enums": {k: len(v) for k, v in manifest["enums"].items()},
            "source_bits": dict(manifest.get("source_bits", {})), "text_dim": int(manifest["text_dim"])}


def same_layout(a: dict, b: dict) -> bool:
    keys = ("fields", "max_clauses", "clause_fields", "enums", "source_bits", "text_dim")
    return all(a.get(k) == b.get(k) for k in keys)


@functools.lru_cache(maxsize=4)
def _load(path: str) -> EffectTables:
    p = Path(path)
    man = json.loads((p / "manifest.json").read_text())
    layout = layout_of(man)
    rows, text, vocab = {}, {}, {}
    for k in EFFECT_KINDS:
        t = json.loads((p / man["tables"][k]["json"]).read_text())
        tv = json.loads((p / man["tables"][k]["text"]).read_text())
        if t["fields"] != layout["fields"] or tv["vocab"] != t["vocab"] or len(t["rows"]) != len(t["vocab"]):
            raise ValueError(f"{p}: table {k} does not match its manifest / text vectors")
        rows[k] = np.asarray(t["rows"], dtype=np.int32).reshape(len(t["rows"]), len(layout["fields"]))
        text[k] = np.asarray(tv["rows"], dtype=np.float32).reshape(len(tv["rows"]), layout["text_dim"])
        vocab[k] = list(t["vocab"])
        rows[k].setflags(write=False)
        text[k].setflags(write=False)
    return EffectTables(layout=layout, rows=rows, text=text, vocab=vocab, source=str(p))


def load_tables(path: str | os.PathLike | None = None) -> EffectTables:
    """The descriptor tables of `path` (default `effects_dir()`), cached per process."""
    return _load(str(Path(path or effects_dir()).resolve()))


def table_hash(rows: np.ndarray, text: np.ndarray) -> str:
    """16 hex digits over the int32 rows (little-endian) and the float32 text vectors."""
    h = hashlib.sha256()
    h.update(np.ascontiguousarray(rows, dtype="<i4").tobytes())
    h.update(np.ascontiguousarray(text, dtype="<f4").tobytes())
    return h.hexdigest()[:16]


def vocab_hash(names) -> str:
    return hashlib.sha256("\n".join(names).encode()).hexdigest()[:16]


def fit(tables: EffectTables, kind: str, n: int) -> tuple[np.ndarray, np.ndarray]:
    """The first `n` rows of a table (the model's vocabulary size; the tables follow the pinned order, so a smaller
    vocabulary is a prefix). Refused when the table has fewer rows."""
    r = tables.rows[kind]
    if r.shape[0] < n:
        raise ValueError(f"effect table {kind} ({tables.source}) has {r.shape[0]} rows, the model's vocabulary {n}")
    return r[:n], tables.text[kind][:n]


def spec_record(tables: EffectTables, sizes: dict) -> dict:
    """`ModelSpec.effects` for a model whose vocabularies have `sizes` ({kind: rows}) and reads `tables`."""
    rec = dict(tables.layout)
    rec["source"] = tables.source
    rec["kinds"] = {}
    for k in EFFECT_KINDS:
        r, t = fit(tables, k, int(sizes[k]))
        rec["kinds"][k] = {"rows": int(sizes[k]), "hash": table_hash(r, t),
                           "vocab_hash": vocab_hash(tables.vocab[k][: int(sizes[k])])}
    return rec


def check_vocab(tables: EffectTables, schema_vocab: dict) -> None:
    """The tables' ids must be the library's vocabulary lists in order (`schema_vocab`: {kind: names}); raises."""
    bad = []
    for k in EFFECT_KINDS:
        lib = list(schema_vocab[k])
        if tables.vocab[k][: len(lib)] != lib:
            n = next((i for i, (a, b) in enumerate(zip(tables.vocab[k], lib)) if a != b), min(len(lib),
                                                                                             len(tables.vocab[k])))
            bad.append(f"{k}: library {len(lib)} ids, tables {len(tables.vocab[k])}, first difference at row {n}")
    if bad:
        raise ValueError(f"the effect tables of {tables.source} do not follow the library's vocabularies ("
                         + "; ".join(bad) + "): regenerate them (python3 sim/tools/effects/gen_effects.py)")


def table_report(record: dict | None, tables: EffectTables) -> list[str]:
    """Differences between a model's tables (its spec record) and `tables` (the library's current ones), as
    sentences; empty when they are the same."""
    if not record:
        return []
    out = []
    if not same_layout(record, tables.layout):
        out.append(f"effect descriptors: the model's column layout (descriptor version {record.get('descriptor_version')}"
                   f") differs from {tables.source} (version {tables.layout['descriptor_version']}); the model keeps "
                   "its tables (refresh-effects needs the same layout)")
        return out
    for k in EFFECT_KINDS:
        rk = record["kinds"][k]
        if tables.rows[k].shape[0] < rk["rows"]:
            out.append(f"effect table {k}: the library's has {tables.rows[k].shape[0]} rows, the model {rk['rows']}")
            continue
        r, t = fit(tables, k, rk["rows"])
        if vocab_hash(tables.vocab[k][: rk["rows"]]) != rk.get("vocab_hash"):
            out.append(f"effect table {k}: the library's ids are not the model's (vocabulary hash differs)")
        elif table_hash(r, t) != rk["hash"]:
            out.append(f"effect table {k}: the model's tables (hash {rk['hash']}, {record.get('game_version')}) differ "
                       f"from the library's ({table_hash(r, t)}, {tables.layout['game_version']}); the model keeps its "
                       "own (`sts2train refresh-effects` to replace them)")
    return out


def symlog(x: torch.Tensor) -> torch.Tensor:
    return torch.sign(x) * torch.log1p(torch.abs(x))


def bits(x: torch.Tensor, n: int) -> torch.Tensor:
    shifts = torch.arange(n, device=x.device)
    return ((x.long().unsqueeze(-1) >> shifts) & 1).to(torch.float32)


class EffectEncoder(nn.Module):
    """Descriptor rows of one kind -> [V, D_E]. Shared by the four kinds (+ a learned kind embedding). Built from the
    `layout` (column names, enum sizes, text width) only; reads every column by name."""

    def __init__(self, layout: dict, ref_dims: dict, d_e: int = D_E):
        super().__init__()
        f = {name: i for i, name in enumerate(layout["fields"])}
        K = layout["max_clauses"]
        enums = layout["enums"]
        self.K = K
        self.cat, self.ref, self.bit, self.num = [], [], [], []      # (field, columns [K]) per group
        bit_w = {}
        for cf in layout["clause_fields"]:
            idx = [f[f"c{k}.{cf}"] for k in range(K)]
            if cf in REF_FIELDS:
                self.ref.append((cf, idx))
            elif cf in BIT_FIELDS:
                how, name = BIT_FIELDS[cf]
                bit_w[cf] = enums[name] if how == "enum" else max(1, max(layout["source_bits"].values()).bit_length())
                self.bit.append((cf, idx))
            elif cf in enums:
                self.cat.append((cf, idx))
            else:
                self.num.append((cf, idx))
        self.bit_w = bit_w
        for name, idx in self.cat + self.ref + self.bit + self.num:
            self.register_buffer(f"_ix_c_{name}", torch.tensor(idx, dtype=torch.long), persistent=False)
        self.cat_emb = nn.ModuleDict({name: nn.Embedding(max(enums[name], 1), CLAUSE_EMB) for name, _ in self.cat})
        self.ref_proj = nn.ModuleDict({name: nn.Linear(ref_dims[REF_FIELDS[name]], REF_DIM, bias=False)
                                       for name, _ in self.ref})
        clause_in = (len(self.cat) * CLAUSE_EMB + len(self.ref) * REF_DIM + sum(bit_w.values()) + 2 * len(self.num))
        self.clause_mlp = nn.Sequential(nn.Linear(clause_in, CLAUSE_H), nn.ReLU(), nn.Linear(CLAUSE_H, CLAUSE_H),
                                        nn.ReLU())
        # item-level columns in name order: the encoder's input order never depends on the columns' positions
        item = sorted(n for n in layout["fields"] if not _CLAUSE_COL.match(n))
        self.multi = [n for n in item if ":" in n]
        self.item_cat = [n for n in item if ":" not in n and n in enums]
        self.item_num = [n for n in item if ":" not in n and n not in enums]
        self.register_buffer("_ix_multi", torch.tensor([f[n] for n in self.multi], dtype=torch.long), persistent=False)
        self.register_buffer("_ix_inum", torch.tensor([f[n] for n in self.item_num], dtype=torch.long),
                             persistent=False)
        self._ix_icat = {n: f[n] for n in self.item_cat}
        self.item_cat_emb = nn.ModuleDict({n: nn.Embedding(max(enums[n], 1), ITEM_CAT_EMB) for n in self.item_cat})
        self._n_clauses = f["n_clauses"]
        self.kind_emb = nn.Embedding(len(EFFECT_KINDS), KIND_EMB)
        item_in = (2 * CLAUSE_H + len(self.multi) + len(self.item_cat) * ITEM_CAT_EMB + 2 * len(self.item_num)
                   + layout["text_dim"] + KIND_EMB)
        self.item_mlp = nn.Sequential(nn.Linear(item_in, ITEM_H), nn.ReLU(), nn.Linear(ITEM_H, d_e))
        self.d_e = d_e

    def forward(self, rows: torch.Tensor, text: torch.Tensor, kind: int, refs: dict) -> torch.Tensor:
        """rows [V, F] int, text [V, T] float, kind = EFFECT_KINDS index, refs {"cards": [Vc, dc], "powers": [Vp, dp]}
        (the model's own embedding tables) -> [V, D_E]."""
        V = rows.shape[0]
        dt = text.dtype
        col = lambda name: rows.index_select(1, getattr(self, f"_ix_c_{name}"))  # noqa: E731   [V, K]
        parts = []
        for name, _ in self.cat:
            parts.append(self.cat_emb[name](col(name).clamp(0, self.cat_emb[name].num_embeddings - 1).long()))
        for name, _ in self.ref:
            table = refs[REF_FIELDS[name]]
            ids = col(name).long()
            ids = torch.where((ids >= 0) & (ids < table.shape[0]), ids, torch.ones_like(ids))   # outside: "?"
            parts.append(self.ref_proj[name](F.embedding(ids, table)))
        for name, _ in self.bit:
            parts.append(bits(col(name), self.bit_w[name]).to(dt))
        if self.num:
            x = torch.stack([col(name) for name, _ in self.num], -1).float()
            parts += [symlog(x).to(dt), (x != 0).to(dt)]
        h = self.clause_mlp(torch.cat([p.to(dt) for p in parts], -1))                      # [V, K, H]
        n = rows[:, self._n_clauses].long()
        m = (torch.arange(self.K, device=rows.device).view(1, -1) < n.view(-1, 1)).unsqueeze(-1).to(h.dtype)
        mean = (h * m).sum(1) / m.sum(1).clamp_min(1.0)
        mx = (h * m).amax(1)                    # h >= 0 (ReLU): the masked max, 0 for an item without clauses
        item = [mean, mx, rows.index_select(1, self._ix_multi).float().clamp(0, 1).to(h.dtype)]
        for name in self.item_cat:
            e = self.item_cat_emb[name]
            item.append(e(rows[:, self._ix_icat[name]].clamp(0, e.num_embeddings - 1).long()).to(h.dtype))
        if self.item_num:
            x = rows.index_select(1, self._ix_inum).float()
            item += [symlog(x).to(h.dtype), (x != 0).to(h.dtype)]
        item += [text.to(h.dtype), self.kind_emb.weight[kind].to(h.dtype).expand(V, -1)]
        return self.item_mlp(torch.cat(item, -1))
