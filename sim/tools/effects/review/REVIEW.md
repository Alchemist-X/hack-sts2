# Review of the Silent review set (v0.111.0, descriptor v2)

Generated from `judgements.json` / `judgements_before.json` (procedure: `docs/effect-descriptors-2026-11-14.md`, section "Review").

## Set

658 items (`review_set.json`, `python3 sim/tools/effects/review_set.py`): cards 201, relics 265, potions 64, powers 128.

| kind | members (source -> count) |
|---|---|
| cards | ColorlessIds 53, CurseIds 18, EventIds 28, SilentIds 86, StatusIds 12, created_by 4 |
| relics | EventRelicPool 138, FallbackRelicPool 1, SharedRelicPool 118, SilentRelicPool 8 |
| potions | all 64 |
| powers | card 63, monster 45, potion 15, power 2, relic 3 |

Monsters scanned for powers: 71 (encounters of Glory 18, Hive 20, Overgrowth 22, Underdocks 20).
Excluded as MultiplayerOnly (CardPool.GetUnlockedCards drops them in single-player): BEACON_OF_HOPE, BELIEVE_IN_YOU, BLADE_SYMPHONY, CONCOCT, COORDINATE, FADE, FLANKING, GANG_UP, HUDDLE_UP, INTERCEPT, KNOCKDOWN, LIFT, MIMIC, RALLY, SNEAKY, TAG_TEAM, THE_BALL.

## Counts (right / incomplete / wrong)

| kind | n | before (0eba2f6 tables) | after (this branch) |
|---|---|---|---|
| cards | 201 | 145 / 36 / 20 | 198 / 3 / 0 |
| relics | 265 | 187 / 50 / 28 | 252 / 13 / 0 |
| potions | 64 | 45 / 10 / 9 | 62 / 2 / 0 |
| powers | 128 | 62 / 47 / 19 | 121 / 7 / 0 |
| all | 658 | 439 / 143 / 76 | 633 / 25 / 0 |

One reviewer, who also wrote the rule fixes: the after-numbers are measured on the set the rules were tuned on, not on a fresh sample (see the out-of-set check in the design note).

## Still incomplete (after)

| item | what is missing |
|---|---|
| card:DOWSING | count of ? rooms (5) missing |
| card:MAD_SCIENCE | variant card (menu of riders): one explicit unknown clause |
| card:STACK | upgraded '+3' Block not encoded |
| relic:ECTOPLASM | restriction encoded without what it restricts (gaining Gold) |
| relic:ETERNAL_FEATHER | 'for every 5 cards in your Deck' read as every_n(5) without the deck count |
| relic:FUR_COAT | 'Enemies in those rooms have 1 HP' is an unknown clause |
| relic:PAELS_FLESH | 'and every turn after that' missing |
| relic:PAELS_LEGION | Block filter and sleep 2 turns missing |
| relic:PAELS_WING | 'every 2 sacrifices' trigger is passive every_n without the sacrifice event |
| relic:POCKETWATCH | trigger / 3-card count imprecise |
| relic:SEA_GLASS | whole text is an unknown clause |
| relic:SILVER_CRUCIBLE | 'first 3 card rewards' / 'first chest is empty' limits missing |
| relic:SOZU | restriction encoded without what it restricts (obtaining potions) |
| relic:THE_BOOT | '4 or less' threshold missing |
| relic:TOUCH_OF_OROBAS | unknown clause (replace starter relic) |
| relic:TOY_BOX | 'left-most Wax Relic melts away' is an unknown clause |
| potion:FOUL_POTION | merchant alternative read as gold on use |
| potion:OROBIC_ACID | one card instead of an Attack, a Skill and a Power |
| power:ASLEEP_POWER | effect as other |
| power:CHAINS_OF_BINDING_POWER | first N cards drawn as once_per_turn |
| power:FLUTTER_POWER | 'deal attack damage N times to Stun it' count missing |
| power:PLOW_POWER | 'loses all its Strength' missing |
| power:SLUMBER_POWER | effect as other |
| power:SWIPE_POWER | 'the stolen card is returned' as other |
| power:TORIC_TOUGHNESS_POWER | Block amount is set by the card (placeholder unresolved, marked unknown) |

## Wrong before (first pass), all fixed

| item | what was false |
|---|---|
| card:ABUNDANCE | duplicate create_card clause (reads as 2 cards); power filter missing |
| card:ANOINTED | amount 1 for 'every Rare card'; kw retain is upgrade-only (scanner reads AddKeyword) |
| card:APOTHEOSIS | upgrade amount 1 for 'ALL your cards' |
| card:BEAT_DOWN | kw unplayable (scanner reads a HasKeyword check); autoplay amount missing |
| card:CATASTROPHE | kw unplayable (scanner reads a HasKeyword check) |
| card:DARK_SHACKLES | Strength loss scoped to self, text says the enemy |
| card:DEBT | lose_gold 0xCount, text says 10 Gold |
| card:DISCOVERY | duplicate create_card clause |
| card:FASTEN | immediate block on play; text is a modifier on Defend cards |
| card:HIDDEN_GEM | replay clause x3 (duplicates), amount missing; kw unplayable false |
| card:KNIFE_TRAP | spurious code-only upgrade clause |
| card:MAD_SCIENCE | variant card: union of all riders, Dexterity / energy_mod at combat_end false |
| card:NOSTALGIA | trigger on_play; text: the first Attack or Skill played each turn |
| card:PHANTOM_BLADES | 'Shivs gain Retain' decoded as retain on play (power card text read as on_play) |
| card:SCRAWL | draw 1; text: until your hand is full |
| card:SEEKER_STRIKE | choose-from-draw read as two create_card clauses |
| card:SPLASH | duplicate create_card clause |
| card:THE_BOMB | damage on play; text: at the end of 3 turns |
| card:TORIC_TOUGHNESS | second Block on play; text: start of the next 2 turns |
| card:WHISTLE | stun scoped to self |
| relic:ASTROLABE | upgrade amount 1; text upgrades the 3 transformed cards |
| relic:BIG_MUSHROOM | draw_mod +2; text: 2 fewer cards |
| relic:BRILLIANT_SCARF | cost_change 5; text: the 5th card each turn is free |
| relic:BURNING_STICKS | extra passive exhaust clause |
| relic:BYRDPIP | transform on pickup; text: gain the card Byrd Swoop |
| relic:DISTINGUISHED_CAPE | Apparition x2 (text: 2 curses and 3 Apparitions) |
| relic:DRIFTWOOD | spurious rest_mod clause |
| relic:ECTOPLASM | spurious lose_gold clause |
| relic:FUR_COAT | spurious heal clause |
| relic:HEFTY_TABLET | duplicate create_card clause for one chosen card |
| relic:IRON_CLUB | 'every 4 cards' lost: reads as draw on every card |
| relic:KALEIDOSCOPE | 2 cards to deck; text: 2 card rewards |
| relic:LEAD_PAPERWEIGHT | duplicate create_card clause |
| relic:LIZARD_TAIL | heal 50 flat; text: 50% of Max HP |
| relic:MEMBERSHIP_CARD | duplicate price_mod clause |
| relic:MYSTIC_LIGHTER | spurious passive enchant clause |
| relic:PAELS_CLAW | duplicate enchant clause |
| relic:PAELS_GROWTH | duplicate enchant clause |
| relic:PANDORAS_BOX | passive transform 1; text: transform ALL Strikes and Defends (pickup) |
| relic:ROYAL_STAMP | duplicate enchant clause |
| relic:SCROLL_BOXES | duplicate create_card clause |
| relic:SOZU | spurious gain_potion clause (text: can no longer obtain Potions) |
| relic:STONE_CALENDAR | 'at the end of turn 7' lost: reads as every turn |
| relic:SWORD_OF_STONE | transform cards; the relic itself transforms |
| relic:THE_BOOT | hp_loss_mod to self; text raises your low unblocked attack damage to 5 |
| relic:TOOLBOX | duplicate create_card clause |
| relic:TOY_BOX | spurious card_reward clause |
| relic:WHISPERING_EARRING | autoplay every turn start; text: first turn only |
| potion:ATTACK_POTION | duplicate create_card clause |
| potion:BLESSING_OF_THE_FORGE | upgrade amount 1; text: all cards in hand |
| potion:CLARITY | second draw on use; text: start of the next 3 turns |
| potion:COLORLESS_POTION | duplicate create_card clause |
| potion:ESSENCE_OF_DARKNESS | spurious orb_slot clause |
| potion:FAIRY_IN_A_BOTTLE | heal on use; text: heal 30% when you would die |
| potion:POWDERED_DEMISE | HP loss on use; text: at the end of each of the enemy's turns |
| potion:POWER_POTION | duplicate create_card clause |
| potion:SKILL_POTION | duplicate create_card clause |
| power:ANTICIPATE_POWER | temporary-stat power: spurious apply-to-enemy and power_applied clauses |
| power:AUTOMATION_POWER | 'every N cards' lost: energy per card drawn |
| power:BUFFER_POWER | prevent_death; text prevents HP loss |
| power:CLARITY_POWER | passive draw; text: at the start of the next N turns |
| power:CURIOUS_POWER | energy_mod; text: Powers cost less |
| power:CURL_UP_POWER | trigger card_played; text: upon first being hit |
| power:DARK_SHACKLES_POWER | temporary-stat power: spurious clauses |
| power:FASTEN_POWER | passive block; text: modifier on Defend cards |
| power:FEEDING_FRENZY_POWER | temporary-stat power: spurious clauses |
| power:FLEX_POTION_POWER | temporary-stat power: spurious clauses |
| power:HELICAL_DART_POWER | temporary-stat power: spurious clauses |
| power:PIERCING_WAIL_POWER | temporary-stat power: spurious clauses |
| power:RAMPART_POWER | Block scoped to all_enemies (the holder's ally gains it) |
| power:REPTILE_TRINKET_POWER | temporary-stat power: spurious clauses |
| power:SHACKLING_POTION_POWER | temporary-stat power: spurious clauses |
| power:SKITTISH_POWER | trigger attack_dealt; text: when this creature is hit |
| power:SLIPPERY_POWER | passive lose_hp 1; text caps HP loss at 1 |
| power:SPEED_POTION_POWER | temporary-stat power: spurious clauses |
| power:TORIC_TOUGHNESS_POWER | trigger block_event, amount 0; text: start of the next N turns |
