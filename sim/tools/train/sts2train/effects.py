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
from dataclasses import dataclass, field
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
# How a clause column is read: ("enum", E) an embedding of the manifest's enum E (size = len(enums[E])), ("bits", E)
# one bit per member of enum E (a mask), ("source_bits", None) the bit values of the manifest's "source_bits",
# ("ref", kind) an id of the model's own `kind` vocabulary (through a linear map of its embedding row), ("num", None) a
# number (symlog + presence). A manifest from descriptor version 4 on (gen_effects.py, 2026-11-14 night) states this for
# every clause column ("clause_columns"); for an older manifest the rule is: the names below, else a column named like
# an enum is that enum, else a number (exactly the descriptor-version-2 encoder of model/v0113-effects).
CLAUSE_COLUMN_FALLBACK = {
    "power_id": ("ref", "powers"), "card_id": ("ref", "cards"),
    "filter_mask": ("bits", "trig_filter"), "source": ("source_bits", None),
    # descriptor version 3
    "obj_mask": ("bits", "trig_filter"),
    # descriptor version 4: the upgraded copies read the base column's enum; trig_power / trig_card are ids
    "freq_n_kind": ("enum", "amount_kind"), "freq_upg": ("enum", "freq"), "amount_kind_upg": ("enum", "amount_kind"),
    "obj_mask_upg": ("bits", "trig_filter"), "duration_upg": ("enum", "duration"), "pile_to": ("enum", "pile"),
    "trig_power": ("ref", "powers"), "trig_card": ("ref", "cards"),
    # descriptor version 6: the card a clause acts on is an id
    "obj_card": ("ref", "cards"),
    # descriptor version 7: qualifier bits, the condition's status, the affliction (named like its enum: read by name)
    "flags": ("bits", "flags"), "cond_power": ("ref", "powers"),
}
COLUMN_HOW = ("enum", "bits", "source_bits", "ref", "num")
# kept for readers of the old names
REF_FIELDS = {k: v[1] for k, v in CLAUSE_COLUMN_FALLBACK.items() if v[0] == "ref"}
BIT_FIELDS = {k: (("enum", v[1]) if v[0] == "bits" else ("source_bits", None))
              for k, v in CLAUSE_COLUMN_FALLBACK.items() if v[0] in ("bits", "source_bits")}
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
    enum_names: dict = field(default_factory=dict)      # enum -> member names (the manifest's lists)


def layout_of(manifest: dict) -> dict:
    """What the encoder's shape depends on (the manifest's column names, enum sizes, text width, and, from descriptor
    version 4 on, how each clause column is read) + provenance. The clause columns are every `clause_fields*` list of
    the manifest (v1, v2, v3, v4, ... in that order; each version appends)."""
    cf = list(manifest["clause_fields"])
    extra = sorted((k for k in manifest if re.fullmatch(r"clause_fields_v\d+", k)), key=lambda k: int(k[15:]))
    for k in extra:
        cf += list(manifest[k])
    out = {"descriptor_version": manifest["descriptor_version"], "game_version": manifest["game_version"],
           "fields": list(manifest["fields"]), "max_clauses": int(manifest["max_clauses"]), "clause_fields": cf,
           "enums": {k: len(v) for k, v in manifest["enums"].items()},
           "source_bits": dict(manifest.get("source_bits", {})), "text_dim": int(manifest["text_dim"])}
    if manifest.get("clause_columns"):
        out["clause_columns"] = {k: list(v) for k, v in manifest["clause_columns"].items()}
    return out


def same_layout(a: dict, b: dict) -> bool:
    keys = ("fields", "max_clauses", "clause_fields", "enums", "source_bits", "text_dim")
    return all(a.get(k) == b.get(k) for k in keys) and clause_columns(a) == clause_columns(b)


def clause_columns(layout: dict) -> dict:
    """{clause column: (how, enum or kind)} for every clause column of `layout` (see CLAUSE_COLUMN_FALLBACK): the
    manifest's own "clause_columns" when it has them, else the fallback rule. Raises on a column the layout cannot
    read (an unknown enum, an unknown way of reading)."""
    stated = layout.get("clause_columns") or {}
    enums = layout["enums"]
    out = {}
    for cf in layout["clause_fields"]:
        if cf in stated:
            how, arg = stated[cf][0], (stated[cf][1] if len(stated[cf]) > 1 else None)
        elif cf in CLAUSE_COLUMN_FALLBACK:
            how, arg = CLAUSE_COLUMN_FALLBACK[cf]
        elif cf in enums:
            how, arg = "enum", cf
        else:
            how, arg = "num", None
        if how not in COLUMN_HOW:
            raise ValueError(f"effect descriptors: clause column {cf}: unknown way of reading {how!r}")
        if how in ("enum", "bits") and arg not in enums:
            raise ValueError(f"effect descriptors: clause column {cf} reads enum {arg!r}, which the manifest lacks")
        if how == "ref" and arg not in ("cards", "powers", "relics", "potions"):
            raise ValueError(f"effect descriptors: clause column {cf} refers to an unknown vocabulary {arg!r}")
        out[cf] = (how, arg)
    return out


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
    return EffectTables(layout=layout, rows=rows, text=text, vocab=vocab, source=str(p),
                        enum_names={k: list(v) for k, v in man["enums"].items()})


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
    if tables.enum_names:
        rec["enum_names"] = {k: list(v) for k, v in tables.enum_names.items()}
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
                   f", {len(record.get('fields', []))} columns, {record.get('game_version')}) differs from "
                   f"{tables.source} (version {tables.layout['descriptor_version']}, {len(tables.layout['fields'])} "
                   "columns); the model keeps its tables (`sts2train refresh-effects --extend` upgrades it keeping what "
                   "it learned when the new layout only appends; `--new-layout` rebuilds the encoder for the new "
                   "layout and zeroes the outlets)")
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


LAYOUT_KEYS = ("descriptor_version", "game_version", "fields", "max_clauses", "clause_fields", "enums", "source_bits",
               "text_dim", "clause_columns")


def extend_layout(record: dict, tables: EffectTables, old_enum_names: dict | None = None) -> tuple[dict, dict]:
    """The function-preserving upgrade of a model's descriptor layout (`record`, its spec record: layout keys, maybe
    "encoder_parts" and "enum_names") to the layout of `tables`, when the new layout only APPENDS to the old one:

    - enum members appended at the end of an existing enum (the old members keep their names and indices): the
      embeddings of the columns that read it grow (the old rows are kept, the new rows start at zero), a bits column
      that reads it gets the new bit positions in the new input part;
    - columns added (clause columns, item-level columns; `max_clauses` may grow): read by a new input part whose
      first-layer extensions start at zero;
    - rows whose values change (corrected descriptions): nothing to do in the weights.

    Refused (ValueError naming every problem): a removed column, a column now read another way, a removed or renamed
    enum member, a member inserted before the end, `max_clauses` shrinking, another text width, a changed source bit.
    The member names are checked against `old_enum_names` (the old tables' lists) or the record's own "enum_names";
    without either, refused (an enum that only grew in size may still have been reordered).

    Returns (the new record without "kinds": the new layout + "encoder_parts" + "enum_names", a summary: the new part
    (None when nothing was added), the grown enums {name: [old size, new size]}, the added columns)."""
    old = {k: record[k] for k in LAYOUT_KEYS if k in record}
    new = tables.layout
    problems = []
    names_old = old_enum_names or record.get("enum_names")
    if not names_old:
        raise ValueError("effect descriptor upgrade: the model's record has no enum member names; pass the tables it "
                         "was trained with (--old-tables) so that appended members can be told from reordered ones")
    names_new = tables.enum_names
    for e, n in old["enums"].items():
        if e not in new["enums"]:
            problems.append(f"enum {e} was removed")
            continue
        if len(names_old.get(e, [])) != n:
            problems.append(f"enum {e}: the old member list has {len(names_old.get(e, []))} names, the record {n}")
        elif names_new.get(e, [])[:n] != list(names_old[e]):
            problems.append(f"enum {e}: the first {n} members are not the old ones in the old order "
                            f"(first difference at index "
                            f"{next((i for i, (a, b) in enumerate(zip(names_new.get(e, []), names_old[e])) if a != b), n)})")
    old_fields, new_fields = set(old["fields"]), set(new["fields"])
    gone = sorted(old_fields - new_fields)
    if gone:
        problems.append(f"{len(gone)} columns were removed ({', '.join(gone[:6])}{' ...' if len(gone) > 6 else ''})")
    if int(new["max_clauses"]) < int(old["max_clauses"]):
        problems.append(f"max_clauses shrank ({old['max_clauses']} -> {new['max_clauses']})")
    if int(new["text_dim"]) != int(old["text_dim"]):
        problems.append(f"the text vector width changed ({old['text_dim']} -> {new['text_dim']})")
    for b, v in old.get("source_bits", {}).items():
        if new.get("source_bits", {}).get(b) != v:
            problems.append(f"source bit {b} changed ({v} -> {new.get('source_bits', {}).get(b)})")
    co, cn = clause_columns(old), clause_columns(new)
    for c, how in co.items():
        if c in cn and tuple(cn[c]) != tuple(how):
            problems.append(f"clause column {c} is read as {list(cn[c])}, was {list(how)}")
        elif c not in cn:
            problems.append(f"clause column {c} was removed")
    io, inew = item_columns(old), item_columns(new)
    for c, how in io.items():
        if c in inew and inew[c] != how:
            problems.append(f"item column {c} is read as {inew[c]}, was {how}")
    if problems:
        raise ValueError("effect descriptor upgrade refused (the new layout does not only append to the model's): "
                         + "; ".join(problems))
    parts = encoder_parts(dict(old, encoder_parts=record.get("encoder_parts")))     # a former upgrade's parts
    canon = canonical_part(new)
    seen = {k: {n for p in parts for n in p[k]} for k in PART_KEYS if k != "bits"}
    bit_hi = {}
    for p in parts:
        for n, lo, hi in p["bits"]:
            bit_hi[n] = max(bit_hi.get(n, 0), hi)
    add = {k: [] for k in PART_KEYS}
    for k in PART_KEYS:
        if k == "bits":
            for n, _, w in canon["bits"]:
                if bit_hi.get(n, 0) < w:
                    add["bits"].append([n, bit_hi.get(n, 0), w])
        else:
            add[k] = [n for n in canon[k] if n not in seen[k]]
    new_part = add if any(add[k] for k in PART_KEYS) else None
    rec = {k: copy_json(new[k]) for k in LAYOUT_KEYS if k in new}
    rec["encoder_parts"] = parts + ([new_part] if new_part else [])
    rec["enum_names"] = {k: list(v) for k, v in names_new.items()}
    summary = {"new_part": new_part,
               "grown_enums": {e: [n, new["enums"][e]] for e, n in old["enums"].items() if new["enums"][e] > n},
               "new_enums": sorted(set(new["enums"]) - set(old["enums"])),
               "new_columns": [c for c in new["fields"] if c not in old_fields],
               "max_clauses": [int(old["max_clauses"]), int(new["max_clauses"])],
               "descriptor_version": [old.get("descriptor_version"), new.get("descriptor_version")]}
    return rec, summary


def extend_encoder(old: "EffectEncoder", record: dict, ref_dims: dict, *, init_seed: int = 0):
    """The encoder for `record` (`extend_layout`'s) carrying everything of `old`: every old tensor copied, an embedding
    whose enum grew keeps its rows (new rows zero), the first-layer extensions of the new part zero, a module for a new
    column drawn from `init_seed`. Returns (encoder, grown, new, zero): the names (relative to the encoder) of the
    tensors that grew, are new, and are the zero extensions. The encoder is on the CPU in float32."""
    old_sd = {k: v.detach().clone().cpu().float() for k, v in old.state_dict().items()}
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(int(init_seed))
        enc = EffectEncoder(record, ref_dims, d_e=old.d_e)
    sd = enc.state_dict()
    missing = sorted(set(old_sd) - set(sd))
    if missing:
        raise ValueError(f"effect descriptor upgrade: the new encoder lacks {missing}")
    grown, new, zero = [], [], []
    mods = dict(enc.named_modules())
    for key, v in sd.items():
        if key in old_sd:
            o = old_sd[key].to(v.dtype)
            if o.shape == v.shape:
                sd[key] = o
                continue
            mod = mods.get(key.rsplit(".", 1)[0])
            if not (isinstance(mod, nn.Embedding) and o.dim() == 2 and o.shape[1] == v.shape[1]
                    and o.shape[0] < v.shape[0]):
                raise ValueError(f"effect descriptor upgrade: {key} {tuple(o.shape)} -> {tuple(v.shape)} is not an "
                                 "embedding that grew")
            w = v.new_zeros(v.shape)
            w[: o.shape[0]] = o
            sd[key] = w
            grown.append(key)
        else:
            new.append(key)
            if key.startswith(("clause_ext.", "item_ext.")):
                sd[key] = torch.zeros_like(v)
                zero.append(key)
    enc.load_state_dict(sd)
    return enc, grown, new, zero


def copy_json(v):
    return json.loads(json.dumps(v))


def changed_items(old_rows: np.ndarray, old_text: np.ndarray, old_fields: list, tables: EffectTables, kind: str
                  ) -> np.ndarray:
    """Row indices (vocabulary ids) of `kind` whose descriptor differs between the old rows (`old_fields` layout) and
    `tables`: a value of an old column (read by name), the text vector, or any non-zero value in a column the old
    layout lacks."""
    n = old_rows.shape[0]
    r, t = fit(tables, kind, n)
    pos = {c: i for i, c in enumerate(tables.layout["fields"])}
    idx = [pos[c] for c in old_fields]
    diff = (r[:, idx] != old_rows).any(1) | (t != old_text).any(1)
    extra = [i for c, i in pos.items() if c not in set(old_fields)]
    if extra:
        diff |= (r[:, extra] != 0).any(1)
    return np.nonzero(diff)[0]


def symlog(x: torch.Tensor) -> torch.Tensor:
    return torch.sign(x) * torch.log1p(torch.abs(x))


def bits(x: torch.Tensor, n: int) -> torch.Tensor:
    shifts = torch.arange(n, device=x.device)
    return ((x.long().unsqueeze(-1) >> shifts) & 1).to(torch.float32)


PART_KEYS = ("cat", "ref", "bits", "num", "multi", "item_cat", "item_num")


def _bit_width(layout: dict, how: str, arg) -> int:
    if how == "bits":
        return int(layout["enums"][arg])
    return max(1, max(layout["source_bits"].values()).bit_length())


def item_columns(layout: dict) -> dict:
    """{item-level column: "multi" | "cat" | "num"} (how the encoder reads it: a 0/1 mask entry, an embedding of the
    enum of the same name, a number)."""
    enums = layout["enums"]
    return {n: ("multi" if ":" in n else "cat" if n in enums else "num")
            for n in layout["fields"] if not _CLAUSE_COL.match(n)}


def canonical_part(layout: dict) -> dict:
    """The encoder's input of a fresh encoder for `layout`, as one part: every clause column grouped by how it is read
    (categorical, id, bits [name, lo, hi], number; in the manifest's clause-column order) and every item-level column
    (mask, categorical, number; in name order). A fresh encoder has exactly this one part."""
    cols = clause_columns(layout)
    part = {k: [] for k in PART_KEYS}
    for cf in layout["clause_fields"]:
        how, arg = cols[cf]
        if how == "ref":
            part["ref"].append(cf)
        elif how in ("bits", "source_bits"):
            part["bits"].append([cf, 0, _bit_width(layout, how, arg)])
        elif how == "enum":
            part["cat"].append(cf)
        else:
            part["num"].append(cf)
    ic = item_columns(layout)
    for n in sorted(ic):
        part[{"multi": "multi", "cat": "item_cat", "num": "item_num"}[ic[n]]].append(n)
    return part


def encoder_parts(layout: dict) -> list:
    """The encoder's input parts: the record's "encoder_parts" (a checkpoint upgraded by `extend_layout`), else the one
    canonical part. Part 0 feeds the first layers of the clause / item MLPs (with the mean / max over the clauses, the
    text vector and the kind embedding); each later part feeds its own bias-free extension layers, whose outputs are
    added to those first layers' pre-activations."""
    parts = layout.get("encoder_parts")
    if not parts:
        return [canonical_part(layout)]
    return [{k: [list(b) for b in p.get(k, [])] if k == "bits" else list(p.get(k, [])) for k in PART_KEYS}
            for p in parts]


class EffectEncoder(nn.Module):
    """Descriptor rows of one kind -> [V, D_E]. Shared by the four kinds (+ a learned kind embedding). Built from the
    `layout` (column names, enum sizes, text width; "encoder_parts" when an upgraded checkpoint's record has them)
    only; reads every column by name.

    A fresh encoder has one input part (`canonical_part`). An encoder upgraded to an appended layout
    (`extend_layout`: new enum members, new columns) keeps its old part 0 as it was, reading the old columns at their
    old input positions, and reads what the new layout added through a new part with its own zero-initialised,
    bias-free first-layer extensions (`clause_ext` / `item_ext`), added to the pre-activations of the first layers. An
    item whose row has no value in the added columns therefore gets bit-identical output (x + 0 == x)."""

    def __init__(self, layout: dict, ref_dims: dict, d_e: int = D_E):
        super().__init__()
        f = {name: i for i, name in enumerate(layout["fields"])}
        K = layout["max_clauses"]
        enums = layout["enums"]
        self.K = K
        self.columns = clause_columns(layout)                         # {field: (how, enum / kind)}, by name
        self.parts = encoder_parts(layout)
        # every column of the layout, by group (in canonical order): what the modules are built for
        canon = canonical_part(layout)
        self.cat, self.ref, self.bit, self.num = [], [], [], []      # (field, columns [K]) per group
        bit_w = {}
        for cf in layout["clause_fields"]:
            idx = [f[f"c{k}.{cf}"] for k in range(K)]
            how, arg = self.columns[cf]
            if how == "ref":
                self.ref.append((cf, idx))
            elif how in ("bits", "source_bits"):
                bit_w[cf] = _bit_width(layout, how, arg)
                self.bit.append((cf, idx))
            elif how == "enum":
                self.cat.append((cf, idx))
            else:
                self.num.append((cf, idx))
        self.bit_w = bit_w
        self._check_parts(canon)
        for name, idx in self.cat + self.ref + self.bit + self.num:
            self.register_buffer(f"_ix_c_{name}", torch.tensor(idx, dtype=torch.long), persistent=False)
        # embedding sizes follow the manifest's enum lists (an "_upg" column reads its base column's enum)
        self.cat_emb = nn.ModuleDict({name: nn.Embedding(max(enums[self.columns[name][1]], 1), CLAUSE_EMB)
                                      for name, _ in self.cat})
        self.ref_kind = {name: self.columns[name][1] for name, _ in self.ref}
        self.ref_proj = nn.ModuleDict({name: nn.Linear(ref_dims[self.ref_kind[name]], REF_DIM, bias=False)
                                       for name, _ in self.ref})
        self.clause_mlp = nn.Sequential(nn.Linear(self._clause_width(self.parts[0]), CLAUSE_H), nn.ReLU(),
                                        nn.Linear(CLAUSE_H, CLAUSE_H), nn.ReLU())
        # item-level columns in name order: the encoder's input order never depends on the columns' positions
        self.multi, self.item_cat, self.item_num = canon["multi"], canon["item_cat"], canon["item_num"]
        self._ix_multi_p, self._ix_inum_p = [], []
        for i, p in enumerate(self.parts):
            self.register_buffer(f"_ix_multi_{i}", torch.tensor([f[n] for n in p["multi"]], dtype=torch.long),
                                 persistent=False)
            self.register_buffer(f"_ix_inum_{i}", torch.tensor([f[n] for n in p["item_num"]], dtype=torch.long),
                                 persistent=False)
        self._ix_icat = {n: f[n] for n in self.item_cat}
        self.item_cat_emb = nn.ModuleDict({n: nn.Embedding(max(enums[n], 1), ITEM_CAT_EMB) for n in self.item_cat})
        self._n_clauses = f["n_clauses"]
        self.kind_emb = nn.Embedding(len(EFFECT_KINDS), KIND_EMB)
        item_in = 2 * CLAUSE_H + self._item_width(self.parts[0]) + layout["text_dim"] + KIND_EMB
        self.item_mlp = nn.Sequential(nn.Linear(item_in, ITEM_H), nn.ReLU(), nn.Linear(ITEM_H, d_e))
        self.d_e = d_e
        # extension parts (an upgraded checkpoint only; built last, so a fresh encoder draws exactly as before)
        self.clause_ext = nn.ModuleDict()
        self.item_ext = nn.ModuleDict()
        for i, p in enumerate(self.parts[1:], 1):
            cw, iw = self._clause_width(p), self._item_width(p)
            if cw:
                self.clause_ext[str(i)] = nn.Linear(cw, CLAUSE_H, bias=False)
            if iw:
                self.item_ext[str(i)] = nn.Linear(iw, ITEM_H, bias=False)

    def _check_parts(self, canon: dict) -> None:
        """The parts cover every column of the layout exactly once (bits: every bit position exactly once)."""
        for key in ("cat", "ref", "num", "multi", "item_cat", "item_num"):
            got = [n for p in self.parts for n in p[key]]
            if sorted(got) != sorted(canon[key]):
                raise ValueError(f"effect encoder parts: the {key} columns {sorted(set(got) ^ set(canon[key]))} are "
                                 "not read exactly once")
        for name, _, w in canon["bits"]:
            spans = sorted((lo, hi) for p in self.parts for n, lo, hi in p["bits"] if n == name)
            pos = 0
            for lo, hi in spans:
                if lo != pos or hi <= lo:
                    raise ValueError(f"effect encoder parts: the bits of {name} are not read exactly once ({spans})")
                pos = hi
            if pos != w:
                raise ValueError(f"effect encoder parts: the bits of {name} cover {pos} of {w} positions")
        if any(n not in self.bit_w for p in self.parts for n, _, _ in p["bits"]):
            raise ValueError("effect encoder parts: unknown bits column")

    @staticmethod
    def _clause_width(p: dict) -> int:
        return (len(p["cat"]) * CLAUSE_EMB + len(p["ref"]) * REF_DIM + sum(hi - lo for _, lo, hi in p["bits"])
                + 2 * len(p["num"]))

    @staticmethod
    def _item_width(p: dict) -> int:
        return len(p["multi"]) + len(p["item_cat"]) * ITEM_CAT_EMB + 2 * len(p["item_num"])

    def _clause_x(self, p: dict, rows: torch.Tensor, refs: dict, dt) -> torch.Tensor:
        col = lambda name: rows.index_select(1, getattr(self, f"_ix_c_{name}"))  # noqa: E731   [V, K]
        parts = []
        for name in p["cat"]:
            parts.append(self.cat_emb[name](col(name).clamp(0, self.cat_emb[name].num_embeddings - 1).long()))
        for name in p["ref"]:
            table = refs[self.ref_kind[name]]
            ids = col(name).long()
            ids = torch.where((ids >= 0) & (ids < table.shape[0]), ids, torch.ones_like(ids))   # outside: "?"
            parts.append(self.ref_proj[name](F.embedding(ids, table)))
        for name, lo, hi in p["bits"]:
            b = bits(col(name), hi)
            parts.append((b if lo == 0 else b[..., lo:]).to(dt))
        if p["num"]:
            x = torch.stack([col(name) for name in p["num"]], -1).float()
            parts += [symlog(x).to(dt), (x != 0).to(dt)]
        return torch.cat([q.to(dt) for q in parts], -1)

    def _item_x(self, i: int, p: dict, rows: torch.Tensor, dt) -> list:
        item = [rows.index_select(1, getattr(self, f"_ix_multi_{i}")).float().clamp(0, 1).to(dt)]
        for name in p["item_cat"]:
            e = self.item_cat_emb[name]
            item.append(e(rows[:, self._ix_icat[name]].clamp(0, e.num_embeddings - 1).long()).to(dt))
        if p["item_num"]:
            x = rows.index_select(1, getattr(self, f"_ix_inum_{i}")).float()
            item += [symlog(x).to(dt), (x != 0).to(dt)]
        return item

    def forward(self, rows: torch.Tensor, text: torch.Tensor, kind: int, refs: dict) -> torch.Tensor:
        """rows [V, F] int, text [V, T] float, kind = EFFECT_KINDS index, refs {"cards": [Vc, dc], "powers": [Vp, dp]}
        (the model's own embedding tables) -> [V, D_E]."""
        V = rows.shape[0]
        dt = text.dtype
        x0 = self._clause_x(self.parts[0], rows, refs, dt)
        if len(self.clause_ext):
            pre = self.clause_mlp[0](x0)
            for i, lin in self.clause_ext.items():
                pre = pre + lin(self._clause_x(self.parts[int(i)], rows, refs, dt))
            h = self.clause_mlp[1:](pre)                                                    # [V, K, H]
        else:
            h = self.clause_mlp(x0)                                                         # [V, K, H]
        n = rows[:, self._n_clauses].long()
        m = (torch.arange(self.K, device=rows.device).view(1, -1) < n.view(-1, 1)).unsqueeze(-1).to(h.dtype)
        mean = (h * m).sum(1) / m.sum(1).clamp_min(1.0)
        mx = (h * m).amax(1)                    # h >= 0 (ReLU): the masked max, 0 for an item without clauses
        item = [mean, mx] + self._item_x(0, self.parts[0], rows, h.dtype)
        item += [text.to(h.dtype), self.kind_emb.weight[kind].to(h.dtype).expand(V, -1)]
        y0 = torch.cat(item, -1)
        if len(self.item_ext):
            pre = self.item_mlp[0](y0)
            for i, lin in self.item_ext.items():
                pre = pre + lin(torch.cat(self._item_x(int(i), self.parts[int(i)], rows, h.dtype), -1))
            return self.item_mlp[1:](pre)
        return self.item_mlp(y0)
