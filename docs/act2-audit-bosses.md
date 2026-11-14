# Act-2 / Act-3 boss audit (sim @06a2c25 vs v0.111.0 decompile), 2026-11-14

SRC = `output/server-bootstrap/linux-decompiled` (v0.111.0), NEW = `output/decompiled/v0.113.0`,
SIM = `sim/Sts2Sim.Core`. Pin tests: `sim/Sts2Sim.Tests/Act2AuditBossesTests.cs` (9 tests, pass).

## Verdict

No port mistake found. All seven bosses, their encounters, the powers/status cards they use and
the A10 double-boss rule agree with v0.111.0 line by line (HP, every A8/A9 value, every move body
and the order of its commands, state machines, branch conditions, phase changes, death triggers).
None of these bosses draws a random number in its own AI (all fixed cycles or conditional
branches); the only RNG they consume is card placement (`CardPilePosition.Random` for The
Insatiable's Frantic Escape -> Rng.Shuffle) and the Rng.UpFront draw that picks the second boss.

## Per subject (what was compared; SRC file:line)

- KnowledgeDemon — Models.Monsters/KnowledgeDemon.cs: HP :618 (399 at A8+), damages :622-628,
  SM :648-667 (Curse -> Slap -> KnowledgeOverwhelming -> Ponder -> branch: Curse while counter<3
  else Slap), Ponder body :406-492 (IsBurnt=false, attack, heal 30*players, +Str), curse prompt
  :107-158 (non-skippable choose-a-card; counter++ only in live combat :268-271), sets :774-790,
  Disintegration values {6,7,8} (IL blob, recovered per specs/inventory note). Cards
  Disintegration/MindRot/Sloth/WasteAway and their powers agree. SIM Monsters/Defs/KnowledgeDemon.cs:33-170.
- KaiserCrab = Crusher + Rocket — Encounters/KaiserCrabBoss.cs:52-63 (slots crusher, rocket).
  Crusher.cs:750-785 HP 219, fixed 5-cycle; AfterAddedToRoom: BackAttackLeft, CrabRage (:136-215).
  Rocket.cs:647-678 HP 209; AfterAddedToRoom: Surrounded (player), BackAttackRight, CrabRage.
  CrabRagePower (+6 Str, +99 block when the other arm dies), SurroundedPower (x1.5 from behind,
  facing flips on targeted card/potion, re-faces after a death) agree. SIM Crusher.cs, Rocket.cs.
- TheInsatiable — TheInsatiable.cs:567-620; Liquify :150-345 (Sandpit 4 per target first, then per
  target 3 Frantic Escape to draw + 3 to discard, random positions). SandpitPower (decrement at
  enemy turn start, kill player at 0) and FranticEscape (+1 Sandpit, cost +1 this combat) agree.
- Queen + TorchHeadAmalgam — Queen.cs:736-844, 936-956 (Amalgam death: HasAmalgamDied, pending
  Burn Bright replaced by Enrage), YoureMine order Frail, Weak, Vulnerable 99 each; Burn Bright +1
  Str to allies and 20 block; Enrage +2 Str. TorchHeadAmalgam.cs:415-454 (Minion). ChainsOfBinding agrees.
- TestSubject — TestSubject.cs:1124-1312; Respawn :560-800; Revive :819-900 (SetMaxHp then Heal,
  single-player scaling is identity, Creature.cs:1332-1339). Adaptable/Enrage/PainfulStabs/Nemesis agree.
- Aeonglass — Aeonglass.cs:500-640 (Withering Presence 6 per opponent, Artifact 3; Intensity
  fake-upgrades every Wither, then adds Withers, then +Str (4 + uses so far) ). WitheringPresence/Wither agree.
- A10 double boss — RunManager.cs:4074-4087: last act only, second boss = Rng.UpFront.NextItem over
  act.AllBossEncounters minus the first boss (Glory order Aeonglass, Queen, TestSubject). SIM
  RunState.cs:180-190 and Run/Loop/RunLoop.cs:154-164 (filters by "_BOSS" suffix; same set and
  order for Glory). No rewards after either Act-3 boss (Rewards/RewardsSet.cs:419; SIM
  Run/Rewards/RewardsSet.cs:103). Nothing resets between the fights: HP, deck, potions, relics carry
  over; the map goes Boss point -> SecondBoss point (SIM Run/Map/MapTravel.cs:25-29, RunLoop.cs:464).

## v0.111.0 -> v0.113.0 changes for these subjects

Almost all are behind `AscensionHelper.IsDread()` (new GameMode.Dread, RunManager.cs:5162); A10
Standard runs are unchanged except where marked (*).
- KnowledgeDemon: Disintegration values become a Dread-dependent getter (two IL blobs, unreadable).
- Crusher, Rocket: Plating 14 at spawn in Dread only (0 otherwise, guarded `<= 0`). (*) Rocket move
  ids renamed: TARGETING_RETICLE -> CALCULATING, PRECISION_BEAM -> PRECISE_SMASH, LASER -> ROCKET_CLAW,
  plus an unreachable state PRECISE_SMASH_MOVE_2; numbers unchanged; Rocket Claw +5 in Dread.
- TheInsatiable: Sandpit amount and HP get Dread variants.
- Queen: new DREAD_INITIAL_MOVE start state in Dread; Burn Bright Str 2 in Dread.
- TorchHeadAmalgam: Strong Tackle +5 in Dread. TestSubject: Enrage +1, Multi Claw base 4, Growl Str +3 in Dread.
- Aeonglass: (*) Increasing Intensity now adds Withers with `CardPilePosition.Random` (draws
  Rng.Shuffle once per Wither: replay-relevant, difficulty-neutral); Dread puts them in the draw pile, +1 Wither.
- Encounters: each gains GetDominion() (Dread). Powers: AfterDeath signature only; Sandpit Kill signature only.
- RewardsSet.WithRewardsFromRoom now goes through Hook.TryReplaceDefaultRoomRewards first (general, not boss-specific).
