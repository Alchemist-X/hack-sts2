# v0.111.0 -> v0.113.0, batch 3 (relics, potions, powers): port index

Rule truth: `output/decompiled/v0.113.0` (citations below are into that tree). Packets: the version-delta run of
2026-11-14 (scratchpad, not committed).

## New models

- EXTRA_TURN_POWER — Models.Powers/ExtraTurnPower.cs:12 — AmbergrisPower's rule under a new id, now visible (:87); AMBERGRIS applies it (Models.Potions/Ambergris.cs:92). AMBERGRIS_POWER stays registered (old saves / old corpora; removal is batch 1's VersionExclusive call).
- BATH_ROBES — Models.Relics/BathRobes.cs:13 — BeforeCombatStart heals to full once in a boss room (:48-64); AfterRoomEntered status only (:108-117); WasUsed hashed.
- BATH_TOWEL — Models.Relics/BathTowel.cs:15 — AfterPlayerTurnStartLate, turn 1: Heal(8) (:52-55).
- MIGHTY_WINGS — Models.Relics/MightyWings.cs:18 — AfterDamageGiven: powered attack by owner or its Osty, TotalDamage >= 30 -> Strength 2, applier null (:61-64).
- OBSIDIAN_VICE — Models.Relics/ObsidianVice.cs:19 — BeforeSideTurnEnd: 1 x hand size unpowered damage to a Rng.CombatTargets pick of the hittable enemies (:58-68).
- THUMBSCREW — Models.Relics/Thumbscrew.cs:7 — ModifyAttackHitCount: owner's Attack card with > 1 hit gets +1 (:11-25).
- TORMENTOUS_COLLAR — Models.Relics/TormentousCollar.cs:20 — BeforeSideTurnStart, elite room, turn 1: Weak 2 to every hittable enemy (:61-65).

Registration (pool / catalog lines) belongs to batch 1: EventRelicPool gains BATH_ROBES, BATH_TOWEL, BYRDINE, MIGHTY_WINGS,
OBSIDIAN_VICE, STORYTELLER, THUMBSCREW, TORMENTOUS_COLLAR, WUPPY (Models.RelicPools/EventRelicPool.cs; order as there).

## Rule edits

- AMBERGRIS — Models.Potions/Ambergris.cs:92 — EXTRA_TURN_POWER instead of AMBERGRIS_POWER.
- THORNS_POWER — Models.Powers/ThornsPower.cs:58 — Omnislice clause removed.
- BUFFER_POWER — Models.Powers/BufferPower.cs:91-94 — Brightest Flame's HP loss is not prevented.
- DRAW_CARDS_NEXT_TURN_POWER — Models.Powers/DrawCardsNextTurnPower.cs:94 — removed in AfterModifyingHandDraw (was AfterSideTurnStart).
- ENTROPY_POWER — Models.Powers/EntropyPower.cs:106 — transform rng CombatCardGeneration.
- LETHALITY_POWER — Models.Powers/LethalityPower.cs:44 — `cardPlay != null` in the in-play term.
- NIGHTMARE_POWER — Models.Powers/NightmarePower.cs:170 — selected clone gets EndOfTurnCleanup.
- DOOM_POWER — Models.Powers/DoomPower.cs:269 — DoomKill skips dead / out-of-combat creatures.
- JUGGLING_POWER — Models.Powers/JugglingPower.cs:126-155 — third attack marked in BeforeCardPlayed, cloned in AfterCardPlayed.
- PHANTOM_BLADES_POWER — Models.Powers/PhantomBladesPower.cs:31-42 — Retain via TryModifyKeywordsInCombat (dynamic), no permanent keyword.
- RITUAL_POWER — Models.Powers/RitualPower.cs:118-124 — WasJustAppliedByEnemy only on the enemy side's turn.
- STAMPEDE_POWER — Models.Powers/StampedePower.cs:73 — rng CombatCardSelection (was Shuffle).
- SIC_EM_POWER — Models.Powers/SicEmPower.cs:167 — InstancedPerApplier.
- SHRINK_POWER — Models.Powers/ShrinkPower.cs:60 — not removed when the dead applier is a player.
- ARCHAIC_TOOTH — Models.Relics/ArchaicTooth.cs:104 — FOOLISH_SHOT -> DIVINE_SHOT.
- TOUCH_OF_OROBAS — Models.Relics/TouchOfOrobas.cs:108 — SONG_BOW -> STORYTELLER.
- BING_BONG — Models.Relics/BingBong.cs:52 — CardsToSkip removed.
- BOOK_REPAIR_KNIFE — Models.Relics/BookRepairKnife.cs:25 — counts enemies only.
- BRILLIANT_SCARF — Models.Relics/BrilliantScarf.cs:34 — CardsVar 6.
- JEWELED_MASK — Models.Relics/JeweledMask.cs:67 — SetToFreeThisCombat.
- KUSARIGAMA — Models.Relics/Kusarigama.cs:287 — counter reset at combat end.
- LETTER_OPENER — Models.Relics/LetterOpener.cs:285-286 — reset order (display only).
- RINGING_TRIANGLE — Models.Relics/RingingTriangle.cs:94 — RETAIN_HAND_POWER(1) on entering a combat room.
- VELVET_CHOKER — Models.Relics/VelvetChoker.cs:47-54 — count from the combat history.
- BURNING_STICKS / PERMAFROST / RAINBOW_RING — BurningSticks.cs:56, Permafrost.cs:58, RainbowRing.cs:85 — flag / counter set before the effect.
- JOSS_PAPER — Models.Relics/JossPaper.cs:278-280 — counter reduced before the draw.
- POWER_CELL — Models.Relics/PowerCell.cs:59-60 — non-Innate shuffled first, then Innate.

## Checked, no rule change in the sim

EXPLOSIVE_AMPOULE, FOUL_POTION, GALVANIC_POWER, HAUNT_POWER, SERPENT_FORM_POWER, THUNDER_POWER, FORGOTTEN_SOUL, FUR_COAT,
PARRYING_SHIELD, TINGSHA (label renumbering only); SANDPIT_POWER, INFESTED/RAVENOUS/REATTACH/STOCK/SURPRISE_POWER,
GREMLIN_HORN (AfterDeath / Kill signature only, kernel B4; Reattach also node calls); PAPER_CUTS_POWER, LEAFY_POULTICE,
SERE_TALON (LoseMaxHp signature only); DUSTY_TOME (null guard); WHISPERING_EARRING (selector stack, kernel);
SCROLL_BOXES (rng passed in, same stream); MEMBERSHIP_CARD (LocalContext check, single-player no-op); LORDS_PARASOL
(purchase lock refactor, kernel purchase wrapper); YUMMY_COOKIE (sfx strings).
