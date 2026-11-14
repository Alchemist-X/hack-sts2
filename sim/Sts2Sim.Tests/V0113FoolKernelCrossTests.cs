using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// Fool kernel integration (fool/kernel): the arrow kernel (K1-K8) and the melody kernel (K9-K13) used together, through
/// MELODIC_SHOT (output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/MelodicShot.cs), a Shoot card whose hit count is
/// a CalculatedHitCountVar over MelodyCmd.MelodiesThisTurn, plus the IMPALED_POWER display mapping in PlayerView.
/// </summary>
public static class V0113FoolKernelCrossTests
{
    private static readonly MonsterDouble DummyDef = new();

    public static void Test_V0113FoolKernelCross_MelodicShotRegistration()
    {
        var def = CardRegistry.Get(MelodicShot.CardId);
        Assert.True(def is MelodicShot);
        Assert.Equal(1, def.CanonicalCost);
        Assert.Equal(CardType.Attack, def.Type);
        Assert.Equal(CardRarity.Rare, def.Rarity);
        Assert.Equal(TargetType.AnyEnemy, def.TargetType);
        Assert.SequenceEqual(new[] { CardTag.Shoot }, def.CanonicalTags.ToArray());
        Assert.False(MelodyCmd.IsMelodyCard(def), "a Shoot card, not a melody");
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(def, cs.Player);
        Assert.SequenceEqual(new[] { "Damage", "CalculationBase", "CalculationExtra", "CalculatedHits" }, card.Vars.All.Select(v => v.Name).ToArray(), "the game's var keys (MelodicShot.cs:117-123)");
        Assert.True(card.Vars[MelodicShot.CalculatedHitsKey] is CalculatedHitCountVar);
        Assert.Equal(ValueProp.Move | ValueProp.FromArrow, card.Vars.Damage.Props);
        CardCmd.Upgrade(cs, card);
        Assert.Equal(13m, card.Vars.Damage.BaseValue, "upgrade +1 damage");
        Assert.Equal(0, card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All), "upgrade -1 cost");
    }

    public static void Test_V0113FoolKernelCross_MelodiesSetTheArrowHitCountAndTheImpaleComesAfterAllHits()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        var shot = AddToHand(cs, MelodicShot.CardId);
        Assert.Equal(1m, CardPreview.Hits(cs, shot, m), "no melody yet: 1 hit");
        AutoPlay(cs, WahBlast.CardId, null);   // Wah, 14 to all
        AutoPlay(cs, KiRest.CardId, null);     // Ki
        Assert.Equal(186, m.CurrentHp);
        Assert.Equal(2, MelodyCmd.MelodiesThisTurn(cs, cs.Player));
        Assert.Equal(3m, CardPreview.Hits(cs, shot, m), "1 + 2 melodies");
        CardCmd.AutoPlay(cs, shot, m);
        Assert.Equal(186 - 36, m.CurrentHp, "3 hits of 12");
        var impaled = m.GetPower<ImpaledPower>();
        Assert.NotNull(impaled);
        Assert.Equal(1, impaled!.ArrowCount);
        Assert.Equal(ImpaledPower.HitCounterStart, impaled.HitCounter, "the hits land before the impale, so none counts (ArrowCmd: attack, then Apply)");
        Assert.Equal(ImpaledPower.HitCounterStart, PlayerView.DisplayAmount(impaled), "the game shows HitCounter (ImpaledPower.cs:449)");
        Assert.Equal(ImpaledPower.HitCounterStart, PlayerView.DisplayAmountToPlayer(cs, impaled));
        Assert.Equal(0, cs.Player.AvailableArrowCount);
        Assert.Equal(2, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "the Shoot play adds no melody");

        // a Wah attack after a Ki hits twice; both are powered hits by the applier, so the counter goes 3 -> 1
        AutoPlay(cs, WahBlast.CardId, null);
        Assert.Equal(150 - 28, m.CurrentHp);
        Assert.Equal(1, impaled.HitCounter);
        Assert.Equal(1, PlayerView.DisplayAmount(impaled));
        Assert.Equal(0, cs.Player.AvailableArrowCount, "not dislodged yet");
        // one more powered hit dislodges the arrow and gives it back
        AutoPlay(cs, StrikeIronclad.CardId, m);
        Assert.Equal(1, cs.Player.AvailableArrowCount, "third hit: dislodged and retrieved");
        Assert.Null(m.GetPower<ImpaledPower>(), "the empty power is removed (RemoveIfNoArrows)");
    }

    public static void Test_V0113FoolKernelCross_NoArrowMeansNoHitsWhateverTheMelodies()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 400);
        // An Ironclad with no slot: the first Shoot card that enters a combat pile (here the play pile) gives one slot
        // (CardPile.cs:266-273, K7), so the first MELODIC_SHOT does shoot. Its arrow then stays in the target.
        Assert.Equal(0, cs.Player.Arrows.Count);
        AutoPlay(cs, MelodicShot.CardId, m);
        Assert.Equal(1, cs.Player.Arrows.Count, "the Shoot rule gave exactly one slot");
        Assert.Equal(400 - 12, m.CurrentHp, "1 hit, no melody yet");
        AutoPlay(cs, WahBlast.CardId, null);
        AutoPlay(cs, ChoLimbs.CardId, null);
        AutoPlay(cs, KiRest.CardId, null);
        var impaled = m.GetPower<ImpaledPower>()!;
        Assert.Equal(2, impaled.HitCounter, "the single Wah hit (no Cho / Ki before it) counted");
        int before = m.CurrentHp;
        var shot = AddToHand(cs, MelodicShot.CardId);
        Assert.Equal(4m, CardPreview.Hits(cs, shot, m), "the preview still shows 1 + 3");
        CardCmd.AutoPlay(cs, shot, m);
        Assert.Equal(before, m.CurrentHp, "no available arrow: the attack is not executed");
        Assert.Equal(1, cs.Player.Arrows.Count, "the rule gives a slot only to a player with none");
        Assert.Equal(1, impaled.ArrowCount);
        Assert.Equal(2, impaled.HitCounter, "no hit, no count");
        Assert.True(cs.Player.DiscardPile.Contains(shot));
    }

    public static void Test_V0113FoolKernelCross_AimAndThumbscrewApplyToEveryCalculatedHit()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, KiRest.CardId, null);
        RelicCmd.Obtain(cs.Run, new Thumbscrew(), cs.Player);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 4m, cs.Player, null);
        var shot = AddToHand(cs, MelodicShot.CardId);
        Assert.Equal(3m, CardPreview.Hits(cs, shot, m), "1 + 1 melody, + 1 Thumbscrew");
        CardCmd.AutoPlay(cs, shot, m);
        Assert.Equal(300 - 3 * (12 + 4), m.CurrentHp, "Aim adds to each FromArrow hit");
        Assert.Null(cs.Player.GetPower<AimPower>(), "Aim spent once, after the whole attack");
        Assert.Equal(ImpaledPower.HitCounterStart, m.GetPower<ImpaledPower>()!.HitCounter);
    }

    public static void Test_V0113FoolKernelCross_ClonesAreIndependentAcrossBothKernels()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, WahBlast.CardId, null);
        AddToHand(cs, MelodicShot.CardId);
        var clone = cs.DeepClone();
        ulong before = StateHasher.Hash(cs);
        Assert.Equal(before, StateHasher.Hash(clone));

        var cm = clone.Monsters[0];
        var cloneShot = clone.Player.Hand.Cards.First(c => c.Id == MelodicShot.CardId);
        CardCmd.AutoPlay(clone, cloneShot, cm);
        Assert.Equal(186 - 24, cm.CurrentHp, "clone: 2 hits (1 + Wah)");
        Assert.Equal(0, clone.Player.AvailableArrowCount);
        Assert.NotNull(cm.GetPower<ImpaledPower>());

        Assert.Equal(before, StateHasher.Hash(cs), "the original did not move");
        Assert.Equal(186, m.CurrentHp);
        Assert.Equal(1, cs.Player.AvailableArrowCount);
        Assert.Null(m.GetPower<ImpaledPower>());
        Assert.Equal(1, MelodyCmd.MelodiesThisTurn(cs, cs.Player));

        // the same play on the original reaches the same hash as the clone
        var shot = cs.Player.Hand.Cards.First(c => c.Id == MelodicShot.CardId);
        CardCmd.AutoPlay(cs, shot, m);
        Assert.Equal(StateHasher.Hash(clone), StateHasher.Hash(cs));
    }

    // ---- helpers ----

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
        var cs = new CombatState(player, "V0113_FOOL_CROSS", 0, new RunRngSet(new Rng(4242UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_CROSS_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_FOOL_CROSS_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}
