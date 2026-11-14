# Effect descriptors v0.111.0 — coverage report (generated)

| kind | ids | non-empty | full | partial | unparsed | empty (no text, no effect) | clauses | >6 clauses |
|---|---|---|---|---|---|---|---|---|
| cards | 596 | 586 | 487 | 86 | 10 | 13 | 991 | 1 |
| relics | 297 | 294 | 281 | 16 | 0 | 0 | 367 | 0 |
| potions | 64 | 64 | 58 | 6 | 0 | 0 | 89 | 0 |
| powers | 243 | 241 | 223 | 18 | 2 | 0 | 295 | 0 |

## Code view vs text view

| kind | items with both views | effect sets equal | mean effect Jaccard | text effects matched in code | of those, same trigger | code-only clauses dropped |
|---|---|---|---|---|---|---|
| cards | 526 | 336 | 0.772 | 694 | 671 | 121 |
| relics | 275 | 181 | 0.714 | 242 | 194 | 113 |
| potions | 60 | 39 | 0.783 | 68 | 65 | 14 |
| powers | 189 | 133 | 0.741 | 155 | 117 | 72 |

## Unparsed (text present, no clause)

- cards (10): BEACON_OF_HOPE, BLADE_SYMPHONY, FLANKING, GLIMPSE_BEYOND, HAMMER_TIME, IGNITION, LARGESSE, SOULBOUND, TUTOR, UNDERWORLD
- relics (0): —
- potions (0): —
- powers (2): HIBERNATE_POWER, SEEKING_EDGE_POWER

## Partial

- cards (86): ACCELERANT, ASHEN_STRIKE, BEAT_INTO_SHAPE, BELIEVE_IN_YOU, BLAZE, BULLY, BYRDONIS_EGG, CACOPHONY, CALL_OF_THE_VOID, CHARGE, CONCOCT, CONSTELLATION, CONVERGENCE, COORDINATE, CRESCENT_SPEAR, DARK_EMBRACE, DEATH_MARCH, DEBILITATE, DELAY, DEMONIC_SHIELD, DEPRECATED_CARD, DOUBLE_ENERGY, DUAL_WIELD, ECHOING_SLASH, ENERGY_SURGE, EVIL_EYE, EXPECT_A_FIGHT, EXPOSE, FADE, FAN_OF_KNIVES, FERAL, FRANTIC_ESCAPE, GANG_UP, GUILTY, HAND_TRICK, HEAVENLY_DRILL, HEIRLOOM_HAMMER, HIBERNATE, HIGH_FIVE, HUDDLE_UP, IMITATION_LEARNING, INTERCEPT, KINGLY_PUNCH, KNOCKDOWN, LANTERN_KEY, LEGION_OF_BONE, LIFT, MAD_SCIENCE, MEMENTO_MORI, METAMORPHOSIS, MIDNIGHT, MISERY, MURDER, NECRO_MASTERY, NIGHTMARE, OMNISLICE, ONE_FOR_ALL, ORBIT, OUTBREAK, OUTRAGE, PERFECTED_STRIKE, PLOT, PRECISE_CUT, PROTECTOR, RALLY, RATTLE, REFLECT, REND, SCULPTING_STRIKE, SNEAKY, SOUL_STORM, SPITE, SPOILS_MAP, SPUR, SQUEEZE, SUBROUTINE, SUPERMASSIVE, TAG_TEAM, TEAR_ASUNDER, TESLA_COIL, THE_BALL, THE_SEALED_THRONE, TRANSFIGURE, UNLEASH, UPROAR, VOID_FORM
- relics (16): BING_BONG, BYRDPIP, FUR_COAT, GHOST_SEED, GOLDEN_COMPASS, JUZU_BRACELET, MAW_BANK, PAELS_TOOTH, PUMPKIN_CANDLE, SEA_GLASS, SILVER_CRUCIBLE, TOUCH_OF_OROBAS, TOY_BOX, TRI_BOOMERANG, WHISPERING_EARRING, WINGED_BOOTS
- potions (6): FAIRY_IN_A_BOTTLE, FORTIFIER, FOUL_POTION, OROBIC_ACID, RADIANT_TINCTURE, TOUCH_OF_INSANITY
- powers (18): BATTLEWORN_DUMMY_TIME_LIMIT_POWER, CRAB_RAGE_POWER, CRIMSON_MANTLE_POWER, HANG_POWER, HARD_TO_KILL_POWER, INFERNO_POWER, INTANGIBLE_POWER, MAYHEM_POWER, MONOLOGUE_POWER, NECRO_MASTERY_POWER, NEMESIS_POWER, PLATING_POWER, RADIANCE_POWER, REFLECT_POWER, SURPRISE_POWER, SURROUNDED_POWER, THE_BOMB_POWER, TORIC_TOUGHNESS_POWER

## Hand check sample

### card DASH [full]
- text: 'Gain {Block} Block.\nDeal {Damage} damage.'
- `WHEN on_play DO block 10/13 TO self`
- `WHEN on_play DO damage 10/13 TO one_enemy`
- verdict: TODO

### card STAMPEDE [full]
- text: 'At the end of your turn, {Power} random Attacks in your Hand are played against random enemies.'
- `WHEN turn_end DO autoplay 0xCount TO cards`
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
- `WHEN passive IF other DO afflict TO cards`
- verdict: TODO

### card HIBERNATE [partial]
- text: 'This turn, your Frost grants ALL allies Block.\nChannel {Repeat} Frost.'
- `WHEN on_play DO channel_orb TO self`
- verdict: TODO

### power FREE_ATTACK_POWER [full]
- text: 'Your next {Amount} Attacks cost 0 energy.'
- `WHEN passive DO cost_change TO cards`
- verdict: TODO

### card BLUDGEON [full]
- text: 'Deal {Damage} damage.'
- `WHEN on_play DO damage 32/42 TO one_enemy`
- verdict: TODO

### potion DROPLET_OF_PRECOGNITION [full]
- text: 'Choose a card in your Draw Pile and add it into your Hand.'
- `WHEN on_play DO select_to_hand->hand 1 TO cards`
- verdict: TODO

### card SPIRIT_OF_ASH [full]
- text: 'Whenever you play an Ethereal card, gain {BlockOnExhaust} Block.'
- `WHEN card_played[ethereal] DO block 4/5 TO self`
- `WHEN on_play DO apply_power SPIRIT_OF_ASH_POWER 4/5 TO self`
- verdict: TODO

### potion AMBERGRIS [full]
- text: 'Heal for {HealPercent}% of your Max HP. If used in combat, take an extra turn.'
- `WHEN on_play DO heal 50% TO self`
- `WHEN on_play IF other DO extra_turn TO self`
- verdict: TODO

### card MALAISE [full]
- text: 'Enemy loses X Strength. Apply X Weak.'
- `WHEN on_play DO apply_power STRENGTH_POWER -1xX TO one_enemy`
- `WHEN on_play DO apply_power WEAK_POWER 1xX TO one_enemy`
- keywords: ['exhaust']
- verdict: TODO

### card BOLAS [full]
- text: 'Deal {Damage} damage.\nAt the start of your next turn, return this to your Hand.'
- `WHEN on_play DO damage 3/4 TO one_enemy`
- `WHEN turn_start FREQ next_turn DO select_to_hand->hand 1 TO cards`
- verdict: TODO

### relic UNSETTLING_LAMP [full]
- text: 'Each combat, the first time you play a card that Debuffs an enemy, double its effect.'
- `WHEN card_played FREQ once_per_combat DO double TO self`
- verdict: TODO

### power SHADOW_STEP_POWER [full]
- text: 'For the next {Amount} turns after this one, Attacks deal double damage.'
- `WHEN passive DO damage_mod TO self`
- verdict: TODO

### relic PERMAFROST [full]
- text: 'The first time you play a Power each combat, gain {Block} Block.'
- `WHEN card_played[power] FREQ once_per_combat DO block 7 TO self`
- verdict: TODO

### relic SCREAMING_FLAGON [full]
- text: 'If you end your turn with no cards in your Hand, deal {Damage} damage to ALL enemies.'
- `WHEN turn_end IF hand_empty DO damage 20 TO all_enemies`
- verdict: TODO

### card ULTIMATE_STRIKE [full]
- text: 'Deal {Damage} damage.'
- `WHEN on_play DO damage 14/20 TO one_enemy`
- verdict: TODO

### card SHADOWMELD [full]
- text: 'Double your Block gain this turn.'
- `WHEN on_play FREQ this_turn DO block x2 TO self`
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
- verdict: TODO

### card LIFT [partial]
- text: 'Give another player {Block} Block.'
- `WHEN on_play DO block 0 TO ally`
- verdict: TODO

### power PAINFUL_STABS_POWER [full]
- text: 'Shuffle {Amount} Wounds into your Discard Pile each time you receive unblocked attack damage.'
- `WHEN attack_dealt IF unblocked DO create_card WOUND->discard 1xStacks TO cards`
- verdict: TODO

### power VEILPIERCER_POWER [full]
- text: 'The next {Amount} Ethereal cards you play cost 0.'
- `WHEN passive DO cost_change TO cards`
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

### card PROTECTOR [partial]
- text: "Osty deals {CalculatedDamage} damage.\nDeals additional damage equal to Osty's Max HP."
- `WHEN on_play DO damage 0 TO one_enemy`
- `WHEN on_play DO damage equal-to TO one_enemy`
- verdict: TODO

### relic RUINED_HELMET [full]
- text: 'The first time you gain Strength each combat, double the amount gained.'
- `WHEN passive FREQ once_per_combat DO double TO self`
- verdict: TODO

### power CRUELTY_POWER [full]
- text: 'Vulnerable enemies take an additional {Amount}% damage.'
- `WHEN passive IF enemy_has_vulnerable DO damage_mod 1xStacks TO all_enemies`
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
- `WHEN on_play DO select_to_hand->draw 1 TO cards`
- verdict: TODO

### power TRASH_TO_TREASURE_POWER [full]
- text: 'Whenever you create a Status, Channel {Amount} random Orbs.'
- `WHEN card_created[status] DO channel_orb 0xCount TO self`
- verdict: TODO

### relic MEAT_ON_THE_BONE [full]
- text: 'If your HP is at or below {HpThreshold}% at the end of combat, heal {Heal} HP.'
- `WHEN combat_end IF hp_at_or_below_pct(50) DO heal 12 TO self`
- verdict: TODO

### card OUTRAGE [partial]
- text: "Deal {Damage} damage.\nAdd a copy of this card into EVERYONE'S Discard Pile."
- `WHEN on_play DO damage 0 TO one_enemy`
- verdict: TODO

### potion SPEED_POTION [full]
- text: 'Gain {DexterityPower} Dexterity. At the end of your turn, lose {DexterityPower} Dexterity.'
- `WHEN on_play DO apply_power DEXTERITY_POWER 5 TO self`
- `WHEN turn_end DO apply_power DEXTERITY_POWER -5 TO self`
- verdict: TODO

### relic UNCEASING_TOP [full]
- text: 'Whenever you have no cards in Hand during your turn, draw a card.'
- `WHEN hand_empty IF hand_empty DO draw 1 TO self`
- verdict: TODO

### card I_AM_INVINCIBLE [full]
- text: 'Gain {Block} Block.\nAt the end of your turn, if this is on top of your Draw Pile, play it.'
- `WHEN on_play DO block 10/13 TO self`
- `WHEN turn_end IF other DO autoplay TO cards`
- verdict: TODO

### card DEMONIC_SHIELD [partial]
- text: 'Lose {HpLoss} HP.\nGive another player Block equal to your Block.'
- `WHEN on_play DO lose_hp 0 TO self`
- `WHEN on_play DO block equal-to TO self`
- verdict: TODO

### card SEVEN_STARS [full]
- text: 'Deal {Damage} damage to ALL enemies {Repeat} times.'
- `WHEN on_play DO damage 7 x7 TO all_enemies`
- verdict: TODO

