# v0.111.0 -> v0.113.0, batch 3, second porter (branch env/v0113-p7): port index

Works the batch-3 list from the bottom; the batch owner's index is `v0113-batch3.md` (branch env/v0113-p3). Rule truth:
`output/decompiled/v0.113.0` (citations below are into that tree).

## New models (all `[VersionExclusive("0.113.0")]`: they reference v0.113.0-only cards / monsters)

- BYRDINE — Models.Relics/Byrdine.cs — event relic, pet relic like BYRDPIP. AfterObtained (:52-120): every BYRD_SWOOP in the
  deck (plus every combat card while a combat is in progress) is transformed into a GOD_BYRD created in the card's scope,
  upgraded when the swoop was; then, in combat, summon. BeforeCombatStart (:328): summon BYRDINE_MONSTER (:243). No swoop
  counter, no Evolve rest-site option. [SavedProperty] Hair (:258-270), default HairOptions[0], never rolled in the decompile.
- BIZARRE_LAMP — Models.Relics/BizarreLamp.cs — Fool pool, Shop. BeforeHandDraw, owner's turn <= 1: JOY then SADNESS into the
  hand (:57-63).
- FERTILIZER — Models.Relics/Fertilizer.cs — Fool pool, Rare, PowerVar<Strength>(1) (:100). AfterCardGeneratedForCombat: a
  SADNESS whose creator is the owner -> Strength 1, applier owner (:57-60).

- EXERCISE_MAT — Models.Relics/ExerciseMat.cs — Fool pool, Common, PowerVar<Stretch>(6) (:93). AfterSideTurnStart, owner a
  participant and turn <= 1: STRETCH_POWER 6, applier owner (:56-58).
- STRETCH_POWER — Models.Powers/StretchPower.cs — Counter buff, VIGOR for block: BeforeCardPlayed claims the owner's first
  block-gaining play and remembers the amount (:116-134); ModifyBlockAdditive +Amount on powered card/move block of the owner's
  cards, only for the claimed play, or for block outside any play (cardPlay null: bonus without spending) (:136-169);
  AfterCardPlayed of the claimed play spends the remembered amount if a bonus was given (:64-79).
- YOU_ARE_MINE_POWER — Models.Powers/YouAreMinePower.cs — Single debuff (source QUEEN_DOMINION). AfterPlayerTurnStart of its
  owner, turn >= 2: Weak, Vulnerable, Frail of Amount (applier null, in that order), then removes itself (state machine :80-150).
- SIMPLETON_POWER — Models.Powers/SimpletonPower.cs — Counter buff (source SIMPLETON monster). AfterAutoPostPlayPhaseEntered of
  its owner, Amount times: among non-Unplayable hand cards grouped by resolved cost (X cost = 999999999), the cheapest group,
  one card picked with Rng.CombatCardSelection, auto-played without a target.
- TEMPORARY_THORNS_POWER (abstract) / CHO_BARBS_POWER — Models.Powers/TemporaryThornsPower.cs, ChoBarbsPower.cs — mirrors
  its amount into THORNS_POWER (silent), like TemporaryDexterityPower; at the end of the other side's turn removes itself and
  takes the Amount back from Thorns with ModifyAmount (applier owner) if Thorns is still there. Origin CHO_BARBS (batch 2).
- LAGAVULIN_MATRIARCH_DOMINION_POWER — Models.Powers/LagavulinMatriarchDominionPower.cs — Single debuff. End of the player
  side's turn with its owner taking part: Strength -Amount, Dexterity -Amount (applier null), then removes itself.
- HIDDEN_ROOTS_POWER — Models.Powers/HiddenRootsPower.cs — Counter buff: each turn start of its owner's side, STRETCH_POWER
  Amount (applier owner).
- GOD_BYRD_POWER — Models.Powers/GodByrdPower.cs — Counter buff from the GOD_BYRD card: at the owner's next player turn start
  (AmountOnTurnStart != 0) Amount unpowered damage to every hittable enemy (dealer owner), then removes itself; the BYRDINE pet
  animation / waits are presentation only.

## Checked, no sim change on this branch (rename / kernel-side only)

- TOY_BOX, PAELS_WING, LARGE_CAPSULE — `RelicFactory.PullNextRelicForRewardFromFront(player)` = `RollRarity(PlayerRng.Rewards)`
  (Factories/RelicFactory.cs:20-23, :44-47), which is what the v0.111.0 `PullNextRelicFromFront(player)` overload (the sim's
  `RelicFactory.PullNextRelicFromFront(rs, player)`) already did. Same stream, same rarity roll.
- YUMMY_COOKIE — sfx strings only (also in the owner's index).

## Blocked on batch 1 (kernel) — not ported here

- WINGED_BOOTS, SILVER_CRUCIBLE, LASTING_CANDY, MASSIVE_SCROLL, POTION_BELT — `IsAllowed` -> `IsAllowedInternal`
  (Models/RelicModel.cs:533-549 sealed IsAllowed: Blitz blacklist, Helpers/RelicLists.cs notAllowedLateInAct3, then
  IsAllowedInternal). POTION_BELT's new IsAllowedInternal (late act 3 -> not Blitz) only differs in Blitz.
- OLD_COIN, PLANISPHERE, MEAL_TICKET, LUCKY_FYSH, JUZU_BRACELET, GIRYA, DRAGON_FRUIT, BOOK_OF_FIVE_RINGS — per-relic
  `IsAllowed => IsBeforeAct3TreasureChest` removed; the same relics are in RelicLists.notAllowedLateInAct3 (floor >= 41,
  RelicModel.cs:556-565). Behaviour is identical while the sim keeps the overrides; drop them when batch 1 lands the sealed
  IsAllowed.
- ALCHEMICAL_COFFER, DELICATE_FROND, DISTINGUISHED_CAPE, NEOWS_BONES, PHIAL_HOLSTER — Niche -> `PlayerRng.NonCombatGeneration`
  (AlchemicalCoffer.cs:82, DelicateFrond.cs:60, DistinguishedCape.cs:138, NeowsBones.cs:81/:126, PhialHolster.cs:77); the
  stream is added by batch 1 (env/v0113-p1, PlayerRngType.NonCombatGeneration / RelicModel.NonCombatGenerationRng).
- PAELS_EYE — `ShouldTakeExtraTurn` -> `ShouldTakeExtraTurnEarly`: new kernel hook.
- WUPPY (+ WUPPYS_LOYALTY_POWER) — needs the new `ModifyPreBlockDamageTarget` hook (Hooks/Hook.cs, CreatureCmd.cs) and
  `RestoreRestSiteOption` (Entities.RestSite, batch 1).
- STORYTELLER, SONG_BOW, WHITTLING_KNIFE, TWINE (+ AIM_POWER) — need `ValueProp.FromArrow` / arrow hooks (kernel) and HEAVY_SHOT.
- KI_VERSE_POWER, TUNE, VIOLENT_CHORD, MOTIF, LOST_LUTE, CONDUCTORS_BATON (+ power) — need MelodyCmd / CardTag.Wah/Cho/Ki (kernel).
- HONING_POWER — ValueProp.FromArrow (kernel).
- MYTHIC_FORM_POWER — needs TarotCards.All + CardModel.IsAllowedInRun (kernel / batch 2).
- SHOW_OFF_POWER — calls the SHOW_OFF card's IncreaseAim (batch 2) and is arrow/aim content.
- OCARINA — the melody-tag card filter (`_melodyTags`, static ctor InitializeArray, "OpCode not supported") is not readable in
  the decompile: needs the IL.
