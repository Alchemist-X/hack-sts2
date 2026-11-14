# v0.113.0 Fool content batch C6: melody powers, CONDUCTORS_BATON, OCARINA, BOTTLED_SONG

Game files: `output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.<Kind>/<Class>.cs` (cited per rule in each sim file); async
bodies read through `decompiled-d009478a`. Tests: `sim/Sts2Sim.Tests/V0113FoolC6Tests.cs` (prefix `Test_V0113FoolC6_` omitted
below). Checked against the decompiled source only, never against the running game.

| id | game file | what it does | tests |
|---|---|---|---|
| LULLABY | Models.Cards/Lullaby.cs | 0, Power, Rare, Self; PowerVar `LullabyPower` 20; applies LULLABY_POWER; upgrade: Innate | ModelsAreRegistered..., CardDefsBaseAndUpgrade, CardsApplyTheirPowerWithTheVarAmount, LullabyAppliedAfterAllThreeWaitsForNextTurn |
| MOTIF | Models.Cards/Motif.cs | 2, Power, Uncommon, Self; PowerVar `MotifPower` 1; applies MOTIF_POWER; upgrade: cost 1 | CardDefsBaseAndUpgrade, CardsApplyTheirPowerWithTheVarAmount |
| SONG_PATH | Models.Cards/SongPath.cs | 1, Power, Uncommon, Self; PowerVar `SongPathPower` 5 (+2); applies SONG_PATH_POWER | CardDefsBaseAndUpgrade, CardsApplyTheirPowerWithTheVarAmount |
| VIOLENT_CHORD | Models.Cards/ViolentChord.cs | 1, Power, Uncommon, Self; PowerVar `ViolentChordPower` 9 (+3); applies VIOLENT_CHORD_POWER | CardDefsBaseAndUpgrade, CardsApplyTheirPowerWithTheVarAmount |
| TUNE | Models.Cards/Tune.cs | 2, Power, Uncommon, Self; EnergyVar `Energy` 1; applies TUNE_POWER Energy; upgrade: cost 1 | CardDefsBaseAndUpgrade, CardsApplyTheirPowerWithTheVarAmount |
| LOST_LUTE | Models.Cards/LostLute.cs | 3, Power, Ancient, Self; PowerVar `LostLutePower` 1; applies LOST_LUTE_POWER; upgrade: cost 2 | CardDefsBaseAndUpgrade, CardsApplyTheirPowerWithTheVarAmount |
| LULLABY_POWER | Models.Powers/LullabyPower.cs | Buff Counter; once per turn, when an own card play finishes with Wah, Cho and Ki all played this turn (combat in progress): Amount block, Unpowered; flag set in AfterApplied if all three were already played; reset at the owner's BeforeSideTurnStart; flag cloned and hashed | LullabyBlocksOnceWhenAllThreeMelodiesArePlayed, LullabyAppliedAfterAllThreeWaitsForNextTurn, LullabyNeedsTheCombatInProgress |
| MOTIF_POWER | Models.Powers/MotifPower.cs | Buff Counter; own card: n = its melody tags (Wah, Cho, Ki) whose started-plays-this-turn count is exactly 1; draw n x Amount | MotifDrawsOnTheFirstPlayOfEachTag, MotifScalesWithAmountAndIgnoresReplays |
| SONG_PATH_POWER | Models.Powers/SongPathPower.cs | Buff Counter; own Cho card that is the first started Cho play this turn: Amount block, Unpowered | SongPathBlocksOnTheFirstChoPlayOnly |
| VIOLENT_CHORD_POWER | Models.Powers/ViolentChordPower.cs | Buff Counter; own Wah card that is the first started Wah play this turn: Amount Unpowered damage to all hittable enemies (dealer the owner) | ViolentChordHitsAllEnemiesOnTheFirstWahPlay |
| TUNE_POWER | Models.Powers/TunePower.cs | Buff Counter; AfterSideTurnEnd of a non-enemy side, if the owner finished a Ki play this turn: FREE_CARD_POWER Amount (applier the owner) | TuneGivesFreeCardsAtTheEndOfAKiTurn, TuneAndFreeCardThroughTheTurnLoop |
| FREE_CARD_POWER | Models.Powers/FreeCardPower.cs | Buff Counter; own cards in hand / play pile cost 0 energy (TryModifyEnergyCostInCombatLate); each own card played from hand / play: Decrement | FreeCardPowerMakesHandCardsFreeAndSpendsOnePerPlay, TuneAndFreeCardThroughTheTurnLoop |
| LOST_LUTE_POWER | Models.Powers/LostLutePower.cs | Buff Counter; MOTIF_POWER's count n; AutoPlayFromDrawPile(n x Amount, Top, forceExhaust false) | LostLuteAutoplaysFromTheDrawPileOnFirstTagPlays |
| CONDUCTORS_BATON_POWER | Models.Powers/ConductorsBatonPower.cs | Buff Single; powered attack damage to the owner x DamageDecrease 0.75; removed at AfterSideTurnStart of the owner's side | ConductorsBatonPowerReducesPoweredAttacksUntilTheOwnersTurn, ConductorsBatonThroughTheTurnLoop |
| CONDUCTORS_BATON | Models.Relics/ConductorsBaton.cs | Rare relic; first own card play in a turn with MelodiesThisTurn >= 3 (combat in progress): CONDUCTORS_BATON_POWER 1; flag reset at the owner's BeforeSideTurnStart, hashed | ConductorsBatonGivesThePowerOncePerTurnAtThreeMelodies, ConductorsBatonThroughTheTurnLoop |
| OCARINA | Models.Relics/Ocarina.cs (body: GAPS.md 4) | Uncommon relic; BeforeHandDraw of the owner on turn <= 1: one GetDistinctForCombat (CombatCardGeneration) pick from the melody cards of the unlocked character pools, into the hand | OcarinaMelodyCardsComeFromThePoolsInOrder, OcarinaGeneratesOneMelodyCardIntoTheHand, OcarinaOnlyOnTurnOneForItsOwner |
| BOTTLED_SONG | Models.Potions/BottledSong.cs (body: GAPS.md 4) | Uncommon, CombatOnly, AnyPlayer potion; for Wah, Cho, Ki in that order one GetDistinctForCombat (CombatCardGeneration) pick with that tag from the unlocked character pools, SetToFreeThisTurn; all to the owner's hand | BottledSongOneFreeCardPerMelodyInWahChoKiOrder, BottledSongDrawsOncePerTagWithTheGenerationRng, BottledSongUseWithTheFivePortedPoolsAddsNothing |
