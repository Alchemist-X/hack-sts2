"""Descriptor vocabularies and row layout (design: docs/effect-descriptors-2026-11-14.md).

Every list below is APPEND-ONLY: a trained residual reads these ids, so a new member goes at the end and nothing is
renumbered. Index 0 is always "none".
"""
from __future__ import annotations

from dataclasses import dataclass, field

DESCRIPTOR_VERSION = 3   # 2: appended per-clause count_of / filter_mask / unknown columns, kw_upg:* (2026-11-14 review)
                         # 3: appended per-clause obj_mask / repeat_upg / orb / enchant / duration / duration_n, summary v3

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
    # v2 (appended)
    'unknown',            # the text names a trigger the parser cannot decode (explicit marker, never a guess)
    # v3 (appended)
    'on_chosen_self',     # this card is chosen from an offered set (Knowledge Demon's Mind Rot / Sloth / Waste Away)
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
    # v2 (appended)
    'unknown',            # a clause the parser cannot decode correctly (explicit marker, never a guess)
    'hit_all',            # attacks of the filtered cards hit ALL enemies (Fan of Knives)
    'die',                # the holder dies (The Gambit, Sandpit)
    # v3 (appended)
    'self_damage',        # "take N damage": damage to yourself that Block absorbs (Burn, Decay); lose_hp = HP loss
]

SCOPES = ['none', 'self', 'one_enemy', 'all_enemies', 'random_enemy', 'everyone', 'attacker', 'ally', 'cards',
          # v3 (appended)
          'this_card',      # the card itself ("Costs 1 less energy for each Skill played this turn": a property in hand)
          ]

PILES = ['none', 'hand', 'draw', 'discard', 'deck', 'exhaust', 'reward']

CARD_FILTERS = ['any', 'attack', 'skill', 'power', 'status', 'curse', 'shiv', 'strike', 'zero_cost', 'upgraded',
                'ethereal', 'retained', 'non_attack', 'block_card', 'x_cost', 'star_cost', 'osty',
                # v2 (appended)
                'defend', 'enchanted', 'debuff_card', 'rare', 'common', 'colorless', 'from_hand',
                # v3 (appended)
                'random',     # obj_mask only: the card(s) are picked at random ("Upgrade 2 random Skills")
                'uncommon']

FREQS = ['none', 'once_per_turn', 'once_per_combat', 'every_n', 'one_shot', 'first_n_turns', 'limited_uses',
         'next_n_combats', 'this_turn', 'next_turn', 'nth_turn', 'every_n_turns', 'every_other_combat', 'per_count',
         # v2 (appended)
         'next_n_turns',      # this and / or the next N turns (freq_n = N): Toric Toughness, Clarity, Weak's duration
         'after_n_turns',     # once, when N turns have passed (freq_n = N): The Bomb, Stone Calendar's turn 7
         'after_n_combats',   # once, after N combats (freq_n = N): Guilty, Wongo's ticket, Pumpkin Candle
         'every_n_combats',   # every N combats (freq_n = N): Fishing Rod, Toy Box
         # v3 (appended)
         'every_n_in_turn',   # every N matching plays within a single turn; the count resets each turn (Kunai)
         ]

CONDITIONS = [
    'none', 'enemy_intends_attack', 'hp_at_or_below_pct', 'hand_empty', 'no_block', 'block_at_least',
    'discarded_this_turn', 'no_attacks_played', 'few_cards_played', 'unblocked', 'elite_combat', 'boss_combat',
    'kills', 'enemy_has_poison', 'enemy_has_vulnerable', 'enemy_has_weak', 'enemy_has_doom', 'enemy_has_debuff',
    'self_has_power', 'cost_at_least', 'draw_pile_empty', 'lost_hp_this_turn', 'no_potions', 'energy_unspent',
    'in_exhaust_pile', 'in_hand', 'first_turn', 'orb', 'stance', 'osty_alive', 'gold_at_least', 'no_cards_played',
    'card_type_in_hand', 'during_your_turn', 'not_played_this_turn', 'other',
    # v2 (appended)
    'unknown',             # the text states a condition the parser cannot decode (explicit marker)
    'drew_card_type',      # the card just drawn has the filtered type (Escape Plan)
    'no_card_type_in_hand',  # no card of the filtered type in hand (Impatience)
    'all_hand_card_type',  # every card in hand has the filtered type (Clash)
    'in_combat',           # only when used in combat (Ambergris)
    'no_damage_taken',     # took no damage this combat (Lava Lamp)
    'blocked_fully',       # the holder's attack was fully blocked (Imbalanced)
    'block_broken',        # an enemy's Block was broken (Hand Drill)
    'from_behind',         # attacked from behind (back attack, Surrounded)
    'holder_ally_alive',   # while a named creature is alive (Hex, Dampen)
    'hp_at_or_below',      # the holder's HP is at or below cond_n (absolute; Shriek, Plow, Doom)
    'no_gold_spent_shop',  # no Gold spent at the shop (Maw Bank)
    'first_hit_this_turn', # the first time the holder is hit (this turn / combat by freq)
    # v3 (appended)
    'x_at_least',          # the X of an X-cost card is at least cond_n (Heavenly Drill)
    'exhausted_this_turn', # you have Exhausted a card this turn (Evil Eye)
    'exhaust_pile_at_least',  # at least cond_n cards in your Exhaust Pile (Pact's End)
    'applied_power_this_turn',  # you applied a named status this turn (Death's Door: Doom)
    'doom_at_least_hp',    # the enemy has at least as much Doom as HP (End of Days)
]

AMOUNT_KINDS = ['none', 'flat', 'per_stack', 'percent', 'x_cost', 'per_count', 'equal_to', 'times',
                # v2 (appended)
                'all',             # every card / slot / HP the text names ("Upgrade ALL your cards", "heal all your HP")
                'until_full',      # until a limit is reached ("draw until your Hand is full")
                'percent_stack',   # percent x stacks (Vulnerable, Weak, Frail: fixed % for N turns -> percent here)
                # v3 (appended)
                'set_to',          # the value becomes amount ("increase it to 5", "reduce its cost to 0", "HP loss to 1")
                ]

# what a per_count / equal_to amount counts (v2, appended per-clause column c{k}.count_of)
COUNTS = ['none', 'cards_in_hand', 'other_cards_in_hand', 'skills_in_hand', 'attacks_in_hand', 'attacks_played_this_turn',
          'skills_played_this_turn', 'cards_played_this_turn', 'cards_played_this_combat', 'cards_discarded_this_turn',
          'cards_drawn_this_combat', 'cards_in_draw_pile', 'cards_in_discard_pile', 'cards_in_deck', 'current_block',
          'poison_on_enemies', 'debuffs_on_enemy', 'enemies_killed', 'turn_number', 'damage_dealt', 'orb_slots',
          'empty_potion_slots', 'cards_discarded', 'cards_exhausted', 'max_hp', 'missing_hp', 'stacks', 'other',
          'cards_in_exhaust_pile', 'doom_on_enemy',
          # v3 (appended)
          'unique_orbs', 'cards_exhausted_this_combat', 'ethereal_cards_played_this_combat']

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

# v3: how long an effect lasts when the clause fields cannot say it (c{k}.duration, c{k}.duration_n)
DURATIONS = ['none',
             'this_turn',      # "this turn", "until the end of your turn"
             'next_turn',      # lasts during your next turn ("Next turn, your Attacks deal double damage")
             'n_turns',        # duration_n turns ("for 2 turns", "for the next 3 turns")
             'this_combat',    # "this combat", "for the rest of combat"
             'until_played',   # until this card is played ("reduce this card's cost by 1 until played")
             'until_other',    # "until <an event the parser does not decode>" (Soar: "until it lands")
             'permanent',      # "permanently" (outlasts the combat)
             ]

# v3: orb ids in the vec binding's orbs vocabulary order (schema dump schema-v0111.json, vocab.orbs; append-only)
ORB_IDS = ['', '?', 'DARK_ORB', 'FROST_ORB', 'GLASS_ORB', 'LIGHTNING_ORB', 'PLASMA_ORB']
# v3: enchantment ids in the vec binding's enchantments vocabulary order (vocab.enchantments; append-only)
ENCHANT_IDS = ['', '?', 'ADROIT', 'CLONE', 'CORRUPTED', 'GLAM', 'GOOPY', 'IMBUED', 'INKY', 'INSTINCT', 'MOMENTUM',
               'NIMBLE', 'PERFECT_FIT', 'ROYALLY_APPROVED', 'SHARP', 'SLITHER', 'SOULS_POWER', 'SOWN', 'SPIRAL',
               'STEADY', 'SWIFT', 'TEZCATARAS_EMBER', 'VIGOROUS']

SLOTS = ['combat', 'rest_site', 'shop', 'rewards', 'map', 'events', 'pickup']

KEYWORDS = ['exhaust', 'ethereal', 'innate', 'retain', 'sly', 'unplayable', 'eternal']

PARSE_STATUS = ['empty', 'unparsed', 'partial', 'full']

SOURCE_CODE, SOURCE_TEXT, SOURCE_OVERRIDE, SOURCE_INHERITED = 1, 2, 4, 8

MAX_CLAUSES = 6

CLAUSE_FIELDS = ['trigger', 'trig_filter', 'trig_n', 'freq', 'freq_n', 'cond', 'cond_n', 'effect', 'scope',
                 'power_id', 'family', 'card_id', 'pile', 'amount', 'amount_upg', 'amount_kind', 'repeat', 'source']
# v2: appended after the summary block (old columns keep their positions)
CLAUSE_FIELDS_V2 = ['count_of', 'filter_mask', 'unknown']
# v3: appended after the v2 summary block
#   obj_mask   bits over CARD_FILTERS: the type / filter of the card(s) the clause creates, chooses, upgrades,
#              transforms, enchants, exhausts, discards or changes ("2 random Skills" = skill|random); card_id stays
#              the specific id when the text names one
#   repeat_upg the upgraded card's repeat (Conflagration 4 -> 5 hits); equal to repeat when the upgrade keeps it
#   orb        ORB_IDS index of the orb channeled / evoked / named by the condition (1 = an orb the parser cannot name)
#   enchant    ENCHANT_IDS index of the enchantment applied (Kifuda: Adroit)
#   duration, duration_n   DURATIONS member (and N for n_turns) of an effect that lasts
CLAUSE_FIELDS_V3 = ['obj_mask', 'repeat_upg', 'orb', 'enchant', 'duration', 'duration_n']

ENUM_OF_FIELD = {'trigger': TRIGGERS, 'trig_filter': CARD_FILTERS, 'freq': FREQS, 'cond': CONDITIONS,
                 'effect': EFFECTS, 'scope': SCOPES, 'family': FAMILIES, 'pile': PILES, 'amount_kind': AMOUNT_KINDS,
                 'count_of': COUNTS, 'duration': DURATIONS}

ITEM_FIELDS = ['has_def', 'has_text', 'parse_status', 'n_clauses', 'n_dropped']


# enum lengths of descriptor v1: the summary block keeps exactly these columns; members appended later get their
# summary columns in the appended v2 block (so no existing column moves)
V1_LEN = {'trigger': 37, 'effect': 60, 'cond': 36, 'family': 26, 'scope': 9, 'freq': 14, 'trig_filter': 17,
          'amount_kind': 8}
# enum lengths of descriptor v2: the v2 summary block keeps exactly these columns
V2_LEN = {'trigger': 38, 'effect': 63, 'cond': 49, 'family': 26, 'scope': 9, 'freq': 18, 'trig_filter': 24,
          'amount_kind': 11}


def _summary(enums_from):
    return ([f'trig:{t}' for t in TRIGGERS[1:][slice(*enums_from['trigger'])]]
            + [f'eff:{e}' for e in EFFECTS[1:][slice(*enums_from['effect'])]]
            + [f'cond:{c}' for c in CONDITIONS[1:][slice(*enums_from['cond'])]]
            + [f'fam:{f}' for f in FAMILIES[1:][slice(*enums_from['family'])]]
            + [f'scope:{s}' for s in SCOPES[1:][slice(*enums_from['scope'])]]
            + [f'freq:{f}' for f in FREQS[1:][slice(*enums_from['freq'])]])


def summary_fields() -> list[str]:
    v1 = {k: (0, V1_LEN[k] - 1) for k in V1_LEN}
    return _summary(v1) + [f'slot:{s}' for s in SLOTS] + [f'kw:{k}' for k in KEYWORDS]


def summary_fields_v2() -> list[str]:
    """Summary columns of enum members appended in v2 (multi-hot like the v1 block)."""
    return _summary({k: (V1_LEN[k] - 1, V2_LEN[k] - 1) for k in V1_LEN})


def summary_fields_v3() -> list[str]:
    """Summary columns of enum members appended after v2."""
    return _summary({k: (V2_LEN[k] - 1, None) for k in V2_LEN})


def row_fields() -> list[str]:
    cols = list(ITEM_FIELDS)
    for k in range(MAX_CLAUSES):
        cols += [f'c{k}.{f}' for f in CLAUSE_FIELDS]
    cols += summary_fields()
    # v2 (appended): per-clause count_of (COUNTS), filter_mask (bit i = CARD_FILTERS[i]; all values of a multi-value
    # trigger filter such as "an Attack or Skill"), unknown (1 = a part of this clause could not be decoded);
    # kw_upg:* = the upgraded card's keywords
    for k in range(MAX_CLAUSES):
        cols += [f'c{k}.{f}' for f in CLAUSE_FIELDS_V2]
    cols += [f'kw_upg:{k}' for k in KEYWORDS]
    cols += summary_fields_v2()
    # v3 (appended): per-clause obj_mask / repeat_upg / orb / enchant / duration / duration_n, then the summary
    # columns of enum members appended in v3
    for k in range(MAX_CLAUSES):
        cols += [f'c{k}.{f}' for f in CLAUSE_FIELDS_V3]
    cols += summary_fields_v3()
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
    count_of: str = 'none'   # what a per_count / equal_to amount counts (COUNTS)
    filters: tuple = ()      # every card filter of the trigger (trig_filter is the first)
    unknown: int = 0         # 1 = part of this clause is not decoded (explicit marker)
    # v3
    obj: tuple = ()          # CARD_FILTERS members of the object card(s) (obj_mask)
    repeat_upg: int = None   # upgraded repeat (None = same as repeat)
    orb: str = ''            # ORB_IDS member ('?' = an orb the parser cannot name)
    enchant: str = ''        # ENCHANT_IDS member
    duration: str = 'none'   # DURATIONS member
    duration_n: int = 0

    def key(self):
        return (self.trigger, self.effect)

    def words(self) -> str:
        """Human-readable rendering (reports, tests)."""
        trig = self.trigger
        fl = [f for f in (self.filters or ((self.trig_filter,) if self.trig_filter != 'any' else ())) if f != 'any']
        if fl:
            trig += '[' + '|'.join(fl) + ']'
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
                   'per_count': f'{a}xCount', 'equal_to': 'equal-to', 'times': f'x{a}',
                   'all': '-ALL' if self.amount < 0 else 'ALL',
                   'until_full': 'until-full', 'percent_stack': f'{a}%xStacks', 'set_to': f'={a}'}.get(self.amount_kind, a)
            if self.count_of != 'none':
                amt += f'({self.count_of})'
        parts.append(f'DO {eff}' + (f' {amt}' if amt else '') + (f' x{self.repeat}' if self.repeat > 1 else ' xX' if self.repeat < 0 else '')
                     + (f'/{self.repeat_upg}' if self.repeat_upg is not None and self.repeat_upg != self.repeat else '')
                     + (f' TO {self.scope}' if self.scope != 'none' else ''))
        if self.obj:
            parts.append('OBJ ' + '|'.join(self.obj))
        if self.orb:
            parts.append('ORB ' + self.orb)
        if self.enchant:
            parts.append('ENCHANT ' + self.enchant)
        if self.duration != 'none':
            parts.append('FOR ' + self.duration + (f'({self.duration_n})' if self.duration_n else ''))
        if self.unknown:
            parts.append('[UNKNOWN PART]')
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
    keywords_upg: set = field(default_factory=set)
    slots: set = field(default_factory=set)
    status: str = 'empty'
    notes: list = field(default_factory=list)
    text: str = ''
    code_view: list = field(default_factory=list)
    text_view: list = field(default_factory=list)


def encode_clause_v3(row: dict, p: str, c: Clause) -> None:
    """The v3 per-clause columns of clause c into row (prefix p = 'c{k}.')."""
    row[p + 'obj_mask'] = sum(1 << CARD_FILTERS.index(f) for f in set(c.obj) if f in CARD_FILTERS and f != 'any')
    row[p + 'repeat_upg'] = int(c.repeat if c.repeat_upg is None else c.repeat_upg)
    row[p + 'orb'] = (ORB_IDS.index(c.orb) if c.orb in ORB_IDS else 1) if c.orb else 0
    row[p + 'enchant'] = (ENCHANT_IDS.index(c.enchant) if c.enchant in ENCHANT_IDS else 1) if c.enchant else 0
    row[p + 'duration'] = DURATIONS.index(c.duration)
    row[p + 'duration_n'] = int(c.duration_n)
