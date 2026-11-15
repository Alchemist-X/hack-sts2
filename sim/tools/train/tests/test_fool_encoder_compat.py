"""The Fool observation append (encoder 91ed4d28f733d02f -> the library with the arrows / enemy_arrows / hand_calc buffers,
the card_tags table and the CardTag enum, 2026-11-14) changes nothing the model reads, so `features.check_spec_compat`
accepts every existing checkpoint spec on the new library without a change to the function.

Fixtures: the real student-checkpoint spec (data/spec-3b73317739c650bd.json, game v0.111.0) and a synthetic spec of the
library just before the append (the live spec with the CardTag enum removed and encoder_version 91ed4d28f733d02f, the
version sim/ENV_SPEC.md recorded on fool/base 674ab7b): a spec, never a real checkpoint.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from sts2train.features import USED_BUFFERS, ModelSpec, check_spec_compat, spec_diff

DATA = Path(__file__).parent / "data"
PRE_FOOL = "91ed4d28f733d02f"
FOOL_BUFFERS = ("arrows", "enemy_arrows", "hand_calc")


@pytest.fixture(scope="module")
def schema():
    from sts2vec import load, schema_of

    return schema_of(load())


@pytest.fixture(scope="module")
def live(schema) -> ModelSpec:
    return ModelSpec.from_schema(schema)


def _pre_fool(live: ModelSpec) -> dict:
    d = copy.deepcopy(live.to_json())
    d["encoder_version"] = PRE_FOOL
    d["enums"].pop("CardTag")
    return d


def test_library_publishes_the_fool_append(schema, live):
    assert [b.name for b in schema.buffers][43:46] == list(FOOL_BUFFERS)     # inputs v3 appended 46-48 after them
    assert "CardTag" in schema.vocab.enums and "card_tags" in schema.raw
    assert not set(FOOL_BUFFERS) & set(USED_BUFFERS), "no trained model reads the appended buffers"
    # since --inputs-fool (2026-11-14) a spec records the Fool buffers (like the V2_BUFFERS); they are model inputs only
    # of a model with inputs_fool (spec_diff below: a checkpoint without them is still "identical")
    assert set(FOOL_BUFFERS) <= set(live.shapes) and live.card_tags is not None


def test_pre_fool_spec_is_accepted_as_identical(live):
    old = _pre_fool(live)
    block, widened, other = spec_diff(old, live)
    assert block == [] and widened == {}
    assert f"encoder_version {PRE_FOOL} -> {live.encoder_version}" in other
    assert any(x.startswith("enum CardTag: absent -> 10") and "not read by the model" in x for x in other)
    rec = check_spec_compat(old, live)
    assert rec["model_inputs"] == "identical" and rec["checkpoint_encoder_version"] == PRE_FOOL


def test_student_checkpoint_spec_is_still_accepted(live):
    old = json.loads((DATA / "spec-3b73317739c650bd.json").read_text())
    rec = check_spec_compat(old, live)          # raises SpecMismatch if a model input differs
    assert rec["model_inputs"] in ("identical", "widened")
    assert any(x.startswith("enum CardTag: absent") for x in rec["other_differences"])
