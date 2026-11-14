# Effect descriptors v0.113.0 — coverage report (generated)

| kind | ids | non-empty | full | partial | unparsed | empty (no text, no effect) | clauses | >6 clauses |
|---|---|---|---|---|---|---|---|---|
| cards | 717 | 715 | 556 | 145 | 2 | 14 | 1206 | 0 |
| relics | 314 | 311 | 300 | 14 | 0 | 0 | 378 | 0 |
| potions | 67 | 67 | 63 | 4 | 0 | 0 | 90 | 0 |
| powers | 284 | 283 | 259 | 24 | 1 | 0 | 329 | 0 |

## Code view vs text view

| kind | items with both views | effect sets equal | mean effect Jaccard | text effects matched in code | of those, same trigger | code-only clauses dropped |
|---|---|---|---|---|---|---|
| cards | 558 | 342 | 0.75 | 726 | 705 | 135 |
| relics | 296 | 203 | 0.734 | 265 | 208 | 119 |
| potions | 62 | 41 | 0.785 | 67 | 62 | 14 |
| powers | 205 | 142 | 0.736 | 170 | 133 | 73 |

## Unparsed (text present, no clause)

- cards (2): BEACON_OF_HOPE, JUDGEMENT
- relics (0): —
- potions (0): —
- powers (1): DIE_FOR_YOU_POWER

## Partial

- cards (145): ACCELERANT, BEAT_INTO_SHAPE, BELIEVE_IN_YOU, BLADE_SYMPHONY, BLAZE, BYRDONIS_EGG, CACOPHONY, CHARGE, CONCOCT, CONSTELLATION, COORDINATE, DEATHS_DOOR, DEBILITATE, DEMONIC_SHIELD, DEPRECATED_CARD, DISMANTLE, DOUBLE_ENERGY, EIDOLON, ENERGY_SURGE, FADE, GANG_UP, GLIMPSE_BEYOND, HAMMER_TIME, HIBERNATE, HUDDLE_UP, IGNITION, IMITATION_LEARNING, INTERCEPT, KINGLY_PUNCH, KNOCKDOWN, KNOCKOUT_BLOW, LANTERN_KEY, LARGESSE, LEGION_OF_BONE, LIFT, MAD_SCIENCE, MIDNIGHT, MISERY, NECRO_MASTERY, ONE_FOR_ALL, OUTRAGE, PLOT, RALLY, RATTLE, REFLECT, SNEAKY, SOULBOUND, SPITE, SPOILS_MAP, SPUR, TAG_TEAM, TEAR_ASUNDER, THE_BALL, THE_SEALED_THRONE, TRANSFIGURE, TUTOR, UNDERWORLD, UPROAR, ALL_IS_WELL, AMNESIA, ANGUISH, ARCHERY, ARROW_STAB, BLOSSOM_SHOT, BOUNCE, BOW_SMACK, BRACE, BRIGHTEN_UP, CHO_BARBS, CHO_CHORUS, CHO_FIRM, CHO_KI, CHO_LIMBS, CHO_READY, CODA, COMPOST, COVERING_FIRE, DEATH, DEEP_STRETCH, DINGY_DAGGER, DISLIKE_YOU, DIVINE_SHOT, ENCORE, ENNUI, ENRAPTURE, EPIC_RETRIEVAL, EXPLOSIVE_ARROWS, FOOLISH_SHOT, GROWTH, HARMONIC_SHIELD, HEAVY_SHOT, HIDDEN_ROOTS, HOBBLING_SHOT, JEST, JOY, KI_CHANT, KI_HOP, KI_REST, KI_VERSE, KI_WHIP, LULLABY, MELODIC_SHOT, MOTIF, MOURNING_BLOW, NAIL, NOCK, PUNCH_OF_JOY, QUICK_SHOT, QUIVER, RAIN_SHOT, RAPID_SHOT, REPEAT_SHOT, RHYTHM_STRIKE, RUMMAGE, SELF_DEPRECATE, SHOW_OFF, SIMPLETON, SKY_SHOT, SONG_PATH, SORROWFUL_STRIKE, STEADY_CADENCE, STRENGTH, THE_EMPRESS, THE_FOOL, THE_HANGED_MAN, THE_HERMIT, THE_HIEROPHANT, THE_SHOT, TIMBER, TRICK_SHOT, UPROOT, VIOLENT_CHORD, VITRIOL, WAH_BLAST, WAH_CHO, WAH_CHO_KI, WAH_HAMMER, WAH_KI, WAH_SWEEP, WAH_SYMPHONY, WAH_TOUCH, WHISTLING_ARROWS, WREST, YAH, YOGA
- relics (14): BING_BONG, BYRDPIP, FUR_COAT, PAELS_TOOTH, PAELS_WING, SEA_GLASS, TOUCH_OF_OROBAS, TOY_BOX, SONG_BOW, STORYTELLER, THUMBSCREW, TWINE, WHITTLING_KNIFE, WUPPY
- potions (4): FOUL_POTION, RADIANT_TINCTURE, CRYSTALLINE_EUPHORIA, PRECISION_POTION
- powers (24): BATTLEWORN_DUMMY_TIME_LIMIT_POWER, CRAB_RAGE_POWER, CRIMSON_MANTLE_POWER, HANG_POWER, HIBERNATE_POWER, INFERNO_POWER, MAYHEM_POWER, MONOLOGUE_POWER, NECRO_MASTERY_POWER, REFLECT_POWER, SURPRISE_POWER, TORIC_TOUGHNESS_POWER, AEONGLASS_DOMINION_POWER, AIM_POWER, AMNESIA_POWER, ENCORE_POWER, ENNUI_POWER, EXPLOSIVE_POWER, IMPALED_POWER, INSATIABLE_DOMINION_POWER, LOST_LUTE_POWER, QUIETUS_POWER, SIMPLETON_POWER, WUPPYS_LOYALTY_POWER

## Hand check sample

### card DASH [full]
- text: 'Gain {Block} Block.\nDeal {Damage} damage.'
- `WHEN on_play DO block 10/13 TO self`
- `WHEN on_play DO damage 10/13 TO one_enemy`
- verdict: TODO

### card STAMPEDE [full]
- text: 'At the end of your turn, {Power} random Attacks in your Hand are played against random enemies.'
- `WHEN turn_end DO autoplay->hand 0xCount TO cards OBJ attack|random`
- `WHEN on_play DO apply_power STAMPEDE_POWER 1 TO self`
- verdict: TODO

### power DEVOUR_LIFE_POWER [full]
- text: 'Whenever you play a Soul, Summon {Amount}.'
- `WHEN card_played<SOUL> DO summon 1xStacks TO self`
- verdict: TODO

### power NOXIOUS_FUMES_POWER [full]
- text: 'At the start of your turn, apply {Amount} Poison to ALL enemies.'
- `WHEN turn_start DO apply_power POISON_POWER 1xStacks TO all_enemies`
- verdict: TODO

### relic WHETSTONE [full]
- text: 'Upon pickup, Upgrade {Cards} random Attacks.'
- `WHEN pickup FREQ one_shot DO upgrade 2 TO cards OBJ attack|random`
- verdict: TODO

### potion ENERGY_POTION [full]
- text: 'Gain {Energy} energy.'
- `WHEN on_play DO energy 2 TO self`
- verdict: TODO

### card HIBERNATE [partial]
- text: 'This turn, your Frost grants ALL allies Block.\nChannel {Repeat} Frost.'
- `WHEN unknown FREQ this_turn DO unknown [UNKNOWN PART]`
- `WHEN on_play DO channel_orb 0 TO self ORB FROST_ORB`
- verdict: TODO

### potion ASHWATER [full]
- text: 'Exhaust any number of cards in your Hand.'
- `WHEN on_play DO exhaust->hand TO cards [UNKNOWN PART]`
- verdict: TODO

### card BLUDGEON [full]
- text: 'Deal {Damage} damage.'
- `WHEN on_play DO damage 32/42 TO one_enemy`
- verdict: TODO

### relic PERMAFROST [full]
- text: 'The first time you play a Power each combat, gain {Block} Block.'
- `WHEN card_played[power] FREQ once_per_combat DO block 7 TO self`
- verdict: TODO

### card SPIRIT_OF_ASH [full]
- text: 'Whenever you play an Ethereal card, gain {BlockOnExhaust} Block.'
- `WHEN card_played[ethereal] DO block 4/5 TO self`
- `WHEN on_play DO apply_power SPIRIT_OF_ASH_POWER 4/5 TO self`
- verdict: TODO

### relic PAELS_EYE [full]
- text: 'The first time each combat you end your turn without playing cards, Exhaust your Hand, and take an extra turn.'
- `WHEN turn_end FREQ once_per_combat IF no_cards_played DO exhaust ALL TO cards`
- `WHEN turn_end FREQ once_per_combat IF no_cards_played DO extra_turn TO self`
- verdict: TODO

### card MALAISE [full]
- text: 'Enemy loses X Strength. Apply X Weak.'
- `WHEN on_play DO apply_power STRENGTH_POWER -1xX TO one_enemy`
- `WHEN on_play DO apply_power WEAK_POWER 1xX TO one_enemy`
- `WHEN on_play DO apply_power STRENGTH_POWER 0/-1 TO one_enemy`
- `WHEN on_play DO apply_power WEAK_POWER 0/1 TO one_enemy`
- keywords: ['exhaust']
- verdict: TODO

### card BOLAS [full]
- text: 'Deal {Damage} damage.\nAt the start of your next turn, return this to your Hand.'
- `WHEN on_play DO damage 3/4 TO one_enemy`
- `WHEN turn_start FREQ next_turn DO select_to_hand=>hand 1 TO this_card`
- verdict: TODO

### relic MUSIC_BOX [full]
- text: 'Create an Ethereal copy of the first Attack you play each turn.'
- `WHEN card_played[attack] FREQ once_per_turn DO create_card->hand 1 TO cards OBJ ethereal|attack`
- verdict: TODO

### power SLUMBER_POWER [full]
- text: 'Awakens upon taking turns or losing HP {Amount} times.'
- `WHEN passive DO other`
- verdict: TODO

### power SIMPLETON_POWER [partial]
- text: 'At the end of your turn, play the {Amount} least expensive cards in your Hand.'
- `WHEN turn_end DO autoplay 0xCount TO cards`
- verdict: TODO

### power CALCIFY_POWER [full]
- text: "Osty's attacks deal {Amount} additional damage."
- `WHEN passive[attack] DO damage_mod 1xStacks TO self`
- verdict: TODO

### relic EMOTION_CHIP [full]
- text: 'If you lost HP during the previous turn, trigger the passive ability of all Orbs at the start of your turn.'
- `WHEN hp_lost IF lost_hp_this_turn DO other TO self`
- verdict: TODO

### relic HAPPY_FLOWER [full]
- text: 'Every {Turns} turns, gain {Energy} energy.'
- `WHEN turn_start FREQ every_n_turns(3) DO energy 1 TO self`
- verdict: TODO

### card ULTIMATE_STRIKE [full]
- text: 'Deal {Damage} damage.'
- `WHEN on_play DO damage 14/20 TO one_enemy`
- verdict: TODO

### card SHADOWMELD [full]
- text: 'Double your Block gain this turn.'
- `WHEN on_play FREQ this_turn DO block_mod x2 TO self FOR this_turn`
- verdict: TODO

### card SPUR [partial]
- text: 'Summon {Summon}.\nOsty heals {Heal} HP.'
- `WHEN on_play DO summon 3/5 TO self`
- `WHEN on_play DO heal 5/7 TO self`
- keywords: ['retain']
- verdict: TODO

### relic SAND_CASTLE [full]
- text: 'Upon pickup, Upgrade {Cards} random cards.'
- `WHEN pickup FREQ one_shot DO upgrade 6 TO cards OBJ random`
- verdict: TODO

### card LIFT [partial]
- text: 'Give another player {Block} Block.'
- `WHEN on_play DO block 0 TO ally [UNKNOWN PART]`
- verdict: TODO

### power STRETCH_POWER [full]
- text: 'The next time you gain Block from a card, gain an additional {Amount} Block.'
- `WHEN passive DO block 1xStacks TO self`
- verdict: TODO

### potion SKILL_POTION [full]
- text: "Choose 1 of 3 random Skill cards to add into your Hand. It's free to play this turn."
- `WHEN on_play DO create_card->hand 1 TO cards OBJ skill|random`
- `WHEN on_play FREQ this_turn DO cost_change =0 TO cards OBJ skill|random FOR this_turn`
- verdict: TODO

### power FREE_ATTACK_POWER [full]
- text: 'Your next {Amount} Attacks cost 0 energy.'
- `WHEN passive[attack] FREQ limited_uses(1xStacks) DO cost_change =0 TO cards FOR until_played`
- verdict: TODO

### card RUPTURE [full]
- text: 'Whenever you lose HP on your turn, gain {StrengthPower} Strength.'
- `WHEN hp_lost IF during_your_turn DO apply_power STRENGTH_POWER 1/2 TO self`
- `WHEN on_play DO apply_power RUPTURE_POWER 1/2 TO self`
- verdict: TODO

### relic CLAWS [full]
- text: 'Upon pickup, Transform up to {Cards} cards into Maul.'
- `WHEN pickup FREQ one_shot DO transform MAUL 6 TO cards`
- verdict: TODO

### card PROTECTOR [full]
- text: "Osty deals {CalculatedDamage} damage.\nDeals additional damage equal to Osty's Max HP."
- `WHEN on_play DO damage 10/15 TO one_enemy`
- `WHEN on_play DO damage equal-to TO one_enemy`
- verdict: TODO

### relic GOLDEN_PEARL [full]
- text: 'Upon pickup, gain {Gold} Gold.'
- `WHEN pickup FREQ one_shot DO gold 150 TO self`
- verdict: TODO

### relic VELVET_CHOKER [full]
- text: 'Gain {Energy} energy at the start of each turn. You cannot play more than {Cards} cards per turn.'
- `WHEN turn_start DO energy 1 TO self`
- `WHEN passive DO play_restriction 6 TO cards`
- verdict: TODO

### card CHO_FIRM [partial]
- text: 'Gain {Block} Block.\nIf you have an Arrow, gain Block an additional time.'
- `WHEN on_play DO block 0 TO self [UNKNOWN PART]`
- `WHEN on_play IF unknown DO unknown [UNKNOWN PART]`
- verdict: TODO

### card HAZE [full]
- text: 'Apply {PoisonPower} Poison and {WeakPower} Weak to ALL enemies.'
- `WHEN on_play DO apply_power POISON_POWER 4/6 TO all_enemies`
- `WHEN on_play DO apply_power WEAK_POWER 1/2 TO all_enemies`
- verdict: TODO

### power ARCHERY_POWER [full]
- text: 'At the start of your turn, gain {Amount} Aim.'
- `WHEN turn_start DO apply_power AIM_POWER 1xStacks TO self`
- verdict: TODO

### card PHOTON_CUT [full]
- text: 'Deal {Damage} damage.\nDraw {Cards} cards.\nPut 1 card from your Hand on top of your Draw Pile.'
- `WHEN on_play DO damage 10/13 TO one_enemy`
- `WHEN on_play DO draw 1/2 TO self`
- `WHEN on_play DO select_to_hand->hand=>draw 1 TO cards`
- verdict: TODO

### power FORBIDDEN_GRIMOIRE_POWER [full]
- text: 'At the end of combat, remove {Amount} cards from your Deck.'
- `WHEN combat_end DO remove_card->deck 1xStacks TO cards`
- verdict: TODO

### relic BOOMING_CONCH [full]
- text: 'At the start of Elite combats, draw {Cards} additional cards and gain {Energy} energy.'
- `WHEN combat_start IF elite_combat DO draw 2 TO self`
- `WHEN combat_start IF elite_combat DO energy 1 TO self`
- verdict: TODO

### card OUTRAGE [partial]
- text: "Deal {Damage} damage.\nAdd a copy of this card into EVERYONE'S Discard Pile."
- `WHEN on_play DO damage 0 TO one_enemy [UNKNOWN PART]`
- `WHEN unknown DO unknown [UNKNOWN PART]`
- verdict: TODO

