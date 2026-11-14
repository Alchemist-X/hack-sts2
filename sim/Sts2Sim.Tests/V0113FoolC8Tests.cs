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
/// Fool content batch C8 (v0.113.0): the nine tarots that were missing (JUDGEMENT, THE_FOOL, THE_EMPRESS, THE_HANGED_MAN,
/// THE_HIEROPHANT, STRENGTH, DEATH, THE_DEVIL, THE_HERMIT), MYTHIC_FORM + MYTHIC_FORM_POWER, BOUNCE, DEEP_STRETCH, HIDDEN_ROOTS,
/// SIMPLETON, TIMBER, ENCORE + ENCORE_POWER. Values and rules come from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.*
/// (citations in each def). Checked only against the decompiled code, never against the running game.
/// </summary>
public static class V0113FoolC8Tests
{
    private static readonly MonsterDouble DummyDef = new();

    // ---------------------------------------------------------------------------------------------- registration

    private sealed record Row(string Id, Type Class, int Cost, CardType Type, CardRarity Rarity, TargetType Target, bool Exhaust,
        string[] VarKeys, decimal[] Values, decimal[] UpgradedValues, int UpgradedCost);

    private static readonly Row[] Rows =
    {
        new(Judgement.CardId, typeof(Judgement), 0, CardType.Skill, CardRarity.Token, TargetType.AnyEnemy, true, new[] { "Threshold" }, new[] { 30m }, new[] { 40m }, 0),
        new(TheFool.CardId, typeof(TheFool), 0, CardType.Skill, CardRarity.Token, TargetType.Self, true, new[] { "Cards" }, new[] { 2m }, new[] { 3m }, 0),
        new(TheEmpress.CardId, typeof(TheEmpress), 0, CardType.Skill, CardRarity.Token, TargetType.AnyEnemy, true, new[] { "Power" }, new[] { 3m }, new[] { 4m }, 0),
        new(TheHangedMan.CardId, typeof(TheHangedMan), 0, CardType.Skill, CardRarity.Token, TargetType.Self, true, new[] { "HpLoss" }, new[] { 6m }, new[] { 3m }, 0),
        new(TheHierophant.CardId, typeof(TheHierophant), 0, CardType.Skill, CardRarity.Token, TargetType.Self, true, new[] { "Cards" }, new[] { 3m }, new[] { 4m }, 0),
        new(Strength.CardId, typeof(Strength), 0, CardType.Skill, CardRarity.Token, TargetType.Self, true, new[] { "StrengthPower" }, new[] { 4m }, new[] { 5m }, 0),
        new(Death.CardId, typeof(Death), 0, CardType.Skill, CardRarity.Token, TargetType.AnyEnemy, true, new[] { "DoomPower" }, new[] { 75m }, new[] { 99m }, 0),
        new(TheDevil.CardId, typeof(TheDevil), 0, CardType.Skill, CardRarity.Token, TargetType.Self, true, Array.Empty<string>(), Array.Empty<decimal>(), Array.Empty<decimal>(), 0),
        new(TheHermit.CardId, typeof(TheHermit), 0, CardType.Skill, CardRarity.Token, TargetType.Self, true, new[] { "Cards" }, new[] { 2m }, new[] { 3m }, 0),
        new(MythicForm.CardId, typeof(MythicForm), 3, CardType.Power, CardRarity.Rare, TargetType.Self, false, Array.Empty<string>(), Array.Empty<decimal>(), Array.Empty<decimal>(), 3),
        new(Bounce.CardId, typeof(Bounce), 1, CardType.Skill, CardRarity.Rare, TargetType.Self, false, new[] { "StretchPower" }, new[] { 10m }, new[] { 13m }, 1),
        new(DeepStretch.CardId, typeof(DeepStretch), 1, CardType.Skill, CardRarity.Common, TargetType.Self, false, new[] { "Cards", "StretchPower" }, new[] { 1m, 7m }, new[] { 1m, 10m }, 1),
        new(HiddenRoots.CardId, typeof(HiddenRoots), 1, CardType.Power, CardRarity.Uncommon, TargetType.Self, false, new[] { "HiddenRootsPower" }, new[] { 3m }, new[] { 4m }, 1),
        new(Simpleton.CardId, typeof(Simpleton), 2, CardType.Power, CardRarity.Rare, TargetType.Self, false, new[] { "SimpletonPower" }, new[] { 1m }, new[] { 1m }, 1),
        new(Timber.CardId, typeof(Timber), 3, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy, false, new[] { "Damage", "OnKillDamage" }, new[] { 20m, 30m }, new[] { 25m, 35m }, 3),
        new(Encore.CardId, typeof(Encore), 0, CardType.Skill, CardRarity.Rare, TargetType.Self, false, new[] { "Energy", "Cards", "EncorePower" }, new[] { 1m, 2m, 1m }, new[] { 1m, 3m, 1m }, 0),
    };

    public static void Test_V0113FoolC8_RegistrationFollowsTheDecompile()
    {
        var cs = NewCombat();
        AddMonster(cs);
        foreach (var row in Rows)
        {
            Assert.True(CardRegistry.TryGet(row.Id, out var def), $"{row.Id} is registered");
            Assert.Equal(row.Class, def!.GetType(), row.Id);
            Assert.Equal(row.Id, DeterministicHash.Slugify(row.Class.Name), $"{row.Id} slug of the class name");
            Assert.False(GameVersions.IsIncluded(row.Class, GameVersions.V0111), $"{row.Id} stays out of 0.111.0");
            Assert.True(GameVersions.IsIncluded(row.Class, "0.113.0"), $"{row.Id} is in 0.113.0");
            Assert.Equal(row.Cost, def.CanonicalCost, $"{row.Id} cost");
            Assert.Equal(row.Type, def.Type, $"{row.Id} type");
            Assert.Equal(row.Rarity, def.Rarity, $"{row.Id} rarity");
            Assert.Equal(row.Target, def.TargetType, $"{row.Id} target");
            Assert.Equal(0, def.CanonicalTags.Count, $"{row.Id} has no tags");
            Assert.SequenceEqual(row.Exhaust ? new[] { CardKeyword.Exhaust } : Array.Empty<CardKeyword>(), def.CanonicalKeywords.ToArray(), $"{row.Id} keywords");
            var card = cs.CreateCard(def, cs.Player);
            cs.Player.Hand.AddInternal(card);
            Assert.SequenceEqual(row.VarKeys, card.Vars.All.Select(v => v.Name).ToArray(), $"{row.Id} var keys in the game's order");
            Assert.SequenceEqual(row.Values, card.Vars.All.Select(v => v.BaseValue).ToArray(), $"{row.Id} base values");
            CardCmd.Upgrade(cs, card);
            Assert.True(card.IsUpgraded, $"{row.Id} upgrades");
            Assert.SequenceEqual(row.UpgradedValues, card.Vars.All.Select(v => v.BaseValue).ToArray(), $"{row.Id} upgraded values");
            Assert.Equal(row.UpgradedCost, card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All), $"{row.Id} upgraded cost");
        }
        Assert.False(CardRegistry.Get(MythicForm.CardId).CanBeGeneratedInCombat, "MythicForm.cs:116");
        Assert.True(CardRegistry.Get(Timber.CardId).CanBeGeneratedInCombat);
        Assert.Equal(ValueProp.Move, cs.CreateCard(Timber.CardId, cs.Player).Vars[Timber.OnKillDamageKey].Props, "Timber.cs:130 OnKillDamage is Move");
        Assert.Equal(MythicFormPower.PowerId, PowerRegistry.Create(MythicFormPower.PowerId).Id);
        Assert.Equal(EncorePower.PowerId, PowerRegistry.Create(EncorePower.PowerId).Id);
        Assert.False(GameVersions.IsIncluded(typeof(MythicFormPower), GameVersions.V0111));
        Assert.False(GameVersions.IsIncluded(typeof(EncorePower), GameVersions.V0111));
    }

    public static void Test_V0113FoolC8_TarotListIsCompleteAndOrdered()
    {
        var all = TarotCards.All;
        Assert.Equal(22, all.Count);
        Assert.SequenceEqual(TarotCards.Ids, all.Select(d => d.Id).ToArray(), "TarotCards.cs:16-60 order");
        Assert.True(all.All(d => d.Rarity == CardRarity.Token && d.CanonicalKeywords.Contains(CardKeyword.Exhaust)), "every tarot is an Exhaust token");
        var cs = NewCombat();
        Assert.SequenceEqual(TarotCards.Ids, TarotCards.AllowedInRun(cs.Run).Select(d => d.Id).ToArray(), "single player: every tarot is allowed");
    }

    // ---------------------------------------------------------------------------------------------- tarots

    public static void Test_V0113FoolC8_JudgementKillsAtOrBelowTheThreshold()
    {
        var cs = NewCombat();
        var low = AddMonster(cs, 30);
        var high = AddMonster(cs, 31);
        AutoPlay(cs, Judgement.CardId, high);
        Assert.Equal(31, high.CurrentHp, "31 > 30: nothing");
        Assert.True(high.IsAlive);
        AutoPlay(cs, Judgement.CardId, low);
        Assert.Equal(0, low.CurrentHp, "30 <= 30: SetCurrentHp 0 (Judgement.cs:56-61)");
        Assert.True(low.IsDead, "SetCurrentHp to 0 kills");

        var cs2 = NewCombat();
        var m40 = AddMonster(cs2, 40);
        AddMonster(cs2, 100);
        var up = AddToHand(cs2, Judgement.CardId);
        CardCmd.Upgrade(cs2, up);
        CardCmd.AutoPlay(cs2, up, m40);
        Assert.True(m40.IsDead, "upgraded threshold 40");
        Assert.True(cs2.Player.ExhaustPile.Contains(up), "Exhaust");
    }

    public static void Test_V0113FoolC8_TheEmpressAppliesWeakThenVulnerable()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 50);
        AutoPlay(cs, TheEmpress.CardId, m);
        Assert.Equal(3, m.GetPowerAmount<WeakPower>());
        Assert.Equal(3, m.GetPowerAmount<VulnerablePower>());
        var received = cs.History.PowerReceivedEntries.Where(e => e.PowerId == WeakPower.PowerId || e.PowerId == VulnerablePower.PowerId).Select(e => e.PowerId).ToArray();
        Assert.SequenceEqual(new[] { WeakPower.PowerId, VulnerablePower.PowerId }, received, "Weak first (TheEmpress.cs:114), then Vulnerable (:102)");
        Assert.True(cs.History.PowerReceivedEntries.All(e => e.ApplierId == cs.Player.CombatId), "applier: the owner");

        var up = AddToHand(cs, TheEmpress.CardId);
        CardCmd.Upgrade(cs, up);
        var m2 = AddMonster(cs, 50);
        CardCmd.AutoPlay(cs, up, m2);
        Assert.Equal(4, m2.GetPowerAmount<WeakPower>());
        Assert.Equal(4, m2.GetPowerAmount<VulnerablePower>());
    }

    public static void Test_V0113FoolC8_StrengthAndDeath()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        AutoPlay(cs, Strength.CardId, null);
        Assert.Equal(4, cs.Player.GetPowerAmount<StrengthPower>(), "Strength.cs:81");
        var up = AddToHand(cs, Strength.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(9, cs.Player.GetPowerAmount<StrengthPower>(), "4 + 5");

        AutoPlay(cs, Death.CardId, m);
        Assert.Equal(75, m.GetPowerAmount<DoomPower>(), "Death.cs:84");
        Assert.Equal(cs.Player.CombatId, m.GetPower<DoomPower>()!.ApplierId, "applier: the owner");
        var upDeath = AddToHand(cs, Death.CardId);
        CardCmd.Upgrade(cs, upDeath);
        CardCmd.AutoPlay(cs, upDeath, m);
        Assert.Equal(75 + 99, m.GetPowerAmount<DoomPower>());
        Assert.Equal(200, m.CurrentHp, "Doom does nothing until the end of the enemy turn");
    }

    public static void Test_V0113FoolC8_TheHangedManLosesHpAndGrantsAnExtraTurnFromTheOwner()
    {
        var cs = NewCombat();
        AddMonster(cs);
        cs.Player.Block = 10;
        AutoPlay(cs, TheHangedMan.CardId, null);
        Assert.Equal(74, cs.Player.CurrentHp, "6 HP, Unblockable (TheHangedMan.cs:68)");
        Assert.Equal(10, cs.Player.Block, "the block is untouched");
        var extra = Assert.NotNull(cs.Player.GetPower<ExtraTurnPower>());
        Assert.Equal(1, extra.Amount);
        Assert.Equal(cs.Player.CombatId, extra.ApplierId, "the applier is the owner, not null (TheHangedMan.cs:84)");
        Assert.True(extra.ShouldTakeExtraTurn(cs, cs.Player));

        var up = AddToHand(cs, TheHangedMan.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(71, cs.Player.CurrentHp, "upgraded: 3 HP");
        Assert.Equal(2, cs.Player.GetPowerAmount<ExtraTurnPower>(), "stacks");
    }

    public static void Test_V0113FoolC8_TheFoolAutoPlaysRandomPlayableHandCards()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var dazed = AddToHand(cs, Dazed.CardId);
        var defends = Enumerable.Range(0, 3).Select(_ => AddToHand(cs, DefendIronclad.CardId)).ToList();

        // the expected picks, computed on a clone with the same stream and order (TheFool.cs:65)
        var clone = cs.DeepClone();
        var cloneHand = clone.Player.Hand.Cards.Where(c => !c.HasKeywordInCombat(clone, CardKeyword.Unplayable)).ToList();
        var first = cloneHand.ToList().StableShuffle(clone.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(clone)).First();
        cloneHand.Remove(first);
        var second = cloneHand.ToList().StableShuffle(clone.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(clone)).First();

        AutoPlay(cs, TheFool.CardId, null);
        Assert.Equal(10, cs.Player.Block, "two Defends played");
        Assert.True(cs.Player.Hand.Contains(dazed), "Unplayable cards are never picked while a playable one exists");
        Assert.Equal(2, cs.Player.Hand.Count);
        var played = defends.Where(d => !cs.Player.Hand.Contains(d)).Select(d => d.InstanceId).OrderBy(i => i).ToArray();
        Assert.SequenceEqual(new[] { first.InstanceId, second.InstanceId }.OrderBy(i => i).ToArray(), played, "the CombatCardSelection StableShuffle picks");

        var up = AddToHand(cs, TheFool.CardId);
        CardCmd.Upgrade(cs, up);
        AddToHand(cs, DefendIronclad.CardId);
        AddToHand(cs, DefendIronclad.CardId);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(25, cs.Player.Block, "upgraded: three more Defends");
        Assert.SequenceEqual(new[] { dazed }, cs.Player.Hand.Cards.ToArray());
    }

    public static void Test_V0113FoolC8_TheFoolFallsBackToUnplayableCards()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        AddToHand(cs, Dazed.CardId);
        AddToHand(cs, Dazed.CardId);
        AddToHand(cs, Dazed.CardId);
        AutoPlay(cs, TheFool.CardId, null);
        Assert.Equal(1, cs.Player.Hand.Count, "with only Unplayable cards it picks one anyway (TheFool.cs:66-68); AutoPlay moves it out unplayed");

        var empty = NewCombat();
        AddMonster(empty, 50);
        AutoPlay(empty, TheFool.CardId, null);
        Assert.Equal(0, empty.Player.Hand.Count, "empty hand: nothing happens");
    }

    public static void Test_V0113FoolC8_TheHierophantAddsDiscountedDistinctColorlessCards()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var clone = cs.DeepClone();
        var options = CardPools.Colorless.GetUnlockedCards(clone.Run.Unlocks, CardPools.MultiplayerConstraintFor(clone.Run));
        var expected = CardFactory.GetDistinctForCombat(clone, clone.Player, options, 3, clone.Run.Rng.CombatCardGeneration).Select(c => c.Id).ToArray();

        AutoPlay(cs, TheHierophant.CardId, null);
        var hand = cs.Player.Hand.Cards.ToList();
        Assert.SequenceEqual(expected, hand.Select(c => c.Id).ToArray(), "GetDistinctForCombat over the Colorless pool on CombatCardGeneration (TheHierophant.cs:51)");
        Assert.Equal(3, hand.Select(c => c.Id).Distinct().Count(), "distinct");
        foreach (var card in hand)
        {
            Assert.True(card.Def.VisualCardPool.IsColorless, $"{card.Id} is colorless");
            int baseCost = card.EnergyCost.GetWithModifiers(CostModifiers.None);
            if (!card.EnergyCost.CostsX)
            {
                Assert.Equal(Math.Max(0, baseCost - 1), card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All), $"{card.Id} costs 1 less (TheHierophant.cs:71)");
            }
        }

        var cs2 = NewCombat();
        AddMonster(cs2, 50);
        var up = AddToHand(cs2, TheHierophant.CardId);
        CardCmd.Upgrade(cs2, up);
        CardCmd.AutoPlay(cs2, up, null);
        Assert.Equal(4, cs2.Player.Hand.Count, "upgraded: 4 cards");
    }

    public static void Test_V0113FoolC8_TheDevilExhaustsTheHandAndAutoPlaysThatManyFromTheTop()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var handCards = new[] { AddToHand(cs, Dazed.CardId), AddToHand(cs, StrikeIronclad.CardId), AddToHand(cs, DefendIronclad.CardId) };
        var top = new List<CardInstance>();
        for (int i = 0; i < 4; i++)
        {
            var d = cs.CreateCard(DefendIronclad.CardId, cs.Player);
            cs.Player.DrawPile.AddInternal(d);
            top.Add(d);
        }
        var devil = AddToHand(cs, TheDevil.CardId);
        CardCmd.AutoPlay(cs, devil, null);
        Assert.True(handCards.All(c => cs.Player.ExhaustPile.Contains(c)), "every hand card exhausted (TheDevil.cs:89)");
        Assert.Equal(15, cs.Player.Block, "3 cards exhausted -> 3 Defends auto-played from the top");
        Assert.SequenceEqual(new[] { top[3] }, cs.Player.DrawPile.Cards.ToArray(), "the bottom card stays");
        Assert.True(top.Take(3).All(c => !c.IsUpgraded), "not upgraded");
        Assert.True(cs.Player.ExhaustPile.Contains(devil));
    }

    public static void Test_V0113FoolC8_UpgradedTheDevilUpgradesTheAutoPlayedCards()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        AddToHand(cs, DefendIronclad.CardId);
        AddToHand(cs, DefendIronclad.CardId);
        var top = new List<CardInstance>();
        for (int i = 0; i < 3; i++)
        {
            var d = cs.CreateCard(DefendIronclad.CardId, cs.Player);
            cs.Player.DrawPile.AddInternal(d);
            top.Add(d);
        }
        var devil = AddToHand(cs, TheDevil.CardId);
        CardCmd.Upgrade(cs, devil);
        CardCmd.AutoPlay(cs, devil, null);
        Assert.Equal(16, cs.Player.Block, "2 upgraded Defends (8 each, TheDevil.cs:108-112)");
        Assert.True(top[0].IsUpgraded && top[1].IsUpgraded, "the picked cards were upgraded");
        Assert.False(top[2].IsUpgraded, "the third card was not picked");

        var empty = NewCombat();
        AddMonster(empty, 50);
        var d0 = empty.CreateCard(DefendIronclad.CardId, empty.Player);
        empty.Player.DrawPile.AddInternal(d0);
        AutoPlay(empty, TheDevil.CardId, null);
        Assert.Equal(0, empty.Player.Block, "empty hand: count 0, nothing auto-played");
        Assert.True(empty.Player.DrawPile.Contains(d0));
    }

    public static void Test_V0113FoolC8_TheHermitDiscardsOrExhaustsACurseThenDraws()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        var curse = AddToHand(cs, Clumsy.CardId);
        AddToHand(cs, DefendIronclad.CardId);
        for (int i = 0; i < 5; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        }
        var answerer = new PickAnswerer(1);
        cs.Choice.Answerer = answerer;
        AutoPlay(cs, TheHermit.CardId, null);
        var prompt = answerer.Prompts.Single();
        Assert.Equal(ChoicePromptKind.HandSelect, prompt.Kind);
        Assert.Equal("THE_HERMIT:OnPlay", prompt.SiteId);
        Assert.Equal(1, prompt.MinSelect);
        Assert.Equal(1, prompt.MaxSelect);
        Assert.True(cs.Player.ExhaustPile.Contains(curse), "a Curse is exhausted (TheHermit.cs:121-123)");
        Assert.False(cs.Player.DiscardPile.Contains(curse));
        Assert.Equal(2 + 2, cs.Player.Hand.Count, "2 left + 2 drawn");
        Assert.Equal(3, cs.Player.DrawPile.Count);

        var up = AddToHand(cs, TheHermit.CardId);
        CardCmd.Upgrade(cs, up);
        cs.Choice.Answerer = new PickAnswerer(0);
        CardCmd.AutoPlay(cs, up, null);
        Assert.True(cs.Player.DiscardPile.Contains(strike), "a non-curse is discarded (TheHermit.cs:133)");
        Assert.Equal(3 + 3, cs.Player.Hand.Count, "upgraded: draw 3");
        Assert.Equal(0, cs.Player.DrawPile.Count);
    }

    // ---------------------------------------------------------------------------------------------- Mythic Form

    public static void Test_V0113FoolC8_MythicFormAppliesThePowerAndCountsUpgrades()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        AutoPlay(cs, MythicForm.CardId, null);
        var power = Assert.NotNull(cs.Player.GetPower<MythicFormPower>());
        Assert.Equal(1, power.Amount);
        Assert.Equal(0, power.Upgraded);
        Assert.Equal(PowerType.Buff, power.Type);
        Assert.Equal(PowerStackType.Counter, power.StackType);
        var up = AddToHand(cs, MythicForm.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.True(ReferenceEquals(power, cs.Player.GetPower<MythicFormPower>()), "one stacked instance");
        Assert.Equal(2, power.Amount);
        Assert.Equal(1, power.Upgraded, "only the upgraded copy increments Upgraded (MythicForm.cs:92-94)");
    }

    public static void Test_V0113FoolC8_MythicFormPowerDrawsTarotsAtHandDrawUpgradedFirst()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var power = Assert.NotNull(PowerCmd.Apply<MythicFormPower>(cs, cs.Player, 3m, cs.Player, null));
        power.IncrementUpgraded();
        power.IncrementUpgraded();
        var clone = cs.DeepClone();
        var allowed = TarotCards.AllowedInRun(clone.Run);
        var expected = Enumerable.Range(0, 3).Select(_ => clone.Rng.CombatCardSelection.NextItem((IReadOnlyList<CardDef>)allowed)!.Id).ToArray();

        Hook.BeforeHandDraw(cs, cs.Player);
        var hand = cs.Player.Hand.Cards.ToList();
        Assert.SequenceEqual(expected, hand.Select(c => c.Id).ToArray(), "NextItem on CombatCardSelection over the 22 tarots in order (MythicFormPower.cs:93)");
        Assert.SequenceEqual(new[] { true, true, false }, hand.Select(c => c.IsUpgraded).ToArray(), "the first Upgraded cards are upgraded (:97-99)");
        Assert.True(hand.All(c => c.Rarity == CardRarity.Token));
        Assert.Equal(2, power.Upgraded, "drawing does not spend Upgraded");

        Hook.BeforeHandDraw(cs, cs.Player);
        Assert.Equal(6, cs.Player.Hand.Count, "every hand draw");
    }

    public static void Test_V0113FoolC8_MythicFormPowerClonesAndHashesUpgraded()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var power = Assert.NotNull(PowerCmd.Apply<MythicFormPower>(cs, cs.Player, 1m, cs.Player, null));
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        clone.Player.GetPower<MythicFormPower>()!.IncrementUpgraded();
        Assert.Equal(0, power.Upgraded, "the original is untouched");
        Assert.NotEqual(StateHasher.Hash(cs), StateHasher.Hash(clone), "Upgraded is hashed");
        power.IncrementUpgraded();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
    }

    // ---------------------------------------------------------------------------------------------- Stretch cards

    public static void Test_V0113FoolC8_BounceGivesStretchAndReturnsAfterBeingPlayedLastTurn()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var bounce = AddToHand(cs, Bounce.CardId);
        CardCmd.AutoPlay(cs, bounce, null);
        Assert.Equal(10, cs.Player.GetPowerAmount<StretchPower>(), "Bounce.cs:125");
        Assert.True(cs.Player.DiscardPile.Contains(bounce));

        Hook.BeforeHandDraw(cs, cs.Player);
        Assert.True(cs.Player.DiscardPile.Contains(bounce), "played this turn, not last turn: stays");

        cs.Player.TurnNumber++;
        Hook.BeforeHandDraw(cs, cs.Player);
        Assert.True(cs.Player.Hand.Contains(bounce), "played during the last player turn: back to the hand (Bounce.cs:55-62)");
        Assert.False(cs.Player.DiscardPile.Contains(bounce));
        Hook.BeforeHandDraw(cs, cs.Player);
        Assert.Equal(1, cs.Player.Hand.Cards.Count(c => ReferenceEquals(c, bounce)), "already in the hand: not moved again");

        cs.Player.TurnNumber++;
        CardPileCmd.Add(cs, bounce, PileType.Discard);
        Hook.BeforeHandDraw(cs, cs.Player);
        Assert.True(cs.Player.DiscardPile.Contains(bounce), "two turns ago does not count");

        var up = AddToHand(cs, Bounce.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(23, cs.Player.GetPowerAmount<StretchPower>(), "10 + 13");
    }

    public static void Test_V0113FoolC8_DeepStretchGivesStretchThenDraws()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        for (int i = 0; i < 3; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        }
        AutoPlay(cs, DeepStretch.CardId, null);
        Assert.Equal(7, cs.Player.GetPowerAmount<StretchPower>());
        Assert.Equal(1, cs.Player.Hand.Count, "draw 1");
        var up = AddToHand(cs, DeepStretch.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(17, cs.Player.GetPowerAmount<StretchPower>(), "7 + 10");
        Assert.Equal(2, cs.Player.Hand.Count, "upgraded still draws 1");
    }

    public static void Test_V0113FoolC8_HiddenRootsAppliesItsPowerWhichGivesStretchEachTurn()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        AutoPlay(cs, HiddenRoots.CardId, null);
        var power = Assert.NotNull(cs.Player.GetPower<HiddenRootsPower>());
        Assert.Equal(3, power.Amount);
        Assert.Equal(cs.Player.CombatId, power.ApplierId);
        Assert.False(cs.Player.HasPower<StretchPower>(), "nothing at once");
        power.AfterSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(3, cs.Player.GetPowerAmount<StretchPower>(), "HiddenRootsPower.cs AfterSideTurnStart");
        var up = AddToHand(cs, HiddenRoots.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(7, power.Amount, "3 + 4");
    }

    public static void Test_V0113FoolC8_SimpletonAppliesItsPower()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        AutoPlay(cs, Simpleton.CardId, null);
        Assert.Equal(1, cs.Player.GetPowerAmount<SimpletonPower>(), "Simpleton.cs:80");
        var up = AddToHand(cs, Simpleton.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(1, up.EnergyCost.GetWithModifiers(cs, up, CostModifiers.All), "upgrade: cost 1 (Simpleton.cs:132)");
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(2, cs.Player.GetPowerAmount<SimpletonPower>());
    }

    // ---------------------------------------------------------------------------------------------- Timber

    public static void Test_V0113FoolC8_TimberSplashesAllEnemiesOnlyOnAKill()
    {
        var cs = NewCombat();
        var target = AddMonster(cs, 21);
        var other = AddMonster(cs, 100);
        AutoPlay(cs, Timber.CardId, target);
        Assert.Equal(1, target.CurrentHp, "20 damage, no kill");
        Assert.Equal(100, other.CurrentHp, "no kill: no splash");

        var cs2 = NewCombat();
        var t2 = AddMonster(cs2, 20);
        var o2 = AddMonster(cs2, 100);
        var o3 = AddMonster(cs2, 100);
        AutoPlay(cs2, Timber.CardId, t2);
        Assert.True(t2.IsDead, "20 kills");
        Assert.Equal(70, o2.CurrentHp, "OnKillDamage 30 to every opponent (Timber.cs:88-90)");
        Assert.Equal(70, o3.CurrentHp);

        var cs3 = NewCombat();
        var t3 = AddMonster(cs3, 25);
        var o4 = AddMonster(cs3, 100);
        var up = AddToHand(cs3, Timber.CardId);
        CardCmd.Upgrade(cs3, up);
        CardCmd.AutoPlay(cs3, up, t3);
        Assert.True(t3.IsDead, "upgraded 25 kills");
        Assert.Equal(65, o4.CurrentHp, "upgraded splash 35");
    }

    // ---------------------------------------------------------------------------------------------- Encore

    public static void Test_V0113FoolC8_EncoreGainsEnergyDrawsAndLimitsTheRestOfTheTurn()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        for (int i = 0; i < 4; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        }
        var encore = AddToHand(cs, Encore.CardId);
        CardCmd.AutoPlay(cs, encore, null);
        Assert.Equal(4, cs.Player.Energy, "+1 energy (Encore.cs:121)");
        Assert.Equal(2, cs.Player.Hand.Count, "draw 2 (Encore.cs:110)");
        var power = Assert.NotNull(cs.Player.GetPower<EncorePower>());
        Assert.Equal(PowerType.Debuff, power.Type);
        Assert.Equal(1, power.Amount);
        Assert.Equal(0, power.CardsPlayedSinceApplied, "Encore's own play started before the power: not counted (EncorePower.cs:147)");
        Assert.Equal(1, power.PlaysRemaining);

        var buffer = new List<GameAction>();
        LegalActionGenerator.Fill(cs, buffer);
        Assert.Equal(2, buffer.Count(a => a.Kind == ActionKind.PlayCard), "both drawn cards are playable");

        var first = cs.Player.Hand[0];
        CardCmd.AutoPlay(cs, first, null);
        Assert.Equal(1, power.CardsPlayedSinceApplied);
        Assert.Equal(0, power.PlaysRemaining);
        Assert.Equal(0, power.CardsBeingPlayedIds.Count);
        var second = cs.Player.Hand[0];
        Assert.False(LegalActionGenerator.CanPlay(cs, second, out var reason), "Amount plays used up");
        Assert.True((reason & UnplayableReason.BlockedByHook) != 0, "ShouldPlay (EncorePower.cs:131-139)");
        buffer.Clear();
        LegalActionGenerator.Fill(cs, buffer);
        Assert.Equal(0, buffer.Count(a => a.Kind == ActionKind.PlayCard), "no play is legal");
        Assert.True(buffer.Contains(GameAction.EndTurn));
        int block = cs.Player.Block;
        CardCmd.AutoPlay(cs, second, null);
        Assert.Equal(block, cs.Player.Block, "an auto-play is blocked too");
        Assert.True(cs.Player.DiscardPile.Contains(second));

        power.AfterSideTurnEnd(cs, CombatSide.Enemy, new CreatureState[] { cs.Monsters[0] });
        Assert.True(cs.Player.HasPower<EncorePower>(), "the enemy side's turn end: kept");
        power.AfterSideTurnEnd(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.False(cs.Player.HasPower<EncorePower>(), "removed at its owner's turn end (EncorePower.cs:158-167)");

        var up = AddToHand(cs, Encore.CardId);
        CardCmd.Upgrade(cs, up);
        int handBefore = cs.Player.Hand.Count;
        cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(handBefore - 1 + 3, cs.Player.Hand.Count, "upgraded: draw 3");
    }

    public static void Test_V0113FoolC8_EncoreCountsTheCardBeingPlayed()
    {
        // a card whose play starts under ENCORE_POWER 1 fills the limit while it is being played, so the cards THE_FOOL
        // auto-plays during its own play are refused (played + cardsBeingPlayed.Count < Amount, EncorePower.cs:138)
        var cs = NewCombat();
        AddMonster(cs, 50);
        var power = Assert.NotNull(PowerCmd.Apply<EncorePower>(cs, cs.Player, 1m, cs.Player, null));
        var d1 = AddToHand(cs, DefendIronclad.CardId);
        var d2 = AddToHand(cs, DefendIronclad.CardId);
        AutoPlay(cs, TheFool.CardId, null);
        Assert.Equal(0, cs.Player.Block, "both picks refused");
        Assert.True(cs.Player.DiscardPile.Contains(d1) && cs.Player.DiscardPile.Contains(d2), "refused auto-plays go to the result pile unplayed");
        Assert.Equal(1, power.CardsPlayedSinceApplied, "only THE_FOOL counted");
        Assert.Equal(0, power.CardsBeingPlayedIds.Count);
        PowerCmd.Apply<EncorePower>(cs, cs.Player, 1m, cs.Player, null);
        Assert.Equal(2, power.Amount, "stacks");
        Assert.Equal(1, power.PlaysRemaining, "the count survives stacking");
    }

    public static void Test_V0113FoolC8_EncorePowerClonesAndHashesItsCounters()
    {
        var cs = NewCombat();
        AddMonster(cs, 50);
        var power = Assert.NotNull(PowerCmd.Apply<EncorePower>(cs, cs.Player, 2m, cs.Player, null));
        var d = AddToHand(cs, DefendIronclad.CardId);
        power.BeforeCardPlayed(cs, new CardPlay(cs, d, null));
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        var clonePower = clone.Player.GetPower<EncorePower>()!;
        Assert.SequenceEqual(new[] { d.InstanceId }, clonePower.CardsBeingPlayedIds.ToArray(), "ids, not references");
        var cd = clone.Player.Hand.Cards.Single();
        clonePower.AfterCardPlayed(clone, new CardPlay(clone, cd, null));
        Assert.Equal(1, clonePower.CardsPlayedSinceApplied);
        Assert.Equal(0, clonePower.CardsBeingPlayedIds.Count);
        Assert.Equal(0, power.CardsPlayedSinceApplied, "the original is untouched");
        Assert.Equal(1, power.CardsBeingPlayedIds.Count);
        Assert.NotEqual(StateHasher.Hash(cs), StateHasher.Hash(clone), "the counters are hashed");
        power.AfterCardPlayed(cs, new CardPlay(cs, d, null));
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        // AfterCardPlayed of a card that was never remembered does not count (EncorePower.cs:147)
        power.AfterCardPlayed(cs, new CardPlay(cs, d, null));
        Assert.Equal(1, power.CardsPlayedSinceApplied);
    }

    // ---- helpers ----

    private sealed class PickAnswerer : IChoiceAnswerer
    {
        private readonly int[] _picks;

        public PickAnswerer(params int[] picks)
        {
            _picks = picks;
        }

        public List<ChoicePrompt> Prompts { get; } = new();

        public ChoiceAnswer Answer(ChoicePrompt prompt)
        {
            Prompts.Add(prompt);
            return new ChoiceAnswer(_picks, false);
        }
    }

    private static CardInstance AddToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
        return card;
    }

    private static void AutoPlay(CombatState cs, string cardId, CreatureState? target) => CardCmd.AutoPlay(cs, AddToHand(cs, cardId), target);

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        player.Energy = 3;
        var cs = new CombatState(player, "V0113_FOOL_C8", 0, new RunRngSet(new Rng(8181UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C8_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_FOOL_C8_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}
