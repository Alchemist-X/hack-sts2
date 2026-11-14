"""Effect descriptors as a model input (`Policy(inputs_effects=True)`, train --inputs-effects, `sts2train
transplant-effects` / `refresh-effects`; sts2train.effects, docs/model-effects-2026-11-14.md). Gates:

(a) off = the model before: no eff_* key, the same init draws with it on (built last), zero outlets;
(b) the encoder reads every column by name (a manifest with permuted columns gives the same output);
(c) transplant equality: a model without descriptors and its transplant compute bit-identical logits, values and aux
    heads on synthetic batches (all zero) and on random batches where every card / relic / potion / power / item id is
    non-zero, without and with inputs_v2; the descriptors are live (each non-zero outlet changes the outputs) and the
    outlets get gradient at the first step;
(d) the tables travel with the model: persistent buffers, spec record (versions, hashes); a widened checkpoint keeps
    its rows and takes the new ids' rows from the library; a checkpoint whose tables differ from the library's keeps
    them and is reported; refresh-effects replaces them;
(e) no bypass: every card / relic / potion / power / item embedding read in model.Policy goes through the helpers.
CPU only."""

from __future__ import annotations

import ast
import copy
import inspect
import json
import textwrap
from pathlib import Path

import numpy as np
import pytest
import torch
from sts2vec import load, schema_of

from sts2train import effects as E
from sts2train import model as model_mod
from sts2train.bench import random_obs
from sts2train.features import ModelSpec, bind_spec, check_spec_compat, obs_to_torch, widen_spec
from sts2train.model import EFFECT_OUTLETS, Policy, effects_state_names, param_count, synthetic_batch, widen_state_dict
from sts2train.ppo import (TrainConfig, effects_report, load_checkpoint, make_checkpoint, plan_run,
                           refresh_effects_checkpoint, resolve_config, transplant_effects_checkpoint)

ARCH = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2, "aux_heads": True, "deck_counts": True}
DATA = Path(__file__).parent / "data"
STUDENT = "3b73317739c650bd"
ID_COLS = {"card_id": "cards", "relic_id": "relics", "potion_id": "potions", "power_id": "powers",
           "treasure_relic_id": "relics"}


def _quiet(*_a, **_k):
    pass


@pytest.fixture(scope="module")
def lib():
    s = ModelSpec.from_schema(schema_of(load()))
    bind_spec(s)
    return s


@pytest.fixture(scope="module")
def names():
    sch = schema_of(load())
    return {k: list(sch.vocab.lists[k]) for k in E.EFFECT_KINDS}


@pytest.fixture(scope="module")
def tables(names):
    t = E.load_tables()
    E.check_vocab(t, names)         # the committed tables follow this library's pinned vocabularies
    return t


def _with_effects(spec: ModelSpec, tables) -> ModelSpec:
    s = ModelSpec.from_json(copy.deepcopy(spec.to_json()))
    s.effects = E.spec_record(tables, {k: s.vocab[k] for k in E.EFFECT_KINDS})
    return s


def _checkpoint(spec, path, arch, seed=0):
    torch.manual_seed(seed)
    cfg = resolve_config({**arch})
    m = Policy(spec, **arch)
    opt = torch.optim.Adam(m.parameters(), lr=1e-3, eps=1e-5)
    opt.zero_grad()
    sum((p * torch.randn_like(p)).sum() for p in m.parameters()).backward()
    opt.step()
    torch.save(make_checkpoint(m, opt, spec, cfg, {"updates": 3, "env_steps": 100}, np.random.default_rng(0),
                               torch.device("cpu")), path)
    return m


def _nonzero_ids(spec, x: dict, seed: int) -> dict:
    """Every id column of the four kinds (and item ids, by their row's kind) set to a random non-zero id, every row."""
    g = torch.Generator().manual_seed(seed)
    x = {k: v.clone() for k, v in x.items()}

    def cols(buf):
        return spec.cols.get(buf) or spec.cols["hand"]          # card_reward rows use the hand's columns

    def fill(buf, col, kind):
        c = cols(buf)[col]
        x[buf][..., c] = torch.randint(1, spec.vocab[kind], x[buf][..., c].shape, generator=g).to(x[buf].dtype)

    for buf in ("hand", "deck", "card_reward", "relics", "potions", "powers_player", "enemy_powers", "cand"):
        for col in cols(buf):
            if col in ID_COLS:
                fill(buf, col, ID_COLS[col])
    fill("global_i", "treasure_relic_id", "relics")
    fill("event_options", "relic_id", "relics")
    if "reward_choices" in x:
        c = spec.cols["reward_choices"]
        x["reward_choices"][..., c["reward_index"] + 3 + spec.cols["hand"]["card_id"]] = torch.randint(
            1, spec.vocab["cards"], x["reward_choices"].shape[:-1], generator=g).to(x["reward_choices"].dtype)
    # item ids: cycle the kinds (reward types / shop categories / prompt item kinds), ids valid for that kind
    rt = spec.enum_names["RewardType"]
    shop = spec.enum_names.get("ShopCategory") or list(model_mod.SHOP_CATEGORY_NAMES)
    pik = spec.enum_names["PromptItemKind"]
    for buf, col_k, col_i, kinds in (
            ("rewards", "reward_type", "item_id", [(rt.index(n), k) for n, k in model_mod.REWARD_ITEM_KINDS.items()]),
            ("shop", "category", "item_id", [(shop.index(n), k) for n, k in model_mod.SHOP_ITEM_KINDS.items()]),
            ("prompt_options", "kind_of_item", "item_id",
             [(pik.index("card"), "cards"), (pik.index("relic"), "relics"), (pik.index("potion"), "potions")])):
        t, c = x[buf], spec.cols[buf]
        n = t.shape[1]
        for r in range(n):
            v, k = kinds[r % len(kinds)]
            t[:, r, c[col_k]] = v
            t[:, r, c[col_i]] = torch.randint(1, spec.vocab[k], (t.shape[0],), generator=g).to(t.dtype)
    for name in ("draw_counts", "discard_counts", "exhaust_counts"):
        x[name] = torch.randint(0, 3, x[name].shape, generator=g).to(x[name].dtype)
    return x


def _batches(spec, model, seed=0):
    bufs = model.input_buffers
    zero = synthetic_batch(spec, 4, 16, bufs)
    rnd = obs_to_torch(random_obs(spec, 6, np.random.default_rng(seed), max_cand=16, max_prompt=16, buffers=bufs),
                       "cpu", buffers=bufs)
    return {"synthetic": zero, "random": rnd, "all_ids": _nonzero_ids(spec, rnd, seed),
            "all_ids_zero_rest": _nonzero_ids(spec, zero, seed + 1)}


# ------------------------------------------------------------------------------------------------ (a) off


def test_off_is_the_old_model(lib, tables):
    torch.manual_seed(0)
    m = Policy(lib, **ARCH)
    assert not m.inputs_effects and "inputs_effects" not in m.arch
    assert not any(k.startswith("eff_") for k in m.state_dict())
    torch.manual_seed(0)
    m2 = Policy(_with_effects(lib, tables), **ARCH, inputs_effects=True)
    sd1, sd2 = m.state_dict(), m2.state_dict()
    assert all(torch.equal(sd1[k], sd2[k]) for k in sd1)
    assert set(sd2) - set(sd1) == set(effects_state_names(m2))
    assert all(not bool(sd2[f"{n}.weight"].any()) for n in EFFECT_OUTLETS)
    assert m2.arch == {**m.arch, "inputs_effects": True}
    assert TrainConfig().inputs_effects is False
    print(f"params: {param_count(m):,} -> {param_count(m2):,} (+{param_count(m2) - param_count(m):,})")


def test_policy_without_record_is_refused(lib):
    with pytest.raises(ValueError, match="effects record"):
        Policy(lib, **ARCH, inputs_effects=True)


# ------------------------------------------------------------------------------------------------ (b) by name


def test_encoder_reads_columns_by_name(tables):
    lay = tables.layout
    F_ = len(lay["fields"])
    perm = np.random.default_rng(0).permutation(F_)
    lay2 = dict(lay, fields=[lay["fields"][i] for i in perm])
    refs = {"cards": torch.randn(tables.rows["cards"].shape[0], 48), "powers": torch.randn(tables.rows["powers"].shape[0], 32)}
    torch.manual_seed(0)
    e1 = E.EffectEncoder(lay, {"cards": 48, "powers": 32})
    torch.manual_seed(0)
    e2 = E.EffectEncoder(lay2, {"cards": 48, "powers": 32})
    for k in E.EFFECT_KINDS:
        r = torch.as_tensor(tables.rows[k].copy())
        t = torch.as_tensor(tables.text[k].copy())
        with torch.no_grad():
            a = e1(r, t, E.EFFECT_KINDS.index(k), refs)
            b = e2(r[:, perm], t, E.EFFECT_KINDS.index(k), refs)
        assert torch.equal(a, b), k
        assert a.shape == (r.shape[0], E.D_E) and torch.isfinite(a).all()


def test_encoder_layout_comes_from_the_manifest(tables):
    man = json.loads((Path(tables.source) / "manifest.json").read_text())
    enc = E.EffectEncoder(tables.layout, {"cards": 48, "powers": 32})
    clause = set(man["clause_fields"]) | set(man["clause_fields_v2"])
    assert {n for n, _ in enc.cat + enc.ref + enc.bit + enc.num} == clause
    assert {n for n, _ in enc.cat} == clause & set(man["enums"])
    assert enc.bit_w["filter_mask"] == len(man["enums"]["trig_filter"])
    assert len(enc.multi) + len(enc.item_cat) + len(enc.item_num) + man["max_clauses"] * len(clause) == len(man["fields"])


# ------------------------------------------------------------------------------------------------ (c) equality


@pytest.fixture(scope="module", params=[False, True], ids=["v1", "inputs_v2"])
def pair(request, lib, tables, names, tmp_path_factory):
    v2 = request.param
    arch = {**ARCH, "inputs_v2": v2}
    d = tmp_path_factory.mktemp("eff")
    _checkpoint(lib, d / "old.pt", arch)
    rec = transplant_effects_checkpoint(d / "old.pt", d / "new.pt", lib, vocab_names=names, log=_quiet)
    old, _, ck1 = load_checkpoint(d / "old.pt", library=lib)
    new, _, ck2 = load_checkpoint(d / "new.pt", library=lib)
    return old, new, ck1, ck2, rec, d


def test_transplant_record_and_optimizer(pair, tables):
    old, new, ck1, ck2, rec, _ = pair
    assert new.inputs_effects and not old.inputs_effects
    assert ck2["arch"] == {**ck1["arch"], "inputs_effects": True} and ck2["config"]["inputs_effects"] is True
    assert rec["new_params"] == param_count(new) - param_count(old) > 0
    names1 = [n for n, _ in old.named_parameters()]
    names2 = [n for n, _ in new.named_parameters()]
    assert names2[:len(names1)] == names1 and all(n.startswith("eff_") for n in names2[len(names1):])
    assert set(ck2["optimizer"]["state"]) == set(range(len(names1)))
    torch.optim.Adam(new.parameters(), lr=1e-3).load_state_dict(ck2["optimizer"])
    # the tables are in the checkpoint and the spec records them
    eff = ck2["spec"]["effects"]
    assert eff["game_version"] == tables.layout["game_version"] and eff["descriptor_version"] >= 2
    for k in E.EFFECT_KINDS:
        assert torch.equal(ck2["model"][f"eff_rows_{k}"], torch.as_tensor(tables.rows[k]))
        assert eff["kinds"][k]["hash"] == E.table_hash(tables.rows[k], tables.text[k])
    assert ck2["effects_report"] == []
    print("transplant:", rec["from_params"], "->", rec["params"])


@pytest.mark.parametrize("kind", ["synthetic", "random", "all_ids", "all_ids_zero_rest"])
def test_transplant_is_bit_equal(pair, lib, kind):
    old, new, *_ = pair
    b = _batches(lib, new)[kind]
    with torch.no_grad():
        l1, v1, h1 = old(b, aux=True)
        l2, v2, h2 = new(b, aux=True)
    assert torch.equal(l1, l2), (l1 - l2).abs().max()
    assert torch.equal(v1, v2) and all(torch.equal(h1[k], h2[k]) for k in h1)
    if kind.startswith("all_ids"):
        assert (b["hand"][..., lib.cols["hand"]["card_id"]] != 0).all()
        assert (b["powers_player"][..., lib.cols["powers_player"]["power_id"]] != 0).all()


@pytest.mark.parametrize("outlet", EFFECT_OUTLETS)
def test_descriptors_are_live(pair, lib, outlet):
    _, new, *_ = pair
    m = copy.deepcopy(new)
    torch.manual_seed(1)
    with torch.no_grad():
        getattr(m, outlet).weight.normal_(0, 0.5)
    b = _batches(lib, m)["all_ids"]
    with torch.no_grad():
        l0, v0 = new(b)
        l1, v1 = m(b)
    assert torch.isfinite(l1[l1 > -1e8]).all() and torch.isfinite(v1).all()
    assert (l1 - l0).abs().max() > 0 or (v1 - v0).abs().max() > 0, outlet


def test_outlets_get_gradient_at_the_first_step(pair, lib):
    _, new, *_ = pair
    m = copy.deepcopy(new).train()
    b = _batches(lib, m)["all_ids"]
    logits, value = m(b)
    valid = logits > -1e8
    (torch.where(valid, logits, torch.zeros_like(logits)).sum() * 0.01 + value.sum()).backward()
    for n in EFFECT_OUTLETS:
        g = getattr(m, n).weight.grad
        assert g is not None and float(g.abs().sum()) > 0, n
    # the encoder is reached only through the zero outlets: no gradient yet
    assert all(p.grad is None or float(p.grad.abs().sum()) == 0 for p in m.eff_enc.parameters())


def test_padding_row_has_no_residual(pair):
    _, new, *_ = pair
    m = copy.deepcopy(new)
    with torch.no_grad():
        for n in EFFECT_OUTLETS:
            getattr(m, n).weight.normal_(0, 0.5)
        T = m.id_tables()
        base = {"cards": m.card_table() if m.inputs_v2 else m.card_emb.weight, "relics": m.relic_emb.weight,
                "potions": m.potion_emb.weight, "powers": m.power_emb.weight}
    for k, w in base.items():
        assert torch.equal(T[k][0], w[0]), k                   # row 0: no residual
        assert not torch.equal(T[k][1:], w[1:]), k             # the other rows do get one
    assert not T["item_relics"][0].any() and T["item_relics"][1:].any()


# ------------------------------------------------------------------------------------------------ (d) tables


def test_tables_travel_and_mismatch_is_reported(pair, lib, tables, tmp_path):
    _, new, _, ck2, _, d = pair
    ck = torch.load(d / "new.pt", map_location="cpu", weights_only=False)
    row = ck["model"]["eff_rows_cards"].clone()
    i = 5
    row[i, tables.layout["fields"].index("c0.amount")] += 7       # the checkpoint's own (older) tables
    ck["model"]["eff_rows_cards"] = row
    torch.save(ck, tmp_path / "older.pt")
    m, spec, ck3 = load_checkpoint(tmp_path / "older.pt", library=lib)
    assert torch.equal(m.eff_rows_cards, row)                     # kept, not replaced
    assert spec.effects["kinds"]["cards"]["hash"] != E.table_hash(tables.rows["cards"], tables.text["cards"])
    assert any("effect table cards" in s for s in ck3["effects_report"]), ck3["effects_report"]
    assert any("effect table cards" in s for s in ck3["spec_compat"]["other_differences"])
    assert not any("relics" in s for s in ck3["effects_report"])
    assert effects_report(m) == ck3["effects_report"]
    # the explicit refresh
    change = refresh_effects_checkpoint(tmp_path / "older.pt", tmp_path / "fresh.pt", log=_quiet)
    assert change["cards"]["from"] != change["cards"]["to"] and change["relics"]["from"] == change["relics"]["to"]
    m2, spec2, ck4 = load_checkpoint(tmp_path / "fresh.pt", library=lib)
    assert ck4["effects_report"] == [] and torch.equal(m2.eff_rows_cards, torch.as_tensor(tables.rows["cards"]))
    assert spec2.effects["kinds"]["cards"]["hash"] == E.table_hash(tables.rows["cards"], tables.text["cards"])
    # everything but the tables is the same
    sd_a, sd_b = m.state_dict(), m2.state_dict()
    assert all(torch.equal(sd_a[k], sd_b[k]) for k in sd_a if k != "eff_rows_cards")


def _student_spec() -> ModelSpec:
    return ModelSpec.from_json(json.loads((DATA / f"spec-{STUDENT}.json").read_text()))


def test_widening_keeps_old_rows_and_takes_new_rows_from_the_library(lib, tables, tmp_path):
    old_spec = _with_effects(_student_spec(), tables)            # v0.111.0 sizes: the first rows of the tables
    n_old = old_spec.vocab["cards"]
    assert n_old < lib.vocab["cards"]
    torch.manual_seed(0)
    m = Policy(old_spec, **ARCH, inputs_effects=True)
    with torch.no_grad():
        m.eff_rows_cards[3, 0] += 1                               # mark an old row (the checkpoint's own)
        m.eff_text_powers[4, 0] += 0.5
    sd = m.state_dict()
    widened = check_spec_compat(old_spec, lib)["widened_enums"]
    assert {"cards", "powers"} <= set(widened)
    w = widen_spec(old_spec, lib, widened)
    assert w.effects["kinds"]["cards"]["rows"] == lib.vocab["cards"]
    new = Policy(w, **ARCH, inputs_effects=True)
    new.load_state_dict(widen_state_dict(sd, new, widened))
    assert new.eff_rows_cards.shape[0] == lib.vocab["cards"]
    assert torch.equal(new.eff_rows_cards[:n_old], sd["eff_rows_cards"])
    assert torch.equal(new.eff_rows_cards[n_old:], torch.as_tensor(tables.rows["cards"][n_old:]))
    assert torch.equal(new.eff_text_powers[: old_spec.vocab["powers"]], sd["eff_text_powers"])
    assert new.spec.effects["kinds"]["cards"]["hash"] == E.table_hash(new.eff_rows_cards.numpy(),
                                                                       new.eff_text_cards.numpy())
    # and through a checkpoint file (load_checkpoint with the library): the same
    torch.save({"spec": old_spec.to_json(), "model": sd, "arch": m.arch, "config": {}}, tmp_path / "s.pt")
    m3, spec3, ck3 = load_checkpoint(tmp_path / "s.pt", library=lib)
    assert torch.equal(m3.eff_rows_cards, new.eff_rows_cards)
    assert any("cards" in s for s in ck3["effects_report"])      # its marked row differs from the library's


def test_student_transplant_widens_and_is_equal(lib, tables, names, tmp_path):
    """The v0.111.0-spec student shape: transplant-effects widens it to this library first (as resume does) and the
    result equals the widened model without descriptors."""
    spec = _student_spec()
    _checkpoint(spec, tmp_path / "s.pt", ARCH)
    rec = transplant_effects_checkpoint(tmp_path / "s.pt", tmp_path / "t.pt", lib, vocab_names=names, log=_quiet)
    assert rec["spec_compat"]["model_inputs"] == "widened"
    old, _, _ = load_checkpoint(tmp_path / "s.pt", library=lib)
    new, nspec, ck = load_checkpoint(tmp_path / "t.pt", library=lib)
    assert nspec.vocab["cards"] == lib.vocab["cards"] and ck["effects_report"] == []
    for kind, b in _batches(lib, new, seed=3).items():
        with torch.no_grad():
            l1, v1 = old(b)
            l2, v2 = new(b)
        assert torch.equal(l1, l2) and torch.equal(v1, v2), kind


def test_refusals(pair, lib, names, tmp_path):
    _, _, _, _, _, d = pair
    with pytest.raises(ValueError, match="already reads effect descriptors"):
        transplant_effects_checkpoint(d / "new.pt", tmp_path / "again.pt", lib, vocab_names=names, log=_quiet)
    with pytest.raises(ValueError, match="transplant-effects"):
        refresh_effects_checkpoint(d / "old.pt", tmp_path / "x.pt", log=_quiet)
    with pytest.raises(ValueError, match="transplant-effects"):
        plan_run({"out": str(tmp_path / "r"), "inputs_effects": True}, str(d / "old.pt"), log=_quiet)
    bad = {k: list(v) for k, v in names.items()}
    bad["relics"][5], bad["relics"][6] = bad["relics"][6], bad["relics"][5]
    with pytest.raises(ValueError, match="relics"):
        E.check_vocab(E.load_tables(), bad)


# ------------------------------------------------------------------------------------------------ (e) no bypass

RAW = {"card_emb", "relic_emb", "potion_emb", "power_emb", "item_emb"}
HELPERS = {"_emb", "_table", "_item", "id_tables", "card_table", "__init__", "_init_effects", "set_card_static",
           "_init_inputs_v2"}
META = {"num_embeddings", "embedding_dim"}


def test_no_raw_id_embedding_lookup_outside_the_helpers():
    """Every read of the card / relic / potion / power / item embedding modules in Policy happens inside the helpers
    (`_emb`, `_table`, `_item`, `id_tables`, `card_table`); elsewhere only their sizes may be read. Also no
    `getattr(self, ...)` lookup of those modules and no F.embedding on a weight outside the helpers."""
    src = textwrap.dedent(inspect.getsource(model_mod.Policy))
    tree = ast.parse(src)
    cls = tree.body[0]
    bad = []
    for fn in cls.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name in HELPERS:
            continue
        parents = {}
        for node in ast.walk(fn):
            for ch in ast.iter_child_nodes(node):
                parents[ch] = node
        for node in ast.walk(fn):
            if isinstance(node, ast.Attribute) and node.attr in RAW and isinstance(node.value, ast.Name) \
                    and node.value.id == "self":
                p = parents.get(node)
                if not (isinstance(p, ast.Attribute) and p.attr in META):
                    bad.append(f"{fn.name}: self.{node.attr}" + (f".{p.attr}" if isinstance(p, ast.Attribute) else ""))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr" \
                    and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and node.args[1].value in RAW:
                bad.append(f"{fn.name}: getattr {node.args[1].value}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "embedding" \
                    and len(node.args) > 1:
                w = ast.unparse(node.args[1])
                if any(r in w for r in RAW) or w.endswith(".weight"):
                    bad.append(f"{fn.name}: F.embedding(..., {w})")
    assert not bad, bad
    # the test sees the reads it must catch
    probe = ast.parse("def f(self):\n    return self.relic_emb(x) + self.card_emb.weight")
    hits = [n for n in ast.walk(probe) if isinstance(n, ast.Attribute) and n.attr in RAW]
    assert len(hits) == 2
