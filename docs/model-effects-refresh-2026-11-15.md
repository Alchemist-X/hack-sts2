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

- **The refactor changes nothing.** On the v6 tables, the new `EffectEncoder` and the `train/fool-arms` one were given
  the same state dict and produce bit-identical output for all four kinds. Their init draws, parameter order and
  state-dict keys are identical as well.
- **Unit tests** (`tests/test_effects_extend.py`) cover:
  - encoder identity on unchanged rows;
  - the exact set of changed items;
  - carried and grown weights, zero extensions;
  - liveness and gradient of the new columns;
  - a stacked second upgrade;
  - reading by name;
  - all refusals;
  - at checkpoint level: bit-identical policy outputs on random batches without touched items, Adam state carry,
    load / report / refresh again, and one optimizer step.
- **Real checkpoint, synthetic v6plus tables** (raven, `scripts/analysis/effects_extend_smoke.sh`).
  - Setup: Fool run-1 `pinned-0005700.pt` (sha256 070cb028...). Weights after the upgrade are fc2cbb48037f9320 (from
    cbc032670b7b34bb).
  - v6plus has 504 columns. The appended enum members are `effect` +1 (with its mask column) and `trig_filter` +1
    (bit 31). The new columns are a numeric clause column and a categorical item column.
  - Encoder and residual tables: every row of an unchanged item is bit-identical. Of the touched items, only the
    corrected card and the power that uses the new member differ at upgrade time.
  - Real Fool A10 decisions, 11 types, 694 decisions in total:
    - Fool-relevant touched items (Vulnerable, Weak, Foolish Shot, ...): only 9 decisions show no touched item, and all
      9 are identical. 683 of the 685 that do show one differ, by at most 0.007 in a logit.
    - Rare touched items (other characters' cards, relics and powers): 664 decisions show no touched item, and all 664
      are identical.
    - These counts used the touched-decision detector before `item_id_<k>` was added. The fixed detector is stricter,
      so the set of decisions counted as showing no touched item can only shrink.
  - Training: 3 CPU updates from the upgraded checkpoint against 3 from the original (Ascension 10, the same small
    settings).
    - First update loss 0.0339578 vs 0.0339588, approx_kl 6.54e-6 vs 6.51e-6, grad norm 2.3953 vs 2.3947.
    - A second session resumed from the trainer's own checkpoint, which keeps descriptor version 7 and both parts.
    - The zero extensions moved: norms 4.7e-4 (clause) and 1.1e-3 (item).
- **Real v7 tables** (`model/effects-v7` @ 3c7fdd4, 532 columns), encoder level:
  - The upgrade is accepted: 7 enums grew; `affliction` and `flags` are new; there are 36 new columns.
  - The new part holds the `affliction` embedding, the `cond_power` reference, 20 `flags` bits, `cond_n_upg` and 12
    mask columns.
  - Every unchanged item is bit-identical (0 exceptions over 1,390 rows).
  - Changed items: cards 122, relics 8, potions 4, powers 82. Not all of them move at upgrade time: items with values
    only in the new columns stay identical until the extensions learn.
  - Upgrading the real checkpoint with the real v7 tables on raven gives weights 3242708ae78aaf0e. 10 embeddings grew;
    4 parameters are new, 2 of them the zero extensions. All untouched encoder rows are identical.
  - On real Fool A10 decisions, 690 of 694 show an item whose v7 row changed. The 4 that do not are identical.
  - All 690 touched decisions differ, by up to 13.8 in a logit: shop up to 13.8, rewards up to 8.3, prompt up to 5.9,
    combat up to 0.75.
  - So the corrected rows (case a) move the trained policy a lot. Evaluate the upgraded checkpoint (and give it some
    training) before relying on it.
- **Full trainer suite** (raven, `scripts/test_remote.sh` equivalent, 4 CPUs, commit 5d50915): 492 passed, 1 skipped.

## Not verified

- A GPU / bf16 run of the upgraded checkpoint. The identity argument (base + exact zero) holds under autocast too,
  but it was only run on CPU fp32.
- What the model gains from the v7 columns once trained. That needs a real training run.
- Whether v7's corrected rows are themselves right. That is the other branch's audit.
