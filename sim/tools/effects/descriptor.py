"""Descriptor vocabularies and row layout (design: docs/effect-descriptors-2026-11-14.md).

Every list below is APPEND-ONLY: a trained residual reads these ids, so a new member goes at the end and nothing is
renumbered. Index 0 is always "none".
"""
from __future__ import annotations

from dataclasses import dataclass, field

DESCRIPTOR_VERSION = 7   # 7: the second independent Fool audit (rules_v7.py): enum members appended (see each list),
                         #    per-clause flags / cond_power / cond_n_upg / affliction appended, summary v7 block
                         # 6: the Fool audit fixes (rules_v6.py): enum members destroy_arrow / times_per_stack /
                         #    melody_cards_in_piles appended, per-clause obj_card appended, summary v6 block
                         # 5: the Fool (v0.113.0): enum members appended (arrows, impale / dislodge, melodies, Aim, tarots);
                         #    their summary columns appended after the v4 summary block; no per-clause column added
                         # 2: appended per-clause count_of / filter_mask / unknown columns, kw_upg:* (2026-11-14 review)
                         # 3: appended per-clause obj_mask / repeat_upg / orb / enchant / duration / duration_n, summary v3
                         # 4: appended per-clause freq_n_kind, the upgraded freq / freq_n / amount_kind / obj_mask /
                         #    duration / duration_n, pile_to, trig_power, room; summary v4 (enum members after v3)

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
    # v5 (appended; the Fool, rules_fool.py)
    'arrow_shot',         # whenever you Shoot an Arrow
    'impale',             # whenever you Impale an enemy (an arrow shot lodges in it)
    'dislodge',           # whenever you Dislodge an Arrow (the first time each turn: freq once_per_turn)
    'melody_gained',      # whenever you gain a Melody (filter_mask wah / cho / ki: that Melody only)
    # v7 (appended; rules_v7.py). turn_start / turn_end are the HOLDER's own turn; these are the other side's
    'opp_turn_start',     # start of the holder's opponents' turn (an enemy-held power acting at the player's turn start)
    'opp_turn_end',       # end of the holder's opponents' turn
    'ally_died',          # another creature on the holder's side dies (Crab Rage)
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
    # v5 (appended; the Fool, rules_fool.py)
    'shoot',              # the attack is an Arrow shot: it fires one of your Retrieved Arrows and Impales the target
    'dislodge',           # Dislodge an Arrow from an Impaled enemy (the arrow comes back to you)
    'arrow_slot',         # gain additional Arrows (arrow slots), amount = how many
    'gain_melody',        # light a Melody this turn (obj_mask wah / cho / ki); see the melody tag rule
    'extra_hits',         # the attack hits additional times (amount per count_of, e.g. per Melody you have)
    'aim_mod',            # changes how Aim applies to this card (amount_kind times: "Aim affects this card 2 times")
    # v6 (appended; rules_v6.py)
    'destroy_arrow',      # the Arrow of the shot is destroyed (it never comes back: Quietus)
    # v7 (appended; rules_v7.py)
    'downgrade',          # the object cards lose their upgrade (Dampen; flag restore_on_remove: re-upgraded on removal)
    'orb_mod',            # changes the passive / evoke values of the holder's orbs (Focus)
    'negate_debuff',      # cancels the next incoming debuff application(s) (Artifact)
    'redirect_attacks',   # attacks aimed at the holder hit another creature instead (Wuppy's Loyalty)
    'combat_continues',   # the combat does not end while this holds (a dead creature that still acts / summons)
    'add_keyword',        # the object cards gain the keyword named in obj_mask (ethereal / retained)
    'escape',             # the holder leaves the combat (flees: Escape Artist, Minion without its leader)
    # v7 round 2 (appended)
    'secondary_enemy',    # the holder is a secondary enemy: its death is not Fatal and the combat ends when only
                          # secondary enemies are left (Minion)
]

SCOPES = ['none', 'self', 'one_enemy', 'all_enemies', 'random_enemy', 'everyone', 'attacker', 'ally', 'cards',
          # v3 (appended)
          'this_card',      # the card itself ("Costs 1 less energy for each Skill played this turn": a property in hand)
          # v7 (appended)
          'other_enemies',  # every enemy except the clause's target ("Damage ALL other enemies")
          ]

PILES = ['none', 'hand', 'draw', 'discard', 'deck', 'exhaust', 'reward']

CARD_FILTERS = ['any', 'attack', 'skill', 'power', 'status', 'curse', 'shiv', 'strike', 'zero_cost', 'upgraded',
                'ethereal', 'retained', 'non_attack', 'block_card', 'x_cost', 'star_cost', 'osty',
                # v2 (appended)
                'defend', 'enchanted', 'debuff_card', 'rare', 'common', 'colorless', 'from_hand',
                # v3 (appended)
                'random',     # obj_mask only: the card(s) are picked at random ("Upgrade 2 random Skills")
                'uncommon',
                # v5 (appended; the Fool): cards that can Shoot (CardTag.Shoot), the melody tags, tarot tokens
                'shoot', 'wah', 'cho', 'ki', 'tarot']
# (31 members: bit 30 is the last one an int32 mask column can hold. A new card filter needs a second mask column.)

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
    # v5 (appended; the Fool, rules_fool.py)
    'has_arrow',           # you have a Retrieved Arrow ("If you have an Arrow")
    'enemy_impaled',       # the target is Impaled ("If the enemy is Impaled")
    'has_melody',          # you have a Melody this turn (filter_mask wah / cho / ki: one of those; none: any)
    'dislodges_arrow',     # this attack Dislodges an Arrow ("If this Dislodges an Arrow")
    'all_melodies',        # you have every Melody (Wah, Cho and Ki) this turn
    'first_play_this_turn',  # the first card with this card's melody tag you play this turn (lights the Melody)
    # v7 (appended)
    'enemy_has_power',     # an enemy holds the status cond_power (Frantic Escape: an enemy has Sandpit)
    # v7 round 2 (appended)
    'not_first_turn',      # not on the holder's first turn of the combat (Plating: no decrement on turn 1)
    'question_rooms_entered_at_least',  # at least cond_n ? rooms entered since this item was obtained (Dowsing)
]

AMOUNT_KINDS = ['none', 'flat', 'per_stack', 'percent', 'x_cost', 'per_count', 'equal_to', 'times',
                # v2 (appended)
                'all',             # every card / slot / HP the text names ("Upgrade ALL your cards", "heal all your HP")
                'until_full',      # until a limit is reached ("draw until your Hand is full")
                'percent_stack',   # percent x stacks (Vulnerable, Weak, Frail: fixed % for N turns -> percent here)
                # v3 (appended)
                'set_to',          # the value becomes amount ("increase it to 5", "reduce its cost to 0", "HP loss to 1")
                # v6 (appended)
                'times_per_stack',  # a multiplier equal to amount x the power's stacks ("deals {Amount} times more damage")
                # v7 (appended)
                'cap',             # at most amount (a limit, not a reduction: "cannot lose more than N")
                'cap_per_stack',   # at most amount x the power's stacks (Hard to Kill: each hit capped at the stacks)
                'random_upto',     # a random value from 0 to amount (Confused: costs randomized 0..3)
                # v7 round 2 (appended)
                'at_least',        # the value is raised to at least amount (The Boot: a 1..4 hit becomes 5)
                ]

# what a per_count / equal_to amount counts (v2, appended per-clause column c{k}.count_of)
COUNTS = ['none', 'cards_in_hand', 'other_cards_in_hand', 'skills_in_hand', 'attacks_in_hand', 'attacks_played_this_turn',
          'skills_played_this_turn', 'cards_played_this_turn', 'cards_played_this_combat', 'cards_discarded_this_turn',
          'cards_drawn_this_combat', 'cards_in_draw_pile', 'cards_in_discard_pile', 'cards_in_deck', 'current_block',
          'poison_on_enemies', 'debuffs_on_enemy', 'enemies_killed', 'turn_number', 'damage_dealt', 'orb_slots',
          'empty_potion_slots', 'cards_discarded', 'cards_exhausted', 'max_hp', 'missing_hp', 'stacks', 'other',
          'cards_in_exhaust_pile', 'doom_on_enemy',
          # v3 (appended)
          'unique_orbs', 'cards_exhausted_this_combat', 'ethereal_cards_played_this_combat',
          # v5 (appended; the Fool)
          'melodies',                     # Melodies you have this turn (0..3)
          'sadness_created_this_combat',
          # v6 (appended)
          'melody_cards_in_piles',        # your cards with a Wah / Cho / Ki tag in all your combat piles (Wah Symphony)
          # v7 (appended)
          'floors_traveled',              # floors traveled this run (The Tower)
          'gold',                         # your current Gold (My Shinies: one hit per freq_n Gold)
          'florescence_exhausted',        # the cards Florescence exhausted when it created this card (The Shot)
          'plays_this_combat',            # how many times the item's source card was played this combat (Ennui)
          # v7 round 2 (appended)
          'item_counter']                 # the item's own counter (Girya: times lifted; Mythic Form: upgraded plays)

FAMILIES = ['none', 'poison', 'weak', 'vulnerable', 'frail', 'strength', 'dexterity', 'vigor', 'thorns', 'artifact',
            'intangible', 'plating', 'regen', 'focus', 'doom', 'buffer', 'ritual', 'confused', 'block_next_turn',
            'energy_next_turn', 'draw_next_turn', 'temp_strength', 'temp_dexterity', 'shackled', 'other_buff',
            'other_debuff',
            # v5 (appended; the Fool)
            'aim']

# power id -> family (power ids of v0.111.0; a new power falls back to other_buff / other_debuff by its PowerType)
FAMILY_OF_POWER = {
    'POISON_POWER': 'poison', 'WEAK_POWER': 'weak', 'VULNERABLE_POWER': 'vulnerable', 'FRAIL_POWER': 'frail',
    'STRENGTH_POWER': 'strength', 'DEXTERITY_POWER': 'dexterity', 'VIGOR_POWER': 'vigor', 'THORNS_POWER': 'thorns',
    'ARTIFACT_POWER': 'artifact', 'INTANGIBLE_POWER': 'intangible', 'PLATING_POWER': 'plating',
    'REGEN_POWER': 'regen', 'FOCUS_POWER': 'focus', 'DOOM_POWER': 'doom', 'BUFFER_POWER': 'buffer',
    'RITUAL_POWER': 'ritual', 'CONFUSED_POWER': 'confused', 'BLOCK_NEXT_TURN_POWER': 'block_next_turn',
    'ENERGY_NEXT_TURN_POWER': 'energy_next_turn', 'DRAW_CARDS_NEXT_TURN_POWER': 'draw_next_turn',
    'SHACKLED_POWER': 'shackled',
    'AIM_POWER': 'aim',     # v5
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
             # v7 (appended)
             'until_opp_turn_end',    # until the end of the holder's opponents' next turn (covers their attacks)
             'until_own_turn_start',  # until the start of the holder's next turn
             ]

# v4: the kind of room a trigger or effect is limited to (c{k}.room); append-only
ROOMS = ['none',
         'question_room',  # "? room" (an unknown room on the map)
         'monster',        # a normal combat room
         'elite',
         'boss',
         'rest_site',
         'shop',
         'treasure',
         ]

# v3: orb ids in the vec binding's orbs vocabulary order (schema dump schema-v0111.json, vocab.orbs; append-only)
ORB_IDS = ['', '?', 'DARK_ORB', 'FROST_ORB', 'GLASS_ORB', 'LIGHTNING_ORB', 'PLASMA_ORB']
# v3: enchantment ids in the vec binding's enchantments vocabulary order (vocab.enchantments; append-only)
ENCHANT_IDS = ['', '?', 'ADROIT', 'CLONE', 'CORRUPTED', 'GLAM', 'GOOPY', 'IMBUED', 'INKY', 'INSTINCT', 'MOMENTUM',
               'NIMBLE', 'PERFECT_FIT', 'ROYALLY_APPROVED', 'SHARP', 'SLITHER', 'SOULS_POWER', 'SOWN', 'SPIRAL',
               'STEADY', 'SWIFT', 'TEZCATARAS_EMBER', 'VIGOROUS']

# v7: affliction ids in the binding's afflictions vocabulary order (AfflictionRegistry ids, sorted; append-only)
AFFLICTION_IDS = ['', '?', 'BOUND', 'ENTANGLED', 'GALVANIZED', 'HEXED', 'RINGING', 'SMOG', 'TAINTED']

# v7: qualifiers of a clause (c{k}.flags, a bit mask over this list; append-only; index 0 is never set)
CLAUSE_FLAGS = ['none',
                'up_to',             # the amount is a maximum: the player may pick fewer, or none ("up to N")
                'reduce_only',       # a set_to cost never raises a cost (Enlightenment: 0-cost cards stay 0)
                'copy_of_chosen',    # the created cards are copies of a card the player chooses (obj_mask: its type)
                'other_characters',  # the cards come from other characters' card pools (Splash, The Lovers)
                'can_skip',          # the choice may be skipped
                'unpowered',         # damage not changed by Strength / Vulnerable / Weak and other powered modifiers
                'powered_attacks',   # only powered attack damage counts / is changed (not HP loss, Thorns, poison)
                'non_minion',        # the creature must not be a minion (Show Off: a non-minion enemy dies)
                'applier_only',      # only hits by the creature that applied this power (Impaled: the arrow's owner)
                'removed_after',     # the power is removed after this clause fires once
                'floor_zero',        # the changed value never goes below 0 (Focus on orb values)
                'in_shot',           # the clause happens only inside an Arrow shot (needs an available Arrow, the
                                     # target alive): no Arrow, nothing happens
                'dealt',             # damage_mod / hp_loss_mod: changes damage the scope creature DEALS
                'received',          # damage_mod / hp_loss_mod: changes damage the scope creature RECEIVES
                'turn_total',        # a cap on the total over each turn (Hardened Shell), not per hit
                'infinite_if_negative',  # a negative stack count never counts down (Shrink)
                'restore_on_remove', # undone when the power is removed (Dampen re-upgrades the cards)
                'multi_upgrade',     # the card can be upgraded any number of times (amount_upg = the +1 value)
                'cheapest',          # the object cards are the least expensive of the pile (Simpleton)
                # v7 round 2 (appended)
                'until_applier_dies',  # the power holding this clause is removed when its applier (every caster) dies
                'starts_stunned',    # the summoned monsters start stunned (Infested: the Wrigglers)
                'skip_turn_applied', # not at the first such trigger when an enemy applied the power during its own
                                     # turn (Ritual)
                'except_trig_card',  # the clause does NOT apply to the card trig_card (Buffer: Brightest Flame)
                'fixed_cost_only',   # only cards with a printed cost of 0 or more (not X-cost / unplayable: Confused)
                'step_grows',        # with multi_upgrade: each further upgrade adds the previous step + 1 (Dingy
                                     # Dagger: 7, 11, 16, 22 ...)
                'fake_upgrade',      # amount_upg is the value after one fake upgrade (Aeonglass); the card itself
                                     # cannot be upgraded, each further fake upgrade adds the same step (Wither)
                'lacks_granted',     # the object card must not already have what the clause grants (Hidden Gem: a
                                     # card without Replay)
                'playable_only',     # the object card is not Unplayable, a Curse or a Quest (Hidden Gem)
                'prefer_typed',      # Attack / Skill / Power object cards are preferred when any exists (Hidden Gem)
                ]

# v7 round 2: monster ids a clause names (c{k}.monster: summoned, or the only creature the clause acts on); sorted
# monster ids of the binding (MonsterRegistry), append-only
MONSTER_IDS = ['', '?', 'AXEBOT', 'TURRET_OPERATOR', 'WRIGGLER', 'WUPPY']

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
# v4: appended after the v3 summary block
#   freq_n_kind    AMOUNT_KINDS member of freq_n: flat (freq_n is the count) or per_stack (count = freq_n x the power's
#                  stacks: "The first {Amount} cards ... each turn" on a power); none when freq_n is 0
#   freq_upg, freq_n_upg, amount_kind_upg, obj_mask_upg, duration_upg, duration_n_upg
#                  the upgraded card's value of freq / freq_n / amount_kind / obj_mask / duration / duration_n (equal to
#                  the base column unless the text's {IfUpgraded:show:A|B} alternative or the upgraded def changes it)
#   pile_to        PILES member: where the clause puts the cards it moves or creates (select_to_hand: hand, or draw for
#                  "on top of your Draw Pile"; create_card: the same as pile); `pile` is the SOURCE pile on every
#                  clause other than create_card / add_curse / card_reward
#   trig_power     powers-vocab id of the status a trigger is limited to ("Whenever you apply Poison", "The first time
#                  you gain Strength"); 0 = any
#   trig_card      cards-vocab id of the card a trigger is limited to ("Whenever you play a Soul", "Sovereign Blade now
#                  gains N Block": when Sovereign Blade is played); 0 = any (the type filters stay in filter_mask)
#   room           ROOMS member a trigger / effect is limited to ("Whenever you enter a ? room")
CLAUSE_FIELDS_V4 = ['freq_n_kind', 'freq_upg', 'freq_n_upg', 'amount_kind_upg', 'obj_mask_upg', 'duration_upg',
                    'duration_n_upg', 'pile_to', 'trig_power', 'trig_card', 'room']
# v6: appended after the v5 summary block
#   obj_card   cards-vocab id of the specific card the clause acts ON ("Transform 1 random Sadness in your Hand into
#              Joy": obj_card SADNESS, card_id JOY = the result); 0 = none named (the type filters stay in obj_mask)
#   choose_from, choose_from_upg   how many offered cards the clause's amount is chosen from ("Choose 1 of 3 random
#              cards", "Look at the top 3 cards ... Choose 1": 3; the upgraded card's number); 0 = no choice from a set
CLAUSE_FIELDS_V6 = ['obj_card', 'choose_from', 'choose_from_upg']
# v7: appended after the v6 summary block
#   flags        bits over CLAUSE_FLAGS (qualifiers: up_to, in_shot, dealt / received, powered_attacks, ...)
#   cond_power   powers-vocab id of the status a condition names (enemy_has_power: Sandpit); 0 = none
#   cond_n_upg   the upgraded card's cond_n (Judgement 30 -> 40); equal to cond_n unless the upgrade changes it
#   affliction   AFFLICTION_IDS index of the affliction an afflict clause applies (Bound, Hexed, Tainted ...)
#   monster      MONSTER_IDS index of the monster the clause summons or alone acts on (v7 round 2; Axebot, Wriggler)
CLAUSE_FIELDS_V7 = ['flags', 'cond_power', 'cond_n_upg', 'affliction', 'monster']

ENUM_OF_FIELD = {'trigger': TRIGGERS, 'trig_filter': CARD_FILTERS, 'freq': FREQS, 'cond': CONDITIONS,
                 'effect': EFFECTS, 'scope': SCOPES, 'family': FAMILIES, 'pile': PILES, 'amount_kind': AMOUNT_KINDS,
                 'count_of': COUNTS, 'duration': DURATIONS,
                 # v4
                 'freq_n_kind': AMOUNT_KINDS, 'freq_upg': FREQS, 'amount_kind_upg': AMOUNT_KINDS,
                 'duration_upg': DURATIONS, 'pile_to': PILES, 'room': ROOMS,
                 # v7
                 'affliction': AFFLICTION_IDS, 'monster': MONSTER_IDS}

# How a model reads each clause column (written to manifest.json as "clause_columns"; sts2train.effects reads every
# column by this record): [how, arg] with how = enum (arg = the manifest enum list; embedding size = its length),
# bits (a mask over the enum arg), source_bits (the manifest's source_bits), ref (an id of the vocabulary arg), num.
_MANIFEST_ENUM = {id(v): k for k, v in (('trigger', TRIGGERS), ('trig_filter', CARD_FILTERS), ('freq', FREQS),
                                         ('cond', CONDITIONS), ('effect', EFFECTS), ('scope', SCOPES),
                                         ('family', FAMILIES), ('pile', PILES), ('amount_kind', AMOUNT_KINDS),
                                         ('count_of', COUNTS), ('duration', DURATIONS), ('room', ROOMS))}


def clause_columns() -> dict:
    out = {}
    for f in CLAUSE_FIELDS + CLAUSE_FIELDS_V2 + CLAUSE_FIELDS_V3 + CLAUSE_FIELDS_V4 + CLAUSE_FIELDS_V6 + CLAUSE_FIELDS_V7:
        if f == 'flags':
            out[f] = ['bits', 'flags']
        elif f == 'affliction':
            out[f] = ['enum', 'affliction']
        elif f == 'monster':
            out[f] = ['enum', 'monster']
        elif f in ('power_id', 'trig_power', 'cond_power'):
            out[f] = ['ref', 'powers']
        elif f in ('card_id', 'trig_card', 'obj_card'):
            out[f] = ['ref', 'cards']
        elif f in ('filter_mask', 'obj_mask', 'obj_mask_upg'):
            out[f] = ['bits', 'trig_filter']
        elif f == 'source':
            out[f] = ['source_bits', None]
        elif f in ('orb', 'enchant'):
            out[f] = ['enum', f]
        elif f in ENUM_OF_FIELD:
            out[f] = ['enum', _MANIFEST_ENUM[id(ENUM_OF_FIELD[f])]]
        else:
            out[f] = ['num', None]
    return out

ITEM_FIELDS = ['has_def', 'has_text', 'parse_status', 'n_clauses', 'n_dropped']


# enum lengths of descriptor v1: the summary block keeps exactly these columns; members appended later get their
# summary columns in the appended v2 block (so no existing column moves)
V1_LEN = {'trigger': 37, 'effect': 60, 'cond': 36, 'family': 26, 'scope': 9, 'freq': 14, 'trig_filter': 17,
          'amount_kind': 8}
# enum lengths of descriptor v2: the v2 summary block keeps exactly these columns
V2_LEN = {'trigger': 38, 'effect': 63, 'cond': 49, 'family': 26, 'scope': 9, 'freq': 18, 'trig_filter': 24,
          'amount_kind': 11}
# enum lengths of descriptor v3: the v3 summary block keeps exactly these columns
V3_LEN = {'trigger': 39, 'effect': 64, 'cond': 54, 'family': 26, 'scope': 10, 'freq': 19, 'trig_filter': 26,
          'amount_kind': 12}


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
    """Summary columns of enum members appended in v3."""
    return _summary({k: (V2_LEN[k] - 1, V3_LEN[k] - 1) for k in V2_LEN})


# enum lengths of descriptor v4 (no member was appended in v4: its summary block is empty)
V4_LEN = dict(V3_LEN)


def summary_fields_v4() -> list[str]:
    """Summary columns of enum members appended in v4 (none)."""
    return _summary({k: (V3_LEN[k] - 1, V4_LEN[k] - 1) for k in V3_LEN})


# enum lengths of descriptor v5: the v5 summary block keeps exactly these columns (frozen in v6)
V5_LEN = {'trigger': 43, 'effect': 70, 'cond': 60, 'family': 27, 'scope': 10, 'freq': 19, 'trig_filter': 31,
          'amount_kind': 12}


def summary_fields_v5() -> list[str]:
    """Summary columns of enum members appended in v5 (the Fool)."""
    return _summary({k: (V4_LEN[k] - 1, V5_LEN[k] - 1) for k in V4_LEN})


# enum lengths of descriptor v6: the v6 summary block keeps exactly these columns (frozen in v7)
V6_LEN = {'trigger': 43, 'effect': 71, 'cond': 60, 'family': 27, 'scope': 10, 'freq': 19, 'trig_filter': 31,
          'amount_kind': 13}


def summary_fields_v6() -> list[str]:
    """Summary columns of enum members appended in v6 (destroy_arrow)."""
    return _summary({k: (V5_LEN[k] - 1, V6_LEN[k] - 1) for k in V5_LEN})


def summary_fields_v7() -> list[str]:
    """Summary columns of enum members appended after v6. The open end: a later version freezes V7_LEN and appends its
    own block."""
    return _summary({k: (V6_LEN[k] - 1, None) for k in V6_LEN})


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
    # v4 (appended): per-clause freq_n_kind, upgraded values, pile_to, trig_power, room; summary of v4 enum members
    for k in range(MAX_CLAUSES):
        cols += [f'c{k}.{f}' for f in CLAUSE_FIELDS_V4]
    cols += summary_fields_v4()
    # v5 (appended): summary columns of the enum members appended for the Fool (no per-clause column)
    cols += summary_fields_v5()
    # v6 (appended): per-clause obj_card, then the summary columns of the enum members appended in v6
    for k in range(MAX_CLAUSES):
        cols += [f'c{k}.{f}' for f in CLAUSE_FIELDS_V6]
    cols += summary_fields_v6()
    # v7 (appended): per-clause flags / cond_power / cond_n_upg / affliction, then the summary of the v7 enum members
    for k in range(MAX_CLAUSES):
        cols += [f'c{k}.{f}' for f in CLAUSE_FIELDS_V7]
    cols += summary_fields_v7()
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
    # v4 (None = the same as the base field)
    freq_n_kind: str = 'none'   # AMOUNT_KINDS member of freq_n (flat / per_stack)
    freq_upg: str = None
    freq_n_upg: int = None
    amount_kind_upg: str = None
    obj_upg: tuple = None
    duration_upg: str = None
    duration_n_upg: int = None
    pile_to: str = 'none'       # PILES member: destination of moved / created cards
    trig_power: str = ''        # power id the trigger is limited to
    trig_card: str = ''         # card id the trigger is limited to
    room: str = 'none'          # ROOMS member
    # v6
    obj_card: str = ''          # card id the clause acts on (cards vocab)
    choose_from: int = 0        # the K of the clause are chosen from this many offered cards
    choose_from_upg: int = None
    # v7
    flags: tuple = ()           # CLAUSE_FLAGS members
    cond_power: str = ''        # power id a condition names (powers vocab)
    cond_n_upg: int = None      # upgraded cond_n (None = the same)
    affliction: str = ''        # AFFLICTION_IDS member
    monster: str = ''           # MONSTER_IDS member (v7 round 2)
    sent: int = -1              # index of the text sentence the clause came from (not encoded; IfUpgraded pairing)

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
        if self.trig_power:
            trig += f'<{self.trig_power}>'
        if self.trig_card:
            trig += f'<{self.trig_card}>'
        if self.room != 'none':
            trig += f'@{self.room}'
        parts = [f'WHEN {trig}']
        if self.freq != 'none':
            fn = (f'{self.freq_n}' + ('xStacks' if self.freq_n_kind == 'per_stack' else '')) if self.freq_n else ''
            fu = self.freq_n if self.freq_n_upg is None else self.freq_n_upg
            if fn and fu != self.freq_n:
                fn += f'/{fu}'
            parts.append(f'FREQ {self.freq}' + (f'({fn})' if fn else ''))
        if self.cond != 'none':
            cn = f'{self.cond_n}' if self.cond_n else ''
            if self.cond_n_upg is not None and self.cond_n_upg != self.cond_n:
                cn += f'/{self.cond_n_upg}'
            parts.append(f'IF {self.cond}' + (f'<{self.cond_power}>' if self.cond_power else '') + (f'({cn})' if cn else ''))
        eff = self.effect
        if self.power:
            eff += f' {self.power}'
        if self.card:
            eff += f' {self.card}'
        if self.obj_card:
            eff += f' ON {self.obj_card}'
        if self.choose_from:
            cu = self.choose_from if self.choose_from_upg is None else self.choose_from_upg
            eff += f' CHOOSE-OF {self.choose_from}' + (f'/{cu}' if cu != self.choose_from else '')
        if self.pile != 'none':
            eff += f'->{self.pile}'
        if self.pile_to != 'none' and (self.pile_to != self.pile or self.effect not in ('create_card', 'add_curse')):
            eff += f'=>{self.pile_to}'
        amt = ''
        if self.amount_kind != 'none':
            a = _fmt(self.amount)
            if self.amount_upg != self.amount:
                a += f'/{_fmt(self.amount_upg)}'
            amt = {'flat': a, 'per_stack': f'{a}xStacks', 'percent': f'{a}%', 'x_cost': f'{a}xX',
                   'per_count': f'{a}xCount', 'equal_to': 'equal-to', 'times': f'x{a}',
                   'all': '-ALL' if self.amount < 0 else 'ALL',
                   'until_full': 'until-full', 'percent_stack': f'{a}%xStacks', 'set_to': f'={a}',
                   'times_per_stack': f'x{a}xStacks', 'cap': f'<={a}', 'cap_per_stack': f'<={a}xStacks',
                   'random_upto': f'rand0..{a}', 'at_least': f'>={a}'}.get(self.amount_kind, a)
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
        if self.affliction:
            parts.append('AFFLICTION ' + self.affliction)
        if self.monster:
            parts.append('MONSTER ' + self.monster)
        if self.flags:
            parts.append('FLAGS ' + '|'.join(self.flags))
        if self.duration != 'none':
            parts.append('FOR ' + self.duration + (f'({self.duration_n})' if self.duration_n else ''))
        up = []
        if self.freq_upg is not None and self.freq_upg != self.freq:
            up.append(f'freq={self.freq_upg}')
        if self.amount_kind_upg is not None and self.amount_kind_upg != self.amount_kind:
            up.append(f'amount_kind={self.amount_kind_upg}')
        if self.obj_upg is not None and tuple(self.obj_upg) != tuple(self.obj):
            up.append('obj=' + ('|'.join(self.obj_upg) or '-'))
        if self.duration_upg is not None and (self.duration_upg, self.duration_n_upg) != (self.duration, self.duration_n):
            up.append(f'for={self.duration_upg}' + (f'({self.duration_n_upg})' if self.duration_n_upg else ''))
        if up:
            parts.append('UPG{' + ', '.join(up) + '}')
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


def encode_clause_v4(row: dict, p: str, c: Clause, pidx: dict, cidx: dict) -> None:
    """The v4 per-clause columns of clause c into row (prefix p = 'c{k}.'); pidx / cidx = powers / cards vocab ->
    index."""
    def same(v, base):
        return base if v is None else v
    row[p + 'freq_n_kind'] = AMOUNT_KINDS.index(c.freq_n_kind if c.freq_n else 'none')
    row[p + 'freq_upg'] = FREQS.index(same(c.freq_upg, c.freq))
    row[p + 'freq_n_upg'] = int(same(c.freq_n_upg, c.freq_n))
    row[p + 'amount_kind_upg'] = AMOUNT_KINDS.index(same(c.amount_kind_upg, c.amount_kind))
    obj = same(c.obj_upg, c.obj)
    row[p + 'obj_mask_upg'] = sum(1 << CARD_FILTERS.index(f) for f in set(obj) if f in CARD_FILTERS and f != 'any')
    row[p + 'duration_upg'] = DURATIONS.index(same(c.duration_upg, c.duration))
    row[p + 'duration_n_upg'] = int(same(c.duration_n_upg, c.duration_n))
    row[p + 'pile_to'] = PILES.index(c.pile_to)
    row[p + 'trig_power'] = pidx.get(c.trig_power, 1) if c.trig_power else 0
    row[p + 'trig_card'] = cidx.get(c.trig_card, 1) if c.trig_card else 0
    row[p + 'room'] = ROOMS.index(c.room)


def encode_clause_v6(row: dict, p: str, c: Clause, cidx: dict) -> None:
    """The v6 per-clause columns of clause c into row (prefix p = 'c{k}.')."""
    row[p + 'obj_card'] = cidx.get(c.obj_card, 1) if c.obj_card else 0
    row[p + 'choose_from'] = int(c.choose_from)
    row[p + 'choose_from_upg'] = int(c.choose_from if c.choose_from_upg is None else c.choose_from_upg)


def encode_clause_v7(row: dict, p: str, c: Clause, pidx: dict) -> None:
    """The v7 per-clause columns of clause c into row (prefix p = 'c{k}.')."""
    row[p + 'flags'] = sum(1 << CLAUSE_FLAGS.index(f) for f in set(c.flags) if f in CLAUSE_FLAGS and f != 'none')
    row[p + 'cond_power'] = pidx.get(c.cond_power, 1) if c.cond_power else 0
    row[p + 'cond_n_upg'] = int(c.cond_n if c.cond_n_upg is None else c.cond_n_upg)
    row[p + 'affliction'] = (AFFLICTION_IDS.index(c.affliction) if c.affliction in AFFLICTION_IDS else 1) \
        if c.affliction else 0
    row[p + 'monster'] = (MONSTER_IDS.index(c.monster) if c.monster in MONSTER_IDS else 1) if c.monster else 0
