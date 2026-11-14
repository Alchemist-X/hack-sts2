# v0.113.0 Fool batch C1 (Shoot cards) index

Decompile paths are relative to `output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/`; bodies read through
decompiled-d009478a. Dropped everywhere: anims, SFX, hit FX, hover tips, ShouldGlowRedInternal. Tests are in
`sim/Sts2Sim.Tests/V0113FoolC1Tests.cs` (prefix `Test_V0113FoolC1_`); every card is also in `Registration`,
`BaseValuesAndUpgrades`, `EveryShotDealsNothingWithoutAnArrow` and (except THE_SHOT, FLORESCENCE) `EveryShotImpalesWithOneArrow`.
FOOLISH_SHOT and MELODIC_SHOT were ported with the kernel.

- QUICK_SHOT — QuickShot.cs — cost 0 Common; arrow attack 10 (+3) — QuickShotHitsOnceAndTakesTheLastSlot
- HEAVY_SHOT — HeavyShot.cs — cost 2 Common; arrow attack 20 (+5); vars Damage, AimMultiplier 2; IModifyAimAmount doubles Aim — HeavyShotDoublesAimAndSpendsTheUnmultipliedAmount, HeavyShotReadsTheMultiplierFromItsOwnVar
- HOBBLING_SHOT — HobblingShot.cs — cost 1 Uncommon; arrow attack 13 (+1); only if an arrow was shot: Weak Power then Vulnerable Power (1, +1) — HobblingShotAppliesWeakThenVulnerableOnlyWhenItShot, HobblingShotDebuffsEvenWhenTheShotKills
- BLOSSOM_SHOT — BlossomShot.cs (body: GAPS.md 2) — cost 2 Uncommon; Func-path shot: AttackCommand 11 (+3), then Stretch = sum of TotalDamage + Overkill over all hits, before the impale — BlossomShotGainsStretchFromDamageBeforeBlockAndBeforeTheImpale, BlossomShotCountsOverkillAndEveryHitAndGivesTheArrowBackOnAKill, BlossomShotOnADeadTargetDoesNothing
- RAIN_SHOT — RainShot.cs (body: GAPS.md 3) — cost 1 Common; TryShootArrow, AttackContext, ImpaleTarget with one CreatureCmd.Damage 12 (+3) Move|FromArrow, removes AIM_POWER and QUIETUS_POWER, splash TotalDamage + Overkill to other hittable enemies (Move, Cap) — RainShotHitsOnceRemovesAimAndQuietusAndSplashesUnderCap, RainShotSplashesBlockedDamageAndOverkill, RainShotSplashCountsAsAPoweredHitOnAnImpaledNeighbour, RainShotAloneHasNoSplashAndADeadTargetSpendsNothing
- RAPID_SHOT — RapidShot.cs — cost 1 Uncommon; arrow attack 3 x HitCount 3 (+1 hit) — RapidShotHitsHitCountTimesBeforeTheImpale
- REPEAT_SHOT — RepeatShot.cs — cost X Rare; X > 0: arrow attack 15 (+5) x X; X = 0: nothing, no AfterArrowShot — RepeatShotHitsXTimesAndDoesNotShootAtXZero
- SKY_SHOT — SkyShot.cs — cost 1 Rare, Exhaust + Innate; arrow attack 30 (+10) — SkyShotExhaustsAndIsInnate
- DIVINE_SHOT — DivineShot.cs — cost 0 Ancient, Retain; arrow attack 40 (+10) — DivineShotRetainsAndHits
- TRICK_SHOT — TrickShot.cs — cost 1 Uncommon; arrow attack 12 (+3); result pile Hand instead of Discard while the owner has an available arrow (read before OnPlay) — TrickShotReturnsToTheHandWhenItHadAnArrow, TrickShotResultLocationKeepsExhaust
- THE_SHOT — TheShot.cs — cost 1 Token; arrow attack CalculationBase 0 + ExtraDamage 10 (+3) x CardsExhaustedByFlorescence (CardExtraState, tag 0xCA40) — TheShotDamageIsExtraTimesCardsExhausted, TheShotWithNoBuffShootsForZero, TheShotStateIsClonedAndHashed
- FLORESCENCE — Florescence.cs — cost 0 Rare Skill Self, Exhaust; exhausts every Shoot card not in the exhaust pile (Hand, Draw, Discard, Play order), then a THE_SHOT (upgraded if this is) with BuffFromFlorescence(count) into the hand — FlorescenceExhaustsEveryShootCardOutsideTheExhaustPileAndMakesTheShot, UpgradedFlorescenceMakesAnUpgradedTheShotAndCountsZero
