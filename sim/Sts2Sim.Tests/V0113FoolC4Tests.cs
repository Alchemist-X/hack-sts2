using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// Fool content batch C4 (Wah and Cho cards): WAH_CHO, WAH_CHO_KI, WAH_HAMMER, WAH_KI, WAH_SWEEP, WAH_SYMPHONY, WAH_TOUCH,
/// CHO_BARBS, CHO_CHORUS, CHO_FIRM, CHO_KI, CHO_READY. Values and order from
/// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/&lt;Class&gt;.cs (read through decompiled-d009478a for the
/// OnPlay order). Scaffolding as in V0113FoolMelodyKernelTests: a bare Ironclad CombatState with IsInProgress, dummy
/// monsters, CardCmd.AutoPlay.
/// </summary>
public static class V0113FoolC4Tests
{
    private static readonly DummyMonster DummyMonsterDef = new();

    // ---------------------------------------------------------------------------------------------- registration

    public static void Test_V0113FoolC4_RegistrationFollowsTheDecompile()
    {
        CheckDef(WahCho.CardId, typeof(WahCho), 0, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy, new[] { CardTag.Wah, CardTag.Cho }, true, new[] { "Damage", "Block" });
        CheckDef(WahChoKi.CardId, typeof(WahChoKi), 1, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy, new[] { CardTag.Wah, CardTag.Cho, CardTag.Ki }, true, new[] { "Damage", "Block", "Cards" });
        CheckDef(WahHammer.CardId, typeof(WahHammer), 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy, new[] { CardTag.Wah }, false, new[] { "Damage" });
        CheckDef(WahKi.CardId, typeof(WahKi), 1, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy, new[] { CardTag.Wah, CardTag.Ki }, false, new[] { "Damage", "HitCount", "Cards", "Energy" });
        CheckDef(WahSweep.CardId, typeof(WahSweep), 1, CardType.Attack, CardRarity.Common, TargetType.AllEnemies, new[] { CardTag.Wah }, false, new[] { "Damage" });
        CheckDef(WahSymphony.CardId, typeof(WahSymphony), 2, CardType.Attack, CardRarity.Rare, TargetType.AllEnemies, new[] { CardTag.Wah }, false, new[] { "CalculationBase", "ExtraDamage", "CalculatedDamage" });
        CheckDef(WahTouch.CardId, typeof(WahTouch), 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy, new[] { CardTag.Wah }, false, new[] { "Damage", "VulnerablePower" });
        CheckDef(ChoBarbs.CardId, typeof(ChoBarbs), 1, CardType.Skill, CardRarity.Common, TargetType.Self, new[] { CardTag.Cho }, true, new[] { "Block", "ChoBarbsPower" });
        CheckDef(ChoChorus.CardId, typeof(ChoChorus), 3, CardType.Skill, CardRarity.Rare, TargetType.Self, new[] { CardTag.Cho }, true, new[] { "Block" });
        CheckDef(ChoFirm.CardId, typeof(ChoFirm), 1, CardType.Skill, CardRarity.Common, TargetType.Self, new[] { CardTag.Cho }, true, new[] { "Block" });
        CheckDef(ChoKi.CardId, typeof(ChoKi), 1, CardType.Skill, CardRarity.Uncommon, TargetType.Self, new[] { CardTag.Cho, CardTag.Ki }, true, new[] { "Block" });
        CheckDef(ChoReady.CardId, typeof(ChoReady), 1, CardType.Skill, CardRarity.Common, TargetType.Self, new[] { CardTag.Cho }, true, new[] { "Block", "AimPower" });
    }

    public static void Test_V0113FoolC4_VarValuesAndUpgrades()
    {
        var cs = NewCombat();
        AddMonster(cs);   // a combat with no living enemy is ending, and CardCmd.Upgrade does nothing then
        var c = NewCard(cs, WahCho.CardId);
        Assert.Equal(3m, c.Vars.Damage.BaseValue, "WahCho.cs:183");
        Assert.Equal(3m, c.Vars.Block.BaseValue, "WahCho.cs:184");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(5m, c.Vars.Damage.BaseValue, "WahCho.cs:220 +2");
        Assert.Equal(5m, c.Vars.Block.BaseValue, "WahCho.cs:221 +2");
        Assert.Equal(0, c.EnergyCost.Base, "no cost upgrade");

        c = NewCard(cs, WahChoKi.CardId);
        Assert.Equal(9m, c.Vars.Damage.BaseValue);
        Assert.Equal(9m, c.Vars.Block.BaseValue);
        Assert.Equal(1m, c.Vars.Cards.BaseValue, "WahChoKi.cs:234-236");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(12m, c.Vars.Damage.BaseValue);
        Assert.Equal(12m, c.Vars.Block.BaseValue);
        Assert.Equal(2m, c.Vars.Cards.BaseValue, "WahChoKi.cs:273-275");
        Assert.Equal(1, c.EnergyCost.Base);

        c = NewCard(cs, WahHammer.CardId);
        Assert.Equal(9m, c.Vars.Damage.BaseValue, "WahHammer.cs:131");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(12m, c.Vars.Damage.BaseValue, "WahHammer.cs:176 +3");

        c = NewCard(cs, WahKi.CardId);
        Assert.Equal(2m, c.Vars.Damage.BaseValue);
        Assert.Equal(2, c.Vars.HitCount.IntValue);
        Assert.Equal(1m, c.Vars.Cards.BaseValue);
        Assert.Equal(1m, c.Vars.Energy.BaseValue, "WahKi.cs:199-202");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(4m, c.Vars.Damage.BaseValue, "WahKi.cs:251 +2");
        Assert.Equal(2, c.Vars.HitCount.IntValue, "hits unchanged on upgrade");
        Assert.Equal(1m, c.Vars.Cards.BaseValue);
        Assert.Equal(1m, c.Vars.Energy.BaseValue);

        c = NewCard(cs, WahSweep.CardId);
        Assert.Equal(8m, c.Vars.Damage.BaseValue, "WahSweep.cs:126");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(11m, c.Vars.Damage.BaseValue, "WahSweep.cs:160 +3");

        c = NewCard(cs, WahSymphony.CardId);
        Assert.Equal(6m, c.Vars.CalculationBase.BaseValue, "WahSymphony.cs:138");
        Assert.Equal(4m, c.Vars.ExtraDamage.BaseValue, "WahSymphony.cs:139");
        Assert.Equal(ValueProp.Move, c.Vars.CalculatedDamage.Props);
        CardCmd.Upgrade(cs, c);
        Assert.Equal(6m, c.Vars.CalculationBase.BaseValue);
        Assert.Equal(6m, c.Vars.ExtraDamage.BaseValue, "WahSymphony.cs:167 +2");

        c = NewCard(cs, WahTouch.CardId);
        Assert.Equal(6m, c.Vars.Damage.BaseValue);
        Assert.Equal(1m, c.Vars.Vulnerable.BaseValue, "WahTouch.cs:150-151");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(8m, c.Vars.Damage.BaseValue);
        Assert.Equal(2m, c.Vars.Vulnerable.BaseValue, "WahTouch.cs:188-189");

        c = NewCard(cs, ChoBarbs.CardId);
        Assert.Equal(7m, c.Vars.Block.BaseValue);
        Assert.Equal(3m, c.Vars["ChoBarbsPower"].BaseValue, "ChoBarbs.cs:157-158");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(9m, c.Vars.Block.BaseValue);
        Assert.Equal(4m, c.Vars["ChoBarbsPower"].BaseValue, "ChoBarbs.cs:185-186");

        c = NewCard(cs, ChoChorus.CardId);
        Assert.Equal(12m, c.Vars.Block.BaseValue, "ChoChorus.cs:205");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(15m, c.Vars.Block.BaseValue, "ChoChorus.cs:231 +3");
        Assert.Equal(3, c.EnergyCost.Base);

        c = NewCard(cs, ChoFirm.CardId);
        Assert.Equal(6m, c.Vars.Block.BaseValue, "ChoFirm.cs:181");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(8m, c.Vars.Block.BaseValue, "ChoFirm.cs:204 +2");

        c = NewCard(cs, ChoKi.CardId);
        Assert.Equal(8m, c.Vars.Block.BaseValue, "ChoKi.cs:212");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(11m, c.Vars.Block.BaseValue, "ChoKi.cs:247 +3");

        c = NewCard(cs, ChoReady.CardId);
        Assert.Equal(8m, c.Vars.Block.BaseValue);
        Assert.Equal(3m, c.Vars["AimPower"].BaseValue, "ChoReady.cs:157-158");
        CardCmd.Upgrade(cs, c);
        Assert.Equal(11m, c.Vars.Block.BaseValue);
        Assert.Equal(5m, c.Vars["AimPower"].BaseValue, "ChoReady.cs:185-186");
    }

    // ---------------------------------------------------------------------------------------------- Wah cards

    public static void Test_V0113FoolC4_WahChoBlocksAndHitsForZero()
    {
        var cs = NewCombat();
        var m = AddMonster(cs);
        var card = AddToHand(cs, WahCho.CardId);
        Assert.Equal(0, Cost(cs, card), "cost 0 (WahCho.cs:199)");
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(3, cs.Player.Block, "3 block (WahCho.cs:114)");
        Assert.Equal(37, m.CurrentHp, "one hit of 3 (WahCho.cs:136)");
        Assert.True(MelodyCmd.PlayedWahThisTurn(cs, cs.Player) && MelodyCmd.PlayedChoThisTurn(cs, cs.Player), "both melodies");
        Assert.False(MelodyCmd.PlayedKiThisTurn(cs, cs.Player));

        var up = AddToHand(cs, WahCho.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(8, cs.Player.Block, "+5 block upgraded");
        Assert.Equal(32, m.CurrentHp, "5 damage upgraded");
    }

    public static void Test_V0113FoolC4_WahChoKiBlocksHitsThenDraws()
    {
        var cs = NewCombat();
        var m = AddMonster(cs);
        var d1 = AddToDraw(cs, StrikeIronclad.CardId);
        var d2 = AddToDraw(cs, StrikeIronclad.CardId);
        var d3 = AddToDraw(cs, StrikeIronclad.CardId);
        var card = AddToHand(cs, WahChoKi.CardId);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(9, cs.Player.Block, "WahChoKi.cs:142");
        Assert.Equal(31, m.CurrentHp, "WahChoKi.cs:186");
        Assert.Equal(1, cs.Player.Hand.Cards.Count, "draw 1 (WahChoKi.cs:164)");
        Assert.Equal(2, cs.Player.DrawPile.Cards.Count);
        Assert.Equal(3, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "all three melodies");

        var up = AddToHand(cs, WahChoKi.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(21, cs.Player.Block, "+12 upgraded");
        Assert.Equal(19, m.CurrentHp, "12 upgraded");
        Assert.Equal(3, cs.Player.Hand.Cards.Count, "draw 2 upgraded");
        Assert.Equal(0, cs.Player.DrawPile.Cards.Count);
        _ = d1; _ = d2; _ = d3;
    }

    public static void Test_V0113FoolC4_WahHammerDoublesOnlyItsOwnDamageAgainstAnImpaledTarget()
    {
        var cs = NewCombat();
        var impaledTarget = AddMonster(cs, 100);
        var other = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlayFromHand(cs, FoolishShot.CardId, impaledTarget);
        Assert.NotNull(impaledTarget.GetPower<ImpaledPower>(), "setup: the arrow impales the target");
        int hp = impaledTarget.CurrentHp;

        // a second WAH_HAMMER sits in the hand: its listener must not double the other card's damage again
        AddToHand(cs, WahHammer.CardId);
        var hammer = AddToHand(cs, WahHammer.CardId);
        CardCmd.AutoPlay(cs, hammer, impaledTarget);
        Assert.Equal(hp - 18, impaledTarget.CurrentHp, "9 x 2 against an impaled target (WahHammer.cs:142-157), not x4");
        hammer = AddToHand(cs, WahHammer.CardId);
        CardCmd.AutoPlay(cs, hammer, other);
        Assert.Equal(91, other.CurrentHp, "9 against a target without IMPALED_POWER");

        // another card's damage against the impaled target is not doubled (cardSource != this)
        hp = impaledTarget.CurrentHp;
        AutoPlayFromHand(cs, StrikeIronclad.CardId, impaledTarget);
        Assert.Equal(hp - 6, impaledTarget.CurrentHp, "a Strike is not doubled");

        // upgraded, in a clone (the listener is cloned with the card)
        var fresh = NewCombat();
        var t = AddMonster(fresh, 100);
        ArrowCmd.GainArrowSlot(fresh.Player);
        AutoPlayFromHand(fresh, FoolishShot.CardId, t);
        var up = AddToHand(fresh, WahHammer.CardId);
        CardCmd.Upgrade(fresh, up);
        var clone = fresh.DeepClone();
        var cloneTarget = clone.Monsters[0];
        hp = cloneTarget.CurrentHp;
        CardCmd.AutoPlay(clone, clone.Player.Hand.Cards[0], cloneTarget);
        Assert.Equal(hp - 24, cloneTarget.CurrentHp, "12 x 2 upgraded, in the clone");
        Assert.Equal(85, t.CurrentHp, "the original is untouched");
    }

    public static void Test_V0113FoolC4_WahKiHitsTwiceThenGivesEnergyAndDrawNextTurn()
    {
        var cs = NewCombat();
        var m = AddMonster(cs);
        PowerCmd.Apply<StrengthPower>(cs, cs.Player, 1m, cs.Player, null);
        AutoPlayFromHand(cs, WahKi.CardId, m);
        Assert.Equal(40 - 2 * 3, m.CurrentHp, "2 hits of 2 (+1 Strength each) (WahKi.cs:164)");
        Assert.Equal(1, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "ENERGY_NEXT_TURN 1 (WahKi.cs:153)");
        Assert.Equal(1, cs.Player.GetPowerAmount<DrawCardsNextTurnPower>(), "DRAW_CARDS_NEXT_TURN 1 (WahKi.cs:131)");
        Assert.True(MelodyCmd.PlayedWahThisTurn(cs, cs.Player) && MelodyCmd.PlayedKiThisTurn(cs, cs.Player));
        Assert.False(MelodyCmd.PlayedChoThisTurn(cs, cs.Player));

        var up = AddToHand(cs, WahKi.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(34 - 2 * 5, m.CurrentHp, "2 hits of 4 (+1) upgraded");
        Assert.Equal(2, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "stacks");
        Assert.Equal(2, cs.Player.GetPowerAmount<DrawCardsNextTurnPower>());
    }

    public static void Test_V0113FoolC4_WahSweepHitsAllEnemies()
    {
        var cs = NewCombat();
        var a = AddMonster(cs);
        var b = AddMonster(cs);
        AutoPlayFromHand(cs, WahSweep.CardId, null);
        Assert.Equal(32, a.CurrentHp, "8 to every opponent (WahSweep.cs:84)");
        Assert.Equal(32, b.CurrentHp);
        var up = AddToHand(cs, WahSweep.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(21, a.CurrentHp, "11 upgraded");
        Assert.Equal(21, b.CurrentHp);
    }

    public static void Test_V0113FoolC4_WahSymphonyCountsMelodyCardsInAllFivePilesIncludingItself()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 100);
        var b = AddMonster(cs, 100);
        AddToHand(cs, WahSweep.CardId);                       // Wah, hand
        AddToHand(cs, StrikeIronclad.CardId);                 // not a melody
        AddToDraw(cs, ChoFirm.CardId);                        // Cho, draw pile
        cs.Player.DiscardPile.AddInternal(cs.CreateCard(KiRest.CardId, cs.Player));   // Ki, discard pile
        cs.Player.ExhaustPile.AddInternal(cs.CreateCard(ChoKi.CardId, cs.Player));    // Cho + Ki counts once, exhaust pile
        cs.Player.DiscardPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        var sym = AddToHand(cs, WahSymphony.CardId);
        // in hand: 5 melody cards (itself included)
        Assert.Equal(6m + 4m * 5, sym.Vars.CalculatedDamage.Calculate(cs, sym, a), "preview 6 + 4 x 5");
        CardCmd.AutoPlay(cs, sym, null);
        Assert.Equal(100 - 26, a.CurrentHp, "6 + 4 x 5: the played card counts itself from the play pile (WahSymphony.cs:140)");
        Assert.Equal(100 - 26, b.CurrentHp, "to all enemies (WahSymphony.cs:87)");

        // no other melody card: 6 + 4 x 1; upgraded 6 + 6 x 1
        cs = NewCombat();
        a = AddMonster(cs, 100);
        AddToHand(cs, StrikeIronclad.CardId);
        sym = AddToHand(cs, WahSymphony.CardId);
        CardCmd.Upgrade(cs, sym);
        CardCmd.AutoPlay(cs, sym, null);
        Assert.Equal(100 - 12, a.CurrentHp, "6 + 6 x 1 upgraded");
    }

    public static void Test_V0113FoolC4_WahTouchHitsThenAppliesVulnerable()
    {
        var cs = NewCombat();
        var m = AddMonster(cs);
        AutoPlayFromHand(cs, WahTouch.CardId, m);
        Assert.Equal(34, m.CurrentHp, "6, and the Vulnerable comes after the hit (WahTouch.cs:114 then :103)");
        Assert.Equal(1, m.GetPowerAmount<VulnerablePower>());
        AutoPlayFromHand(cs, WahTouch.CardId, m);
        Assert.Equal(25, m.CurrentHp, "6 x 1.5 = 9 on a Vulnerable target");
        Assert.Equal(2, m.GetPowerAmount<VulnerablePower>());

        cs = NewCombat();
        m = AddMonster(cs);
        var up = AddToHand(cs, WahTouch.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(32, m.CurrentHp, "8 upgraded");
        Assert.Equal(2, m.GetPowerAmount<VulnerablePower>(), "Vulnerable 2 upgraded");
    }

    // ---------------------------------------------------------------------------------------------- Cho cards

    public static void Test_V0113FoolC4_ChoBarbsBlocksAndGivesTemporaryThorns()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, ChoBarbs.CardId, null);
        Assert.Equal(7, cs.Player.Block, "ChoBarbs.cs:112");
        Assert.Equal(3, cs.Player.GetPowerAmount<ChoBarbsPower>(), "ChoBarbs.cs:101");
        Assert.Equal(3, cs.Player.GetPowerAmount<ThornsPower>(), "the temporary-thorns power mirrors into THORNS");
        Assert.True(MelodyCmd.PlayedChoThisTurn(cs, cs.Player));

        var up = AddToHand(cs, ChoBarbs.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(16, cs.Player.Block, "+9 upgraded");
        Assert.Equal(7, cs.Player.GetPowerAmount<ChoBarbsPower>(), "+4 upgraded");
        Assert.Equal(7, cs.Player.GetPowerAmount<ThornsPower>());
    }

    public static void Test_V0113FoolC4_ChoChorusAutoplaysWahAndKiHandCardsInHandOrder()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AddToDraw(cs, WahTouch.CardId);                        // drawn by WAH_CHO_KI during the chorus: not in the snapshot
        var wck = AddToHand(cs, WahChoKi.CardId);              // Wah: autoplayed first
        var strike = AddToHand(cs, StrikeIronclad.CardId);     // no melody tag: stays
        var firm = AddToHand(cs, ChoFirm.CardId);              // Cho only: stays
        var choKi = AddToHand(cs, ChoKi.CardId);               // Ki: autoplayed second
        var sweep = AddToHand(cs, WahSweep.CardId);            // Wah: autoplayed third
        var chorus = AddToHand(cs, ChoChorus.CardId);
        int energy = cs.Player.Energy;
        CardCmd.AutoPlay(cs, chorus, null);

        var started = cs.History.CardPlaysStarted.Select(e => e.CardPlay.CardId).ToArray();
        Assert.SequenceEqual(new[] { ChoChorus.CardId, WahChoKi.CardId, ChoKi.CardId, WahSweep.CardId }, started, "hand order (ChoChorus.cs:135-156)");
        Assert.True(cs.History.CardPlaysStarted.Skip(1).All(e => e.CardPlay.IsAutoPlay), "autoplays");
        Assert.Equal(12 + 9 + 8, cs.Player.Block, "12 (ChoChorus.cs:112) + WAH_CHO_KI 9 + CHO_KI 8");
        Assert.Equal(100 - 9 - 8, m.CurrentHp, "WAH_CHO_KI 9 at the only enemy, WAH_SWEEP 8");
        var hand = cs.Player.Hand.Cards;
        Assert.Equal(3, hand.Count);
        Assert.True(hand.Contains(strike) && hand.Contains(firm), "untagged and Cho-only cards stay");
        Assert.True(hand.Any(c => c.Id == WahTouch.CardId), "the card drawn mid-chorus is not autoplayed");
        Assert.True(cs.Player.DiscardPile.Contains(wck) && cs.Player.DiscardPile.Contains(choKi) && cs.Player.DiscardPile.Contains(sweep));
        Assert.Equal(energy, cs.Player.Energy, "autoplays cost no energy");
        Assert.Equal(3, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "the autoplays count as melodies");
        Assert.Equal(4, MelodyCmd.MelodyCardsPlayedThisTurn(cs, cs.Player));

        // empty selection: only the block; upgraded 15
        cs = NewCombat();
        AddMonster(cs);
        AddToHand(cs, ChoChorus.CardId);   // another CHO_CHORUS (Cho only) is not autoplayed
        var up = AddToHand(cs, ChoChorus.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(15, cs.Player.Block, "15 upgraded");
        Assert.Equal(1, cs.History.CardPlaysStarted.Count, "nothing else played");
    }

    public static void Test_V0113FoolC4_ChoFirmBlocksTwiceWithAnAvailableArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AutoPlayFromHand(cs, ChoFirm.CardId, null);
        Assert.Equal(6, cs.Player.Block, "no arrow slot: once (ChoFirm.cs:129-133)");

        ArrowCmd.GainArrowSlot(cs.Player);
        cs.Player.Block = 0;
        AutoPlayFromHand(cs, ChoFirm.CardId, null);
        Assert.Equal(12, cs.Player.Block, "an available arrow: twice (ChoFirm.cs:114-116)");

        // the only arrow is away in an enemy: once
        AutoPlayFromHand(cs, FoolishShot.CardId, m);
        Assert.Equal(0, cs.Player.AvailableArrowCount, "setup: the arrow is away");
        cs.Player.Block = 0;
        AutoPlayFromHand(cs, ChoFirm.CardId, null);
        Assert.Equal(6, cs.Player.Block, "no available arrow: once");

        cs = NewCombat();
        AddMonster(cs);
        ArrowCmd.GainArrowSlot(cs.Player);
        var up = AddToHand(cs, ChoFirm.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(16, cs.Player.Block, "8 twice upgraded");
        Assert.Equal(1, cs.Player.AvailableArrowCount, "the arrow is only read, not used");
    }

    public static void Test_V0113FoolC4_ChoKiReadsStretchBeforeTheBlockAndAppliesItAgain()
    {
        // no Stretch: 8 block, no Stretch applied (stretchAmount > 0 guard, ChoKi.cs:131)
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, ChoKi.CardId, null);
        Assert.Equal(8, cs.Player.Block);
        Assert.Null(cs.Player.GetPower<StretchPower>(), "no Stretch was applied");
        Assert.True(MelodyCmd.PlayedChoThisTurn(cs, cs.Player) && MelodyCmd.PlayedKiThisTurn(cs, cs.Player));

        // Stretch 3: the block sees +3 (not +6), then +3 Stretch is applied, then the play spends the 3 it started with
        cs = NewCombat();
        AddMonster(cs);
        PowerCmd.Apply<StretchPower>(cs, cs.Player, 3m, cs.Player, null);
        AutoPlayFromHand(cs, ChoKi.CardId, null);
        Assert.Equal(8 + 3, cs.Player.Block, "Stretch read before the block; the bonus is the pre-doubling 3 (ChoKi.cs:155-156)");
        Assert.Equal(3, cs.Player.GetPowerAmount<StretchPower>(), "3 + 3 applied (ChoKi.cs:131) - 3 spent after the play");

        // contrast: another block card spends the Stretch
        AutoPlayFromHand(cs, ChoFirm.CardId, null);
        Assert.Equal(11 + 6 + 3, cs.Player.Block, "CHO_FIRM (no arrow) gets +3");
        Assert.Null(cs.Player.GetPower<StretchPower>(), "and spends it");

        // upgraded with Stretch 2
        cs = NewCombat();
        AddMonster(cs);
        PowerCmd.Apply<StretchPower>(cs, cs.Player, 2m, cs.Player, null);
        var up = AddToHand(cs, ChoKi.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(11 + 2, cs.Player.Block, "11 upgraded + 2");
        Assert.Equal(2, cs.Player.GetPowerAmount<StretchPower>());
    }

    public static void Test_V0113FoolC4_ChoReadyBlocksAndGivesAim()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, ChoReady.CardId, null);
        Assert.Equal(8, cs.Player.Block, "ChoReady.cs:112");
        Assert.Equal(3, cs.Player.GetPowerAmount<AimPower>(), "ChoReady.cs:101");
        var up = AddToHand(cs, ChoReady.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(19, cs.Player.Block, "+11 upgraded");
        Assert.Equal(8, cs.Player.GetPowerAmount<AimPower>(), "+5 upgraded, stacks");

        // the Aim it gives adds to each hit of the next arrow attack
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlayFromHand(cs, FoolishShot.CardId, m);
        Assert.Equal(100 - 15 - 8, m.CurrentHp, "FOOLISH_SHOT 15 + Aim 8");
        Assert.Null(cs.Player.GetPower<AimPower>(), "Aim spent");
    }

    public static void Test_V0113FoolC4_PlaysCloneAndHashConsistently()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        foreach (var id in new[] { WahCho.CardId, WahHammer.CardId, WahKi.CardId, WahTouch.CardId })
        {
            AddToHand(cs, id);
        }
        AddToHand(cs, ChoChorus.CardId);
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone), "clone hash before");
        CardCmd.AutoPlay(cs, cs.Player.Hand.Cards[^1], null);
        CardCmd.AutoPlay(clone, clone.Player.Hand.Cards[^1], null);
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone), "the same chorus in the clone gives the same state");
        Assert.Equal(m.CurrentHp, clone.Monsters[0].CurrentHp);
        Assert.True(m.CurrentHp < 200);
    }

    // ---------------------------------------------------------------------------------------------- helpers

    private static void CheckDef(string id, Type type, int cost, CardType cardType, CardRarity rarity, TargetType target, CardTag[] tags, bool gainsBlock, string[] varKeys)
    {
        var def = CardRegistry.Get(id);
        Assert.True(def.GetType() == type, $"{id} is {type.Name}");
        Assert.Equal(id, DeterministicHash.Slugify(type.Name), $"{id} slug");
        Assert.False(GameVersions.IsIncluded(type, GameVersions.V0111), $"{id} stays out of the 0.111.0 registry");
        Assert.True(GameVersions.IsIncluded(type, "0.113.0"), $"{id} is in 0.113.0");
        Assert.Equal(cost, def.CanonicalCost, $"{id} cost");
        Assert.Equal(cardType, def.Type, $"{id} type");
        Assert.Equal(rarity, def.Rarity, $"{id} rarity");
        Assert.Equal(target, def.TargetType, $"{id} target");
        Assert.SequenceEqual(tags, def.CanonicalTags.ToArray(), $"{id} tags");
        Assert.Equal(0, def.CanonicalKeywords.Count, $"{id} has no keywords");
        Assert.Equal(gainsBlock, def.GainsBlock, $"{id} GainsBlock");
        Assert.True(MelodyCmd.IsMelodyCard(def), $"{id} is a melody card");
        var cs = NewCombat();
        var card = cs.CreateCard(def, cs.Player);
        Assert.SequenceEqual(varKeys, card.Vars.All.Select(v => v.Name).ToArray(), $"{id} var keys in the game's order");
    }

    private static int Cost(CombatState cs, CardInstance card) => card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All);

    private static CardInstance NewCard(CombatState cs, string cardId) => AddToHand(cs, cardId);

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

    private static void AutoPlayFromHand(CombatState cs, string cardId, CreatureState? target)
    {
        var card = AddToHand(cs, cardId);
        CardCmd.AutoPlay(cs, card, target);
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, StartingDecks.IroncladStartingHp, StartingDecks.IroncladStartingHp, StartingDecks.IroncladMaxEnergy);
        player.Energy = 3;
        var cs = new CombatState(player, "V0113_FOOL_C4", 0, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyMonsterDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C4_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class DummyMonster : MonsterDef
    {
        public DummyMonster()
            : base("V0113_FOOL_C4_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}
