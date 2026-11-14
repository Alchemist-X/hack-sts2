using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// v0.113.0 Fool content batch C1 (Shoot cards): QUICK_SHOT, HEAVY_SHOT, HOBBLING_SHOT, BLOSSOM_SHOT, RAIN_SHOT, RAPID_SHOT,
/// REPEAT_SHOT, SKY_SHOT, DIVINE_SHOT, TRICK_SHOT, THE_SHOT, FLORESCENCE (FOOLISH_SHOT and MELODIC_SHOT were ported with the
/// kernel). Values from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/<Class>.cs (BLOSSOM_SHOT and RAIN_SHOT bodies
/// from night/fool/GAPS.md sections 2 and 3). Default tests run the v0.113.0 rules; the test player is an Ironclad that gets its
/// arrow slots by hand (ArrowCmd.GainArrowSlot) or from the Shoot-tag rule.
/// </summary>
public static class V0113FoolC1Tests
{
    private static readonly MonsterDouble DummyDef = new();

    // ---- registration (id, cost, type, rarity, target, tags, keywords, var keys in the game's order, base values) ----

    public static void Test_V0113FoolC1_Registration()
    {
        AssertRegistered(QuickShot.CardId, typeof(QuickShot), 0, CardType.Attack, CardRarity.Common, Array.Empty<CardKeyword>(), new[] { "Damage" });
        AssertRegistered(HeavyShot.CardId, typeof(HeavyShot), 2, CardType.Attack, CardRarity.Common, Array.Empty<CardKeyword>(), new[] { "Damage", "AimMultiplier" });
        AssertRegistered(HobblingShot.CardId, typeof(HobblingShot), 1, CardType.Attack, CardRarity.Uncommon, Array.Empty<CardKeyword>(), new[] { "Damage", "Power" });
        AssertRegistered(BlossomShot.CardId, typeof(BlossomShot), 2, CardType.Attack, CardRarity.Uncommon, Array.Empty<CardKeyword>(), new[] { "Damage" });
        AssertRegistered(RainShot.CardId, typeof(RainShot), 1, CardType.Attack, CardRarity.Common, Array.Empty<CardKeyword>(), new[] { "Damage" });
        AssertRegistered(RapidShot.CardId, typeof(RapidShot), 1, CardType.Attack, CardRarity.Uncommon, Array.Empty<CardKeyword>(), new[] { "Damage", "HitCount" });
        AssertRegistered(RepeatShot.CardId, typeof(RepeatShot), 0, CardType.Attack, CardRarity.Rare, Array.Empty<CardKeyword>(), new[] { "Damage" });
        AssertRegistered(SkyShot.CardId, typeof(SkyShot), 1, CardType.Attack, CardRarity.Rare, new[] { CardKeyword.Exhaust, CardKeyword.Innate }, new[] { "Damage" });
        AssertRegistered(DivineShot.CardId, typeof(DivineShot), 0, CardType.Attack, CardRarity.Ancient, new[] { CardKeyword.Retain }, new[] { "Damage" });
        AssertRegistered(TrickShot.CardId, typeof(TrickShot), 1, CardType.Attack, CardRarity.Uncommon, Array.Empty<CardKeyword>(), new[] { "Damage" });
        AssertRegistered(TheShot.CardId, typeof(TheShot), 1, CardType.Attack, CardRarity.Token, Array.Empty<CardKeyword>(), new[] { "CalculationBase", "ExtraDamage", "CalculatedDamage" });

        var flo = CardRegistry.Get(Florescence.CardId);
        Assert.True(flo is Florescence);
        Assert.Equal(0, flo.CanonicalCost);
        Assert.Equal(CardType.Skill, flo.Type);
        Assert.Equal(CardRarity.Rare, flo.Rarity);
        Assert.Equal(TargetType.Self, flo.TargetType);
        Assert.Equal(0, flo.CanonicalTags.Count, "FLORESCENCE has no tag (Florescence.cs)");
        Assert.SequenceEqual(new[] { CardKeyword.Exhaust }, flo.CanonicalKeywords.ToArray(), "Florescence.cs:152");
        var cs = NewCombat();
        AddMonster(cs);
        Assert.Equal(0, cs.CreateCard(flo, cs.Player).Vars.All.Count(), "no vars (Florescence.cs:154)");

        Assert.True(CardRegistry.Get(RepeatShot.CardId).CostsX, "HasEnergyCostX (RepeatShot.cs:110)");
        Assert.False(CardRegistry.Get(QuickShot.CardId).CostsX);
        Assert.True(CardRegistry.Get(HeavyShot.CardId) is IModifyAimAmount, "HEAVY_SHOT scales Aim");
        Assert.False(CardRegistry.Get(QuickShot.CardId) is IModifyAimAmount);
    }

    public static void Test_V0113FoolC1_BaseValuesAndUpgrades()
    {
        var cs = NewCombat();
        AddMonster(cs);
        CheckDamage(cs, QuickShot.CardId, 10m, 13m);
        CheckDamage(cs, HeavyShot.CardId, 20m, 25m);
        CheckDamage(cs, HobblingShot.CardId, 13m, 14m);
        CheckDamage(cs, BlossomShot.CardId, 11m, 14m);
        CheckDamage(cs, RainShot.CardId, 12m, 15m);
        CheckDamage(cs, RapidShot.CardId, 3m, 3m);
        CheckDamage(cs, RepeatShot.CardId, 15m, 20m);
        CheckDamage(cs, SkyShot.CardId, 30m, 40m);
        CheckDamage(cs, DivineShot.CardId, 40m, 50m);
        CheckDamage(cs, TrickShot.CardId, 12m, 15m);

        var heavy = cs.CreateCard(HeavyShot.CardId, cs.Player);
        Assert.Equal(2m, heavy.Vars["AimMultiplier"].BaseValue);
        CardCmd.Upgrade(cs, heavy);
        Assert.Equal(2m, heavy.Vars["AimMultiplier"].BaseValue, "the multiplier is not upgraded");

        var hob = cs.CreateCard(HobblingShot.CardId, cs.Player);
        Assert.Equal(1m, hob.Vars["Power"].BaseValue);
        CardCmd.Upgrade(cs, hob);
        Assert.Equal(2m, hob.Vars["Power"].BaseValue, "HobblingShot.cs:204 Power +1");

        var rapid = cs.CreateCard(RapidShot.CardId, cs.Player);
        Assert.True(rapid.Vars.HitCount is HitCountVar);
        Assert.Equal(3m, rapid.Vars.HitCount.BaseValue);
        CardCmd.Upgrade(cs, rapid);
        Assert.Equal(4m, rapid.Vars.HitCount.BaseValue, "RapidShot.cs:136 HitCount +1");
        Assert.Equal(3m, rapid.Vars.Damage.BaseValue);

        var shot = cs.CreateCard(TheShot.CardId, cs.Player);
        Assert.Equal(0m, shot.Vars.CalculationBase.BaseValue);
        Assert.Equal(10m, shot.Vars.ExtraDamage.BaseValue);
        Assert.Equal(ValueProp.Move | ValueProp.FromArrow, shot.Vars.CalculatedDamage.Props);
        CardCmd.Upgrade(cs, shot);
        Assert.Equal(13m, shot.Vars.ExtraDamage.BaseValue, "TheShot.cs:156 ExtraDamage +3");

        foreach (var id in new[] { QuickShot.CardId, HeavyShot.CardId, SkyShot.CardId, DivineShot.CardId, TrickShot.CardId, RepeatShot.CardId, RainShot.CardId, BlossomShot.CardId })
        {
            var c = cs.CreateCard(id, cs.Player);
            int cost = c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All);
            CardCmd.Upgrade(cs, c);
            Assert.Equal(cost, c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All), id + ": the upgrade does not change the cost");
        }
    }

    // ---- the common AttackCommand path: no available arrow, no damage (one check per card) ----

    public static void Test_V0113FoolC1_EveryShotDealsNothingWithoutAnArrow()
    {
        foreach (var id in new[] { QuickShot.CardId, HeavyShot.CardId, HobblingShot.CardId, BlossomShot.CardId, RainShot.CardId, RapidShot.CardId, RepeatShot.CardId, SkyShot.CardId, DivineShot.CardId, TrickShot.CardId, TheShot.CardId })
        {
            var cs = NewCombat();
            var m = AddMonster(cs, 200);
            var slot = ArrowCmd.GainArrowSlot(cs.Player);
            slot.Status = ArrowStatus.Away;
            PowerCmd.Apply<AimPower>(cs, cs.Player, 3m, cs.Player, null);
            var probe = Probe(cs);
            var card = AddToHand(cs, id);
            if (id == TheShot.CardId)
            {
                TheShot.BuffFromFlorescence(card, 2m);
            }
            CardCmd.AutoPlay(cs, card, m);
            Assert.Equal(200, m.CurrentHp, id + ": no available arrow, no damage");
            Assert.Null(m.GetPower<ImpaledPower>(), id);
            Assert.Equal(0, m.Powers.Count, id + ": no debuff either");
            Assert.Equal(3, cs.Player.GetPowerAmount<AimPower>(), id + ": Aim is not spent or removed");
            Assert.Null(cs.Player.GetPower<StretchPower>(), id);
            Assert.SequenceEqual(new[] { "shot:null:" + card.InstanceId }, probe.Log.Where(e => e.StartsWith("shot") || e.StartsWith("impaled") || e.StartsWith("dislodged")).ToArray(), id + ": AfterArrowShot fires with no arrow, nothing else");
            Assert.False(probe.Log.Contains("beforeAttack"), id + ": no attack was started");
        }
    }

    public static void Test_V0113FoolC1_EveryShotImpalesWithOneArrow()
    {
        var expected = new (string id, int damage)[]
        {
            (QuickShot.CardId, 10), (HeavyShot.CardId, 20), (HobblingShot.CardId, 13), (BlossomShot.CardId, 11), (RainShot.CardId, 12),
            (RapidShot.CardId, 9), (RepeatShot.CardId, 45), (SkyShot.CardId, 30), (DivineShot.CardId, 40), (TrickShot.CardId, 12)
        };
        foreach (var (id, damage) in expected)
        {
            var cs = NewCombat();
            var m = AddMonster(cs, 200);
            ArrowCmd.GainArrowSlot(cs.Player);
            cs.Player.Energy = 3;
            AutoPlay(cs, id, m);
            Assert.Equal(200 - damage, m.CurrentHp, id);
            var impaled = m.GetPower<ImpaledPower>();
            Assert.NotNull(impaled, id);
            Assert.Equal(1, impaled!.ArrowCount, id);
            Assert.Equal(ImpaledPower.HitCounterStart, impaled.HitCounter, id + ": the impaling hits land before the impale");
            Assert.Equal(0, cs.Player.AvailableArrowCount, id);
        }
    }

    // ---- QUICK_SHOT ----

    public static void Test_V0113FoolC1_QuickShotHitsOnceAndTakesTheLastSlot()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, QuickShot.CardId);
        CardCmd.Upgrade(cs, card);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(87, m.CurrentHp, "upgraded: 13");
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[0].Status);
        Assert.Equal(ArrowStatus.Away, cs.Player.Arrows[1].Status, "the last available slot is shot");
        Assert.True(cs.Player.DiscardPile.Contains(card));
    }

    // ---- HEAVY_SHOT ----

    public static void Test_V0113FoolC1_HeavyShotDoublesAimAndSpendsTheUnmultipliedAmount()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 5m, cs.Player, null);
        AutoPlay(cs, HeavyShot.CardId, m);
        Assert.Equal(100 - (20 + 2 * 5), m.CurrentHp, "20 + Aim 5 x AimMultiplier 2 (HeavyShot.cs:139-142)");
        Assert.Null(cs.Player.GetPower<AimPower>(), "Aim 5 spent (the remembered amount, not 10)");

        // a QUICK_SHOT with the same Aim gets it once
        var cs2 = NewCombat();
        var m2 = AddMonster(cs2, 100);
        ArrowCmd.GainArrowSlot(cs2.Player);
        PowerCmd.Apply<AimPower>(cs2, cs2.Player, 5m, cs2.Player, null);
        AutoPlay(cs2, QuickShot.CardId, m2);
        Assert.Equal(85, m2.CurrentHp, "10 + 5");
    }

    public static void Test_V0113FoolC1_HeavyShotReadsTheMultiplierFromItsOwnVar()
    {
        var cs = NewCombat();
        var heavy = cs.CreateCard(HeavyShot.CardId, cs.Player);
        var def = (HeavyShot)heavy.Def;
        Assert.Equal(8m, def.ModifyAimAmount(heavy, 4m));
        heavy.Vars["AimMultiplier"].BaseValue = 3m;
        Assert.Equal(12m, def.ModifyAimAmount(heavy, 4m), "`originalAmount * DynamicVars[\"AimMultiplier\"].BaseValue`");
    }

    // ---- HOBBLING_SHOT ----

    public static void Test_V0113FoolC1_HobblingShotAppliesWeakThenVulnerableOnlyWhenItShot()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, HobblingShot.CardId);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(87, m.CurrentHp, "13; the debuffs come after the attack, so Vulnerable does not touch it");
        Assert.Equal(1, m.GetPowerAmount<WeakPower>());
        Assert.Equal(1, m.GetPowerAmount<VulnerablePower>());
        int weakIndex = m.Powers.FindIndex(p => p is WeakPower);
        int vulnIndex = m.Powers.FindIndex(p => p is VulnerablePower);
        Assert.True(weakIndex >= 0 && weakIndex < vulnIndex, "Weak first (HobblingShot.cs:122), then Vulnerable (:110)");
        Assert.Equal(cs.Player.CombatId, m.GetPower<WeakPower>()!.ApplierId, "applier = the owner's creature");
        Assert.True(m.Powers.FindIndex(p => p is ImpaledPower) < weakIndex, "the impale is part of the shot, before the debuffs");

        // upgraded: 14 damage, 2 of each
        var cs2 = NewCombat();
        var m2 = AddMonster(cs2, 100);
        ArrowCmd.GainArrowSlot(cs2.Player);
        var up = AddToHand(cs2, HobblingShot.CardId);
        CardCmd.Upgrade(cs2, up);
        CardCmd.AutoPlay(cs2, up, m2);
        Assert.Equal(86, m2.CurrentHp);
        Assert.Equal(2, m2.GetPowerAmount<WeakPower>());
        Assert.Equal(2, m2.GetPowerAmount<VulnerablePower>());
    }

    public static void Test_V0113FoolC1_HobblingShotDebuffsEvenWhenTheShotKills()
    {
        // ShootArrowAtTarget returns true whenever an arrow was shot; PowerCmd.Apply on a dead creature does nothing.
        var cs = NewCombat();
        var m = AddMonster(cs, 10);
        var other = AddMonster(cs, 50);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, HobblingShot.CardId, m);
        Assert.True(m.IsDead);
        Assert.Equal(0, m.GetPowerAmount<WeakPower>(), "a dead target receives no power");
        Assert.Equal(1, cs.Player.AvailableArrowCount, "the arrow came back from the kill");
        Assert.Equal(50, other.CurrentHp);
    }

    // ---- BLOSSOM_SHOT ----

    public static void Test_V0113FoolC1_BlossomShotGainsStretchFromDamageBeforeBlockAndBeforeTheImpale()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        m.Block = 5;
        ArrowCmd.GainArrowSlot(cs.Player);
        PowerCmd.Apply<StrengthPower>(cs, cs.Player, 2m, cs.Player, null);
        var probe = Probe(cs);
        var card = AddToHand(cs, BlossomShot.CardId);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(0, m.Block);
        Assert.Equal(100 - 8, m.CurrentHp, "13 damage, 5 blocked");
        Assert.Equal(13, cs.Player.GetPowerAmount<StretchPower>(), "TotalDamage = blocked + unblocked (GAPS.md 2)");
        var impaledEntry = probe.Log.Single(e => e.StartsWith("impaled"));
        Assert.Equal("impaled:0:" + card.InstanceId + ":stretch=13", impaledEntry, "the Func path passes the card (R4); Stretch is there before the impale");
        Assert.True(probe.Log.IndexOf("afterAttack") < probe.Log.IndexOf(impaledEntry), "the attack ends before the impale");
    }

    public static void Test_V0113FoolC1_BlossomShotCountsOverkillAndEveryHitAndGivesTheArrowBackOnAKill()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 8);
        AddMonster(cs, 50);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, BlossomShot.CardId, m);
        Assert.True(m.IsDead);
        Assert.Equal(11, cs.Player.GetPowerAmount<StretchPower>(), "8 dealt + 3 overkill");
        Assert.Equal(1, cs.Player.AvailableArrowCount, "the target died: the arrow is dislodged at once");

        var cs2 = NewCombat();
        var m2 = AddMonster(cs2, 100);
        ArrowCmd.GainArrowSlot(cs2.Player);
        new ExtraHitPower().ApplyInternal(cs2.Player, 1m);
        var up = AddToHand(cs2, BlossomShot.CardId);
        CardCmd.Upgrade(cs2, up);
        CardCmd.AutoPlay(cs2, up, m2);
        Assert.Equal(100 - 28, m2.CurrentHp, "upgraded 14, two hits with a +1 ModifyAttackHitCount (an ordinary AttackCommand)");
        Assert.Equal(28, cs2.Player.GetPowerAmount<StretchPower>(), "summed over every hit");
    }

    public static void Test_V0113FoolC1_BlossomShotOnADeadTargetDoesNothing()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 10);
        var other = AddMonster(cs, 50);
        ArrowCmd.GainArrowSlot(cs.Player);
        CreatureCmd.Damage(cs, m, 20m, ValueProp.Unpowered, (CreatureState)null!);
        Assert.True(m.IsDead);
        var probe = Probe(cs);
        AutoPlay(cs, BlossomShot.CardId, m);
        Assert.Equal(0, probe.Log.Count(e => e.StartsWith("shot")), "dead target: no shot attempt, no AfterArrowShot (BlossomShot.cs:26)");
        Assert.Equal(1, cs.Player.AvailableArrowCount);
        Assert.Null(cs.Player.GetPower<StretchPower>());
        Assert.Equal(50, other.CurrentHp);
    }

    // ---- RAIN_SHOT ----

    public static void Test_V0113FoolC1_RainShotHitsOnceRemovesAimAndQuietusAndSplashesUnderCap()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 100);
        var b = AddMonster(cs, 100);
        var c = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        PowerCmd.Apply<StrengthPower>(cs, cs.Player, 1m, cs.Player, null);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 4m, cs.Player, null);
        PowerCmd.Apply<VulnerablePower>(cs, b, 2m, cs.Player, null);
        var quietus = new QuietusDouble();
        quietus.ApplyInternal(cs.Player, 2m);
        new ExtraHitPower().ApplyInternal(cs.Player, 1m);
        var probe = Probe(cs);
        var card = AddToHand(cs, RainShot.CardId);
        CardCmd.AutoPlay(cs, card, a);
        int main = 12 + 1 + 4;
        Assert.Equal(100 - main, a.CurrentHp, "one hit (ModifyAttackHitCount does not apply: not an AttackCommand), Strength and the full Aim");
        Assert.Equal(100 - main, b.CurrentHp, "splash = the first result's damage; Cap only, so B's Vulnerable does not apply");
        Assert.Equal(100 - main, c.CurrentHp);
        Assert.Null(cs.Player.GetPower<AimPower>(), "AIM_POWER removed outright");
        Assert.Null(cs.Player.GetPower(RainShot.QuietusPowerId), "QUIETUS_POWER removed outright");
        Assert.Equal(1, cs.Player.GetPowerAmount<StrengthPower>());
        Assert.Equal(1, a.GetPower<ImpaledPower>()!.ArrowCount);
        Assert.Null(b.GetPower<ImpaledPower>(), "only the target is impaled");
        Assert.SequenceEqual(new[] { "shot:0:" + card.InstanceId, "beforeAttack", "impaled:0:" + card.InstanceId + ":stretch=0", "afterAttack" },
            probe.Log.Where(e => !e.StartsWith("death")).ToArray(),
            "TryShootArrow, then the context's BeforeAttack, the action and impale inside it, AfterAttack on Dispose");
        Assert.Equal(1, probe.Attacks.Count);
        var placeholder = probe.Attacks[0];
        Assert.Equal(ValueProp.Move, placeholder.DamageProps, "the placeholder is Move only (no FromArrow)");
        Assert.Equal(2, placeholder.HitResults.Count, "two AddHit calls: the main hit and the splash");
        Assert.Equal(2, placeholder.HitResults[1].Count, "the splash hit B and C");
    }

    public static void Test_V0113FoolC1_RainShotSplashesBlockedDamageAndOverkill()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 10);
        var b = AddMonster(cs, 100);
        a.Block = 3;
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, RainShot.CardId);
        CardCmd.Upgrade(cs, card);
        CardCmd.AutoPlay(cs, card, a);
        Assert.True(a.IsDead, "15 vs 3 block + 10 hp");
        Assert.Equal(100 - 15, b.CurrentHp, "TotalDamage (3 blocked + 10) + 2 overkill = 15");
        Assert.Equal(1, cs.Player.AvailableArrowCount, "the target died: the arrow came back");
    }

    public static void Test_V0113FoolC1_RainShotSplashCountsAsAPoweredHitOnAnImpaledNeighbour()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 100);
        var b = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, QuickShot.CardId, b);
        Assert.Equal(ImpaledPower.HitCounterStart, b.GetPower<ImpaledPower>()!.HitCounter);
        AutoPlay(cs, RainShot.CardId, a);
        Assert.Equal(90 - 12, b.CurrentHp);
        Assert.Equal(ImpaledPower.HitCounterStart - 1, b.GetPower<ImpaledPower>()!.HitCounter, "the splash is Move (powered) from the applier");
    }

    public static void Test_V0113FoolC1_RainShotAloneHasNoSplashAndADeadTargetSpendsNothing()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        var probe = Probe(cs);
        AutoPlay(cs, RainShot.CardId, a);
        Assert.Equal(88, a.CurrentHp);
        Assert.Equal(1, probe.Attacks.Count);
        Assert.Equal(1, probe.Attacks[0].HitResults.Count, "no other hittable enemy: one AddHit");

        var cs2 = NewCombat();
        var dead = AddMonster(cs2, 5);
        AddMonster(cs2, 50);
        ArrowCmd.GainArrowSlot(cs2.Player);
        CreatureCmd.Damage(cs2, dead, 10m, ValueProp.Unpowered, (CreatureState)null!);
        PowerCmd.Apply<AimPower>(cs2, cs2.Player, 3m, cs2.Player, null);
        var probe2 = Probe(cs2);
        AutoPlay(cs2, RainShot.CardId, dead);
        Assert.Equal(0, probe2.Log.Count(e => e.StartsWith("shot") || e == "beforeAttack"), "dead target: RainShot.cs:110 returns first");
        Assert.Equal(3, cs2.Player.GetPowerAmount<AimPower>());
        Assert.Equal(1, cs2.Player.AvailableArrowCount);
    }

    // ---- RAPID_SHOT ----

    public static void Test_V0113FoolC1_RapidShotHitsHitCountTimesBeforeTheImpale()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 2m, cs.Player, null);
        RelicCmd.Obtain(cs.Run, new Thumbscrew(), cs.Player);
        var card = AddToHand(cs, RapidShot.CardId);
        CardCmd.Upgrade(cs, card);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(100 - 5 * (3 + 2), m.CurrentHp, "4 hits upgraded + 1 THUMBSCREW, Aim on each");
        Assert.Null(cs.Player.GetPower<AimPower>());
        Assert.Equal(ImpaledPower.HitCounterStart, m.GetPower<ImpaledPower>()!.HitCounter, "none of the impaling hits counts");
    }

    // ---- REPEAT_SHOT ----

    public static void Test_V0113FoolC1_RepeatShotHitsXTimesAndDoesNotShootAtXZero()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        cs.Player.Energy = 2;
        var card = AddToHand(cs, RepeatShot.CardId);
        CardCmd.Upgrade(cs, card);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(200 - 2 * 20, m.CurrentHp, "X = 2 hits of 20 (upgraded)");
        Assert.Equal(1, m.GetPower<ImpaledPower>()!.ArrowCount);

        var cs2 = NewCombat();
        var m2 = AddMonster(cs2, 200);
        ArrowCmd.GainArrowSlot(cs2.Player);
        cs2.Player.Energy = 0;
        var probe = Probe(cs2);
        AutoPlay(cs2, RepeatShot.CardId, m2);
        Assert.Equal(200, m2.CurrentHp);
        Assert.Equal(1, cs2.Player.AvailableArrowCount, "X = 0: no arrow is spent (RepeatShot.cs:57-66)");
        Assert.Equal(0, probe.Log.Count(e => e.StartsWith("shot")), "and no AfterArrowShot");
    }

    // ---- SKY_SHOT and DIVINE_SHOT ----

    public static void Test_V0113FoolC1_SkyShotExhaustsAndIsInnate()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, SkyShot.CardId);
        Assert.True(card.HasKeyword(CardKeyword.Innate));
        CardCmd.Upgrade(cs, card);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(60, m.CurrentHp, "upgraded 40");
        Assert.True(cs.Player.ExhaustPile.Contains(card), "Exhaust");
    }

    public static void Test_V0113FoolC1_DivineShotRetainsAndHits()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, DivineShot.CardId);
        Assert.True(card.ShouldRetainThisTurnIn(cs), "Retain");
        Assert.Equal(0, card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All));
        CardCmd.Upgrade(cs, card);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(50, m.CurrentHp, "upgraded 50");
        Assert.True(cs.Player.DiscardPile.Contains(card));
    }

    // ---- TRICK_SHOT ----

    public static void Test_V0113FoolC1_TrickShotReturnsToTheHandWhenItHadAnArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, TrickShot.CardId);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(88, m.CurrentHp);
        Assert.True(cs.Player.Hand.Contains(card), "the result location is read before OnPlay, while the arrow was still available (CardModel.cs:2043)");
        Assert.Equal(0, cs.Player.AvailableArrowCount);
        // second play: no arrow -> no damage, and the result pile is the discard pile
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(88, m.CurrentHp);
        Assert.True(cs.Player.DiscardPile.Contains(card));
    }

    public static void Test_V0113FoolC1_TrickShotResultLocationKeepsExhaust()
    {
        var cs = NewCombat();
        AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, TrickShot.CardId);
        Assert.Equal(PileType.Hand, card.GetResultLocationForCardPlay(cs).PileType);
        card.ExhaustOnNextPlay = true;
        Assert.Equal(PileType.Exhaust, card.GetResultLocationForCardPlay(cs).PileType, "only a Discard result is turned into Hand");
        cs.Player.Arrows[0].Status = ArrowStatus.Away;
        Assert.Equal(PileType.Discard, card.GetResultLocationForCardPlay(cs).PileType);
    }

    // ---- THE_SHOT ----

    public static void Test_V0113FoolC1_TheShotDamageIsExtraTimesCardsExhausted()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, TheShot.CardId);
        Assert.Equal(0m, TheShot.GetCardsExhaustedByFlorescence(card));
        TheShot.BuffFromFlorescence(card, 2m);
        TheShot.BuffFromFlorescence(card, 1m);
        Assert.Equal(3m, TheShot.GetCardsExhaustedByFlorescence(card), "BuffFromFlorescence adds (TheShot.cs:159-162)");
        Assert.Equal(30m, card.Vars.CalculatedDamage.Calculate(cs, card, m));
        CardCmd.Upgrade(cs, card);
        Assert.Equal(39m, card.Vars.CalculatedDamage.Calculate(cs, card, m), "0 + 13 x 3");
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(200 - 39, m.CurrentHp);
        Assert.Equal(1, m.GetPower<ImpaledPower>()!.ArrowCount);
    }

    public static void Test_V0113FoolC1_TheShotWithNoBuffShootsForZero()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 50);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, TheShot.CardId, m);
        Assert.Equal(50, m.CurrentHp, "0 + 10 x 0");
        Assert.Equal(1, m.GetPower<ImpaledPower>()!.ArrowCount, "the arrow is still shot and impales");
    }

    public static void Test_V0113FoolC1_TheShotStateIsClonedAndHashed()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var card = AddToHand(cs, TheShot.CardId);
        TheShot.BuffFromFlorescence(card, 2m);
        ulong h2 = StateHasher.Hash(cs);
        var clone = cs.DeepClone();
        Assert.Equal(h2, StateHasher.Hash(clone));
        var cloneCard = clone.Player.Hand.Cards.Single(c => c.Id == TheShot.CardId);
        Assert.Equal(2m, TheShot.GetCardsExhaustedByFlorescence(cloneCard));
        TheShot.BuffFromFlorescence(cloneCard, 1m);
        Assert.Equal(2m, TheShot.GetCardsExhaustedByFlorescence(card), "the clone's state is its own");
        Assert.NotEqual(h2, StateHasher.Hash(clone), "the field is hashed");
        Assert.Equal(h2, StateHasher.Hash(cs));
        CardCmd.AutoPlay(clone, cloneCard, clone.Monsters[0]);
        Assert.Equal(170, clone.Monsters[0].CurrentHp);
        Assert.Equal(200, m.CurrentHp);
    }

    // ---- FLORESCENCE ----

    public static void Test_V0113FoolC1_FlorescenceExhaustsEveryShootCardOutsideTheExhaustPileAndMakesTheShot()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var inHand = AddToHand(cs, QuickShot.CardId);
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        var inDraw = cs.CreateCard(SkyShot.CardId, cs.Player);
        cs.Player.DrawPile.AddInternal(inDraw);
        var inDiscard = cs.CreateCard(RapidShot.CardId, cs.Player);
        cs.Player.DiscardPile.AddInternal(inDiscard);
        var alreadyExhausted = cs.CreateCard(DivineShot.CardId, cs.Player);
        cs.Player.ExhaustPile.AddInternal(alreadyExhausted);
        var flo = AddToHand(cs, Florescence.CardId);
        CardCmd.AutoPlay(cs, flo, null);

        foreach (var c in new[] { inHand, inDraw, inDiscard, alreadyExhausted })
        {
            Assert.True(cs.Player.ExhaustPile.Contains(c), c.Id + " is exhausted");
        }
        Assert.True(cs.Player.Hand.Contains(strike), "a card without the Shoot tag stays");
        Assert.True(cs.Player.ExhaustPile.Contains(flo), "FLORESCENCE exhausts itself (keyword)");
        var theShot = cs.Player.Hand.Cards.Single(c => c.Id == TheShot.CardId);
        Assert.False(theShot.IsUpgraded);
        Assert.Equal(3m, TheShot.GetCardsExhaustedByFlorescence(theShot), "3 Shoot cards outside the exhaust pile");
        Assert.Equal(30m, theShot.Vars.CalculatedDamage.Calculate(cs, theShot, m));
        CardCmd.AutoPlay(cs, theShot, m);
        Assert.Equal(170, m.CurrentHp);
    }

    public static void Test_V0113FoolC1_UpgradedFlorescenceMakesAnUpgradedTheShotAndCountsZero()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        var flo = AddToHand(cs, Florescence.CardId);
        CardCmd.Upgrade(cs, flo);
        CardCmd.AutoPlay(cs, flo, null);
        var theShot = cs.Player.Hand.Cards.Single(c => c.Id == TheShot.CardId);
        Assert.True(theShot.IsUpgraded, "Florescence.cs:112-114");
        Assert.Equal(13m, theShot.Vars.ExtraDamage.BaseValue);
        Assert.Equal(0m, TheShot.GetCardsExhaustedByFlorescence(theShot), "no Shoot card");
        Assert.Equal(1, cs.Player.Arrows.Count, "THE_SHOT entering the hand in combat gave the slot (Shoot-tag rule)");

        // a second FLORESCENCE now exhausts the first THE_SHOT and counts it
        var flo2 = AddToHand(cs, Florescence.CardId);
        CardCmd.AutoPlay(cs, flo2, null);
        Assert.True(cs.Player.ExhaustPile.Contains(theShot));
        var second = cs.Player.Hand.Cards.Single(c => c.Id == TheShot.CardId);
        Assert.Equal(1m, TheShot.GetCardsExhaustedByFlorescence(second));
        Assert.False(second.IsUpgraded);
    }

    // ---- helpers ----

    private static void AssertRegistered(string id, Type type, int cost, CardType cardType, CardRarity rarity, CardKeyword[] keywords, string[] varKeys)
    {
        var def = CardRegistry.Get(id);
        Assert.Equal(type, def.GetType(), id);
        Assert.Equal(id, def.Id);
        Assert.Equal(cost, def.CanonicalCost, id + " cost");
        Assert.Equal(cardType, def.Type, id + " type");
        Assert.Equal(rarity, def.Rarity, id + " rarity");
        Assert.Equal(TargetType.AnyEnemy, def.TargetType, id + " target");
        Assert.SequenceEqual(new[] { CardTag.Shoot }, def.CanonicalTags.ToArray(), id + " tags");
        Assert.SequenceEqual(keywords, def.CanonicalKeywords.ToArray(), id + " keywords");
        Assert.True(def.GetType().GetCustomAttributes(typeof(VersionExclusiveAttribute), false).Length == 1, id + " is v0.113.0-only");
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(def, cs.Player);
        Assert.SequenceEqual(varKeys, card.Vars.All.Select(v => v.Name).ToArray(), id + " var keys (the game's CanonicalVars order)");
        if (varKeys[0] == "Damage")
        {
            Assert.Equal(ValueProp.Move | ValueProp.FromArrow, card.Vars.Damage.Props, id + " damage props");
        }
    }

    private static void CheckDamage(CombatState cs, string id, decimal baseDamage, decimal upgraded)
    {
        var card = cs.CreateCard(id, cs.Player);
        Assert.Equal(baseDamage, card.Vars.Damage.BaseValue, id + " base damage");
        CardCmd.Upgrade(cs, card);
        Assert.Equal(upgraded, card.Vars.Damage.BaseValue, id + " upgraded damage");
    }

    private static CardInstance AddToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
        return card;
    }

    private static void AutoPlay(CombatState cs, string cardId, CreatureState? target) => CardCmd.AutoPlay(cs, AddToHand(cs, cardId), target);

    private static ProbePower Probe(CombatState cs)
    {
        var probe = new ProbePower();
        probe.ApplyInternal(cs.Player, 1m);
        return probe;
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        player.Energy = 3;
        var cs = new CombatState(player, "V0113_FOOL_C1", 0, new RunRngSet(new Rng(5151UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C1_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_FOOL_C1_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    // Stands in for QUIETUS_POWER (batch C2) by id, so RAIN_SHOT's removal can be tested before C2 lands.
    private sealed class QuietusDouble : PowerModel
    {
        public override string Id => RainShot.QuietusPowerId;

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Counter;
    }

    // Adds one hit to every attack its owner makes (a ModifyAttackHitCount listener without THUMBSCREW's multi-hit condition).
    private sealed class ExtraHitPower : PowerModel
    {
        public override string Id => "V0113_FOOL_C1_EXTRA_HIT_POWER";

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Single;

        public override int ModifyAttackHitCount(CombatState cs, AttackCommand attack, int hitCount)
            => ReferenceEquals(attack.Attacker, Owner) ? hitCount + 1 : hitCount;
    }

    private sealed class ProbePower : PowerModel
    {
        public List<string> Log { get; } = new();

        public List<AttackCommand> Attacks { get; } = new();

        public override string Id => "V0113_FOOL_C1_PROBE_POWER";

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Single;

        public override PowerInstanceType InstanceType => PowerInstanceType.Instanced;

        public override void AfterArrowShot(CombatState cs, PlayerState owner, ArrowSlot? arrow, CardInstance? source)
            => Log.Add("shot:" + (arrow == null ? "null" : arrow.Index.ToString()) + ":" + Ident(source));

        public override void AfterArrowImpaled(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
            => Log.Add("impaled:" + arrow.Index + ":" + Ident(source) + ":stretch=" + Owner.GetPowerAmount<StretchPower>());

        public override void AfterArrowDislodged(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
            => Log.Add("dislodged:" + arrow.Index + ":" + Ident(source));

        public override void AfterDeath(RunState rs, CreatureState creature, CardInstance? source, bool wasRemovalPrevented)
            => Log.Add("death:" + creature.CombatId);

        public override void BeforeAttack(CombatState cs, AttackCommand command) => Log.Add("beforeAttack");

        public override void AfterAttack(CombatState cs, AttackCommand command)
        {
            Log.Add("afterAttack");
            Attacks.Add(command);
        }

        private static string Ident(CardInstance? card) => card == null ? "null" : card.InstanceId.ToString();
    }
}
