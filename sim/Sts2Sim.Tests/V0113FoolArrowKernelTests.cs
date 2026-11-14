using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// v0.113.0 Fool arrow kernel (plan items K1-K8): AttackCommand.FromArrow, the player's arrow slots, the AfterArrowShot /
/// AfterArrowImpaled / AfterArrowDislodged hooks, IMPALED_POWER, ArrowCmd, the AfterDeath card source and Kill threading,
/// Escape dislodging, the Shoot-tag slot rule in CardPile, AIM_POWER, and the starter card FOOLISH_SHOT. Sources:
/// decompiled-d009478a Commands/ArrowCmd.cs, Models.Powers/ImpaledPower.cs, Models.Powers/AimPower.cs,
/// Entities.Cards/CardPile.cs, Commands/CreatureCmd.cs, Models.Cards/FoolishShot.cs. Default tests run the v0.113.0 rules.
/// </summary>
public static class V0113FoolArrowKernelTests
{
    private const int PlayerHp = 80;

    // ---- K1: AttackCommand.FromArrow ----

    public static void Test_V0113FoolArrowKernel_FromArrowAddsTheFlagAndDealsTheSameDamage()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 50);
        var b = AddMonster(cs, 50);
        var card = cs.CreateCard(new ShotDouble(), cs.Player);
        var plain = DamageCmd.Attack(cs, 7m).FromCard(card, null).Targeting(a);
        var arrow = DamageCmd.Attack(cs, 7m).FromArrow().FromCard(card, null).Targeting(b);
        Assert.Equal(ValueProp.Move, plain.DamageProps);
        Assert.Equal(ValueProp.Move | ValueProp.FromArrow, arrow.DamageProps, "FromArrow ORs the flag onto Move (AttackCommand.cs:851-855)");
        plain.Execute();
        arrow.Execute();
        Assert.Equal(43, a.CurrentHp);
        Assert.Equal(43, b.CurrentHp, "without an arrow listener the flag changes nothing in the damage path");
        Assert.True(arrow.DamageProps.IsPoweredAttack(), "a FromArrow attack is still a powered attack");
    }

    // ---- K2: arrow state ----

    public static void Test_V0113FoolArrowKernel_SlotsAreAppendedRetrievedAndResetPerCombat()
    {
        var cs = NewCombat();
        var p = cs.Player;
        Assert.Equal(0, p.Arrows.Count, "a non-Fool player has no slots");
        var s0 = ArrowCmd.GainArrowSlot(p);
        var s1 = ArrowCmd.GainArrowSlot(p);
        Assert.Equal(2, p.Arrows.Count);
        Assert.Equal(0, s0.Index);
        Assert.Equal(1, s1.Index);
        Assert.Equal(ArrowStatus.Retrieved, s1.Status, "a new slot is Retrieved (default status)");
        Assert.True(ReferenceEquals(p, s1.Owner));
        Assert.Equal(2, p.AvailableArrowCount);
        s0.Status = ArrowStatus.Away;
        Assert.Equal(1, ArrowCmd.GetAvailableArrowCount(p));
        p.ResetArrows(3);
        Assert.Equal(3, p.Arrows.Count, "combat start builds BaseArrowSlotCount fresh slots");
        Assert.Equal(3, p.AvailableArrowCount);
        p.CombatStateAfterCombatEnd();
        Assert.Equal(0, p.Arrows.Count, "the arrows end with the combat");
        foreach (var id in CharacterRegistry.AllIds)
        {
            // v0.113.0 Models.Characters/Fool.cs:42 BaseArrowSlotCount 1; every other character has none.
            Assert.Equal(id == "FOOL" ? 1 : 0, CharacterRegistry.Get(id).BaseArrowSlotCount, id + ": only the Fool has a base arrow slot");
        }
    }

    public static void Test_V0113FoolArrowKernel_SetUpCombatStartsANonFoolPlayerWithNoSlots()
    {
        var cs = CombatLoop.SetUpCombat(11UL, new[] { StrikeIronclad.CardId, StrikeIronclad.CardId, StrikeIronclad.CardId }, "V0113_FOOL_ARROW_ENCOUNTER", 0, Spawn(50));
        Assert.Equal(0, cs.Player.Arrows.Count);
    }

    public static void Test_V0113FoolArrowKernel_CloneCopiesArrowsAndImpaledByValue()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 60);
        AddMonster(cs, 60);
        GiveSlots(cs, 2);
        Shoot(cs, m, 5m);
        ulong before = StateHasher.Hash(cs);
        var clone = cs.DeepClone();
        Assert.Equal(before, StateHasher.Hash(clone), "a clone hashes like its source");
        var cm = (MonsterState)clone.GetCreatureById(m.CombatId)!;
        var cImpaled = cm.GetPower<ImpaledPower>()!;
        var cArrows = cImpaled.GetArrows(clone);
        Assert.Equal(1, cArrows.Count);
        Assert.True(ReferenceEquals(clone.Player, cArrows[0].Owner), "the clone's power resolves to the clone's own slot");
        Assert.False(ReferenceEquals(cs.Player.Arrows[1], clone.Player.Arrows[1]), "slots are fresh objects per clone");
        ArrowCmd.DislodgeArrow(clone, cm, clone.Player, null);
        Assert.Equal(ArrowStatus.Retrieved, clone.Player.Arrows[1].Status);
        Assert.Null(cm.GetPower<ImpaledPower>(), "the emptied power is removed in the clone");
        Assert.Equal(ArrowStatus.Away, cs.Player.Arrows[1].Status, "the original slot is unchanged");
        Assert.NotNull(m.GetPower<ImpaledPower>(), "the original power is unchanged");
        Assert.Equal(1, m.GetPower<ImpaledPower>()!.ArrowCount);
        Assert.Equal(before, StateHasher.Hash(cs), "mutating the clone does not move the original's hash");
        Assert.False(before == StateHasher.Hash(clone));
    }

    public static void Test_V0113FoolArrowKernel_HashIsUnchangedWithoutArrowsAndMovesWithThem()
    {
        var cs = NewCombat();
        AddMonster(cs, 40);
        byte[] baseBytes = StateHasher.CanonicalBytes(cs);
        ulong baseHash = StateHasher.Hash(cs);
        cs.Player.ResetArrows(0);
        Assert.SequenceEqual(baseBytes, StateHasher.CanonicalBytes(cs), "an empty arrow list writes nothing");
        var slot = cs.Player.GainArrow();
        ulong withSlot = StateHasher.Hash(cs);
        Assert.False(withSlot == baseHash, "a slot is hashed");
        slot.Status = ArrowStatus.Away;
        Assert.False(withSlot == StateHasher.Hash(cs), "the slot status is hashed");
        slot.Status = ArrowStatus.Retrieved;
        slot.DestroyAfterImpaled = true;
        Assert.False(withSlot == StateHasher.Hash(cs), "DestroyAfterImpaled is hashed");
        cs.Player.ResetArrows(0);
        Assert.Equal(baseHash, StateHasher.Hash(cs), "dropping the slots gives the arrow-free hash back");
        Assert.SequenceEqual(baseBytes, StateHasher.CanonicalBytes(cs));
    }

    // ---- K3 + K5: shooting ----

    public static void Test_V0113FoolArrowKernel_ShootTakesTheLastAvailableSlotAndFiresAfterArrowShot()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 60);
        var probe = Probe(cs);
        GiveSlots(cs, 3);
        cs.Player.Arrows[2].Status = ArrowStatus.Away;
        var card = cs.CreateCard(new ShotDouble(), cs.Player);
        var shot = ArrowCmd.TryShootArrow(cs, cs.Player, card);
        Assert.NotNull(shot);
        Assert.Equal(1, shot!.Index, "LastOrDefault(IsAvailable): slot 2 is away, so slot 1 is shot");
        Assert.Equal(ArrowStatus.Away, shot.Status);
        Assert.SequenceEqual(new[] { "shot:1:" + card.InstanceId }, probe.Log);
        Assert.Equal(60, m.CurrentHp, "TryShootArrow alone attacks nothing");
    }

    public static void Test_V0113FoolArrowKernel_NoArrowFiresTheHookWithNullAndSkipsTheAttack()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 60);
        var probe = Probe(cs);
        var card = cs.CreateCard(new ShotDouble(), cs.Player);
        var play = new CardPlay(cs, card, m);
        var attack = DamageCmd.Attack(cs, 15m).FromArrow().FromCard(card, play).Targeting(m);
        Assert.False(ArrowCmd.ShootArrowAtTarget(cs, m, cs.Player, attack), "no arrow: nothing shot");
        Assert.SequenceEqual(new[] { "shot:null:" + card.InstanceId }, probe.Log, "AfterArrowShot fires with a null arrow; BeforeAttack never runs");
        Assert.Equal(60, m.CurrentHp, "no arrow, no damage");
        Assert.Null(m.GetPower<ImpaledPower>());
        Assert.Equal(0, attack.Results.Count, "the command was never executed");
        bool ran = false;
        Assert.False(ArrowCmd.ShootArrowAtTarget(cs, m, cs.Player, card, () => ran = true));
        Assert.False(ran, "the Func variant skips its action too");
        Assert.Equal(2, probe.Log.Count);
    }

    public static void Test_V0113FoolArrowKernel_ShootingADeadTargetDoesNothing()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 60);
        AddMonster(cs, 60);
        var probe = Probe(cs);
        GiveSlots(cs, 1);
        m.CurrentHp = 0;
        var card = cs.CreateCard(new ShotDouble(), cs.Player);
        var attack = DamageCmd.Attack(cs, 15m).FromArrow().FromCard(card, new CardPlay(cs, card, m)).Targeting(m);
        Assert.False(ArrowCmd.ShootArrowAtTarget(cs, m, cs.Player, attack));
        Assert.Equal(0, probe.Log.Count, "a dead target returns before TryShootArrow (ArrowCmd.cs:129-132): no hook");
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[0].Status);
    }

    // ---- K4 + K5: impaling ----

    public static void Test_V0113FoolArrowKernel_ImpaleAppliesImpaledOnceWithHookOrderAndNullSourceOnTheAttackPath()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 60);
        var probe = Probe(cs);
        GiveSlots(cs, 1);
        var card = Shoot(cs, m, 15m);
        Assert.Equal(45, m.CurrentHp);
        Assert.SequenceEqual(new[] { "shot:0:" + card.InstanceId, "beforeAttack", "afterAttack", "impaled:0:null" }, probe.Log,
            "shot, then the attack, then AfterArrowImpaled with source null (ArrowCmd.cs:198)");
        var impaled = m.GetPower<ImpaledPower>();
        Assert.NotNull(impaled);
        Assert.Equal(1, impaled!.Amount, "applied with amount 1");
        Assert.Equal(ImpaledPower.HitCounterStart, impaled.HitCounter);
        Assert.Equal(3, impaled.HitCounter);
        Assert.Equal(cs.Player.CombatId, impaled.ApplierId, "applier = the arrow owner");
        Assert.Equal(PowerType.None, impaled.Type);
        Assert.Equal(PowerInstanceType.InstancedPerApplier, impaled.InstanceType);
        Assert.SequenceEqual(new[] { 0 }, impaled.ArrowIndexes.ToArray());
        Assert.Equal(ArrowStatus.Away, cs.Player.Arrows[0].Status);
        Assert.True(ArrowCmd.CreatureIsImpaledByArrow(m));
        Assert.True(ArrowCmd.CreatureIsImpaledByPlayersArrow(m, cs.Player));
        Assert.False(ArrowCmd.PlayerHasAnyArrows(cs.Player));
    }

    public static void Test_V0113FoolArrowKernel_FuncPathPassesTheCardToAfterArrowImpaled()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 60);
        var probe = Probe(cs);
        GiveSlots(cs, 1);
        var card = cs.CreateCard(new ShotDouble(), cs.Player);
        Assert.True(ArrowCmd.ShootArrowAtTarget(cs, m, cs.Player, card, () =>
        {
            probe.Log.Add("action");
            CreatureCmd.Damage(cs, m, 12m, ValueProp.Move | ValueProp.FromArrow, cs.Player, card, null);
        }));
        Assert.SequenceEqual(new[] { "shot:0:" + card.InstanceId, "action", "impaled:0:" + card.InstanceId }, probe.Log,
            "the action runs before the power is applied; AfterArrowImpaled gets the card (ArrowCmd.cs:242)");
        Assert.Equal(48, m.CurrentHp);
        Assert.Equal(3, m.GetPower<ImpaledPower>()!.HitCounter, "the action's hit came before the power existed");
    }

    public static void Test_V0113FoolArrowKernel_ThreePoweredHitsByTheApplierDislodgeFirstInFirstOut()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        var probe = Probe(cs);
        GiveSlots(cs, 2);
        Shoot(cs, m, 1m); // slot 1 (the last available)
        var second = Shoot(cs, m, 1m); // slot 0; its hit lands on the impaled creature and counts
        var impaled = m.GetPower<ImpaledPower>()!;
        Assert.Equal(1, m.Powers.Count(p => p is ImpaledPower), "one instance per applier");
        Assert.SequenceEqual(new[] { 1, 0 }, impaled.ArrowIndexes.ToArray(), "impale order");
        Assert.Equal(2, impaled.HitCounter, "the second impaling attack is a powered hit by the applier");
        probe.Log.Clear();

        CreatureCmd.Damage(cs, m, 1m, ValueProp.Move | ValueProp.Unpowered, cs.Player, null, null);
        Assert.Equal(2, impaled.HitCounter, "unpowered damage does not count");
        CreatureCmd.Damage(cs, m, 1m, ValueProp.Move, m, null, null);
        Assert.Equal(2, impaled.HitCounter, "another dealer does not count");
        CreatureCmd.Damage(cs, m, 1m, ValueProp.None, cs.Player, null, null);
        Assert.Equal(2, impaled.HitCounter, "non-Move damage does not count");
        CreatureCmd.Damage(cs, m, 1m, ValueProp.Move, cs.Player, null, null);
        Assert.Equal(1, impaled.HitCounter);
        Assert.Equal(0, probe.Log.Count);
        CreatureCmd.Damage(cs, m, 1m, ValueProp.Move, cs.Player, second, null);
        Assert.Equal(3, impaled.HitCounter, "the counter resets to 3");
        Assert.SequenceEqual(new[] { "dislodged:1:" + second.InstanceId }, probe.Log, "the oldest arrow (slot 1) comes back, with the hit's card as source");
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[1].Status);
        Assert.Equal(ArrowStatus.Away, cs.Player.Arrows[0].Status);
        Assert.True(ReferenceEquals(impaled, m.GetPower<ImpaledPower>()), "the power stays while it holds an arrow");
        for (int i = 0; i < 3; i++)
        {
            CreatureCmd.Damage(cs, m, 1m, ValueProp.Move, cs.Player, null, null);
        }
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[0].Status);
        Assert.Null(m.GetPower<ImpaledPower>(), "RemoveIfNoArrows after the last arrow");
        Assert.Equal(2, cs.Player.AvailableArrowCount);
    }

    public static void Test_V0113FoolArrowKernel_KillDuringTheImpalingAttackGivesEveryArrowBack()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 20);
        AddMonster(cs, 50);
        var probe = Probe(cs);
        GiveSlots(cs, 2);
        var first = Shoot(cs, m, 15m); // slot 1 away, m at 5
        probe.Log.Clear();
        var killer = Shoot(cs, m, 15m); // slot 0, kills m
        Assert.True(m.IsDead);
        Assert.SequenceEqual(new[]
        {
            "shot:0:" + killer.InstanceId, "beforeAttack",
            "death:" + m.CombatId + ":" + killer.InstanceId,
            "dislodged:1:" + killer.InstanceId,
            "afterAttack",
            "impaled:0:null",
            "dislodged:0:" + killer.InstanceId
        }, probe.Log.ToArray(),
            "the death dislodges the old arrow with the killing card (AfterDeath source); the new arrow is then impaled and dislodged (ArrowCmd.cs:203-206)");
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[0].Status);
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[1].Status);
        Assert.Equal(2, cs.Player.AvailableArrowCount, "both arrows are back");
        Assert.NotNull(first);
    }

    public static void Test_V0113FoolArrowKernel_KillingTheLastEnemyStillRetrievesTheArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 5);
        GiveSlots(cs, 1);
        Shoot(cs, m, 15m);
        Assert.True(m.IsDead);
        Assert.Equal(ArrowStatus.Retrieved, cs.Player.Arrows[0].Status, "Apply is a no-op while the combat ends; the unattached instance still dislodges");
    }

    public static void Test_V0113FoolArrowKernel_DestroyAfterImpaledDestroysTheArrowWithoutDislodging()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var probe = Probe(cs);
        probe.MarkDestroyAfterImpaled = true;
        GiveSlots(cs, 1);
        Shoot(cs, m, 10m);
        Assert.Equal(ArrowStatus.Destroyed, cs.Player.Arrows[0].Status);
        Assert.Null(m.GetPower<ImpaledPower>(), "ForceRemoveArrow then RemoveIfNoArrows on a living target");
        Assert.False(probe.Log.Any(l => l.StartsWith("dislodged", StringComparison.Ordinal)), "no AfterArrowDislodged");
        Assert.True(probe.Log.Contains("impaled:0:null"), "AfterArrowImpaled still fires before the destroy");
        for (int i = 0; i < 6; i++)
        {
            CreatureCmd.Damage(cs, m, 1m, ValueProp.Move, cs.Player, null, null);
        }
        Assert.Equal(ArrowStatus.Destroyed, cs.Player.Arrows[0].Status, "a destroyed arrow never returns");
        Assert.Equal(0, cs.Player.AvailableArrowCount);
        probe.Log.Clear();
        Assert.Null(ArrowCmd.TryShootArrow(cs, cs.Player, null), "a destroyed slot cannot be shot");
        Assert.SequenceEqual(new[] { "shot:null:null" }, probe.Log);
    }

    public static void Test_V0113FoolArrowKernel_DestroyAfterImpaledOnADyingTargetIsDestroyedToo()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 5);
        AddMonster(cs, 50);
        var probe = Probe(cs);
        probe.MarkDestroyAfterImpaled = true;
        GiveSlots(cs, 1);
        Shoot(cs, m, 10m);
        Assert.True(m.IsDead);
        Assert.Equal(ArrowStatus.Destroyed, cs.Player.Arrows[0].Status);
        Assert.False(probe.Log.Any(l => l.StartsWith("dislodged", StringComparison.Ordinal)));
    }

    public static void Test_V0113FoolArrowKernel_DislodgingAMarkedArrowDestroysItSilently()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var probe = Probe(cs);
        GiveSlots(cs, 1);
        Shoot(cs, m, 1m);
        cs.Player.Arrows[0].DestroyAfterImpaled = true;
        probe.Log.Clear();
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, null);
        Assert.Equal(ArrowStatus.Destroyed, cs.Player.Arrows[0].Status, "ArrowCmd.cs:275-279");
        Assert.Equal(0, probe.Log.Count, "no hook, no retrieval");
        Assert.Null(m.GetPower<ImpaledPower>());
    }

    public static void Test_V0113FoolArrowKernel_DislodgeByTargetThrowsWithoutImpaleAndRetrievalGuardsHold()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        GiveSlots(cs, 1);
        Assert.Throws<InvalidOperationException>(() => ArrowCmd.DislodgeArrow(cs, m, cs.Player, null), "no IMPALED_POWER");
        var loose = new ImpaledPower();
        loose.AddArrow(cs.Player.Arrows[0]);
        Assert.Throws<InvalidOperationException>(() => ArrowCmd.DislodgeArrow(cs, loose, null), "a Retrieved arrow cannot be retrieved again");
        Assert.Throws<InvalidOperationException>(() => loose.RemoveFirstArrow(cs), "no arrows left to remove");
    }

    public static void Test_V0113FoolArrowKernel_DislodgeByTargetAndPlayerRetrievesAndRemovesTheEmptyPower()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        var probe = Probe(cs);
        GiveSlots(cs, 2);
        Shoot(cs, m, 1m);
        Shoot(cs, m, 1m);
        probe.Log.Clear();
        var recall = cs.CreateCard(new ShotDouble(), cs.Player);
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, recall);
        Assert.SequenceEqual(new[] { "dislodged:1:" + recall.InstanceId }, probe.Log);
        Assert.NotNull(m.GetPower<ImpaledPower>(), "one arrow left");
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, recall);
        Assert.Null(m.GetPower<ImpaledPower>(), "RemoveIfNoArrows (ArrowCmd.cs:261)");
        Assert.Equal(2, cs.Player.AvailableArrowCount);
    }

    // ---- K6: AfterDeath source, Kill threading, Escape ----

    public static void Test_V0113FoolArrowKernel_AfterDeathCarriesTheKillingCardAndOldOverridesStillRun()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 5);
        var b = AddMonster(cs, 5);
        AddMonster(cs, 50);
        var probe = Probe(cs);
        var legacy = new LegacyDeathProbePower();
        legacy.ApplyInternal(cs.Player, 1m);
        var card = cs.CreateCard(new ShotDouble(), cs.Player);
        CreatureCmd.Damage(cs, a, 10m, ValueProp.Move, cs.Player, card, null);
        CreatureCmd.Kill(cs, b);
        Assert.True(probe.Log.Contains("death:" + a.CombatId + ":" + card.InstanceId), "damage threads its card into Kill and AfterDeath");
        Assert.True(probe.Log.Contains("death:" + b.CombatId + ":null"), "a plain Kill has no source");
        Assert.SequenceEqual(new[] { a.CombatId, b.CombatId }, legacy.Deaths, "the 3-argument AfterDeath override is still called");
        Assert.True(HookMask.For(typeof(LegacyDeathProbePower)).Overrides(HookId.AfterDeath));
        Assert.True(HookMask.For(typeof(ArrowProbePower)).Overrides(HookId.AfterDeath), "an override of the source overload sets the same bit");
        Assert.True(HookMask.For(typeof(ArrowProbePower)).Overrides(HookId.AfterArrowShot));
        Assert.True(HookMask.For(typeof(ImpaledPower)).Overrides(HookId.AfterDeath));
        Assert.False(HookMask.For(typeof(LegacyDeathProbePower)).Overrides(HookId.AfterArrowShot));
    }

    public static void Test_V0113FoolArrowKernel_ImpaledOwnerDeathKeepsArrowsWhenTheApplierIsDead()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AddMonster(cs, 50);
        GiveSlots(cs, 1);
        Shoot(cs, m, 1m);
        cs.Player.CurrentHp = 0; // a dead applier (ImpaledPower.cs:113 `!Applier.IsDead`)
        var impaled = m.GetPower<ImpaledPower>()!;
        impaled.AfterDeath(cs.Run, m, null, false);
        Assert.Equal(ArrowStatus.Away, cs.Player.Arrows[0].Status, "no dislodge while the applier is dead");
        Assert.True(m.Powers.Contains(impaled), "and the power is not removed by it");
    }

    public static void Test_V0113FoolArrowKernel_EscapeDislodgesAllArrowsFirstWithNullSource()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        AddMonster(cs, 50);
        var probe = Probe(cs);
        GiveSlots(cs, 2);
        Shoot(cs, m, 1m);
        Shoot(cs, m, 1m);
        probe.Log.Clear();
        CreatureCmd.Escape(cs, m);
        Assert.SequenceEqual(new[] { "dislodged:1:null", "dislodged:0:null" }, probe.Log, "DislodgeAllArrows, oldest first, source null (CreatureCmd.cs:696-699)");
        Assert.Equal(2, cs.Player.AvailableArrowCount);
        Assert.False(cs.Monsters.Contains(m));
    }

    // ---- K7: the Shoot-tag slot rule ----

    public static void Test_V0113FoolArrowKernel_AShootCardEnteringACombatPileGivesOneSlotOnce()
    {
        var cs = NewCombat("SILENT");
        AddMonster(cs, 50);
        var p = cs.Player;
        CardPileCmd.Add(cs, cs.CreateCard(StrikeIronclad.CardId, p), PileType.Hand);
        Assert.Equal(0, p.Arrows.Count, "a card without the Shoot tag gives nothing");
        var shot = cs.CreateCard(new FoolishShot(), p);
        CardPileCmd.Add(cs, shot, PileType.Hand);
        Assert.Equal(1, p.Arrows.Count, "a Shoot card gives a character without base slots one slot (CardPile.cs:269-272)");
        Assert.Equal(ArrowStatus.Retrieved, p.Arrows[0].Status);
        CardPileCmd.Add(cs, cs.CreateCard(new FoolishShot(), p), PileType.Discard);
        CardPileCmd.Add(cs, shot, PileType.Discard);
        Assert.Equal(1, p.Arrows.Count, "only while the player has no slot yet");
        p.Arrows[0].Status = ArrowStatus.Destroyed;
        CardPileCmd.Add(cs, shot, PileType.Hand);
        Assert.Equal(1, p.Arrows.Count, "a destroyed slot still counts as a slot (Arrows.Count, not available arrows)");
    }

    public static void Test_V0113FoolArrowKernel_ShootRuleCoversThePlayPileAndNeedsTheCombatInProgress()
    {
        var cs = NewCombat("SILENT");
        AddMonster(cs, 50);
        var p = cs.Player;
        cs.IsInProgress = false;
        var shot = cs.CreateCard(new FoolishShot(), p);
        CardPileCmd.Add(cs, shot, PileType.Hand);
        Assert.Equal(0, p.Arrows.Count, "not in progress (combat setup): no slot");
        cs.IsInProgress = true;
        CardPileCmd.AddDuringManualCardPlay(cs, shot);
        Assert.Equal(1, p.Arrows.Count, "the manual-play move into the play pile runs the rule");
    }

    public static void Test_V0113FoolArrowKernel_DeckShootCardGivesTheSlotWhenDrawnNotAtSetup()
    {
        var deck = new[] { FoolishShot.CardId, StrikeIronclad.CardId, StrikeIronclad.CardId, StrikeIronclad.CardId, StrikeIronclad.CardId };
        var cs = CombatLoop.SetUpCombat(21UL, deck, "V0113_FOOL_ARROW_ENCOUNTER", 0, Spawn(50));
        Assert.Equal(0, cs.Player.Arrows.Count, "the draw pile is populated before the combat is in progress (CombatManager.cs:471-491, :623)");
        CombatLoop.StartCombat(cs);
        Assert.Equal(5, cs.Player.Hand.Count);
        Assert.Equal(1, cs.Player.Arrows.Count, "drawing the Shoot card into the hand gives the slot");
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113FoolArrowKernel_V0111HasNoShootSlotRule()
    {
        var cs = NewCombat("SILENT");
        AddMonster(cs, 50);
        CardPileCmd.Add(cs, cs.CreateCard(new FoolishShot(), cs.Player), PileType.Hand);
        Assert.Equal(0, cs.Player.Arrows.Count);
    }

    // ---- K8: AIM_POWER ----

    public static void Test_V0113FoolArrowKernel_AimAddsToTheArrowAttackAndIsSpent()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        GiveSlots(cs, 1);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 5m, cs.Player, null);
        Shoot(cs, m, 15m);
        Assert.Equal(80, m.CurrentHp, "15 + 5 Aim");
        Assert.Null(cs.Player.GetPower<AimPower>(), "the Aim held when the attack started is spent");
    }

    public static void Test_V0113FoolArrowKernel_AimIgnoresNonArrowAndUnpoweredDamageAndIsNotSpentByThem()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 5m, cs.Player, null);
        var strike = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        DamageCmd.Attack(cs, 6m).FromCard(strike, new CardPlay(cs, strike, m)).Targeting(m).Execute();
        Assert.Equal(94, m.CurrentHp, "no Aim on a non-arrow attack");
        DamageCmd.Attack(cs, 6m).FromArrow().Unpowered().FromCard(strike, null).Targeting(m).Execute();
        Assert.Equal(88, m.CurrentHp, "no Aim on unpowered arrow damage");
        CreatureCmd.Damage(cs, m, 4m, ValueProp.Move | ValueProp.FromArrow, m, null, null);
        Assert.Equal(84, m.CurrentHp, "no Aim on another dealer's arrow damage");
        Assert.Equal(5, cs.Player.GetPowerAmount<AimPower>(), "none of those attacks spent Aim");
        Assert.False(cs.Player.GetPower<AimPower>()!.HasRememberedCommand);
    }

    public static void Test_V0113FoolArrowKernel_AimIsMultipliedForAnIModifyAimAmountCard()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        GiveSlots(cs, 1);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 5m, cs.Player, null);
        Shoot(cs, m, 20m, new HeavyShotDouble());
        Assert.Equal(70, m.CurrentHp, "20 + 5 x AimMultiplier 2 (HeavyShot.cs:52-55)");
        Assert.Null(cs.Player.GetPower<AimPower>(), "the spend is the unmultiplied amount (5)");
    }

    public static void Test_V0113FoolArrowKernel_AimGainedDuringTheAttackIsKeptAndTheStaleCommandBlocksOtherCards()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        GiveSlots(cs, 2);
        PowerCmd.Apply<AimPower>(cs, cs.Player, 5m, cs.Player, null);
        var gainer = new AimOnHitProbePower();
        gainer.ApplyInternal(cs.Player, 1m);
        Shoot(cs, m, 10m);
        Assert.Equal(185, m.CurrentHp, "10 + 5");
        var aim = cs.Player.GetPower<AimPower>();
        Assert.NotNull(aim);
        Assert.Equal(3, aim!.Amount, "5 + 3 gained during the hit - 5 spent");
        Assert.True(aim.HasRememberedCommand, "the game never clears commandToModify (AimPower.cs:61)");
        gainer.Armed = false;
        Shoot(cs, m, 10m);
        Assert.Equal(175, m.CurrentHp, "another card's arrow attack gets no Aim while the stale command is remembered (AimPower.cs:81-84)");
        Assert.Equal(3, cs.Player.GetPowerAmount<AimPower>(), "and spends none");
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        Assert.True(clone.Player.GetPower<AimPower>()!.HasRememberedCommand, "the remembered state survives cloning");
    }

    // ---- FOOLISH_SHOT ----

    public static void Test_V0113FoolArrowKernel_FoolishShotRegistration()
    {
        var def = CardRegistry.Get(FoolishShot.CardId);
        Assert.True(def is FoolishShot);
        Assert.Equal(1, def.CanonicalCost);
        Assert.Equal(CardType.Attack, def.Type);
        Assert.Equal(CardRarity.Basic, def.Rarity);
        Assert.Equal(TargetType.AnyEnemy, def.TargetType);
        Assert.SequenceEqual(new[] { CardTag.Shoot }, def.CanonicalTags.ToArray());
        Assert.Equal(0, def.CanonicalKeywords.Count);
        var cs = NewCombat();
        AddMonster(cs, 40);
        var card = cs.CreateCard(def, cs.Player);
        Assert.Equal(15m, card.Vars.Damage.BaseValue);
        Assert.Equal(ValueProp.Move | ValueProp.FromArrow, card.Vars.Damage.Props);
        Assert.SequenceEqual(new[] { "Damage" }, card.Vars.All.Select(v => v.Name).ToArray(), "the game's var key");
        CardCmd.Upgrade(cs, card);
        Assert.Equal(20m, card.Vars.Damage.BaseValue, "upgrade +5");
    }

    public static void Test_V0113FoolArrowKernel_FoolishShotImpalesAndWithoutAnArrowDealsNothing()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 100);
        GiveSlots(cs, 1);
        var first = cs.CreateCard(FoolishShot.CardId, cs.Player);
        cs.Player.Hand.AddInternal(first);
        CardCmd.AutoPlay(cs, first, m);
        Assert.Equal(85, m.CurrentHp);
        Assert.Equal(1, m.GetPower<ImpaledPower>()!.ArrowCount);
        Assert.True(cs.Player.DiscardPile.Contains(first));
        var second = cs.CreateCard(FoolishShot.CardId, cs.Player);
        cs.Player.Hand.AddInternal(second);
        CardCmd.AutoPlay(cs, second, m);
        Assert.Equal(85, m.CurrentHp, "no available arrow: the card is played but deals no damage");
        Assert.True(cs.Player.DiscardPile.Contains(second), "it still resolves to the discard pile");
        Assert.Equal(3, m.GetPower<ImpaledPower>()!.HitCounter, "no hit, no count");
    }

    // ---- helpers ----

    private static CombatState NewCombat(string characterId = "IRONCLAD")
    {
        var player = new PlayerState(0, characterId, PlayerHp, PlayerHp, 3);
        var cs = new CombatState(player, "V0113_FOOL_ARROW_TEST", 0, new RunRngSet(new Rng(9191UL)));
        cs.IsInProgress = true;
        cs.NextCreatureId = 1;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), new MonsterDouble("V0113_FOOL_ARROW_MONSTER", hp), hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_ARROW_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private static Action<CombatState> Spawn(int hp) => cs =>
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), new MonsterDouble("V0113_FOOL_ARROW_MONSTER", hp), hp, hp, null, null);
        cs.Monsters.Add(monster);
    };

    private static void GiveSlots(CombatState cs, int count)
    {
        for (int i = 0; i < count; i++)
        {
            ArrowCmd.GainArrowSlot(cs.Player);
        }
    }

    private static ArrowProbePower Probe(CombatState cs)
    {
        var probe = new ArrowProbePower();
        probe.ApplyInternal(cs.Player, 1m);
        return probe;
    }

    // An arrow attack from a fresh card through the AttackCommand path (the FOOLISH_SHOT shape).
    private static CardInstance Shoot(CombatState cs, CreatureState target, decimal damage, CardDef? def = null)
    {
        var card = cs.CreateCard(def ?? new ShotDouble(), cs.Player);
        var play = new CardPlay(cs, card, target);
        var attack = DamageCmd.Attack(cs, damage).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, cs.Player, attack);
        return card;
    }

    private static string Id(CardInstance? card) => card == null ? "null" : card.InstanceId.ToString();

    private sealed class MonsterDouble : MonsterDef
    {
        private readonly int _hp;

        public MonsterDouble(string id, int hp)
            : base(id)
        {
            _hp = hp;
        }

        public override int MinInitialHp(CombatState cs) => _hp;

        public override int MaxInitialHp(CombatState cs) => _hp;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self)
        {
            var move = new MoveStateDef("V0113_FOOL_ARROW_NOTHING", static (_, _, _) => { });
            move.FollowUpState = move;
            return new MonsterMoveStateMachineDef(new AiStateDef[] { move }, move);
        }
    }

    private class ShotDouble : CardDef
    {
        public ShotDouble()
            : base("V0113_FOOL_ARROW_SHOT", 0, CardType.Attack, CardRarity.Basic, TargetType.AnyEnemy)
        {
        }

        protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[] { new DamageVar(1m, ValueProp.Move | ValueProp.FromArrow) };

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    private sealed class HeavyShotDouble : ShotDouble, IModifyAimAmount
    {
        public decimal ModifyAimAmount(CardInstance card, decimal originalAmount) => originalAmount * 2m;
    }

    private sealed class ArrowProbePower : PowerModel
    {
        public List<string> Log { get; } = new();

        public bool MarkDestroyAfterImpaled { get; set; }

        public override string Id => "V0113_FOOL_ARROW_PROBE_POWER";

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Single;

        public override PowerInstanceType InstanceType => PowerInstanceType.Instanced;

        public override void AfterArrowShot(CombatState cs, PlayerState owner, ArrowSlot? arrow, CardInstance? source)
        {
            Log.Add("shot:" + (arrow == null ? "null" : arrow.Index.ToString()) + ":" + Id(source));
            if (arrow != null && MarkDestroyAfterImpaled)
            {
                arrow.DestroyAfterImpaled = true; // the QUIETUS_POWER shape (QuietusPower AfterArrowShot)
            }
        }

        public override void AfterArrowImpaled(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
            => Log.Add("impaled:" + arrow.Index + ":" + Id(source));

        public override void AfterArrowDislodged(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
            => Log.Add("dislodged:" + arrow.Index + ":" + Id(source));

        public override void AfterDeath(RunState rs, CreatureState creature, CardInstance? source, bool wasRemovalPrevented)
            => Log.Add("death:" + creature.CombatId + ":" + Id(source));

        public override void BeforeAttack(CombatState cs, AttackCommand command) => Log.Add("beforeAttack");

        public override void AfterAttack(CombatState cs, AttackCommand command) => Log.Add("afterAttack");
    }

    private sealed class LegacyDeathProbePower : PowerModel
    {
        public List<int> Deaths { get; } = new();

        public override string Id => "V0113_FOOL_LEGACY_DEATH_PROBE_POWER";

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Single;

        public override PowerInstanceType InstanceType => PowerInstanceType.Instanced;

        public override void AfterDeath(RunState rs, CreatureState creature, bool wasRemovalPrevented) => Deaths.Add(creature.CombatId);
    }

    // Gains 3 Aim the first time its owner deals damage (Aim gained during an arrow attack).
    private sealed class AimOnHitProbePower : PowerModel
    {
        public bool Armed { get; set; } = true;

        public override string Id => "V0113_FOOL_AIM_ON_HIT_PROBE_POWER";

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Single;

        public override PowerInstanceType InstanceType => PowerInstanceType.Instanced;

        public override void AfterDamageGiven(CombatState cs, CreatureState? dealer, DamageResult result, ValueProp props, CreatureState target, CardInstance? cardSource)
        {
            if (Armed && ReferenceEquals(dealer, Owner))
            {
                Armed = false;
                PowerCmd.Apply<AimPower>(cs, Owner, 3m, Owner, null);
            }
        }
    }
}
