using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Choice;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// Fool content batch C5 (Ki cards and melody counters): KI_CHANT, KI_HOP, KI_VERSE + KI_VERSE_POWER, KI_WHIP, CODA,
/// HARMONIC_SHIELD, RHYTHM_STRIKE, STEADY_CADENCE. Rules from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/<Class>.cs
/// and Models.Powers/KiVersePower.cs (line numbers in the defs). KI_REST was ported with the melody kernel (V0113FoolMelodyKernelTests).
/// </summary>
public static class V0113FoolC5Tests
{
    private static readonly DummyMonster DummyMonsterDef = new();

    // ---------------------------------------------------------------------------------------------- registration

    public static void Test_V0113FoolC5_RegistrationFollowsTheDecompile()
    {
        Check(new KiChant(), 1, CardType.Skill, CardRarity.Common, TargetType.Self, new[] { CardTag.Ki }, new[] { "Cards" });
        Check(new KiHop(), 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy, new[] { CardTag.Ki }, new[] { "Damage", "Cards" });
        Check(new KiVerse(), 1, CardType.Skill, CardRarity.Rare, TargetType.Self, new[] { CardTag.Ki }, new[] { "KiVersePower" });
        Check(new KiWhip(), 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy, new[] { CardTag.Ki }, new[] { "Damage", "Energy" });
        Check(new Coda(), 6, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy, Array.Empty<CardTag>(), new[] { "Damage" });
        Check(new HarmonicShield(), 1, CardType.Skill, CardRarity.Uncommon, TargetType.Self, Array.Empty<CardTag>(), new[] { "CalculationBase", "CalculationExtra", "CalculatedBlock" });
        Check(new RhythmStrike(), 0, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy, new[] { CardTag.Strike }, new[] { "Damage", "CalculationBase", "CalculationExtra", "CalculatedHits" });
        Check(new SteadyCadence(), 1, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy, Array.Empty<CardTag>(), new[] { "Damage", "CalculationBase", "CalculationExtra", "CalculatedCards" });

        Assert.True(new HarmonicShield().GainsBlock, "HarmonicShield.cs GainsBlock");
        Assert.False(new Coda().GainsBlock);
        Assert.True(MelodyCmd.IsMelodyCard(new KiWhip()), "KI_WHIP's Ki tag (game: Tags override, KiWhip.cs:154) is in CanonicalTags");
        Assert.False(MelodyCmd.IsMelodyCard(new RhythmStrike()), "a Strike, not a melody");

        var cs = NewCombat();
        var vars = cs.CreateCard(KiHop.CardId, cs.Player).Vars;
        Assert.Equal(7m, vars.Damage.BaseValue, "KiHop.cs:184");
        Assert.Equal(ValueProp.Move, vars.Damage.Props);
        Assert.Equal(2m, vars.Cards.BaseValue, "KiHop.cs:185");
        vars = cs.CreateCard(KiWhip.CardId, cs.Player).Vars;
        Assert.Equal(5m, vars.Damage.BaseValue, "KiWhip.cs:150");
        Assert.Equal(2m, vars.Energy.BaseValue, "KiWhip.cs:151");
        Assert.Equal(1m, cs.CreateCard(KiVerse.CardId, cs.Player).Vars["KiVersePower"].BaseValue, "KiVerse PowerVar<KiVersePower>(1)");
        Assert.Equal(3m, cs.CreateCard(KiChant.CardId, cs.Player).Vars.Cards.BaseValue, "KiChant.cs:334");
        Assert.Equal(40m, cs.CreateCard(Coda.CardId, cs.Player).Vars.Damage.BaseValue, "Coda.cs:127");
        vars = cs.CreateCard(HarmonicShield.CardId, cs.Player).Vars;
        Assert.Equal(0m, vars.CalculationBase.BaseValue, "HarmonicShield.cs:122");
        Assert.Equal(5m, vars.CalculationExtra.BaseValue, "HarmonicShield.cs:123");
        Assert.Equal(ValueProp.Move, vars.CalculatedBlock.Props, "HarmonicShield.cs:124");
        vars = cs.CreateCard(RhythmStrike.CardId, cs.Player).Vars;
        Assert.Equal(4m, vars.Damage.BaseValue, "RhythmStrike.cs:112");
        Assert.Equal(1m, vars.CalculationBase.BaseValue, "RhythmStrike.cs:113");
        Assert.Equal(1m, vars.CalculationExtra.BaseValue, "RhythmStrike.cs:114");
        Assert.True(vars["CalculatedHits"] is CalculatedHitCountVar, "RhythmStrike.cs:115");
        vars = cs.CreateCard(SteadyCadence.CardId, cs.Player).Vars;
        Assert.Equal(10m, vars.Damage.BaseValue, "SteadyCadence.cs:129");
        Assert.Equal(0m, vars.CalculationBase.BaseValue, "SteadyCadence.cs:130");
        Assert.Equal(1m, vars.CalculationExtra.BaseValue, "SteadyCadence.cs:131");
        Assert.True(vars["CalculatedCards"] is CalculatedVar && vars["CalculatedCards"] is not CalculatedHitCountVar, "SteadyCadence.cs:132 plain CalculatedVar");

        // KI_VERSE_POWER
        Assert.False(GameVersions.IsIncluded(typeof(KiVersePower), GameVersions.V0111), "KI_VERSE_POWER stays out of 0.111.0");
        Assert.True(GameVersions.IsIncluded(typeof(KiVersePower), "0.113.0"));
        var power = PowerRegistry.Create(KiVersePower.PowerId);
        Assert.True(power is KiVersePower);
        Assert.Equal(PowerType.Buff, power.Type, "KiVersePower.cs:151");
        Assert.Equal(PowerStackType.Counter, power.StackType, "KiVersePower.cs:153");
    }

    public static void Test_V0113FoolC5_UpgradesFollowTheDecompile()
    {
        var cs = NewCombat();
        AddMonster(cs); // a combat with no living enemy is ending, and CardCmd.Upgrade does nothing then
        var hop = Upgraded(cs, KiHop.CardId);
        Assert.Equal(8m, hop.Vars.Damage.BaseValue, "KiHop.cs:220 +1");
        Assert.Equal(3m, hop.Vars.Cards.BaseValue, "KiHop.cs:221 +1");
        Assert.Equal(1, Cost(cs, hop));
        var whip = Upgraded(cs, KiWhip.CardId);
        Assert.Equal(6m, whip.Vars.Damage.BaseValue, "KiWhip.cs:188 +1");
        Assert.Equal(3m, whip.Vars.Energy.BaseValue, "KiWhip.cs:189 +1");
        Assert.Equal(2m, Upgraded(cs, KiVerse.CardId).Vars["KiVersePower"].BaseValue, "KiVerse.cs:167 +1");
        Assert.Equal(4m, Upgraded(cs, KiChant.CardId).Vars.Cards.BaseValue, "KiChant.cs:367 +1");
        var coda = Upgraded(cs, Coda.CardId);
        Assert.Equal(55m, coda.Vars.Damage.BaseValue, "Coda.cs:171 +15");
        Assert.Equal(6, Cost(cs, coda), "the upgrade leaves the cost");
        var shield = Upgraded(cs, HarmonicShield.CardId);
        Assert.Equal(7m, shield.Vars.CalculationExtra.BaseValue, "HarmonicShield.cs:148 +2");
        Assert.Equal(0m, shield.Vars.CalculationBase.BaseValue);
        var rhythm = Upgraded(cs, RhythmStrike.CardId);
        Assert.Equal(5m, rhythm.Vars.Damage.BaseValue, "RhythmStrike.cs:140 +1");
        Assert.Equal(1m, rhythm.Vars.CalculationExtra.BaseValue, "hits unchanged");
        Assert.Equal(13m, Upgraded(cs, SteadyCadence.CardId).Vars.Damage.BaseValue, "SteadyCadence.cs:157 +3");
    }

    // ---------------------------------------------------------------------------------------------- KI_WHIP

    public static void Test_V0113FoolC5_KiWhipHitsAndGivesEnergyNextTurn()
    {
        var cs = NewCombat();
        var m = AddMonster(cs);
        AutoPlayFromHand(cs, KiWhip.CardId, m);
        Assert.Equal(35, m.CurrentHp, "5 damage (KiWhip.cs:75-102)");
        Assert.Equal(2, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "ENERGY_NEXT_TURN 2 (KiWhip.cs:103)");
        Assert.True(MelodyCmd.PlayedKiThisTurn(cs, cs.Player), "a Ki melody");
        Assert.Equal(1, MelodyCmd.MelodiesThisTurn(cs, cs.Player));

        var up = Upgraded(cs, KiWhip.CardId);
        cs.Player.Hand.AddInternal(up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(29, m.CurrentHp, "upgraded: 6 damage");
        Assert.Equal(5, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "2 + 3 stack");
        Assert.Throws<ArgumentNullException>(() => new KiWhip().OnPlay(cs, new CardPlay(cs, up, null)), "KiWhip.cs:74 needs a target");
    }

    // ---------------------------------------------------------------------------------------------- KI_HOP

    public static void Test_V0113FoolC5_KiHopDrawsOnlyIfTheTargetWasImpaledBeforeTheHit()
    {
        // not impaled: damage only
        var cs = NewCombat();
        var m = AddMonster(cs);
        FillDraw(cs, 5);
        AutoPlayFromHand(cs, KiHop.CardId, m);
        Assert.Equal(33, m.CurrentHp, "7 damage (KiHop.cs:124-130)");
        Assert.Equal(0, cs.Player.Hand.Count, "no draw without an impaled target");
        Assert.True(MelodyCmd.PlayedKiThisTurn(cs, cs.Player));

        // impaled (by FOOLISH_SHOT): damage, then draw 2
        cs = NewCombat();
        m = AddMonster(cs, 100);
        var other = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlayFromHand(cs, FoolishShot.CardId, m);
        Assert.True(ArrowCmd.CreatureIsImpaledByArrow(m));
        FillDraw(cs, 5);
        int hp = m.CurrentHp;
        AutoPlayFromHand(cs, KiHop.CardId, m);
        Assert.Equal(hp - 7, m.CurrentHp);
        Assert.Equal(2, cs.Player.Hand.Count, "impaled target: draw Cards = 2 (KiHop.cs:108-110)");
        // another, unimpaled target: no draw even though some enemy is impaled
        AutoPlayFromHand(cs, KiHop.CardId, other);
        Assert.Equal(2, cs.Player.Hand.Count, "only the target is checked");
        // upgraded: 8 damage, draw 3
        var up = Upgraded(cs, KiHop.CardId);
        cs.Player.Hand.AddInternal(up);
        hp = m.CurrentHp;
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(hp - 8, m.CurrentHp);
        Assert.Equal(5, cs.Player.Hand.Count, "2 kept + 3 drawn");
    }

    public static void Test_V0113FoolC5_KiHopReadsImpaledBeforeTheHit()
    {
        // the hit kills the impaled target (its arrows are dislodged): it still draws, since wasImpaled was read first (:123)
        var cs = NewCombat();
        var m = AddMonster(cs, 20);
        AddMonster(cs, 40);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlayFromHand(cs, FoolishShot.CardId, m); // 15 of 20
        Assert.Equal(5, m.CurrentHp);
        Assert.True(ArrowCmd.CreatureIsImpaledByArrow(m));
        FillDraw(cs, 5);
        AutoPlayFromHand(cs, KiHop.CardId, m);
        Assert.True(m.IsDead, "7 kills it");
        Assert.False(ArrowCmd.CreatureIsImpaledByArrow(m), "the death dislodged the arrow");
        Assert.Equal(1, cs.Player.AvailableArrowCount, "and gave it back");
        Assert.Equal(2, cs.Player.Hand.Count, "but KI_HOP still draws");
    }

    // ---------------------------------------------------------------------------------------------- KI_VERSE / KI_VERSE_POWER

    public static void Test_V0113FoolC5_KiVerseAppliesItsPower()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, KiVerse.CardId, null);
        Assert.Equal(1, cs.Player.GetPowerAmount<KiVersePower>(), "KI_VERSE_POWER 1 (KiVerse.cs:94)");
        var power = cs.Player.GetPower<KiVersePower>()!;
        Assert.Equal(1, power.Amount, "KI_VERSE's own play is not replayed (the play count is fixed before OnPlay)");
        Assert.True(MelodyCmd.PlayedKiThisTurn(cs, cs.Player));
        var up = Upgraded(cs, KiVerse.CardId);
        cs.Player.Hand.AddInternal(up);
        CardCmd.AutoPlay(cs, up, null);
        // the existing power replays the second KI_VERSE (a Ki card): 1 replay costs 1, then two plays apply 2 + 2
        Assert.Equal(4, cs.Player.GetPowerAmount<KiVersePower>(), "1 - 1 (replay spent) + 2 + 2");
    }

    public static void Test_V0113FoolC5_KiVersePowerReplaysEachMelodyCardOnce()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        PowerCmd.Apply<KiVersePower>(cs, cs.Player, 2m, cs.Player, null);
        // a non-melody card: no replay, no decrement
        AutoPlayFromHand(cs, StrikeIronclad.CardId, m);
        Assert.Equal(94, m.CurrentHp, "Strike once");
        Assert.Equal(2, cs.Player.GetPowerAmount<KiVersePower>(), "a Strike is not Wah / Cho / Ki (KiVersePower.cs:155-166)");
        // a Ki card (KI_WHIP, whose tag is a Tags override in the game): played twice, power -1
        AutoPlayFromHand(cs, KiWhip.CardId, m);
        Assert.Equal(84, m.CurrentHp, "5 + 5");
        Assert.Equal(4, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "2 + 2");
        Assert.Equal(1, cs.Player.GetPowerAmount<KiVersePower>(), "Decrement after modifying the play count (:48)");
        Assert.Equal(2, MelodyCmd.StartedPlaysThisTurn(cs, cs.Player, CardTag.Ki), "the replay is its own play");
        // a Cho card: replayed, power gone
        int block = cs.Player.Block;
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        Assert.Equal(block + 20, cs.Player.Block, "CHO_LIMBS twice: 2 x (5 + 5)");
        Assert.False(cs.Player.HasPower<KiVersePower>(), "decremented to 0 and removed");
        // nothing left: the next Ki card plays once
        AutoPlayFromHand(cs, KiWhip.CardId, m);
        Assert.Equal(79, m.CurrentHp, "KI_WHIP once");
        Assert.Equal(3, MelodyCmd.StartedPlaysThisTurn(cs, cs.Player, CardTag.Ki), "2 + 1");
    }

    public static void Test_V0113FoolC5_KiVersePowerWahCardAndStackAndOwnerOnly()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        PowerCmd.Apply<KiVersePower>(cs, cs.Player, 1m, cs.Player, null);
        PowerCmd.Apply<KiVersePower>(cs, cs.Player, 1m, cs.Player, null);
        Assert.Equal(2, cs.Player.GetPowerAmount<KiVersePower>(), "Counter stacks");
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        // first play: no Cho / Ki yet -> 1 hit of 14; the replay sees only a Wah -> 1 hit of 14
        Assert.Equal(172, m.CurrentHp, "a Wah card replayed once");
        Assert.Equal(1, cs.Player.GetPowerAmount<KiVersePower>(), "one stack per card");
        // the power reads the card's owner: a monster's ModifyCardPlayCount call with another owner's card is a no-op
        var power = cs.Player.GetPower<KiVersePower>()!;
        var whip = cs.CreateCard(KiWhip.CardId, cs.Player);
        cs.Player.Hand.AddInternal(whip);
        Assert.Equal(2, power.ModifyCardPlayCount(cs, whip, m, 1), "own Ki card +1");
        var enemyPower = PowerCmd.Apply<KiVersePower>(cs, m, 1m, m, null);
        Assert.NotNull(enemyPower);
        Assert.Equal(1, enemyPower!.ModifyCardPlayCount(cs, whip, m, 1), "another creature's card: unchanged");
        Assert.Equal(1, enemyPower.ModifyCardPlayCount(cs, AddToHand(cs, StrikeIronclad.CardId), m, 1));
    }

    public static void Test_V0113FoolC5_KiVersePowerIsRemovedAtTheEndOfTheOwnersSideTurn()
    {
        var cs = NewCombat();
        var m = AddMonster(cs);
        PowerCmd.Apply<KiVersePower>(cs, cs.Player, 3m, cs.Player, null);
        var power = cs.Player.GetPower<KiVersePower>()!;
        power.AfterSideTurnEnd(cs, CombatSide.Enemy, new CreatureState[] { m });
        Assert.Equal(3, cs.Player.GetPowerAmount<KiVersePower>(), "the owner did not take part");
        // clone: the amount clones and hashes, and the clone's power is independent
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        Assert.Equal(3, clone.Player.GetPowerAmount<KiVersePower>());
        power.AfterSideTurnEnd(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.False(cs.Player.HasPower<KiVersePower>(), "removed outright, whatever the amount (KiVersePower.cs:119)");
        Assert.Equal(3, clone.Player.GetPowerAmount<KiVersePower>(), "the clone keeps its power");
        // through the hook dispatcher too
        var clonePower = clone.Player.GetPower<KiVersePower>()!;
        Hook.AfterSideTurnEnd(clone, CombatSide.Player, new CreatureState[] { clone.Player });
        Assert.False(clone.Player.HasPower<KiVersePower>(), "Hook.AfterSideTurnEnd reaches it");
        Assert.NotNull(clonePower);
    }

    // ---------------------------------------------------------------------------------------------- CODA

    public static void Test_V0113FoolC5_CodaCostsTwoLessPerMelodyFloorZero()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var coda = AddToHand(cs, Coda.CardId);
        Assert.Equal(6, Cost(cs, coda), "no melody: 6 (Coda.cs:130)");
        AutoPlayFromHand(cs, StrikeIronclad.CardId, m);
        Assert.Equal(6, Cost(cs, coda), "a non-melody card does not count");
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.Equal(4, Cost(cs, coda), "one melody: 6 - 2 (Coda.cs:146-150)");
        AutoPlayFromHand(cs, KiWhip.CardId, m);
        Assert.Equal(4, Cost(cs, coda), "a second Ki: still one melody");
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.Equal(2, Cost(cs, coda), "two melodies: 6 - 4");
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        Assert.Equal(0, Cost(cs, coda), "three melodies: 6 - 6");
        // floor 0 on a lowered cost; a cost of 0 is left alone
        coda.EnergyCost.SetThisTurnOrUntilPlayed(3);
        Assert.Equal(0, Cost(cs, coda), "max(0, 3 - 6)");
        // only this card: another card is not discounted
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        Assert.Equal(1, Cost(cs, strike));
        // the clone's listener reads the clone's history
        var clone = cs.DeepClone();
        var cloneCoda = clone.Player.Hand.Cards.First(c => c.Id == Coda.CardId);
        Assert.Equal(0, Cost(clone, cloneCoda));
        // next turn: melodies reset
        cs.RoundNumber++;
        cs.Player.TurnNumber++;
        var fresh = AddToHand(cs, Coda.CardId);
        Assert.Equal(6, Cost(cs, fresh), "last turn's melodies do not count");
    }

    public static void Test_V0113FoolC5_CodaDealsItsDamage()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AutoPlayFromHand(cs, Coda.CardId, m);
        Assert.Equal(60, m.CurrentHp, "40 (Coda.cs:84-86)");
        Assert.Equal(0, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "CODA is no melody");
        var up = Upgraded(cs, Coda.CardId);
        cs.Player.Hand.AddInternal(up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(5, m.CurrentHp, "55 upgraded");
    }

    // ---------------------------------------------------------------------------------------------- HARMONIC_SHIELD

    public static void Test_V0113FoolC5_HarmonicShieldBlocksFivePerMelody()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        AutoPlayFromHand(cs, HarmonicShield.CardId, null);
        Assert.Equal(0, cs.Player.Block, "no melody: 0 + 5 x 0");
        Assert.Equal(0, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "HARMONIC_SHIELD is no melody");
        AutoPlayFromHand(cs, KiWhip.CardId, m);
        AutoPlayFromHand(cs, KiHop.CardId, m);
        AutoPlayFromHand(cs, HarmonicShield.CardId, null);
        Assert.Equal(5, cs.Player.Block, "one melody (two Ki plays): 5");
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        var shield = AddToHand(cs, HarmonicShield.CardId);
        Assert.Equal(10m, shield.Vars.CalculatedBlock.Calculate(cs, shield, cs.Player), "two melodies: 10");
        CardCmd.AutoPlay(cs, shield, null);
        Assert.Equal(15, cs.Player.Block, "5 + 10");
        var up = Upgraded(cs, HarmonicShield.CardId);
        cs.Player.Hand.AddInternal(up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(29, cs.Player.Block, "upgraded: 7 x 2 = 14");
    }

    public static void Test_V0113FoolC5_HarmonicShieldBlockIsPoweredByDexterity()
    {
        var cs = NewCombat();
        AddMonster(cs);
        PowerCmd.Apply<DexterityPower>(cs, cs.Player, 2m, cs.Player, null);
        AutoPlayFromHand(cs, KiRest.CardId, null);
        AutoPlayFromHand(cs, HarmonicShield.CardId, null);
        Assert.Equal(7, cs.Player.Block, "Move props: 5 + Dexterity 2");
    }

    // ---------------------------------------------------------------------------------------------- RHYTHM_STRIKE

    public static void Test_V0113FoolC5_RhythmStrikeHitsOncePlusOncePerMelody()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        AutoPlayFromHand(cs, RhythmStrike.CardId, m);
        Assert.Equal(196, m.CurrentHp, "1 hit of 4 with no melody");
        Assert.Equal(0, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "a Strike, no melody");
        AutoPlayFromHand(cs, KiWhip.CardId, m);              // 5
        AutoPlayFromHand(cs, WahBlast.CardId, null);         // after a Ki: 2 x 14
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        Assert.Equal(196 - 5 - 28, m.CurrentHp);
        var rhythm = AddToHand(cs, RhythmStrike.CardId);
        Assert.Equal(4m, CardPreview.Hits(cs, rhythm, m), "1 + 3 melodies");
        CardCmd.AutoPlay(cs, rhythm, m);
        Assert.Equal(163 - 16, m.CurrentHp, "4 hits of 4 (RhythmStrike.cs:53)");
        var up = Upgraded(cs, RhythmStrike.CardId);
        cs.Player.Hand.AddInternal(up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(147 - 20, m.CurrentHp, "upgraded: 4 hits of 5");
    }

    // ---------------------------------------------------------------------------------------------- STEADY_CADENCE

    public static void Test_V0113FoolC5_SteadyCadenceDrawsOnePerMelody()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        FillDraw(cs, 10);
        AutoPlayFromHand(cs, SteadyCadence.CardId, m);
        Assert.Equal(190, m.CurrentHp, "10 damage");
        Assert.Equal(0, cs.Player.Hand.Count, "no melody: draw 0");
        Assert.Equal(0, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "STEADY_CADENCE is no melody");
        AutoPlayFromHand(cs, KiWhip.CardId, m);
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        Assert.Equal(185, m.CurrentHp);
        AutoPlayFromHand(cs, SteadyCadence.CardId, m);
        Assert.Equal(175, m.CurrentHp);
        Assert.Equal(2, cs.Player.Hand.Count, "two melodies: draw 2 (SteadyCadence.cs:89)");
        var up = Upgraded(cs, SteadyCadence.CardId);
        cs.Player.Hand.AddInternal(up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(162, m.CurrentHp, "upgraded: 13");
        Assert.Equal(4, cs.Player.Hand.Count, "2 more");
    }

    // ---------------------------------------------------------------------------------------------- KI_CHANT

    public static void Test_V0113FoolC5_KiChantOffersTheTopThreeAndDiscardsTheRest()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var draw = FillDraw(cs, 5);
        var selector = new PickSelector(draw[1].InstanceId);
        cs.Choice.PushSelector(selector);
        AutoPlayFromHand(cs, KiChant.CardId, null);
        cs.Choice.PopSelector();
        Assert.Equal(1, selector.Prompts.Count, "one prompt");
        var prompt = selector.Prompts[0];
        Assert.Equal(ChoicePromptKind.PileSelect, prompt.Kind);
        Assert.Equal(PileType.Draw, prompt.Pile);
        Assert.Equal(1, prompt.MinSelect);
        Assert.Equal(1, prompt.MaxSelect);
        Assert.SequenceEqual(new[] { draw[0].InstanceId, draw[1].InstanceId, draw[2].InstanceId }.OrderBy(i => i).ToArray(),
            prompt.Options.Select(o => o.InstanceId).OrderBy(i => i).ToArray(), "only the top 3 (KiChant.cs:225-233)");
        Assert.True(cs.Player.Hand.Contains(draw[1]), "the pick goes to the hand");
        Assert.True(cs.Player.DiscardPile.Contains(draw[0]), "the rest of the top 3 is discarded (KiChant.cs:208)");
        Assert.True(cs.Player.DiscardPile.Contains(draw[2]));
        Assert.SequenceEqual(new[] { draw[3], draw[4] }, cs.Player.DrawPile.Cards.ToArray(), "the cards below stay");
        Assert.True(MelodyCmd.PlayedKiThisTurn(cs, cs.Player));
    }

    public static void Test_V0113FoolC5_KiChantUpgradedOffersFour()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var draw = FillDraw(cs, 6);
        var selector = new PickSelector(draw[3].InstanceId);
        cs.Choice.PushSelector(selector);
        var up = Upgraded(cs, KiChant.CardId);
        cs.Player.Hand.AddInternal(up);
        CardCmd.AutoPlay(cs, up, null);
        cs.Choice.PopSelector();
        Assert.Equal(4, selector.Prompts[0].Options.Count, "Cards 4");
        Assert.True(cs.Player.Hand.Contains(draw[3]));
        Assert.Equal(3, cs.Player.DiscardPile.Cards.Count(c => c.Id != KiChant.CardId), "three discarded");
        Assert.SequenceEqual(new[] { draw[4], draw[5] }, cs.Player.DrawPile.Cards.ToArray());
    }

    public static void Test_V0113FoolC5_KiChantShortDrawPileShufflesAndRequeuesOnTop()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var draw = FillDraw(cs, 2);
        var discard = new List<CardInstance>();
        for (int i = 0; i < 4; i++)
        {
            var c = cs.CreateCard(DefendIronclad.CardId, cs.Player);
            cs.Player.DiscardPile.AddInternal(c);
            discard.Add(c);
        }
        var selector = new PickSelector(draw[1].InstanceId);
        cs.Choice.PushSelector(selector);
        var kiChant = AddToHand(cs, KiChant.CardId);
        // observe the draw pile at the prompt
        selector.OnPrompt = () => selector.DrawAtPrompt = cs.Player.DrawPile.Cards.ToArray();
        CardCmd.AutoPlay(cs, kiChant, null);
        cs.Choice.PopSelector();
        var atPrompt = selector.DrawAtPrompt!;
        Assert.Equal(6, atPrompt.Length, "draw 2 < 3 and a non-empty discard: the discard was shuffled in (KiChant.cs:260-263)");
        Assert.Equal(draw[0], atPrompt[0], "the old draw cards are back on top in their old order (KiChant.cs:284)");
        Assert.Equal(draw[1], atPrompt[1]);
        var offered = selector.Prompts[0].Options.Select(o => o.InstanceId).ToHashSet();
        Assert.Equal(3, offered.Count);
        Assert.True(offered.Contains(draw[0].InstanceId) && offered.Contains(draw[1].InstanceId) && offered.Contains(atPrompt[2].InstanceId), "the top 3 after the requeue");
        Assert.True(discard.Contains(atPrompt[2]), "the third is a shuffled-in discard card");
        Assert.True(cs.Player.Hand.Contains(draw[1]));
        Assert.True(cs.Player.DiscardPile.Contains(draw[0]));
        Assert.True(cs.Player.DiscardPile.Contains(atPrompt[2]));
        Assert.Equal(3, cs.Player.DrawPile.Count);
    }

    public static void Test_V0113FoolC5_KiChantShortDrawPileWithoutDiscardOffersWhatIsThere()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var draw = FillDraw(cs, 2);
        var selector = new PickSelector(draw[0].InstanceId);
        cs.Choice.PushSelector(selector);
        AutoPlayFromHand(cs, KiChant.CardId, null);
        cs.Choice.PopSelector();
        Assert.Equal(2, selector.Prompts[0].Options.Count, "no shuffle with an empty discard pile");
        Assert.True(cs.Player.Hand.Contains(draw[0]));
        Assert.True(cs.Player.DiscardPile.Contains(draw[1]));
        Assert.Equal(0, cs.Player.DrawPile.Count);
    }

    public static void Test_V0113FoolC5_KiChantEmptyDrawPileShufflesFirst()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var discard = new List<CardInstance>();
        for (int i = 0; i < 5; i++)
        {
            var c = cs.CreateCard(DefendIronclad.CardId, cs.Player);
            cs.Player.DiscardPile.AddInternal(c);
            discard.Add(c);
        }
        var selector = new PickSelector(-1);
        cs.Choice.PushSelector(selector);
        AutoPlayFromHand(cs, KiChant.CardId, null);
        cs.Choice.PopSelector();
        Assert.Equal(1, selector.Prompts.Count, "after ShuffleIfNecessary (KiChant.cs:248-250) the top 3 are offered");
        Assert.Equal(3, selector.Prompts[0].Options.Count);
        Assert.Equal(1, cs.Player.Hand.Count, "one picked");
        Assert.Equal(2, cs.Player.DrawPile.Count, "5 - 3");
        Assert.Equal(2 + 1, cs.Player.DiscardPile.Count, "two discarded + KI_CHANT itself");
    }

    public static void Test_V0113FoolC5_KiChantNothingToSeeAndSingleCard()
    {
        // both piles empty: no prompt, nothing happens
        var cs = NewCombat();
        AddMonster(cs);
        var selector = new PickSelector(-1);
        cs.Choice.PushSelector(selector);
        AutoPlayFromHand(cs, KiChant.CardId, null);
        Assert.Equal(0, selector.Prompts.Count, "no top cards: return (KiChant.cs:225-226)");
        Assert.Equal(0, cs.Player.Hand.Count);
        cs.Choice.PopSelector();
        // one card in the draw pile and none in the discard: auto-picked (MinSelect 1, one candidate), no prompt
        cs = NewCombat();
        AddMonster(cs);
        cs.Choice.PushSelector(selector);
        var only = cs.CreateCard(DefendIronclad.CardId, cs.Player);
        cs.Player.DrawPile.AddInternal(only);
        AutoPlayFromHand(cs, KiChant.CardId, null);
        cs.Choice.PopSelector();
        Assert.Equal(0, selector.Prompts.Count, "a single candidate is taken without a prompt");
        Assert.True(cs.Player.Hand.Contains(only));
    }

    // ---------------------------------------------------------------------------------------------- helpers

    private static void Check(CardDef def, int cost, CardType type, CardRarity rarity, TargetType target, CardTag[] tags, string[] varKeys)
    {
        Assert.True(CardRegistry.TryGet(def.Id, out var registered), $"{def.Id} is registered");
        Assert.Equal(def.GetType(), registered!.GetType());
        Assert.False(GameVersions.IsIncluded(def.GetType(), GameVersions.V0111), $"{def.Id} stays out of the 0.111.0 registry");
        Assert.True(GameVersions.IsIncluded(def.GetType(), "0.113.0"));
        Assert.Equal(def.Id, DeterministicHash.Slugify(def.GetType().Name), $"{def.Id} slug");
        Assert.Equal(cost, def.CanonicalCost, $"{def.Id} cost");
        Assert.Equal(type, def.Type, $"{def.Id} type");
        Assert.Equal(rarity, def.Rarity, $"{def.Id} rarity");
        Assert.Equal(target, def.TargetType, $"{def.Id} target");
        Assert.SequenceEqual(tags, def.CanonicalTags.ToArray(), $"{def.Id} tags");
        Assert.Equal(0, def.CanonicalKeywords.Count, $"{def.Id} has no keywords");
        Assert.SequenceEqual(varKeys, def.CreateVars().All.Select(v => v.Name).ToArray(), $"{def.Id} var keys in the game's order");
    }

    private sealed class PickSelector : IChoiceSelector
    {
        private readonly int _instanceId;

        public PickSelector(int instanceId)
        {
            _instanceId = instanceId;
        }

        public List<ChoicePrompt> Prompts { get; } = new();

        public Action? OnPrompt { get; set; }

        public CardInstance[]? DrawAtPrompt { get; set; }

        public string SelectorId => "V0113_FOOL_C5_PICK";

        public ChoiceAnswer Answer(ChoicePrompt prompt)
        {
            Prompts.Add(prompt);
            OnPrompt?.Invoke();
            int pick = 0;
            for (int i = 0; i < prompt.Options.Count; i++)
            {
                if (prompt.Options[i].InstanceId == _instanceId)
                {
                    pick = i;
                }
            }
            return new ChoiceAnswer(new[] { pick }, false);
        }
    }

    private static List<CardInstance> FillDraw(CombatState cs, int n)
    {
        var cards = new List<CardInstance>();
        for (int i = 0; i < n; i++)
        {
            var c = cs.CreateCard(i % 2 == 0 ? StrikeIronclad.CardId : DefendIronclad.CardId, cs.Player);
            cs.Player.DrawPile.AddInternal(c);
            cards.Add(c);
        }
        return cards;
    }

    private static CardInstance Upgraded(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        CardCmd.Upgrade(cs, card);
        return card;
    }

    private static int Cost(CombatState cs, CardInstance card) => card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All);

    private static CardInstance AddToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
        return card;
    }

    private static void AutoPlayFromHand(CombatState cs, string cardId, CreatureState? target)
    {
        var card = AddToHand(cs, cardId);
        CardCmd.AutoPlay(cs, card, target);
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, StartingDecks.IroncladStartingHp, StartingDecks.IroncladStartingHp, StartingDecks.IroncladMaxEnergy);
        player.Energy = 3;
        var cs = new CombatState(player, "V0113_FOOL_C5", 0, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyMonsterDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C5_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class DummyMonster : MonsterDef
    {
        public DummyMonster()
            : base("V0113_FOOL_C5_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}
