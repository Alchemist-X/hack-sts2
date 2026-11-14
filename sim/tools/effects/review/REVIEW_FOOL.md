# Review of the Fool review set (v0.113.0, descriptor v5)

Every card, relic, potion and power a Fool run can meet (`review_set.py --version v0.113.0 --character FOOL`: Fool
pool without the multiplayer-only cards, colorless, event, curse and status cards, the 22 tarot tokens and the cards
members create; shared, event, fallback and Fool relics; every potion; the powers members and the act monsters apply).

Standard: strict (the 2026-11-14 standard): right = every element of the official text that changes what the item does is encoded; incomplete = something is missing but nothing encoded is false (an explicit unknown counts as missing); wrong = anything encoded is false.

**Judge: the agent that wrote rules_fool.py judged its own rules (no independent audit).** fresh = every Fool review-set item whose row changed since e171c90 or that has no Silent judgement or whose v0.113.0 row differs from v0.111.0; judged on the decoded descriptors; the wrong ones of the first pass were fixed by rules and re-judged. inherited = every other item: the Silent strict v4 verdict (judgements.json; same row on both versions).

| kind | items | right | incomplete | wrong | judged fresh (right / incomplete) | inherited (right / incomplete) |
|---|---:|---:|---:|---:|---|---|
| cards | 229 | 197 | 32 | 0 | 95 / 24 | 102 / 8 |
| relics | 274 | 222 | 52 | 0 | 14 / 5 | 208 / 47 |
| potions | 67 | 60 | 7 | 0 | 2 / 1 | 58 / 6 |
| powers | 132 | 96 | 36 | 0 | 20 / 12 | 76 / 24 |

Wrong in the first fresh pass (each fixed by a rule in `rules_fool.py`, then re-judged): card:DISLIKE_YOU, card:FLORESCENCE, card:GROWTH, card:KI_VERSE, card:QUIETUS, card:SERRATED_ARROWS, card:TRICK_SHOT, card:WAH_HAMMER, card:WAH_SYMPHONY, potion:BOTTLED_SONG, power:DISLIKE_YOU_POWER, power:KI_VERSE_POWER, power:QUIETUS_POWER, power:SERRATED_ARROWS_POWER, power:LOST_LUTE_POWER.

## Incomplete (fresh judgements)

| item | what is missing |
|---|---|
| card:BLOT_OUT_THE_SKY | "It's free to play this turn" is not tied to the created card (obj random only) |
| card:BRACE | "X times" (the Aim gain repeats X times) is not encoded |
| card:CHO_CHORUS | ALL and "in your Hand" of the autoplay are not encoded |
| card:CHO_FIRM | "gain Block an additional time" is an unknown effect (its has_arrow condition is encoded) |
| card:CHO_KI | "Regain any spent Stretch": amount not decoded (0 x count) |
| card:DINGY_DAGGER | "Can be upgraded any number of times" is unknown |
| card:ECSTASY | the transformed card (a Sadness) is not named; only the Joy result |
| card:FLORESCENCE | "create The Shot" is missing |
| card:JUDGEMENT | unparsed (execute at 30/40 HP or less) |
| card:KI_CHANT | "look at the top N, choose 1" is unknown |
| card:MOURNING_BLOW | transform target (this card) and result (Sadness) are not encoded |
| card:MY_SHINIES | damage per 20/10 Gold is encoded as every_n(20); the upgraded 10 is missing |
| card:PUNCH_OF_JOY | the transformed card (a Sadness) is not named |
| card:QUIETUS | "the Arrow is destroyed" is missing |
| card:SHOW_OFF | the kill condition and the permanent Aim growth are unknown |
| card:SIMPLETON | "the N least expensive cards" count is not decoded (0 x count) |
| card:THE_DEVIL | the upgraded clause (upgrade the played cards) was not checked against the upgraded text |
| card:THE_HERMIT | "Discarded Curses are Exhausted": the curse filter and the discard link are missing |
| card:THE_LOVERS | "from other characters" and the fill count are not encoded |
| card:THE_MOON | the created card (Shiv) is not named |
| card:THE_SHOT | the count (cards exhausted by Florescence) is not encoded |
| card:THE_TOWER | the count (floors traveled) is not encoded |
| card:WAH_BLAST | "hits twice" is an unknown effect (its has_melody condition is encoded) |
| card:WAH_SYMPHONY | the count (your cards containing Wah / Cho / Ki) is an unknown count |
| relic:BYRDPIP | the evolution condition (play Byrd Swoop N times) is not encoded |
| relic:CONDUCTORS_BATON | "until your next turn" is encoded as freq next_turn + until_other |
| relic:MIGHTY_WINGS | the 30-damage single-hit threshold is missing |
| relic:THUMBSCREW | unknown (multi-hit attacks +1 hit) |
| relic:WUPPY | unknown (Wuppy absorbs attack damage) |
| potion:CRYSTALLINE_EUPHORIA | "Fill your Hand with Sadness": the card and the count are not encoded |
| power:AMBERGRIS_POWER | no text; the code clause (extra turn) was not checked |
| power:CHO_BARBS_POWER | no text; the code clauses were not checked |
| power:CONDUCTORS_BATON_POWER | duration as in the relic |
| power:ECSTASY_POWER | the transformed card (Sadness) is not named |
| power:ENCORE_POWER | the plays-left count is unknown |
| power:IMPALED_POWER | the hit count before the dislodge (HitCounter) is not encoded |
| power:LOST_LUTE_POWER | "the next {Amount} top cards": the count is not encoded |
| power:QUIETUS_POWER | "the Arrow is destroyed" and the times-more amount kind are missing |
| power:SHOW_OFF_POWER | the kill condition and the Aim growth are unknown |
| power:SIMPLETON_POWER | the count is not decoded |
| power:STRETCH_POWER | "the next time you gain Block from a card" (trigger, once) is missing |
| power:WUPPYS_LOYALTY_POWER | unknown |

## Incomplete (inherited from the Silent strict v4 pass)

| item | what is missing |
|---|---|
| card:DUAL_WIELD | that the created cards are copies of the chosen card is not encoded (their type attack|power and the count 1/2 are) |
| card:FRANTIC_ESCAPE | 'Increase Sandpit by 1' names no holder (scope none; the Sandpit is the enemy's); 'Get farther away' not encoded |
| card:HIDDEN_GEM | 'a random card without Replay' filters are not encoded |
| card:MAD_SCIENCE | variant card (a menu of riders): one explicit unknown clause |
| card:PANIC_BUTTON | the restriction's object (gaining Block from cards) is not encoded |
| card:ROLLING_BOULDER | 'increase this damage by 5' is a damage_mod on cards; that it is the power's own damage is not encoded |
| card:SPLASH | 'from another character' is not encoded |
| card:THE_GAMBIT | the trigger is any unblocked HP loss: 'attack' damage is not encoded |
| relic:ARCHAIC_TOOTH | 'a starter card' and 'an ancient version' are not encoded |
| relic:BEATING_REMNANT | a per-turn cap ('cannot lose more than 20 in a single turn') is an hp_loss_mod 20 without cap / per-turn meaning |
| relic:BEAUTIFUL_BRACELET | the enchantment level (Swift 2) is not encoded |
| relic:BING_BONG | 'one additional copy' of the added card: the copy relation is not encoded |
| relic:BURNING_STICKS | the created card is a copy of the exhausted Skill: not encoded |
| relic:DOLLYS_MIRROR | the created card is a copy of a chosen deck card: not encoded |
| relic:DRIFTWOOD | reroll each card reward once: reward_mod without what changes |
| relic:DUSTY_TOME | 'an Ancient card' is not encoded |
| relic:ECTOPLASM | restriction encoded without what it restricts (gaining Gold) |
| relic:ETERNAL_FEATHER | 'for every 5 cards in your Deck' read as every_n(5) without the deck count |
| relic:FRESNEL_LENS | the enchantment level (Nimble 2) is not encoded |
| relic:FUR_COAT | 'Enemies in those rooms have 1 HP' is an unknown clause |
| relic:GAMBLING_CHIP | 'any number of cards' (the player's count) has no column: explicit unknown marker |
| relic:GHOST_SEED | the keyword granted (Ethereal) is not encoded |
| relic:GIRYA | the rest-site action added (gain Strength) is not encoded |
| relic:GNARLED_HAMMER | the enchantment level (Sharp 3) is not encoded |
| relic:GOLDEN_COMPASS | the map change (a single special path for Act 2) is map_mod without detail |
| relic:JUZU_BRACELET | what changes in ? rooms (no regular combats) is map_mod without detail |
| relic:KALEIDOSCOPE | 'from other characters' is not encoded |
| relic:LAVA_ROCK | 'the Act 1 Boss' (act) is not encoded |
| relic:LORDS_PARASOL | 'obtain everything he sells' is price_mod without amount |
| relic:MEAT_CLEAVER | the rest-site action (Cook) is not encoded |
| relic:MINIATURE_TENT | 'any number of options' is rest_mod without detail |
| relic:NEOWS_BONES | 'Neow' relics (which pool) is not encoded |
| relic:NEOWS_SACRIFICE | the potion (Ambergris) has no id column |
| relic:PAELS_CLAW | the enchantment is not encoded (the template's placeholder renders as 0) |
| relic:PAELS_FLESH | 'and every turn after that' missing |
| relic:PAELS_GROWTH | the enchantment is not encoded (the template's placeholder renders as 0) |
| relic:PAELS_LEGION | Block filter and sleep 2 turns missing (double without what) |
| relic:PAELS_TOOTH | 'add one of the removed cards back' is not encoded |
| relic:PAELS_WING | 'every 2 sacrifices' trigger is passive every_n without the sacrifice event |
| relic:PETRIFIED_TOAD | the potion (Potion-Shaped Rock) has no id column |
| relic:POCKETWATCH | trigger / 3-card count imprecise |
| relic:PRISMATIC_GEM | 'cards from other colors' is not encoded |
| relic:PUMPKIN_CANDLE | Kindle at Rest Sites is rest_mod without detail |
| relic:PUNCH_DAGGER | the enchantment level (Momentum 5) is not encoded |
| relic:ROYAL_STAMP | the enchantment is not encoded (the template's placeholder renders as 0) |
| relic:SCROLL_BOXES | a pack of cards: how many is an explicit unknown |
| relic:SEA_GLASS | whole text is an unknown clause |
| relic:SILVER_CRUCIBLE | 'the first chest is empty' is reward_mod (treasure, once) without its direction |
| relic:SOZU | restriction encoded without what it restricts (obtaining potions) |
| relic:THE_BOOT | the '4 or less' threshold is missing (the =5 set_to amount is right) |
| relic:THE_COURIER | 'the merchant no longer runs out' is not encoded |
| relic:TOUCH_OF_OROBAS | unknown clause (replace the starter relic) |
| relic:TOY_BOX | 'left-most Wax Relic melts away' is an unknown clause |
| relic:UNSETTLING_LAMP | 'double its effect' is a double without what is doubled |
| relic:VAMBRACE | the 'from a card' filter on the Block gain is not encoded |
| potion:ASHWATER | 'any number of cards' (the player's count) has no column: explicit unknown marker |
| potion:FOUL_POTION | merchant alternative read as gold on use |
| potion:GAMBLERS_BREW | 'any number of cards' (the player's count) has no column: explicit unknown marker |
| potion:RADIANT_TINCTURE | the energy on the next 3 turns is given only as the Radiance power it applies |
| potion:SNECKO_OIL | 'randomize the cost' is a cost_change without amount |
| potion:TOUCH_OF_INSANITY | the count (one chosen card) has no column (pile hand and free this combat are encoded) |
| power:ADAPTABLE_POWER | 'revives even stronger': the stronger part is not encoded |
| power:ARTIFACT_POWER | 'negates debuffs' is a power_mod without the debuff kind |
| power:ASLEEP_POWER | effect as other |
| power:CHAINS_OF_BINDING_POWER | the affliction (Bound) is not named (the first-N count per stack is encoded) |
| power:CONFUSED_POWER | random cost 0..3: an explicit unknown amount |
| power:DAMPEN_POWER | the affliction (Downgraded) is not named |
| power:DOOM_POWER | the HP threshold equals the stacks: not encoded (cond_n 0) |
| power:ESCAPE_ARTIST_POWER | 'tries to escape after N turns' is other |
| power:FLUTTER_POWER | 'deal attack damage N times to Stun it' count missing |
| power:FOCUS_POWER | 'effectiveness of Orbs' is other |
| power:GALVANIC_POWER | the affliction placeholder is unresolved |
| power:HARDENED_SHELL_POWER | a per-turn cap is an hp_loss_mod per stack without cap meaning |
| power:HARD_TO_KILL_POWER | 'to {Amount}': a per-stack set_to is not expressible |
| power:HEX_POWER | the affliction (Ethereal) is not named |
| power:MAYHEM_POWER | the number of cards played (stacks) is missing |
| power:MINION_POWER | 'minions abandon combat' is other |
| power:NO_BLOCK_POWER | the restriction's object (Block from cards) is not encoded |
| power:PANACHE_POWER | 'if you play N more cards this turn' read as every_n(5) without the per-turn reset |
| power:ROLLING_BOULDER_POWER | 'increase this damage' is a damage_mod on cards, not the power's own damage |
| power:SLUMBER_POWER | effect as other |
| power:SWIPE_POWER | 'the stolen card is returned' as other |
| power:THE_GAMBIT_POWER | the trigger is any unblocked HP loss: 'attack' damage is not encoded |
| power:TORIC_TOUGHNESS_POWER | Block amount is set by the card (placeholder unresolved, marked unknown) |
| power:VITAL_SPARK_POWER | the affliction (Tainted) is not named |
