# Effect descriptors for cards, relics, potions and powers (2026-11-14)

Branch `model/effects-v1` (base 06a2c25, game v0.111.0). Descriptor v3 since the strict pass after the independent
audit (section "Descriptor v3"; 658 Silent-set items under the auditor's standard: 552 right / 106 incomplete / 0
wrong). Descriptor v2 (section "Review") was judged leniently by its own author; the audit showed it. Generator:
`sim/tools/effects/` (README there). Tables: `sim/tools/effects/out/v0.111.0/`. Not wired into the model yet (that is
a later step; `model.py` untouched).

## Why

Today a relic is only an id embedding, a power an id plus its amount, a card an id plus numbers. Nothing says what an
effect does or when it fires, so every effect must be rediscovered from reward, rare items never get enough samples,
and every game update arrives as blank ids. A descriptor shared across content ("at the start of combat, gain Block")
lets what is learned for Anchor transfer to Fake Anchor, to a new v0.113.0 relic, or to a Power card's text.

Information rule: the descriptor only encodes what the item's text says (trigger, effect, amount, target, condition,
limit). Code is used to read the text's numbers exactly and to confirm effects; a code-derived clause that the text
does not support is dropped (counted in the report), except when an item has no text at all.

## Sources and how they are combined

1. **Code view** (`code_effects.py`): each overridden hook of the item's class (and its in-tree base classes) maps
   to a trigger (`AfterCardDiscarded` -> `card_discarded`, `AfterSideTurnStart` with `TurnNumber <= 1` ->
   `combat_start`, `AfterRoomEntered` + `RestSiteRoom` -> `rest_site`, ...); every `XxxCmd.Method(...)` the hook
   issues (private helpers inlined two levels) maps to an effect with its target (`Owner` -> self, `target` -> one
   enemy, loop over hittable enemies -> all, `NextItem` -> random), its power id, created card id and pile, and its
   amount from the `CanonicalVars` table plus the `OnUpgrade` deltas (base and upgraded). Return-value hooks
   (`ModifyMaxEnergy`, `ModifyDamageMultiplicative`, `ModifyMerchantPrice`, ...) are effects by themselves. A Power
   card that applies its own power (not a generic status) inherits that power's code clauses.
2. **Text view** (`text_effects.py`): the English `description_template` (powers: `smart_template`) is rendered
   (`{X:plural:..}`, `{IfUpgraded:..}`, energy / star icons, `{X:diff()}` -> `{X}`), split into sentences, and
   matched against ordered phrase rules for the trigger ("At the start of each combat", "Every time you play
   {Cards} Attacks", "Upon pickup", ...), the frequency ("the first time ... each combat", "every N", "next turn",
   "this turn"), the condition ("if the enemy has Poison", "at or below {X}%", "without Block", ...), and the effects
   ("Deal N damage [to ALL enemies | to a random enemy] [N times]", "Apply N <Power title>", "Add N <Card title>
   into your Hand", ...). Power and card titles come from the same knowledge release, so `Weak` -> `WEAK_POWER`,
   `Shivs` -> `SHIV` (ambiguous titles such as the five "Strike" cards name no card). Placeholders resolve through the
   same var table as the code view, so `{PoisonPower}` on Deadly Poison reads 5 / 7.
3. **Merge**: each text clause is paired with the code clause of the same effect (same power if both name one,
   same trigger preferred). Text decides trigger, condition, frequency and filters when it names them; code supplies
   amounts, scope and ids; text fills what code missed. Unmatched code clauses are dropped unless the item has no
   text, the text could not be fully parsed and the clause's trigger appears in the text, or it is a Power card's
   "apply my power" clause. Sly cards get `on_discard_self -> autoplay` (keyword, not in the text template).
4. **Overrides** (`overrides.json`, 12 reviewed entries): texts with no parseable verb (Accelerant, Cruelty,
   Debilitate, Fan of Knives, Confused, Thievery, Escape Artist, Minion, Lord's Parasol) and the three relics that
   do nothing. Each entry carries a `why`.

## Layout (one int32 row per vocab id; 394 columns in v3 = the 349 v2 columns unchanged + 45 appended (section "Descriptor v3"); v2 = the 303 v1 columns + 46; rows 0 and 1 are zero)

Item block (5): `has_def`, `has_text`, `parse_status` (0 empty, 1 unparsed, 2 partial, 3 full), `n_clauses`,
`n_dropped` (clauses beyond 6; one card).

Clause block, 6 clauses x 18 columns (`c{k}.{field}`, zero when unused):

| field | meaning |
|---|---|
| `trigger` | 37 values: `on_play` (card played / potion used), `on_draw_self`, `on_discard_self`, `on_exhaust_self`, `turn_end_in_hand`, `turn_start`, `turn_end`, `combat_start`, `combat_end`, `card_played`, `card_discarded`, `card_exhausted`, `card_drawn`, `attack_dealt`, `attacked`, `hp_lost`, `enemy_killed`, `shuffle`, `card_gained`, `potion_used`, `rest_site`, `shop`, `rewards`, `map`, `pickup`, `passive`, `power_applied`, `block_event`, `resource_spent`, `would_die`, `card_created`, `hand_empty`, `orb_event`, `gold_gained`, `room_entered`, `death_self` |
| `trig_filter` | card filter of the trigger / modifier: any, attack, skill, power, status, curse, shiv, strike, zero_cost, upgraded, ethereal, retained, ... (17) |
| `trig_n` | the N of "your 2nd turn" |
| `freq`, `freq_n` | none, once_per_turn, once_per_combat, every_n (N), one_shot, first_n_turns, limited_uses, next_n_combats, this_turn, next_turn, nth_turn, every_n_turns, every_other_combat, per_count (14) |
| `cond`, `cond_n` | 36 values: enemy_intends_attack, hp_at_or_below_pct (N), hand_empty, no_block, block_at_least (N), discarded_this_turn, no_attacks_played, few_cards_played, unblocked, elite_combat, boss_combat, kills, enemy_has_poison / vulnerable / weak / doom / debuff, cost_at_least (N), draw_pile_empty, lost_hp_this_turn, no_potions, energy_unspent, in_exhaust_pile, in_hand, orb, stance, osty_alive, during_your_turn, ..., other |
| `effect` | 60 values: damage, block, draw, energy, stars, heal, max_hp, lose_hp, lose_max_hp, gold, lose_gold, apply_power, remove_power, create_card, upgrade, transform, remove_card, enchant, afflict, discard, exhaust, retain, select_to_hand, shuffle_into_draw, autoplay, gain_potion, potion_slot, gain_relic, card_reward, cost_change, channel_orb, evoke_orb, orb_slot, summon, forge, stun, kill, damage_mod, block_mod, draw_mod, energy_mod, retain_block, extra_turn, prevent_death, price_mod, reward_mod, rest_mod, map_mod, gold_mod, hp_loss_mod, replay, add_curse, end_turn, x_mod, lose_energy, double, play_restriction, power_mod, other |
| `scope` | self, one_enemy, all_enemies, random_enemy, everyone, attacker, ally, cards |
| `power_id` | powers-vocab id of the status applied / modified (0 none) |
| `family` | 26: poison, weak, vulnerable, frail, strength, dexterity, vigor, thorns, artifact, intangible, plating, regen, focus, doom, buffer, ritual, confused, block/energy/draw next turn, ..., other_buff, other_debuff |
| `card_id` | cards-vocab id of the created card (Shiv, Wound, Debris, ...) |
| `pile` | hand, draw, discard, deck, exhaust, reward |
| `amount`, `amount_upg` | base and upgraded value (signed: "lose 1 Dexterity" = -1) |
| `amount_kind` | flat, per_stack (x the power's amount), percent, x_cost, per_count, equal_to, times |
| `repeat` | hits / times (-1 = X times) |
| `source` | bits: 1 code, 2 text, 4 override, 8 inherited from the applied power |

Summary block (190 multi-hot): `trig:*` (36), `eff:*` (59), `cond:*` (35), `fam:*` (25), `scope:*` (8), `freq:*` (13),
`slot:*` (combat, rest_site, shop, rewards, map, events, pickup: where a relic matters), `kw:*` (exhaust, ethereal,
innate, retain, sly, unplayable, eternal; cards).

Second table `<kind>_text.json`: 64 floats per id. Hashed word uni- and bigrams of the rendered English text
(numbers and placeholders -> `num`, stop words out), weight 1 + log tf, each term mapped through a fixed Gaussian
vector seeded by the term's SHA-256, L2-normalised. Chosen over TF-IDF+SVD because it is version-stable: a term
contributes the same vector in v0.111.0 and v0.113.0, so a trained residual does not drift when the corpus changes;
no downloaded model, no server time. It is a fallback signal for what the rules do not capture (e.g. "Sovereign
Blade", "Osty"); expect it to matter less than the structured columns.

Appended in v2 (after `kw:eternal`, column 302; no v1 column moved, a test pins it):

| columns | meaning |
|---|---|
| `c{k}.count_of` (6) | what a `per_count` / `equal_to` amount counts: cards_in_hand, other_cards_in_hand, skills_in_hand, attacks_played_this_turn, cards_discarded_this_turn, cards_drawn_this_combat, cards_in_draw_pile / discard / exhaust pile, current_block, poison_on_enemies, debuffs_on_enemy, enemies_killed, turn_number, damage_dealt, orb_slots, doom_on_enemy, ... (`COUNTS`) |
| `c{k}.filter_mask` (6) | every value of the trigger / modifier card filter as bits (bit i = `CARD_FILTERS[i]`): "an Attack, Skill, and Power" = 3 bits; `trig_filter` keeps the first value |
| `c{k}.unknown` (6) | 1 = a part of this clause is not decoded (an `unknown` effect or condition, or an unresolved placeholder amount) |
| `kw_upg:*` (7) | the upgraded card's keywords (Afterimage+ is Innate, Apparition+ loses Ethereal) |
| summary v2 (21) | multi-hot of the enum members appended in v2 |

Enum members appended in v2: trigger `unknown`; effect `unknown`, `hit_all`, `die`; filters `defend`, `enchanted`,
`debuff_card`, `rare`, `common`, `colorless`, `from_hand`; freq `next_n_turns`, `after_n_turns`, `after_n_combats`,
`every_n_combats`; conditions `unknown`, `drew_card_type`, `no_card_type_in_hand`, `all_hand_card_type`, `in_combat`,
`no_damage_taken`, `blocked_fully`, `block_broken`, `from_behind`, `holder_ally_alive`, `hp_at_or_below`,
`no_gold_spent_shop`, `first_hit_this_turn`; amount kinds `all`, `until_full`, `percent_stack`. Conventions: an
upgrade-only clause has `amount = 0`, `amount_upg = N` (Knife Trap+ upgrades the Shivs); a `per_count` clause next
to a flat one of the same effect is "base + N per counted thing" (Memento Mori 9 + 4 per discard); `next_n_turns` /
`after_n_turns` with `freq_n = 0` on a power means "the power's stacks".

## Descriptor v3 (2026-11-14, after the independent audit)

Why: the independent audit of the v2 tables (`review/audit_2026-11-14.json`, fresh samples) judged 44 right / 15
incomplete / 1 wrong of 60 Silent-set items and 13 / 20 / 7 of 40 other items, against the v2 self-review's 58 / 2 / 0
on the same 60: the self-review had accepted missing detail as right. v3 fixes every wrong item by a general rule,
appends the columns the audit's "schema limit" items needed, and re-judges all 658 Silent-set items under the
auditor's standard (right = every element of the text that changes what the item does is encoded; incomplete =
something missing, nothing false; wrong = anything false).

Rules for the audit's wrong items (each with a unit test, `tests/test_effects.py` class `V3Rules`), and what a search
of the whole vocabulary (all four kinds, 1,200 ids) found with the same pattern:

| # | rule | items (whole vocabulary) |
|---|---|---|
| 1 | "Costs N less energy for each ..." (a sentence starting "Costs", "this card's cost", "the cost of this card") is a standing property of the card: trigger `passive`, scope `this_card` (new); counts `cards_exhausted_this_combat`, `ethereal_cards_played_this_combat` (new) | 12: Pinpoint, Stomp, Midnight, Banshee's Cry, Flatten, Frantic Escape, Kingly Kick, Melancholy, Modded, Momentum Strike, Rocket Punch (also `until_played`), Up My Sleeve |
| 2 | text scope of a gain / lose verb comes from its own clause ("gain 2 Strength and ALL enemies gain 1"); the code scanner reads a target list filled from the opponents as all enemies; "Whenever you attack an enemy, it loses ..." is that enemy | 5 changed: Brimstone, Monarch's Gaze (card, power), Malaise, Frantic Escape |
| 3 | a sentence with a condition and its own effect is its own clause (or an explicit unknown carrying the condition), never a condition on the other clauses; only a restriction ("Can only be played if", "No longer works when") is item-level; a line ending in a comma continues on the next line; "gain another N Block" | 9: Evil Eye, Dismantle, Death's Door, Spite, Pact's End, End of Days (kill rule, `doom_at_least_hp`), Heavenly Drill; Rend, Death March (a condition inside a count phrase is no condition) |
| 4 | "Double X if it's N or more": its own `x_mod` x2 clause with `x_at_least(N)` (new) | 1: Heavenly Drill |
| 5 | a Status / Curse card whose OnPlay issues nothing never has an `on_play` clause: `on_chosen_self` (new trigger) when the def has OnChosen (the modifier then lasts `this_combat`), else `passive` | 3: Mind Rot, Sloth, Waste Away (also "1 less energy" amount) |
| 6 | "Double the enemy's / your <status>": effect `double` with the status and its holder | 1: Molten Fist |
| 7 | durations (new column) from the sentence without its count, condition and trigger phrases; "this turn" inside a condition is no frequency, inside a trigger phrase it stays the trigger's frequency; "unique Orb" is a count (`unique_orbs`), not a condition | 94 clauses carry a duration (this_turn 62, n_turns 15, this_combat 15, until_played 2, permanent 2, until_other 1); spurious orb conditions removed on 4 (Synchronize, Compile Driver, Coolant card / power) |
| 8 | "take N damage" (to yourself) is `self_damage` (new effect: Block absorbs it); "lose N HP" stays `lose_hp`; the code view reads CreatureCmd.Damage to self as lose_hp only with Unblockable props or an HpLoss var | 8: Burn, Decay, Infection, Toxic, Wither, Disintegration (card, power), Constrict |

Schema additions (append-only; columns 349-393, 45 = 6 x 6 per-clause + 9 summary; `fields[:349]` and every v2 enum list are a prefix of v3, pinned by
`tests/fixtures/manifest_v2_layout.json`): per clause `obj_mask` (bits over `CARD_FILTERS`, new members `random`,
`uncommon`), `repeat_upg`, `orb` (index in the binding's orbs vocabulary, schema-v0111 order), `enchant` (index in the
binding's enchantments vocabulary), `duration` (`DURATIONS`) and `duration_n`; then the summary columns of the members
appended in v3 (trigger `on_chosen_self`, effect `self_damage`, conditions `x_at_least`, `exhausted_this_turn`,
`exhaust_pile_at_least`, `applied_power_this_turn`, `doom_at_least_hp`, scope `this_card`, freq `every_n_in_turn`).
Other appended members without a summary column: counts `unique_orbs`, `cards_exhausted_this_combat`,
`ethereal_cards_played_this_combat`; amount kind `set_to` ("increase it to 5", "reduce its cost to 0"). Filled by
rules: `obj_mask` on 107 items (War Paint skill|random vs Whetstone attack|random; Crossbow attack|random vs Power
Potion power|random), `orb` on 31, `enchant` on 12, `repeat_upg` differing from `repeat` on 6, `self_damage` on 8.
`pile` on a clause other than create_card is now the source pile of its object cards.

The strict pass then found 15 more items wrong on the tables it started from (listed in `REVIEW.md`; e.g. Shadowmeld's
"double your Block gain" read as doubling current Block, Bellows / Bone Tea upgrading 1 card instead of the hand, The
Courier's "reduced by 20%" as +20, Beetle Juice's one-enemy modifier on all enemies, Orobic Acid's three cards as one,
Malaise+'s X+1 as X); each was fixed by a rule (class `StrictPassRules`) and three overrides were corrected
(Accelerant, Confused, Fan of Knives; Debilitate's duration).

| kind | n | v2 self-review (lenient) | strict pass, v3 tables |
|---|---|---|---|
| cards | 201 | 198 / 3 / 0 | 184 / 17 / 0 |
| relics | 265 | 252 / 13 / 0 | 214 / 51 / 0 |
| potions | 64 | 62 / 2 / 0 | 61 / 3 / 0 |
| powers | 128 | 121 / 7 / 0 | 93 / 35 / 0 |
| all | 658 | 633 / 25 / 0 | 552 / 106 / 0 (83.9 % right) |

The audit's samples re-judged on the v3 tables (same reviewer as the rules, so not independent): Silent 60: 53 / 7 /
0 (audit on v2: 44 / 15 / 1); other 40: 25 / 15 / 0 (audit on v2: 13 / 20 / 7; 10 of the 15 incomplete are
multiplayer-only cards). What remains incomplete is mostly: keywords / afflictions a card grants (Sly, Ethereal,
Tainted) have no column; enchantment levels (Swift 2, Sharp 3); copies of a chosen / triggering card; potion ids;
per-turn caps; "next N cards" consumption; map / rest-site / reward detail; the known unknown markers.

Coverage before / after v3 (report.md): cards full 514 -> 520, partial 68 -> 62, unparsed 1 -> 1, clauses 1003 ->
1008; relics 289 / 8 / 0, 355 -> 354 clauses; potions 62 / 2 / 0, 85 clauses; powers 229 / 13 / 1, 281 clauses
(unchanged counts there).

Not verified: the strict verdicts are one reviewer's (the rules' author); a fresh independent audit of the v3 tables
has not been run. The v0.113.0 tables (after the game update) are not generated on this branch.

## Coverage (v0.111.0, `report.md`)

| kind | ids | non-empty | full | partial | unparsed | empty | clauses (v1 -> v2) |
|---|---|---|---|---|---|---|---|
| cards | 596 | 595 | 514 | 68 | 1 | 13 (no text: statuses / curses) | 991 -> 1003 |
| relics | 297 | 294 | 289 | 8 | 0 | 0 (3 "does nothing" relics, reviewed) | 367 -> 355 |
| potions | 64 | 64 | 62 | 2 | 0 | 0 | 89 -> 85 |
| powers | 243 | 242 | 229 | 13 | 1 | 0 | 295 -> 281 |

(v1 for comparison: cards full 487 / partial 86 / unparsed 10, relics 281 / 16 / 0, potions 58 / 6 / 0, powers
223 / 18 / 2.) v2 counts a sentence decoded as an explicit `unknown` marker as unparsed for the status, so "partial"
now includes every item that carries a marker.

"full" = every sentence produced a clause and every amount resolved; it is a parse measure, not a correctness
measure (see the hand check and the review). v1 unparsed: 10 multiplayer-only cards (BEACON_OF_HOPE, BLADE_SYMPHONY, FLANKING,
GLIMPSE_BEYOND, HAMMER_TIME, IGNITION, LARGESSE, SOULBOUND, TUTOR, UNDERWORLD) and HIBERNATE_POWER,
SEEKING_EDGE_POWER. Partial lists are in `report.md`; the common causes are computed amounts
(`{CalculatedDamage}` on catalog-only cards), "another player" cards, and one-off mechanics (Osty, Sovereign Blade).
37 of 596 card ids are catalog-only (not ported): they get a text view only, often without amounts.

Vocabulary check: the rebuilt vocabularies are identical to the binding's schema (`--schema`, dumped on raven from a
build of this branch): cards 598, relics 299, potions 66, powers 245.

Code view vs text view (items with both): effect sets identical for 336 / 526 cards, 181 / 275 relics, 39 / 60
potions, 133 / 189 powers; mean effect-set Jaccard 0.77 / 0.71 / 0.78 / 0.74. Where a text effect has a code match,
the triggers agree for 671 / 694 (cards), 194 / 242 (relics), 65 / 68 (potions), 117 / 155 (powers); the relic
mismatches are mostly code hooks that only fire on turn 1 (`AfterSideTurnStart` with a first-turn flag the reader
does not recognise) where the text's "start of each combat" wins. Code-only clauses dropped: 121 / 113 / 14 / 72
(bookkeeping such as next-turn helper powers, upgraded-Shiv internals, status icons).

## Review of everything a Silent run can meet (2026-11-14, descriptor v2)

Set (`sim/tools/effects/review_set.py` -> `review/review_set.json`, from the sim's own pool data): the Silent pool,
colorless, event, curse and status cards minus the 17 the catalog marks MultiplayerOnly (`CardPool.GetUnlockedCards`
drops them in a single-player run), plus the cards members create (Shiv, Soul, Luminesce, Dowsing) = 201 cards; the
Silent, shared, event (event / Neow / Ancient) and fallback relic pools = 265 relics; all 64 potions; and 128 powers =
the powers member cards / relics / potions name (code or text view), the powers the 71 monsters of the 80 encounters of
Overgrowth, Underdocks, Hive and Glory apply (spawned monsters included), and the powers those powers apply. 658 items.

Procedure: every item printed with `gen_effects.py --explain` (official text with values substituted, next to every
decoded clause in words) and judged right / incomplete / wrong by the rule below; first pass on the v1 tables
(`review/judgements_before.json`), then rule fixes, then every item whose decoding changed was re-judged
(`review/judgements.json`; unchanged decodings keep their first-pass verdict). `review/REVIEW.md` lists the counts,
every item still incomplete with what is missing, and every first-pass wrong item. One first-pass verdict was a
judging error and is corrected in the file (Precarious Shears).

| kind | n | before: right / incomplete / wrong | after |
|---|---|---|---|
| cards | 201 | 145 / 36 / 20 | 198 / 3 / 0 |
| relics | 265 | 187 / 50 / 28 | 252 / 13 / 0 |
| potions | 64 | 45 / 10 / 9 | 62 / 2 / 0 |
| powers | 128 | 62 / 47 / 19 | 121 / 7 / 0 |
| all | 658 | 439 / 143 / 76 (11.6 % wrong) | 633 / 25 / 0 (3.8 % incomplete) |

Honesty: one reviewer, who also wrote the fixes, so the after-numbers are on the set the rules were tuned on. A fresh
out-of-set check (30 random items outside the set, mostly other characters, judged once after the fixes and before
the follow-up fixes it prompted) gave 16 right / 12 incomplete / 2 wrong (Neurosurge "apply Doom to yourself" scoped to
the enemy; Flatten's "if Osty has attacked" read as Osty alive); both rules were then fixed (tests added). Expect the
non-Silent content to be at roughly that level: not reviewed item by item.

Rules fixed (each has a unit test in `tests/test_effects.py`, class `ReviewRules`; `overrides.json` is unchanged):
canonical keywords only (a `HasKeyword` check made Beat Down / Catastrophe / Hidden Gem "unplayable"; upgrade-added
keywords go to `kw_upg`); temporary-stat powers (Anticipate, Flex, Dark Shackles, ...: their own application hooks
give the holder +/-N and the sign of `IsPositive`); code clauses inside `if (x.IsUpgraded)` blocks are dropped, the
upgraded text's extra effects become upgrade-only clauses; a code-only clause survives a partly parsed text only when
the text names its effect (support words); text amounts win when the text resolves one (literal "lose 10 Gold",
"2 fewer cards", `percentMore()` / `percentLess()` formatters, def consts such as `DamageIncrease`); ALL / until-full
/ times amounts; `CalculatedDamage` shows its base; counts of per-count / equal-to amounts; "choose 1 of N" is one
card (and "choose from your Draw Pile" is a selection, not a creation); multi-value trigger filters; enemy / ally /
self scopes ("Enemy loses", "Stun the enemy", "<named creature> gains", "to yourself"); status decay ("reduce Poison
by 1") and strip ("remove all Artifact"); nth / after-N / next-N turns and every / after-N combats; conditions on card
types, block broken, from behind, while X is alive, in combat, took no damage; unruled conditions and sentences become
explicit `unknown` markers; variant texts (Mad Science) are one unknown clause instead of the union of all riders;
duplicate clauses removed; Power cards' standing modifiers are passive; relic one-shot deck changes without
"Upon pickup" stay pickup.

Still incomplete (25, listed in `REVIEW.md`): unknown markers (Fur Coat, Sea Glass, Touch of Orobas, Toy Box, Mad
Science, Toric Toughness power's card-set Block), missing limits or thresholds (Silver Crucible, The Boot, Pael's Flesh
"every turn after", Eternal Feather "per 5 cards", Pocketwatch, Dowsing's 5 rooms, Pael's Wing sacrifices, Pael's
Legion sleep, Flutter's hit count, Plow's Strength loss), restrictions without their object (Ectoplasm: Gold, Sozu:
potions), one-card-for-three (Orobic Acid), Foul Potion's merchant use, Stack+'s +3, monster sleep mechanics (Asleep,
Slumber), Swipe's returned card, Chains of Binding's first-N-cards.

## Hand check of descriptor v1 (two seeded samples of 40, text vs decoded descriptor, one reviewer)

| sample | right | incomplete | wrong |
|---|---|---|---|
| seed 20261114 (in `report.md`; first pass) | 20 | 17 | 3 |
| same sample after fixing what it showed | 23 | 16 | 1 |
| seed 7 (fresh, judged before any fix) | 23 | 13 | 4 |

Verdict rule: right = trigger, effect, amounts and target all as the text says; incomplete = nothing false but a
part missing (unresolved amount, missing filter, condition only as `other`, unparsed sentence); wrong = something
false. Seed 7 wrongs: LOOP ("trigger the passive" read as evoke), END_OF_DAYS (the kill condition attached to the
Doom clause, kill missing), BOTTLED_POTENTIAL ("shuffle ALL your cards" read as create), KNIFE_TRAP (code-only
upgrade clause survived because a sentence was partly parsed). LOOP and BOTTLED_POTENTIAL are fixed in the committed
tables (after judging). Seed 20261114 wrongs on first pass: DROPLET_OF_PRECOGNITION (choose-from-draw read as
create), BELT_BUCKLE (pickup instead of passive), DEMONIC_SHIELD (Block given to an ally decoded as self; still
wrong). Incomplete items, both samples: STAMPEDE, HEX, HIBERNATE, FREE_ATTACK, AMBERGRIS, UNSETTLING_LAMP,
SHADOW_STEP_POWER, SHADOWMELD, SPUR, LIFT, VEILPIERCER, PROTECTOR, RUINED_HELMET (twice), TRASH_TO_TREASURE,
OUTRAGE, I_AM_INVINCIBLE, ROLLING_BOULDER_POWER, IMBALANCED, SCULPTING_STRIKE, STOCK, CRESCENT_SPEAR, VICIOUS_POWER,
HAUNT, CLASH, HUDDLE_UP, SHRIEK, PARRY, FLANKING. Honest estimate from the fresh sample: about 55-60 % fully right,
about 10 % containing a false element, the rest under-specified.

The unit tests (`sim/tools/effects/tests`, stdlib, ~3 s; 33 in v1, 56 since the review) pin THE SILENT's Neutralize, Survivor, Deadly Poison,
Footwork, Blade Dance, Noxious Fumes, Memento Mori (discard payoff), the Sly cards Reflex / Tactician / Untouchable /
Flick-Flack, Dodge and Roll, Bubble Bubble, Dagger Spray, Skewer, Accuracy, Afterimage; relics Akabeko, Anchor, Kunai,
Tingsha, Mango, Regal Pillow, Membership Card, Orichalcum, Candelabra, Centennial Puzzle, Meat on the Bone,
Planisphere, Prayer Wheel, Twisted Funnel, Shuriken; Poison Potion, Noxious Fumes power; table / vocab / bin
alignment and byte-determinism.

## How the network should consume it

Plan (after the first input package lands): a **zero-initialised residual on the id embeddings** of cards (48-d),
relics, potions and powers (32-d), so an existing checkpoint's outputs are unchanged at step 0. v2 adds per clause
`Emb_count[8]`, the 23-bit `filter_mask` (Linear 23 -> 8) and the `unknown` bit to the clause input (86 -> ~103), the
21 v2 summary bits and `kw_upg` to the summary input; read columns by name from `manifest.json` (`fields`).

```
clause k:  concat(Emb_trigger[16], Emb_filter[8], Emb_freq[8], Emb_cond[8], Emb_effect[16], Emb_scope[8],
                  Emb_family[8], Emb_pile[4], Emb_amount_kind[4],
                  sign(a)*log1p|a|, sign(a_upg)*log1p|a_upg|, log1p trig_n, log1p freq_n, log1p cond_n, repeat)  -> 86
           -> Linear(86, 64) + GELU                          (shared by all kinds and clause slots)
clauses:   masked sum over k < n_clauses                      -> 64
summary:   Linear(190, 64) on the multi-hot block             -> 64
text:      Linear(64, 32) on the text vector                  -> 32
residual:  Linear_kind(160, d_kind), weight and bias ZERO-initialised; emb_kind[id] += residual[id]
```

`power_id` and `card_id` columns are best fed through the existing power / card embeddings (detached or shared), so
"apply Weak" points at the Weak embedding. Use the upgraded amount for upgraded instances. Because the tables are
static, the residual can be computed once per optimizer step for all ids (V x 160 features) and gathered, so the
per-observation cost is one gather. Parameters: enum embeddings ~2.4 k, clause MLP ~5.6 k, summary 12.2 k, text 2.1 k,
four zero-init projections 160 x (48 + 3 x 32) + biases ~23 k; total ~45 k (0.2 % of the 19.7 M student, 1.6 % of
the 2.9 M teacher). Load the JSON rows (or `.bin`) by vocab name, not by position, and assert that the table's
`vocab` equals the schema's vocabulary (it does for v0.111.0).

## Regenerating after a game update

1. After the v0.113.0 port lands (with `knowledge/source/v0.113.0/`): `python3 sim/tools/effects/gen_effects.py
   --version v0.113.0`, optionally `--schema` with a fresh schema dump to confirm the vocabularies.
2. Read `report.md`: unparsed / partial lists and the agreement table. Fix phrase rules in `text_effects.py` or hook
   / command maps in `code_effects.py` first; `overrides.json` only for one-off texts.
3. Enum lists in `descriptor.py` are append-only (a trained residual reads the ids); bump `DESCRIPTOR_VERSION` when
   the column layout changes. New items get descriptors with no hand work as long as their text uses known phrases.
4. Not verified: the run on v0.113.0 itself (that tree and its knowledge release are not on this branch); the C#
   reader assumes the defs keep the current shape (const ids, `CanonicalVars`, `XxxCmd` calls).

## Known gaps

- Catalog-only cards (not ported) have a text view only; computed amounts there may lack values.
- Multiplayer-only texts ("another player", "ALL players") are mostly unparsed or unknown (not in a single-player run).
- Conditions without a rule are an explicit `unknown` marker (v1: `other`); a trigger filter on a status ("whenever
  you apply Doom") is not encoded; "per N cards" divisors (Eternal Feather) are not encoded.
- Osty / Sovereign Blade / orb-specific mechanics are under-specified.
- Enemy powers are described from the holder's side ("self" = the creature holding the power).
- Status cards with empty text (Dazed, Wound, ...) have only keyword bits; their real effect is in the keyword text.
