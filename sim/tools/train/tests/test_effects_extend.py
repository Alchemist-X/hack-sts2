"""`sts2train refresh-effects --extend`: a trained effect-descriptor checkpoint takes a descriptor layout that only
appends to its own (enum members appended, columns appended, rows corrected) and keeps what it learned
(docs/model-effects-refresh-2026-11-15.md). Gates:

(a) encoder: for every item whose row did not change the upgraded encoder's output is bit-identical to the old
    encoder's on the old tables; the changed items are exactly the ones the synthetic next version touched; old
    tensors kept, grown embeddings keep their rows with zero new rows, the first-layer extensions are zero; the new
    columns are live (non-zero extensions change the touched items only; the extensions get gradient); a second
    upgrade stacks; the encoder still reads by name (permuted new columns: same output);
(b) refusals: a removed column, a reordered / inserted enum member, a column read another way, another text width,
    no member names;
(c) checkpoint: policy logits, values and aux heads bit-identical on batches whose ids avoid the touched items, the
    touched items' decisions differ; every old weight kept; Adam moments and step carried (grown rows padded with
    zeros), the new parameters fresh; the result loads, is reported as equal to the new library tables, refreshes
    again and resumes one optimizer step; refresh-effects without --extend still refuses a new layout.
CPU only. (a), (b) need no sts2vec library."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest
import torch

from sts2train import effects as E
from sts2train.effects_synth import make_plus_tables, shows_items

REFS = {"cards": 48, "powers": 32}


def _quiet(*_a, **_k):
    pass


@pytest.fixture(scope="module")
def v6():
    return E.load_tables()


@pytest.fixture(scope="module")
def plus(v6, tmp_path_factory):
    d = tmp_path_factory.mktemp("plus")
    info = make_plus_tables(v6.source, d, bits_row=("cards", None))
    return E.load_tables(d), info


def _trained(layout, seed=0):
    """An encoder with every tensor random (a trained one: no zero-init assumption)."""
    torch.manual_seed(seed)
    enc = E.EffectEncoder(layout, REFS)
    with torch.no_grad():
        for p in enc.parameters():
            p.normal_(0, 0.3)
    return enc


def _refs(tables, seed=1):
    g = torch.Generator().manual_seed(seed)
    return {"cards": torch.randn(tables.rows["cards"].shape[0], 48, generator=g),
            "powers": torch.randn(tables.rows["powers"].shape[0], 32, generator=g)}


def _enc_out(enc, tables, refs):
    out = {}
    with torch.no_grad():
        for i, k in enumerate(E.EFFECT_KINDS):
            out[k] = enc(torch.as_tensor(tables.rows[k].copy()), torch.as_tensor(tables.text[k].copy()), i, refs)
    return out


def _record(tables):
    return E.spec_record(tables, {k: tables.rows[k].shape[0] for k in E.EFFECT_KINDS})


def _upgrade(enc, rec_old, new_tables, old_names=None, seed=0):
    rec_new, summary = E.extend_layout(rec_old, new_tables, old_names)
    enc2, grown, new, zero = E.extend_encoder(enc, rec_new, REFS, init_seed=seed)
    return enc2, rec_new, summary, grown, new, zero


def _changed(old_t, new_t):
    return {k: set(E.changed_items(old_t.rows[k], old_t.text[k], old_t.layout["fields"], new_t, k).tolist())
            for k in E.EFFECT_KINDS}


# ------------------------------------------------------------------------------------------------ (a) encoder


def test_unchanged_items_are_bit_identical(v6, plus):
    new_t, info = plus
    enc = _trained(v6.layout)
    refs = _refs(v6)
    before = _enc_out(enc, v6, refs)
    enc2, rec_new, summary, grown, new, zero = _upgrade(enc, _record(v6), new_t)
    after = _enc_out(enc2, new_t, refs)
    changed = _changed(v6, new_t)
    touched = {k: {new_t.vocab[k].index(n) for n in info["touched"].get(k, [])} for k in E.EFFECT_KINDS}
    assert changed == touched, (changed, touched)
    for k in E.EFFECT_KINDS:
        same = torch.ones(before[k].shape[0], dtype=torch.bool)
        same[list(changed[k])] = False
        assert torch.equal(before[k][same], after[k][same]), k
    # what changes at the upgrade: the items whose OLD columns changed (the corrected value; the new enum member, read
    # by an old categorical column through its new zero row); the items with values only in the new columns (and the
    # new bit of a grown bits enum) are equal until the zero extensions learn
    moved = {(k, new_t.vocab[k][j]) for k in E.EFFECT_KINDS for j in changed[k]
             if not torch.equal(before[k][j], after[k][j])}
    assert moved == {tuple(info["items"]["corrected"][0]), tuple(info["items"]["enum_member"][0])}, moved
    # sizes from the library tables (v6: effect 71, trig_filter 31; v7 appended to effect only)
    n_eff, n_tf = len(v6.enum_names["effect"]), len(v6.enum_names["trig_filter"])
    assert summary["grown_enums"] == {"effect": [n_eff, n_eff + 1], "trig_filter": [n_tf, n_tf + 1]}
    assert summary["new_enums"] == ["syn_kind"]
    assert len(summary["new_columns"]) == 1 + 6 + 1
    part = summary["new_part"]
    assert part["multi"] == ["eff:synthetic_effect"] and part["num"] == ["syn_num"] and part["item_cat"] == ["syn_kind"]
    assert sorted(b[0] for b in part["bits"]) == ["filter_mask", "obj_mask", "obj_mask_upg"]
    assert all(b[1:] == [n_tf, n_tf + 1] for b in part["bits"])
    assert part["cat"] == [] and part["ref"] == [] and part["item_num"] == []
    assert rec_new["encoder_parts"][0] == E.canonical_part(v6.layout)
    assert sorted(zero) == ["clause_ext.1.weight", "item_ext.1.weight"]
    assert sorted(new) == ["clause_ext.1.weight", "item_cat_emb.syn_kind.weight", "item_ext.1.weight"]
    assert sorted(grown) == sorted(["cat_emb.effect.weight", "cat_emb.trig_filter.weight"])


def test_weights_are_carried(v6, plus):
    new_t, _ = plus
    enc = _trained(v6.layout)
    enc2, *_ , grown, new, zero = _upgrade(enc, _record(v6), new_t)
    s1, s2 = enc.state_dict(), enc2.state_dict()
    for k, v in s1.items():
        w = s2[k]
        assert torch.equal(w[tuple(slice(0, n) for n in v.shape)], v), k
        if k in grown:
            assert not w[v.shape[0]:].any(), k
    for k in zero:
        assert not s2[k].any()
    # the clause / item MLPs' first layers keep their exact shapes (old inputs at their old positions)
    assert s2["clause_mlp.0.weight"].shape == s1["clause_mlp.0.weight"].shape
    assert s2["item_mlp.0.weight"].shape == s1["item_mlp.0.weight"].shape


def test_new_columns_are_live_and_get_gradient(v6, plus):
    new_t, info = plus
    enc = _trained(v6.layout)
    refs = _refs(v6)
    enc2, *_ = _upgrade(enc, _record(v6), new_t)
    base = _enc_out(enc2, new_t, refs)
    # gradient reaches the zero extensions at the first step
    i = E.EFFECT_KINDS.index("relics")
    out = enc2(torch.as_tensor(new_t.rows["relics"].copy()), torch.as_tensor(new_t.text["relics"].copy()), i, refs)
    out.pow(2).sum().backward()
    assert enc2.clause_ext["1"].weight.grad.abs().sum() > 0
    assert enc2.item_ext["1"].weight.grad.abs().sum() > 0
    # with non-zero extensions, the items that have values in the new columns move; the others do not (their new
    # numeric / mask columns are zero; a categorical column's "none" row is learned like any other row)
    with torch.no_grad():
        enc2.clause_ext["1"].weight.normal_(0, 0.3)
    live = _enc_out(enc2, new_t, refs)
    num_items = info["items"]["new_num_column"]
    for k in E.EFFECT_KINDS:
        rows = new_t.rows[k]
        f = new_t.layout["fields"]
        has = np.zeros(rows.shape[0], dtype=bool)
        for c in range(6):
            has |= rows[:, f.index(f"c{c}.syn_num")] != 0
        has |= rows[:, f.index("c0.filter_mask")] < 0             # bit 31 (the appended member) = the int32 sign
        for j in range(rows.shape[0]):
            eq = torch.equal(base[k][j], live[k][j])
            assert eq != bool(has[j]), (k, new_t.vocab[k][j], bool(has[j]))
    assert num_items


def test_second_upgrade_stacks(v6, plus, tmp_path):
    new_t, _ = plus
    enc = _trained(v6.layout)
    refs = _refs(v6)
    enc2, rec2, *_ = _upgrade(enc, _record(v6), new_t)
    with torch.no_grad():                       # trained after the first upgrade
        for p in enc2.parameters():
            p.add_(torch.randn_like(p) * 0.1)
    mid = _enc_out(enc2, new_t, refs)
    info2 = make_plus_tables(new_t.source, tmp_path / "plus2", enum="cond", member="synthetic_cond",
                             mask_prefix="cond", num_col="syn_num2", cat_col="syn_kind2")
    t3 = E.load_tables(tmp_path / "plus2")
    rec2 = dict(rec2, kinds=_record(new_t)["kinds"])
    enc3, rec3, summary, grown, new, zero = _upgrade(enc2, rec2, t3)
    assert len(rec3["encoder_parts"]) == 3 and sorted(zero) == ["clause_ext.2.weight", "item_ext.2.weight"]
    after = _enc_out(enc3, t3, refs)
    changed = _changed(new_t, t3)
    for k in E.EFFECT_KINDS:
        same = torch.ones(mid[k].shape[0], dtype=torch.bool)
        same[list(changed[k])] = False
        assert torch.equal(mid[k][same], after[k][same]), k
    assert sum(len(v) for v in info2["touched"].values()) == sum(len(v) for v in changed.values())


def test_upgraded_encoder_reads_by_name(v6, plus, tmp_path):
    new_t, _ = plus
    enc = _trained(v6.layout)
    refs = _refs(v6)
    enc2, rec_new, *_ = _upgrade(enc, _record(v6), new_t)
    perm = np.random.default_rng(0).permutation(len(rec_new["fields"]))
    rec_p = dict(rec_new, fields=[rec_new["fields"][i] for i in perm])
    enc_p = E.EffectEncoder(rec_p, REFS)
    enc_p.load_state_dict(enc2.state_dict())
    for i, k in enumerate(E.EFFECT_KINDS):
        r = torch.as_tensor(new_t.rows[k].copy())
        t = torch.as_tensor(new_t.text[k].copy())
        with torch.no_grad():
            assert torch.equal(enc2(r, t, i, refs), enc_p(r[:, perm], t, i, refs)), k


def test_value_only_change_needs_no_new_part(v6, tmp_path):
    """Only rows corrected (the same layout): extend_layout adds no part; the plain refresh applies."""
    man = json.loads((Path(v6.source) / "manifest.json").read_text())
    rec_new, summary = E.extend_layout(_record(v6), v6)
    assert summary["new_part"] is None and summary["grown_enums"] == {}
    assert rec_new["encoder_parts"] == [E.canonical_part(v6.layout)]
    assert E.same_layout(rec_new, v6.layout) and len(man["fields"]) == len(rec_new["fields"])


# ------------------------------------------------------------------------------------------------ (b) refusals


def _mutated(v6, tmp_path, fn):
    d = tmp_path / "mut"
    make_plus_tables(v6.source, d)
    man = json.loads((d / "manifest.json").read_text())
    tabs = {k: json.loads((d / man["tables"][k]["json"]).read_text()) for k in E.EFFECT_KINDS}
    fn(man, tabs)
    for k in E.EFFECT_KINDS:
        tabs[k]["fields"] = man["fields"]
        (d / man["tables"][k]["json"]).write_text(json.dumps(tabs[k]))
    (d / "manifest.json").write_text(json.dumps(man))
    E._load.cache_clear()
    return E.load_tables(d)


def _drop_column(man, tabs, name="c0.repeat"):
    i = man["fields"].index(name)
    man["fields"] = man["fields"][:i] + man["fields"][i + 1:]
    for k in tabs:
        tabs[k]["rows"] = [r[:i] + r[i + 1:] for r in tabs[k]["rows"]]


@pytest.mark.parametrize("case,match", [
    ("drop", "columns were removed"),
    ("reorder", "enum effect: the first"),
    ("insert", "enum scope: the first"),
    ("how", "is read as"),
    ("text", "text vector width"),
])
def test_refusals(v6, tmp_path, case, match):
    def fn(man, tabs):
        if case == "drop":
            _drop_column(man, tabs)
        elif case == "reorder":
            e = man["enums"]["effect"]
            e[1], e[2] = e[2], e[1]
        elif case == "insert":
            man["enums"]["scope"] = man["enums"]["scope"][:2] + ["inserted"] + man["enums"]["scope"][2:]
        elif case == "how":
            man["clause_columns"]["amount"] = ["enum", "scope"]
        elif case == "text":
            man["text_dim"] = 65
    if case == "text":
        with pytest.raises(ValueError):         # the loader itself refuses text rows of another width
            _mutated(v6, tmp_path, fn)
        lay = dict(v6.layout, text_dim=65)
        t = E.EffectTables(layout=lay, rows=v6.rows, text=v6.text, vocab=v6.vocab, source="x",
                           enum_names=v6.enum_names)
        with pytest.raises(ValueError, match=match):
            E.extend_layout(_record(v6), t)
        return
    t = _mutated(v6, tmp_path, fn)
    with pytest.raises(ValueError, match=match):
        E.extend_layout(_record(v6), t)


def test_refused_without_member_names(v6, plus):
    rec = {k: v for k, v in _record(v6).items() if k != "enum_names"}
    with pytest.raises(ValueError, match="--old-tables"):
        E.extend_layout(rec, plus[0])
    E.extend_layout(rec, plus[0], v6.enum_names)            # with the old tables' names: accepted


# ------------------------------------------------------------------------------------------------ (c) checkpoint


@pytest.fixture(scope="module")
def lib():
    from sts2vec import load, schema_of

    from sts2train.features import ModelSpec, bind_spec

    s = ModelSpec.from_schema(schema_of(load()))
    bind_spec(s)
    return s


def test_checkpoint_extend(lib, v6, plus, tmp_path, monkeypatch):
    from sts2train.bench import random_obs
    from sts2train.features import ModelSpec, obs_to_torch
    from sts2train.model import EFFECT_OUTLETS, Policy
    from sts2train.ppo import load_checkpoint, make_checkpoint, refresh_effects_checkpoint, resolve_config

    new_t, info = plus
    arch = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2, "aux_heads": True, "deck_counts": True,
            "inputs_v2": True, "inputs_effects": True}
    spec = ModelSpec.from_json(copy.deepcopy(lib.to_json()))
    spec.effects = E.spec_record(v6, {k: spec.vocab[k] for k in E.EFFECT_KINDS})
    spec.effects.pop("enum_names")          # like a checkpoint written before 2026-11-15: no member names
    torch.manual_seed(0)
    m = Policy(spec, **arch)
    with torch.no_grad():                   # a trained model: live outlets and a moved encoder
        for n in EFFECT_OUTLETS:
            getattr(m, n).weight.normal_(0, 0.3)
        for p in m.eff_enc.parameters():
            p.add_(torch.randn_like(p) * 0.2)
    opt = torch.optim.Adam(m.parameters(), lr=1e-3, eps=1e-5)
    opt.zero_grad()
    sum((p * torch.randn_like(p)).sum() for p in m.parameters()).backward()
    opt.step()
    ck_path = tmp_path / "v6.pt"
    torch.save(make_checkpoint(m, opt, spec, resolve_config(dict(arch)), {"updates": 3, "env_steps": 100},
                               np.random.default_rng(0), torch.device("cpu")), ck_path)
    # the plain refresh refuses the new layout and names --extend; --extend without the old tables refuses too
    with pytest.raises(ValueError, match="--extend"):
        refresh_effects_checkpoint(ck_path, tmp_path / "x.pt", tables_dir=new_t.source, log=_quiet)
    with pytest.raises(ValueError, match="--old-tables"):
        refresh_effects_checkpoint(ck_path, tmp_path / "x.pt", tables_dir=new_t.source, extend=True, log=_quiet)
    # old tables that are not the checkpoint's are refused
    with pytest.raises(ValueError, match="--old-tables"):
        refresh_effects_checkpoint(ck_path, tmp_path / "x.pt", tables_dir=new_t.source, extend=True,
                                   old_tables_dir=new_t.source, log=_quiet)
    lines = []
    refresh_effects_checkpoint(ck_path, tmp_path / "v7.pt", tables_dir=new_t.source, extend=True,
                               old_tables_dir=v6.source, log=lines.append)
    assert any("--extend" in s and "every old weight kept" in s for s in lines), lines
    old, _, _ = load_checkpoint(ck_path, library=lib)
    monkeypatch.setenv("STS2_EFFECTS_DIR", new_t.source)
    new, spec2, ck2 = load_checkpoint(tmp_path / "v7.pt", library=lib)
    assert ck2["effects_report"] == [], ck2["effects_report"]          # equal to the (new) library tables
    # the synthetic tables are the library's version + 1 (v6 -> 7 on train/fool-arms, v7 -> 8 here)
    assert spec2.effects["descriptor_version"] == int(v6.layout["descriptor_version"]) + 1
    assert len(spec2.effects["encoder_parts"]) == 2
    rec = ck2["effects_refresh"][-1]
    assert rec["extended"] and rec["changed_items"] == {k: info["touched"].get(k, []) for k in E.EFFECT_KINDS}
    # every old weight kept
    sd_old = torch.load(ck_path, map_location="cpu", weights_only=False)["model"]
    sd_new = new.state_dict()
    for k, v in sd_old.items():
        if k.startswith("eff_rows_") or k.startswith("eff_text_"):
            continue
        w = sd_new[k]
        assert torch.equal(w[tuple(slice(0, n) for n in v.shape)], v), k
    # outputs: bit-identical on every decision that shows no touched item; the touched cards' decisions differ
    touched = {k: {new_t.vocab[k].index(n) for n in v} for k, v in info["touched"].items()}
    bufs = new.input_buffers
    ok = diff = 0
    for seed in range(4):
        x = obs_to_torch(random_obs(lib, 64, np.random.default_rng(seed), max_cand=16, max_prompt=16, buffers=bufs),
                         "cpu", buffers=bufs)
        hit = shows_items(lib, x, touched)
        with torch.no_grad():
            a, b = old(x, aux=True), new(x, aux=True)
        for i in range(x["global_i"].shape[0]):
            same = torch.equal(a[0][i], b[0][i]) and torch.equal(a[1][i], b[1][i]) and \
                all(torch.equal(a[2][h][i], b[2][h][i]) for h in a[2])
            if not hit[i]:
                assert same, (seed, i)
                ok += 1
            elif not same:
                diff += 1
    assert ok > 20 and diff > 0, (ok, diff)
    # optimizer: old parameters carried (grown embeddings padded with zero rows), the new ones fresh
    o1 = torch.load(ck_path, map_location="cpu", weights_only=False)["optimizer"]
    o2 = ck2["optimizer"]
    n1 = [n for n, _ in m.named_parameters()]
    n2 = [n for n, _ in new.named_parameters()]
    pos2 = {n: i for i, n in enumerate(n2)}
    assert len(o2["param_groups"][0]["params"]) == len(n2)
    assert set(o2["state"]) == {pos2[n] for n in n1}
    for i, n in enumerate(n1):
        s1, s2 = o1["state"][i], o2["state"][pos2[n]]
        assert torch.equal(torch.as_tensor(s1["step"]), torch.as_tensor(s2["step"]))
        for key in ("exp_avg", "exp_avg_sq"):
            v, w = s1[key], s2[key]
            assert torch.equal(w[tuple(slice(0, q) for q in v.shape)], v), (n, key)
            if w.shape != v.shape:
                assert not w[v.shape[0]:].any()
    # the upgraded checkpoint resumes: Adam takes its state and steps (every parameter incl. the new ones)
    opt2 = torch.optim.Adam(new.parameters(), lr=1e-3, eps=1e-5)
    opt2.load_state_dict(o2)
    new.train()
    x = obs_to_torch(random_obs(lib, 8, np.random.default_rng(9), max_cand=16, max_prompt=16, buffers=bufs), "cpu",
                     buffers=bufs)
    out = new(x, aux=True)
    loss = out[0].masked_fill(out[0] < -1e8, 0).pow(2).mean() + out[1].pow(2).mean()
    opt2.zero_grad()
    loss.backward()
    assert new.eff_enc.clause_ext["1"].weight.grad is not None
    opt2.step()
    assert torch.isfinite(torch.cat([p.detach().flatten() for p in new.parameters()])).all()
    # a further refresh with the same layout keeps the input parts
    refresh_effects_checkpoint(tmp_path / "v7.pt", tmp_path / "v7b.pt", tables_dir=new_t.source, log=_quiet)
    again, spec3, _ = load_checkpoint(tmp_path / "v7b.pt", library=lib)
    assert spec3.effects["encoder_parts"] == spec2.effects["encoder_parts"]
    saved = torch.load(tmp_path / "v7.pt", map_location="cpu", weights_only=False)["model"]   # (new was stepped)
    assert torch.equal(saved["eff_enc.clause_ext.1.weight"], again.state_dict()["eff_enc.clause_ext.1.weight"])
