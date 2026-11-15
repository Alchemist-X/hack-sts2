# sim/tools/effects — effect / trigger descriptors

Gives every card, relic, potion and power a fixed-length descriptor of **what it does and when**, one row per
vocabulary id of the vec binding (row i = the id the network already embeds). Design and numbers:
`docs/effect-descriptors-2026-11-14.md`.

```bash
python3 sim/tools/effects/gen_effects.py                             # v0.113.0 (default), pinned vocabulary order, ~2 s
python3 sim/tools/effects/gen_effects.py --version v0.111.0          # the v0.111.0 tables (same pinned order)
python3 -m unittest discover -s sim/tools/effects/tests              # standard library only
python3 sim/tools/effects/gen_effects.py --explain card:NEUTRALIZE relic:ANCHOR power:*   # descriptors in words
python3 sim/tools/effects/review_set.py [--explain]                  # the Silent review set (658 items) -> review/
python3 sim/tools/effects/review_set.py --review-md                  # review/REVIEW.md from the judgement files
python3 sim/tools/effects/gen_effects.py --schema schema.json        # also check the vocabularies against a dump of
                                                                     # the binding's schema (sts2vec loader.load().schema_json())
```

Inputs (read-only): `sim/Sts2Sim.Core/**` (definitions; the id vocabularies are rebuilt exactly as
`sim/Sts2Sim.Vec/Vocab.cs` does: registry ids, plus the card catalog, in the binding's PINNED order read from
`sim/Sts2Sim.Vec/VocabPins.g.cs` (`--vocab-pins`; the v0.111.0 lists of encoder 3b73317739c650bd, then the ids
v0.113.0 added, then any unpinned live id sorted), so an old id keeps its row across game versions; `--schema` checks
the lists against a dump of the library's schema), `knowledge/source/<version>/*.jsonl` (official
English text), `overrides.json` (reviewed fixes; descriptor v3 corrected three of them: Accelerant 'other'
instead of power_mod, Confused an unknown cost amount instead of +3, Fan of Knives hit_all, Debilitate N turns x2;
descriptor v4 removed Cruelty (a general rule reads it now) and moved Debilitate / Thievery to the holder frame).

Outputs in `out/<version>/`:

| file | content |
|---|---|
| `manifest.json` | descriptor version, column names, every enum list, source bits |
| `<kind>.json` | `{vocab, fields, rows}`: int rows `[V_kind, 532]` (descriptor v7; v6 = 496 columns; v4 = 460 columns: the 394 v3 columns unchanged, 66 per-clause columns appended; v3 = the 349 v2 columns + 45; v2 = the 303 v1 columns + 46), rows 0 / 1 (none / unknown) zero |
| `<kind>.bin` | the same rows, little-endian int32 (not committed; regenerate) |
| `<kind>_text.json` | 64-d text vector per id (hashed uni+bigrams, fixed per-term random projection) |
| `<kind>_decoded.txt` | every item: text, decoded clauses, parser notes (review aid) |
| `report.md` | coverage, code-vs-text agreement, unparsed / partial lists, a seeded 40-item sample |

Review (`review/`): `review_set.json` (what a Silent A10 run can meet, from the sim's pool data), `judgements_before.json`
(first pass on the v1 tables), `audit_2026-11-14.json` (independent audit of the v2 tables: fresh samples of 60 + 40),
`audit3_2026-11-14.json` (independent audit of the v3 tables: 80 + 40; re-judged on the v4 tables in `judgements.json`,
`audit3_resample`),
`judgements.json` (descriptor v3: a strict pass over all 658 items under the auditor's standard, the audit's 100 sample
items re-judged, the items the strict pass found wrong and the rule that fixed each), `REVIEW.md` (counts, every item
still incomplete with what is missing). Procedure and numbers: the design note, sections "Review" and "Descriptor v3".
After a rule change: regenerate, diff `gen_effects.py --explain 'card:*' 'relic:*' 'potion:*' 'power:*'` against the
previous run, re-judge every changed item with the strict rule, `--review-md`.

Modules: `csharp_scan.py` (class / const / method reader for the defs), `code_effects.py` (hooks -> triggers,
commands -> effects, dynamic vars -> amounts), `text_effects.py` (template rendering and phrase rules, including the v3
phrase rules and `_v3_fields`: object type, orb, enchantment, duration, self-cost, set-to amounts), `rules_v3.py` (v3
rules on merged clauses: carrying the text's v3 fields over the code clause, triggers of status / curse cards, X+N
upgrades, referring-back objects), `rules_v4.py` (v4 phrase rules per sentence, the IfUpgraded pairing, the v4 merge
carry-over and item-level rules; called from text_effects / rules_v3), `descriptor.py` (append-only enums, the row
layout, `encode_clause_v3` / `encode_clause_v4`),
`gen_effects.py` (merge, encode, report, `--explain`), `review_set.py` (review set, REVIEW.md). Test fixture
`tests/fixtures/manifest_v2_layout.json` and `manifest_v3_layout.json` pin the v2 and v3 columns and enum lists (each
later version keeps them as a prefix).

Descriptor v3 per-clause columns (after the v2 summary block): `obj_mask` (bits over `CARD_FILTERS`: the type /
filter of the cards the clause creates, chooses, upgrades, transforms, enchants, exhausts, plays or prices; `random`
= picked at random), `repeat_upg` (the upgraded repeat), `orb` (`ORB_IDS`, the binding's orbs vocabulary order),
`enchant` (`ENCHANT_IDS`, the binding's enchantments vocabulary order), `duration` / `duration_n` (`DURATIONS`:
this_turn, next_turn, n_turns, this_combat, until_played, until_other, permanent); then the summary columns of the enum
members appended in v3.

Descriptor v4 per-clause columns (after the v3 summary block; `rules_v4.py`, design note section "Descriptor v4"):
`freq_n_kind` (`flat`: freq_n is the count; `per_stack`: the count is freq_n x the power's stacks), the upgraded card's
`freq_upg`, `freq_n_upg`, `amount_kind_upg`, `obj_mask_upg`, `duration_upg`, `duration_n_upg` (equal to the base column
unless the text's `{IfUpgraded:show:A|B}` alternative or the def changes it), `pile_to` (`PILES`), `trig_power`
(powers vocab), `trig_card` (cards vocab), `room` (`ROOMS`: question_room, monster, elite, boss, rest_site, shop,
treasure). No enum member was appended to an existing list in v4, so the v4 summary block is empty.

Contracts (v4):
- Piles: `pile` is the SOURCE pile of the cards a clause acts on ("Upgrade 2 random cards in your Draw Pile" -> draw;
  "Put a card from your Discard Pile into your Hand" -> discard), 0 when the text names none; on create_card / add_curse
  (the cards have no source) it is the destination. `pile_to` is where moved or created cards go (select_to_hand: hand,
  or draw for "on top of your Draw Pile"; shuffle_into_draw: draw; create_card / add_curse: the same as `pile`).
- Holder frame: a power row is described from its holder's side. "self" is the creature holding the power, the enemy
  scopes are the holder's opponents. Strangle (held by the enemy: "this enemy loses N HP") is lose_hp TO self like
  Poison and Demise; Thievery's stolen Gold and Sic 'Em's Summon (the player's: the holder's opponent) are one_enemy.
  Piles are always the player's (only the player has piles).
- Counts on frequencies: "The first N ... each turn / combat" is once_per_turn / once_per_combat with freq_n = N (> 1
  means the first N); "the next N <cards>" and "the next N times" are limited_uses with freq_n = N (consumed), and a
  modifier on "the next N cards you play" lasts until_played (or this_turn when the text says so). "The first <card
  reward / chest>" and "the first time" without "each" / "this turn" are limited_uses 1.
- "Free" / "costs 0" is cost_change with amount_kind set_to and amount 0 (v3 wrote flat 0, "changes by 0").
- An upgrade-only part keeps the v2 convention (amount 0, amount_upg N): X+1 (Multi-Cast, Tempest), Stack+'s +3.
- `cond_n` 0 with a power's `{Amount}` threshold (Plow, Shriek, Doom: "HP reaches {Amount} or below") is the stacks.
- A modifier's object card is `card_id` (Maul, Sovereign Blade); a trigger's card is `trig_card` (Soul).

Descriptor v6 (`rules_v6.py`, after the independent Fool audit `review/audit_fool_2026-11-14.json`; numbers and
re-judgements in `review/REVIEW_FOOL.md`): appended effect `destroy_arrow`, amount kind `times_per_stack` (a multiplier
of amount x stacks), count `melody_cards_in_piles`, per-clause columns `obj_card` (cards vocab: the specific card a
clause acts on; `card_id` stays the created / result card), `choose_from` / `choose_from_upg` (the K of the clause are
chosen from this many offered cards; 0 = not stated), then the v6 summary block (`eff:destroy_arrow`); 496 columns.
Contracts added in v6:
- A text clause never replaces a code-view modifier (block_mod / draw_mod / energy_mod) of the same quantity unless its
  trigger is the moment the modifier acts (turn / combat start for draw and energy); otherwise the code clause stays,
  with the text's frequency, condition and object.
- A multiplier hook that returns the power's own Amount is `times_per_stack`, never the additive `per_stack`.
- "Increase this card's X": X must be damage (damage_mod), Block (block_mod) or a status (power_mod with that status);
  anything else is an explicit unknown.
- An item with text and no decoded clause carries one explicit `unknown` clause (trigger and effect unknown), never a
  zero row; its parse status stays `unparsed`.
- `cond_n` of `few_cards_played` is the most cards ("3 or fewer": 3).

Descriptor v7 (`rules_v7.py`, after the second independent Fool audit of 2026-11-15: all 229 cards and 132 powers
of `review/review_set_fool.json` sampled in 9 batches): 532 columns. Appended per-clause columns `flags` (bits over
`CLAUSE_FLAGS`: up_to, reduce_only, copy_of_chosen, other_characters, can_skip, unpowered, powered_attacks, non_minion,
applier_only, removed_after, floor_zero, in_shot, dealt, received, turn_total, infinite_if_negative, restore_on_remove,
multi_upgrade, cheapest), `cond_power` (powers vocab), `cond_n_upg`, `affliction` (`AFFLICTION_IDS`), then the v7
summary block. Enum members appended: triggers opp_turn_start / opp_turn_end / ally_died; effects downgrade / orb_mod /
negate_debuff / redirect_attacks / combat_continues / add_keyword / escape; scope other_enemies; condition
enemy_has_power; amount kinds cap / cap_per_stack / random_upto; counts floors_traveled / gold / florescence_exhausted /
plays_this_combat; durations until_opp_turn_end / until_own_turn_start. `CARD_FILTERS` is full (31 members = an int32
mask). Contracts added in v7:
- Shots: a clause carried by an Arrow shot (damage, extra hits, the statuses the shot applies) has flag in_shot and
  cond has_arrow when it has no other condition; a multi-hit shot is ONE shoot clause (the hits stay on the damage).
- dealt / received (damage_mod, hp_loss_mod) are relative to the holder; turn_start / turn_end are the holder's own
  turn, opp_turn_start / opp_turn_end the other side's.
- A power whose def counts its Amount down has its turn count as freq_n 1 x stacks (freq_n_kind per_stack).
- A status a card applies is named by an apply_power clause even when the text describes its effect.
- On a power row, amount_upg may be the value set by the upgraded applying card (The Bomb 40/50, Toric Toughness 5/7).
- `overrides.json` keys `<kind>:<ID>@<version>` apply to that game version only and win over the plain key.

Descriptor v7, round 2 (the independent re-check of round 1, same day): 541 columns. One more per-clause column
`monster` (`MONSTER_IDS`: the monster a clause summons or alone acts on), appended to each clause's v7 group (positions
inside the v7 region moved; the v6 prefix did not). Appended: effect secondary_enemy; conditions not_first_turn /
question_rooms_entered_at_least; amount kind at_least; count item_counter; flags until_applier_dies, starts_stunned,
skip_turn_applied, except_trig_card, fixed_cost_only, step_grows, fake_upgrade, lacks_granted, playable_only,
prefer_typed. Rules (rules_v7.py, round 2 block):
- A restored status (rule 5) keeps the condition under which the def applies it (an `if` around the Apply, not a null
  check: the condition of the text clause of the same trigger); it now covers relics, potions and powers, and an amount
  the scan left unresolved is read from the Apply call (a literal, a const, a var, `owner.Block`); an amount the scan
  cannot have read (damage x stacks) is never guessed.
- 'Played an extra time' (ModifyCardPlayCount) is replay, never autoplay; No Draw is draw_mod x0 this turn.
- Unpowered damage (every CreatureCmd.Damage with ValueProp.Unpowered, no DamageCmd.Attack) carries flag unpowered; a
  hit reaction limited to powered attacks carries powered_attacks; a power removed when its applier dies carries
  until_applier_dies; Ritual's first-turn skip carries skip_turn_applied.

After a game update: port lands, new ids pinned (scripts/vocab_pins.py) -> `python3 sim/tools/effects/gen_effects.py
--version <new>`, `python3 scripts/analysis/effects_version_diff.py --old <prev> --new <new>` (old ids keep their rows;
every changed row must have a changed text or source), read `report.md`
(unparsed / partial lists, agreement table), fix phrase rules first, add an `overrides.json` entry only for one-off
texts, and append (never renumber) enum members in `descriptor.py`; new columns go after the last one (`row_fields()`
keeps every earlier column's position; a test pins it). A clause the rules cannot decode is emitted as an explicit
`unknown` effect / condition with `c{k}.unknown = 1`, never as a guess.

The model reads these tables with `--inputs-effects` (sim/tools/train, `sts2train.effects`;
docs/model-effects-2026-11-14.md): out/v0.113.0 is the library's current set (`effects.EFFECTS_GAME_VERSION`).
