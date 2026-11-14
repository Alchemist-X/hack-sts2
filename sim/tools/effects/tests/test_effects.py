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


def item(kind, iid):
    for it in results()[kind]:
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
        # Sneaky-style discard payoff on a Silent card: Memento Mori scales with cards discarded this turn
        it = item('cards', 'MEMENTO_MORI')
        base = find(it, effect='damage', amount_kind='flat')
        self.assertEqual((base[0].amount, base[0].amount_upg), (9, 11))      # {CalculatedDamage} shows its base
        per = find(it, effect='damage', amount_kind='per_count', count_of='cards_discarded_this_turn')
        self.assertEqual((per[0].amount, per[0].amount_upg), (4, 5))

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
        c = find(item('relics', 'KUNAI'), trigger='card_played', trig_filter='attack', freq='every_n')[0]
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
        expect = {'cards': 598, 'relics': 299, 'potions': 66, 'powers': 245}   # sim/ENV_SPEC.md vocab sizes (v0.111.0)
        for kind, n in expect.items():
            t = _json(os.path.join(out, f'{kind}.json'))
            self.assertEqual(len(t['vocab']), n)
            self.assertEqual(t['vocab'][:2], ['', '?'])
            self.assertEqual(t['vocab'][2:], sorted(t['vocab'][2:]))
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


if __name__ == '__main__':
    unittest.main()
