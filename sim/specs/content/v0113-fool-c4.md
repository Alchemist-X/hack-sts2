# v0.113.0 Fool content, batch C4 (Wah and Cho cards)

Game files: `output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/<Class>.cs`; OnPlay order read through the
reference decompile `decompiled-d009478a` (the flat state machines list the awaits out of order). Tests:
`sim/Sts2Sim.Tests/V0113FoolC4Tests.cs`; every card is also checked by `Test_V0113FoolC4_RegistrationFollowsTheDecompile`
(id, class, cost, type, rarity, target, tags, keywords, GainsBlock, var keys in order) and
`Test_V0113FoolC4_VarValuesAndUpgrades`. WAH_BLAST and CHO_LIMBS were ported with the melody kernel (not in this batch).

- WAH_CHO, WahCho.cs: 0-cost Attack [Wah, Cho]; gain 3 (+2) block, then 3 (+2) damage. Test_V0113FoolC4_WahChoBlocksAndHitsForZero
- WAH_CHO_KI, WahChoKi.cs: 1-cost Rare Attack [Wah, Cho, Ki]; 9 (+3) block, 9 (+3) damage, draw 1 (+1). Test_V0113FoolC4_WahChoKiBlocksHitsThenDraws
- WAH_HAMMER, WahHammer.cs: 1-cost Attack [Wah]; 9 (+3) damage; a CardListener ModifyDamageMultiplicative doubles damage whose cardSource is this card against a target with IMPALED_POWER. Test_V0113FoolC4_WahHammerDoublesOnlyItsOwnDamageAgainstAnImpaledTarget
- WAH_KI, WahKi.cs: 1-cost Attack [Wah, Ki]; 2 (+2) x HitCount 2 (no FromArrow), then ENERGY_NEXT_TURN 1, then DRAW_CARDS_NEXT_TURN 1. Test_V0113FoolC4_WahKiHitsTwiceThenGivesEnergyAndDrawNextTurn
- WAH_SWEEP, WahSweep.cs: 1-cost Attack [Wah]; 8 (+3) to all enemies. Test_V0113FoolC4_WahSweepHitsAllEnemies
- WAH_SYMPHONY, WahSymphony.cs: 2-cost Rare Attack [Wah]; 6 + 4 (+2) x the owner's Wah/Cho/Ki cards in hand, draw, discard, exhaust and play piles (itself included) to all enemies. Test_V0113FoolC4_WahSymphonyCountsMelodyCardsInAllFivePilesIncludingItself
- WAH_TOUCH, WahTouch.cs: 1-cost Attack [Wah]; 6 (+2) damage, then Vulnerable 1 (+1) on the target. Test_V0113FoolC4_WahTouchHitsThenAppliesVulnerable
- CHO_BARBS, ChoBarbs.cs: 1-cost Skill [Cho]; 7 (+2) block, then CHO_BARBS_POWER 3 (+1) (temporary Thorns). Test_V0113FoolC4_ChoBarbsBlocksAndGivesTemporaryThorns
- CHO_CHORUS, ChoChorus.cs: 3-cost Rare Skill [Cho]; 12 (+3) block, then autoplays (target null) a snapshot of the hand's Wah or Ki cards in hand order. Test_V0113FoolC4_ChoChorusAutoplaysWahAndKiHandCardsInHandOrder
- CHO_FIRM, ChoFirm.cs: 1-cost Skill [Cho]; 6 (+2) block, twice when the owner has an available arrow (read once, before the first block). Test_V0113FoolC4_ChoFirmBlocksTwiceWithAnAvailableArrow
- CHO_KI, ChoKi.cs: 1-cost Skill [Cho, Ki]; reads STRETCH_POWER, gains 8 (+3) block, then re-applies the amount read if > 0. Test_V0113FoolC4_ChoKiReadsStretchBeforeTheBlockAndAppliesItAgain
- CHO_READY, ChoReady.cs: 1-cost Skill [Cho]; 8 (+3) block, then AIM_POWER 3 (+2). Test_V0113FoolC4_ChoReadyBlocksAndGivesAim

Clone and hash: Test_V0113FoolC4_PlaysCloneAndHashConsistently. None of these cards keeps state.
