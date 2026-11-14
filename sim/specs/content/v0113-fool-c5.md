# v0.113.0 Fool content batch C5: Ki cards and melody counters

Game files: `output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/<Class>.cs` (powers: `Models.Powers`). Tests:
`sim/Sts2Sim.Tests/V0113FoolC5Tests.cs` (prefix `Test_V0113FoolC5_`; every model is also in `RegistrationFollowsTheDecompile` and
`UpgradesFollowTheDecompile`). KI_REST was ported with the melody kernel (tests in `V0113FoolMelodyKernelTests`). Not checked
against the running game.

- KI_CHANT, KiChant.cs (369): 1 Skill Common Self, Ki, Cards 3 (+1). Shuffle if the draw pile is empty; if it is shorter than Cards and the discard pile has cards, shuffle and put the old draw cards back on top in their old order; pick 1 of the top Cards for the hand, discard the rest of them. Tests: KiChantOffersTheTopThreeAndDiscardsTheRest, KiChantUpgradedOffersFour, KiChantShortDrawPileShufflesAndRequeuesOnTop, KiChantShortDrawPileWithoutDiscardOffersWhatIsThere, KiChantEmptyDrawPileShufflesFirst, KiChantNothingToSeeAndSingleCard.
- KI_HOP, KiHop.cs (223): 1 Attack Common AnyEnemy, Ki, Damage 7 (+1), Cards 2 (+1). Hit; draw Cards if the target was impaled (any arrow) before the hit. Tests: KiHopDrawsOnlyIfTheTargetWasImpaledBeforeTheHit, KiHopReadsImpaledBeforeTheHit.
- KI_VERSE, KiVerse.cs (169): 1 Skill Rare Self, Ki, var KiVersePower 1 (+1). Apply KI_VERSE_POWER. Tests: KiVerseAppliesItsPower.
- KI_VERSE_POWER, Models.Powers/KiVersePower.cs (194): Buff Counter. +1 play for the owner's Wah/Cho/Ki cards, then decrement by 1; removed at the end of a side turn the owner took part in. Tests: KiVersePowerReplaysEachMelodyCardOnce, KiVersePowerWahCardAndStackAndOwnerOnly, KiVersePowerIsRemovedAtTheEndOfTheOwnersSideTurn.
- KI_WHIP, KiWhip.cs (191): 1 Attack Common AnyEnemy, Ki (game: `Tags` override; sim: CanonicalTags), Damage 5 (+1), Energy 2 (+1). Hit, then ENERGY_NEXT_TURN Energy. Tests: KiWhipHitsAndGivesEnergyNextTurn.
- CODA, Coda.cs (173): 6 Attack Rare AnyEnemy, Damage 40 (+15). Own cost listener: cost above 0 minus 2 per melody played this turn, floor 0. Tests: CodaCostsTwoLessPerMelodyFloorZero, CodaDealsItsDamage.
- HARMONIC_SHIELD, HarmonicShield.cs (150): 1 Skill Uncommon Self, GainsBlock, CalculationBase 0, CalculationExtra 5 (+2), CalculatedBlock (Move) = 5 x melodies this turn. Tests: HarmonicShieldBlocksFivePerMelody, HarmonicShieldBlockIsPoweredByDexterity.
- RHYTHM_STRIKE, RhythmStrike.cs (142): 0 Attack Uncommon AnyEnemy, Strike, Damage 4 (+1), CalculatedHits = 1 + melodies this turn. Tests: RhythmStrikeHitsOncePlusOncePerMelody.
- STEADY_CADENCE, SteadyCadence.cs (159): 1 Attack Uncommon AnyEnemy, Damage 10 (+3), CalculatedCards = melodies this turn. Hit, then draw CalculatedCards. Tests: SteadyCadenceDrawsOnePerMelody.
