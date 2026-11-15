# Effect descriptors v0.111.0 — coverage report (generated)

| kind | ids | non-empty | full | partial | unparsed | empty (no text, no effect) | clauses | >6 clauses |
|---|---|---|---|---|---|---|---|---|
| cards | 717 | 596 | 524 | 58 | 1 | 134 | 1077 | 0 |
| relics | 314 | 299 | 295 | 7 | 0 | 12 | 367 | 0 |
| potions | 67 | 64 | 62 | 2 | 0 | 3 | 95 | 0 |
| powers | 284 | 244 | 234 | 9 | 1 | 40 | 308 | 0 |

## Code view vs text view

| kind | items with both views | effect sets equal | mean effect Jaccard | text effects matched in code | of those, same trigger | code-only clauses dropped |
|---|---|---|---|---|---|---|
| cards | 538 | 329 | 0.751 | 706 | 685 | 130 |
| relics | 286 | 196 | 0.733 | 255 | 204 | 111 |
| potions | 62 | 41 | 0.785 | 67 | 62 | 14 |
| powers | 198 | 143 | 0.767 | 170 | 130 | 69 |

## Unparsed (text present, no clause)

- cards (1): BEACON_OF_HOPE
- relics (0): —
- potions (0): —
- powers (1): DIE_FOR_YOU_POWER

## Partial

- cards (58): ACCELERANT, BEAT_INTO_SHAPE, BELIEVE_IN_YOU, BLADE_SYMPHONY, BLAZE, BYRDONIS_EGG, CACOPHONY, CHARGE, CONCOCT, CONSTELLATION, COORDINATE, DEATHS_DOOR, DEBILITATE, DEMONIC_SHIELD, DEPRECATED_CARD, DISMANTLE, DOUBLE_ENERGY, EIDOLON, ENERGY_SURGE, EXPECT_A_FIGHT, FADE, GANG_UP, GLIMPSE_BEYOND, HAMMER_TIME, HIBERNATE, HUDDLE_UP, IGNITION, IMITATION_LEARNING, INTERCEPT, KINGLY_PUNCH, KNOCKDOWN, LANTERN_KEY, LARGESSE, LEGION_OF_BONE, LIFT, MAD_SCIENCE, MIDNIGHT, MISERY, NECRO_MASTERY, ONE_FOR_ALL, OUTRAGE, PLOT, RALLY, RATTLE, REFLECT, SNEAKY, SOULBOUND, SPITE, SPOILS_MAP, SPUR, TAG_TEAM, TEAR_ASUNDER, THE_BALL, THE_SEALED_THRONE, TRANSFIGURE, TUTOR, UNDERWORLD, UPROAR
- relics (7): BING_BONG, FUR_COAT, PAELS_TOOTH, PAELS_WING, SEA_GLASS, TOUCH_OF_OROBAS, TOY_BOX
- potions (2): FOUL_POTION, RADIANT_TINCTURE
- powers (9): BATTLEWORN_DUMMY_TIME_LIMIT_POWER, CRIMSON_MANTLE_POWER, HANG_POWER, INFERNO_POWER, MAYHEM_POWER, MONOLOGUE_POWER, NECRO_MASTERY_POWER, REFLECT_POWER, SURPRISE_POWER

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

### power SUBROUTINE_POWER [full]
- text: 'Whenever you play a Power, gain {Amount} energy.'
- `WHEN card_played[power] DO energy 1xStacks TO self`
- verdict: TODO

### power DEMESNE_POWER [full]
- text: 'At the start of your turn, gain {Amount} energy and draw {Amount} additional cards.'
- `WHEN turn_start DO energy 1xStacks TO self`
- `WHEN turn_start DO draw 1xStacks TO self`
- verdict: TODO

### power HEX_POWER [full]
- text: 'While Spectral Knight is alive, ALL your cards are Ethereal.'
- `WHEN on_play DO afflict 1xStacks TO cards AFFLICTION HEXED FLAGS restore_on_remove|until_applier_dies FOR until_other`
- `WHEN card_created DO afflict 1xStacks TO cards AFFLICTION HEXED FLAGS until_applier_dies`
- `WHEN passive DO add_keyword TO cards OBJ ethereal AFFLICTION HEXED FLAGS until_applier_dies`
- verdict: TODO

### card HIBERNATE [partial]
- text: 'This turn, your Frost grants ALL allies Block.\nChannel {Repeat} Frost.'
- `WHEN unknown FREQ this_turn DO unknown [UNKNOWN PART]`
- `WHEN on_play DO channel_orb 0 TO self ORB FROST_ORB`
- verdict: TODO

### power FREE_ATTACK_POWER [full]
- text: 'Your next {Amount} Attacks cost 0 energy.'
- `WHEN passive[attack] FREQ limited_uses(1xStacks) DO cost_change =0 TO cards FOR until_played`
- verdict: TODO

### card BLUDGEON [full]
- text: 'Deal {Damage} damage.'
- `WHEN on_play DO damage 32/42 TO one_enemy`
- verdict: TODO

### potion DROPLET_OF_PRECOGNITION [full]
- text: 'Choose a card in your Draw Pile and add it into your Hand.'
- `WHEN on_play DO select_to_hand->draw=>hand 1 TO cards`
- verdict: TODO

### card SPIRIT_OF_ASH [full]
- text: 'Whenever you play an Ethereal card, gain {BlockOnExhaust} Block.'
- `WHEN card_played[ethereal] DO block 4/5 TO self`
- `WHEN on_play DO apply_power SPIRIT_OF_ASH_POWER 4/5 TO self`
- verdict: TODO

### potion AMBERGRIS [full]
- text: 'Heal for {HealPercent}% of your Max HP. If used in combat, take an extra turn.'
- `WHEN on_play DO heal 50% TO self`
- `WHEN on_play IF in_combat DO extra_turn TO self`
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

### relic UNSETTLING_LAMP [full]
- text: 'Each combat, the first time you play a card that Debuffs an enemy, double its effect.'
- `WHEN card_played[debuff_card] FREQ once_per_combat DO double TO self`
- verdict: TODO

### power SHADOW_STEP_POWER [full]
- text: 'For the next {Amount} turns after this one, Attacks deal double damage.'
- `WHEN passive[attack] FREQ next_n_turns DO damage_mod x2 TO self FOR n_turns`
- `WHEN turn_start DO apply_power DOUBLE_DAMAGE_POWER 1xStacks TO self`
- verdict: TODO

### relic PERMAFROST [full]
- text: 'The first time you play a Power each combat, gain {Block} Block.'
- `WHEN card_played[power] FREQ once_per_combat DO block 7 TO self`
- verdict: TODO

### relic SCREAMING_FLAGON [full]
- text: 'If you end your turn with no cards in your Hand, deal {Damage} damage to ALL enemies.'
- `WHEN turn_end IF hand_empty DO damage 20 TO all_enemies FLAGS unpowered`
- verdict: TODO

### card ULTIMATE_STRIKE [full]
- text: 'Deal {Damage} damage.'
- `WHEN on_play DO damage 14/20 TO one_enemy`
- verdict: TODO

### card SHADOWMELD [full]
- text: 'Double your Block gain this turn.'
- `WHEN on_play FREQ this_turn DO block_mod x2 TO self FOR this_turn`
- `WHEN on_play DO apply_power SHADOWMELD_POWER 1 TO self`
- verdict: TODO

### card SPUR [partial]
- text: 'Summon {Summon}.\nOsty heals {Heal} HP.'
- `WHEN on_play DO summon 3/5 TO self`
- `WHEN on_play DO heal 5/7 TO self`
- keywords: ['retain']
- verdict: TODO

### potion SHIP_IN_A_BOTTLE [full]
- text: 'Gain {Block} Block. Next turn, gain {Block} Block.'
- `WHEN on_play DO block 10 TO self`
- `WHEN turn_start FREQ next_turn DO block 10 TO self`
- `WHEN on_play DO apply_power BLOCK_NEXT_TURN_POWER 10 TO self`
- verdict: TODO

### card LIFT [partial]
- text: 'Give another player {Block} Block.'
- `WHEN on_play DO block 0 TO ally [UNKNOWN PART]`
- verdict: TODO

### power PAINFUL_STABS_POWER [full]
- text: 'Shuffle {Amount} Wounds into your Discard Pile each time you receive unblocked attack damage.'
- `WHEN attack_dealt IF unblocked DO create_card WOUND->discard 1xStacks TO cards FLAGS powered_attacks`
- verdict: TODO

### power VEILPIERCER_POWER [full]
- text: 'The next {Amount} Ethereal cards you play cost 0.'
- `WHEN passive[ethereal] FREQ limited_uses(1xStacks) DO cost_change =0 TO cards FOR until_played`
- verdict: TODO

### card RUPTURE [full]
- text: 'Whenever you lose HP on your turn, gain {StrengthPower} Strength.'
- `WHEN hp_lost IF during_your_turn DO apply_power STRENGTH_POWER 1/2 TO self`
- `WHEN on_play DO apply_power RUPTURE_POWER 1/2 TO self`
- verdict: TODO

### relic ODDLY_SMOOTH_STONE [full]
- text: 'Start each combat with {DexterityPower} Dexterity.'
- `WHEN combat_start DO apply_power DEXTERITY_POWER 1 TO self`
- verdict: TODO

### card PROTECTOR [full]
- text: "Osty deals {CalculatedDamage} damage.\nDeals additional damage equal to Osty's Max HP."
- `WHEN on_play DO damage 10/15 TO one_enemy`
- `WHEN on_play DO damage equal-to TO one_enemy`
- verdict: TODO

### relic RUINED_HELMET [full]
- text: 'The first time you gain Strength each combat, double the amount gained.'
- `WHEN power_applied<STRENGTH_POWER> FREQ once_per_combat DO double STRENGTH_POWER TO self`
- verdict: TODO

### power CRUELTY_POWER [full]
- text: 'Vulnerable enemies take an additional {Amount}% damage.'
- `WHEN passive IF enemy_has_vulnerable DO damage_mod 1%xStacks TO all_enemies`
- verdict: TODO

### relic BELT_BUCKLE [full]
- text: 'While you have no Potions, you have {DexterityPower} additional Dexterity.'
- `WHEN passive IF no_potions DO apply_power DEXTERITY_POWER 2 TO self`
- verdict: TODO

### card HAZE [full]
- text: 'Apply {PoisonPower} Poison and {WeakPower} Weak to ALL enemies.'
- `WHEN on_play DO apply_power POISON_POWER 4/6 TO all_enemies`
- `WHEN on_play DO apply_power WEAK_POWER 1/2 TO all_enemies`
- verdict: TODO

### card PHOTON_CUT [full]
- text: 'Deal {Damage} damage.\nDraw {Cards} cards.\nPut 1 card from your Hand on top of your Draw Pile.'
- `WHEN on_play DO damage 10/13 TO one_enemy`
- `WHEN on_play DO draw 1/2 TO self`
- `WHEN on_play DO select_to_hand->hand=>draw 1 TO cards`
- verdict: TODO

### power TRASH_TO_TREASURE_POWER [full]
- text: 'Whenever you create a Status, Channel {Amount} random Orbs.'
- `WHEN card_created[status] DO channel_orb 1xStacks TO self OBJ random`
- verdict: TODO

### relic MEAT_ON_THE_BONE [full]
- text: 'If your HP is at or below {HpThreshold}% at the end of combat, heal {Heal} HP.'
- `WHEN combat_end IF hp_at_or_below_pct(50) DO heal 12 TO self`
- verdict: TODO

### card OUTRAGE [partial]
- text: "Deal {Damage} damage.\nAdd a copy of this card into EVERYONE'S Discard Pile."
- `WHEN on_play DO damage 0 TO one_enemy [UNKNOWN PART]`
- `WHEN unknown DO unknown [UNKNOWN PART]`
- verdict: TODO

### potion SPEED_POTION [full]
- text: 'Gain {DexterityPower} Dexterity. At the end of your turn, lose {DexterityPower} Dexterity.'
- `WHEN on_play DO apply_power DEXTERITY_POWER 5 TO self`
- `WHEN turn_end DO apply_power DEXTERITY_POWER -5 TO self`
- `WHEN on_play DO apply_power SPEED_POTION_POWER 5 TO self`
- verdict: TODO

### relic UNCEASING_TOP [full]
- text: 'Whenever you have no cards in Hand during your turn, draw a card.'
- `WHEN hand_empty IF hand_empty DO draw 1 TO self`
- verdict: TODO

### card I_AM_INVINCIBLE [full]
- text: 'Gain {Block} Block.\nAt the end of your turn, if this is on top of your Draw Pile, play it.'
- `WHEN on_play DO block 10/13 TO self`
- `WHEN turn_end IF unknown DO autoplay->draw TO cards [UNKNOWN PART]`
- verdict: TODO

### card DEMONIC_SHIELD [partial]
- text: 'Lose {HpLoss} HP.\nGive another player Block equal to your Block.'
- `WHEN on_play DO lose_hp 0 TO self [UNKNOWN PART]`
- `WHEN on_play DO block equal-to(current_block) TO self`
- verdict: TODO

### card SEVEN_STARS [full]
- text: 'Deal {Damage} damage to ALL enemies {Repeat} times.'
- `WHEN on_play DO damage 7 x7 TO all_enemies`
- verdict: TODO

