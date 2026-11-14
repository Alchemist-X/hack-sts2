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
/// Fool content batch C2 (arrow interaction), v0.113.0: ARROW_STAB, BOW_SMACK, EPIC_RETRIEVAL, NAIL, RECALL, UPROOT, WREST,
/// WHISTLING_ARROWS, LOCKED_IN, BLOT_OUT_THE_SKY, QUIETUS, DISLIKE_YOU and the powers QUIETUS_POWER, DISLIKE_YOU_POWER. Values
/// from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.{Cards,Powers}/&lt;Class&gt;.cs (cited in each def). Scaffolding as
/// in V0113FoolKernelCrossTests: a bare in-progress CombatState with an Ironclad player and idle dummy monsters.
/// </summary>
public static class V0113FoolC2Tests
{
    private static readonly MonsterDouble DummyDef = new();

    // ---------------------------------------------------------------- registration (all twelve cards)

    public static void Test_V0113FoolC2_Registration()
    {
        Reg(ArrowStab.CardId, typeof(ArrowStab), 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy, new CardKeyword[0], new[] { "Damage" });
        Reg(BowSmack.CardId, typeof(BowSmack), 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy, new CardKeyword[0], new[] { "Damage", "Energy" });
        Reg(EpicRetrieval.CardId, typeof(EpicRetrieval), 2, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy, new CardKeyword[0], new[] { "Damage", "Energy" });
        Reg(Nail.CardId, typeof(Nail), 2, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy, new CardKeyword[0], new[] { "Damage", "Power" });
        Reg(Recall.CardId, typeof(Recall), 1, CardType.Skill, CardRarity.Common, TargetType.AnyEnemy, new CardKeyword[0], new string[0]);
        Reg(Uproot.CardId, typeof(Uproot), 1, CardType.Skill, CardRarity.Uncommon, TargetType.AnyEnemy, new CardKeyword[0], new[] { "VulnerablePower" });
        Reg(Wrest.CardId, typeof(Wrest), 0, CardType.Skill, CardRarity.Uncommon, TargetType.AnyEnemy, new CardKeyword[0], new[] { "Cards" });
        Reg(WhistlingArrows.CardId, typeof(WhistlingArrows), 0, CardType.Skill, CardRarity.Uncommon, TargetType.Self, new CardKeyword[0], new[] { "Block" });
        Reg(LockedIn.CardId, typeof(LockedIn), 1, CardType.Skill, CardRarity.Uncommon, TargetType.Self, new CardKeyword[0], new string[0]);
        Reg(BlotOutTheSky.CardId, typeof(BlotOutTheSky), 1, CardType.Skill, CardRarity.Uncommon, TargetType.Self, new[] { CardKeyword.Exhaust }, new string[0]);
        Reg(Quietus.CardId, typeof(Quietus), 1, CardType.Skill, CardRarity.Rare, TargetType.Self, new[] { CardKeyword.Exhaust }, new[] { "QuietusPower" });
        Reg(DislikeYou.CardId, typeof(DislikeYou), 1, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy, new CardKeyword[0], new[] { "Damage", "DislikeYouPower" });
        Assert.True(CardRegistry.Get(WhistlingArrows.CardId).GainsBlock, "WhistlingArrows.cs:157");
        Assert.True(PowerRegistry.Create(QuietusPower.PowerId) is QuietusPower);
        Assert.True(PowerRegistry.Create(DislikeYouPower.PowerId) is DislikeYouPower);
    }

    public static void Test_V0113FoolC2_BaseAndUpgradedValues()
    {
        var cs = NewCombat();
        AddMonster(cs);
        Vals(cs, ArrowStab.CardId, c => c.Vars.Damage.BaseValue, 9m, 12m);
        Vals(cs, BowSmack.CardId, c => c.Vars.Damage.BaseValue, 8m, 11m);
        Vals(cs, BowSmack.CardId, c => c.Vars.Energy.BaseValue, 1m, 1m);
        Vals(cs, EpicRetrieval.CardId, c => c.Vars.Damage.BaseValue, 15m, 20m);
        Vals(cs, EpicRetrieval.CardId, c => c.Vars.Energy.BaseValue, 3m, 4m);
        Vals(cs, Nail.CardId, c => c.Vars.Damage.BaseValue, 20m, 25m);
        Vals(cs, Nail.CardId, c => c.Vars["Power"].BaseValue, 2m, 3m);
        Vals(cs, Uproot.CardId, c => c.Vars.Vulnerable.BaseValue, 3m, 4m);
        Vals(cs, Wrest.CardId, c => c.Vars.Cards.BaseValue, 2m, 3m);
        Vals(cs, WhistlingArrows.CardId, c => c.Vars.Block.BaseValue, 3m, 4m);
        Vals(cs, Quietus.CardId, c => c.Vars["QuietusPower"].BaseValue, 2m, 3m);
        Vals(cs, DislikeYou.CardId, c => c.Vars.Damage.BaseValue, 8m, 9m);
        Vals(cs, DislikeYou.CardId, c => c.Vars["DislikeYouPower"].BaseValue, 50m, 75m);
        // cost upgrades: RECALL, LOCKED_IN, BLOT_OUT_THE_SKY 1 -> 0; the others keep their cost
        Vals(cs, Recall.CardId, c => c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All), 1, 0);
        Vals(cs, LockedIn.CardId, c => c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All), 1, 0);
        Vals(cs, BlotOutTheSky.CardId, c => c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All), 1, 0);
        Vals(cs, Nail.CardId, c => c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All), 2, 2);
        Vals(cs, Quietus.CardId, c => c.EnergyCost.GetWithModifiers(cs, c, CostModifiers.All), 1, 1);
        // plain attacks: none of the C2 attacks is FromArrow
        foreach (var id in new[] { ArrowStab.CardId, BowSmack.CardId, EpicRetrieval.CardId, Nail.CardId, DislikeYou.CardId })
        {
            Assert.Equal(ValueProp.Move, cs.CreateCard(id, cs.Player).Vars.Damage.Props, id + " damage props");
        }
        Assert.Equal(ValueProp.Move, cs.CreateCard(WhistlingArrows.CardId, cs.Player).Vars.Block.Props);
    }

    // ---------------------------------------------------------------- ARROW_STAB

    public static void Test_V0113FoolC2_ArrowStabDamagesThenFetchesAShootCardFromDiscard()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        ArrowCmd.GainArrowSlot(cs.Player);
        var strike = AddTo(cs, cs.Player.DiscardPile, StrikeIronclad.CardId);
        var foolish = AddTo(cs, cs.Player.DiscardPile, FoolishShot.CardId);
        var melodic = AddTo(cs, cs.Player.DiscardPile, MelodicShot.CardId);
        var answerer = new PickAnswerer(melodic.InstanceId);
        cs.Choice.Answerer = answerer;
        AutoPlay(cs, ArrowStab.CardId, m);
        Assert.Equal(100 - 9, m.CurrentHp, "9 damage (ArrowStab.cs:162)");
        Assert.Equal(1, answerer.Prompts.Count);
        Assert.SequenceEqual(new[] { foolish.InstanceId, melodic.InstanceId }, answerer.Prompts[0].Options.Select(o => o.InstanceId), "Shoot cards of the discard pile only (:128)");
        Assert.True(cs.Player.Hand.Contains(melodic), "the pick goes to the hand (:113)");
        Assert.True(cs.Player.DiscardPile.Contains(foolish) && cs.Player.DiscardPile.Contains(strike));
        Assert.Equal(1, cs.Player.AvailableArrowCount, "ARROW_STAB does not shoot");
    }

    public static void Test_V0113FoolC2_ArrowStabNeedsAnAvailableArrowAndRoomInHand()
    {
        // no slot at all: no selection
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var shoot = AddTo(cs, cs.Player.DiscardPile, FoolishShot.CardId);
        var answerer = new PickAnswerer();
        cs.Choice.Answerer = answerer;
        AutoPlay(cs, ArrowStab.CardId, m);
        Assert.Equal(91, m.CurrentHp, "the damage lands either way");
        Assert.Equal(0, answerer.Prompts.Count);
        Assert.True(cs.Player.DiscardPile.Contains(shoot), "no arrow: nothing fetched");

        // the only arrow is away (in an enemy): no selection
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(0, cs.Player.AvailableArrowCount);
        AutoPlay(cs, ArrowStab.CardId, m);
        Assert.Equal(0, answerer.Prompts.Count);
        Assert.False(cs.Player.Hand.Cards.Any(c => c.HasTag(CardTag.Shoot)));

        // arrow available but the hand is full (10 cards after the play left it): no selection (:126)
        var cs2 = NewCombat();
        var m2 = AddMonster(cs2, 100);
        ArrowCmd.GainArrowSlot(cs2.Player);
        var shoot2 = AddTo(cs2, cs2.Player.DiscardPile, FoolishShot.CardId);
        var stab = AddTo(cs2, cs2.Player.Hand, ArrowStab.CardId);
        for (int i = 0; i < CardPile.MaxCardsInHand; i++)
        {
            AddTo(cs2, cs2.Player.Hand, StrikeIronclad.CardId);
        }
        var answerer2 = new PickAnswerer();
        cs2.Choice.Answerer = answerer2;
        CardCmd.AutoPlay(cs2, stab, m2);
        Assert.Equal(CardPile.MaxCardsInHand, cs2.Player.Hand.Cards.Count);
        Assert.Equal(0, answerer2.Prompts.Count);
        Assert.True(cs2.Player.DiscardPile.Contains(shoot2));

        // one Shoot card in the discard pile: taken without a prompt (CardSelectCmd: options <= MinSelect)
        var cs3 = NewCombat();
        var m3 = AddMonster(cs3, 100);
        ArrowCmd.GainArrowSlot(cs3.Player);
        AddTo(cs3, cs3.Player.DiscardPile, StrikeIronclad.CardId);
        var only = AddTo(cs3, cs3.Player.DiscardPile, MelodicShot.CardId);
        var answerer3 = new PickAnswerer();
        cs3.Choice.Answerer = answerer3;
        AutoPlay(cs3, ArrowStab.CardId, m3);
        Assert.True(cs3.Player.Hand.Contains(only));
        Assert.Equal(0, answerer3.Prompts.Count);
    }

    // ---------------------------------------------------------------- BOW_SMACK

    public static void Test_V0113FoolC2_BowSmackGainsEnergyOnlyAgainstAnImpaledTarget()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        int e0 = cs.Player.Energy;
        AutoPlay(cs, BowSmack.CardId, m);
        Assert.Equal(192, m.CurrentHp, "8 damage");
        Assert.Equal(e0, cs.Player.Energy, "not impaled: no energy");

        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(177, m.CurrentHp);
        int e1 = cs.Player.Energy;
        AutoPlay(cs, BowSmack.CardId, m);
        Assert.Equal(169, m.CurrentHp);
        Assert.Equal(e1 + 1, cs.Player.Energy, "impaled before the hit: +1 energy (BowSmack.cs:75, :97)");

        // the impale is read BEFORE the hit: the hit that dislodges the last arrow still gives the energy
        m.GetPower<ImpaledPower>()!.HitCounter = 1;
        int e2 = cs.Player.Energy;
        var upgraded = AddTo(cs, cs.Player.Hand, BowSmack.CardId);
        CardCmd.Upgrade(cs, upgraded);
        CardCmd.AutoPlay(cs, upgraded, m);
        Assert.Equal(169 - 11, m.CurrentHp, "upgraded: 11 damage");
        Assert.Null(m.GetPower<ImpaledPower>(), "this hit dislodged the arrow");
        Assert.Equal(1, cs.Player.AvailableArrowCount);
        Assert.Equal(e2 + 1, cs.Player.Energy, "energy 1 also when upgraded");
    }

    // ---------------------------------------------------------------- EPIC_RETRIEVAL

    public static void Test_V0113FoolC2_EpicRetrievalGainsEnergyWhenItsKillDislodgesTheArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 25);
        AddMonster(cs, 50);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(10, m.CurrentHp);
        Assert.Equal(0, cs.Player.AvailableArrowCount);
        int e0 = cs.Player.Energy;
        AutoPlay(cs, EpicRetrieval.CardId, m);
        Assert.True(m.IsDead);
        Assert.Equal(1, cs.Player.AvailableArrowCount, "the death dislodged and retrieved the arrow");
        Assert.Equal(e0 + 3, cs.Player.Energy, "source == this card (EpicRetrieval.cs:207, :63; AfterDeath source, K6)");
    }

    public static void Test_V0113FoolC2_EpicRetrievalGainsEnergyWhenItsHitEmptiesTheCounter()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        m.GetPower<ImpaledPower>()!.HitCounter = 1;
        int e0 = cs.Player.Energy;
        var card = AddTo(cs, cs.Player.Hand, EpicRetrieval.CardId);
        CardCmd.Upgrade(cs, card);
        CardCmd.AutoPlay(cs, card, m);
        Assert.Equal(185 - 20, m.CurrentHp, "upgraded: 20 damage");
        Assert.Equal(1, cs.Player.AvailableArrowCount);
        Assert.Equal(e0 + 4, cs.Player.Energy, "upgraded: 4 energy; the counter path passes the damage's card source");
    }

    public static void Test_V0113FoolC2_EpicRetrievalIgnoresOtherSourcesAndOtherHits()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var held = AddTo(cs, cs.Player.Hand, EpicRetrieval.CardId);
        AddTo(cs, cs.Player.DiscardPile, EpicRetrieval.CardId);
        AutoPlay(cs, FoolishShot.CardId, m);
        m.GetPower<ImpaledPower>()!.HitCounter = 1;
        int e0 = cs.Player.Energy;
        AutoPlay(cs, StrikeIronclad.CardId, m);
        Assert.Equal(1, cs.Player.AvailableArrowCount, "the Strike dislodged the arrow");
        Assert.Equal(e0, cs.Player.Energy, "source is the Strike, not an EPIC_RETRIEVAL");

        // an EPIC_RETRIEVAL hit that does not dislodge gives nothing
        AutoPlay(cs, FoolishShot.CardId, m);
        int e1 = cs.Player.Energy;
        CardCmd.AutoPlay(cs, held, m);
        Assert.Equal(2, m.GetPower<ImpaledPower>()!.HitCounter);
        Assert.Equal(e1, cs.Player.Energy);

        // RECALL dislodges with RECALL as source
        var answerer = new PickAnswerer();
        cs.Choice.Answerer = answerer;
        AutoPlay(cs, Recall.CardId, m);
        Assert.Equal(1, cs.Player.AvailableArrowCount);
        Assert.Equal(e1, cs.Player.Energy);
    }

    // ---------------------------------------------------------------- NAIL

    public static void Test_V0113FoolC2_NailDoesNothingAgainstATargetThatIsNotImpaled()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AutoPlay(cs, Nail.CardId, m);
        Assert.Equal(100, m.CurrentHp, "no damage (Nail.cs:76: the whole effect is inside the impaled check)");
        Assert.Null(m.GetPower<WeakPower>());
        Assert.Null(m.GetPower<VulnerablePower>());
    }

    public static void Test_V0113FoolC2_NailHitsThenAppliesWeakAndVulnerable()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        AutoPlay(cs, Nail.CardId, m);
        Assert.Equal(185 - 20, m.CurrentHp, "20 damage before Vulnerable lands");
        Assert.Equal(2, m.GetPower<WeakPower>()!.Amount);
        Assert.Equal(2, m.GetPower<VulnerablePower>()!.Amount);

        // upgraded, and the impale is read before the hit: the hit that dislodges the arrow still applies the debuffs
        var cs2 = NewCombat();
        var m2 = AddMonster(cs2, 200);
        ArrowCmd.GainArrowSlot(cs2.Player);
        AutoPlay(cs2, FoolishShot.CardId, m2);
        m2.GetPower<ImpaledPower>()!.HitCounter = 1;
        var nail = AddTo(cs2, cs2.Player.Hand, Nail.CardId);
        CardCmd.Upgrade(cs2, nail);
        CardCmd.AutoPlay(cs2, nail, m2);
        Assert.Equal(185 - 25, m2.CurrentHp);
        Assert.Null(m2.GetPower<ImpaledPower>());
        Assert.Equal(3, m2.GetPower<WeakPower>()!.Amount);
        Assert.Equal(3, m2.GetPower<VulnerablePower>()!.Amount);
    }

    // ---------------------------------------------------------------- RECALL, UPROOT, WREST

    public static void Test_V0113FoolC2_RecallDislodgesEveryArrowThenPutsADiscardCardOnTop()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(2, m.GetPower<ImpaledPower>()!.ArrowCount);
        Assert.Equal(0, cs.Player.AvailableArrowCount);
        AddTo(cs, cs.Player.DrawPile, StrikeIronclad.CardId);
        var firstShot = cs.Player.DiscardPile.Cards.First();
        var answerer = new PickAnswerer(firstShot.InstanceId);
        cs.Choice.Answerer = answerer;
        var dislodged = new DislodgeRecorder(cs);
        AutoPlay(cs, Recall.CardId, m);
        Assert.Equal(2, cs.Player.AvailableArrowCount, "both arrows dislodged and retrieved (Recall.cs:101-103)");
        Assert.Null(m.GetPower<ImpaledPower>(), "the emptied power is removed");
        Assert.SequenceEqual(new[] { Recall.CardId, Recall.CardId }, dislodged.Sources, "source = RECALL");
        Assert.Equal(1, answerer.Prompts.Count, "one selection, any discard card (:113)");
        Assert.Equal(2, answerer.Prompts[0].Options.Count, "the two FOOLISH_SHOTs");
        Assert.True(ReferenceEquals(firstShot, cs.Player.DrawPile.Cards[0]), "on top of the draw pile (:128)");
        Assert.Equal(200, m.CurrentHp + 30, "RECALL deals no damage");
    }

    public static void Test_V0113FoolC2_RecallUprootWrestDoNothingWithoutTheirOwnersArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AddTo(cs, cs.Player.DiscardPile, StrikeIronclad.CardId);
        for (int i = 0; i < 4; i++)
        {
            AddTo(cs, cs.Player.DrawPile, StrikeIronclad.CardId);
        }
        var answerer = new PickAnswerer();
        cs.Choice.Answerer = answerer;
        int hand0 = cs.Player.Hand.Cards.Count;
        AutoPlay(cs, Recall.CardId, m);
        AutoPlay(cs, Uproot.CardId, m);
        AutoPlay(cs, Wrest.CardId, m);
        Assert.Equal(0, answerer.Prompts.Count, "RECALL: no selection");
        Assert.Equal(4, cs.Player.DrawPile.Cards.Count, "RECALL moved nothing, WREST drew nothing");
        Assert.Null(m.GetPower<VulnerablePower>(), "UPROOT: no Vulnerable (Uproot.cs:75-79)");
        Assert.Equal(hand0, cs.Player.Hand.Cards.Count);
    }

    public static void Test_V0113FoolC2_UprootDislodgesThenAppliesVulnerable()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        var dislodged = new DislodgeRecorder(cs);
        AutoPlay(cs, Uproot.CardId, m);
        Assert.Equal(1, cs.Player.AvailableArrowCount);
        Assert.Null(m.GetPower<ImpaledPower>());
        Assert.SequenceEqual(new[] { Uproot.CardId }, dislodged.Sources);
        Assert.Equal(3, m.GetPower<VulnerablePower>()!.Amount);
        Assert.Equal(185, m.CurrentHp);

        AutoPlay(cs, FoolishShot.CardId, m);
        var up = AddTo(cs, cs.Player.Hand, Uproot.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(3 + 4, m.GetPower<VulnerablePower>()!.Amount, "upgraded: 4 more");
    }

    public static void Test_V0113FoolC2_WrestDislodgesThenDraws()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        for (int i = 0; i < 6; i++)
        {
            AddTo(cs, cs.Player.DrawPile, StrikeIronclad.CardId);
        }
        AutoPlay(cs, FoolishShot.CardId, m);
        int hand0 = cs.Player.Hand.Cards.Count;
        var dislodged = new DislodgeRecorder(cs);
        AutoPlay(cs, Wrest.CardId, m);
        Assert.Equal(1, cs.Player.AvailableArrowCount);
        Assert.SequenceEqual(new[] { Wrest.CardId }, dislodged.Sources);
        Assert.Equal(hand0 + 2, cs.Player.Hand.Cards.Count, "draw 2 (Wrest.cs:93)");

        AutoPlay(cs, FoolishShot.CardId, m);
        var up = AddTo(cs, cs.Player.Hand, Wrest.CardId);
        CardCmd.Upgrade(cs, up);
        int hand1 = cs.Player.Hand.Cards.Count;
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(hand1 - 1 + 3, cs.Player.Hand.Cards.Count, "upgraded: draw 3");
    }

    // ---------------------------------------------------------------- WHISTLING_ARROWS

    public static void Test_V0113FoolC2_WhistlingArrowsGainsBlock()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlay(cs, WhistlingArrows.CardId, null);
        Assert.Equal(3, cs.Player.Block);
        var up = AddTo(cs, cs.Player.Hand, WhistlingArrows.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(3 + 4, cs.Player.Block);
    }

    public static void Test_V0113FoolC2_WhistlingArrowsReturnsFromDiscardWhenAnArrowIsShot()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var inDiscard = AddTo(cs, cs.Player.DiscardPile, WhistlingArrows.CardId);
        var inDraw = AddTo(cs, cs.Player.DrawPile, WhistlingArrows.CardId);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.True(cs.Player.Hand.Contains(inDiscard), "from the discard pile to the hand (WhistlingArrows.cs:57-59)");
        Assert.True(cs.Player.DrawPile.Contains(inDraw), "only from the discard pile");

        // a shot attempt with no available arrow (AfterArrowShot with arrow == null) does not bring it back
        CardPileCmd.Add(cs, inDiscard, PileType.Discard);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(0, cs.Player.AvailableArrowCount);
        Assert.True(cs.Player.DiscardPile.Contains(inDiscard), "no arrow shot: it stays");
    }

    // ---------------------------------------------------------------- LOCKED_IN

    public static void Test_V0113FoolC2_LockedInFetchesAShootCardFromTheDrawPile()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AddTo(cs, cs.Player.DrawPile, StrikeIronclad.CardId);
        var foolish = AddTo(cs, cs.Player.DrawPile, FoolishShot.CardId);
        AddTo(cs, cs.Player.DrawPile, DefendIronclad.CardId);
        var melodic = AddTo(cs, cs.Player.DrawPile, MelodicShot.CardId);
        var answerer = new PickAnswerer(foolish.InstanceId);
        cs.Choice.Answerer = answerer;
        AutoPlay(cs, LockedIn.CardId, null);
        Assert.Equal(1, answerer.Prompts.Count);
        Assert.Equal(PileType.Draw, answerer.Prompts[0].Pile);
        Assert.SequenceEqual(new[] { foolish.InstanceId, melodic.InstanceId }.OrderBy(i => i), answerer.Prompts[0].Options.Select(o => o.InstanceId).OrderBy(i => i), "Shoot cards only (LockedIn.cs:64)");
        Assert.True(cs.Player.Hand.Contains(foolish), "to the hand (:84)");
        Assert.True(cs.Player.DrawPile.Contains(melodic));
        Assert.Equal(1, cs.Player.Arrows.Count, "the Shoot card entering the hand through CardPileCmd.Add gives a player with no slot one slot (K7, CardPile.cs:266-273)");

        // no Shoot card in the draw pile: nothing happens
        var cs2 = NewCombat();
        AddMonster(cs2);
        AddTo(cs2, cs2.Player.DrawPile, StrikeIronclad.CardId);
        var answerer2 = new PickAnswerer();
        cs2.Choice.Answerer = answerer2;
        int hand0 = cs2.Player.Hand.Cards.Count;
        AutoPlay(cs2, LockedIn.CardId, null);
        Assert.Equal(0, answerer2.Prompts.Count);
        Assert.Equal(hand0, cs2.Player.Hand.Cards.Count);
    }

    // ---------------------------------------------------------------- BLOT_OUT_THE_SKY

    public static void Test_V0113FoolC2_BlotOutTheSkyGeneratesAFreeShootCardOnCombatCardGeneration()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var defs = new[] { StrikeIronclad.CardId, FoolishShot.CardId, MelodicShot.CardId, Headbutt.CardId }.Select(CardRegistry.Get).ToList();
        var stream = cs.Rng.CombatCardGeneration;
        // what the game would draw: GetDistinctForCombat over the Shoot cards only
        var reference = CardFactory.FilterForCombat(defs.Where(d => d.CanonicalTags.Contains(CardTag.Shoot))).Select(d => d.Id).ToList()
            .UnstableShuffle(stream.DeepClone()).Take(1).ToList();
        var card = BlotOutTheSky.GenerateFrom(cs, cs.Player, defs);
        Assert.NotNull(card);
        Assert.SequenceEqual(reference, new[] { card!.Id }, "only Shoot cards are options (BlotOutTheSky.cs:50)");
        Assert.True(card.HasTag(CardTag.Shoot));
        Assert.True(cs.Player.Hand.Contains(card), "added to the hand (:54)");
        Assert.Equal(0, card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All), "free this turn (:53)");

        // no Shoot option: nothing generated; the v0.113.0 shuffle still draws once from the stream for an empty list
        // (Extensions/ListExtensions.cs:23, RngCollectionExtensions.UnstableShuffle)
        Assert.True(cs.IsV0113);
        int counter = stream.Counter;
        int hand0 = cs.Player.Hand.Cards.Count;
        Assert.Null(BlotOutTheSky.GenerateFrom(cs, cs.Player, new[] { CardRegistry.Get(Headbutt.CardId) }));
        Assert.Equal(counter + 1, stream.Counter);
        Assert.Equal(hand0, cs.Player.Hand.Cards.Count);
    }

    public static void Test_V0113FoolC2_BlotOutTheSkyFromANonFoolPoolFindsNoShootCardAndExhausts()
    {
        var cs = NewCombat();
        AddMonster(cs);
        int hand0 = cs.Player.Hand.Cards.Count;
        var blot = AddTo(cs, cs.Player.Hand, BlotOutTheSky.CardId);
        CardCmd.AutoPlay(cs, blot, null);
        Assert.Equal(hand0, cs.Player.Hand.Cards.Count, "the Ironclad pool has no Shoot card");
        Assert.True(cs.Player.ExhaustPile.Contains(blot), "Exhaust (:86)");
    }

    // ---------------------------------------------------------------- QUIETUS / QUIETUS_POWER

    public static void Test_V0113FoolC2_QuietusMultipliesTheNextArrowAttackAndDestroysItsArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var quietus = AddTo(cs, cs.Player.Hand, Quietus.CardId);
        CardCmd.AutoPlay(cs, quietus, null);
        Assert.True(cs.Player.ExhaustPile.Contains(quietus), "Exhaust (Quietus.cs:86)");
        var power = cs.Player.GetPower<QuietusPower>();
        Assert.NotNull(power);
        Assert.Equal(2, power!.Amount);

        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(200 - 30, m.CurrentHp, "15 x 2 (QuietusPower.cs:244)");
        Assert.Null(cs.Player.GetPower<QuietusPower>(), "removed after the remembered attack (:64-66)");
        Assert.Equal(ArrowStatus.Destroyed, cs.Player.Arrows[0].Status, "DestroyAfterImpaled (:190): destroyed at impale");
        Assert.Null(m.GetPower<ImpaledPower>(), "the destroyed arrow left the power, which was removed");
        Assert.False(power.HoldsLiveCommand);

        // the destroyed arrow never comes back: the next Shoot card has nothing to shoot
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(170, m.CurrentHp);
    }

    public static void Test_V0113FoolC2_QuietusUpgradedAndUntouchedByNonArrowDamage()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var quietus = AddTo(cs, cs.Player.Hand, Quietus.CardId);
        CardCmd.Upgrade(cs, quietus);
        CardCmd.AutoPlay(cs, quietus, null);
        Assert.Equal(3, cs.Player.GetPower<QuietusPower>()!.Amount);
        AutoPlay(cs, StrikeIronclad.CardId, m);
        Assert.Equal(194, m.CurrentHp, "a plain attack is not FromArrow: x1");
        Assert.NotNull(cs.Player.GetPower<QuietusPower>(), "and it is not remembered");
        AutoPlay(cs, DislikeYou.CardId, m);
        Assert.Equal(186, m.CurrentHp, "DISLIKE_YOU's own hit is not FromArrow either");
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(186 - (int)(15 * 3 * 1.5m), m.CurrentHp, "x3, then DISLIKE_YOU_POWER x1.5");
        Assert.Null(cs.Player.GetPower<QuietusPower>());
    }

    public static void Test_V0113FoolC2_QuietusMarksOnlyRealShotsFromACard()
    {
        var cs = NewCombat();
        AddMonster(cs);
        ArrowCmd.GainArrowSlot(cs.Player);
        ArrowCmd.GainArrowSlot(cs.Player);
        PowerCmd.Apply<QuietusPower>(cs, cs.Player, 2m, cs.Player, null);
        var noSource = ArrowCmd.TryShootArrow(cs, cs.Player, null);
        Assert.NotNull(noSource);
        Assert.False(noSource!.DestroyAfterImpaled, "source == null: not marked (QuietusPower.cs:182-184)");
        var source = cs.CreateCard(FoolishShot.CardId, cs.Player);
        var withSource = ArrowCmd.TryShootArrow(cs, cs.Player, source);
        Assert.NotNull(withSource);
        Assert.True(withSource!.DestroyAfterImpaled, "a real arrow from a card: marked (:190)");
        Assert.Null(ArrowCmd.TryShootArrow(cs, cs.Player, source), "no arrow left: the hook gets null and nothing breaks");
        Assert.NotNull(cs.Player.GetPower<QuietusPower>(), "shooting alone does not spend it");
    }

    public static void Test_V0113FoolC2_QuietusIsRemovedAtTheEndOfItsOwnersSideTurn()
    {
        var cs = NewCombat();
        AddMonster(cs);
        PowerCmd.Apply<QuietusPower>(cs, cs.Player, 2m, cs.Player, null);
        Hook.AfterSideTurnEnd(cs, CombatSide.Enemy);
        Assert.NotNull(cs.Player.GetPower<QuietusPower>(), "the enemy side's turn end: the player is not a participant");
        Hook.AfterSideTurnEnd(cs, CombatSide.Player);
        Assert.Null(cs.Player.GetPower<QuietusPower>(), "QuietusPower.cs:133-135");
    }

    public static void Test_V0113FoolC2_QuietusClonesWithoutTheLiveCommandAndHashes()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        PowerCmd.Apply<QuietusPower>(cs, cs.Player, 2m, cs.Player, null);
        AddTo(cs, cs.Player.Hand, FoolishShot.CardId);
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        var clonePower = clone.Player.GetPower<QuietusPower>()!;
        Assert.False(clonePower.HoldsLiveCommand);
        Assert.False(clonePower.HasRememberedCommand);
        CardCmd.AutoPlay(clone, clone.Player.Hand.Cards.First(c => c.Id == FoolishShot.CardId), clone.Monsters[0]);
        Assert.Equal(170, clone.Monsters[0].CurrentHp);
        Assert.Equal(200, m.CurrentHp, "the original did not move");
        Assert.NotNull(cs.Player.GetPower<QuietusPower>());
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[0].Status);
        CardCmd.AutoPlay(cs, cs.Player.Hand.Cards.First(c => c.Id == FoolishShot.CardId), m);
        Assert.Equal(StateHasher.Hash(clone), StateHasher.Hash(cs));

        // the remembered-command state is hashed: two otherwise equal powers differ while one remembers a command
        var a = NewCombat();
        AddMonster(a);
        var b = a.DeepClone();
        PowerCmd.Apply<QuietusPower>(a, a.Player, 2m, a.Player, null);
        PowerCmd.Apply<QuietusPower>(b, b.Player, 2m, b.Player, null);
        Assert.Equal(StateHasher.Hash(a), StateHasher.Hash(b));
        var shot = b.CreateCard(FoolishShot.CardId, b.Player);
        var cmd = DamageCmd.Attack(b, 1m).FromArrow().FromCard(shot, null).Targeting(b.Monsters[0]);
        b.Player.GetPower<QuietusPower>()!.BeforeAttack(b, cmd);
        Assert.True(b.Player.GetPower<QuietusPower>()!.HasRememberedCommand);
        Assert.Equal(shot.InstanceId, b.Player.GetPower<QuietusPower>()!.RememberedSourceInstanceId);
        Assert.True(StateHasher.Hash(a) != StateHasher.Hash(b), "HasRememberedCommand is hashed");
    }

    // ---------------------------------------------------------------- DISLIKE_YOU / DISLIKE_YOU_POWER

    public static void Test_V0113FoolC2_DislikeYouHitsThenBoostsArrowDamageToTheTarget()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        var other = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, DislikeYou.CardId, m);
        Assert.Equal(192, m.CurrentHp, "8 damage; the power comes after the hit and the hit is not FromArrow");
        Assert.Equal(50, m.GetPower<DislikeYouPower>()!.Amount);
        AutoPlay(cs, StrikeIronclad.CardId, m);
        Assert.Equal(186, m.CurrentHp, "plain damage x1");
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(186 - 22, m.CurrentHp, "15 x 1.5 = 22.5, rounded down");
        AutoPlay(cs, FoolishShot.CardId, other);
        Assert.Equal(185, other.CurrentHp, "only damage to the owner of the power");
    }

    public static void Test_V0113FoolC2_DislikeYouUpgradedStacksAndLeavesAtThePlayerTurnEnd()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        ArrowCmd.GainArrowSlot(cs.Player);
        var up = AddTo(cs, cs.Player.Hand, DislikeYou.CardId);
        CardCmd.Upgrade(cs, up);
        CardCmd.AutoPlay(cs, up, m);
        Assert.Equal(291, m.CurrentHp, "upgraded: 9 damage");
        Assert.Equal(75, m.GetPower<DislikeYouPower>()!.Amount);
        AutoPlay(cs, DislikeYou.CardId, m);
        Assert.Equal(125, m.GetPower<DislikeYouPower>()!.Amount, "Counter: stacks");
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(283 - (int)(15 * 2.25m), m.CurrentHp, "x (1 + 125/100)");
        Hook.AfterSideTurnEnd(cs, CombatSide.Enemy);
        Assert.NotNull(m.GetPower<DislikeYouPower>(), "the enemy side's turn end keeps it");
        Hook.AfterSideTurnEnd(cs, CombatSide.Player);
        Assert.Null(m.GetPower<DislikeYouPower>(), "removed at the end of the Player side's turn (DislikeYouPower.cs:54-56)");
    }

    // ---------------------------------------------------------------- non-Fool states are unchanged

    public static void Test_V0113FoolC2_StatesWithoutC2ContentHashAsBefore()
    {
        var cs = NewCombat();
        AddMonster(cs, 100);
        AddTo(cs, cs.Player.Hand, StrikeIronclad.CardId);
        ulong before = StateHasher.Hash(cs);
        // looking up the C2 defs creates nothing in the state
        foreach (var id in new[] { ArrowStab.CardId, EpicRetrieval.CardId, WhistlingArrows.CardId, Quietus.CardId, DislikeYou.CardId })
        {
            Assert.NotNull(CardRegistry.Get(id));
        }
        Assert.Equal(before, StateHasher.Hash(cs));
    }

    // ---- helpers ----

    private static void Reg(string id, Type type, int cost, CardType cardType, CardRarity rarity, TargetType target, CardKeyword[] keywords, string[] varKeys)
    {
        var def = CardRegistry.Get(id);
        Assert.Equal(type, def.GetType(), id);
        Assert.Equal(cost, def.CanonicalCost, id + " cost");
        Assert.Equal(cardType, def.Type, id + " type");
        Assert.Equal(rarity, def.Rarity, id + " rarity");
        Assert.Equal(target, def.TargetType, id + " target");
        Assert.SequenceEqual(keywords, def.CanonicalKeywords.ToArray(), id + " keywords");
        Assert.Equal(0, def.CanonicalTags.Count, id + " has no tag");
        var cs = NewCombat();
        var card = cs.CreateCard(def, cs.Player);
        Assert.SequenceEqual(varKeys, card.Vars.All.Select(v => v.Name).ToArray(), id + " var keys (the game's CanonicalVars order)");
    }

    private static void Vals<T>(CombatState cs, string id, Func<CardInstance, T> read, T baseValue, T upgraded)
    {
        var card = cs.CreateCard(id, cs.Player);
        Assert.Equal(baseValue, read(card), id + " base");
        CardCmd.Upgrade(cs, card);
        Assert.Equal(upgraded, read(card), id + " upgraded");
    }

    private static CardInstance AddTo(CombatState cs, CardPile pile, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        pile.AddInternal(card);
        return card;
    }

    private static void AutoPlay(CombatState cs, string cardId, CreatureState? target) => CardCmd.AutoPlay(cs, AddTo(cs, cs.Player.Hand, cardId), target);

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        player.Energy = 3;
        var cs = new CombatState(player, "V0113_FOOL_C2", 0, new RunRngSet(new Rng(4242UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C2_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    /// <summary>Answers each prompt with the option whose card instance id is next in the list (the first option when none is left).</summary>
    private sealed class PickAnswerer : IChoiceAnswerer
    {
        private readonly Queue<int> _picks;

        public PickAnswerer(params int[] instanceIds)
        {
            _picks = new Queue<int>(instanceIds);
        }

        public List<ChoicePrompt> Prompts { get; } = new();

        public ChoiceAnswer Answer(ChoicePrompt prompt)
        {
            Prompts.Add(prompt);
            int index = 0;
            if (_picks.Count > 0)
            {
                int id = _picks.Dequeue();
                index = prompt.Options.Select((o, i) => (o, i)).First(t => t.o.InstanceId == id).i;
            }
            return new ChoiceAnswer(new[] { index }, false);
        }
    }

    /// <summary>A power-like listener on the player that records AfterArrowDislodged sources.</summary>
    private sealed class DislodgeRecorder
    {
        public DislodgeRecorder(CombatState cs)
        {
            var power = PowerCmd.Apply<RecordingPower>(cs, cs.Player, 1m, cs.Player, null)!;
            Sources = power.Sources;
        }

        public List<string?> Sources { get; }
    }

    private sealed class RecordingPower : PowerModel
    {
        public List<string?> Sources { get; private set; } = new();

        public override string Id => "V0113_FOOL_C2_RECORDER";

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Counter;

        public override void AfterArrowDislodged(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source) => Sources.Add(source?.Id);
    }

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_FOOL_C2_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}
