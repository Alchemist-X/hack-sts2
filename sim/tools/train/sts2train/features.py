"""Observation plumbing between sts2vec numpy buffers and the torch model.

`ModelSpec` captures everything the model needs from the published schema (vocab sizes, enum sizes, column indices,
capacities) so a checkpoint can rebuild its model without a live library, and records the schema's encoder_version.
Tables are always indexed by the schema's field names (never hard-coded offsets).

`check_spec_compat` decides whether a checkpoint's spec can drive this library (``--resume``, ``sts2train eval``): the
model's inputs must be identical, while ``encoder_version`` and anything the model does not read may differ (a schema
append such as fc2eb34c07bc8513 -> 5dbfa09dd9dcb5ed adds buffers and enum members but leaves the 27 inputs unchanged).
One model-input change is accepted as well: an embedded enum that gained members appended at its end ("widened", e.g.
RunActionKind 21 -> 23 with the rewards-screen macros of e9baaefc39811631). Every old value keeps its meaning, so the
checkpoint's embedding rows are kept and the new members' rows start at zero (``model.widen_state_dict``).
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

import numpy as np
import torch

# Buffers the model reads (everything else in `obs` is ignored).
USED_BUFFERS = (
    "global_i", "global_f", "hand", "hand_f", "hand_dmg", "deck", "draw_counts", "discard_counts", "exhaust_counts",
    "relics", "potions", "powers_player", "orbs", "enemies", "enemy_intents", "enemy_powers", "allies", "map_nodes",
    "rewards", "card_reward", "card_reward_alts", "shop", "rest", "event_options", "prompt_options", "cand", "cand_n",
)
# Model inputs version 2 (2026-11-14, `Policy(inputs_v2=True)`, train --inputs-v2; off by default): the buffers it reads
# in addition to USED_BUFFERS, plus the schema's static card table (`ModelSpec.card_static`) and the ItemKind members
# (event option items). docs/model-inputs-v2-2026-11-14.md.
V2_BUFFERS = ("reward_choices", "map_routes", "event_option_values")
V2_ENUMS = ("ItemKind",)
V2_ONE_HOT_ENUMS = ("CardType", "CardRarity", "TargetType")    # sizes of the v2 static card features' one-hot columns


# Inputs for the Fool (2026-11-14, `Policy(inputs_fool=True)`, train --inputs-fool; off by default; composable with
# --inputs-v2 / --inputs-effects): the Fool observation fields appended on fool/encoder (sim/VEC.md "Fool fields"), plus
# the schema's static card tag table (`ModelSpec.card_tags`) and the CardTag members. docs/fool-training-readiness-2026-11-14.md.
FOOL_BUFFERS = ("arrows", "enemy_arrows", "hand_calc")
FOOL_ENUMS = ("CardTag",)

# Inputs v3, package 1 (2026-11-15, `Policy(inputs_v3=True)`, train --inputs-v3; off by default; composable with every
# other input set): the enemy move forecast (enemy_forecast, enemy_forecast_x) and the end-of-turn preview (combat_x)
# appended as buffers 46-48 (sim/VEC.md), plus python-derived kill / turn-budget features (sts2train.derived). No enum
# or vocabulary is added. docs/model-inputs-v3-2026-11-15.md.
V3_BUFFERS = ("enemy_forecast", "enemy_forecast_x", "combat_x")


def input_buffers(inputs_v2: bool = False, inputs_fool: bool = False, inputs_v3: bool = False, inputs_v4: bool = False) -> tuple[str, ...]:
    """The observation buffers a model reads: USED_BUFFERS, + V2_BUFFERS for model inputs version 2, + FOOL_BUFFERS for
    the inputs for the Fool, + V3_BUFFERS for inputs v3; v4 independently adds Fool buffers and reward_choices."""
    return tuple(dict.fromkeys(USED_BUFFERS + (V2_BUFFERS if inputs_v2 else ())
            + (FOOL_BUFFERS if inputs_fool or inputs_v4 else ()) + (V3_BUFFERS if inputs_v3 else ())
            + (("reward_choices",) if inputs_v4 else ())))


# Buffers whose leading row axis is truncated (training stores at most this many rows; eval passes all of them).
ROW_TRUNCATED = ("cand", "prompt_options")

ENUMS = ("RunPhase", "RunActionKind", "IntentType", "MapPointType", "RewardType", "ChoicePromptKind", "CardType",
         "TargetType", "CardRarity", "RestOption", "CardRewardAlt", "ShopCategory", "PileType", "RelicStatus",
         "PromptItemKind")
# Vocabulary lists the model embeds (model.Policy; ENUMS are the enums it embeds). tests/test_resume_compat.py pins
# both tuples to the model's parameter count.
MODEL_VOCABS = ("cards", "relics", "potions", "powers", "monsters", "encounters", "events", "orbs", "enchantments",
                "afflictions", "acts", "characters")


@dataclass
class ModelSpec:
    encoder_version: str
    vocab: dict[str, int]                     # list name -> size (cards, relics, potions, ...)
    enums: dict[str, int]                     # enum name -> size
    enum_names: dict[str, list[str]]          # member names of the embedded enums (ENUMS): pointer wiring
                                              # (RunActionKind / PromptItemKind) and widening checks; specs written
                                              # before 2026-11-04 hold RunActionKind / PromptItemKind / RewardType only
    cols: dict[str, dict[str, int]]           # buffer -> field -> column
    shapes: dict[str, list[int]]              # buffer -> per-env shape
    card_vars: int
    aux_fields: list[str] = field(default_factory=list)
    # schema "vocab_pins" (2026-11-14): [{"encoder_version", "sizes": {list: size}}], each saying the library's lists
    # start with exactly that encoder's lists of those sizes (ids only appended). Empty for older libraries.
    vocab_prefixes: list[dict] = field(default_factory=list)
    # the schema's static card table (rows = cards vocab ids, columns = cols["card_static"]); read only by model inputs
    # version 2 (absent from specs written before 2026-11-14 and from libraries without the table)
    card_static: list | None = None
    # effect descriptors (sts2train.effects; models with inputs_effects only): the tables' column layout (names, enum
    # sizes, text width), descriptor / game version, source, and per kind {"rows", "hash", "vocab_hash"} of the tables
    # the model holds (its buffers). None for every other model and for specs written before 2026-11-14.
    effects: dict | None = None
    # the schema's static card tag table (rows = cards vocab ids, columns = cols["card_tags"]: tag_mask, bit = 1 <<
    # CardTag); read only by the inputs for the Fool (absent from specs written before 2026-11-14 and from libraries
    # without the table)
    card_tags: list | None = None

    resolved_v4: dict | None = None

    @classmethod
    def from_schema(cls, schema) -> "ModelSpec":
        vocab = {k: len(v) for k, v in schema.vocab.lists.items()}
        enums = {k: len(v) for k, v in schema.vocab.enums.items()}
        names = {k: [schema.vocab.enums[k].name(i) for i in range(len(schema.vocab.enums[k]))] for k in ENUMS}
        for k in V2_ENUMS + FOOL_ENUMS:  # recorded for v2 / Fool inputs; spec_diff reads them only for those models
            if k in schema.vocab.enums:
                names[k] = [schema.vocab.enums[k].name(i) for i in range(len(schema.vocab.enums[k]))]
        cols, shapes = {}, {}
        for name in USED_BUFFERS + ("aux", "last_episode") + V2_BUFFERS + FOOL_BUFFERS + V3_BUFFERS:
            try:
                b = schema[name]
            except KeyError:
                if name in V2_BUFFERS + FOOL_BUFFERS + V3_BUFFERS:  # an older library: a v2 / Fool / v3 model refuses it
                    continue
                raise
            shapes[name] = list(b.shape)
            if b.fields:
                cols[name] = {f: i for i, f in enumerate(b.fields)}
        pins = (getattr(schema, "raw", None) or {}).get("vocab_pins") or {}
        card_static = None
        cs = getattr(schema, "card_static", None)
        if cs is not None and getattr(cs, "size", 0) and getattr(schema, "card_static_fields", ()):
            shapes["card_static"] = list(cs.shape)
            cols["card_static"] = {f: i for i, f in enumerate(schema.card_static_fields)}
            card_static = cs.astype(int).tolist()
        card_tags = None
        ct = getattr(schema, "card_tags", None)
        if ct is not None and getattr(ct, "size", 0) and getattr(schema, "card_tags_fields", ()):
            shapes["card_tags"] = list(ct.shape)
            cols["card_tags"] = {f: i for i, f in enumerate(schema.card_tags_fields)}
            card_tags = ct.astype(int).tolist()
        return cls(encoder_version=schema.encoder_version, vocab=vocab, enums=enums, enum_names=names, cols=cols,
                   shapes=shapes, card_vars=len(schema.card_vars), aux_fields=list(schema["aux"].fields),
                   vocab_prefixes=[dict(p) for p in pins.get("prefixes", [])], card_static=card_static,
                   card_tags=card_tags)

    @classmethod
    def from_json(cls, d: dict) -> "ModelSpec":
        return cls(**d)

    def to_json(self) -> dict:
        d = asdict(self)
        if d.get("card_tags") is None:  # specs without the Fool table serialise exactly as before (no new key)
            d.pop("card_tags", None)
        if d.get("resolved_v4") is None:
            d.pop("resolved_v4", None)
        return d


class SpecMismatch(ValueError):
    """A checkpoint's model inputs differ from the library's (`check_spec_compat`)."""


def _cols_delta(old: dict | None, new: dict | None) -> str:
    if old is None or new is None:
        return f"{'absent' if old is None else len(old)} -> {'absent' if new is None else len(new)} columns"
    parts = [f"-{k}" for k in old if k not in new] + [f"+{k}" for k in new if k not in old]
    parts += [f"{k} {old[k]}->{new[k]}" for k in old if k in new and old[k] != new[k]]
    return ", ".join(parts[:8]) + (f" (+{len(parts) - 8} more)" if len(parts) > 8 else "")


def _widening(o_size, n_size, o_names, n_names) -> dict | None:
    """{"from", "to", "added"} when an embedded enum grew only by members appended at its end, else None. Verified by
    member names: both specs must record them (`ModelSpec.enum_names`) and the checkpoint's must be the library's
    first members, so an inserted, renamed or reordered member (every later value shifts) is never taken for one."""
    if not (isinstance(o_size, int) and isinstance(n_size, int) and 0 < o_size < n_size):
        return None
    if o_names is None or n_names is None or len(o_names) != o_size or len(n_names) != n_size:
        return None
    if list(n_names[:o_size]) != list(o_names):
        return None
    return {"from": o_size, "to": n_size, "added": list(n_names[o_size:])}


def describe_widened(widened: dict) -> str:
    """'RunActionKind 21 -> 23 (+TakeRewardCard, +TakeRewardAlternative)' for each widened enum, '; '-joined."""
    return "; ".join(f"{k} {w['from']} -> {w['to']} (" + ", ".join(f"+{x}" for x in w["added"]) + ")"
                     for k, w in sorted(widened.items()))


# Vocabulary-sized inputs besides the embedding tables: the pile count vectors are 2 x the cards vocabulary.
CARD_COUNT_BUFFERS = ("draw_counts", "discard_counts", "exhaust_counts")


def _vocab_widening(o: dict, n: dict, key: str) -> dict | None:
    """{"from", "to", "added"} when the library's list `key` (a MODEL_VOCABS list or "card_vars") only appended ids to the
    checkpoint's. The library pins (schema "vocab_pins", C# VocabPins + VecVocabPinTests) that its lists start with exactly
    the lists of encoder `encoder_version`, whose sizes are `sizes`. Vocabularies record sizes only, so a checkpoint
    qualifies when it was trained on that encoder, or when every one of its pinned lists has exactly the pinned size
    (the v0.111.0-content libraries before it: fc2eb34c07bc8513, 5dbfa09dd9dcb5ed, ... built the same lists from the
    same registries); a single list of another size never qualifies."""
    def size(spec: dict, k: str):
        return spec.get("card_vars") if k == "card_vars" else spec.get("vocab", {}).get(k)

    os_, ns = size(o, key), size(n, key)
    if not (isinstance(os_, int) and isinstance(ns, int) and 0 < os_ < ns):
        return None
    for p in n.get("vocab_prefixes") or []:
        sizes = p.get("sizes", {})
        if sizes.get(key) != os_:
            continue
        if p.get("encoder_version") == o.get("encoder_version") or all(size(o, k) == v for k, v in sizes.items()):
            return {"from": os_, "to": ns, "added": [f"{ns - os_} appended ids"], "vocab": True,
                    "prefix_of": p.get("encoder_version")}
    return None


def _enum_prefix_widening(o: dict, n: dict, key: str) -> dict | None:
    """{"from", "to", "added"} for an embedded enum `key` that the checkpoint records no member names for, when the
    library pins (schema "vocab_pins" prefix "enum_sizes", C# VocabPins) that its first `enum_sizes[key]` members are
    exactly the enum of a qualifying encoder (the same rule as `_vocab_widening`: the checkpoint's encoder, or every
    pinned list of exactly the pinned size) and the checkpoint's enum has that size. Added 2026-11-14 for RestOption
    +EVOLVE, +RESTORE (v0.113.0), which checkpoints from before 2026-11-04 cannot be widened for by member names."""
    os_, ns = o.get("enums", {}).get(key), n.get("enums", {}).get(key)
    if not (isinstance(os_, int) and isinstance(ns, int) and 0 < os_ < ns):
        return None

    def size(spec: dict, k: str):
        return spec.get("card_vars") if k == "card_vars" else spec.get("vocab", {}).get(k)

    for p in n.get("vocab_prefixes") or []:
        if (p.get("enum_sizes") or {}).get(key) != os_:
            continue
        sizes = p.get("sizes", {})
        if p.get("encoder_version") == o.get("encoder_version") or all(size(o, k) == v for k, v in sizes.items()):
            names = (n.get("enum_names") or {}).get(key) or []
            added = list(names[os_:]) if len(names) == ns else [f"{ns - os_} appended members"]
            return {"from": os_, "to": ns, "added": added}   # the same record as a widening by member names
    return None


def spec_diff(old: "ModelSpec | dict", new: "ModelSpec | dict", *,
              inputs_v2: bool = False, inputs_fool: bool = False,
              inputs_v3: bool = False, inputs_v4: bool = False) -> tuple[list[str], dict[str, dict], list[str]]:
    """(model-input differences, widened enums, other differences) between a checkpoint's spec `old` and the
    library's `new`.

    Model inputs (what the weights, the column lookups and the pointer wiring depend on; compared exactly): shape and
    column map of every buffer in USED_BUFFERS, the size of every vocabulary list the model embeds (MODEL_VOCABS) and
    of every enum it embeds (ENUMS), the member names recorded in `enum_names`, `card_vars`. The one exception is an
    embedded enum that only gained members appended at its end, checked by member names (`_widening`): it is listed
    in `widened` ({enum: {"from", "to", "added"}}), not as a difference, because the checkpoint can drive the library
    once that enum's embedding tables are widened (old rows kept, new rows zero: `model.widen_state_dict`). Shrunk,
    reordered or renamed members, and growth of an enum whose member names the checkpoint does not record, stay
    model-input differences. Anything else may differ and is only reported: `encoder_version` (it changes with every
    schema edit; appended buffers are not part of a spec at all), other enums (EndKind, ItemKind, ...) and vocabulary
    lists, and the aux / last_episode blocks (the trainer reads those by field name from the live schema, never
    through the checkpoint).

    `inputs_v2` (a model of inputs version 2): the V2_BUFFERS, the static card table's columns and shape and the
    V2_ENUMS member names are model inputs too (compared exactly; a checkpoint spec without them is refused: convert
    a version-1 checkpoint with `sts2train transplant-inputs`). The table's values are not compared as an input: the
    model reads the library's table (`Policy.set_card_static`, done by `ppo.load_checkpoint`); a change is reported
    in the other differences.

    `inputs_fool` (inputs for the Fool): the FOOL_BUFFERS, the card tag table's columns and shape and the CardTag
    member names are model inputs in the same way (a checkpoint spec without them is refused: convert it with
    `sts2train transplant-fool`); the table's values are read from the library and reported when they differ.

    `inputs_v3` (inputs v3): the V3_BUFFERS' shapes and columns are model inputs in the same way (a checkpoint spec
    without them is refused: convert it with `sts2train transplant-v3`; a library without them is refused too)."""
    o = old.to_json() if isinstance(old, ModelSpec) else dict(old)
    n = new.to_json() if isinstance(new, ModelSpec) else dict(new)
    block: list[str] = []
    other: list[str] = []
    widened: dict[str, dict] = {}
    if o.get("encoder_version") != n.get("encoder_version"):
        other.append(f"encoder_version {o.get('encoder_version')} -> {n.get('encoder_version')}")
    oshp, nshp, ocol, ncol = o.get("shapes", {}), n.get("shapes", {}), o.get("cols", {}), n.get("cols", {})
    vw = {k: w for k in MODEL_VOCABS + ("card_vars",) if (w := _vocab_widening(o, n, k)) is not None}
    for b in (USED_BUFFERS + ((V2_BUFFERS + ("card_static",)) if inputs_v2 else ())
              + ((FOOL_BUFFERS + ("card_tags",)) if inputs_fool or inputs_v4 else ())
              + (("reward_choices",) if inputs_v4 else ()) + (V3_BUFFERS if inputs_v3 else ())):
        if oshp.get(b) != nshp.get(b):
            if (b in CARD_COUNT_BUFFERS and "cards" in vw and oshp.get(b) == [2 * vw["cards"]["from"]]
                    and nshp.get(b) == [2 * vw["cards"]["to"]]):
                continue
            if (b == "card_static" and "cards" in vw and isinstance(oshp.get(b), list) and isinstance(nshp.get(b), list)
                    and oshp[b][1:] == nshp[b][1:] and oshp[b][:1] == [vw["cards"]["from"]]
                    and nshp[b][:1] == [vw["cards"]["to"]]):
                continue                # rows = cards vocabulary ids: widened with it (the model reads the library's)
            if (b == "card_tags" and "cards" in vw and isinstance(oshp.get(b), list) and isinstance(nshp.get(b), list)
                    and oshp[b][1:] == nshp[b][1:] and oshp[b][:1] == [vw["cards"]["from"]]
                    and nshp[b][:1] == [vw["cards"]["to"]]):
                continue                # the same for the card tag table
            block.append(f"buffer {b}: shape {oshp.get(b)} -> {nshp.get(b)}")
        if ocol.get(b) != ncol.get(b):
            block.append(f"buffer {b}: columns {_cols_delta(ocol.get(b), ncol.get(b))}")
    for b in ("aux", "last_episode"):
        if oshp.get(b) != nshp.get(b) or ocol.get(b) != ncol.get(b):
            other.append(f"buffer {b}: {_cols_delta(ocol.get(b), ncol.get(b))} (read by name from the library)")
    ov, nv = o.get("vocab", {}), n.get("vocab", {})
    for k in sorted(set(ov) | set(nv) | set(MODEL_VOCABS)):
        if ov.get(k) == nv.get(k):
            continue
        txt = f"vocab {k}: {ov.get(k, 'absent')} -> {nv.get(k, 'absent')}"
        if k in vw:
            widened[k] = vw[k]
        elif k in MODEL_VOCABS:
            block.append(txt)
        else:
            other.append(txt + " (not read by the model)")
    oe, ne = o.get("enums", {}), n.get("enums", {})
    on, nn_ = o.get("enum_names", {}), n.get("enum_names", {})
    for k in sorted(set(oe) | set(ne)):
        if oe.get(k) == ne.get(k):
            continue
        txt = f"enum {k}: {oe.get(k, 'absent')} -> {ne.get(k, 'absent')}"
        if k not in ENUMS:
            other.append(txt + " (not read by the model)")
            continue
        w = _widening(oe.get(k), ne.get(k), on.get(k), nn_.get(k))
        if w is None and k not in on:
            w = _enum_prefix_widening(o, n, k)
        if w is not None:
            widened[k] = w
        elif isinstance(oe.get(k), int) and isinstance(ne.get(k), int) and oe[k] < ne[k] and k not in on:
            block.append(txt + " (the checkpoint records no member names, so appended members cannot be told from "
                               "inserted ones)")
        else:
            block.append(txt)
    for k in sorted(set(on) | set(nn_)):
        if k not in ENUMS and not (inputs_v2 and k in V2_ENUMS) and not ((inputs_fool or inputs_v4) and k in FOOL_ENUMS):
            continue                    # recorded for model inputs version 2 / the Fool inputs only
        if k in on and k not in widened and on.get(k) != nn_.get(k):
            a, b = on.get(k) or [], nn_.get(k) or []
            moved = [x for x in a if x in b and a.index(x) != b.index(x)]
            block.append(f"enum {k} members: -{[x for x in a if x not in b]} +{[x for x in b if x not in a]}"
                         + (f" moved {moved[:6]}" if moved else ""))
    if o.get("card_vars") != n.get("card_vars"):
        if "card_vars" in vw:
            widened["card_vars"] = vw["card_vars"]
        else:
            block.append(f"card_vars {o.get('card_vars')} -> {n.get('card_vars')}")
    if inputs_v2:
        for k in sorted(set(widened) & set(V2_ONE_HOT_ENUMS)):
            block.append(f"enum {k} widened {widened.pop(k)['from']} -> {ne.get(k)}: model inputs version 2 one-hots it "
                         "in the static card features (widening that table is not implemented)")
        for k in V2_ENUMS:
            if k not in on or k not in nn_:
                block.append(f"enum {k} members: {'absent' if k not in on else 'recorded'} -> "
                             f"{'absent' if k not in nn_ else 'recorded'} (model inputs version 2)")
            if oe.get(k) != ne.get(k) and k not in ENUMS:
                block.append(f"enum {k}: {oe.get(k, 'absent')} -> {ne.get(k, 'absent')} (model inputs version 2)")
        oc, nc = o.get("card_static"), n.get("card_static")
        if oc is None or nc is None:
            block.append(f"card_static table: {'absent' if oc is None else 'present'} -> "
                         f"{'absent' if nc is None else 'present'} (model inputs version 2)")
        elif oc != nc:
            ndiff = sum(1 for a, b in zip(oc, nc) if a != b) + abs(len(oc) - len(nc))
            other.append(f"card_static: {ndiff} card rows differ (the model reads the library's table)")
    if inputs_fool or inputs_v4:
        for k in FOOL_ENUMS:
            if k not in on or k not in nn_:
                block.append(f"enum {k} members: {'absent' if k not in on else 'recorded'} -> "
                             f"{'absent' if k not in nn_ else 'recorded'} (inputs for the Fool)")
            if oe.get(k) != ne.get(k) and k not in ENUMS:
                block.append(f"enum {k}: {oe.get(k, 'absent')} -> {ne.get(k, 'absent')} (inputs for the Fool)")
        oc, nc = o.get("card_tags"), n.get("card_tags")
        if oc is None or nc is None:
            block.append(f"card_tags table: {'absent' if oc is None else 'present'} -> "
                         f"{'absent' if nc is None else 'present'} (inputs for the Fool)")
        elif oc != nc:
            ndiff = sum(1 for a, b in zip(oc, nc) if a != b) + abs(len(oc) - len(nc))
            other.append(f"card_tags: {ndiff} card rows differ (the model reads the library's table)")
    if inputs_v4:
        if o.get("card_tags") != n.get("card_tags"):
            block.append("inputs v4 frozen card tags differ; explicit revalidation required")
        if not o.get("resolved_v4"):
            block.append("inputs v4 requires a frozen rule manifest (transplant-v4)")
    if inputs_v3:
        if any(b not in oshp for b in V3_BUFFERS):
            block.append("inputs v3: the checkpoint's spec has no " + ", ".join(b for b in V3_BUFFERS if b not in oshp)
                         + " (convert the checkpoint with `sts2train transplant-v3`)")
        if any(b not in nshp for b in V3_BUFFERS):
            block.append("inputs v3: the library has no " + ", ".join(b for b in V3_BUFFERS if b not in nshp)
                         + " (a library from inputs v3, 2026-11-15, on)")
    return block, widened, other


def check_spec_compat(old: "ModelSpec | dict", new: "ModelSpec | dict", *, what: str = "resume",
                      inputs_v2: bool = False, inputs_fool: bool = False, inputs_v3: bool = False, inputs_v4: bool = False) -> dict:
    """Accept a checkpoint spec `old` for the library spec `new` when the model's inputs are identical or only widened
    (`spec_diff`), else raise `SpecMismatch` listing every difference. Returns the record kept in config.json:
    ``{"checkpoint_encoder_version", "library_encoder_version", "model_inputs": "identical" | "widened",
    "widened_enums": {enum: {"from", "to", "added"}}, "other_differences"}``; with "widened" the model is built from
    `widen_spec(old, new, ...)` (= the library's sizes) and loads the checkpoint through `model.widen_state_dict`."""
    block, widened, other = spec_diff(old, new, inputs_v2=inputs_v2, inputs_fool=inputs_fool, inputs_v3=inputs_v3, inputs_v4=inputs_v4)
    o = old.to_json() if isinstance(old, ModelSpec) else old
    n = new.to_json() if isinstance(new, ModelSpec) else new
    ov, nv = o.get("encoder_version"), n.get("encoder_version")
    if block:
        hint = ("resume with the library the checkpoint was trained on (its bundle), or start a fresh run (a new --out)"
                if what == "resume" else "evaluate with the library the checkpoint was trained on (its bundle)")
        raise SpecMismatch(
            f"cannot {what}: the checkpoint's model inputs differ from this library's (checkpoint encoder_version "
            f"{ov}, library {nv}):\n  - " + "\n  - ".join(block)
            + "\nOnly an encoder_version change, embedded enums that gained members at their end (widened: the "
            "checkpoint's embedding rows are kept, the new rows start at zero) and changes outside the model's inputs "
            f"(appended buffers, enums the model does not embed, aux / last_episode columns) are accepted; {hint}.")
    return {"checkpoint_encoder_version": ov, "library_encoder_version": nv,
            "model_inputs": "widened" if widened else "identical", "widened_enums": widened,
            "other_differences": other}


def widen_spec(old: "ModelSpec | dict", new: "ModelSpec | dict", widened: dict) -> ModelSpec:
    """The checkpoint spec `old` with the sizes and member names of the `widened` enums taken from `new` (everything
    else, encoder_version included, stays the checkpoint's): the spec of the model that runs a widened checkpoint on
    `new`. Its model inputs equal `new`'s (`spec_diff` reports only differences outside them)."""
    d = copy.deepcopy(old.to_json() if isinstance(old, ModelSpec) else dict(old))
    n = new.to_json() if isinstance(new, ModelSpec) else new
    for k in widened:
        if k == "card_vars":
            d["card_vars"] = n["card_vars"]
        elif k in MODEL_VOCABS:
            d["vocab"][k] = n["vocab"][k]
            if d.get("effects") and k in d["effects"].get("kinds", {}):     # rows widen with the vocabulary
                d["effects"]["kinds"][k] = dict(d["effects"]["kinds"][k], rows=n["vocab"][k], hash=None,
                                                              vocab_hash=None)
            if k == "cards":
                for b in CARD_COUNT_BUFFERS:
                    d["shapes"][b] = list(n["shapes"][b])
                if "card_static" in d.get("shapes", {}) and "card_static" in n.get("shapes", {}):
                    d["shapes"]["card_static"] = list(n["shapes"]["card_static"])
                    if n.get("card_static") is not None:
                        d["card_static"] = copy.deepcopy(n["card_static"])
                if "card_tags" in d.get("shapes", {}) and "card_tags" in n.get("shapes", {}):
                    d["shapes"]["card_tags"] = list(n["shapes"]["card_tags"])
                    if n.get("card_tags") is not None:
                        d["card_tags"] = copy.deepcopy(n["card_tags"])
        else:
            d["enums"][k] = n["enums"][k]
            d.setdefault("enum_names", {})[k] = list(n["enum_names"][k])
    return ModelSpec.from_json(d)


TORCH_DTYPES = {np.dtype(np.int8): torch.int8, np.dtype(np.int16): torch.int16, np.dtype(np.int32): torch.int32,
                np.dtype(np.int64): torch.int64, np.dtype(np.uint8): torch.uint8, np.dtype(np.float16): torch.float16,
                np.dtype(np.float32): torch.float32, np.dtype(np.float64): torch.float64}


def _row_need(obs: dict, max_rows: int | None) -> tuple[int, int]:
    """(candidate rows, prompt-option rows) a batch needs: the largest cand_n / prompt_option_n, capped at max_rows."""
    cand_n = obs["cand_n"]
    gi = obs["global_i"]
    c_need = int(cand_n.max()) if len(cand_n) else 1
    p_need = int(gi[:, _PROMPT_N_COL].max()) if len(gi) else 1
    c_cap = obs["cand"].shape[1] if max_rows is None else min(max_rows, obs["cand"].shape[1])
    p_cap = obs["prompt_options"].shape[1] if max_rows is None else min(max_rows, obs["prompt_options"].shape[1])
    return max(1, min(c_need, c_cap)), max(1, min(p_need, p_cap))


def _deck_relic_need(obs: dict) -> tuple[int, int]:
    """(deck rows, relic rows) a batch needs, computed purely on CPU (zero GPU->CPU sync!)."""
    gi = obs["global_i"]
    d_cap = obs["deck"].shape[1] if "deck" in obs else 1
    r_cap = obs["relics"].shape[1] if "relics" in obs else 1
    if len(gi) and "deck" in obs and _DECK_N_COL < gi.shape[1]:
        d_need = int(gi[:, _DECK_N_COL].max())
        if d_need <= 0 and bool((obs["deck"][:, :, 0] != 0).any()):
            d_need = d_cap
    else:
        d_need = d_cap
    if len(gi) and "relics" in obs and _RELIC_N_COL < gi.shape[1]:
        r_need = int(gi[:, _RELIC_N_COL].max())
        if r_need <= 0 and bool((obs["relics"][:, :, 0] != 0).any()):
            r_need = r_cap
    else:
        r_need = r_cap
    return max(1, min(d_need, d_cap)), max(1, min(r_need, r_cap))


def _static_need(obs: dict, max_rows: int | None) -> tuple[int, int]:
    """(candidate rows, prompt-option rows) of the static-shape path: `max_rows` capped at the table widths."""
    c_w, p_w = obs["cand"].shape[1], obs["prompt_options"].shape[1]
    return (c_w, p_w) if max_rows is None else (min(max_rows, c_w), min(max_rows, p_w))


def obs_to_device(obs: dict[str, np.ndarray], device: torch.device | str = "cpu", *,
                  max_rows: int | None = None, static: bool = False,
                  buffers: tuple[str, ...] = USED_BUFFERS) -> dict[str, torch.Tensor]:
    """The model's input tensors in their source dtypes (int16 pile counts stay int16), copied to ``device``.

    `cand` / `prompt_options` are cut on CPU to the rows the batch needs (`_row_need`); on non-CPU accelerators
    (MPS/CUDA) with `static=False`, `deck` / `relics` are also pre-trimmed on CPU (`_deck_relic_need`) for zero-sync
    CandSynergyBlock attention while keeping CPU runs bit-identical to legacy tests."""
    c, p = _static_need(obs, max_rows) if static else _row_need(obs, max_rows)
    device = torch.device(device)
    trim_dr = (not static) and (device.type != "cpu")
    d, r = _deck_relic_need(obs) if trim_dr else (10**9, 10**9)
    pinned = device.type == "cuda"
    out = {}
    for name in buffers:
        a = obs[name]
        if name == "cand":
            a = a[:, :c]
        elif name == "prompt_options":
            a = a[:, :p]
        elif name == "deck" and d < a.shape[1]:
            a = a[:, :d]
        elif name == "relics" and r < a.shape[1]:
            a = a[:, :r]
        if not a.flags.c_contiguous:
            a = np.ascontiguousarray(a)
        t = torch.from_numpy(a)
        out[name] = t.pin_memory().to(device, non_blocking=True) if pinned else t.to(device)
    return out


def obs_to_torch(obs: dict[str, np.ndarray], device: torch.device | str = "cpu", *, max_rows: int | None = None,
                 index: np.ndarray | None = None, buffers: tuple[str, ...] = USED_BUFFERS) -> dict[str, torch.Tensor]:
    """The model's input tensors from an obs dict (env views or stored rollout arrays).

    `index` selects rows (minibatch). `cand` / `prompt_options` are cut to the largest row count actually needed in the
    batch (max cand_n / prompt_option_n), capped at `max_rows` when given. `buffers`: the buffers read
    (`input_buffers`; a model's `Policy.input_buffers`).
    """
    out = {}
    cand_n = obs["cand_n"] if index is None else obs["cand_n"][index]
    for name in buffers:
        a = obs[name] if index is None else obs[name][index]
        out[name] = a
    c_need = int(cand_n.max()) if len(cand_n) else 1
    gi = out["global_i"]
    p_need = int(gi[:, _PROMPT_N_COL].max()) if len(gi) else 1
    c_cap = out["cand"].shape[1] if max_rows is None else min(max_rows, out["cand"].shape[1])
    p_cap = out["prompt_options"].shape[1] if max_rows is None else min(max_rows, out["prompt_options"].shape[1])
    out["cand"] = out["cand"][:, :max(1, min(c_need, c_cap))]
    out["prompt_options"] = out["prompt_options"][:, :max(1, min(p_need, p_cap))]
    t = {}
    for k, a in out.items():
        a = np.ascontiguousarray(a)
        if a.dtype == np.int16 or a.dtype == np.uint8:
            a = a.astype(np.int32)
        t[k] = torch.from_numpy(a).to(device, non_blocking=True)
    return t


# Set by `bind_spec` (columns of global_i); defaults match the published schema.
_PROMPT_N_COL = 42
_DECK_N_COL = 19
_RELIC_N_COL = 24


def bind_spec(spec: ModelSpec) -> None:
    global _PROMPT_N_COL, _DECK_N_COL, _RELIC_N_COL
    gi = spec.cols["global_i"]
    _PROMPT_N_COL = gi["prompt_option_n"]
    _DECK_N_COL = gi.get("deck_n", _DECK_N_COL)
    _RELIC_N_COL = gi.get("relic_n", _RELIC_N_COL)


class RolloutStore:
    """Preallocated [T, N, ...] observation tensors on ``device`` (source dtypes; cand / prompt_options padded to
    `max_rows` rows) + numpy per-step scalars (actions, log-probs, values, rewards, dones, valid).

    The rollout writes the very tensors it ran inference on (`put`), so a GPU learner never copies observations back
    to the host; `batch(index)` gathers a minibatch on the device and cuts `cand` / `prompt_options` / `deck` / `relics`
    to its needs, computed from host copies of row counts (`rows`), so a minibatch costs ZERO device->host sync."""

    def __init__(self, spec: ModelSpec, steps: int, num_envs: int, max_rows: int, dtypes: dict[str, np.dtype],
                 device: torch.device | str = "cpu", buffers: tuple[str, ...] = USED_BUFFERS):
        self.T, self.N, self.max_rows = steps, num_envs, max_rows
        self.device = torch.device(device)
        gi_cols = spec.cols["global_i"]
        self._prompt_col = gi_cols["prompt_option_n"]
        self._deck_col = gi_cols.get("deck_n", _DECK_N_COL)
        self._relic_col = gi_cols.get("relic_n", _RELIC_N_COL)
        self.buffers = tuple(buffers)       # the stored buffers (`input_buffers` of the models that read the store)
        self.obs: dict[str, torch.Tensor] = {}
        for name in self.buffers:
            shape = list(spec.shapes[name])
            if name in ROW_TRUNCATED:
                shape[0] = min(shape[0], max_rows)
            self.obs[name] = torch.zeros((steps, num_envs, *shape), dtype=TORCH_DTYPES[np.dtype(dtypes[name])],
                                         device=self.device)
        self.actions = np.zeros((steps, num_envs), dtype=np.int64)
        self.logp = np.zeros((steps, num_envs), dtype=np.float32)
        self.values = np.zeros((steps, num_envs), dtype=np.float32)
        self.rewards = np.zeros((steps, num_envs), dtype=np.float32)
        self.dones = np.zeros((steps, num_envs), dtype=np.float32)
        self.valid = np.zeros((steps, num_envs), dtype=bool)
        self.cand_n_h = np.zeros((steps, num_envs), dtype=np.int64)       # host copies of the row counts (`rows`)
        self.prompt_n_h = np.zeros((steps, num_envs), dtype=np.int64)
        self.deck_n_h = np.zeros((steps, num_envs), dtype=np.int64)
        self.relic_n_h = np.zeros((steps, num_envs), dtype=np.int64)

    def _copy_in(self, dst: torch.Tensor, src: torch.Tensor, name: str) -> None:
        if name in ROW_TRUNCATED or (name in ("deck", "relics") and src.shape[1] != dst.shape[1]):
            w = min(src.shape[1], dst.shape[1])
            dst[:, :w].copy_(src[:, :w])
            if w < dst.shape[1]:
                dst[:, w:].zero_()
        else:
            dst.copy_(src)

    def _record_host_counts(self, t: int, obs: dict[str, np.ndarray], lo: int | None = None, hi: int | None = None) -> None:
        sl = slice(None) if lo is None else slice(lo, hi)
        self.cand_n_h[t, sl] = obs["cand_n"]
        gi = obs["global_i"]
        self.prompt_n_h[t, sl] = gi[:, self._prompt_col]
        if "deck" in self.obs:
            dn = gi[:, self._deck_col] if self._deck_col < gi.shape[1] else np.full(len(gi), self.obs["deck"].shape[2], dtype=np.int64)
            if int(dn.max()) <= 0 and "deck" in obs and bool((obs["deck"][:, :, 0] != 0).any()):
                self.deck_n_h[t, sl] = self.obs["deck"].shape[2]
            else:
                self.deck_n_h[t, sl] = dn
        if "relics" in self.obs:
            rn = gi[:, self._relic_col] if self._relic_col < gi.shape[1] else np.full(len(gi), self.obs["relics"].shape[2], dtype=np.int64)
            if int(rn.max()) <= 0 and "relics" in obs and bool((obs["relics"][:, :, 0] != 0).any()):
                self.relic_n_h[t, sl] = self.obs["relics"].shape[2]
            else:
                self.relic_n_h[t, sl] = rn

    def put(self, t: int, x: dict[str, torch.Tensor], obs: dict[str, np.ndarray] | None = None) -> None:
        """Store step t from `obs_to_device` tensors (row-cut buffers are zero-padded to stored width)."""
        for name in self.buffers:
            self._copy_in(self.obs[name][t], x[name], name)
        if obs is None:
            obs = {"cand_n": x["cand_n"].cpu().numpy(), "global_i": x["global_i"].cpu().numpy()}
            if "deck" in x:
                obs["deck"] = x["deck"].cpu().numpy()
            if "relics" in x:
                obs["relics"] = x["relics"].cpu().numpy()
        self._record_host_counts(t, obs)

    def put_rows(self, t: int, lo: int, hi: int, x: dict[str, torch.Tensor], obs: dict[str, np.ndarray]) -> None:
        """`put` for slots [lo, hi) of step t (``--overlap double``: one lane's rows; same padding rule)."""
        for name in self.buffers:
            self._copy_in(self.obs[name][t, lo:hi], x[name], name)
        self._record_host_counts(t, obs, lo, hi)

    def put_obs(self, t: int, obs: dict[str, np.ndarray]) -> None:
        self.put(t, obs_to_device(obs, self.device, max_rows=self.max_rows, buffers=self.buffers), obs)

    def rows(self, index: np.ndarray) -> tuple[int, int, int, int]:
        """(cand, prompt_options, deck, relics) rows the flat samples `index` need, purely from host copies (zero sync!)."""
        index = np.asarray(index)
        if not len(index):
            return 1, 1, 1, 1
        c = int(self.cand_n_h.reshape(-1)[index].max())
        p = int(self.prompt_n_h.reshape(-1)[index].max())
        d = int(self.deck_n_h.reshape(-1)[index].max()) if "deck" in self.obs else 1
        r = int(self.relic_n_h.reshape(-1)[index].max()) if "relics" in self.obs else 1
        d_cap = self.obs["deck"].shape[2] if "deck" in self.obs else 1
        r_cap = self.obs["relics"].shape[2] if "relics" in self.obs else 1
        return (
            max(1, min(c, self.obs["cand"].shape[2])),
            max(1, min(p, self.obs["prompt_options"].shape[2])),
            max(1, min(d, d_cap)),
            max(1, min(r, r_cap)),
        )

    def batch(self, index: torch.Tensor | np.ndarray, *, rows: tuple[int, ...] | None = None,
              static: bool = False) -> dict[str, torch.Tensor]:
        """Model inputs of the flat (t * N + i) samples `index`, gathered on the device. `cand` / `prompt_options` /
        `deck` / `relics` are cut to `rows` (default: `rows(index)`, what the samples need); `static` keeps full width."""
        idx = torch.as_tensor(index, device=self.device, dtype=torch.long)
        x = {k: v.flatten(0, 1).index_select(0, idx) for k, v in self.obs.items()}
        if static:
            return x
        if rows is None:
            rows = self.rows(index.cpu().numpy() if torch.is_tensor(index) else index)
        x["cand"] = x["cand"][:, :rows[0]]
        x["prompt_options"] = x["prompt_options"][:, :rows[1]]
        if self.device.type != "cpu" and len(rows) >= 4:
            if "deck" in x and rows[2] < x["deck"].shape[1]:
                x["deck"] = x["deck"][:, :rows[2]]
            if "relics" in x and rows[3] < x["relics"].shape[1]:
                x["relics"] = x["relics"][:, :rows[3]]
        return x

    @property
    def nbytes(self) -> int:
        return sum(v.numel() * v.element_size() for v in self.obs.values())
