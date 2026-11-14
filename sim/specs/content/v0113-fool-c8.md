# v0.113.0 Fool content batch C8: tarots, Mythic Form, Stretch cards, the rest

Game files: `output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/<Class>.cs` and `...Models.Powers/<Class>.cs`
(state machines read through the reference decompile `decompiled-d009478a` where noted in the def). Tests:
`sim/Sts2Sim.Tests/V0113FoolC8Tests.cs` (every model is also in `Test_V0113FoolC8_RegistrationFollowsTheDecompile`:
id, class slug, version, cost, type, rarity, target, keywords, tags, var keys in order, base and upgraded values,
upgraded cost). Checked against the decompiled code only, never against the running game.

| id | game file | what it does | tests |
|---|---|---|---|
| JUDGEMENT | Cards/Judgement.cs | 0 Skill Token AnyEnemy, Exhaust; IntVar `Threshold` 30 (+10); a living target with HP <= Threshold is set to 0 HP (dies) | `JudgementKillsAtOrBelowTheThreshold` |
| THE_FOOL | Cards/TheFool.cs | 0 Skill Token Self, Exhaust; `Cards` 2 (+1); Cards times auto-play a hand card picked by StableShuffle on CombatCardSelection among non-Unplayable cards, else among all hand cards | `TheFoolAutoPlaysRandomPlayableHandCards`, `TheFoolFallsBackToUnplayableCards`, `EncoreCountsTheCardBeingPlayed` |
| THE_EMPRESS | Cards/TheEmpress.cs | 0 Skill Token AnyEnemy, Exhaust; DynamicVar `Power` 3 (+1); Weak, then Vulnerable, both `Power` | `TheEmpressAppliesWeakThenVulnerable` |
| THE_HANGED_MAN | Cards/TheHangedMan.cs | 0 Skill Token Self, Exhaust; `HpLoss` 6 (-3); self-damage Unblockable/Unpowered/Move, then EXTRA_TURN_POWER 1 with the owner as applier | `TheHangedManLosesHpAndGrantsAnExtraTurnFromTheOwner` |
| THE_HIEROPHANT | Cards/TheHierophant.cs | 0 Skill Token Self, Exhaust; `Cards` 3 (+1); that many distinct unlocked Colorless cards (GetDistinctForCombat, CombatCardGeneration), each -1 cost this turn or until played, into the hand | `TheHierophantAddsDiscountedDistinctColorlessCards` |
| STRENGTH | Cards/Strength.cs | 0 Skill Token Self, Exhaust; `StrengthPower` 4 (+1) Strength | `StrengthAndDeath` |
| DEATH | Cards/Death.cs | 0 Skill Token AnyEnemy, Exhaust; `DoomPower` 75 (+24) Doom on the target | `StrengthAndDeath` |
| THE_DEVIL | Cards/TheDevil.cs | 0 Skill Token Self, Exhaust; exhaust the whole hand, then auto-play that many cards from the top of the draw pile, upgrading each first when THE_DEVIL is upgraded | `TheDevilExhaustsTheHandAndAutoPlaysThatManyFromTheTop`, `UpgradedTheDevilUpgradesTheAutoPlayedCards` |
| THE_HERMIT | Cards/TheHermit.cs | 0 Skill Token Self, Exhaust; `Cards` 2 (+1); choose 1 hand card: a Curse is exhausted, anything else discarded; then draw Cards | `TheHermitDiscardsOrExhaustsACurseThenDraws` |
| MYTHIC_FORM | Cards/MythicForm.cs | 3 Power Rare Self, CanBeGeneratedInCombat false, no vars; MYTHIC_FORM_POWER 1, and IncrementUpgraded on it when upgraded | `MythicFormAppliesThePowerAndCountsUpgrades` |
| MYTHIC_FORM_POWER | Powers/MythicFormPower.cs | Buff Counter, `Upgraded` (int, hashed); at its player's BeforeHandDraw, Amount tarots by NextItem on CombatCardSelection over TarotCards.AllowedInRun, the first Upgraded of them upgraded, into the hand | `MythicFormPowerDrawsTarotsAtHandDrawUpgradedFirst`, `MythicFormPowerClonesAndHashesUpgraded`, `TarotListIsCompleteAndOrdered` |
| BOUNCE | Cards/Bounce.cs | 1 Skill Rare Self; `StretchPower` 10 (+3) Stretch; card listener: at its owner's BeforeHandDraw, if it was played last player turn and is not in the hand, it moves to the hand | `BounceGivesStretchAndReturnsAfterBeingPlayedLastTurn` |
| DEEP_STRETCH | Cards/DeepStretch.cs | 1 Skill Common Self; `Cards` 1, `StretchPower` 7 (+3); Stretch, then draw 1 | `DeepStretchGivesStretchThenDraws` |
| HIDDEN_ROOTS | Cards/HiddenRoots.cs | 1 Power Uncommon Self; `HiddenRootsPower` 3 (+1); applies HIDDEN_ROOTS_POWER (ported earlier, rechecked: Stretch Amount at its side's turn start) | `HiddenRootsAppliesItsPowerWhichGivesStretchEachTurn` |
| SIMPLETON | Cards/Simpleton.cs | 2 (1) Power Rare Self; `SimpletonPower` 1; applies SIMPLETON_POWER (ported earlier, rechecked) | `SimpletonAppliesItsPower` |
| TIMBER | Cards/Timber.cs | 3 Attack Uncommon AnyEnemy; `Damage` 20 (+5) Move, `OnKillDamage` 30 (+5) Move; if the hit kills, OnKillDamage to all opponents | `TimberSplashesAllEnemiesOnlyOnAKill` |
| ENCORE | Cards/Encore.cs | 0 Skill Rare Self; `Energy` 1, `Cards` 2 (+1), `EncorePower` 1; gain energy, draw, ENCORE_POWER | `EncoreGainsEnergyDrawsAndLimitsTheRestOfTheTurn` |
| ENCORE_POWER | Powers/EncorePower.cs | Debuff Counter; remembers own cards whose play starts (ids) and counts finished ones; ShouldPlay false once played + being played >= Amount (so the legal actions drop every play); removed at its owner's side turn end | `EncoreGainsEnergyDrawsAndLimitsTheRestOfTheTurn`, `EncoreCountsTheCardBeingPlayed`, `EncorePowerClonesAndHashesItsCounters` |

Corrections to PLAN.md 1.2 found while porting: THE_EMPRESS applies Weak before Vulnerable (TheEmpress.cs:114 then :102);
THE_HANGED_MAN's EXTRA_TURN_POWER applier is the owner (TheHangedMan.cs:84, as KERNEL.md 3.6 says).
