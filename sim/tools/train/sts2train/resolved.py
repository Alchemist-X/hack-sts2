"""Inputs v4: frozen, public-state adapters. No simulator calls, RNG or per-batch Python loops.

Raw amounts are command counts, not an event ledger. Completeness is family-local. See
`docs/model-inputs-v4-2026-11-16.md` for the measured subset and masked families.
"""
from __future__ import annotations

import hashlib

import torch
from torch import nn

MELODY = ('gain_wah', 'gain_cho', 'gain_ki', 'post_wah', 'post_cho', 'post_ki', 'completes')
SELF = ('block', 'draw_requested', 'draw_realized', 'energy', 'heal', 'hp_loss', 'strength', 'dexterity',
        'aim', 'vigor', 'thorns', 'artifact', 'generated_cards', 'autoplay_requested', 'fired_effects', 'unknown_effects')
SCOPE = ('aoe_raw_per_enemy', 'random_damage_budget', 'random_hit_requests')
QUALITY = ('complete_melody', 'complete_arrow', 'complete_damage', 'complete_block', 'complete_draw',
           'complete_energy', 'complete_stacks', 'complete_resolution')
ENEMY_EXTRA = ('extra_damage_command','block_absorbed','hp_loss','weak','vulnerable','frail','poison','doom',
               'enemy_strength_delta','enemy_block_delta')
ARROW = ('real_shots', 'impales', 'dislodges', 'retrieved', 'destroyed', 'arrows_after', 'hit_counter_after')
DISTANCE = ('current', 'threshold', 'remaining', 'current_known', 'threshold_known', 'remaining_known',
            'fired_this_turn', 'fired_known', 'relevant', 'resets_at_own_turn_start')
BOUNDARY = ('block', 'draw_requested', 'draw_realized', 'energy', 'heal', 'hp_loss', 'strength', 'dexterity',
            'aim', 'stretch', 'thorns', 'artifact', 'aoe_raw', 'random_budget', 'generated_cards',
            'upgraded_generated', 'free_cards', 'fired_effects', 'unknown_effects', 'complete')
OFFER = ('count_now', 'count_if_taken', 'damage_now_deck', 'damage_if_taken', 'upgraded_damage',
         'upgrade_delta', 'context_current', 'context_acquired', 'context_upgrade', 'complete')
N_HAND = len(MELODY) + len(SELF) + len(SCOPE) + len(QUALITY)
N_PAIR = N_HAND + len(ARROW) + 5
N_OFFER = len(OFFER)
N_ROW = len(DISTANCE) + 2 * len(BOUNDARY)
N_GLOBAL = 2 * len(BOUNDARY)

# Audited bodies have no choice, self damage, random targets or nested card plays.
SIMPLE = ('STRIKE_FOOL', 'DEFEND_FOOL', 'WAH_TOUCH', 'WAH_HAMMER', 'WAH_SWEEP', 'WAH_BLAST', 'WAH_CHO',
          'WAH_KI', 'CHO_READY', 'CHO_BARBS', 'CHO_LIMBS', 'CHO_FIRM', 'FOOLISH_SHOT', 'QUICK_SHOT',
          'HEAVY_SHOT', 'MELODIC_SHOT', 'RAPID_SHOT', 'DIVINE_SHOT', 'SKY_SHOT', 'RHYTHM_STRIKE')
SHOTS = ('FOOLISH_SHOT', 'QUICK_SHOT', 'HEAVY_SHOT', 'MELODIC_SHOT', 'RAPID_SHOT', 'DIVINE_SHOT', 'SKY_SHOT')
OPAQUE = ('SIMPLETON_POWER', 'ECHO_FORM_POWER', 'DUPLICATION_POWER', 'KI_VERSE_POWER', 'MAYHEM_POWER',
          'DOUBLE_DAMAGE_POWER', 'PANACHE_POWER', 'JUGGERNAUT_POWER', 'AFTERIMAGE_POWER', 'RAGE_POWER',
          'ENVENOM_POWER', 'STRANGLE_POWER', 'THOUSAND_CUTS_POWER', 'EXPLOSIVE_ARROWS_POWER')
ENEMY_SAFE = ('STRENGTH_POWER', 'WEAK_POWER', 'VULNERABLE_POWER', 'IMPALED_POWER', 'MINION_POWER')
LISTENERS = ('VIOLENT_CHORD_POWER', 'SONG_PATH_POWER', 'MOTIF_POWER', 'LULLABY_POWER', 'LOST_LUTE_POWER')
THRESHOLDS = {'SHURIKEN': 3, 'KUNAI': 3, 'ORNAMENTAL_FAN': 3, 'LETTER_OPENER': 3, 'KUSARIGAMA': 3,
              'NUNCHAKU': 10, 'TUNING_FORK': 10, 'PEN_NIB': 10, 'HAPPY_FLOWER': 3}
# Filled incrementally only after an oracle gate. A plan is frozen in each checkpoint.
SUPPORT = {'melody': True, 'violent': True, 'song': True, 'motif': True, 'lullaby': True,
           'lost_lute': False, 'offer': True, 'distance': True, 'ready': True, 'boundary': True,
           'arrow': True, 'twine': False, 'explosive': False,
           'motif_realized': True, 'boundary_roots': True, 'boundary_archery': True,
           'boundary_energy': True, 'boundary_draw': True, 'boundary_plating': True,
           'boundary_orichalcum': True, 'boundary_storyteller': True}


def compile_plan(spec, model=None):
    """Compile once; freeze the id binding and exact source/table hashes with the checkpoint.

    Existing descriptor models supply their OWN rows. Never refresh an old effect table implicitly.
    """
    from .effects import load_tables, table_hash, vocab_hash
    tables = load_tables()
    rec = spec.effects if model is None else (model.effects_record() if model.inputs_effects else None)
    if rec and rec['descriptor_version'] != 7:
        raise ValueError('inputs v4 require descriptor v7; refresh explicitly before transplant-v4')
    hashes = {}
    compact = {}
    for kind in ('cards', 'powers', 'relics'):
        n = spec.vocab[kind]
        if rec and rec['kinds'][kind]['vocab_hash'] != vocab_hash(tables.vocab[kind][:n]):
            raise ValueError(f'v4 {kind} vocabulary mismatch')
        if model is not None and model.inputs_effects:
            rows = getattr(model, 'eff_rows_' + kind).detach().cpu().numpy()
            text = getattr(model, 'eff_text_' + kind).detach().cpu().numpy()
        else:
            rows, text = tables.rows[kind][:n], tables.text[kind][:n]
        hashes[kind] = table_hash(rows, text)
        fields = (rec or tables.layout)['fields']
        selected = {'cards': ('WAH_SYMPHONY',), 'powers': LISTENERS, 'relics': tuple(THRESHOLDS)}[kind]
        compact[kind] = {name: {f: int(rows[tables.vocab[kind].index(name), fields.index(f)])
                            for f in ('c0.amount', 'c0.freq_n', 'c1.amount', 'c1.amount_upg')}
                         for name in selected if name in tables.vocab[kind][:spec.vocab[kind]]}
        if rec and hashes[kind] != rec['kinds'][kind]['hash']:
            raise ValueError(f'v4 {kind} descriptor hash mismatch')
    names = {k: tables.vocab[k][:spec.vocab[k]] for k in ('cards', 'powers', 'relics')}
    src = hashlib.sha256(__import__('pathlib').Path(__file__).read_bytes()).hexdigest()
    return {'version': 1, 'semantic_revision': '2026-11-16-stage3-r3',
            'support_revisions': {name: 'stage3-r1' for name in ('melody', 'violent', 'offer', 'motif', 'motif_realized',
                'boundary_roots', 'boundary_archery', 'boundary_energy', 'boundary_draw',
                'boundary_plating', 'boundary_orichalcum', 'boundary_storyteller', 'boundary')} |
                {name: 'stage3-r2' for name in ('motif', 'motif_realized', 'boundary_draw')} |
                {name: 'stage3-r3' for name in ('melody', 'violent')}, 'unknown_reasons': ['unsupported_body','opaque_chain','enemy_modifier','terminal_uncertainty','missing_counter','hidden_payload','not_measured'], 'support': dict(SUPPORT), 'names': names, 'table_hashes': hashes,  'masked_reasons': {
                'lost_lute': 'requested callback is not separately observable from nested descendants',
                'pen_nib': '26 counter mismatches in 3333 development transitions',
                'ready_other': 'individual effect oracle incomplete',
                'boundary_other': 'Ritual, Tune, Mythic Form, BlockNextTurn, Ennui and Toric Toughness ungated',
                'boundary_realized': 'individual source realization cannot be separated from shared draw capacity',
                'serpent_form': 'additional random damage can terminate a play. Masked in revision r3',
                'twine': 'independent block attribution oracle absent',
                'explosive': 'independent impale AoE oracle absent'},
            'oracle': {'development': {'ab08': {'games': 512,
                                      'decisions': 184630,
                                      'legal_plays': 462093,
                                      'agreement': {'melody': [152611, 152611],
                                                    'direct_comparator': [152611, 152611],
                                                    'violent_active_fresh': [1621, 1621],
                                                    'offer_preview': [164, 164],
                                                    'offer_deck_reward': [1817, 1817],
                                                    'offer_deck_shop': [553, 553],
                                                    'offer_deck_smith': [3520, 3520],
                                                    'offer_taken_count': [4, 4],
                                                    'offer_taken_damage': [4, 4],
                                                    'boundary_roots': [82847, 82847],
                                                    'boundary_archery': [82431, 82431],
                                                    'boundary_energy': [17461, 17461],
                                                    'boundary_ENERGY_NEXT_TURN_POWER': [722, 722],
                                                    'boundary_RADIANCE_POWER': [61, 61],
                                                    'boundary_draw': [11262, 11262],
                                                    'boundary_HIDDEN_ROOTS_POWER': [5398, 5398],
                                                    'boundary_ARCHERY_POWER': [201, 201],
                                                    'boundary_DRAW_CARDS_NEXT_TURN_POWER': [246, 246],
                                                    'boundary_CLARITY_POWER': [29, 29],
                                                    'boundary_MIND_ROT_POWER': [117, 117],
                                                    'boundary_plating': [184, 184],
                                                    'boundary_orichalcum': [45, 45],
                                                    'boundary_storyteller': [677, 677],
                                                    'motif_requested': [721, 721],
                                                    'motif_realized': [722, 722]},
                                      'nonzero': {'melody': 24753,
                                                  'direct_comparator': 0,
                                                  'violent_active_fresh': 1621,
                                                  'offer_preview': 164,
                                                  'offer_deck_reward': 0,
                                                  'offer_deck_shop': 0,
                                                  'offer_deck_smith': 0,
                                                  'offer_taken_count': 4,
                                                  'offer_taken_damage': 4,
                                                  'boundary_roots': 5398,
                                                  'boundary_archery': 878,
                                                  'boundary_energy': 783,
                                                  'boundary_ENERGY_NEXT_TURN_POWER': 722,
                                                  'boundary_RADIANCE_POWER': 61,
                                                  'boundary_draw': 388,
                                                  'boundary_HIDDEN_ROOTS_POWER': 5398,
                                                  'boundary_ARCHERY_POWER': 201,
                                                  'boundary_DRAW_CARDS_NEXT_TURN_POWER': 246,
                                                  'boundary_CLARITY_POWER': 29,
                                                  'boundary_MIND_ROT_POWER': 117,
                                                  'boundary_plating': 184,
                                                  'boundary_orichalcum': 45,
                                                  'boundary_storyteller': 677,
                                                  'motif_requested': 162,
                                                  'motif_realized': 163},
                                      'report_sha256': '69f97dc2c14cfa13d3655522a3e31b5fa88ab225256cbecf597f4baa2e969745'},
                             'ab09': {'games': 512,
                                      'decisions': 186080,
                                      'legal_plays': 465078,
                                      'agreement': {'melody': [153726, 153726],
                                                    'direct_comparator': [153720, 153720],
                                                    'violent_active_fresh': [2063, 2063],
                                                    'offer_preview': [172, 172],
                                                    'offer_deck_reward': [1383, 1383],
                                                    'offer_deck_shop': [568, 568],
                                                    'offer_deck_smith': [3501, 3501],
                                                    'offer_taken_count': [4, 4],
                                                    'offer_taken_damage': [4, 4],
                                                    'boundary_roots': [84020, 84020],
                                                    'boundary_archery': [83382, 83382],
                                                    'boundary_energy': [17088, 17088],
                                                    'boundary_ENERGY_NEXT_TURN_POWER': [642, 642],
                                                    'boundary_RADIANCE_POWER': [60, 60],
                                                    'boundary_draw': [12491, 12491],
                                                    'boundary_HIDDEN_ROOTS_POWER': [8326, 8326],
                                                    'boundary_ARCHERY_POWER': [2328, 2328],
                                                    'boundary_DRAW_CARDS_NEXT_TURN_POWER': [248, 248],
                                                    'boundary_CLARITY_POWER': [18, 18],
                                                    'boundary_MIND_ROT_POWER': [100, 100],
                                                    'boundary_plating': [167, 167],
                                                    'boundary_orichalcum': [48, 48],
                                                    'boundary_storyteller': [917, 917],
                                                    'motif_requested': [4620, 4620],
                                                    'motif_realized': [4624, 4624]},
                                      'nonzero': {'melody': 25849,
                                                  'direct_comparator': 0,
                                                  'violent_active_fresh': 2063,
                                                  'offer_preview': 172,
                                                  'offer_deck_reward': 0,
                                                  'offer_deck_shop': 0,
                                                  'offer_deck_smith': 0,
                                                  'offer_taken_count': 4,
                                                  'offer_taken_damage': 4,
                                                  'boundary_roots': 8326,
                                                  'boundary_archery': 3245,
                                                  'boundary_energy': 699,
                                                  'boundary_ENERGY_NEXT_TURN_POWER': 642,
                                                  'boundary_RADIANCE_POWER': 60,
                                                  'boundary_draw': 366,
                                                  'boundary_HIDDEN_ROOTS_POWER': 8326,
                                                  'boundary_ARCHERY_POWER': 2328,
                                                  'boundary_DRAW_CARDS_NEXT_TURN_POWER': 248,
                                                  'boundary_CLARITY_POWER': 18,
                                                  'boundary_MIND_ROT_POWER': 100,
                                                  'boundary_plating': 167,
                                                  'boundary_orichalcum': 48,
                                                  'boundary_storyteller': 917,
                                                  'motif_requested': 840,
                                                  'motif_realized': 844},
                                      'report_sha256': '4e4b7676c2ec61140c5fb86e2889dde6871ebb6e23f84cdd8daf83c7ea08c266'},
                             'H4': {'games': 512,
                                    'decisions': 160751,
                                    'legal_plays': 408757,
                                    'agreement': {'melody': [138678, 138678],
                                                  'direct_comparator': [138678, 138678],
                                                  'violent_active_fresh': [986, 986],
                                                  'offer_preview': [110, 110],
                                                  'offer_deck_reward': [1492, 1492],
                                                  'offer_deck_shop': [482, 482],
                                                  'offer_deck_smith': [3041, 3041],
                                                  'offer_taken_count': [4, 4],
                                                  'offer_taken_damage': [4, 4],
                                                  'boundary_roots': [77210, 77210],
                                                  'boundary_archery': [76951, 76951],
                                                  'boundary_energy': [15432, 15432],
                                                  'boundary_ENERGY_NEXT_TURN_POWER': [1066, 1066],
                                                  'boundary_RADIANCE_POWER': [10, 10],
                                                  'boundary_draw': [13373, 13373],
                                                  'boundary_HIDDEN_ROOTS_POWER': [6554, 6554],
                                                  'boundary_ARCHERY_POWER': [642, 642],
                                                  'boundary_DRAW_CARDS_NEXT_TURN_POWER': [263, 263],
                                                  'boundary_CLARITY_POWER': [10, 10],
                                                  'boundary_MIND_ROT_POWER': [189, 189],
                                                  'boundary_plating': [137, 137],
                                                  'boundary_orichalcum': [47, 47],
                                                  'boundary_storyteller': [209, 209],
                                                  'motif_requested': [9708, 9708],
                                                  'motif_realized': [9727, 9727]},
                                    'nonzero': {'melody': 20052,
                                                'direct_comparator': 0,
                                                'violent_active_fresh': 986,
                                                'offer_preview': 110,
                                                'offer_deck_reward': 0,
                                                'offer_deck_shop': 0,
                                                'offer_deck_smith': 0,
                                                'offer_taken_count': 4,
                                                'offer_taken_damage': 4,
                                                'boundary_roots': 6554,
                                                'boundary_archery': 851,
                                                'boundary_energy': 1076,
                                                'boundary_ENERGY_NEXT_TURN_POWER': 1066,
                                                'boundary_RADIANCE_POWER': 10,
                                                'boundary_draw': 462,
                                                'boundary_HIDDEN_ROOTS_POWER': 6554,
                                                'boundary_ARCHERY_POWER': 642,
                                                'boundary_DRAW_CARDS_NEXT_TURN_POWER': 263,
                                                'boundary_CLARITY_POWER': 10,
                                                'boundary_MIND_ROT_POWER': 189,
                                                'boundary_plating': 137,
                                                'boundary_orichalcum': 47,
                                                'boundary_storyteller': 209,
                                                'motif_requested': 1724,
                                                'motif_realized': 1743},
                                    'report_sha256': '430be7111e3aeaacb1d9ff681d91e465f12448f203d12106b86ed2056ed77d0f'}},
             'holdout': {'H2_r1': {'games': 512,
                                   'decisions': 175483,
                                   'legal_plays': 431607,
                                   'agreement': {'melody': [154114, 154114],
                                                 'direct_comparator': [154114, 154114],
                                                 'violent_active_fresh': [1082, 1082],
                                                 'offer_preview': [157, 157],
                                                 'offer_deck_reward': [1678, 1678],
                                                 'offer_deck_shop': [553, 553],
                                                 'offer_deck_smith': [3389, 3389],
                                                 'offer_taken_count': [4, 4],
                                                 'offer_taken_damage': [4, 4],
                                                 'boundary_roots': [83356, 83356],
                                                 'boundary_archery': [82713, 82713],
                                                 'boundary_energy': [17845, 17845],
                                                 'boundary_ENERGY_NEXT_TURN_POWER': [1111, 1111],
                                                 'boundary_RADIANCE_POWER': [53, 53],
                                                 'boundary_draw': [13008, 13012],
                                                 'boundary_HIDDEN_ROOTS_POWER': [5183, 5183],
                                                 'boundary_ARCHERY_POWER': [347, 347],
                                                 'boundary_DRAW_CARDS_NEXT_TURN_POWER': [345, 345],
                                                 'boundary_CLARITY_POWER': [26, 26],
                                                 'boundary_MIND_ROT_POWER': [97, 97],
                                                 'boundary_plating': [246, 246],
                                                 'boundary_orichalcum': [57, 57],
                                                 'boundary_storyteller': [771, 771],
                                                 'motif_requested': [1054, 1058],
                                                 'motif_realized': [1067, 1071]},
                                   'nonzero': {'melody': 23832,
                                               'direct_comparator': 0,
                                               'violent_active_fresh': 1082,
                                               'offer_preview': 157,
                                               'offer_deck_reward': 0,
                                               'offer_deck_shop': 0,
                                               'offer_deck_smith': 0,
                                               'offer_taken_count': 4,
                                               'offer_taken_damage': 4,
                                               'boundary_roots': 5183,
                                               'boundary_archery': 1118,
                                               'boundary_energy': 1160,
                                               'boundary_ENERGY_NEXT_TURN_POWER': 1111,
                                               'boundary_RADIANCE_POWER': 53,
                                               'boundary_draw': 467,
                                               'boundary_HIDDEN_ROOTS_POWER': 5183,
                                               'boundary_ARCHERY_POWER': 347,
                                               'boundary_DRAW_CARDS_NEXT_TURN_POWER': 345,
                                               'boundary_CLARITY_POWER': 26,
                                               'boundary_MIND_ROT_POWER': 97,
                                               'boundary_plating': 246,
                                               'boundary_orichalcum': 57,
                                               'boundary_storyteller': 771,
                                               'motif_requested': 240,
                                               'motif_realized': 244},
                                   'report_sha256': 'acbeff564cee888de5f7c050a46b5a5ba093626ff46b148f35518d123511e3b0'},
                         'H3_r2': {'games': 512,
                                   'decisions': 178249,
                                   'legal_plays': 438150,
                                   'agreement': {'melody': [147362, 147363],
                                                 'direct_comparator': [147349, 147363],
                                                 'violent_active_fresh': [1042, 1042],
                                                 'offer_preview': [136, 136],
                                                 'offer_deck_reward': [1356, 1356],
                                                 'offer_deck_shop': [431, 431],
                                                 'offer_deck_smith': [3404, 3404],
                                                 'offer_taken_count': [3, 3],
                                                 'offer_taken_damage': [3, 3],
                                                 'boundary_roots': [83573, 83573],
                                                 'boundary_archery': [82979, 82979],
                                                 'boundary_energy': [17526, 17537],
                                                 'boundary_ENERGY_NEXT_TURN_POWER': [965, 965],
                                                 'boundary_RADIANCE_POWER': [53, 53],
                                                 'boundary_draw': [11340, 11340],
                                                 'boundary_HIDDEN_ROOTS_POWER': [6579, 6579],
                                                 'boundary_ARCHERY_POWER': [504, 504],
                                                 'boundary_DRAW_CARDS_NEXT_TURN_POWER': [287, 287],
                                                 'boundary_CLARITY_POWER': [22, 22],
                                                 'boundary_MIND_ROT_POWER': [116, 116],
                                                 'boundary_plating': [183, 183],
                                                 'boundary_orichalcum': [42, 42],
                                                 'boundary_storyteller': [708, 708],
                                                 'motif_requested': [1262, 1262],
                                                 'motif_realized': [1262, 1262]},
                                   'nonzero': {'melody': 23747,
                                               'direct_comparator': 0,
                                               'violent_active_fresh': 1042,
                                               'offer_preview': 136,
                                               'offer_deck_reward': 0,
                                               'offer_deck_shop': 0,
                                               'offer_deck_smith': 0,
                                               'offer_taken_count': 3,
                                               'offer_taken_damage': 3,
                                               'boundary_roots': 6579,
                                               'boundary_archery': 1212,
                                               'boundary_energy': 1018,
                                               'boundary_ENERGY_NEXT_TURN_POWER': 965,
                                               'boundary_RADIANCE_POWER': 53,
                                               'boundary_draw': 423,
                                               'boundary_HIDDEN_ROOTS_POWER': 6579,
                                               'boundary_ARCHERY_POWER': 504,
                                               'boundary_DRAW_CARDS_NEXT_TURN_POWER': 287,
                                               'boundary_CLARITY_POWER': 22,
                                               'boundary_MIND_ROT_POWER': 116,
                                               'boundary_plating': 183,
                                               'boundary_orichalcum': 42,
                                               'boundary_storyteller': 708,
                                               'motif_requested': 252,
                                               'motif_realized': 252},
                                   'report_sha256': 'cb5134da53c4b9b5dc90948c489a829615a602bf553e77f94d5b02e2b55eaf6d'}},
             'report_set': {'melody': 'H2',
                            'violent': 'H2',
                            'offer': 'H2',
                            'motif': 'H3',
                            'motif_realized': 'H3',
                            'boundary_roots': 'H2',
                            'boundary_archery': 'H2',
                            'boundary_energy': 'H2',
                            'boundary_draw': 'H3',
                            'boundary_plating': 'H2',
                            'boundary_orichalcum': 'H2',
                            'boundary_storyteller': 'H2'},
             'source_ledger': False,
             'serpent_mask_audit': {'H2_candidates': 0,
                                    'H3_candidates': 14,
                                    'H3_active_vc': 0,
                                    'H3_active_motif': 0,
                                    'H3_generic_agreement': 'original pre-mask diagnostics retained'}},
            'stage2_oracle': {
                'development': {'games':512,'decisions':184630,'legal_plays':462093,
                    'melody':[152611,152611], 'block':[145379,145379], 'arrow':[92101,92101],
                    'nunchaku':[3430,3430], 'tuning_fork':[3729,3729]},
                'holdout': {'games':512,'decisions':186080,'legal_plays':465078,
                    'melody':[153726,153726], 'block':[146629,146629], 'arrow':[90228,90228],
                    'nunchaku':[3013,3013], 'tuning_fork':[3505,3505]},
                'source_ledger':False},
            'adapter_sha256': src, 'rules': compact, 'thresholds': dict(THRESHOLDS), 'columns': {k: list(v) for k, v in
                dict(melody=MELODY, self=SELF, scope=SCOPE, quality=QUALITY, arrow=ARROW,
                     distance=DISTANCE, boundary=BOUNDARY, offer=OFFER).items()}}


def _log(x):
    return x.sign() * torch.log1p(x.abs())


def normalize(raw, names):
    """Amounts use symlog; booleans and validity bits stay literal 0/1."""
    keep = [i for i,n in enumerate(names) if n.startswith(('gain_', 'post_', 'complete', 'context_'))
            or n.endswith('_known') or n in ('completes','relevant','resets_at_own_turn_start','fired_known')]
    out = _log(raw)
    if keep:
        out[..., keep] = raw[..., keep]
    return out


def _gather(rows, index):
    return rows.gather(1, index.long().clamp(0, rows.shape[1] - 1).unsqueeze(-1).expand(-1, -1, rows.shape[-1]))


class Resolved(nn.Module):
    def __init__(self, spec):
        super().__init__()
        self.spec = spec
        plan = spec.resolved_v4
        expected = {k: list(v) for k, v in dict(melody=MELODY, self=SELF, scope=SCOPE, quality=QUALITY,
                   arrow=ARROW, distance=DISTANCE, boundary=BOUNDARY, offer=OFFER).items()}
        if plan.get('version') != 1 or plan.get('columns') != expected:
            raise ValueError('unknown resolved v4 schema')
        self.support = dict(plan['support'])
        self.revisions = plan.get('support_revisions', {})
        self.rules = plan['rules']
        self.names = plan['names']
        self.ids = {k: {n: i for i, n in enumerate(v)} for k, v in self.names.items()}
        for kind, required in (('cards',SIMPLE+('WAH_SYMPHONY',)),('powers',LISTENERS),('relics',tuple(THRESHOLDS))):
            missing=set(required)-set(self.ids[kind])
            if missing:
                raise ValueError(f'v4 missing required {kind}: {sorted(missing)}')
        ctags = spec.enum_names['CardTag']
        tags = torch.tensor(spec.card_tags, dtype=torch.int64)[:, spec.cols['card_tags']['tag_mask']]
        self.register_buffer('tags', torch.stack([((tags >> ctags.index(t)) & 1) for t in ('Wah', 'Cho', 'Ki')], -1))
        for label, names, kind in [('simple', SIMPLE, 'cards'), ('shots', SHOTS, 'cards'),
                                   ('opaque', OPAQUE, 'powers'), ('enemy_safe', ENEMY_SAFE, 'powers'),
                ('terminal_relic', ('LETTER_OPENER','KUSARIGAMA','CHARONS_ASHES','NECRONOMICON','UNCEASING_TOP',
                                    'PRISMATIC_GEM','TWINE','THE_BOOT','FORGOTTEN_SOUL'), 'relics'),
                ('block_relic', ('DAUGHTER_OF_THE_WIND','INTIMIDATING_HELMET','ORNAMENTAL_FAN','TUNING_FORK','TWINE'), 'relics')]:
            table = torch.zeros(spec.vocab[kind], dtype=torch.bool)
            for n in names:
                if n in self.ids[kind]:
                    table[self.ids[kind][n]] = True
            self.register_buffer(label, table)
        self.act = {n: i for i, n in enumerate(spec.enum_names['RunActionKind'])}
        self.target = {n: i for i, n in enumerate(spec.enum_names['TargetType'])}

    def amount(self, x, name):
        p, c = x['powers_player'], self.spec.cols['powers_player']
        return (p[..., c['amount']] * (p[..., c['power_id']] == self.ids['powers'].get(name, -1))).sum(1).float()

    def owns(self, x, name):
        r, c = x['relics'], self.spec.cols['relics']
        return ((r[..., c['relic_id']] == self.ids['relics'].get(name, -1)) & (r[..., c['used_up']] == 0)).any(1)

    def melody_features(self, x):
        c = self.spec.cols
        h, a, g = x['hand'], x['arrows'], x['global_i']
        ids = h[..., c['hand']['card_id']].long()
        tag = self.tags[ids].bool()
        old = a[:, [c['arrows']['melody_' + k] for k in ('wah', 'cho', 'ki')]].bool()
        post = old[:, None] | tag
        fresh = tag & ~old[:, None]
        complete = post.all(-1) & ~old.all(-1)[:, None]
        active = (g[:, c['global_i']['is_combat']] == 1) & (g[:, c['global_i']['phase']] == self.spec.enum_names['RunPhase'].index('Combat'))
        pids = x['powers_player'][..., c['powers_player']['power_id']].long()
        epids = x['enemy_powers'][..., c['enemy_powers']['power_id']].long()
        e = x['enemies']; live = e[..., c['enemies']['present']] != 0
        # No post-action filtering: every guard depends only on the public pre-decision observation.
        safe = active[:, None] & self.simple[ids] & (ids != 0)
        safe &= (h[..., c['hand']['enchant_id']] == 0) & (h[..., c['hand']['affliction_id']] == 0)
        safe &= ~self.opaque[pids].any(1)[:, None]
        safe &= ~(epids.ne(0) & ~self.enemy_safe[epids]).any((1, 2))[:, None]
        safe &= (g[:, c['global_i']['relic_n']] <= x['relics'].shape[1])[:, None]
        safe &= ~(pids.ne(0).all(1))[:, None]
        # Relics with damage/nested play can terminate the combat before CardPlayFinished.
        rid=x['relics'][...,c['relics']['relic_id']].long()
        bad_relic=self.terminal_relic[rid].any(1)
        safe &= ~bad_relic[:, None]
        vc = self.amount(x, 'VIOLENT_CHORD_POWER')[:, None] * fresh[..., 0]
        hits = x['hand_calc'][..., c['hand_calc']['hits_preview']].float().clamp_min(1)
        # Wah Blast uses its own conditional hit loop; preview hits is incomplete for it.
        blast = ids == self.ids['cards'].get('WAH_BLAST', -1)
        blast_hits = torch.where(old[:, 1:].any(-1, keepdim=True), 2., 1.)
        if self.revisions.get('melody') in ('stage3-r1', 'stage3-r3'):
            blast_hits += self.owns(x, 'THUMBSCREW')[:, None] * blast_hits.gt(1)
        hits = torch.where(blast, blast_hits, hits)
        shot = self.shots[ids] & (a[:, c['arrows']['retrieved']] > 0)[:, None]
        hits = torch.where(self.shots[ids] & ~shot, 0., hits)
        damage = x['hand_dmg'][..., :e.shape[1]].float().clamp_min(0) * hits[..., None]
        hpblock = (e[..., c['enemies']['hp']] + e[..., c['enemies']['block']]).float()
        safe &= ((damage + vc[..., None] < hpblock[:, None]) | ~live[:, None]).all(-1)
        safe &= live.any(1)[:, None] & (g[:, c['global_i']['hp']] > 0)[:, None]
        if self.revisions.get('melody') == 'stage3-r3':
            safe &= self.amount(x, 'SERPENT_FORM_POWER').eq(0)[:, None]
        # Lost Lute can change the finished history; its request remains a separately masked adapter.
        request_safe=safe.clone()
        safe &= (self.amount(x, 'LOST_LUTE_POWER') == 0)[:, None]
        safe &= self.support['melody']
        m = torch.cat([fresh, post, complete[..., None]], -1).float() * safe[..., None]
        extra = h.new_zeros((*ids.shape, len(SELF)), dtype=torch.float32)
        scope = h.new_zeros((*ids.shape, len(SCOPE)), dtype=torch.float32)
        q = h.new_zeros((*ids.shape, len(QUALITY)), dtype=torch.float32)
        q[..., 0] = safe
        if self.support['violent']:
            scope[..., 0] = vc * safe * self.damage_guard(x, hits)
        if self.support['song']:
            extra[..., 0] = self.amount(x, 'SONG_PATH_POWER')[:, None] * fresh[..., 1] * safe
        # Family switches are frozen by the measured support manifest.
        if self.support['lullaby']:
            extra[..., 0] += self.amount(x, 'LULLABY_POWER')[:, None] * complete * safe
        if self.support['motif']:
            extra[..., 1] = self.amount(x, 'MOTIF_POWER')[:, None] * fresh.sum(-1) * safe * self.draw_guard(x)[:, None]
            supply=g[:,c['global_i']['draw_n']]+g[:,c['global_i']['discard_n']]
            capacity=(11-g[:,c['global_i']['hand_n']]).clamp_min(0)
            extra[...,2]=torch.minimum(extra[...,1],torch.minimum(supply,capacity)[:,None])
            extra[...,2]*=self.amount(x,'NO_DRAW_POWER').eq(0)[:,None] & ~self.owns(x,'FIDDLE')[:,None]
            extra[...,2]*=self.support.get('motif_realized', False)

        if self.support['lost_lute']:
            extra[..., 13] = self.amount(x, 'LOST_LUTE_POWER')[:, None] * fresh.sum(-1) * request_safe
        block_safe = safe & ~self.block_relic[rid].any(1)[:,None]
        song_proc = fresh[...,1] & self.amount(x,'SONG_PATH_POWER').ne(0)[:,None] & self.support['song']
        lullaby_proc = complete & self.amount(x,'LULLABY_POWER').ne(0)[:,None] & self.support['lullaby']
        extra[...,14] = (((scope[...,0] != 0) & self.support['violent']).float()
                         + (song_proc.float() + lullaby_proc.float()) * block_safe
                         + (extra[...,1] != 0).float())
        # Full resolution is deliberately never claimed in this narrow package.
        unknown=(~safe & ids.ne(0) & active[:, None]).float()
        for family,power in (('violent','VIOLENT_CHORD_POWER'),('motif','MOTIF_POWER'),('lullaby','LULLABY_POWER'),('lost_lute','LOST_LUTE_POWER')):
            if not self.support[family]:
                unknown += self.amount(x,power).gt(0)[:,None] * fresh.any(-1)
        if self.support['violent']:
            unknown += vc.ne(0) * safe * ~self.damage_guard(x, hits)
        if self.support['motif']:
            unknown += self.amount(x, 'MOTIF_POWER').gt(0)[:, None] * fresh.any(-1) * safe * ~self.draw_guard(x)[:, None]
        extra[..., 15] = unknown * active[:,None] * ids.ne(0)
        block_safe = safe & ~self.block_relic[rid].any(1)[:,None]
        q[..., 3] = block_safe & ((self.amount(x, 'LULLABY_POWER') == 0) | self.support['lullaby'])[:, None]
        # Per-target HP attribution is not implemented: raw damage budget has no HP-complete claim.
        q[..., 2] = 0
        if not self.support['song']:
            q[..., 3] *= self.amount(x, 'SONG_PATH_POWER').eq(0)[:, None]
        extra[..., 0] *= block_safe
        return m, extra, scope, q, safe, hits

    def has_any(self, x, names, kind='powers'):
        """Membership in a small source-audited set, vectorized over observations."""
        buffer, field = ('powers_player', 'power_id') if kind == 'powers' else ('relics', 'relic_id')
        ids = x[buffer][..., self.spec.cols[buffer][field]]
        selected = ids.new_tensor([self.ids[kind].get(name, -1) for name in names])
        return (ids[..., None] == selected).any((1, 2))

    def damage_guard(self, x, hits):
        """The last Impaled arrow can disappear between hits and change Serrated damage."""
        c = self.spec.cols['enemy_arrows']
        arrows = x['enemy_arrows'][..., c['impaled_arrows']]
        counter = x['enemy_arrows'][..., c['hit_counter']]
        last_hit = counter + 3 * (arrows - 1)
        changes = ((arrows > 0)[:, None] & (last_hit[:, None] < hits[..., None])).any(-1)
        return ~(self.amount(x, 'SERRATED_ARROWS_POWER').ne(0)[:, None] & changes)

    def draw_guard(self, x, during_play=True):
        """No secondary draw, autoplay, creation or draw-triggered damage in this subset."""
        powers = ('SIMPLETON_POWER', 'MAYHEM_POWER', 'HELLRAISER_POWER', 'PAGESTORM_POWER',
                  'GENESIS_POWER', 'ITERATION_POWER', 'CORROSIVE_WAVE_POWER', 'SPEEDSTER_POWER',
                  'STRATAGEM_POWER', 'LOST_LUTE_POWER', 'MYTHIC_FORM_POWER', 'DARK_EMBRACE_POWER', 'TOOLS_OF_THE_TRADE_POWER', 'HELLO_WORLD_POWER', 'FASTEN_POWER',
                  'INFINITE_BLADES_POWER', 'CREATIVE_AI_POWER', 'NIGHTMARE_POWER', 'CALL_OF_THE_VOID_POWER',
                  'AUTOMATION_POWER', 'MACHINE_LEARNING_POWER', 'TYRANNY_POWER', 'DEMESNE_POWER')
        relics = ('BOUND_PHYLACTERY', 'BIG_MUSHROOM', 'PAELS_BLOOD', 'RING_OF_THE_DRAKE',
                  'UNCEASING_TOP', 'PRISMATIC_GEM')
        known = ~self.has_any(x, powers) & ~self.has_any(x, relics, 'relics')
        if during_play and self.revisions.get('motif') == 'stage3-r2':
            known &= ~self.owns(x, 'IRON_CLUB')
        return known

    def boundary_predictions(self, x):
        """Conditional first-next-turn observables and separate public pre-action guards.

        Rows project ending the turn immediately. Reaching the next normal decision is
        checked separately by the oracle. No future observation is used in these guards.
        """
        c = self.spec.cols
        g = x['global_i']
        active = g[:, c['global_i']['is_combat']].eq(1) & g[:, c['global_i']['phase']].eq(self.spec.enum_names['RunPhase'].index('Combat'))
        settled = active & self.draw_guard(x, during_play=False)
        # Exhaust/discard and card-on-draw marks can have their own callbacks.
        deck = x['deck']
        marked = deck[..., c['deck']['enchant_id']].ne(0).any(1) | deck[..., c['deck']['affliction_id']].ne(0).any(1)
        hand = x['hand']
        marked |= hand[..., c['hand']['enchant_id']].ne(0).any(1) | hand[..., c['hand']['affliction_id']].ne(0).any(1)
        settled &= ~marked
        settled &= (hand[..., c['hand']['keyword_mask']].long() & (1 << 6)).eq(0).all(1)
        roots_guard = settled
        aim_guard = settled & ~self.owns(x, 'WHITTLING_KNIFE')
        energy_guard = settled & ~self.has_any(x, ('ICE_CREAM', 'ART_OF_WAR', 'HAPPY_FLOWER', 'TEAPOT',
                            'VENERABLE_TEA_SET', 'FAKE_VENERABLE_TEA_SET', 'LANTERN', 'ANCIENT_TEA_SET',
                            'FAKE_HAPPY_FLOWER', 'CHANDELIER', 'PAELS_TEARS', 'CANDELABRA',
                            'SEAL_OF_GOLD', 'VERY_HOT_COCOA', 'IVORY_TILE', 'GREMLIN_HORN', 'PAELS_FLESH', 'BREAD'), 'relics')
        # A Void may be drawn after the reset. Its identity is public in the multiset.
        void = self.ids['cards'].get('VOID', -1)
        supply_counts = x['draw_counts'] + x['discard_counts']
        if void >= 0:
            energy_guard &= supply_counts[:, 2*void:2*void+2].sum(1).eq(0)
        energy_guard &= ~self.has_any(x, ('NEUROSURGE_POWER', 'DEVA_FORM_POWER', 'FASTEN_POWER'))
        draw_guard = settled & ~self.has_any(x, ('POCKETWATCH', 'SNECKO_EYE', 'FIDDLE', 'POLLINOUS_CORE',
                                               'PENDULUM', 'RING_OF_THE_SNAKE', 'CENTENNIAL_PUZZLE', 'GREMLIN_HORN', 'PAELS_EYE'), 'relics')
        draw_guard &= ~self.has_any(x, ('ENNUI_POWER', 'RETAIN_HAND_POWER', 'WELL_LAID_PLANS_POWER', 'EQUILIBRIUM_POWER'))
        if self.revisions.get('boundary_draw') == 'stage3-r2':
            draw_guard &= ~self.owns(x, 'JOSS_PAPER')
        draw_guard &= ~self.owns(x, 'RUNIC_PYRAMID')
        for card in ('THRUMMING_HATCHET', 'BOLAS', 'BOUNCE'):
            cid = self.ids['cards'].get(card, -1)
            if cid >= 0:
                draw_guard &= (supply_counts + x['exhaust_counts'])[:, 2*cid:2*cid+2].sum(1).eq(0)
                draw_guard &= hand[..., c['hand']['card_id']].ne(cid).all(1)
        draw_guard &= (hand[..., c['hand']['keyword_mask']].long() & (1 << 5)).eq(0).all(1)
        # Pure attack/defend intents and audited enemy powers cannot add cards or
        # change the energy/draw modifiers during the enemy turn.
        intents = x['enemy_intents'][..., c['enemy_intents']['type']]
        plain = intents.eq(self.spec.enum_names['IntentType'].index('Attack')) | intents.eq(self.spec.enum_names['IntentType'].index('Defend')) | intents.eq(0)
        epids = x['enemy_powers'][..., c['enemy_powers']['power_id']].long()
        enemy_clean = plain.all((1, 2)) & ~(epids.ne(0) & ~self.enemy_safe[epids]).any((1, 2))
        energy_guard &= enemy_clean
        draw_guard &= enemy_clean
        # Enemy card-generation intents can change hand occupancy and pile supply.
        draw_guard &= x['enemy_intents'][..., c['enemy_intents']['card_count']].eq(0).all((1, 2))
        pid = x['powers_player'][..., c['powers_player']['power_id']]
        index = torch.arange(pid.shape[1], device=pid.device)[None]
        rot_index = torch.where(pid.eq(self.ids['powers'].get('MIND_ROT_POWER', -1)), index, -1).amax(1)
        add = pid.eq(self.ids['powers'].get('DRAW_CARDS_NEXT_TURN_POWER', -1)) | pid.eq(self.ids['powers'].get('CLARITY_POWER', -1))
        add_index = torch.where(add, index, -1).amax(1)
        draw_guard &= rot_index.lt(0) | rot_index.gt(add_index)
        draw_before_rot = 5 + self.amount(x, 'DRAW_CARDS_NEXT_TURN_POWER') + self.amount(x, 'CLARITY_POWER').gt(0).float()
        draw_request = (draw_before_rot - self.amount(x, 'MIND_ROT_POWER')).clamp_min(0)
        # Plain non-retained hands discard into the public supply before the draw.
        supply = g[:, c['global_i']['draw_n']] + g[:, c['global_i']['discard_n']] + g[:, c['global_i']['hand_n']]
        ethereal = (hand[..., c['hand']['keyword_mask']].long() & (1 << 2)).ne(0)
        supply = supply - ethereal.sum(1)
        hand_size = torch.minimum(draw_request, supply.float()).clamp(0, 10)
        energy = g[:, c['global_i']['max_energy']].float() + self.amount(x, 'ENERGY_NEXT_TURN_POWER') + self.amount(x, 'RADIANCE_POWER').gt(0).float()
        # An HP observable can identify EOT block only when the incoming damage
        # exceeds all projected block. Otherwise the same HP delta fits many amounts.
        harmless = ('AIM_POWER', 'STRETCH_POWER', 'PLATING_POWER', 'ARCHERY_POWER', 'HIDDEN_ROOTS_POWER',
                    'ENERGY_NEXT_TURN_POWER', 'DRAW_CARDS_NEXT_TURN_POWER', 'CLARITY_POWER', 'RADIANCE_POWER',
                    'DEXTERITY_POWER', 'STRENGTH_POWER', 'WEAK_POWER', 'FRAIL_POWER',
                    'NO_DRAW_POWER', 'SONG_PATH_POWER', 'LULLABY_POWER', 'MOTIF_POWER', 'VIOLENT_CHORD_POWER')
        allowed = pid.new_tensor([0] + [self.ids['powers'].get(name, -1) for name in harmless])
        block_guard = settled & enemy_clean & (pid[..., None] == allowed).any(-1).all(1)
        block_guard &= g[:, c['global_i']['orb_slots']].eq(0)
        block_guard &= g[:, c['global_i']['ally_n']].eq(0)
        block_guard &= ~self.has_any(x, ('CLOAK_CLASP', 'FAKE_ORICHALCUM', 'TUNGSTEN_ROD', 'TORII', 'FOSSILIZED_HELIX',
                           'INTIMIDATING_HELMET', 'PARRYING_SHIELD', 'MERCURY_HOURGLASS', 'BRONZE_SCALES',
                           'STONE_HUMIDIFIER', 'RIPPLE_BASIN', 'BATH_TOWEL', 'MEAT_ON_THE_BONE', 'DEMON_TONGUE', 'PAELS_EYE'), 'relics')
        for name in ('BURN', 'DECAY', 'INFECTION', 'TOXIC', 'WITHER', 'BECKON', 'BAD_LUCK', 'REGRET'):
            block_guard &= hand[..., c['hand']['card_id']].ne(self.ids['cards'].get(name, -1)).all(1)
        plating = self.amount(x, 'PLATING_POWER')
        orichalcum = 6 * self.owns(x, 'ORICHALCUM') * g[:, c['global_i']['block']].eq(0)
        block = g[:, c['global_i']['block']].float() + plating + orichalcum
        incoming = g[:, c['global_i']['incoming_damage']].float()
        hp = g[:, c['global_i']['hp']].float() - (incoming-block).clamp_min(0)
        block_guard &= incoming.gt(block) & hp.gt(0)
        return {'roots': (self.amount(x, 'HIDDEN_ROOTS_POWER'), roots_guard),
                'archery': (self.amount(x, 'ARCHERY_POWER') + 3*self.owns(x, 'STORYTELLER'), aim_guard),
                'energy': (energy, energy_guard), 'draw': (hand_size, draw_guard),
                'draw_request': draw_request, 'draw_before_rot': draw_before_rot,
                'block_hp': (hp, block_guard)}

    def ready_features(self, x, safe):
        """Additional effects of one audited play; Pen Nib remains in hand_dmg only."""
        c=self.spec.cols; h=x['hand']; B,H=h.shape[:2]
        se=h.new_zeros((B,H,len(SELF)),dtype=torch.float32)
        sc=h.new_zeros((B,H,len(SCOPE)),dtype=torch.float32)
        if not self.support['ready']:
            return se,sc
        attack=h[...,c['hand']['type']].eq(self.spec.enum_names['CardType'].index('Attack'))
        skill=h[...,c['hand']['type']].eq(self.spec.enum_names['CardType'].index('Skill'))
        rl=x['relics'];rc=c['relics']
        for name,typ,col,scope in (('SHURIKEN',attack,'strength',False),('KUNAI',attack,'dexterity',False),
                ('ORNAMENTAL_FAN',attack,'block',False),('NUNCHAKU',attack,'energy',False),
                ('TUNING_FORK',skill,'block',False),('LETTER_OPENER',skill,'aoe_raw_per_enemy',True),
                ('KUSARIGAMA',attack,'random_damage_budget',True)):
            if name != 'NUNCHAKU':
                continue  # other effect adapters failed / lack individual oracle coverage
            found=rl[...,rc['relic_id']].eq(self.ids['relics'][name]) & rl[...,rc['used_up']].eq(0)
            if name in ('NUNCHAKU','TUNING_FORK'):
                ready=rl[...,rc['counter']].eq(self.spec.resolved_v4['thresholds'][name]-1)
            else:
                ready=rl[...,rc['status']].eq(self.spec.enum_names['RelicStatus'].index('Active'))
            proc=(found & ready).any(1)[:,None] & typ & safe
            amount=self.rules['relics'][name]['c0.amount']
            (sc if scope else se)[...,(SCOPE if scope else SELF).index(col)]+=amount*proc
            se[...,SELF.index('fired_effects')]+=proc
            if name=='KUSARIGAMA':sc[...,2]+=proc
        return se,sc

    def offer_features(self, x):
        c = self.spec.cols; ca = x['cand']; B, C = ca.shape[:2]
        out = ca.new_zeros((B, C, N_OFFER), dtype=torch.float32)
        if not self.support['offer']:
            return out
        dk = x['deck']; ids = dk[..., c['deck']['card_id']].long()
        count = self.tags[ids].any(-1).sum(1).float()[:, None]
        kind = ca[..., c['cand']['kind']]; oi = ca[..., c['cand']['option_index']]
        cid = ca[..., c['cand']['card_id']]
        up = torch.zeros_like(cid)
        ok = torch.zeros_like(cid, dtype=torch.bool)
        for action, buf in (('TakeRewardCard', 'reward_choices'), ('PickRewardCard', 'card_reward'), ('BuyEntry', 'shop')):
            rows = _gather(x[buf], oi)
            sc = c[buf]; is_action = kind == self.act[action]
            if buf == 'shop':
                categories = self.spec.enum_names['ShopCategory']
                is_action &= (rows[..., sc['category']] == categories.index('card')) | (rows[..., sc['category']] == categories.index('colorless_card'))
            if buf == 'shop':
                cid = torch.where(is_action, rows[..., sc['item_id']], cid)
            up = torch.where(is_action, rows[..., sc['upgrade']], up)
            ok |= is_action
        smith_rows = _gather(x['prompt_options'], oi)
        smith = kind.eq(self.act['PromptSelect']) & x['global_i'][:, c['global_i']['is_combat']].eq(0)[:, None]
        smith &= x['global_i'][:, c['global_i']['prompt_kind']].eq(self.spec.enum_names['ChoicePromptKind'].index('DeckUpgrade'))[:, None]
        up = torch.where(smith, smith_rows[..., c['prompt_options']['upgrade']], up)
        deck_rows = _gather(dk, ca[..., c['cand']['B']])
        rest_rows = _gather(x['rest'], oi)
        smith_macro = kind.eq(self.act['ChooseRestOption']) & ca[..., c['cand']['B']].ge(0)
        smith_macro &= rest_rows[..., c['rest']['option_id']].eq(self.spec.enum_names['RestOption'].index('SMITH'))
        up = torch.where(smith_macro, deck_rows[..., c['deck']['upgrade']], up)
        smith |= smith_macro
        ok |= smith
        u = up.clamp(0, 1).float()
        known = ok & cid.eq(self.ids['cards'].get('WAH_SYMPHONY', -1))
        known &= x['global_i'][:, c['global_i']['is_combat']].eq(0)[:, None]
        known &= (x['global_i'][:, c['global_i']['deck_n']] == ids.ne(0).sum(1))[:, None]
        after_count = count + (~smith).float()
        out[..., 0] = count; out[..., 1] = after_count
        rule = self.rules['cards']['WAH_SYMPHONY']
        base, mult, upgraded = rule['c0.amount'], rule['c1.amount'], rule['c1.amount_upg']
        out[..., 2] = base + (mult + (upgraded-mult)*u)*count
        out[..., 3] = base + (mult + (upgraded-mult)*u)*after_count
        out[..., 4] = base + upgraded*after_count
        out[..., 5] = out[..., 4] - out[..., 3]
        out[..., 6] = 1
        out[..., 7] = ~smith
        out[..., 8] = smith
        out[..., 9] = known
        return out * known[..., None]

    def arrow_features(self, x, safe, hits):
        """Old arrows receive powered hits first; one new arrow is impaled afterwards.
        A hidden destroy marker or any lethal/secondary attack excludes the row.
        """
        c=self.spec.cols;h=x['hand'];B,H=h.shape[:2];E=x['enemies'].shape[1]
        out=h.new_zeros((B,H,E,len(ARROW)),dtype=torch.float32)
        known=torch.zeros((B,H,E),dtype=torch.bool,device=h.device)
        if not self.support['arrow']:
            return out,known
        ids=h[...,c['hand']['card_id']].long()
        target=h[...,c['hand']['target']].eq(self.target['AnyEnemy'])
        ready=x['arrows'][:,c['arrows']['retrieved']].float()
        shot=self.shots[ids] & ready.gt(0)[:,None]
        live=x['enemies'][...,c['enemies']['present']].ne(0)
        known=safe[...,None] & target[...,None] & live[:,None]
        # Quietus markers are deliberately unavailable. Even if this shot would not
        # consume Quietus, old marked arrows cannot be distinguished after it ends.
        known &= self.amount(x,'QUIETUS_POWER').eq(0)[:,None,None]
        known &= self.amount(x,'YAH_POWER').eq(0)[:,None,None]
        # No old destroyed slots: conservative observable evidence against prior Quietus.
        known &= x['arrows'][:,c['arrows']['destroyed']].eq(0)[:,None,None]
        ea=x['enemy_arrows'];n=ea[...,c['enemy_arrows']['impaled_arrows']].float()
        counter=ea[...,c['enemy_arrows']['hit_counter']].float()
        known &= ((n==0) | ((counter>=1)&(counter<=3)))[:,None]
        dis=torch.minimum(n[:,None], torch.floor((hits[...,None]+3-counter[:,None])/3).clamp_min(0))
        dis=torch.where(n[:,None]>0,dis,0)
        left=n[:,None]-dis
        after_counter=torch.where(left>0,(counter[:,None]-hits[...,None]-1).remainder(3)+1,
                                  torch.where(shot[...,None],3.,0.))
        out[...,0]=shot[...,None];out[...,1]=shot[...,None]
        out[...,2]=dis;out[...,3]=dis
        out[...,5]=left+shot[...,None];out[...,6]=after_counter
        out*=known[...,None]
        return out,known

    def listener_features(self, x):
        """One compact summary per source row; full K-clause detail is in the manifest.
        Projection amounts are conditional on reaching that boundary with these modifiers.
        """
        c = self.spec.cols; g=x['global_i']; B=g.shape[0]
        combat=(g[:,c['global_i']['is_combat']]==1).float()
        rl=x['relics']; pr=x['powers_player']; rc=c['relics']; pc=c['powers_player']
        rid=rl[...,rc['relic_id']]; pid=pr[...,pc['power_id']]; amt=pr[...,pc['amount']].float()
        relic=amt.new_zeros((B,rl.shape[1],N_ROW)); power=amt.new_zeros((B,pr.shape[1],N_ROW))
        if self.support['distance']:
            for name, threshold in self.spec.resolved_v4['thresholds'].items():
                if name == 'PEN_NIB':
                    continue  # branch oracle failed: 26/3333 transitions; keep the entire adapter masked
                mask=rid.eq(self.ids['relics'].get(name,-1)) & rl[...,rc['used_up']].eq(0)
                count=rl[...,rc['counter']].float()
                active=rl[...,rc['status']].eq(self.spec.enum_names['RelicStatus'].index('Active'))
                three=name in ('SHURIKEN','KUNAI','ORNAMENTAL_FAN','LETTER_OPENER','KUSARIGAMA')
                known=mask & (active if three else (count>=0))
                current=torch.where(active,2.,0.) if three else count.remainder(threshold)
                remaining=threshold-current
                relic[...,0]+=current*known;relic[...,1]+=threshold*mask;relic[...,2]+=remaining*known
                relic[...,3]+=known;relic[...,4]+=mask;relic[...,5]+=known;relic[...,8]+=mask
                relic[...,9]+=mask & three
            for name in ('ENCORE_POWER','SLOTH_POWER','PANACHE_POWER','TENDER_POWER'):
                mask=pid.eq(self.ids['powers'].get(name,-1))
                # Encore/Panache show remaining; Sloth/Tender show plays made.
                remaining=amt.clamp_min(0)
                power[...,8]+=mask;power[...,9]+=mask
                if name in ('SLOTH_POWER','TENDER_POWER'):
                    power[...,0]+=amt*mask;power[...,3]+=mask
                else:
                    power[...,2]+=remaining*mask;power[...,5]+=mask
                if name=='PANACHE_POWER':
                    power[...,0]+=(5-remaining)*mask;power[...,1]+=5*mask
                    power[...,3]+=mask;power[...,4]+=mask
        br=relic[...,len(DISTANCE):].reshape(B,rl.shape[1],2,len(BOUNDARY))
        bp=power[...,len(DISTANCE):].reshape(B,pr.shape[1],2,len(BOUNDARY))
        if self.support['boundary']:
            predictions = self.boundary_predictions(x)
            rows = (
                ('boundary_roots', 'HIDDEN_ROOTS_POWER', 1, 'stretch', amt, 'roots'),
                ('boundary_archery', 'ARCHERY_POWER', 1, 'aim', amt, 'archery'),
                ('boundary_energy', 'ENERGY_NEXT_TURN_POWER', 1, 'energy', amt, 'energy'),
                ('boundary_energy', 'RADIANCE_POWER', 1, 'energy', torch.ones_like(amt), 'energy'),
                ('boundary_draw', 'DRAW_CARDS_NEXT_TURN_POWER', 1, 'draw_requested', amt, 'draw'),
                ('boundary_draw', 'CLARITY_POWER', 1, 'draw_requested', torch.ones_like(amt), 'draw'),
                ('boundary_draw', 'MIND_ROT_POWER', 1, 'draw_requested',
                 -torch.minimum(amt, predictions['draw_before_rot'][:, None]), 'draw'),
                ('boundary_plating', 'PLATING_POWER', 0, 'block', amt, 'block_hp'))
            for family, name, stage, column, value, guard_name in rows:
                if self.support.get(family, False):
                    mask = pid.eq(self.ids['powers'].get(name, -1)) & predictions[guard_name][1][:, None]
                    bp[:, :, stage, BOUNDARY.index(column)] += value * mask
                    bp[:, :, stage, BOUNDARY.index('fired_effects')] += mask
                    # Draw rows carry requested modifiers. Shared capacity is never
                    # independently assigned to each source's realized column.
                    if guard_name != 'draw':
                        bp[:, :, stage, BOUNDARY.index('complete')] += mask
            for family, name, column, value, guard_name in (
                    ('boundary_storyteller', 'STORYTELLER', 'aim', 3, 'archery'),
                    ('boundary_orichalcum', 'ORICHALCUM', 'block', 6, 'block_hp')):
                if self.support.get(family, False):
                    mask = rid.eq(self.ids['relics'].get(name, -1)) & rl[..., rc['used_up']].eq(0)
                    mask &= predictions[guard_name][1][:, None]
                    if name == 'ORICHALCUM':
                        mask &= g[:, c['global_i']['block']].eq(0)[:, None]
                    br[:, :, 0, BOUNDARY.index(column)] += value * mask
                    br[:, :, 0, BOUNDARY.index('fired_effects')] += mask
                    br[:, :, 0, BOUNDARY.index('complete')] += mask
        total=br.sum(1)+bp.sum(1)
        total[...,19]=0  # no promise about all other boundary listeners / enemy mutations
        relic*=combat[:,None,None];power*=combat[:,None,None];total*=combat[:,None,None]
        return relic,power,total.flatten(1)

    def forward(self, x):
        c = self.spec.cols; B, H = x['hand'].shape[:2]; C = x['cand'].shape[1]
        m, se, sc, q, safe, hits = self.melody_features(x)
        ready_se,ready_sc=self.ready_features(x,safe)
        se=se+ready_se;sc=sc+ready_sc
        hand_raw = torch.cat([m, se, sc, q], -1)
        pair = x['hand'].new_zeros((B, C, N_PAIR), dtype=torch.float32)
        ca = x['cand']; hs = ca[..., c['cand']['hand_slot']]
        valid = (ca[..., c['cand']['kind']] == self.act['PlayCard']) & (hs >= 0) & (hs < H)
        valid &= torch.arange(C, device=ca.device)[None] < x['cand_n'][:, None]
        pair[..., :N_HAND] = _gather(hand_raw, hs)
        arrows,arrow_known=self.arrow_features(x,safe,hits)
        ts=ca[...,c['cand']['target_slot']].long()
        ar=arrows[torch.arange(B,device=ca.device)[:,None],hs.long().clamp(0,H-1),ts.clamp(0,arrows.shape[2]-1)]
        ar_known=arrow_known[torch.arange(B,device=ca.device)[:,None],hs.long().clamp(0,H-1),ts.clamp(0,arrows.shape[2]-1)] & ts.ge(0)
        pair[...,N_HAND:N_HAND+len(ARROW)]=ar*ar_known[...,None]
        pair[...,len(MELODY)+len(SELF)+len(SCOPE)+1]=ar_known
        tg = _gather(x['hand'], hs)[..., c['hand']['target']]
        for k, n in enumerate(('Self', 'AnyEnemy', 'AllEnemies', 'RandomEnemy', 'None')):
            pair[..., -5+k] = tg == self.target[n]
        pair *= valid[..., None]
        relic, power, glob = self.listener_features(x)
        return {'hand': normalize(hand_raw, MELODY+SELF+SCOPE+QUALITY),
                'pair': normalize(pair, MELODY+SELF+SCOPE+QUALITY+ARROW+('context_self','context_single','context_all','context_random','context_none')),
                'offer': normalize(self.offer_features(x), OFFER),
                'relic': normalize(relic, DISTANCE+BOUNDARY+BOUNDARY),
                'power': normalize(power, DISTANCE+BOUNDARY+BOUNDARY),
                'global': normalize(glob, BOUNDARY+BOUNDARY),
                'raw_hand': hand_raw, 'raw_pair': pair, 'melody': m, 'self_extra': se, 'scope_extra': sc,
                'arrow': arrows, 'quality': q, 'distance_relic': relic[...,:len(DISTANCE)],
                'distance_power': power[...,:len(DISTANCE)],
                'boundary_relic': relic[...,len(DISTANCE):].reshape(B,-1,2,len(BOUNDARY)),
                'boundary_power': power[...,len(DISTANCE):].reshape(B,-1,2,len(BOUNDARY)),
                'boundary_total': glob.reshape(B,2,len(BOUNDARY))}
