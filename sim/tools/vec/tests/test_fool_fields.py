"""The Fool observation fields (v0.113.0, appended 2026-11-14; sim/ENV_SPEC.md and sim/VEC.md "Fool fields"): the three
appended buffers, the static card_tags table and the CardTag enum, and zeros for characters without arrows."""

import numpy as np
import pytest

from sts2vec import VecEnv, random_actions
from sts2vec.schema import Schema

from conftest import SMALL_POOL

TAGS = ["None", "Strike", "Defend", "Minion", "OstyAttack", "Shiv", "Wah", "Cho", "Ki", "Shoot"]


def test_fool_buffers_are_appended_after_map_routes(schema):
    names = schema.names
    assert names[43:46] == ["arrows", "enemy_arrows", "hand_calc"]     # inputs v3 appended 46-48 after them (2026-11-15)
    assert names.index("map_routes") == 42, "every earlier buffer keeps its index"
    assert schema["arrows"].shape == (10,)
    assert schema["arrows"].fields == ("slots", "retrieved", "away", "destroyed", "melody_wah", "melody_cho",
                                       "melody_ki", "melody_n", "encore_plays_left", "mythic_form_upgraded")
    assert schema["enemy_arrows"].shape == (schema.caps["ENEMIES"], 2)
    assert schema["enemy_arrows"].fields == ("impaled_arrows", "hit_counter")
    assert schema["hand_calc"].shape == (schema.caps["HAND"], 3)
    assert schema["hand_calc"].fields == ("hits_preview", "calc_var_id", "calc_value")
    for b in ("arrows", "enemy_arrows", "hand_calc"):
        assert schema[b].dtype == np.int32
        assert b in schema.observation_names


def test_card_tags_table(schema):
    assert list(schema.vocab.enum("CardTag")) == TAGS, "the game's CardTag order (Entities.Cards/CardTag.cs)"
    t = schema.card_tags
    k = schema.card_tags_cols()
    assert schema.card_tags_fields == ("tag_mask",)
    assert t.dtype == np.int32 and t.shape == (len(schema.vocab.cards), 1)
    assert not t[:2].any(), "rows 0 (none) and 1 (unknown) are zero"
    assert not (t[:, k.tag_mask] & 1).any(), "bit 0 (None) is never set"
    cards = schema.vocab.cards
    assert schema.card_tag_bit("Shoot") == 1 << 9
    assert t[cards.index_of("FOOLISH_SHOT"), k.tag_mask] == 1 << 9
    assert t[cards.index_of("WAH_BLAST"), k.tag_mask] == 1 << 6
    assert t[cards.index_of("KI_REST"), k.tag_mask] == 1 << 8
    assert t[cards.index_of("STRIKE_IRONCLAD"), k.tag_mask] == 1 << 1
    ids = np.array([cards.index_of("FOOLISH_SHOT"), cards.index_of("STRIKE_IRONCLAD"), 0])
    assert schema.has_card_tag(ids, "Shoot").tolist() == [True, False, False]
    assert schema.has_card_tag(ids, "Strike").tolist() == [False, True, False]
    # unported ids carry no tags (unknown), like their card_static row
    ported = schema.card_static[:, schema.card_static_cols().ported]
    assert not t[ported == 0].any()
    with pytest.raises(KeyError):
        schema.card_tag_bit("Nope")


def test_card_tags_absent_on_an_older_schema(schema):
    import json
    raw = schema.raw.copy()
    raw.pop("card_tags")
    old = Schema.from_json(json.dumps(raw))
    assert old.card_tags.shape == (0, 0) and old.card_tags_fields == ()
    with pytest.raises(KeyError):
        old.card_tags_cols()


def test_fool_buffers_zero_without_arrows(full):
    """Non-Fool characters with no Shoot or melody card: arrows and enemy_arrows stay zero at every step."""
    rng = np.random.default_rng(7)
    with VecEnv(4, threads=2, pool=SMALL_POOL) as env:
        obs = env.reset()
        hand_calc_seen = 0
        for _ in range(300):
            assert not obs["arrows"].any()
            assert not obs["enemy_arrows"].any()
            hand_calc_seen += int(obs["hand_calc"][..., 0].any())
            obs, *_ = env.step(random_actions(rng, obs["cand_n"]))
        assert hand_calc_seen > 0, "hits_preview is written for attacks in hand"
