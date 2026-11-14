using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Potions;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// Fool content batch C7 (Joy and Sadness), v0.113.0. Every value comes from
/// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.{Cards,Powers,Potions}/&lt;Class&gt;.cs (cited in the defs). Scaffolding
/// as in V0113FoolKernelCrossTests: a bare in-progress CombatState with an Ironclad test player and an idle dummy monster.
/// </summary>
public static class V0113FoolC7Tests
{
    private static readonly MonsterDouble DummyDef = new();

    // ---------------------------------------------------------------------------------------------------- registration

    public static void Test_V0113FoolC7_CardRegistration()
    {
        AssertCard(Joy.CardId, typeof(Joy), 0, CardType.Skill, CardRarity.Token, TargetType.Self,
            new[] { CardKeyword.Exhaust }, Array.Empty<CardTag>(), new[] { "Energy", "Cards" }, new[] { 1m, 1m });
        AssertCard(Anguish.CardId, typeof(Anguish), 1, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "CalculationBase", "ExtraDamage", "CalculatedDamage" }, new[] { 6m, 6m, 6m });
        AssertCard(AllIsWell.CardId, typeof(AllIsWell), 1, CardType.Power, CardRarity.Uncommon, TargetType.Self,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "AllIsWellPower" }, new[] { 4m });
        AssertCard(BrightenUp.CardId, typeof(BrightenUp), 1, CardType.Skill, CardRarity.Rare, TargetType.Self,
            new[] { CardKeyword.Exhaust }, Array.Empty<CardTag>(), new[] { "Joy", "Sadness" }, new[] { 2m, 2m });
        AssertCard(Ecstasy.CardId, typeof(Ecstasy), 2, CardType.Power, CardRarity.Rare, TargetType.Self,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "Cards" }, new[] { 1m });
        AssertCard(Ennui.CardId, typeof(Ennui), 1, CardType.Power, CardRarity.Rare, TargetType.Self,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "EnnuiPower" }, new[] { 2m });
        AssertCard(Growth.CardId, typeof(Growth), 1, CardType.Skill, CardRarity.Uncommon, TargetType.Self,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "CalculationBase", "CalculationExtra", "CalculatedStretch" }, new[] { 0m, 4m, 0m });
        AssertCard(Jest.CardId, typeof(Jest), 2, CardType.Skill, CardRarity.Common, TargetType.Self,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "Block", "Cards" }, new[] { 14m, 1m });
        AssertCard(MourningBlow.CardId, typeof(MourningBlow), 0, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "Damage" }, new[] { 10m });
        AssertCard(PunchOfJoy.CardId, typeof(PunchOfJoy), 2, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "Damage" }, new[] { 13m });
        AssertCard(Rummage.CardId, typeof(Rummage), 1, CardType.Skill, CardRarity.Uncommon, TargetType.Self,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "Cards" }, new[] { 3m });
        AssertCard(SorrowfulStrike.CardId, typeof(SorrowfulStrike), 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy,
            Array.Empty<CardKeyword>(), new[] { CardTag.Strike }, new[] { "Damage", "Cards" }, new[] { 13m, 2m });
        AssertCard(Vitriol.CardId, typeof(Vitriol), 0, CardType.Skill, CardRarity.Uncommon, TargetType.AnyEnemy,
            Array.Empty<CardKeyword>(), Array.Empty<CardTag>(), new[] { "WeakPower" }, new[] { 2m });

        // JOY already has a catalog row (Token pool); the def must agree with it (the 12 pool cards get rows in batch I)
        Assert.True(CardCatalog.TryGet(Joy.CardId, out var joyRow));
        var joyDef = CardRegistry.Get(Joy.CardId);
        Assert.Equal(joyRow.Type, joyDef.Type);
        Assert.Equal(joyRow.Rarity, joyDef.Rarity);
        Assert.Equal(joyRow.TargetType, joyDef.TargetType);
        Assert.Equal(joyRow.CanonicalCost, joyDef.CanonicalCost);
        Assert.Equal(joyRow.CostsX, joyDef.CostsX);
        Assert.Equal(joyRow.MultiplayerConstraint, joyDef.MultiplayerConstraint);
        Assert.Equal(joyRow.CanBeGeneratedInCombat, joyDef.CanBeGeneratedInCombat);
        Assert.Equal(joyRow.CanBeGeneratedByModifiers, joyDef.CanBeGeneratedByModifiers);
        Assert.True(ReferenceEquals(joyDef, CardCatalog.Resolve(Joy.CardId)), "JOY resolves to the ported def");

        Assert.True(CardRegistry.Get(Jest.CardId).GainsBlock, "Jest.cs:117");
        Assert.False(CardRegistry.Get(Growth.CardId).GainsBlock);
        foreach (var id in new[] { Joy.CardId, Anguish.CardId, AllIsWell.CardId, BrightenUp.CardId, Ecstasy.CardId, Ennui.CardId, Growth.CardId,
                     Jest.CardId, MourningBlow.CardId, PunchOfJoy.CardId, Rummage.CardId, SorrowfulStrike.CardId, Vitriol.CardId })
        {
            Assert.True(CardRegistry.Get(id).CanBeGeneratedInCombat, id + ": no CanBeGeneratedInCombat override in the game");
        }
        var cs = NewCombat();
        Assert.Equal(ValueProp.Move, cs.CreateCard(Jest.CardId, cs.Player).Vars.Block.Props, "BlockVar(14m, ValueProp.Move)");
        foreach (var id in new[] { MourningBlow.CardId, PunchOfJoy.CardId, SorrowfulStrike.CardId })
        {
            Assert.Equal(ValueProp.Move, cs.CreateCard(id, cs.Player).Vars.Damage.Props, id);
        }
        Assert.Equal(ValueProp.Move, cs.CreateCard(Anguish.CardId, cs.Player).Vars.CalculatedDamage.Props, "CalculatedDamageVar(ValueProp.Move)");
    }

    public static void Test_V0113FoolC7_PowerAndPotionRegistration()
    {
        var allIsWell = PowerRegistry.Create(AllIsWellPower.PowerId);
        Assert.True(allIsWell is AllIsWellPower);
        Assert.Equal(PowerType.Buff, allIsWell.Type);
        Assert.Equal(PowerStackType.Counter, allIsWell.StackType);
        var ecstasy = PowerRegistry.Create(EcstasyPower.PowerId);
        Assert.True(ecstasy is EcstasyPower);
        Assert.Equal(PowerType.Buff, ecstasy.Type);
        Assert.Equal(PowerStackType.Counter, ecstasy.StackType);
        var ennui = PowerRegistry.Create(EnnuiPower.PowerId);
        Assert.True(ennui is EnnuiPower);
        Assert.Equal(PowerType.Buff, ennui.Type);
        Assert.Equal(PowerStackType.Counter, ennui.StackType);
        Assert.Equal(0m, ((EnnuiPower)ennui).SadnessAmount, "CardsVar(0) (EnnuiPower.cs:99)");

        var potion = PotionRegistry.Create(CrystallineEuphoria.PotionId);
        Assert.True(potion is CrystallineEuphoria);
        Assert.Equal(PotionRarity.Rare, potion.Rarity);
        Assert.Equal(PotionUsage.CombatOnly, potion.Usage);
        Assert.Equal(TargetType.AnyPlayer, potion.TargetType);
        Assert.SequenceEqual(new[] { "Cards" }, potion.DynamicVars.All.Select(v => v.Name).ToArray());
        Assert.Equal(3m, potion.DynamicVars.Cards.BaseValue);
    }

    public static void Test_V0113FoolC7_UpgradesChangeTheGameValues()
    {
        var cs = NewCombat();
        AddMonster(cs); // a combat with no living enemy is ending: CardCmd.Upgrade then does nothing
        var joy = Upgraded(cs, Joy.CardId);
        Assert.Equal(2m, joy.Vars.Energy.BaseValue, "Joy +1 energy");
        Assert.Equal(1m, joy.Vars.Cards.BaseValue);
        var anguish = Upgraded(cs, Anguish.CardId);
        Assert.Equal(7m, anguish.Vars.CalculationBase.BaseValue);
        Assert.Equal(7m, anguish.Vars.ExtraDamage.BaseValue);
        Assert.Equal(5m, Upgraded(cs, AllIsWell.CardId).Vars["AllIsWellPower"].BaseValue);
        var brighten = Upgraded(cs, BrightenUp.CardId);
        Assert.Equal(3m, brighten.Vars["Joy"].BaseValue);
        Assert.Equal(2m, brighten.Vars["Sadness"].BaseValue, "only Joy upgrades");
        var ecstasy = Upgraded(cs, Ecstasy.CardId);
        Assert.Equal(1, ecstasy.EnergyCost.GetWithModifiers(cs, ecstasy, CostModifiers.All), "Ecstasy cost 2 -> 1");
        Assert.Equal(1m, ecstasy.Vars.Cards.BaseValue);
        Assert.Equal(3m, Upgraded(cs, Ennui.CardId).Vars["EnnuiPower"].BaseValue);
        var growth = Upgraded(cs, Growth.CardId);
        Assert.Equal(6m, growth.Vars.CalculationExtra.BaseValue);
        Assert.Equal(0m, growth.Vars.CalculationBase.BaseValue);
        var jest = Upgraded(cs, Jest.CardId);
        Assert.Equal(18m, jest.Vars.Block.BaseValue);
        Assert.Equal(1m, jest.Vars.Cards.BaseValue);
        Assert.Equal(15m, Upgraded(cs, MourningBlow.CardId).Vars.Damage.BaseValue);
        Assert.Equal(17m, Upgraded(cs, PunchOfJoy.CardId).Vars.Damage.BaseValue);
        Assert.Equal(4m, Upgraded(cs, Rummage.CardId).Vars.Cards.BaseValue);
        var sorrowful = Upgraded(cs, SorrowfulStrike.CardId);
        Assert.Equal(17m, sorrowful.Vars.Damage.BaseValue);
        Assert.Equal(2m, sorrowful.Vars.Cards.BaseValue);
        Assert.Equal(3m, Upgraded(cs, Vitriol.CardId).Vars.Weak.BaseValue);
        foreach (var id in new[] { Joy.CardId, Anguish.CardId, AllIsWell.CardId, BrightenUp.CardId, Ennui.CardId, Growth.CardId, Jest.CardId,
                     MourningBlow.CardId, PunchOfJoy.CardId, Rummage.CardId, SorrowfulStrike.CardId, Vitriol.CardId })
        {
            var c = Upgraded(cs, id);
            Assert.Equal(CardRegistry.Get(id).CanonicalCost, c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All), id + ": cost unchanged by upgrade");
        }
    }

    // ---------------------------------------------------------------------------------------------------- JOY

    public static void Test_V0113FoolC7_JoyGainsEnergyThenDrawsAndExhausts()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var drawn = AddToDraw(cs, StrikeIronclad.CardId);
        cs.Player.Energy = 0;
        var joy = AddToHand(cs, Joy.CardId);
        CardCmd.AutoPlay(cs, joy, null);
        Assert.Equal(1, cs.Player.Energy, "Energy 1");
        Assert.True(cs.Player.Hand.Contains(drawn), "Cards 1");
        Assert.Equal(1, cs.Player.Hand.Count);
        Assert.True(cs.Player.ExhaustPile.Contains(joy), "Exhaust");

        var up = AddToHand(cs, Joy.CardId);
        CardCmd.Upgrade(cs, up);
        AddToDraw(cs, StrikeIronclad.CardId);
        AddToDraw(cs, StrikeIronclad.CardId);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(3, cs.Player.Energy, "upgraded: +2");
        Assert.Equal(2, cs.Player.Hand.Count, "still draws 1");
    }

    // ---------------------------------------------------------------------------------------------------- ANGUISH

    public static void Test_V0113FoolC7_AnguishCountsOnlySadnessGeneratedByItsOwner()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        var anguish = AddToHand(cs, Anguish.CardId);
        Assert.Equal(6m, anguish.Vars.CalculatedDamage.Calculate(cs, anguish, m), "no Sadness yet: base 6");

        CardPileCmd.AddGeneratedCardsToCombat(cs, new[] { cs.CreateCard(Sadness.CardId, cs.Player), cs.CreateCard(Sadness.CardId, cs.Player) }, PileType.Hand, cs.Player);
        CardPileCmd.AddGeneratedCardToCombat(cs, cs.CreateCard(Sadness.CardId, cs.Player), PileType.Discard, (PlayerState?)null);
        CardPileCmd.AddGeneratedCardToCombat(cs, cs.CreateCard(Joy.CardId, cs.Player), PileType.Hand, cs.Player);
        Assert.Equal(18m, anguish.Vars.CalculatedDamage.Calculate(cs, anguish, m), "6 + 6 x 2: no creator and non-Sadness do not count");

        // removing the Sadness cards does not matter: the count is the combat history
        foreach (var s in cs.Player.Hand.Cards.Where(c => c.Id == Sadness.CardId).ToList())
        {
            CardCmd.Exhaust(cs, s);
        }
        Assert.Equal(18m, anguish.Vars.CalculatedDamage.Calculate(cs, anguish, m));

        CardCmd.AutoPlay(cs, anguish, m);
        Assert.Equal(200 - 18, m.CurrentHp);

        var up = AddToHand(cs, Anguish.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(7m + 7m * 2, up.Vars.CalculatedDamage.Calculate(cs, up, m), "upgraded 7 + 7 x 2");
    }

    public static void Test_V0113FoolC7_AnguishCountsTheSadnessOfATransform()
    {
        // CardCmd.Transform records the replacement as generated by its owner (Commands/CardCmd.cs:1497, 2152), so
        // MOURNING_BLOW's Sadness counts for ANGUISH.
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        var anguish = AddToHand(cs, Anguish.CardId);
        CardCmd.AutoPlay(cs, AddToHand(cs, MourningBlow.CardId), m);
        Assert.Equal(12m, anguish.Vars.CalculatedDamage.Calculate(cs, anguish, m));
    }

    // ---------------------------------------------------------------------------------------------------- ALL_IS_WELL

    public static void Test_V0113FoolC7_AllIsWellBlocksPerOwnSadnessUnpowered()
    {
        var cs = NewCombat();
        AddMonster(cs);
        CardCmd.AutoPlay(cs, AddToHand(cs, AllIsWell.CardId), null);
        var power = cs.Player.GetPower<AllIsWellPower>();
        Assert.NotNull(power);
        Assert.Equal(4, power!.Amount);
        Assert.Equal(0, cs.Player.Block, "no block from the play itself");
        PowerCmd.Apply<DexterityPower>(cs, cs.Player, 2m, cs.Player, null);

        CardPileCmd.AddGeneratedCardToCombat(cs, cs.CreateCard(Sadness.CardId, cs.Player), PileType.Hand, cs.Player);
        Assert.Equal(4, cs.Player.Block, "4 block, Unpowered (Dexterity ignored)");
        CardPileCmd.AddGeneratedCardToCombat(cs, cs.CreateCard(Joy.CardId, cs.Player), PileType.Hand, cs.Player);
        Assert.Equal(4, cs.Player.Block, "a Joy does nothing");
        CardPileCmd.AddGeneratedCardToCombat(cs, cs.CreateCard(Sadness.CardId, cs.Player), PileType.Hand, (PlayerState?)null);
        Assert.Equal(4, cs.Player.Block, "no creator: nothing");
        CardPileCmd.AddGeneratedCardsToCombat(cs, new[] { cs.CreateCard(Sadness.CardId, cs.Player), cs.CreateCard(Sadness.CardId, cs.Player) }, PileType.Discard, cs.Player);
        Assert.Equal(12, cs.Player.Block, "once per Sadness, any pile");

        var up = AddToHand(cs, AllIsWell.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(9, cs.Player.GetPower<AllIsWellPower>()!.Amount, "stacks 4 + 5");
        CardPileCmd.AddGeneratedCardToCombat(cs, cs.CreateCard(Sadness.CardId, cs.Player), PileType.Hand, cs.Player);
        Assert.Equal(21, cs.Player.Block);
    }

    // ---------------------------------------------------------------------------------------------------- BRIGHTEN_UP

    public static void Test_V0113FoolC7_BrightenUpAddsSadnessThenJoyAndExhausts()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var card = AddToHand(cs, BrightenUp.CardId);
        CardCmd.AutoPlay(cs, card, null);
        Assert.SequenceEqual(new[] { Sadness.CardId, Sadness.CardId, Joy.CardId, Joy.CardId }, cs.Player.Hand.Cards.Select(c => c.Id).ToArray(),
            "Sadness first (BrightenUp.cs IL_0096), then Joy (IL_0147)");
        Assert.True(cs.Player.ExhaustPile.Contains(card), "Exhaust");
        Assert.Equal(4, cs.History.CountOf<CardGeneratedEntry>(e => e.CreatorId == cs.Player.CombatId), "all generated by the owner");

        var cs2 = NewCombat();
        AddMonster(cs2);
        var up = AddToHand(cs2, BrightenUp.CardId);
        CardCmd.Upgrade(cs2, up);
        CardCmd.AutoPlay(cs2, up, null);
        Assert.SequenceEqual(new[] { Sadness.CardId, Sadness.CardId, Joy.CardId, Joy.CardId, Joy.CardId }, cs2.Player.Hand.Cards.Select(c => c.Id).ToArray());
    }

    public static void Test_V0113FoolC7_BrightenUpWithANearlyFullHandOverflowsTheJoy()
    {
        var cs = NewCombat();
        AddMonster(cs);
        for (int i = 0; i < 7; i++)
        {
            AddToHand(cs, StrikeIronclad.CardId);
        }
        CardCmd.AutoPlay(cs, AddToHand(cs, BrightenUp.CardId), null);
        Assert.Equal(10, cs.Player.Hand.Count);
        Assert.Equal(2, cs.Player.Hand.Cards.Count(c => c.Id == Sadness.CardId), "the Sadness cards take the free slots");
        Assert.Equal(1, cs.Player.Hand.Cards.Count(c => c.Id == Joy.CardId));
        Assert.Equal(1, cs.Player.DiscardPile.Cards.Count(c => c.Id == Joy.CardId), "the second Joy overflows to the discard pile");
    }

    // ---------------------------------------------------------------------------------------------------- ECSTASY

    public static void Test_V0113FoolC7_EcstasyAppliesItsPower()
    {
        var cs = NewCombat();
        AddMonster(cs);
        CardCmd.AutoPlay(cs, AddToHand(cs, Ecstasy.CardId), null);
        Assert.Equal(1, cs.Player.GetPower<EcstasyPower>()!.Amount);
        var up = AddToHand(cs, Ecstasy.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(2, cs.Player.GetPower<EcstasyPower>()!.Amount, "upgrade changes only the cost");
    }

    public static void Test_V0113FoolC7_EcstasyPowerTurnsShuffledSadnessIntoJoyAtTurnStart()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AddToHand(cs, StrikeIronclad.CardId);
        var s1 = AddToHand(cs, Sadness.CardId);
        AddToHand(cs, DefendIronclad.CardId);
        var s2 = AddToHand(cs, Sadness.CardId);
        var s3 = AddToHand(cs, Sadness.CardId);
        PowerCmd.Apply<EcstasyPower>(cs, cs.Player, 2m, cs.Player, null);

        // expected picks: the same StableShuffle on a clone's CombatCardSelection stream
        var clone = cs.DeepClone();
        var expected = clone.Player.Hand.Cards.Where(c => c.Id == Sadness.CardId).ToList()
            .StableShuffle(clone.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(clone)).Take(2).Select(c => c.InstanceId).ToHashSet();
        int counterBefore = cs.Rng.CombatCardSelection.Counter;
        int shuffleBefore = cs.Rng.Shuffle.Counter;

        Hook.AfterPlayerTurnStart(cs, cs.Player);
        Assert.True(cs.Rng.CombatCardSelection.Counter > counterBefore, "drawn from CombatCardSelection (EcstasyPower.cs:64)");
        Assert.Equal(shuffleBefore, cs.Rng.Shuffle.Counter, "not the shuffle stream");
        Assert.Equal(clone.Rng.CombatCardSelection.Counter, cs.Rng.CombatCardSelection.Counter);
        var sadness = new[] { s1, s2, s3 };
        var gone = sadness.Where(s => !cs.Player.Hand.Contains(s)).Select(s => s.InstanceId).ToHashSet();
        Assert.True(expected.SetEquals(gone), "the first Amount of the shuffled list are transformed");
        Assert.Equal(5, cs.Player.Hand.Count, "transformed in place");
        Assert.Equal(2, cs.Player.Hand.Cards.Count(c => c.Id == Joy.CardId));
        Assert.Equal(1, cs.Player.Hand.Cards.Count(c => c.Id == Sadness.CardId));
        Assert.Equal(StrikeIronclad.CardId, cs.Player.Hand.Cards[0].Id);
        Assert.Equal(DefendIronclad.CardId, cs.Player.Hand.Cards[2].Id);
        Assert.False(cs.Player.Hand.Cards[1].Id == StrikeIronclad.CardId || cs.Player.Hand.Cards[1].Id == DefendIronclad.CardId);
    }

    public static void Test_V0113FoolC7_EcstasyPowerEdgeCases()
    {
        // no Sadness: nothing, and no RNG draw (EcstasyPower.cs:62 returns before the shuffle)
        var cs = NewCombat();
        AddMonster(cs);
        AddToHand(cs, StrikeIronclad.CardId);
        PowerCmd.Apply<EcstasyPower>(cs, cs.Player, 1m, cs.Player, null);
        int counterBefore = cs.Rng.CombatCardSelection.Counter;
        Hook.AfterPlayerTurnStart(cs, cs.Player);
        Assert.Equal(counterBefore, cs.Rng.CombatCardSelection.Counter);
        Assert.Equal(1, cs.Player.Hand.Count);

        // Amount larger than the Sadness count: all of them
        var s = AddToHand(cs, Sadness.CardId);
        PowerCmd.Apply<EcstasyPower>(cs, cs.Player, 4m, cs.Player, null);
        Hook.AfterPlayerTurnStart(cs, cs.Player);
        Assert.False(cs.Player.Hand.Contains(s));
        Assert.Equal(Joy.CardId, cs.Player.Hand.Cards[1].Id);

        // another player's turn start: nothing
        var power = cs.Player.GetPower<EcstasyPower>()!;
        var s2 = AddToHand(cs, Sadness.CardId);
        var other = new PlayerState(77, StartingDecks.IroncladCharacterId, 70, 70, 3);
        power.AfterPlayerTurnStart(cs, other);
        Assert.True(cs.Player.Hand.Contains(s2));
        // Sadness in the draw pile does not count
        var drawn = AddToDraw(cs, Sadness.CardId);
        CardCmd.Exhaust(cs, s2);
        Hook.AfterPlayerTurnStart(cs, cs.Player);
        Assert.True(cs.Player.DrawPile.Contains(drawn));
    }

    // ---------------------------------------------------------------------------------------------------- ENNUI

    public static void Test_V0113FoolC7_EnnuiStacksDrawAndCountsSadnessPerPlay()
    {
        var cs = NewCombat();
        AddMonster(cs);
        CardCmd.AutoPlay(cs, AddToHand(cs, Ennui.CardId), null);
        var power = cs.Player.GetPower<EnnuiPower>()!;
        Assert.Equal(2, power.Amount);
        Assert.Equal(1m, power.SadnessAmount, "IncrementSadnessAmount after the apply");
        var up = AddToHand(cs, Ennui.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.True(ReferenceEquals(power, cs.Player.GetPower<EnnuiPower>()), "the stacked instance");
        Assert.Equal(5, power.Amount, "2 + 3");
        Assert.Equal(2m, power.SadnessAmount, "one per Ennui played");
        Assert.Equal(5m + 5m, Hook.ModifyHandDraw(cs, cs.Player, 5m), "hand draw + Amount");
    }

    public static void Test_V0113FoolC7_EnnuiPowerAddsSadnessBeforeTheHandDraw()
    {
        var cs = NewCombat();
        AddMonster(cs);
        for (int i = 0; i < 10; i++)
        {
            AddToDraw(cs, StrikeIronclad.CardId);
        }
        CardCmd.AutoPlay(cs, AddToHand(cs, Ennui.CardId), null);
        CardCmd.AutoPlay(cs, AddToHand(cs, Ennui.CardId), null);
        StartPlayerTurn(cs);
        Assert.Equal(2, cs.Player.Hand.Cards.Count(c => c.Id == Sadness.CardId), "SadnessAmount 2");
        Assert.SequenceEqual(new[] { Sadness.CardId, Sadness.CardId }, cs.Player.Hand.Cards.Take(2).Select(c => c.Id).ToArray(), "added before the draw");
        Assert.Equal(8, cs.Player.Hand.Cards.Count(c => c.Id == StrikeIronclad.CardId), "draw 5 + 4 = 9, capped by the 10-card hand at 8");
        Assert.Equal(2, cs.History.CountOf<CardGeneratedEntry>(e => e.CardId == Sadness.CardId && e.CreatorId == cs.Player.CombatId), "generated by the player");
        // another player: nothing
        var other = new PlayerState(77, StartingDecks.IroncladCharacterId, 70, 70, 3);
        var power = cs.Player.GetPower<EnnuiPower>()!;
        Assert.Equal(5m, power.ModifyHandDraw(cs, other, 5m));
        int before = cs.Player.Hand.Count;
        power.BeforeHandDraw(cs, other);
        Assert.Equal(before, cs.Player.Hand.Count);
    }

    public static void Test_V0113FoolC7_EnnuiPowerStateClonesAndHashes()
    {
        var cs = NewCombat();
        AddMonster(cs);
        CardCmd.AutoPlay(cs, AddToHand(cs, Ennui.CardId), null);
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        var clonePower = clone.Player.GetPower<EnnuiPower>()!;
        Assert.False(ReferenceEquals(clonePower, cs.Player.GetPower<EnnuiPower>()));
        Assert.Equal(1m, clonePower.SadnessAmount);
        clonePower.IncrementSadnessAmount();
        Assert.Equal(1m, cs.Player.GetPower<EnnuiPower>()!.SadnessAmount, "the original does not move");
        Assert.NotEqual(StateHasher.Hash(cs), StateHasher.Hash(clone), "SadnessAmount is hashed");
    }

    // ---------------------------------------------------------------------------------------------------- GROWTH

    public static void Test_V0113FoolC7_GrowthExhaustsHandSadnessForStretch()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        var s1 = AddToHand(cs, Sadness.CardId);
        var s2 = AddToHand(cs, Sadness.CardId);
        var s3 = AddToHand(cs, Sadness.CardId);
        var inDraw = AddToDraw(cs, Sadness.CardId);
        var growth = AddToHand(cs, Growth.CardId);
        Assert.Equal(12m, ((CalculatedVar)growth.Vars[Growth.CalculatedStretchKey]).Calculate(cs, growth, null), "preview 0 + 4 x 3");
        CardCmd.AutoPlay(cs, growth, null);
        Assert.SequenceEqual(new[] { s1, s2, s3 }, cs.Player.ExhaustPile.Cards.ToArray(), "exhausted in hand order");
        Assert.True(cs.Player.Hand.Contains(strike));
        Assert.True(cs.Player.DrawPile.Contains(inDraw), "only the hand counts");
        Assert.Equal(12, cs.Player.GetPower<StretchPower>()!.Amount);
        Assert.True(cs.Player.DiscardPile.Contains(growth));

        var up = AddToHand(cs, Growth.CardId);
        CardCmd.Upgrade(cs, up);
        AddToHand(cs, Sadness.CardId);
        AddToHand(cs, Sadness.CardId);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(12 + 12, cs.Player.GetPower<StretchPower>()!.Amount, "upgraded 6 x 2");
    }

    public static void Test_V0113FoolC7_GrowthWithNoSadnessGivesNothing()
    {
        var cs = NewCombat();
        AddMonster(cs);
        CardCmd.AutoPlay(cs, AddToHand(cs, Growth.CardId), null);
        Assert.Null(cs.Player.GetPower<StretchPower>(), "Stretch 0 is no power");
        Assert.Equal(0, cs.Player.ExhaustPile.Count);
    }

    // ---------------------------------------------------------------------------------------------------- JEST

    public static void Test_V0113FoolC7_JestBlocksThenAddsSadness()
    {
        var cs = NewCombat();
        AddMonster(cs);
        CardCmd.AutoPlay(cs, AddToHand(cs, AllIsWell.CardId), null);
        CardCmd.AutoPlay(cs, AddToHand(cs, Jest.CardId), null);
        Assert.Equal(14 + 4, cs.Player.Block, "14 block, then the Sadness triggers ALL_IS_WELL");
        Assert.Equal(1, cs.Player.Hand.Cards.Count(c => c.Id == Sadness.CardId));
        var up = AddToHand(cs, Jest.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(18 + 18 + 4, cs.Player.Block);
        Assert.Equal(2, cs.Player.Hand.Cards.Count(c => c.Id == Sadness.CardId));
    }

    public static void Test_V0113FoolC7_JestBlockIsPoweredByDexterity()
    {
        var cs = NewCombat();
        AddMonster(cs);
        PowerCmd.Apply<DexterityPower>(cs, cs.Player, 2m, cs.Player, null);
        CardCmd.AutoPlay(cs, AddToHand(cs, Jest.CardId), null);
        Assert.Equal(16, cs.Player.Block, "Move block: Dexterity applies");
    }

    // ---------------------------------------------------------------------------------------------------- MOURNING_BLOW

    public static void Test_V0113FoolC7_MourningBlowHitsThenBecomesSadnessInHand()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var card = AddToHand(cs, MourningBlow.CardId);
        Assert.Equal(PileType.Hand, card.GetResultLocationForCardPlay(cs).PileType, "Discard becomes Hand (MourningBlow.cs:116-124)");
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(90, m.CurrentHp);
        Assert.False(cs.Player.Hand.Contains(card));
        Assert.True(card.HasBeenRemovedFromState);
        Assert.Equal(1, cs.Player.Hand.Count);
        Assert.Equal(Sadness.CardId, cs.Player.Hand.Cards[0].Id, "the Sadness replacement goes to the hand");
        Assert.Equal(0, cs.Player.DiscardPile.Count);
        Assert.Equal(0, cs.Player.PlayPile.Count);

        var up = AddToHand(cs, MourningBlow.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(75, m.CurrentHp, "upgraded 15");
        Assert.Equal(2, cs.Player.Hand.Cards.Count(c => c.Id == Sadness.CardId));
    }

    public static void Test_V0113FoolC7_MourningBlowTransformsOnlyAfterTheLastReplay()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var card = AddToHand(cs, MourningBlow.CardId);
        card.BaseReplayCount = 1;
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(80, m.CurrentHp, "both plays hit (IsLastInSeries only on the second)");
        Assert.Equal(2, cs.History.CardPlaysFinished.Count);
        Assert.Equal(1, cs.Player.Hand.Count);
        Assert.Equal(Sadness.CardId, cs.Player.Hand.Cards[0].Id);
        Assert.Equal(1, cs.History.CountOf<CardGeneratedEntry>(e => e.CardId == Sadness.CardId), "one Sadness for the series");
    }

    public static void Test_V0113FoolC7_MourningBlowKeepsExhaustAsResultPile()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var card = AddToHand(cs, MourningBlow.CardId);
        card.ExhaustOnNextPlay = true;
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(0, cs.Player.Hand.Count);
        Assert.Equal(1, cs.Player.ExhaustPile.Count, "only Discard is changed to Hand");
        Assert.Equal(Sadness.CardId, cs.Player.ExhaustPile.Cards[0].Id);
    }

    // ---------------------------------------------------------------------------------------------------- PUNCH_OF_JOY

    public static void Test_V0113FoolC7_PunchOfJoyTransformsOneShuffledSadness()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var s1 = AddToHand(cs, Sadness.CardId);
        var s2 = AddToHand(cs, Sadness.CardId);
        var s3 = AddToHand(cs, Sadness.CardId);
        var punch = AddToHand(cs, PunchOfJoy.CardId);
        var clone = cs.DeepClone();
        int expected = clone.Player.Hand.Cards.Where(c => c.Id == Sadness.CardId).ToList()
            .StableShuffle(clone.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(clone))[0].InstanceId;
        CardCmd.AutoPlay(cs, punch, m);
        Assert.Equal(87, m.CurrentHp, "13 damage");
        Assert.Equal(clone.Rng.CombatCardSelection.Counter, cs.Rng.CombatCardSelection.Counter, "one StableShuffle on CombatCardSelection");
        var gone = new[] { s1, s2, s3 }.Where(s => !cs.Player.Hand.Contains(s)).ToList();
        Assert.Equal(1, gone.Count);
        Assert.Equal(expected, gone[0].InstanceId);
        Assert.Equal(1, cs.Player.Hand.Cards.Count(c => c.Id == Joy.CardId));
        Assert.Equal(3, cs.Player.Hand.Count);
        Assert.True(cs.Player.DiscardPile.Contains(punch));
    }

    public static void Test_V0113FoolC7_PunchOfJoyWithNoSadnessDrawsNoRng()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AddToDraw(cs, Sadness.CardId);
        var punch = AddToHand(cs, PunchOfJoy.CardId);
        CardCmd.Upgrade(cs, punch);
        int before = cs.Rng.CombatCardSelection.Counter;
        CardCmd.AutoPlay(cs, punch, m);
        Assert.Equal(83, m.CurrentHp, "upgraded 17");
        Assert.Equal(before, cs.Rng.CombatCardSelection.Counter);
        Assert.Equal(0, cs.Player.Hand.Count);
        Assert.Equal(Sadness.CardId, cs.Player.DrawPile.Cards[0].Id, "the draw pile's Sadness stays");
    }

    // ---------------------------------------------------------------------------------------------------- RUMMAGE

    public static void Test_V0113FoolC7_RummageDrawsThenAddsSadness()
    {
        var cs = NewCombat();
        AddMonster(cs);
        for (int i = 0; i < 6; i++)
        {
            AddToDraw(cs, StrikeIronclad.CardId);
        }
        CardCmd.AutoPlay(cs, AddToHand(cs, Rummage.CardId), null);
        Assert.SequenceEqual(new[] { StrikeIronclad.CardId, StrikeIronclad.CardId, StrikeIronclad.CardId, Sadness.CardId },
            cs.Player.Hand.Cards.Select(c => c.Id).ToArray(), "draw 3, then the Sadness");
        Assert.Equal(3, cs.Player.DrawPile.Count);
        Assert.Equal(1, cs.History.CountOf<CardGeneratedEntry>(e => e.CardId == Sadness.CardId && e.CreatorId == cs.Player.CombatId));
    }

    public static void Test_V0113FoolC7_RummageUpgradedDrawsFour()
    {
        var cs = NewCombat();
        AddMonster(cs);
        for (int i = 0; i < 6; i++)
        {
            AddToDraw(cs, StrikeIronclad.CardId);
        }
        var up = AddToHand(cs, Rummage.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(4, cs.Player.Hand.Cards.Count(c => c.Id == StrikeIronclad.CardId));
        Assert.Equal(Sadness.CardId, cs.Player.Hand.Cards[4].Id);
        Assert.Equal(2, cs.Player.DrawPile.Count);
    }

    // ---------------------------------------------------------------------------------------------------- SORROWFUL_STRIKE

    public static void Test_V0113FoolC7_SorrowfulStrikeHitsThenAddsTwoSadness()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        CardCmd.AutoPlay(cs, AddToHand(cs, SorrowfulStrike.CardId), m);
        Assert.Equal(87, m.CurrentHp);
        Assert.SequenceEqual(new[] { Sadness.CardId, Sadness.CardId }, cs.Player.Hand.Cards.Select(c => c.Id).ToArray());
        var up = AddToHand(cs, SorrowfulStrike.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(70, m.CurrentHp, "upgraded 17");
        Assert.Equal(4, cs.Player.Hand.Count);
        Assert.True(CardRegistry.Get(SorrowfulStrike.CardId).CanonicalTags.Contains(CardTag.Strike));
    }

    // ---------------------------------------------------------------------------------------------------- VITRIOL

    public static void Test_V0113FoolC7_VitriolWeakensThenAddsSadness()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var card = AddToHand(cs, Vitriol.CardId);
        CardCmd.AutoPlay(cs, card, m);
        var weak = m.GetPower<WeakPower>();
        Assert.NotNull(weak);
        Assert.Equal(2, weak!.Amount);
        Assert.Equal(cs.Player.CombatId, weak.ApplierId);
        Assert.Equal(100, m.CurrentHp);
        Assert.SequenceEqual(new[] { Sadness.CardId }, cs.Player.Hand.Cards.Select(c => c.Id).ToArray());
        Assert.True(cs.Player.DiscardPile.Contains(card));
        var up = AddToHand(cs, Vitriol.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(5, m.GetPower<WeakPower>()!.Amount, "2 + 3");
        Assert.Equal(2, cs.Player.Hand.Count);
    }

    // ---------------------------------------------------------------------------------------------------- CRYSTALLINE_EUPHORIA

    public static void Test_V0113FoolC7_CrystallineEuphoriaFillsTheHand()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AddToHand(cs, StrikeIronclad.CardId);
        AddToHand(cs, StrikeIronclad.CardId);
        Slot(cs, CrystallineEuphoria.PotionId).OnUseWrapper(cs.Run, cs.Player);
        Assert.Equal(CardPile.MaxCardsInHand, cs.Player.Hand.Count);
        Assert.SequenceEqual(new[] { StrikeIronclad.CardId, StrikeIronclad.CardId, Joy.CardId, Joy.CardId, Joy.CardId,
                Sadness.CardId, Sadness.CardId, Sadness.CardId, Sadness.CardId, Sadness.CardId },
            cs.Player.Hand.Cards.Select(c => c.Id).ToArray(), "3 Joy, then 10 - 5 Sadness");
        Assert.Equal(8, cs.History.CountOf<CardGeneratedEntry>(e => e.CreatorId == cs.Player.CombatId), "creator: the potion's owner");
        Assert.True(cs.Player.Hand.Cards.All(c => ReferenceEquals(c.Owner, cs.Player)));
    }

    public static void Test_V0113FoolC7_CrystallineEuphoriaWithAFullishHand()
    {
        var cs = NewCombat();
        AddMonster(cs);
        for (int i = 0; i < 8; i++)
        {
            AddToHand(cs, StrikeIronclad.CardId);
        }
        Slot(cs, CrystallineEuphoria.PotionId).OnUseWrapper(cs.Run, cs.Player);
        Assert.Equal(10, cs.Player.Hand.Count);
        Assert.Equal(2, cs.Player.Hand.Cards.Count(c => c.Id == Joy.CardId));
        Assert.Equal(1, cs.Player.DiscardPile.Cards.Count(c => c.Id == Joy.CardId), "the third Joy overflows");
        Assert.Equal(0, cs.History.CountOf<CardGeneratedEntry>(e => e.CardId == Sadness.CardId), "no free slot: no Sadness");
    }

    // ---------------------------------------------------------------------------------------------------- cross

    public static void Test_V0113FoolC7_BizarreLampNowGivesJoyThenSadness()
    {
        var cs = NewCombat();
        AddMonster(cs);
        RelicCmd.Obtain(cs.Run, new BizarreLamp(), cs.Player);
        Assert.Equal(1, cs.Player.TurnNumber);
        Hook.BeforeHandDraw(cs, cs.Player);
        Assert.SequenceEqual(new[] { Joy.CardId, Sadness.CardId }, cs.Player.Hand.Cards.Select(c => c.Id).ToArray());
        Assert.True(cs.Player.Hand.Cards[0].Def is Joy);
    }

    public static void Test_V0113FoolC7_ClonesOfAJoySadnessCombatAreIndependent()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        CardCmd.AutoPlay(cs, AddToHand(cs, AllIsWell.CardId), null);
        CardCmd.AutoPlay(cs, AddToHand(cs, Ecstasy.CardId), null);
        AddToHand(cs, Sadness.CardId);
        AddToHand(cs, MourningBlow.CardId);
        var clone = cs.DeepClone();
        ulong before = StateHasher.Hash(cs);
        Assert.Equal(before, StateHasher.Hash(clone));
        var cloneBlow = clone.Player.Hand.Cards.First(c => c.Id == MourningBlow.CardId);
        CardCmd.AutoPlay(clone, cloneBlow, clone.Monsters[0]);
        Assert.Equal(4, clone.Player.Block, "the transform Sadness triggers ALL_IS_WELL in the clone");
        Assert.Equal(before, StateHasher.Hash(cs), "the original did not move");
        Assert.Equal(0, cs.Player.Block);
        var blow = cs.Player.Hand.Cards.First(c => c.Id == MourningBlow.CardId);
        CardCmd.AutoPlay(cs, blow, m);
        Assert.Equal(StateHasher.Hash(clone), StateHasher.Hash(cs));
    }

    // ---- helpers ----

    private static void AssertCard(string id, Type type, int cost, CardType cardType, CardRarity rarity, TargetType target,
        CardKeyword[] keywords, CardTag[] tags, string[] varKeys, decimal[] varValues)
    {
        var def = CardRegistry.Get(id);
        Assert.True(def.GetType() == type, id);
        Assert.Equal(id, def.Id);
        Assert.Equal(cost, def.CanonicalCost, id + " cost");
        Assert.Equal(cardType, def.Type, id);
        Assert.Equal(rarity, def.Rarity, id);
        Assert.Equal(target, def.TargetType, id);
        Assert.False(def.CostsX, id);
        Assert.SequenceEqual(keywords, def.CanonicalKeywords.ToArray(), id + " keywords");
        Assert.SequenceEqual(tags, def.CanonicalTags.ToArray(), id + " tags");
        Assert.True(def.GetType().GetCustomAttributes(typeof(VersionExclusiveAttribute), false).Length == 1, id + " is VersionExclusive");
        var cs = NewCombat();
        var card = cs.CreateCard(def, cs.Player);
        Assert.SequenceEqual(varKeys, card.Vars.All.Select(v => v.Name).ToArray(), id + " var keys (game CanonicalVars order)");
        Assert.SequenceEqual(varValues, card.Vars.All.Select(v => v.BaseValue).ToArray(), id + " var values");
    }

    private static CardInstance Upgraded(CombatState cs, string id)
    {
        var card = cs.CreateCard(id, cs.Player);
        CardCmd.Upgrade(cs, card);
        return card;
    }

    // SetupPlayerTurn order (Combat/Loop/TurnFlow.cs:129-138), from BeforeHandDraw on, for a turn after the first.
    private static void StartPlayerTurn(CombatState cs)
    {
        var player = cs.Player;
        player.TurnNumber = 2;
        Hook.BeforeHandDraw(cs, player);
        decimal handDraw = Hook.ModifyHandDraw(cs, player, 5m);
        CardPileCmd.Draw(cs, handDraw, player, fromHandDraw: true);
        Hook.AfterPlayerTurnStart(cs, player);
    }

    private static PotionModel Slot(CombatState cs, string id)
    {
        var potion = PotionRegistry.Create(id);
        potion.AttachTo(cs.Player);
        cs.Player.PotionSlots[0] = potion;
        return potion;
    }

    private static CardInstance AddToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
        return card;
    }

    private static CardInstance AddToDraw(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.DrawPile.AddInternal(card);
        return card;
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        player.Energy = 3;
        var cs = new CombatState(player, "V0113_FOOL_C7", 0, new RunRngSet(4242UL));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C7_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_FOOL_C7_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}
