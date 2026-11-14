# Effect descriptors for cards, relics, potions and powers (2026-11-14)

Branch `model/effects-v1` (base 06a2c25, game v0.111.0). Generator: `sim/tools/effects/` (README there). Tables:
`sim/tools/effects/out/v0.111.0/`. Not wired into the model yet (that is a later step; `model.py` untouched).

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

## Layout (one int32 row per vocab id; 303 columns; rows 0 and 1 are zero)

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

## Coverage (v0.111.0, `report.md`)

| kind | ids | non-empty | full | partial | unparsed | empty | clauses |
|---|---|---|---|---|---|---|---|
| cards | 596 | 586 | 487 | 86 | 10 | 13 (no text: statuses / curses) | 991 |
| relics | 297 | 294 | 281 | 16 | 0 | 0 (3 "does nothing" relics, reviewed) | 367 |
| potions | 64 | 64 | 58 | 6 | 0 | 0 | 89 |
| powers | 243 | 241 | 223 | 18 | 2 | 0 | 295 |

"full" = every sentence produced a clause and every amount resolved; it is a parse measure, not a correctness
measure (see the hand check). Unparsed: 10 multiplayer-only cards (BEACON_OF_HOPE, BLADE_SYMPHONY, FLANKING,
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

## Hand check (two seeded samples of 40, text vs decoded descriptor, one reviewer)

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

The 33 unit tests (`sim/tools/effects/tests`, stdlib, ~3 s) pin THE SILENT's Neutralize, Survivor, Deadly Poison,
Footwork, Blade Dance, Noxious Fumes, Memento Mori (discard payoff), the Sly cards Reflex / Tactician / Untouchable /
Flick-Flack, Dodge and Roll, Bubble Bubble, Dagger Spray, Skewer, Accuracy, Afterimage; relics Akabeko, Anchor, Kunai,
Tingsha, Mango, Regal Pillow, Membership Card, Orichalcum, Candelabra, Centennial Puzzle, Meat on the Bone,
Planisphere, Prayer Wheel, Twisted Funnel, Shuriken; Poison Potion, Noxious Fumes power; table / vocab / bin
alignment and byte-determinism.

## How the network should consume it

Plan (after the first input package lands): a **zero-initialised residual on the id embeddings** of cards (48-d),
relics, potions and powers (32-d), so an existing checkpoint's outputs are unchanged at step 0.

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

- Computed amounts (`CalculatedDamage`, "for each card in ...") keep `per_count` / `equal_to` without the base when
  the def uses `CalculationBase` patterns the reader misses; catalog-only cards have text only.
- Multiplayer-only texts ("another player", "ALL players") are mostly unparsed (irrelevant for single-player A10).
- Conditions without a rule become `other`; trigger filters are single-valued ("an Attack or Skill" keeps attack).
- Osty / Sovereign Blade / orb-specific mechanics are under-specified.
- Enemy powers are described from the holder's side ("self" = the creature holding the power).
- Status cards with empty text (Dazed, Wound, ...) have only keyword bits; their real effect is in the keyword text.
