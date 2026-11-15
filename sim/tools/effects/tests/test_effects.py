"""Unit tests for the effect-descriptor generator (standard library only).

    python3 -m unittest discover -s sim/tools/effects/tests -v
"""
import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import gen_effects  # noqa: E402
from descriptor import CLAUSE_FIELDS, MAX_CLAUSES, row_fields  # noqa: E402

_CACHE = {}


def _bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def _json(path):
    return json.loads(_bytes(path))


def results():
    if 'r' not in _CACHE:
        tmp = tempfile.mkdtemp(prefix='effects-test-')
        with contextlib.redirect_stdout(io.StringIO()):
            _CACHE['r'] = gen_effects.main(['--out', tmp, '--report-sample', '5'])
        _CACHE['out'] = tmp
    return _CACHE['r']


def results_v0111():
    """The generator at --version v0.111.0 on the same (gated) tree: frozen copies and inline gates select the old rules."""
    if 'r111' not in _CACHE:
        tmp = tempfile.mkdtemp(prefix='effects-test-v0111-')
        with contextlib.redirect_stdout(io.StringIO()):
            _CACHE['r111'] = gen_effects.main(['--version', 'v0.111.0', '--out', tmp, '--report-sample', '5'])
    return _CACHE['r111']


def item(kind, iid, res=None):
    for it in (res or results())[kind]:
        if it.id == iid:
            return it
    raise KeyError(iid)


def find(it, **kw):
    """Clauses of `it` whose attributes equal every given value."""
    return [c for c in it.clauses if all(getattr(c, k) == v for k, v in kw.items())]


class SilentCards(unittest.TestCase):
    def test_neutralize(self):
        it = item('cards', 'NEUTRALIZE')
        d = find(it, trigger='on_play', effect='damage', scope='one_enemy')
        self.assertEqual((d[0].amount, d[0].amount_upg), (3, 4))
        w = find(it, effect='apply_power', power='WEAK_POWER', scope='one_enemy', family='weak')
        self.assertEqual((w[0].amount, w[0].amount_upg), (1, 2))

    def test_survivor(self):
        it = item('cards', 'SURVIVOR')
        b = find(it, trigger='on_play', effect='block', scope='self')
        self.assertEqual((b[0].amount, b[0].amount_upg), (8, 11))
        self.assertEqual(find(it, effect='discard')[0].amount, 1)

    def test_deadly_poison(self):
        it = item('cards', 'DEADLY_POISON')
        p = find(it, trigger='on_play', effect='apply_power', family='poison', scope='one_enemy')
        self.assertEqual((p[0].amount, p[0].amount_upg), (5, 7))

    def test_footwork(self):
        it = item('cards', 'FOOTWORK')
        p = find(it, effect='apply_power', power='DEXTERITY_POWER', scope='self')
        self.assertEqual((p[0].amount, p[0].amount_upg), (2, 3))

    def test_blade_dance(self):
        it = item('cards', 'BLADE_DANCE')
        c = find(it, effect='create_card', card='SHIV', pile='hand')
        self.assertEqual((c[0].amount, c[0].amount_upg), (3, 4))
        self.assertIn('exhaust', it.keywords)

    def test_noxious_fumes(self):
        it = item('cards', 'NOXIOUS_FUMES')
        p = find(it, trigger='turn_start', effect='apply_power', family='poison', scope='all_enemies')
        self.assertEqual((p[0].amount, p[0].amount_upg), (2, 3))

    def test_tingsha_style_discard_payoff_card(self):
        # v0.113.0 rewrote Memento Mori (v0.111.0: 9/11 + 4/5 per card discarded this turn) into a Sly card: deal
        # 19/23 to the lowest-HP enemy; discarded during your turn, it plays itself
        it = item('cards', 'MEMENTO_MORI')
        base = find(it, effect='damage', amount_kind='flat')
        self.assertEqual((base[0].amount, base[0].amount_upg), (19, 23))
        self.assertIn('sly', it.keywords)
        self.assertTrue(find(it, trigger='on_discard_self', effect='autoplay'))

    def test_sly_cards(self):
        for cid in ('REFLEX', 'TACTICIAN', 'UNTOUCHABLE', 'FLICK_FLACK'):
            it = item('cards', cid)
            self.assertIn('sly', it.keywords, cid)
            self.assertTrue(find(it, trigger='on_discard_self', effect='autoplay'), cid)
        self.assertEqual(find(item('cards', 'REFLEX'), effect='draw')[0].amount, 2)
        self.assertEqual(find(item('cards', 'TACTICIAN'), effect='energy')[0].amount_upg, 2)

    def test_dodge_and_roll_next_turn(self):
        it = item('cards', 'DODGE_AND_ROLL')
        self.assertTrue(find(it, trigger='turn_start', freq='next_turn', effect='block'))

    def test_bubble_bubble_condition(self):
        it = item('cards', 'BUBBLE_BUBBLE')
        self.assertTrue(find(it, cond='enemy_has_poison', effect='apply_power', family='poison'))

    def test_dagger_spray_repeat(self):
        c = find(item('cards', 'DAGGER_SPRAY'), effect='damage', scope='all_enemies')[0]
        self.assertEqual(c.repeat, 2)

    def test_skewer_x(self):
        c = find(item('cards', 'SKEWER'), effect='damage')[0]
        self.assertEqual(c.repeat, -1)

    def test_accuracy_power_card_is_shiv_damage_mod(self):
        self.assertTrue(find(item('cards', 'ACCURACY'), effect='damage_mod', trig_filter='shiv'))

    def test_afterimage(self):
        it = item('cards', 'AFTERIMAGE')
        self.assertTrue(find(it, trigger='card_played', effect='block', amount=1))
        self.assertNotIn('innate', it.keywords)          # Innate is added by the upgrade only
        self.assertIn('innate', it.keywords_upg)


class Relics(unittest.TestCase):
    def test_akabeko_combat_start(self):
        c = find(item('relics', 'AKABEKO'), trigger='combat_start', effect='apply_power', family='vigor')[0]
        self.assertEqual(c.amount, 8)

    def test_anchor(self):
        self.assertEqual(find(item('relics', 'ANCHOR'), trigger='combat_start', effect='block')[0].amount, 10)

    def test_kunai_every_n(self):
        # v3: "in a single turn" -> every_n_in_turn (the count resets each turn)
        c = find(item('relics', 'KUNAI'), trigger='card_played', trig_filter='attack', freq='every_n_in_turn')[0]
        self.assertEqual((c.freq_n, c.power, c.amount), (3, 'DEXTERITY_POWER', 1))

    def test_tingsha_discard_trigger(self):
        c = find(item('relics', 'TINGSHA'), trigger='card_discarded', effect='damage', scope='random_enemy')[0]
        self.assertEqual(c.amount, 3)

    def test_pickup_max_hp(self):
        it = item('relics', 'MANGO')
        self.assertEqual(find(it, trigger='pickup', effect='max_hp')[0].amount, 14)
        self.assertIn('pickup', it.slots)

    def test_rest_site(self):
        it = item('relics', 'REGAL_PILLOW')
        self.assertTrue(find(it, trigger='rest_site', effect='heal', amount=15))
        self.assertIn('rest_site', it.slots)

    def test_shop(self):
        it = item('relics', 'MEMBERSHIP_CARD')
        self.assertTrue(find(it, effect='price_mod'))
        self.assertIn('shop', it.slots)

    def test_turn_end_condition(self):
        c = find(item('relics', 'ORICHALCUM'), trigger='turn_end', effect='block')[0]
        self.assertEqual((c.cond, c.amount), ('no_block', 6))

    def test_nth_turn(self):
        c = find(item('relics', 'CANDELABRA'), trigger='turn_start', effect='energy')[0]
        self.assertEqual((c.trig_n, c.amount), (2, 2))

    def test_once_per_combat(self):
        c = find(item('relics', 'CENTENNIAL_PUZZLE'), trigger='hp_lost', effect='draw')[0]
        self.assertEqual((c.freq, c.amount), ('once_per_combat', 3))

    def test_hp_threshold(self):
        c = find(item('relics', 'MEAT_ON_THE_BONE'), trigger='combat_end', effect='heal')[0]
        self.assertEqual((c.cond, c.cond_n, c.amount), ('hp_at_or_below_pct', 50, 12))

    def test_map(self):
        it = item('relics', 'PLANISPHERE')
        self.assertTrue(find(it, trigger='map', effect='heal'))
        self.assertIn('map', it.slots)

    def test_rewards(self):
        self.assertIn('rewards', item('relics', 'PRAYER_WHEEL').slots)

    def test_all_enemies_status_at_combat_start(self):
        c = find(item('relics', 'TWISTED_FUNNEL'), trigger='combat_start', family='poison')[0]
        self.assertEqual(c.scope, 'all_enemies')

    def test_shuriken(self):
        c = find(item('relics', 'SHURIKEN'), trigger='card_played', family='strength')[0]
        self.assertEqual(c.freq_n, 3)


class PotionsPowers(unittest.TestCase):
    def test_poison_potion(self):
        it = item('potions', 'POISON_POTION')
        self.assertTrue(find(it, trigger='on_play', effect='apply_power', family='poison'))

    def test_noxious_fumes_power_per_stack(self):
        c = find(item('powers', 'NOXIOUS_FUMES_POWER'), trigger='turn_start', family='poison')[0]
        self.assertEqual((c.amount_kind, c.scope), ('per_stack', 'all_enemies'))


class Tables(unittest.TestCase):
    def test_rows_align_with_vocab_and_bin(self):
        results()
        out = _CACHE['out']
        man = _json(os.path.join(out, 'manifest.json'))
        fields = row_fields()
        self.assertEqual(man['fields'], fields)
        self.assertEqual(fields[5 + len(CLAUSE_FIELDS) - 1], 'c0.source')
        # v0.113.0 vocab sizes; the first v0.111.0 ids (sim/ENV_SPEC.md: 598 / 299 / 66 / 245) are the pinned v0.111.0
        # lists of encoder 3b73317739c650bd in their order (sorted), the v0.113.0 additions follow (sorted block)
        expect = {'cards': (719, 598), 'relics': (316, 299), 'potions': (69, 66), 'powers': (286, 245)}
        pins = gen_effects.read_vocab_pins(gen_effects.DEFAULT_PINS)
        v0111 = _json(os.path.join(gen_effects.REPO, 'sim', 'specs', 'vocab',
                                   'schema-3b73317739c650bd.vocab.json'))['vocab']
        for kind, (n, n_old) in expect.items():
            t = _json(os.path.join(out, f'{kind}.json'))
            self.assertEqual(len(t['vocab']), n)
            self.assertEqual(t['vocab'][:2], ['', '?'])
            self.assertEqual(t['vocab'][:n_old], v0111[kind])
            self.assertEqual(t['vocab'][2:n_old], sorted(t['vocab'][2:n_old]))
            self.assertEqual(t['vocab'][2:], [i for b in pins[kind] for i in b])
            self.assertEqual(len(t['rows']), n)
            self.assertEqual(t['rows'][0], [0] * len(fields))
            raw = _bytes(os.path.join(out, f'{kind}.bin'))
            self.assertEqual(len(raw), 4 * n * len(fields))
            flat = struct.unpack(f'<{n * len(fields)}i', raw)
            self.assertEqual(list(flat[len(fields) * 5:len(fields) * 6]), t['rows'][5])

    def test_deterministic(self):
        results()
        out1 = _CACHE['out']
        tmp = tempfile.mkdtemp(prefix='effects-test2-')
        with contextlib.redirect_stdout(io.StringIO()):
            gen_effects.main(['--out', tmp, '--report-sample', '5'])
        for f in ('cards.bin', 'relics.json', 'powers_text.json'):
            self.assertEqual(_bytes(os.path.join(out1, f)), _bytes(os.path.join(tmp, f)), f)


class PinnedVocab(unittest.TestCase):
    def test_vocab_order(self):
        # pinned blocks in order (each id once), then live ids no block pins, sorted; a pinned id with no live def
        # keeps its index
        v = gen_effects.vocab(['C', 'A', 'Z', 'B', '', '?'], [['B', 'X', 'A'], ['A', 'Y']])
        self.assertEqual(v, ['', '?', 'B', 'X', 'A', 'Y', 'C', 'Z'])
        self.assertEqual(gen_effects.vocab(['C', 'A']), ['', '?', 'A', 'C'])

    def test_read_pins(self):
        pins = gen_effects.read_vocab_pins(gen_effects.DEFAULT_PINS)
        for k in ('cards', 'relics', 'potions', 'powers'):
            self.assertEqual(len(pins[k]), 2, k)          # 0.111.0, then 0.113.0
        self.assertIn('NEUTRALIZE', pins['cards'][0])


class ReviewRules(unittest.TestCase):
    """One test per parser rule fixed in the 2026-11-14 review of the Silent review set (review/judgements.json)."""

    def one(self, kind, iid, **kw):
        cl = find(item(kind, iid), **kw)
        self.assertTrue(cl, f'{iid}: no clause with {kw}: ' + ' | '.join(c.words() for c in item(kind, iid).clauses))
        return cl[0]

    def none(self, kind, iid, **kw):
        self.assertFalse(find(item(kind, iid), **kw), f'{iid}: unexpected clause {kw}')

    def test_keywords_are_the_canonical_declaration(self):
        self.assertNotIn('unplayable', item('cards', 'BEAT_DOWN').keywords)      # HasKeyword(Unplayable) is a check
        it = item('cards', 'ANOINTED')
        self.assertNotIn('retain', it.keywords)
        self.assertIn('retain', it.keywords_upg)                                   # OnUpgrade AddKeyword
        self.assertNotIn('ethereal', item('cards', 'APPARITION').keywords_upg)    # OnUpgrade RemoveKeyword

    def test_review_set_drops_multiplayer_only_cards(self):
        import review_set
        mp = review_set.multiplayer_only(os.path.join(gen_effects.REPO, 'sim', 'Sts2Sim.Core'))
        self.assertIn('BELIEVE_IN_YOU', mp)
        self.assertNotIn('NEUTRALIZE', mp)

    def test_turn_counts(self):
        c = self.one('relics', 'STONE_CALENDAR', trigger='turn_end', freq='nth_turn')
        self.assertEqual(c.trig_n, 7)
        self.assertEqual(self.one('cards', 'THE_BOMB', trigger='turn_end', freq='after_n_turns').freq_n, 3)
        self.assertEqual(self.one('cards', 'TORIC_TOUGHNESS', trigger='turn_start', freq='next_n_turns').freq_n, 2)
        self.assertEqual(self.one('potions', 'CLARITY', trigger='turn_start', effect='draw').freq_n, 3)
        self.assertEqual(self.one('relics', 'HAPPY_FLOWER', freq='every_n_turns').freq_n, 3)
        self.assertEqual(self.one('powers', 'NEMESIS_POWER', freq='every_n_turns').freq_n, 2)

    def test_combat_counts(self):
        self.assertEqual(self.one('cards', 'GUILTY', effect='remove_card', freq='after_n_combats').freq_n, 5)
        self.assertEqual(self.one('relics', 'FISHING_ROD', freq='every_n_combats').freq_n, 3)
        self.assertEqual(self.one('relics', 'BONE_TEA', freq='next_n_combats').freq_n, 1)   # field initialiser

    def test_every_n_after_a_placeholder(self):
        self.assertEqual(self.one('relics', 'IRON_CLUB', trigger='card_played', effect='draw', freq='every_n').freq_n, 4)

    def test_percent_formatters_and_def_consts(self):
        c = self.one('relics', 'BOWLER_HAT', effect='gold_mod')
        self.assertEqual((c.amount, c.amount_kind), (25, 'percent'))
        c = self.one('powers', 'VULNERABLE_POWER', effect='damage_mod')
        self.assertEqual((c.amount, c.amount_kind), (50, 'percent'))
        c = self.one('powers', 'WEAK_POWER', effect='damage_mod')
        self.assertEqual((c.amount, c.amount_kind, c.trig_filter), (-25, 'percent', 'attack'))

    def test_text_amount_and_sign_win(self):
        self.assertEqual(self.one('relics', 'BIG_MUSHROOM', effect='draw_mod').amount, -2)
        self.assertEqual(self.one('cards', 'DEBT', effect='lose_gold').amount, 10)

    def test_all_and_until_full(self):
        self.assertEqual(self.one('cards', 'APOTHEOSIS', effect='upgrade').amount_kind, 'all')
        self.assertEqual(self.one('cards', 'SCRAWL', effect='draw').amount_kind, 'until_full')
        self.assertEqual(self.one('relics', 'LEES_WAFFLE', effect='heal').amount_kind, 'all')
        self.assertEqual(self.one('cards', 'SALVO', effect='retain').amount_kind, 'all')

    def test_counts_of_per_count_amounts(self):
        self.assertEqual(self.one('cards', 'FLECHETTES', effect='damage').count_of, 'skills_in_hand')
        self.assertEqual(self.one('cards', 'FINISHER', effect='damage').count_of, 'attacks_played_this_turn')
        self.assertEqual(self.one('cards', 'MIND_BLAST', effect='damage', amount_kind='equal_to').count_of,
                         'cards_in_draw_pile')
        c = self.one('cards', 'PRECISE_CUT', amount_kind='per_count')
        self.assertEqual((c.amount, c.count_of), (-2, 'other_cards_in_hand'))
        self.assertEqual(self.one('cards', 'ECHOING_SLASH', amount_kind='per_count').count_of, 'enemies_killed')

    def test_choose_one_is_one_card(self):
        self.assertEqual(len(find(item('cards', 'ABUNDANCE'), effect='create_card')), 1)
        self.assertEqual(len(find(item('potions', 'SKILL_POTION'), effect='create_card')), 1)
        self.one('cards', 'SEEKER_STRIKE', effect='select_to_hand')
        self.none('cards', 'SEEKER_STRIKE', effect='create_card')

    def test_multi_value_filters(self):
        c = self.one('relics', 'RAINBOW_RING', trigger='card_played', power='STRENGTH_POWER')
        self.assertEqual(set(c.filters), {'attack', 'skill', 'power'})
        c = self.one('relics', 'RAZOR_TOOTH', trigger='card_played')
        self.assertEqual(set(c.filters), {'attack', 'skill'})
        self.assertEqual(set(self.one('cards', 'NOSTALGIA', trigger='card_played').filters), {'attack', 'skill'})

    def test_enemy_scopes(self):
        self.assertEqual(self.one('cards', 'DARK_SHACKLES', power='STRENGTH_POWER').scope, 'one_enemy')
        self.assertEqual(self.one('cards', 'WHISTLE', effect='stun').scope, 'one_enemy')
        self.assertEqual(self.one('powers', 'RAMPART_POWER', effect='block').scope, 'ally')

    def test_status_decay_and_strip(self):
        self.assertEqual(self.one('powers', 'POISON_POWER', effect='apply_power', power='POISON_POWER').amount, -1)
        self.assertEqual(self.one('powers', 'REGEN_POWER', effect='apply_power', power='REGEN_POWER').amount, -1)
        self.one('cards', 'EXPOSE', effect='remove_power', power='ARTIFACT_POWER', scope='one_enemy')
        self.one('cards', 'SHOCKWAVE', power='VULNERABLE_POWER', scope='all_enemies')       # "Weak and Vulnerable"

    def test_temporary_stat_powers(self):
        c = self.one('powers', 'ANTICIPATE_POWER', trigger='on_play', power='DEXTERITY_POWER')
        self.assertEqual((c.scope, c.amount, c.amount_kind), ('self', 1, 'per_stack'))
        self.assertEqual(self.one('powers', 'ANTICIPATE_POWER', trigger='turn_end').amount, -1)
        self.assertEqual(self.one('powers', 'DARK_SHACKLES_POWER', trigger='on_play').amount, -1)   # IsPositive false
        self.none('powers', 'ANTICIPATE_POWER', scope='one_enemy')

    def test_upgrade_only_clause(self):
        c = self.one('cards', 'KNIFE_TRAP', effect='upgrade')
        self.assertEqual((c.amount, c.amount_upg), (0, 1))
        self.assertEqual(self.one('cards', 'DUAL_WIELD', effect='create_card').amount_upg, 2)

    def test_code_only_clauses_need_text(self):
        self.none('relics', 'BURNING_STICKS', effect='exhaust')
        self.none('relics', 'MYSTIC_LIGHTER', effect='enchant')
        self.none('relics', 'SOZU', effect='gain_potion')
        self.none('relics', 'ECTOPLASM', effect='lose_gold')
        self.none('relics', 'FUR_COAT', effect='heal')

    def test_unknown_marker(self):
        c = self.one('relics', 'FUR_COAT', effect='unknown')
        self.assertEqual(c.unknown, 1)
        it = item('cards', 'MAD_SCIENCE')                     # a menu of alternatives: unknown, not the union
        self.assertEqual([c.effect for c in it.clauses], ['unknown'])

    def test_power_card_modifiers_are_passive(self):
        c = self.one('cards', 'PHANTOM_BLADES', effect='retain')
        self.assertEqual((c.trigger, c.trig_filter), ('passive', 'shiv'))

    def test_duplicates_removed(self):
        self.assertEqual(len(find(item('relics', 'MEMBERSHIP_CARD'), effect='price_mod')), 1)
        self.assertEqual(len(find(item('powers', 'ADAPTABLE_POWER'), effect='prevent_death')), 1)

    def test_condition_filters(self):
        c = self.one('cards', 'ESCAPE_PLAN', effect='block')
        self.assertEqual((c.cond, c.filters), ('drew_card_type', ('skill',)))
        self.assertEqual(self.one('cards', 'CLASH', effect='damage').cond, 'all_hand_card_type')

    def test_relic_one_shot_without_upon_pickup(self):
        c = self.one('relics', 'PANDORAS_BOX', effect='transform')
        self.assertEqual((c.trigger, c.amount_kind), ('pickup', 'all'))
        c = self.one('relics', 'LIZARD_TAIL', effect='heal')
        self.assertEqual((c.trigger, c.freq, c.freq_n, c.amount_kind), ('would_die', 'limited_uses', 1, 'percent'))

    def test_to_yourself_and_unruled_conditions(self):
        self.assertEqual(self.one('powers', 'NEUROSURGE_POWER', power='DOOM_POWER').scope, 'self')
        c = self.one('cards', 'FLATTEN', effect='cost_change')
        self.assertEqual((c.cond, c.unknown), ('unknown', 1))      # no rule for "if Osty has attacked": a marker
        self.assertEqual(self.one('cards', 'ASHEN_STRIKE', amount_kind='per_count').count_of, 'cards_in_exhaust_pile')
        self.assertEqual(self.one('powers', 'BURROWED_POWER', effect='stun').cond, 'block_broken')

    def test_v2_columns_are_appended(self):
        fields = row_fields()
        self.assertEqual(fields[302], 'kw:eternal')                 # last v1 column keeps its position
        self.assertEqual(fields[303], 'c0.count_of')
        results()
        t = _json(os.path.join(_CACHE['out'], 'relics.json'))
        row = t['rows'][t['vocab'].index('RAINBOW_RING')]
        from descriptor import CARD_FILTERS
        mask = row[fields.index('c0.filter_mask')]
        self.assertEqual(mask, sum(1 << CARD_FILTERS.index(f) for f in ('attack', 'skill', 'power')))


class V3Rules(unittest.TestCase):
    """Descriptor v3: one test per rule fixed after the 2026-11-14 independent audit (review/audit_2026-11-14.json),
    plus the appended columns."""

    def one(self, kind, iid, **kw):
        cl = find(item(kind, iid), **kw)
        self.assertTrue(cl, f'{iid}: no clause with {kw}: ' + ' | '.join(c.words() for c in item(kind, iid).clauses))
        return cl[0]

    def none_(self, kind, iid, **kw):
        cl = find(item(kind, iid), **kw)
        self.assertFalse(cl, f'{iid}: unexpected clause with {kw}: ' + ' | '.join(c.words() for c in cl))

    def test_a1_self_cost_is_a_property_in_hand(self):
        for iid, cnt in (('PINPOINT', 'skills_played_this_turn'), ('STOMP', 'attacks_played_this_turn'),
                         ('MIDNIGHT', 'cards_exhausted_this_combat'),
                         ('BANSHEES_CRY', 'ethereal_cards_played_this_combat')):
            c = self.one('cards', iid, effect='cost_change')
            self.assertEqual((c.trigger, c.scope, c.amount_kind, c.count_of), ('passive', 'this_card', 'per_count', cnt), iid)
        self.assertEqual(self.one('cards', 'KINGLY_KICK', effect='cost_change').scope, 'this_card')
        c = self.one('cards', 'ROCKET_PUNCH', effect='cost_change')
        self.assertEqual((c.trigger, c.scope, c.duration), ('card_created', 'this_card', 'until_played'))

    def test_a2_scope_per_call(self):
        self.one('relics', 'BRIMSTONE', power='STRENGTH_POWER', scope='self', amount=2)
        self.one('relics', 'BRIMSTONE', power='STRENGTH_POWER', scope='all_enemies', amount=1)
        self.assertEqual(self.one('cards', 'MONARCHS_GAZE', power='STRENGTH_POWER').scope, 'one_enemy')

    def test_a3_unconditional_clause_stays_unconditional(self):
        self.one('cards', 'EVIL_EYE', effect='block', cond='none', amount=8)
        self.one('cards', 'EVIL_EYE', effect='block', cond='exhausted_this_turn', amount=8)
        self.one('cards', 'DISMANTLE', effect='damage', cond='none')
        self.one('cards', 'DEATHS_DOOR', effect='block', cond='none')
        self.one('cards', 'SPITE', effect='damage', cond='none')
        self.one('cards', 'END_OF_DAYS', effect='apply_power', cond='none')
        self.one('cards', 'END_OF_DAYS', effect='kill', cond='doom_at_least_hp', scope='all_enemies')
        self.one('cards', 'CLASH', effect='damage', cond='all_hand_card_type')       # a restriction stays item-level

    def test_a4_rider_is_its_own_clause(self):
        self.one('cards', 'HEAVENLY_DRILL', effect='damage', cond='none', repeat=-1)
        c = self.one('cards', 'HEAVENLY_DRILL', effect='x_mod')
        self.assertEqual((c.cond, c.cond_n, c.amount, c.amount_kind), ('x_at_least', 4, 2, 'times'))
        self.assertEqual(self.one('cards', 'PACTS_END', effect='damage').cond, 'exhaust_pile_at_least')

    def test_a5_unplayable_cards_never_on_play(self):
        self.assertEqual(self.one('cards', 'MIND_ROT', effect='draw_mod').trigger, 'on_chosen_self')
        self.assertEqual(self.one('cards', 'SLOTH', effect='play_restriction').trigger, 'on_chosen_self')
        c = self.one('cards', 'WASTE_AWAY', effect='energy_mod')
        self.assertEqual((c.trigger, c.amount, c.duration), ('on_chosen_self', -1, 'this_combat'))
        self.none_('cards', 'BURN', trigger='on_play')
        self.one('cards', 'SLIMED', trigger='on_play', effect='draw')                 # a playable status keeps on_play

    def test_a6_double_names_the_status_and_target(self):
        c = self.one('cards', 'MOLTEN_FIST', effect='double')
        self.assertEqual((c.power, c.scope, c.family), ('VULNERABLE_POWER', 'one_enemy', 'vulnerable'))

    def test_a7_durations_counts_no_spurious_conditions(self):
        c = self.one('cards', 'SYNCHRONIZE', power='FOCUS_POWER')
        self.assertEqual((c.cond, c.duration, c.count_of), ('none', 'this_turn', 'unique_orbs'))
        self.assertEqual(self.one('cards', 'COMPILE_DRIVER', effect='draw').cond, 'none')
        self.assertEqual(self.one('cards', 'FEEDING_FRENZY', power='STRENGTH_POWER').duration, 'this_turn')
        self.assertEqual(self.one('relics', 'STONE_CRACKER', effect='upgrade').duration, 'this_combat')
        self.assertEqual(self.one('cards', 'THE_SCYTHE', effect='damage_mod').duration, 'permanent')
        self.assertEqual(self.one('powers', 'SOAR_POWER', effect='damage_mod').duration, 'until_other')
        # "this turn" inside a condition is no frequency; inside a trigger phrase it limits the trigger
        self.assertEqual(self.one('cards', 'EVIL_EYE', cond='exhausted_this_turn').freq, 'none')
        self.assertEqual(self.one('cards', 'RAGE', effect='block').freq, 'this_turn')

    def test_a8_take_damage_is_blockable(self):
        for iid in ('BURN', 'WITHER', 'DECAY', 'DISINTEGRATION'):
            self.one('cards', iid, effect='self_damage', scope='self')
        self.one('cards', 'OFFERING', effect='lose_hp')                              # "Lose 6 HP": HP loss
        self.one('cards', 'BAD_LUCK', effect='lose_hp')

    def test_b_object_type(self):
        self.assertEqual(self.one('relics', 'WAR_PAINT', effect='upgrade').obj, ('skill', 'random'))
        self.assertEqual(self.one('relics', 'WHETSTONE', effect='upgrade').obj, ('attack', 'random'))
        self.assertEqual(self.one('relics', 'CROSSBOW', effect='create_card').obj, ('attack', 'random'))
        self.assertEqual(self.one('potions', 'POWER_POTION', effect='create_card').obj, ('power', 'random'))
        self.assertEqual(self.one('cards', 'SECOND_WIND', effect='exhaust').obj, ('non_attack',))
        self.assertEqual(self.one('potions', 'OROBIC_ACID', effect='create_card').obj,
                         ('attack', 'skill', 'power', 'random'))
        self.assertEqual(self.one('cards', 'DISTRACTION', effect='cost_change').obj, ('skill', 'random'))
        self.assertEqual(self.one('relics', 'STONE_CRACKER', effect='upgrade').pile, 'draw')
        self.assertEqual(self.one('cards', 'HELLRAISER', effect='autoplay').obj, ())  # "a random enemy" is no object

    def test_b_repeat_upg_orb_enchant(self):
        c = self.one('cards', 'CONFLAGRATION', effect='damage')
        self.assertEqual((c.repeat, c.repeat_upg), (4, 5))
        self.assertEqual(self.one('cards', 'COOLHEADED', effect='channel_orb').orb, 'FROST_ORB')
        self.assertEqual(self.one('cards', 'GLASSWORK', effect='channel_orb').orb, 'GLASS_ORB')
        self.assertEqual(self.one('cards', 'QUADCAST', effect='evoke_orb').repeat, 4)
        self.assertEqual(self.one('relics', 'KIFUDA', effect='enchant').enchant, 'ADROIT')
        self.assertEqual(self.one('relics', 'NUTRITIOUS_SOUP', effect='enchant').enchant, 'TEZCATARAS_EMBER')

    def test_v3_columns_are_appended(self):
        man = _json(os.path.join(HERE, 'fixtures', 'manifest_v2_layout.json'))
        fields = row_fields()
        self.assertEqual(fields[:len(man['fields'])], man['fields'])                # every v2 column keeps its place
        self.assertEqual(fields[349], 'c0.obj_mask')
        self.assertEqual(fields[393], 'freq:every_n_in_turn')          # last v3 column (v4 appends after it)
        import descriptor as d
        cur = {'trigger': d.TRIGGERS, 'trig_filter': d.CARD_FILTERS, 'freq': d.FREQS, 'cond': d.CONDITIONS,
               'effect': d.EFFECTS, 'scope': d.SCOPES, 'family': d.FAMILIES, 'pile': d.PILES,
               'amount_kind': d.AMOUNT_KINDS, 'count_of': d.COUNTS, 'parse_status': d.PARSE_STATUS,
               'slots': d.SLOTS, 'keywords': d.KEYWORDS}
        for k, v in man['enums'].items():
            self.assertEqual(cur[k][:len(v)], v, k)                                   # enums only grow at the end
        results()
        t = _json(os.path.join(_CACHE['out'], 'relics.json'))
        row = t['rows'][t['vocab'].index('WAR_PAINT')]
        self.assertEqual(row[fields.index('c0.obj_mask')],
                         (1 << d.CARD_FILTERS.index('skill')) | (1 << d.CARD_FILTERS.index('random')))
        t = _json(os.path.join(_CACHE['out'], 'cards.json'))
        row = t['rows'][t['vocab'].index('CONFLAGRATION')]
        self.assertEqual((row[fields.index('c0.repeat')], row[fields.index('c0.repeat_upg')]), (4, 5))
        row = t['rows'][t['vocab'].index('COOLHEADED')]
        self.assertEqual(row[fields.index('c0.orb')], d.ORB_IDS.index('FROST_ORB'))
        self.assertEqual(row[fields.index('scope:this_card')], 0)
        row = t['rows'][t['vocab'].index('PINPOINT')]
        self.assertEqual(row[fields.index('scope:this_card')], 1)

    def test_orb_and_enchant_vocab_match_the_binding(self):
        path = os.environ.get('STS2VEC_SCHEMA') or os.path.join(HERE, *(['..'] * 6), 'env-int', 'data', 'schema-v0111.json')
        if not os.path.exists(path):
            self.skipTest('no binding schema dump next to this worktree')
        import descriptor as d
        v = _json(path)['vocab']
        self.assertEqual(v['orbs'], d.ORB_IDS)
        self.assertEqual(v['enchantments'], d.ENCHANT_IDS)


class StrictPassRules(unittest.TestCase):
    """Rules the strict v3 pass over the Silent review set showed (review/judgements.json, 'strict_pass')."""

    def one(self, kind, iid, **kw):
        cl = find(item(kind, iid), **kw)
        self.assertTrue(cl, f'{iid}: no clause with {kw}: ' + ' | '.join(c.words() for c in item(kind, iid).clauses))
        return cl[0]

    def test_wrong_items_of_the_strict_pass(self):
        c = self.one('cards', 'SHADOWMELD', effect='block_mod')            # doubles Block gained, not current Block
        self.assertEqual((c.amount, c.amount_kind, c.duration), (2, 'times', 'this_turn'))
        for iid in ('BELLOWS', 'BONE_TEA'):                                   # the whole hand, not 1 card
            c = self.one('relics', iid, effect='upgrade')
            self.assertEqual((c.amount_kind, c.pile), ('all', 'hand'))
        c = self.one('relics', 'THE_COURIER', effect='price_mod')
        self.assertEqual((c.amount, c.amount_kind), (-20, 'percent'))
        self.assertEqual(self.one('potions', 'BEETLE_JUICE', effect='damage_mod').scope, 'one_enemy')
        self.assertEqual(self.one('potions', 'OROBIC_ACID', effect='create_card').amount, 3)
        c = self.one('relics', 'SCROLL_BOXES', effect='create_card')            # a pack: count unknown, not 1 card
        self.assertEqual((c.amount_kind, c.unknown), ('none', 1))
        self.assertEqual(self.one('powers', 'STRATAGEM_POWER', effect='select_to_hand').amount_kind, 'per_stack')
        c = self.one('powers', 'CONFUSED_POWER', effect='cost_change')                 # v7: a random 0..3 cost
        self.assertEqual((c.unknown, c.amount, c.amount_kind, c.duration), (0, 3, 'random_upto', 'this_combat'))

    def test_set_to_amounts(self):
        c = self.one('relics', 'THE_BOOT', effect='damage_mod')         # v7 round 2: only a 1..4 hit becomes 5
        self.assertEqual((c.amount, c.amount_kind), (5, 'at_least'))
        self.assertEqual(self.one('powers', 'INTANGIBLE_POWER', effect='hp_loss_mod').amount_kind, 'set_to')
        self.assertEqual(self.one('cards', 'ENLIGHTENMENT', effect='cost_change').amount_kind, 'set_to')

    def test_every_n_in_a_single_turn(self):
        for iid in ('KUNAI', 'SHURIKEN', 'ORNAMENTAL_FAN', 'LETTER_OPENER', 'KUSARIGAMA'):
            self.assertEqual(self.one('relics', iid, trigger='card_played').freq, 'every_n_in_turn', iid)
        self.assertEqual(self.one('relics', 'IRON_CLUB', trigger='card_played').freq, 'every_n')

    def test_x_plus_n_upgrade_and_named_cards(self):
        self.one('cards', 'MALAISE', power='WEAK_POWER', amount_kind='x_cost')
        c = self.one('cards', 'MALAISE', power='WEAK_POWER', amount_kind='flat')
        self.assertEqual((c.amount, c.amount_upg), (0, 1))
        self.assertEqual(self.one('cards', 'BLADE_OF_INK', effect='create_card').enchant, 'INKY')
        self.assertEqual(self.one('potions', 'CUNNING_POTION', effect='create_card').obj, ('upgraded',))
        self.assertEqual(self.one('relics', 'CURSED_PEARL', effect='add_curse').card, 'GREED')
        self.assertEqual(self.one('cards', 'MAUL', effect='damage_mod').card, 'MAUL')
        self.assertEqual(self.one('cards', 'BOLAS', effect='select_to_hand').scope, 'this_card')
        self.assertEqual(self.one('relics', 'INFUSED_CORE', effect='damage_mod').orb, 'LIGHTNING_ORB')
        self.assertEqual(self.one('relics', 'DINGY_RUG', effect='reward_mod').obj, ('colorless',))
        c = self.one('cards', 'BOUNCING_FLASK', power='POISON_POWER')
        self.assertEqual((c.repeat, c.repeat_upg), (3, 4))


class V4Rules(unittest.TestCase):
    """Descriptor v4: one test per rule written after the third independent audit (review/audit3_2026-11-14.json),
    plus the appended columns (layout pinned against the v3 manifest)."""

    def one(self, kind, iid, **kw):
        cl = find(item(kind, iid), **kw)
        self.assertTrue(cl, f'{iid}: no clause with {kw}: ' + ' | '.join(c.words() for c in item(kind, iid).clauses))
        return cl[0]

    def none_(self, kind, iid, **kw):
        cl = find(item(kind, iid), **kw)
        self.assertFalse(cl, f'{iid}: unexpected clause with {kw}: ' + ' | '.join(c.words() for c in cl))

    def test_r1_first_n_and_next_n_counts(self):
        c = self.one('powers', 'CHAINS_OF_BINDING_POWER', effect='afflict')
        self.assertEqual((c.freq, c.freq_n, c.freq_n_kind), ('once_per_turn', 1, 'per_stack'))
        c = self.one('cards', 'VOID_FORM', effect='cost_change')
        self.assertEqual((c.freq, c.freq_n, c.freq_n_kind, c.amount_kind), ('once_per_turn', 2, 'flat', 'set_to'))
        self.assertEqual(self.one('powers', 'VOID_FORM_POWER', effect='cost_change').freq_n_kind, 'per_stack')
        c = self.one('cards', 'FERAL', effect='select_to_hand')
        self.assertEqual((c.trigger, set(c.filters), c.freq_n), ('card_played', {'zero_cost', 'attack'}, 1))
        self.assertEqual(self.one('powers', 'ECHO_FORM_POWER', effect='replay').trigger, 'card_played')   # v7 r2
        for kind, iid, n_kind in (('cards', 'POUNCE', 'flat'), ('cards', 'UNRELENTING', 'flat'),
                                  ('powers', 'FREE_SKILL_POWER', 'per_stack')):
            c = self.one(kind, iid, effect='cost_change')
            self.assertEqual((c.freq, c.freq_n, c.freq_n_kind, c.duration, c.amount, c.amount_kind),
                             ('limited_uses', 1, n_kind, 'until_played', 0, 'set_to'), iid)
        c = self.one('cards', 'BURST', effect='replay')   # v7 r2: ModifyCardPlayCount
        self.assertEqual((c.freq, c.duration), ('limited_uses', 'this_turn'))
        c = self.one('cards', 'BUFFER', effect='hp_loss_mod')
        self.assertEqual((c.freq_n, c.freq_n_upg), (1, 2))
        self.assertEqual(self.one('cards', 'VEILPIERCER', effect='cost_change').filters, ('ethereal',))
        c = self.one('relics', 'SILVER_CRUCIBLE', effect='upgrade')
        self.assertEqual((c.freq, c.freq_n, c.pile, c.amount_kind), ('limited_uses', 3, 'reward', 'all'))

    def test_r2_if_upgraded_alternatives(self):
        c = self.one('cards', 'ARMAMENTS', effect='upgrade')
        self.assertEqual((c.amount_kind, c.amount_kind_upg), ('flat', 'all'))
        c = self.one('cards', 'TRUE_GRIT', effect='exhaust')
        self.assertEqual((c.obj, c.obj_upg), (('random',), ()))
        self.assertEqual(self.one('cards', 'KNOCKDOWN', effect='damage_mod').amount_upg, 3)
        c = self.one('cards', 'ENLIGHTENMENT', effect='cost_change')
        self.assertEqual((c.duration, c.duration_upg, c.freq, c.freq_upg), ('this_turn', 'this_combat', 'this_turn', 'none'))
        for iid in ('REAVE', 'HIDDEN_DAGGERS', 'STORM_OF_STEEL'):
            self.assertEqual(self.one('cards', iid, effect='create_card').obj_upg, ('upgraded',), iid)
        self.assertIn('upgraded', self.one('cards', 'QUASAR', effect='create_card').obj_upg)
        self.assertEqual(self.one('cards', 'STOKE', effect='create_card').obj_upg, ('upgraded', 'random'))
        for iid in ('DARKNESS', 'TESLA_COIL'):
            c = self.one('cards', iid, effect='other')
            self.assertEqual((c.repeat, c.repeat_upg), (1, 2), iid)
        self.assertEqual(self.one('cards', 'TESLA_COIL', effect='other').scope, 'one_enemy')
        self.one('cards', 'MULTI_CAST', effect='evoke_orb', repeat=-1)
        c = self.one('cards', 'MULTI_CAST', effect='evoke_orb', repeat=0)
        self.assertEqual((c.amount, c.amount_upg, c.amount_kind), (0, 1, 'flat'))
        self.one('cards', 'TEMPEST', effect='channel_orb', amount_kind='x_cost')
        self.one('cards', 'TEMPEST', effect='channel_orb', amount=0, amount_upg=1)
        self.none_('cards', 'TEMPEST', effect='channel_orb', amount_kind='per_count')
        self.one('cards', 'STACK', effect='block', amount=0, amount_upg=3, amount_kind='flat')
        self.assertNotIn('IfUpgraded', item('cards', 'DUAL_WIELD').text)     # nested placeholder in a branch
        c = self.one('cards', 'COMPACT', effect='transform')                    # "into Fuel+": no column says so
        self.assertEqual((c.card, c.unknown), ('FUEL', 1))

    def test_r3_holder_frame(self):
        self.assertEqual(self.one('powers', 'STRANGLE_POWER', effect='lose_hp').scope, 'self')
        self.assertEqual(self.one('powers', 'DEMISE_POWER', effect='lose_hp').scope, 'self')
        self.assertEqual(self.one('powers', 'POISON_POWER', effect='lose_hp').scope, 'self')
        self.assertEqual(self.one('powers', 'SIC_EM_POWER', effect='summon').scope, 'one_enemy')
        self.assertEqual(self.one('powers', 'PAPER_CUTS_POWER', effect='lose_max_hp').scope, 'one_enemy')
        self.assertEqual({c.scope for c in find(item('powers', 'DEBILITATE_POWER'), effect='power_mod')}, {'self'})
        self.assertEqual(self.one('powers', 'THIEVERY_POWER', effect='lose_gold').scope, 'one_enemy')
        self.assertEqual(self.one('powers', 'HAUNT_POWER', effect='lose_hp').scope, 'random_enemy')

    def test_r4_pile_contract(self):
        for kind, iid, src, dst in (('cards', 'STRATAGEM', 'draw', 'hand'), ('cards', 'GRAVEBLAST', 'discard', 'hand'),
                                    ('cards', 'DREDGE', 'discard', 'hand'), ('cards', 'THINKING_AHEAD', 'hand', 'draw'),
                                    ('cards', 'HEADBUTT', 'discard', 'draw'), ('cards', 'WISH', 'draw', 'hand'),
                                    ('powers', 'STRATAGEM_POWER', 'draw', 'hand')):
            c = self.one(kind, iid, effect='select_to_hand')
            self.assertEqual((c.pile, c.pile_to), (src, dst), iid)
        c = self.one('cards', 'SHINING_STRIKE', effect='select_to_hand')
        self.assertEqual((c.scope, c.pile_to), ('this_card', 'draw'))
        c = self.one('cards', 'BLADE_DANCE', effect='create_card')
        self.assertEqual((c.pile, c.pile_to), ('hand', 'hand'))
        c = self.one('cards', 'AGGRESSION', effect='upgrade')                   # "... into your Hand and Upgrade it"
        self.assertEqual((c.pile, c.amount), ('hand', 1))

    def test_r5_filters(self):
        self.assertEqual(self.one('cards', 'SHADOW_STEP', effect='damage_mod').filters, ('attack',))
        c = self.one('cards', 'SUBROUTINE', effect='energy')
        self.assertEqual((c.trigger, c.trig_filter, c.amount), ('card_played', 'power', 1))
        self.assertEqual(self.one('cards', 'CONQUEROR', effect='damage_mod').card, 'SOVEREIGN_BLADE')
        self.assertEqual(self.one('relics', 'SNECKO_SKULL', effect='apply_power').trig_power, 'POISON_POWER')
        c = self.one('relics', 'RUINED_HELMET', effect='double')
        self.assertEqual((c.trigger, c.trig_power, c.power), ('power_applied', 'STRENGTH_POWER', 'STRENGTH_POWER'))
        self.assertEqual(self.one('cards', 'HAUNT', effect='lose_hp').trig_card, 'SOUL')
        c = self.one('powers', 'PARRY_POWER', effect='block')
        self.assertEqual((c.trigger, c.trig_card, c.scope), ('card_played', 'SOVEREIGN_BLADE', 'self'))
        self.assertEqual(self.one('relics', 'BOOK_REPAIR_KNIFE', effect='heal').trig_power, 'DOOM_POWER')

    def test_r6_limits(self):
        self.assertEqual(self.one('relics', 'PLANISPHERE', effect='heal').room, 'question_room')
        self.assertEqual(self.one('relics', 'PRAYER_WHEEL', effect='card_reward').room, 'monster')
        self.assertEqual(self.one('relics', 'LAVA_LAMP', effect='upgrade').pile, 'reward')
        c = self.one('relics', 'SILKEN_TRESS', effect='enchant')
        self.assertEqual((c.pile, c.freq, c.freq_n), ('reward', 'limited_uses', 1))
        self.assertEqual(self.one('relics', 'METRONOME', effect='damage').trig_n, 7)
        self.assertEqual(sorted((c.amount, c.obj) for c in find(item('relics', 'GLASS_EYE'), effect='create_card')),
                         [(1, ('rare',)), (2, ('common',)), (2, ('uncommon',))])
        self.assertEqual(self.one('cards', 'ANGER', effect='create_card').card, 'ANGER')
        c = self.one('cards', 'DOWSING', effect='transform')
        # v0.113.0 Models.Cards/Dowsing.cs:97 MaxRooms 4 (v0.111.0: 5, the frozen copy Cards/Defs/V0111/Dowsing.cs; see
        # VersionAwareScan.test_frozen_copy_and_inline_gates for the v0.111.0 tables)
        self.assertEqual((c.card, c.trig_n, c.room), ('ABUNDANCE', 4, 'question_room'))
        self.assertEqual(self.one('cards', 'DUALCAST', effect='evoke_orb').repeat, 2)
        self.assertEqual(self.one('relics', 'BOOKMARK', effect='cost_change').obj, ('retained', 'random'))
        c = self.one('powers', 'PLOW_POWER', effect='apply_power', power='STRENGTH_POWER')
        self.assertEqual((c.amount, c.amount_kind, c.freq), (-1, 'all', 'limited_uses'))

    def test_r7_free_is_set_to_zero(self):
        for kind in ('cards', 'relics', 'potions', 'powers'):
            for it in results()[kind]:
                for c in it.clauses:
                    if c.effect == 'cost_change' and c.amount_kind == 'flat':
                        self.assertFalse(c.amount == 0 and c.amount_upg == 0, f'{it.id}: {c.words()}')
        self.none_('cards', 'SCRAPE', effect='cost_change')                    # "that do not cost 0": a filter
        self.assertEqual(self.one('potions', 'TOUCH_OF_INSANITY', effect='cost_change').pile, 'hand')

    def test_v4_columns_are_appended(self):
        man = _json(os.path.join(HERE, 'fixtures', 'manifest_v3_layout.json'))
        fields = row_fields()
        self.assertEqual(fields[:len(man['fields'])], man['fields'])                # every v3 column keeps its place
        self.assertEqual((len(man['fields']), fields[394], fields[459]), (394, 'c0.freq_n_kind', 'c5.room'))
        import descriptor as d
        cur = {k: v for k, v in d.ENUM_OF_FIELD.items()}
        cur.update({'parse_status': d.PARSE_STATUS, 'slots': d.SLOTS, 'keywords': d.KEYWORDS, 'orb': d.ORB_IDS,
                    'enchant': d.ENCHANT_IDS})
        for k, v in man['enums'].items():
            self.assertEqual(cur[k][:len(v)], v, k)                                   # enums only grow at the end
        results()
        out = _CACHE['out']
        self.assertGreaterEqual(_json(os.path.join(out, 'manifest.json'))['descriptor_version'], 4)
        t = _json(os.path.join(out, 'relics.json'))
        pv = _json(os.path.join(out, 'powers.json'))['vocab']
        row = t['rows'][t['vocab'].index('SNECKO_SKULL')]
        self.assertEqual(row[fields.index('c0.trig_power')], pv.index('POISON_POWER'))
        row = t['rows'][t['vocab'].index('PLANISPHERE')]
        self.assertEqual(row[fields.index('c0.room')], d.ROOMS.index('question_room'))
        t = _json(os.path.join(out, 'cards.json'))
        row = t['rows'][t['vocab'].index('THINKING_AHEAD')]
        k = next(i for i in range(6) if row[fields.index(f'c{i}.effect')] == d.EFFECTS.index('select_to_hand'))
        self.assertEqual((row[fields.index(f'c{k}.pile')], row[fields.index(f'c{k}.pile_to')]),
                         (d.PILES.index('hand'), d.PILES.index('draw')))
        row = t['rows'][t['vocab'].index('ARMAMENTS')]
        k = next(i for i in range(6) if row[fields.index(f'c{i}.effect')] == d.EFFECTS.index('upgrade'))
        self.assertEqual((row[fields.index(f'c{k}.amount_kind')], row[fields.index(f'c{k}.amount_kind_upg')]),
                         (d.AMOUNT_KINDS.index('flat'), d.AMOUNT_KINDS.index('all')))
        row = t['rows'][t['vocab'].index('NEUTRALIZE')]                           # unchanged values repeat the base
        self.assertEqual(row[fields.index('c0.amount_kind_upg')], row[fields.index('c0.amount_kind')])


class V5FoolRules(unittest.TestCase):
    """Descriptor v5 (rules_fool.py): the Fool's mechanics as rules over the text and the def's tags; layout pinned
    against the v4 manifest (17 summary columns appended, nothing moved)."""

    one = V4Rules.one
    none_ = V4Rules.none_

    def test_v5_columns_are_appended(self):
        man = _json(os.path.join(HERE, 'fixtures', 'manifest_v4_layout.json'))
        fields = row_fields()
        self.assertEqual(fields[:len(man['fields'])], man['fields'])                # every v4 column keeps its place
        self.assertEqual((len(man['fields']), fields[460], fields[476]),
                         (460, 'trig:arrow_shot', 'fam:aim'))                      # v5's block: 460..476 (v6 after)
        import descriptor as d
        cur = dict(d.ENUM_OF_FIELD)
        cur.update({'parse_status': d.PARSE_STATUS, 'slots': d.SLOTS, 'keywords': d.KEYWORDS, 'orb': d.ORB_IDS,
                    'enchant': d.ENCHANT_IDS})
        for k, v in man['enums'].items():
            self.assertEqual(cur[k][:len(v)], v, k)                                   # enums only grow at the end
        self.assertGreaterEqual(d.DESCRIPTOR_VERSION, 6)                           # v6 appends after these

    def test_shoot_marks_the_damage_clause(self):
        c = self.one('cards', 'FOOLISH_SHOT', effect='shoot')
        self.assertEqual((c.trigger, c.scope, c.amount), ('on_play', 'one_enemy', 1))
        self.assertEqual(self.one('cards', 'FOOLISH_SHOT', effect='damage').amount, 15)
        self.assertEqual(self.one('cards', 'RAPID_SHOT', effect='shoot').repeat, 0)       # v7: one arrow per shot
        self.assertEqual(self.one('cards', 'RAPID_SHOT', effect='damage').repeat, 3)      # ... whose attack hits 3 times
        self.none_('cards', 'BOW_SMACK', effect='shoot')                       # a plain attack is no shot

    def test_conditions_and_triggers(self):
        self.assertEqual(self.one('cards', 'BOW_SMACK', effect='energy').cond, 'enemy_impaled')
        self.assertEqual(self.one('cards', 'ARROW_STAB', effect='select_to_hand').cond, 'has_arrow')
        self.assertEqual(self.one('powers', 'MOTIF_POWER', effect='draw').trigger, 'melody_gained')
        c = self.one('powers', 'LULLABY_POWER', effect='block')
        self.assertEqual((c.trigger, c.cond), ('melody_gained', 'all_melodies'))
        self.assertEqual(self.one('relics', 'TWINE', effect='block').trigger, 'dislodge')
        self.assertEqual(self.one('relics', 'FERTILIZER', effect='apply_power').trig_card, 'SADNESS')

    def test_arrow_effects_and_aim(self):
        c = self.one('cards', 'QUIVER', effect='arrow_slot')
        self.assertEqual((c.amount, c.amount_upg, c.unknown), (1, 2, 0))
        c = self.one('powers', 'AIM_POWER', effect='damage_mod')
        self.assertEqual((tuple(c.obj), c.freq, c.freq_n), (('shoot',), 'limited_uses', 1))
        c = self.one('powers', 'IMPALED_POWER', effect='dislodge', trigger='attacked')
        self.assertEqual((c.freq, c.freq_n, c.unknown), ('every_n', 3, 0))     # v7: HitCounter 3 (was unknown)

    def test_melody_tag_rule(self):
        c = self.one('cards', 'WAH_CHO_KI', effect='gain_melody')
        self.assertEqual((c.cond, set(c.obj), c.source), ('first_play_this_turn', {'wah', 'cho', 'ki'}, 1))
        self.assertEqual(set(self.one('cards', 'KI_WHIP', effect='gain_melody').obj), {'ki'})
        self.none_('cards', 'FOOLISH_SHOT', effect='gain_melody')              # Shoot is no melody tag


class VersionAwareScan(unittest.TestCase):
    """csharp_scan.CodeBase(core, version): frozen copies ([RulesUntil]) replace the current class only for the versions
    they cover, inline `GameVersions.CurrentIsV0113 ? A : B` gates resolve to the table's version, and
    [VersionExclusive("0.113.0")] content is in the v0.113.0 tables only."""

    def test_frozen_copy_and_inline_gates(self):
        old = results_v0111()
        c = find(item('cards', 'DOWSING', old), effect='transform')[0]
        self.assertEqual((c.card, c.trig_n), ('ABUNDANCE', 5))        # V0111/Dowsing.cs MaxRooms 5
        d = find(item('cards', 'MEMENTO_MORI', old), effect='damage')
        self.assertEqual(sorted((x.amount, x.amount_upg) for x in d), [(4, 5), (9, 11)])  # V0111/MementoMori.cs
        sp_new = find(item('cards', 'SPEEDSTER'), effect='apply_power')[0]
        sp_old = find(item('cards', 'SPEEDSTER', old), effect='apply_power')[0]
        self.assertEqual((sp_new.amount, sp_old.amount), (3, 2))       # Speedster.cs BasePower 3 / BasePowerV0111 2
        sv_new = find(item('cards', 'SALVO'), effect='damage')[0]
        sv_old = find(item('cards', 'SALVO', old), effect='damage')[0]
        self.assertEqual(((sv_new.amount, sv_new.amount_upg), (sv_old.amount, sv_old.amount_upg)), ((10, 14), (12, 16)))

    def test_version_exclusive_content(self):
        c = find(item('cards', 'DEFEND_FOOL'), effect='block')[0]
        self.assertEqual((c.amount, c.amount_upg), (5, 8))             # DefendFool.cs BaseBlock 5, +3
        self.assertNotEqual(item('cards', 'DEFEND_FOOL', results_v0111()).status, 'full')



class V6AuditRules(unittest.TestCase):
    """Descriptor v6 (rules_v6.py): the rules written after the independent Fool descriptor audit
    (review/audit_fool_2026-11-14.json); layout pinned against the v5 manifest (nothing moved)."""

    one = V4Rules.one
    none_ = V4Rules.none_

    def test_v6_columns_are_appended(self):
        man = _json(os.path.join(HERE, 'fixtures', 'manifest_v5_layout.json'))
        fields = row_fields()
        self.assertEqual(fields[:len(man['fields'])], man['fields'])                # every v5 column keeps its place
        self.assertEqual((len(man['fields']), fields[477], fields[495]), (477, 'c0.obj_card', 'eff:destroy_arrow'))
        import descriptor as d
        cur = dict(d.ENUM_OF_FIELD)
        cur.update({'parse_status': d.PARSE_STATUS, 'slots': d.SLOTS, 'keywords': d.KEYWORDS, 'orb': d.ORB_IDS,
                    'enchant': d.ENCHANT_IDS})
        for k, v in man['enums'].items():
            self.assertEqual(cur[k][:len(v)], v, k)                                   # enums only grow at the end
        self.assertEqual(d.summary_fields_v5(), [f for f in man['fields'] if f in d.summary_fields_v5()])
        self.assertGreaterEqual(d.DESCRIPTOR_VERSION, 6)

    def test_text_gain_never_replaces_a_code_modifier(self):
        c = self.one('powers', 'STRETCH_POWER', effect='block_mod')                 # not "gain Block"
        self.assertEqual((c.trigger, c.freq, c.freq_n, c.amount_kind), ('passive', 'limited_uses', 1, 'per_stack'))
        self.none_('powers', 'STRETCH_POWER', effect='block')
        c = self.one('relics', 'POCKETWATCH', effect='draw_mod')                    # not a card-play trigger
        self.assertEqual((c.trigger, c.freq, c.cond, c.cond_n, c.amount), ('passive', 'next_turn', 'few_cards_played', 3, 3))
        self.none_('relics', 'POCKETWATCH', trigger='card_played')
        c = self.one('relics', 'BAG_OF_PREPARATION', effect='draw')                 # the same moment: the text's gain stays
        self.assertEqual(c.trigger, 'combat_start')
        self.assertEqual(self.one('cards', 'TOOLS_OF_THE_TRADE', effect='draw').trigger, 'turn_start')

    def test_multiplier_per_stack(self):
        for pid in ('QUIETUS_POWER', 'HANG_POWER'):
            self.assertEqual(self.one('powers', pid, effect='damage_mod').amount_kind, 'times_per_stack', pid)
        self.assertEqual(self.one('powers', 'AIM_POWER', effect='damage_mod').amount_kind, 'per_stack')   # additive

    def test_increased_quantity_is_named(self):
        c = self.one('cards', 'SHOW_OFF', effect='power_mod')
        self.assertEqual((c.power, c.scope, c.amount, c.amount_upg, c.duration), ('AIM_POWER', 'this_card', 2, 3, 'permanent'))
        self.none_('cards', 'SHOW_OFF', effect='damage_mod')
        self.none_('powers', 'SHOW_OFF_POWER', effect='damage_mod')
        self.assertEqual(self.one('powers', 'SHOW_OFF_POWER', effect='power_mod').card, 'SHOW_OFF')
        self.assertEqual(self.one('cards', 'GENETIC_ALGORITHM', effect='block_mod').scope, 'this_card')
        self.assertEqual(self.one('cards', 'RAMPAGE', effect='damage_mod').scope, 'this_card')

    def test_no_zero_clause_row(self):
        import gen_effects
        results, _ = gen_effects.build(gen_effects.parse_args([]))
        for kind, items in results.items():
            for it in items:
                if it.has_text and it.status != 'empty':
                    self.assertTrue(it.clauses or any(n.startswith('override') for n in it.notes), it.id)
        c = self.one('powers', 'DIE_FOR_YOU_POWER', effect='unknown')
        self.assertEqual((c.trigger, c.unknown), ('unknown', 1))
        c = self.one('cards', 'JUDGEMENT', effect='kill')
        self.assertEqual((c.scope, c.cond, c.cond_n), ('one_enemy', 'hp_at_or_below', 30))

    def test_destroyed_arrow(self):
        for kind, iid in (('cards', 'QUIETUS'), ('powers', 'QUIETUS_POWER')):
            c = self.one(kind, iid, effect='destroy_arrow')
            self.assertEqual((c.freq, c.freq_n, tuple(c.obj), c.duration), ('limited_uses', 1, ('shoot',), 'this_turn'), iid)

    def test_counts(self):
        c = self.one('cards', 'LOST_LUTE', effect='autoplay')
        self.assertEqual((c.trigger, c.amount, c.amount_kind, c.pile), ('melody_gained', 1, 'flat', 'draw'))
        c = self.one('powers', 'LOST_LUTE_POWER', effect='autoplay')
        self.assertEqual((c.amount, c.amount_kind, c.pile), (1, 'per_stack', 'draw'))
        self.assertEqual(self.one('cards', 'THE_DEVIL', effect='autoplay').count_of, 'cards_exhausted')   # untouched
        c = self.one('cards', 'CHO_CHORUS', effect='autoplay')
        self.assertEqual((c.amount_kind, c.pile, set(c.obj)), ('all', 'hand', {'wah', 'ki'}))
        self.assertEqual(self.one('cards', 'EIDOLON', effect='autoplay').pile, 'exhaust')
        c = self.one('cards', 'THE_LOVERS', effect='create_card')
        self.assertEqual((c.amount_kind, c.pile, set(c.obj), set(c.obj_upg)),
                         ('until_full', 'hand', {'random'}, {'random', 'upgraded'}))
        self.assertEqual(self.one('cards', 'THE_MOON', effect='create_card').card, 'SHIV')
        c = self.one('cards', 'CHO_KI', effect='apply_power')
        self.assertEqual((c.power, c.amount_kind, c.count_of), ('STRETCH_POWER', 'equal_to', 'stacks'))
        c = self.one('cards', 'WAH_SYMPHONY', count_of='melody_cards_in_piles')
        self.assertEqual((c.amount, c.amount_upg, c.amount_kind, c.unknown), (4, 6, 'per_count', 0))
        c = self.one('cards', 'KI_CHANT', effect='select_to_hand')
        self.assertEqual((c.amount, c.pile, c.pile_to, c.choose_from, c.choose_from_upg, c.unknown),
                         (1, 'draw', 'hand', 3, 4, 0))
        self.none_('cards', 'KI_CHANT', effect='unknown')
        self.assertEqual(self.one('relics', 'TOOLBOX', effect='create_card').choose_from, 3)
        self.assertEqual(self.one('relics', 'HEFTY_TABLET', card='INJURY').choose_from, 0)        # added, not chosen
        self.assertEqual(self.one('relics', 'HEFTY_TABLET', obj=('rare',)).choose_from, 3)

    def test_which_card(self):
        c = self.one('cards', 'CHO_FIRM', cond='has_arrow')
        self.assertEqual((c.effect, c.amount, c.amount_upg, c.unknown), ('block', 6, 8, 0))
        c = self.one('cards', 'MOURNING_BLOW', effect='transform')
        self.assertEqual((c.scope, c.card, c.amount), ('this_card', 'SADNESS', 1))
        self.assertEqual(self.one('cards', 'MOURNING_BLOW', effect='select_to_hand').scope, 'this_card')
        for kind, iid in (('cards', 'ECSTASY'), ('powers', 'ECSTASY_POWER'), ('cards', 'PUNCH_OF_JOY')):
            c = self.one(kind, iid, effect='transform')
            self.assertEqual((c.card, c.obj_card), ('JOY', 'SADNESS'), iid)
        c = self.one('potions', 'BOTTLED_SONG', effect='cost_change')
        self.assertEqual((set(c.obj) - {'random'}, c.pile), ({'wah', 'cho', 'ki'}, 'hand'))


class V7AuditRules(unittest.TestCase):
    """Descriptor v7 (rules_v7.py, the second independent Fool audit): schema and one test per rule family."""

    one = V4Rules.one
    none_ = V4Rules.none_

    def test_v7_columns_are_appended(self):
        man = _json(os.path.join(HERE, 'fixtures', 'manifest_v6_layout.json'))
        fields = row_fields()
        self.assertEqual(fields[:len(man['fields'])], man['fields'])                # every v6 column keeps its place
        self.assertEqual((len(man['fields']), fields[496], fields[499], fields[500], fields[526], len(fields)),
                         (496, 'c0.flags', 'c0.affliction', 'c0.monster', 'trig:opp_turn_start', 541))
        import descriptor as d
        cur = dict(d.ENUM_OF_FIELD)
        cur.update({'parse_status': d.PARSE_STATUS, 'slots': d.SLOTS, 'keywords': d.KEYWORDS, 'orb': d.ORB_IDS,
                    'enchant': d.ENCHANT_IDS})
        for k, v in man['enums'].items():
            self.assertEqual(cur[k][:len(v)], v, k)                                   # enums only grow at the end
        self.assertEqual(d.summary_fields_v6(), ['eff:destroy_arrow'])                # frozen in v7
        self.assertEqual(d.DESCRIPTOR_VERSION, 7)
        self.assertLessEqual(len(d.CARD_FILTERS), 31)                                 # an int32 mask column
        self.assertLessEqual(len(d.CLAUSE_FLAGS), 31)

    def test_shot_gate(self):
        for iid in ('QUICK_SHOT', 'SKY_SHOT', 'HEAVY_SHOT', 'THE_SHOT', 'REPEAT_SHOT'):
            c = self.one('cards', iid, effect='damage')
            self.assertEqual((c.cond, 'in_shot' in c.flags), ('has_arrow', True), iid)
        for c in item('cards', 'HOBBLING_SHOT').clauses:
            if c.effect in ('damage', 'apply_power'):
                self.assertEqual(c.cond, 'has_arrow')
        self.assertEqual(self.one('cards', 'REPEAT_SHOT', effect='shoot').repeat, 0)
        self.assertEqual(self.one('cards', 'RAIN_SHOT', amount_kind='equal_to').scope, 'other_enemies')
        self.assertEqual(self.one('cards', 'OMNISLICE', amount_kind='equal_to').scope, 'other_enemies')
        self.assertEqual(self.one('cards', 'BOW_SMACK', effect='damage').cond, 'none')    # not a shot

    def test_dislodge_all_and_named_status(self):
        for iid in ('UPROOT', 'WREST', 'RECALL'):
            self.assertEqual(self.one('cards', iid, effect='dislodge').amount_kind, 'all', iid)
        for iid, pid, a in (('DISLIKE_YOU', 'DISLIKE_YOU_POWER', (50, 75)), ('GOD_BYRD', 'GOD_BYRD_POWER', (30, 40)),
                            ('FEEDING_FRENZY', 'FEEDING_FRENZY_POWER', (5, 7))):
            c = self.one('cards', iid, power=pid)
            self.assertEqual((c.amount, c.amount_upg), a, iid)
        self.assertEqual([c.effect for c in item('cards', 'MAD_SCIENCE').clauses], ['unknown'])   # no rider union

    def test_amount_kinds_counts_thresholds(self):
        self.assertEqual(self.one('cards', 'BRACE', effect='apply_power').amount_kind, 'x_cost')
        c = self.one('cards', 'MY_SHINIES', effect='damage')
        self.assertEqual((c.freq_n, c.freq_n_upg, c.count_of), (20, 10, 'gold'))
        self.assertEqual(self.one('cards', 'THE_TOWER', effect='damage').count_of, 'floors_traveled')
        self.assertEqual(self.one('cards', 'THE_SHOT', effect='damage').count_of, 'florescence_exhausted')
        c = self.one('cards', 'JUDGEMENT', effect='kill')
        self.assertEqual((c.cond_n, c.cond_n_upg), (30, 40))
        self.assertEqual(self.one('powers', 'HARD_TO_KILL_POWER', effect='hp_loss_mod').amount_kind, 'cap_per_stack')

    def test_flags_and_directions(self):
        self.assertIn('up_to', self.one('cards', 'PURITY', effect='exhaust').flags)
        self.assertIn('reduce_only', self.one('cards', 'ENLIGHTENMENT', effect='cost_change').flags)
        self.assertEqual(set(self.one('cards', 'SPLASH', effect='create_card').flags), {'other_characters', 'can_skip'})
        self.assertIn('upgraded', self.one('cards', 'JACKPOT', effect='create_card').obj_upg)
        self.assertEqual(set(self.one('cards', 'MYTHIC_FORM', effect='create_card').obj_upg),
                         {'random', 'tarot', 'upgraded'})
        self.assertEqual(set(self.one('powers', 'VULNERABLE_POWER', effect='damage_mod').flags),
                         {'received', 'powered_attacks'})
        self.assertEqual(set(self.one('powers', 'WEAK_POWER', effect='damage_mod').flags), {'dealt', 'powered_attacks'})
        self.assertEqual(set(self.one('powers', 'STRENGTH_POWER', effect='damage_mod').flags),
                         {'dealt', 'powered_attacks'})
        c = self.one('powers', 'VULNERABLE_POWER', effect='damage_mod')
        self.assertEqual((c.freq, c.freq_n, c.freq_n_kind), ('next_n_turns', 1, 'per_stack'))
        self.assertEqual(self.one('powers', 'SHADOW_STEP_POWER', effect='damage_mod').freq_n, 0)   # removed, not counted

    def test_afflictions_and_overrides(self):
        self.assertEqual(self.one('powers', 'CHAINS_OF_BINDING_POWER', effect='afflict').affliction, 'BOUND')
        self.assertEqual(self.one('powers', 'HEX_POWER', effect='add_keyword').obj, ['ethereal'])
        c = self.one('powers', 'CHO_BARBS_POWER', trigger='opp_turn_end')
        self.assertEqual((c.power, c.amount, c.amount_kind), ('THORNS_POWER', -1, 'per_stack'))
        c = self.one('powers', 'SANDPIT_POWER', effect='die')
        self.assertEqual((c.trigger, c.scope, c.freq_n_kind), ('turn_start', 'one_enemy', 'per_stack'))
        self.assertEqual(self.one('cards', 'ROLLING_BOULDER', trigger='turn_start', effect='apply_power').power,
                         'ROLLING_BOULDER_POWER')

    def test_v7_overrides_are_version_scoped(self):
        ov = _json(os.path.join(HERE, '..', 'overrides.json'))
        v7 = [k for k, v in ov.items() if k != '_doc' and v.get('why', '').startswith('v7')]
        self.assertTrue(v7)
        self.assertIn('card:DOWSING@v0.113.0', v7)                                  # MaxRooms 4 (v0.111.0: 5)
        self.assertNotIn('card:DOWSING', ov)

    # ---- round 2 (the independent re-check of round 1)
    def test_r2_named_status_keeps_its_condition(self):
        c = self.one('cards', 'KI_REST', power='RETAIN_HAND_POWER')
        self.assertEqual((c.cond, set(c.filters) or {c.trig_filter}), ('has_melody', {'wah', 'cho'}))
        self.assertEqual(self.one('cards', 'THE_HUNT', power='THE_HUNT_POWER').cond, 'kills')
        self.assertEqual(self.one('cards', 'NIGHTMARE', power='NIGHTMARE_POWER').cond, 'none')   # a null check only
        c = self.one('cards', 'TUNE', power='FREE_CARD_POWER')
        self.assertEqual((c.trigger, c.cond), ('turn_end', 'has_melody'))
        for kind, iid, pid, amt in (('potions', 'SHIP_IN_A_BOTTLE', 'BLOCK_NEXT_TURN_POWER', 10),
                                    ('potions', 'SHACKLING_POTION', 'SHACKLING_POTION_POWER', 7),
                                    ('relics', 'REPTILE_TRINKET', 'REPTILE_TRINKET_POWER', 3)):
            self.assertEqual(self.one(kind, iid, power=pid).amount, amt, iid)
        self.assertEqual(self.one('cards', 'PROLONG', power='BLOCK_NEXT_TURN_POWER').count_of, 'current_block')
        self.assertEqual(self.one('relics', 'HELICAL_DART', power='HELICAL_DART_POWER').trig_filter, 'shiv')
        self.none_('powers', 'REAPER_FORM_POWER', power='DOOM_POWER')        # damage x stacks: not read, not guessed

    def test_r2_replay_no_draw_copies_unpowered(self):
        for kind, iid in (('cards', 'KI_VERSE'), ('powers', 'KI_VERSE_POWER'), ('cards', 'BURST'),
                          ('relics', 'THROWING_AXE'), ('potions', 'DUPLICATOR')):
            self.assertTrue(self.one(kind, iid, effect='replay'), iid)
            self.none_(kind, iid, effect='autoplay')
        for iid in ('BATTLE_TRANCE', 'BULLET_TIME'):
            c = self.one('cards', iid, effect='draw_mod')
            self.assertEqual((c.amount, c.amount_kind, c.duration), (0, 'times', 'this_turn'))
        self.assertIn('copy_of_chosen', self.one('cards', 'NIGHTMARE', effect='create_card').flags)
        self.assertIn('unpowered', self.one('powers', 'GOD_BYRD_POWER', effect='damage').flags)
        self.assertEqual(set(self.one('powers', 'THORNS_POWER', effect='damage').flags), {'unpowered', 'powered_attacks'})
        self.assertNotIn('unpowered', self.one('cards', 'STRIKE_IRONCLAD', effect='damage').flags)
        self.assertIn('skip_turn_applied', self.one('powers', 'RITUAL_POWER', power='STRENGTH_POWER').flags)

    def test_r2_overrides(self):
        self.assertEqual(self.one('powers', 'INFESTED_POWER', effect='summon').monster, 'WRIGGLER')
        self.assertEqual(self.one('powers', 'RAMPART_POWER', effect='block').monster, 'TURRET_OPERATOR')
        self.assertEqual(self.one('powers', 'PLATING_POWER', power='PLATING_POWER').cond, 'not_first_turn')
        self.assertIn('until_applier_dies', self.one('powers', 'DAMPEN_POWER', effect='downgrade').flags)
        self.assertEqual(self.one('powers', 'MINION_POWER', trigger='passive').effect, 'secondary_enemy')
        self.assertEqual(self.one('cards', 'DOWSING', room='monster').cond, 'question_rooms_entered_at_least')


if __name__ == '__main__':
    unittest.main()
