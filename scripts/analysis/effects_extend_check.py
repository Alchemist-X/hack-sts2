"""`sts2train refresh-effects --extend` on a real trained checkpoint, against a synthetic next descriptor version
(docs/model-effects-refresh-2026-11-15.md).

  python scripts/analysis/effects_extend_check.py CK.pt --work DIR --out OUT.json [--per-cat 64] [--threads 3]
          [--character FOOL] [--ascension 10] [--picks fool|rare] [--tables DIR]

1. the library's current tables must be the checkpoint's (hash per kind); a "plus" version of them is written to
   DIR/plus (effects_synth.make_plus_tables: one corrected row, one appended enum member used by one row (with its
   mask column), one appended bits-enum member used by one row, an appended numeric clause column and an appended
   item-level categorical column filled for three rows each);
2. CK is upgraded with refresh-effects --extend --old-tables <library tables> -> DIR/upgraded.pt;
3. encoder: the old and the upgraded model's encoder output and residual tables per kind, row by row: every row of an
   unchanged item must be bit-identical; the rows that differ are listed;
4. decisions: real observations of every decision type from random play (`character` at `ascension`, the collector
   of inputs_v2_check.py): logits, value and aux heads of old and upgraded model, per decision; every decision that
   shows no touched item (effects_synth.shows_items) must be bit-identical; the decisions that show one are counted
   (equal / differing).
Exit 0 when every check holds, 1 otherwise. OUT.json has every number.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

# "fool": items a Fool run meets all the time (Vulnerable / Weak, Fool cards): a realistic correction, few decisions free
# of every touched item; "rare": items of the other characters (Silent / Ironclad / Defect cards, relics and powers),
# so that most Fool decisions show no touched item.
PICKS = {}
PICKS["fool"] = dict(corrected=("cards", "FOOLISH_SHOT", "c0.amount", 3), enum_row=("powers", "VULNERABLE_POWER"),
             bits_row=("cards", "WHISTLING_ARROWS"),
             num_rows=(("cards", "ARROW_STAB", 2), ("relics", "ANCHOR", 5), ("potions", "BLOOD_POTION", 7)),
             cat_rows=(("powers", "WEAK_POWER", 1), ("cards", "EXPLOSIVE_ARROWS", 2), ("relics", "BLOOD_VIAL", 1)))
PICKS["rare"] = dict(corrected=("cards", "DEADLY_POISON", "c0.amount", 3), enum_row=("powers", "NOXIOUS_FUMES_POWER"),
                     bits_row=("cards", "BLOODLETTING"),
                     num_rows=(("cards", "BLOOD_WALL", 2), ("relics", "BURNING_BLOOD", 5),
                               ("potions", "POTION_OF_BINDING", 7)),
                     cat_rows=(("powers", "FOCUS_POWER", 1), ("cards", "POISONED_STAB", 2), ("relics", "BLACK_BLOOD", 1)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("checkpoint")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--per-cat", type=int, default=64)
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--character", default="FOOL")
    ap.add_argument("--ascension", type=int, default=10)
    ap.add_argument("--picks", choices=sorted(PICKS), default="fool")
    ap.add_argument("--tables", default=None, help="real next-version descriptor tables instead of the synthetic ones")
    a = ap.parse_args(argv)

    import torch
    from sts2vec import load, schema_of

    from sts2train import effects as E
    from sts2train.effects_synth import make_plus_tables, shows_items
    from sts2train.features import ModelSpec, bind_spec, obs_to_torch
    from sts2train.ppo import load_checkpoint, refresh_effects_checkpoint

    torch.set_num_threads(a.threads)
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    lib = ModelSpec.from_schema(schema_of(load()))
    bind_spec(lib)
    v6 = E.load_tables()
    ck_rec = torch.load(a.checkpoint, map_location="cpu", weights_only=False)["spec"]["effects"]
    res: dict = {"picks": a.picks, "checkpoint": a.checkpoint, "library_tables": v6.source, "checks": {}}
    hashes = {k: E.table_hash(*E.fit(v6, k, ck_rec["kinds"][k]["rows"])) for k in E.EFFECT_KINDS}
    res["checks"]["library_tables_are_the_checkpoint_s"] = all(hashes[k] == ck_rec["kinds"][k]["hash"]
                                                               for k in E.EFFECT_KINDS)
    if a.tables:                    # real next-version tables: the touched items are the ones whose row changed
        plus_dir = Path(a.tables).resolve()
        plus = E.load_tables(plus_dir)
        info = {"touched": {k: [plus.vocab[k][i] for i in E.changed_items(*E.fit(v6, k, ck_rec["kinds"][k]["rows"]),
                                                                          v6.layout["fields"], plus, k)]
                            for k in E.EFFECT_KINDS}, "changes": ["real tables " + str(plus_dir)]}
    else:
        plus_dir = work / "plus"
        info = make_plus_tables(v6.source, plus_dir, **PICKS[a.picks])
        plus = E.load_tables(plus_dir)
    res["plus"] = {"dir": str(plus_dir), **info, "touched_counts": {k: len(v) for k, v in info["touched"].items()}, "descriptor_version": plus.layout["descriptor_version"],
                   "columns": len(plus.layout["fields"])}
    up = work / "upgraded.pt"
    lines: list = []
    refresh_effects_checkpoint(a.checkpoint, up, tables_dir=plus_dir, extend=True, old_tables_dir=v6.source,
                               log=lines.append)
    res["upgrade_log"] = lines
    print("\n".join(lines), flush=True)
    old, _, ck_old = load_checkpoint(a.checkpoint, library=lib)
    os.environ["STS2_EFFECTS_DIR"] = str(plus_dir)
    new, spec_new, ck_new = load_checkpoint(up, library=lib)
    res["effects_report_upgraded_vs_plus"] = ck_new["effects_report"]
    res["upgraded"] = {"params": ck_new.get("params"), "weights_hash": ck_new.get("weights_hash"),
                       "from_params": ck_old.get("params"), "from_weights_hash": ck_old.get("weights_hash"),
                       "record": ck_new["effects_refresh"][-1]}
    touched = {k: {plus.vocab[k].index(n) for n in v} for k, v in info["touched"].items()}

    # 3. encoder output and residual tables, row by row
    enc_rows: dict = {}
    ok_enc = True
    with torch.no_grad():
        ro, rn = old._effect_residuals(), new._effect_residuals()
        refs_o = {"cards": old.card_emb.weight, "powers": old.power_emb.weight}
        refs_n = {"cards": new.card_emb.weight, "powers": new.power_emb.weight}
        for i, k in enumerate(E.EFFECT_KINDS):
            eo = old.eff_enc(getattr(old, f"eff_rows_{k}"), getattr(old, f"eff_text_{k}"), i, refs_o)
            en = new.eff_enc(getattr(new, f"eff_rows_{k}"), getattr(new, f"eff_text_{k}"), i, refs_n)
            diff = [j for j in range(eo.shape[0]) if not torch.equal(eo[j], en[j])]
            rdiff = {name: [j for j in range(ro[name].shape[0]) if not torch.equal(ro[name][j], rn[name][j])]
                     for name in ro if name == k or name == f"item_{k}"}
            bad = [j for j in diff if j not in touched.get(k, set())]
            bad += [j for v in rdiff.values() for j in v if j not in touched.get(k, set())]
            ok_enc &= not bad
            enc_rows[k] = {"rows": int(eo.shape[0]), "touched": sorted(plus.vocab[k][j] for j in touched.get(k, ())),
                           "encoder_rows_differing": [plus.vocab[k][j] for j in diff],
                           "residual_rows_differing": {n: [plus.vocab[k][j] for j in v] for n, v in rdiff.items()},
                           "untouched_rows_differing": sorted({plus.vocab[k][j] for j in bad}),
                           "max_abs_diff_touched": float((eo - en).abs().max()) if diff else 0.0}
    res["encoder"] = enc_rows
    res["checks"]["encoder_untouched_rows_identical"] = ok_enc

    # 4. real decisions
    from inputs_v2_check import collect

    macros = (ck_old.get("config") or {}).get("macros") or ""
    batches = collect(lib, macros, a.per_cat, a.threads, character=a.character, ascension=a.ascension)
    per = {}
    ok_dec = True
    tot = {"clean": 0, "clean_identical": 0, "touched": 0, "touched_differ": 0}
    for cat, b in sorted(batches.items()):
        bufs = [k for k in new.input_buffers if k in b]
        x = obs_to_torch({k: b[k] for k in bufs}, "cpu", buffers=bufs)
        hit = shows_items(lib, x, touched)
        with torch.no_grad():
            p, q = old(x, aux=True), new(x, aux=True)
        n = int(x["global_i"].shape[0])
        row = {"n": n, "clean": 0, "clean_identical": 0, "touched": 0, "touched_differ": 0,
               "max_abs_logit_diff_clean": 0.0, "max_abs_logit_diff_touched": 0.0}
        for i in range(n):
            same = torch.equal(p[0][i], q[0][i]) and torch.equal(p[1][i], q[1][i]) and \
                all(torch.equal(p[2][h][i], q[2][h][i]) for h in p[2])
            fin = torch.isfinite(p[0][i]) & (p[0][i] > -1e8)
            d = float((p[0][i][fin] - q[0][i][fin]).abs().max()) if fin.any() else 0.0
            if bool(hit[i]):
                row["touched"] += 1
                row["touched_differ"] += int(not same)
                row["max_abs_logit_diff_touched"] = max(row["max_abs_logit_diff_touched"], d)
            else:
                row["clean"] += 1
                row["clean_identical"] += int(same)
                row["max_abs_logit_diff_clean"] = max(row["max_abs_logit_diff_clean"], d)
        ok_dec &= row["clean"] == row["clean_identical"]
        for k in tot:
            tot[k] += row[k]
        per[cat] = row
        print(f"{cat:14s} {row}", flush=True)
    res["decisions"] = {"character": a.character, "ascension": a.ascension, "macros": macros, "per_type": per,
                        "total": tot}
    res["checks"]["decisions_without_touched_items_identical"] = ok_dec and tot["clean"] > 0
    res["checks"]["effects_report_clean"] = res["effects_report_upgraded_vs_plus"] == []
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({"checks": res["checks"], "total": tot}, indent=1), flush=True)
    return 0 if all(res["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
