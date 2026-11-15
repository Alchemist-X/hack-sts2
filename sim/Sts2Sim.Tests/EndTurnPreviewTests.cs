using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// Inputs v3 <c>combat_x</c> (owner X): <see cref="EndTurnPreview"/> on hand-built combats, one test per source of the
/// v3 SPEC §3.2. Every source is isolated on KNOWLEDGE_DEMON_BOSS turn 1 (its first move is CURSE_OF_KNOWLEDGE: no
/// attack) at Ascension 10, Ironclad 5 Strike + 5 Defend, 80 HP. Each test writes the numbers out by hand, then a clone
/// ends the turn in the simulator (the curse prompt answered with the first option, DISINTEGRATION) and the HP it
/// actually lost by the next player decision must be exactly hp - hp_after_enemy_turn.
/// </summary>
public static class EndTurnPreviewTests
{
    private const int Hp = 80;

    private static IReadOnlyList<string> Deck()
    {
        var deck = new List<string>();
        for (int i = 0; i < 5; i++)
        {
            deck.Add(StrikeIronclad.CardId);
            deck.Add(DefendIronclad.CardId);
        }
        return deck;
    }

    private static CombatSim Start(string encounterId = KnowledgeDemonBoss.EncounterIdEntry, int hp = Hp)
    {
        var sim = CombatSim.Create(7, Deck(), encounterId, 10, hp, hp);
        ResolvePrompts(sim);
        Assert.True(!sim.IsTerminal && sim.State.CurrentSide == CombatSide.Player, "a player decision");
        return sim;
    }

    // Answers prompts with the first option until EndTurn is legal again (or the combat is over).
    private static void ResolvePrompts(CombatSim sim)
    {
        var legal = new List<GameAction>(32);
        for (int guard = 0; guard < 50 && !sim.IsTerminal; guard++)
        {
            sim.LegalActions(legal);
            if (legal.Contains(GameAction.EndTurn))
            {
                return;
            }
            sim.Step(legal[0]);
        }
    }

    internal static void EndTurn(CombatSim sim)
    {
        sim.Step(GameAction.EndTurn);
        ResolvePrompts(sim);
    }

    /// <summary>The encoder's <c>global_i.incoming_damage</c> (ObservationEncoder.Combat.cs EncodeEnemies).</summary>
    internal static int Incoming(CombatState cs)
    {
        var targets = new CreatureState[] { cs.Player };
        int incoming = 0;
        foreach (var m in cs.Monsters)
        {
            if (!m.IsEnemy || !m.IsAlive || !m.HasAi || m.Ai.NextMove is not { } move)
            {
                continue;
            }
            foreach (var intent in move.Intents)
            {
                var view = PlayerView.Intent(cs, m, intent, targets);
                if (view.Damage is { } dmg)
                {
                    incoming += dmg * (view.Times ?? 1);
                }
            }
        }
        return incoming;
    }

    private static CardInstance ToHand(CombatSim sim, string cardId)
    {
        var cs = sim.State;
        var card = cs.CreateCard(CardRegistry.Get(cardId), cs.Player);
        CardPileCmd.Add(cs, card, PileType.Hand);
        return card;
    }

    private static EndTurnPreviewResult Preview(CombatSim sim)
    {
        Assert.True(EndTurnPreview.TryCompute(sim.State, Incoming(sim.State), out var r), "TryCompute on the player's side");
        return r;
    }

    /// <summary>The written-out expectation, then the oracle: a clone ends the turn and loses exactly hp - hp_after_enemy_turn.</summary>
    private static void Expect(CombatSim sim, int blockable, int unblockable, int turnStart, int afterEot, int afterEnemy, int sources, string what)
    {
        var r = Preview(sim);
        Assert.Equal(new EndTurnPreviewResult(blockable, unblockable, turnStart, afterEot, afterEnemy, sources), r, what);
        int hp = sim.State.Player.CurrentHp;
        var clone = sim.Clone();
        EndTurn(clone);
        int hpNow = clone.State.Player.IsDead ? 0 : clone.State.Player.CurrentHp;
        Assert.Equal(hp - afterEnemy, hp - hpNow, what + ": HP actually lost by the next player decision");
    }

    public static void Test_EndTurnPreview_NoSources()
    {
        var sim = Start();
        Assert.Equal(0, Incoming(sim.State), "KD turn 1 (CURSE) has no attack");
        Expect(sim, 0, 0, 0, Hp, Hp, 0, "nothing");
    }

    public static void Test_EndTurnPreview_BurnBlock0AndBlock5()
    {
        var sim = Start();
        ToHand(sim, Burn.CardId);
        Expect(sim, 2, 0, 0, 78, 78, 1, "BURN 2, block 0");
        CreatureCmd.GainBlock(sim.State, sim.State.Player, 5m, ValueProp.Unpowered, null);
        Assert.Equal(5, sim.State.Player.Block);
        Expect(sim, 2, 0, 0, 80, 80, 1, "BURN 2, block 5");
        ToHand(sim, Burn.CardId);
        ToHand(sim, Burn.CardId);
        Expect(sim, 6, 0, 0, 79, 79, 3, "3 x BURN 2 = 6, block 5");
    }

    public static void Test_EndTurnPreview_DecayInfectionToxicWither()
    {
        var sim = Start();
        ToHand(sim, Decay.CardId);
        Expect(sim, 2, 0, 0, 78, 78, 1, "DECAY 2");
        ToHand(sim, Infection.CardId);
        Expect(sim, 5, 0, 0, 75, 75, 2, "DECAY 2 + INFECTION 3");
        ToHand(sim, Toxic.CardId);
        Expect(sim, 10, 0, 0, 70, 70, 3, "+ TOXIC 5");
        var wither = ToHand(sim, Wither.CardId);
        ((Wither)wither.Def).FakeUpgrade(wither);
        Assert.Equal(6, (int)wither.Vars.Damage.BaseValue, "WITHER 3 + one fake upgrade 3");
        Expect(sim, 16, 0, 0, 64, 64, 4, "+ WITHER 6 (fake upgrade)");
    }

    public static void Test_EndTurnPreview_Regret6Cards()
    {
        var sim = Start();
        Assert.Equal(5, sim.State.Player.Hand.Cards.Count);
        ToHand(sim, Regret.CardId);
        CreatureCmd.GainBlock(sim.State, sim.State.Player, 10m, ValueProp.Unpowered, null);
        Expect(sim, 0, 6, 0, 74, 74, 1, "REGRET with 6 cards in hand: 6 unblockable (block 10 ignored)");
        ToHand(sim, Regret.CardId);
        Expect(sim, 0, 14, 0, 66, 66, 2, "two REGRETs, 7 cards: each deals the full hand size");
    }

    public static void Test_EndTurnPreview_BadLuckAndBeckon()
    {
        var sim = Start();
        ToHand(sim, BadLuck.CardId);
        CreatureCmd.GainBlock(sim.State, sim.State.Player, 20m, ValueProp.Unpowered, null);
        Expect(sim, 0, 13, 0, 67, 67, 1, "BAD_LUCK 13 unblockable");
        ToHand(sim, Beckon.CardId);
        Expect(sim, 0, 19, 0, 61, 61, 2, "+ BECKON 6 unblockable");
    }

    public static void Test_EndTurnPreview_Constrict4Block3()
    {
        var sim = Start();
        var cs = sim.State;
        PowerCmd.Apply<ConstrictPower>(cs, cs.Player, 4m, cs.Monsters[0], null);
        CreatureCmd.GainBlock(cs, cs.Player, 3m, ValueProp.Unpowered, null);
        Expect(sim, 4, 0, 0, 79, 79, 1, "CONSTRICT 4, block 3: 1 HP");
    }

    public static void Test_EndTurnPreview_Disintegration6()
    {
        var sim = Start();
        var cs = sim.State;
        PowerCmd.Apply<DisintegrationPower>(cs, cs.Player, 6m, cs.Player, null);
        Expect(sim, 6, 0, 0, 74, 74, 1, "DISINTEGRATION 6 (blockable)");
        CreatureCmd.GainBlock(cs, cs.Player, 4m, ValueProp.Unpowered, null);
        Expect(sim, 6, 0, 0, 78, 78, 1, "DISINTEGRATION 6, block 4");
    }

    public static void Test_EndTurnPreview_Demise()
    {
        var sim = Start();
        var cs = sim.State;
        PowerCmd.Apply<DemisePower>(cs, cs.Player, 3m, cs.Monsters[0], null);
        CreatureCmd.GainBlock(cs, cs.Player, 10m, ValueProp.Unpowered, null);
        Expect(sim, 0, 3, 0, 77, 77, 1, "DEMISE 3 unblockable");
    }

    public static void Test_EndTurnPreview_Poison5AndAccelerant()
    {
        var sim = Start();
        var cs = sim.State;
        PowerCmd.Apply<PoisonPower>(cs, cs.Player, 5m, cs.Monsters[0], null);
        Expect(sim, 0, 0, 5, 80, 75, 1, "POISON 5: one hit of 5 at the next turn start");
        PowerCmd.Apply<AccelerantPower>(cs, cs.Monsters[0], 1m, cs.Monsters[0], null);
        Expect(sim, 0, 0, 9, 80, 71, 1, "POISON 5, ACCELERANT 1 on the enemy: 5 + 4");
        PowerCmd.Apply<AccelerantPower>(cs, cs.Monsters[0], 9m, cs.Monsters[0], null);
        Expect(sim, 0, 0, 15, 80, 65, 1, "POISON 5, ACCELERANT 10: min(5, 11) = 5 hits, 5+4+3+2+1");
    }

    public static void Test_EndTurnPreview_InfernoAndCrimsonMantleSelfDamage()
    {
        var sim = Start();
        var cs = sim.State;
        var inferno = Assert.NotNull(PowerCmd.Apply<InfernoPower>(cs, cs.Player, 3m, cs.Player, null));
        inferno.IncrementSelfDamage();
        inferno.IncrementSelfDamage();
        Expect(sim, 0, 0, 2, 80, 78, 1, "INFERNO self damage 2 at the next turn start");
        var mantle = Assert.NotNull(PowerCmd.Apply<CrimsonMantlePower>(cs, cs.Player, 4m, cs.Player, null));
        mantle.IncrementSelfDamage();
        Expect(sim, 0, 0, 3, 80, 77, 2, "+ CRIMSON_MANTLE self damage 1");
    }

    public static void Test_EndTurnPreview_BlockLeftAfterEotAbsorbsEnemyAttack()
    {
        // KD turn 2 is SLAP (an attack): block left after the end-of-turn damage is used against it.
        var sim = Start();
        EndTurn(sim);
        var cs = sim.State;
        int incoming = Incoming(cs);
        Assert.True(incoming > 0, "SLAP attacks");
        int hp = cs.Player.CurrentHp;
        int dis = cs.Player.GetPower<DisintegrationPower>()!.Amount;
        Assert.Equal(6, dis, "curse 1 = DISINTEGRATION 6");
        CreatureCmd.GainBlock(cs, cs.Player, 10m, ValueProp.Unpowered, null);
        int afterEot = hp - Math.Max(0, 6 - 10);
        int afterEnemy = afterEot - Math.Max(0, incoming - 4);
        Expect(sim, 6, 0, 0, afterEot, afterEnemy, 1, $"DISINTEGRATION 6, block 10, SLAP {incoming}");
    }

    public static void Test_EndTurnPreview_DeathAtEndOfTurnClamps()
    {
        var sim = Start(hp: 5);
        ToHand(sim, BadLuck.CardId);
        Expect(sim, 0, 13, 0, 0, 0, 1, "BAD_LUCK 13 at 5 HP: dead at the end of the turn");
    }

    public static void Test_EndTurnPreview_SandpitAt2AndAt1()
    {
        foreach (int amount in new[] { 2, 1 })
        {
            var sim = Start(TheInsatiableBoss.EncounterIdEntry);
            var cs = sim.State;
            var ins = cs.Monsters.First(m => m.MonsterId == TheInsatiable.MonsterIdEntry);
            Assert.Equal("LIQUIFY_GROUND_MOVE", ins.Ai.NextMove!.Id);
            Assert.Equal(0, Incoming(cs), "LIQUIFY has no attack");
            var sandpit = new SandpitPower { TargetId = cs.Player.CombatId };
            PowerCmd.Apply(cs, sandpit, ins, amount, ins, null);
            Assert.Equal(amount, sandpit.Amount);
            if (amount == 2)
            {
                Expect(sim, 0, 0, 0, Hp, Hp, 0, "SANDPIT 2: decrements to 1, nobody dies");
            }
            else
            {
                Expect(sim, 0, 0, 0, Hp, 0, 1, "SANDPIT 1: removed at the enemy turn start, the player dies");
            }
        }
    }

    public static void Test_EndTurnPreview_DoomOnPlayer()
    {
        // Deviation from the SPEC's exclusion list: NEUROSURGE_POWER applies DOOM to its own player, and DOOM kills the
        // player at the end of the player's turn when CurrentHp <= Amount (DoomPower.AfterSideTurnEnd, side Player).
        var sim = Start();
        var cs = sim.State;
        PowerCmd.Apply<DoomPower>(cs, cs.Player, 79m, cs.Player, null);
        Expect(sim, 0, 0, 0, Hp, Hp, 0, "DOOM 79 at 80 HP: alive");
        ToHand(sim, Burn.CardId);
        Expect(sim, 2, 0, 0, 0, 0, 2, "DOOM 79 at 80 HP with BURN 2 first: 78 <= 79, dead at the end of the turn");
    }

    public static void Test_EndTurnPreview_RegenHealsFirstCappedAtMaxHp()
    {
        // Integration 2026-11-15 (real-play sanity: Fool turns with REGEN lost less than predicted). REGEN heals Amount
        // in BeforeSideTurnEndEarly, before every damage source, capped at max HP; not a damage source.
        var sim = CombatSim.Create(7, Deck(), KnowledgeDemonBoss.EncounterIdEntry, 10, 60, Hp);
        ResolvePrompts(sim);
        var cs = sim.State;
        Assert.Equal(60, cs.Player.CurrentHp);
        PowerCmd.Apply<RegenPower>(cs, cs.Player, 5m, cs.Player, null);
        Expect(sim, 0, 0, 0, 65, 65, 0, "REGEN 5 at 60 / 80 HP");
        ToHand(sim, Burn.CardId);
        Expect(sim, 2, 0, 0, 63, 63, 1, "REGEN 5 then BURN 2");
        PowerCmd.Apply<RegenPower>(cs, cs.Player, 20m, cs.Player, null);
        Expect(sim, 2, 0, 0, 78, 78, 1, "REGEN 25 capped at 80, then BURN 2");
    }

    public static void Test_EndTurnPreview_ExtraTurnSkipsTheEnemyTurn()
    {
        // Integration 2026-11-15 (real-play sanity: turns with EXTRA_TURN_POWER lost far less than predicted). With
        // EXTRA_TURN_POWER > 0 the sides do not switch: the shown attacks do not happen before the next decision; the
        // end-of-turn damage and the next turn start's losses still do.
        var sim = Start();
        EndTurn(sim);                      // KD turn 2: SLAP attacks, DISINTEGRATION 6 from the first curse
        var cs = sim.State;
        int incoming = Incoming(cs);
        Assert.True(incoming > 0, "SLAP attacks");
        int hp = cs.Player.CurrentHp;
        PowerCmd.Apply<ExtraTurnPower>(cs, cs.Player, 1m, cs.Player, null);
        PowerCmd.Apply<PoisonPower>(cs, cs.Player, 3m, cs.Monsters[0], null);
        Expect(sim, 6, 0, 3, hp - 6, hp - 6 - 3, 2, $"EXTRA_TURN 1, DISINTEGRATION 6, POISON 3, SLAP {incoming} skipped");
    }

    public static void Test_EndTurnPreview_FalseOffPlayerSide()
    {
        // KD's curse prompt arrives during the enemy turn: there the preview is not written.
        var sim = CombatSim.Create(7, Deck(), KnowledgeDemonBoss.EncounterIdEntry, 10, Hp, Hp);
        ResolvePrompts(sim);
        sim.Step(GameAction.EndTurn);
        Assert.True(sim.HasPendingChoice, "the curse prompt is pending");
        Assert.Equal(CombatSide.Enemy, sim.State.CurrentSide);
        Assert.True(!EndTurnPreview.TryCompute(sim.State, 0, out var r) && r == default, "enemy side: false, default");
    }

    /// <summary>The 11 turn-end-in-hand cards are exactly the classified ones (a newly ported one fails until classified).</summary>
    public static void Test_V3CombatX_TurnEndCardSetPinned()
    {
        var found = new SortedSet<string>(StringComparer.Ordinal);
        foreach (var id in CardRegistry.AllIds)
        {
            var def = CardRegistry.Get(id);
            if (def is UnportedCardDef)
            {
                continue;
            }
            if (def.HasTurnEndInHandEffect)
            {
                found.Add(id);
            }
        }
        var classified = new SortedSet<string>(EndTurnPreview.BlockableTurnEndCards
            .Concat(EndTurnPreview.UnblockableTurnEndCards).Concat(EndTurnPreview.HarmlessTurnEndCards), StringComparer.Ordinal);
        Assert.Equal(11, classified.Count);
        Assert.Equal(string.Join(",", classified), string.Join(",", found), "HasTurnEndInHandEffect defs = the classified 11");
    }

    /// <summary>
    /// Integrator check 5 (SPEC §7.5): on a KD A10 combat with DISINTEGRATION picked at each of the three curse prompts,
    /// DISINTEGRATION stacks 6, 13, 21 and is the whole eot_blockable at the decision after each prompt.
    /// </summary>
    public static void Test_EndTurnPreview_KnowledgeDemonDisintegrationStacks()
    {
        var sim = CombatSim.Create(7, Deck(), KnowledgeDemonBoss.EncounterIdEntry, 10, 5000, 5000);
        ResolvePrompts(sim);
        var seen = new List<int>();
        for (int turn = 0; turn < 12 && !sim.IsTerminal; turn++)
        {
            EndTurn(sim);
            var r = Preview(sim);
            int dis = sim.State.Player.GetPower<DisintegrationPower>()?.Amount ?? 0;
            Assert.Equal(dis, r.EotBlockable, $"turn {turn + 2}: eot_blockable = DISINTEGRATION");
            if (seen.Count == 0 || seen[^1] != dis)
            {
                seen.Add(dis);
            }
        }
        Assert.Equal("6,13,21", string.Join(",", seen), "DISINTEGRATION after each curse prompt");
    }
}
