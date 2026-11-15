# Upgrading a trained checkpoint to new effect-descriptor tables (2026-11-15)

Branch `model/effects-refresh` (from `train/fool-arms` 509d552; not pushed). Problem: the descriptor tables change
(descriptor version 6 -> 7 on `model/effects-v7`), and the old `sts2train refresh-effects --new-layout` rebuilt the
encoder and zeroed the outlets, throwing away the descriptor path the Fool run had learned (switching it off costs
about 0.08 of mean progress in run 1).

## Command

```
sts2train refresh-effects CK.pt --extend --tables <v7 tables dir> --old-tables <the v6 tables CK was trained with> --out NEW.pt
```

- `--tables`: the new descriptor directory (default: the library's, `sim/tools/effects/out/v0.113.0` or
  `$STS2_EFFECTS_DIR`).
- `--old-tables`: the tables the checkpoint was trained with. Its hashes must equal the checkpoint's. It is needed
  because checkpoints written before this branch record only enum sizes, not member names, so an appended member
  cannot otherwise be told from a reordered one. Checkpoints written from this branch on record `enum_names` and no
  longer need it.
- `--init-seed`: the seed of the modules of new columns (default 0). These modules only reach the model through zero
  weights.
- Same layout (only values corrected): plain `refresh-effects` (or `--extend`, which falls through to it).
- Train on: `sts2train train --resume ...` with the library pointed at the new tables (the default once v7 is
  committed, else `STS2_EFFECTS_DIR`).

## What is kept, what is zero-initialised

The encoder now takes input parts (`effects.encoder_parts`):

- A fresh encoder has one canonical part. Its code path is bit-identical to the old encoder, with the same init
  draws, parameter order and state-dict keys. This was checked against the `train/fool-arms` `effects.py` on the v6
  tables.
- The upgrade (`effects.extend_layout` + `effects.extend_encoder` + `Policy.extend_effect_tables`) keeps part 0
  exactly as it was. The old columns stay at their old input positions, so `clause_mlp.0` and `item_mlp.0` keep their
  shapes and values.

Each kind of table change is handled as follows:

| change | weights |
| --- | --- |
| (a) a row's values change | nothing; the new rows replace the buffers |
| (b) enum member appended | every embedding reading that enum grows: old rows kept, new rows zero. A bits column reading that enum gets its new bit positions in the new part |
| (c) columns appended (clause or item level, `max_clauses` may grow) | read by a new part through `eff_enc.clause_ext.<i>` / `eff_enc.item_ext.<i>`: bias-free linears that start at zero, added to the pre-activation of the first clause / item layer. An embedding of a new categorical column (or a projection of a new id column) is drawn from `--init-seed` |
| outlets, id embeddings, trunk, heads | unchanged |
| Adam | every old parameter keeps its moments and step; grown embeddings get zero moment rows; new parameters start fresh |

The extension is added after the base layer has run. The base layer computes exactly what it did before, and adding
an exact zero leaves it unchanged (x + 0 == x), so the guarantee does not depend on BLAS reduction order. Merging the
new columns into a wider `clause_mlp.0` would.

A second upgrade (v7 -> v8) adds a third part (tested).

Refused, with every problem named:

- a removed column;
- a column now read another way;
- an enum member removed, renamed, or inserted before the end;
- `max_clauses` shrinking;
- a different text width;
- a changed source bit;
- missing member names.

`--extend` together with `--new-layout` is refused. `--new-layout` keeps its old meaning.

What changes at upgrade time: only the items whose old columns changed. That covers a corrected value, and an old
categorical column now holding the new member (which reads the new zero row). Items with values only in new columns,
or with a new bit of a grown bits enum, stay identical until the zero extensions learn. They do get gradient at the
first update (tested).

## Format risk for v7: bit masks are int32

`trig_filter` has 31 members in v6, and three bit-mask columns read it: `filter_mask`, `obj_mask` and
`obj_mask_upg`. A 32nd member uses bit 31, which is the int32 sign bit. The tables loader reads int32, and a value of
2147483648 written to the JSON fails to load (OverflowError). The generator must write it as a negative int32; the
encoder decodes it correctly through `x.long() >> b & 1`. A 33rd member cannot be stored at all.

## Evidence

See the notes file of this branch's work and the commit message of the evidence run. The results are filled in below
once they have run.
