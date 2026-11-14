"""Descriptor vocabularies and row layout (design: docs/effect-descriptors-2026-11-14.md).

Every list below is APPEND-ONLY: a trained residual reads these ids, so a new member goes at the end and nothing is
renumbered. Index 0 is always "none".
"""
from __future__ import annotations

from dataclasses import dataclass, field

DESCRIPTOR_VERSION = 1

TRIGGERS = [
    'none',
    'on_play',            # card played / potion used (the item's own activation)
    'on_draw_self',       # this card is drawn
    'on_discard_self',    # this card is discarded (Sly)
    'on_exhaust_self',    # this card is exhausted
    'turn_end_in_hand',   # end of turn while this card is in hand (curses, Decay, ethereal-like effects)
    'turn_start',         # start of (your / the holder's) turn
    'turn_end',           # end of (your / the holder's) turn
    'combat_start',
    'combat_end',
    'card_played',        # whenever a card is played (trig_filter = card type)
    'card_discarded',     # whenever you discard a card
    'card_exhausted',     # whenever a card is exhausted
    'card_drawn',         # whenever you draw a card
    'attack_dealt',       # whenever you attack / deal (unblocked) damage
    'attacked',           # whenever you are attacked / receive damage
    'hp_lost',            # whenever you lose HP
    'enemy_killed',       # an enemy dies / you kill
    'shuffle',            # draw pile shuffled
    'card_gained',        # a card is added to the deck
    'potion_used',
    'rest_site',          # rest / enter a rest site
    'shop',
    'rewards',            # combat / card rewards
    'map',                # map travel, ? rooms, floors
    'pickup',             # upon pickup (once, when obtained)
    'passive',            # always on (modifier)
    'power_applied',      # whenever a power (status) is applied / gained
    'block_event',        # block gained / broken / cleared
    'resource_spent',     # energy / stars spent or gained
    'would_die',          # HP would drop to 0
    'card_created',       # a card is created / generated in combat
    'hand_empty',
    'orb_event',          # orb channeled / evoked
    'gold_gained',
    'room_entered',       # entering a room / floor (non-specific)
    'death_self',         # the holder dies (enemy powers, Osty)
]

EFFECTS = [
    'none',
    'damage', 'block', 'draw', 'energy', 'stars', 'heal', 'max_hp', 'lose_hp', 'lose_max_hp', 'gold', 'lose_gold',
    'apply_power',        # gain / apply a status (power_id, family columns)
    'remove_power',
    'create_card',        # add a (generated) card to a pile (card_id, pile columns)
    'upgrade', 'transform', 'remove_card', 'enchant', 'afflict',
    'discard', 'exhaust', 'retain', 'select_to_hand',   # put cards from a pile into the hand / on top (scry-like choice)
    'shuffle_into_draw', 'autoplay', 'gain_potion', 'potion_slot', 'gain_relic', 'card_reward',
    'cost_change', 'channel_orb', 'evoke_orb', 'orb_slot', 'summon', 'forge', 'stun', 'kill',
    'damage_mod',         # modify damage dealt / taken (additive or multiplicative)
    'block_mod', 'draw_mod', 'energy_mod',            # per-turn modifiers (hand size, max energy)
    'retain_block', 'extra_turn', 'prevent_death', 'price_mod', 'reward_mod', 'rest_mod', 'map_mod', 'gold_mod',
    'hp_loss_mod', 'replay', 'add_curse', 'end_turn', 'x_mod', 'lose_energy', 'double', 'play_restriction',
    'power_mod',          # changes amounts of statuses applied / gained
    'other',
]

SCOPES = ['none', 'self', 'one_enemy', 'all_enemies', 'random_enemy', 'everyone', 'attacker', 'ally', 'cards']

PILES = ['none', 'hand', 'draw', 'discard', 'deck', 'exhaust', 'reward']

CARD_FILTERS = ['any', 'attack', 'skill', 'power', 'status', 'curse', 'shiv', 'strike', 'zero_cost', 'upgraded',
                'ethereal', 'retained', 'non_attack', 'block_card', 'x_cost', 'star_cost', 'osty']

FREQS = ['none', 'once_per_turn', 'once_per_combat', 'every_n', 'one_shot', 'first_n_turns', 'limited_uses',
         'next_n_combats', 'this_turn', 'next_turn', 'nth_turn', 'every_n_turns', 'every_other_combat', 'per_count']

CONDITIONS = [
    'none', 'enemy_intends_attack', 'hp_at_or_below_pct', 'hand_empty', 'no_block', 'block_at_least',
    'discarded_this_turn', 'no_attacks_played', 'few_cards_played', 'unblocked', 'elite_combat', 'boss_combat',
    'kills', 'enemy_has_poison', 'enemy_has_vulnerable', 'enemy_has_weak', 'enemy_has_doom', 'enemy_has_debuff',
    'self_has_power', 'cost_at_least', 'draw_pile_empty', 'lost_hp_this_turn', 'no_potions', 'energy_unspent',
    'in_exhaust_pile', 'in_hand', 'first_turn', 'orb', 'stance', 'osty_alive', 'gold_at_least', 'no_cards_played',
    'card_type_in_hand', 'during_your_turn', 'not_played_this_turn', 'other',
]

AMOUNT_KINDS = ['none', 'flat', 'per_stack', 'percent', 'x_cost', 'per_count', 'equal_to', 'times']

FAMILIES = ['none', 'poison', 'weak', 'vulnerable', 'frail', 'strength', 'dexterity', 'vigor', 'thorns', 'artifact',
            'intangible', 'plating', 'regen', 'focus', 'doom', 'buffer', 'ritual', 'confused', 'block_next_turn',
            'energy_next_turn', 'draw_next_turn', 'temp_strength', 'temp_dexterity', 'shackled', 'other_buff',
            'other_debuff']

# power id -> family (power ids of v0.111.0; a new power falls back to other_buff / other_debuff by its PowerType)
FAMILY_OF_POWER = {
    'POISON_POWER': 'poison', 'WEAK_POWER': 'weak', 'VULNERABLE_POWER': 'vulnerable', 'FRAIL_POWER': 'frail',
    'STRENGTH_POWER': 'strength', 'DEXTERITY_POWER': 'dexterity', 'VIGOR_POWER': 'vigor', 'THORNS_POWER': 'thorns',
    'ARTIFACT_POWER': 'artifact', 'INTANGIBLE_POWER': 'intangible', 'PLATING_POWER': 'plating',
    'REGEN_POWER': 'regen', 'FOCUS_POWER': 'focus', 'DOOM_POWER': 'doom', 'BUFFER_POWER': 'buffer',
    'RITUAL_POWER': 'ritual', 'CONFUSED_POWER': 'confused', 'BLOCK_NEXT_TURN_POWER': 'block_next_turn',
    'ENERGY_NEXT_TURN_POWER': 'energy_next_turn', 'DRAW_CARDS_NEXT_TURN_POWER': 'draw_next_turn',
    'SHACKLED_POWER': 'shackled',
}

SLOTS = ['combat', 'rest_site', 'shop', 'rewards', 'map', 'events', 'pickup']

KEYWORDS = ['exhaust', 'ethereal', 'innate', 'retain', 'sly', 'unplayable', 'eternal']

PARSE_STATUS = ['empty', 'unparsed', 'partial', 'full']

SOURCE_CODE, SOURCE_TEXT, SOURCE_OVERRIDE, SOURCE_INHERITED = 1, 2, 4, 8

MAX_CLAUSES = 6

CLAUSE_FIELDS = ['trigger', 'trig_filter', 'trig_n', 'freq', 'freq_n', 'cond', 'cond_n', 'effect', 'scope',
                 'power_id', 'family', 'card_id', 'pile', 'amount', 'amount_upg', 'amount_kind', 'repeat', 'source']

ENUM_OF_FIELD = {'trigger': TRIGGERS, 'trig_filter': CARD_FILTERS, 'freq': FREQS, 'cond': CONDITIONS,
                 'effect': EFFECTS, 'scope': SCOPES, 'family': FAMILIES, 'pile': PILES, 'amount_kind': AMOUNT_KINDS}

ITEM_FIELDS = ['has_def', 'has_text', 'parse_status', 'n_clauses', 'n_dropped']


def summary_fields() -> list[str]:
    return ([f'trig:{t}' for t in TRIGGERS[1:]] + [f'eff:{e}' for e in EFFECTS[1:]]
            + [f'cond:{c}' for c in CONDITIONS[1:]] + [f'fam:{f}' for f in FAMILIES[1:]]
            + [f'scope:{s}' for s in SCOPES[1:]] + [f'freq:{f}' for f in FREQS[1:]]
            + [f'slot:{s}' for s in SLOTS] + [f'kw:{k}' for k in KEYWORDS])


def row_fields() -> list[str]:
    cols = list(ITEM_FIELDS)
    for k in range(MAX_CLAUSES):
        cols += [f'c{k}.{f}' for f in CLAUSE_FIELDS]
    cols += summary_fields()
    return cols


@dataclass
class Clause:
    trigger: str = 'none'
    trig_filter: str = 'any'
    trig_n: int = 0
    freq: str = 'none'
    freq_n: int = 0
    cond: str = 'none'
    cond_n: int = 0
    effect: str = 'none'
    scope: str = 'none'
    power: str = ''          # power id (string), encoded to the powers vocab
    family: str = 'none'
    card: str = ''           # card id (string), encoded to the cards vocab
    pile: str = 'none'
    amount: float = 0
    amount_upg: float = 0
    amount_kind: str = 'none'
    repeat: int = 0
    source: int = 0
    var: str = ''            # dynamic var name the amount came from (debug / matching only)

    def key(self):
        return (self.trigger, self.effect)

    def words(self) -> str:
        """Human-readable rendering (reports, tests)."""
        trig = self.trigger
        if self.trig_filter != 'any':
            trig += f'[{self.trig_filter}]'
        if self.trig_n:
            trig += f'#{self.trig_n}'
        parts = [f'WHEN {trig}']
        if self.freq != 'none':
            parts.append(f'FREQ {self.freq}' + (f'({self.freq_n})' if self.freq_n else ''))
        if self.cond != 'none':
            parts.append(f'IF {self.cond}' + (f'({self.cond_n})' if self.cond_n else ''))
        eff = self.effect
        if self.power:
            eff += f' {self.power}'
        if self.card:
            eff += f' {self.card}'
        if self.pile != 'none':
            eff += f'->{self.pile}'
        amt = ''
        if self.amount_kind != 'none':
            a = _fmt(self.amount)
            if self.amount_upg != self.amount:
                a += f'/{_fmt(self.amount_upg)}'
            amt = {'flat': a, 'per_stack': f'{a}xStacks', 'percent': f'{a}%', 'x_cost': f'{a}xX',
                   'per_count': f'{a}xCount', 'equal_to': 'equal-to', 'times': f'x{a}'}.get(self.amount_kind, a)
        parts.append(f'DO {eff}' + (f' {amt}' if amt else '') + (f' x{self.repeat}' if self.repeat > 1 else ' xX' if self.repeat < 0 else '')
                     + (f' TO {self.scope}' if self.scope != 'none' else ''))
        return ' '.join(parts)


def _fmt(v):
    return str(int(v)) if float(v) == int(v) else f'{v:g}'


@dataclass
class ItemDesc:
    kind: str
    id: str
    has_def: bool = False
    has_text: bool = False
    clauses: list = field(default_factory=list)
    dropped: list = field(default_factory=list)   # clauses beyond MAX_CLAUSES (counted, not encoded)
    keywords: set = field(default_factory=set)
    slots: set = field(default_factory=set)
    status: str = 'empty'
    notes: list = field(default_factory=list)
    text: str = ''
    code_view: list = field(default_factory=list)
    text_view: list = field(default_factory=list)
