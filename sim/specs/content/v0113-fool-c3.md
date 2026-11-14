# v0.113.0 Fool, content batch C3: Aim, arrow powers, Fool relics, PRECISION_POTION

Game source: `output/decompiled/v0.113.0/MegaCrit.Sts2.Core.<Ns>/<Class>.cs`, read through the reference decompile
`decompiled-d009478a`. Tests: `sim/Sts2Sim.Tests/V0113FoolC3Tests.cs` (prefix `Test_V0113FoolC3_`); every card is also covered by
`CardRegistration`, every power by `PowerRegistration`, relics and the potion by `RelicAndPotionRegistration`. Nothing here was
checked against the running game.

| id | game file | what it does | tests |
|---|---|---|---|
| ARCHERY | Models.Cards/Archery.cs | 1 Power Unc Self; ARCHERY_POWER = var "AimPower" 4 (+1) | ArcheryGivesAimAtTheStartOfEachOwnTurn |
| NOCK | Models.Cards/Nock.cs | 0 Skill Common Self; AIM_POWER 5 (+2) | NockGivesAimAndUpgradeAddsTwo, AimFromC3SourcesFeedsTheNextArrowAttack |
| BRACE | Models.Cards/Brace.cs | X Skill Unc Self (canonical cost 0); X separate AIM_POWER 8 (+3) applications | BraceAppliesAimOncePerEnergyOfX |
| SHOW_OFF | Models.Cards/ShowOff.cs | 1 Skill Rare Self, Exhaust; vars BaseAim 5, AimPower = CurrentAim, ShowOffPower 2 (+1); AIM_POWER CurrentAim, then an instanced SHOW_OFF_POWER bound to this card; IncreaseAim grows this card and its deck version; CurrentAim/IncreasedAim live in a CardExtraState (hashed, cloned) | ShowOffKillGrowsTheCardAndItsDeckVersion, ShowOffPowersAreInstancedPerPlay, ShowOffDowngradeAndCloneKeepTheGrowth |
| YAH | Models.Cards/Yah.cs | 1 Power Rare Self; YAH_POWER = Energy 1 (+1) | YahGivesEnergyOnTheFirstDislodgeOfYourArrowEachTurn |
| QUIVER | Models.Cards/Quiver.cs | 1 Power Rare Self; Repeat 1 (+1) x ArrowCmd.GainArrowSlot | QuiverAddsSlotsThatShootAtOnce |
| EXPLOSIVE_ARROWS | Models.Cards/ExplosiveArrows.cs | 1 Power Rare Self; EXPLOSIVE_ARROWS_POWER 6 (+2) | ExplosiveArrowsDamagesAllHittableEnemiesWhenYourArrowImpales |
| HONING | Models.Cards/Honing.cs | 3 (2) Power Rare Self; HONING_POWER 50 | HoningMultipliesOnlyYourPoweredArrowDamage |
| SERRATED_ARROWS | Models.Cards/SerratedArrows.cs | 1 Power Unc Self; SERRATED_ARROWS_POWER 25 (+25) | SerratedArrowsMultipliesPoweredDamageToImpaledTargets |
| ARCHERY_POWER | Models.Powers/ArcheryPower.cs | Counter; owner's AfterSideTurnStart: AIM_POWER Amount | ArcheryGivesAimAtTheStartOfEachOwnTurn |
| SHOW_OFF_POWER | Models.Powers/ShowOffPower.cs | Counter, Instanced; an other-side death whose powers all trigger fatal: card IncreaseAim(Amount), remove; removed at owner's AfterSideTurnEnd; stores the card's instance id and deck-version id | ShowOffKillGrows..., ShowOffPowerIgnoresMinionsAndEndsWithTheTurn, ShowOffPowersAreInstancedPerPlay |
| YAH_POWER | Models.Powers/YahPower.cs | Counter; first dislodge of the owner's arrow each turn: +Amount energy; flag reset at owner's BeforeSideTurnStart (hashed bool) | YahGivesEnergy..., YahIgnoresADestroyedArrow |
| EXPLOSIVE_ARROWS_POWER | Models.Powers/ExplosiveArrowsPower.cs | Counter; AfterArrowImpaled with the power's first arrow owned by the owner: Amount Unpowered damage to every hittable enemy | ExplosiveArrowsDamages... |
| HONING_POWER | Models.Powers/HoningPower.cs | Counter; owner's powered FromArrow damage x (1 + Amount/100) | HoningMultiplies..., AimFromC3SourcesFeedsTheNextArrowAttack |
| SERRATED_ARROWS_POWER | Models.Powers/SerratedArrowsPower.cs | Counter; powered damage by the owner or its pets to a target with any IMPALED_POWER x (1 + Amount/100) | SerratedArrowsMultiplies... |
| SONG_BOW | Models.Relics/SongBow.cs | Starter; combat room entered: AIM_POWER 6 | SongBowGivesAimOnEnteringACombatRoom |
| STORYTELLER | Models.Relics/Storyteller.cs | Starter (event pool); combat room: AIM_POWER 12; owner's BeforeSideTurnEnd: AIM_POWER "EndOfTurnAim" 3 | StorytellerGivesAim..., TouchOfOrobasTurnsSongBowIntoStoryteller |
| WHITTLING_KNIFE | Models.Relics/WhittlingKnife.cs | Uncommon; owner's shuffle: AIM_POWER 5 | WhittlingKnifeGivesAimOnYourShuffle |
| TWINE | Models.Relics/Twine.cs | Rare; every dislodge of the owner's arrow: 4 Unpowered block | TwineBlocksOnEveryDislodgeOfYourArrow |
| PRECISION_POTION | Models.Potions/PrecisionPotion.cs | Common, CombatOnly, AnyPlayer; AIM_POWER 21 on the target, applier = potion owner | PrecisionPotionGivesTheTargetAim |
