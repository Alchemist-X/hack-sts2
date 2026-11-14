using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

// Act-2 / Act-3 boss audit (v0.111.0 rule truth vs sim @06a2c25), Ascension 10.
// These pin the audited behaviour (HP, move order, first-hit damage) so the v0.113.0 port of the
// same files cannot silently change the non-Dread values. Sources are cited in
// docs/act2-audit-bosses.md (audit notes), not here (CONTRACTS.md section 8).
public static class Act2AuditBossesTests
{
    private const int A10 = 10;
    private const int BigHp = 5000;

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

    private static CombatSim Start(string encounterId, ulong seed = 7)
        => CombatSim.Create(seed, Deck(), encounterId, A10, BigHp, BigHp);

    // Advances to the next player decision with EndTurn available, resolving any prompt with the first option.
    private static void EndTurn(CombatSim sim)
    {
        var legal = new List<GameAction>(32);
        sim.Step(GameAction.EndTurn);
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

    private static List<string> MoveSequence(CombatSim sim, int monsterIndex, int turns)
    {
        ResolvePrompts(sim);
        var seq = new List<string>();
        for (int t = 0; t < turns && !sim.IsTerminal; t++)
        {
            seq.Add(sim.State.Monsters[monsterIndex].Ai.NextMove!.Id);
            EndTurn(sim);
        }
        return seq;
    }

    private static MonsterState Monster(CombatSim sim, string id)
        => sim.State.Monsters.First(m => m.MonsterId == id);

    public static void Test_Act2Audit_KnowledgeDemon_A10_HpAndCycle()
    {
        var sim = Start(KnowledgeDemonBoss.EncounterIdEntry);
        var kd = Monster(sim, KnowledgeDemon.MonsterIdEntry);
        Assert.Equal(399, kd.MaxHp);
        var seq = MoveSequence(sim, 0, 13);
        Assert.SequenceEqual(new[]
        {
            "CURSE_OF_KNOWLEDGE_MOVE", "SLAP_MOVE", "KNOWLEDGE_OVERWHELMING_MOVE", "PONDER_MOVE",
            "CURSE_OF_KNOWLEDGE_MOVE", "SLAP_MOVE", "KNOWLEDGE_OVERWHELMING_MOVE", "PONDER_MOVE",
            "CURSE_OF_KNOWLEDGE_MOVE", "SLAP_MOVE", "KNOWLEDGE_OVERWHELMING_MOVE", "PONDER_MOVE",
            "SLAP_MOVE"
        }, seq);
        // The choose-a-card prompt resumes on a cloned state: re-read the monster.
        kd = Monster(sim, KnowledgeDemon.MonsterIdEntry);
        Assert.Equal(9, kd.GetPower<StrengthPower>()!.Amount, "three Ponders at A10 give +3 Strength each");
        Assert.Equal(399, kd.CurrentHp, "Ponder heals 30 (capped at max HP)");
    }

    public static void Test_Act2Audit_KaiserCrab_A10_HpPowersAndFirstHits()
    {
        var sim = Start(KaiserCrabBoss.EncounterIdEntry);
        var crusher = Monster(sim, Crusher.MonsterIdEntry);
        var rocket = Monster(sim, Rocket.MonsterIdEntry);
        Assert.Equal(219, crusher.MaxHp);
        Assert.Equal(209, rocket.MaxHp);
        Assert.True(crusher.HasPower<BackAttackLeftPower>() && crusher.HasPower<CrabRagePower>());
        Assert.True(rocket.HasPower<BackAttackRightPower>() && rocket.HasPower<CrabRagePower>());
        Assert.True(sim.State.Player.HasPower<SurroundedPower>());
        ResolvePrompts(sim);
        int before = sim.State.Player.CurrentHp;
        EndTurn(sim);
        // Turn 1: Thrash 14 from the Crusher (behind the player facing right: x1.5 = 21) + Reticle 4.
        Assert.Equal(25, before - sim.State.Player.CurrentHp);
        Assert.SequenceEqual(new[] { "ENLARGING_STRIKE_MOVE", "BUG_STING_MOVE", "ADAPT_MOVE", "GUARDED_STRIKE_MOVE", "THRASH_MOVE" },
            MoveSequence(sim, sim.State.Monsters.IndexOf(crusher), 5));
    }

    public static void Test_Act2Audit_Rocket_A10_Cycle()
    {
        var sim = Start(KaiserCrabBoss.EncounterIdEntry);
        int idx = sim.State.Monsters.FindIndex(m => m.MonsterId == Rocket.MonsterIdEntry);
        // v0.113.0 renamed the moves (Models.Monsters/Rocket.cs of v0.113.0: CALCULATING / PRECISE_SMASH / ROCKET_CLAW; v0.111.0
        // TARGETING_RETICLE / PRECISION_BEAM / LASER), same numbers and cycle
        Assert.SequenceEqual(new[] { "CALCULATING_MOVE", "PRECISE_SMASH_MOVE", "CHARGE_UP_MOVE", "ROCKET_CLAW_MOVE", "RECHARGE_MOVE", "CALCULATING_MOVE" },
            MoveSequence(sim, idx, 6));
    }

    public static void Test_Act2Audit_TheInsatiable_A10_HpCycleAndSandpit()
    {
        var sim = Start(TheInsatiableBoss.EncounterIdEntry);
        var ins = Monster(sim, TheInsatiable.MonsterIdEntry);
        Assert.Equal(341, ins.MaxHp);
        ResolvePrompts(sim);
        Assert.Equal("LIQUIFY_GROUND_MOVE", ins.Ai.NextMove!.Id);
        EndTurn(sim);
        Assert.Equal(4, ins.Powers.First(p => p.Id == SandpitPower.PowerId).Amount, "Sandpit 4 applied; first decrement is at the next enemy turn start");
        int frantic = sim.State.Player.AllPiles.Sum(p => p.Cards.Count(c => c.Def.Id == FranticEscape.CardId));
        Assert.Equal(6, frantic);
        int before = sim.State.Player.CurrentHp;
        Assert.Equal("THRASH_MOVE", ins.Ai.NextMove!.Id);
        EndTurn(sim);
        Assert.Equal(18, before - sim.State.Player.CurrentHp, "Thrash 9 x2 at A10");
        Assert.SequenceEqual(new[] { "LUNGING_BITE_MOVE", "SALIVATE_MOVE", "THRASH_MOVE_2" },
            MoveSequence(sim, 0, 3));
    }

    public static void Test_Act2Audit_TheInsatiable_SandpitKillsOnFifthEnemyTurn()
    {
        var sim = Start(TheInsatiableBoss.EncounterIdEntry);
        ResolvePrompts(sim);
        for (int t = 0; t < 4; t++)
        {
            EndTurn(sim);
            Assert.False(sim.IsTerminal, $"player still alive after enemy turn {t + 1}");
        }
        EndTurn(sim);
        Assert.True(sim.IsTerminal && sim.State.Player.IsDead, "Sandpit 4 reaches 0 at the start of enemy turn 5 and kills the player when no Frantic Escape is played");
    }

    public static void Test_Act2Audit_Queen_A10_HpAndCycle()
    {
        var sim = Start(QueenBoss.EncounterIdEntry);
        var queen = Monster(sim, Queen.MonsterIdEntry);
        var amalgam = Monster(sim, TorchHeadAmalgam.MonsterIdEntry);
        Assert.Equal(419, queen.MaxHp);
        Assert.Equal(211, amalgam.MaxHp);
        Assert.True(amalgam.HasPower<MinionPower>());
        ResolvePrompts(sim);
        int before = sim.State.Player.CurrentHp;
        EndTurn(sim);
        Assert.Equal(32, before - sim.State.Player.CurrentHp, "Amalgam Strong Tackle 32 at A10; Queen's Puppet Strings deals no damage");
        Assert.True(sim.State.Player.HasPower<ChainsOfBindingPower>());
        Assert.SequenceEqual(new[] { "YOU_ARE_MINE_MOVE", "BURN_BRIGHT_FOR_ME_MOVE", "BURN_BRIGHT_FOR_ME_MOVE" },
            MoveSequence(sim, sim.State.Monsters.IndexOf(queen), 3));
    }

    public static void Test_Act2Audit_TorchHeadAmalgam_A10_Cycle()
    {
        var sim = Start(QueenBoss.EncounterIdEntry);
        int idx = sim.State.Monsters.FindIndex(m => m.MonsterId == TorchHeadAmalgam.MonsterIdEntry);
        Assert.SequenceEqual(new[] { "STRONG_TACKLE_MOVE", "TACKLE_2_MOVE", "BEAM_MOVE", "TACKLE_3_MOVE", "TACKLE_4_MOVE", "BEAM_MOVE" },
            MoveSequence(sim, idx, 6));
    }

    public static void Test_Act2Audit_TestSubject_A10_HpPowersAndFirstHit()
    {
        var sim = Start(TestSubjectBoss.EncounterIdEntry);
        var ts = Monster(sim, TestSubject.MonsterIdEntry);
        Assert.Equal(111, ts.MaxHp);
        Assert.True(ts.HasPower<AdaptablePower>());
        Assert.Equal(3, ts.GetPower<EnragePower>()!.Amount);
        ResolvePrompts(sim);
        int before = sim.State.Player.CurrentHp;
        Assert.Equal("BITE_MOVE", ts.Ai.NextMove!.Id);
        EndTurn(sim);
        Assert.Equal(22, before - sim.State.Player.CurrentHp);
        Assert.SequenceEqual(new[] { "SKULL_BASH_MOVE", "BITE_MOVE", "SKULL_BASH_MOVE" }, MoveSequence(sim, 0, 3));
    }

    public static void Test_Act2Audit_Aeonglass_A10_HpPowersAndFirstHit()
    {
        var sim = Start(AeonglassBoss.EncounterIdEntry);
        var ae = Monster(sim, Aeonglass.MonsterIdEntry);
        Assert.Equal(535, ae.MaxHp);
        Assert.Equal(3, ae.GetPower<ArtifactPower>()!.Amount);
        Assert.True(ae.Powers.Any(p => p.Id == WitheringPresencePower.PowerId));
        ResolvePrompts(sim);
        int before = sim.State.Player.CurrentHp;
        EndTurn(sim);
        Assert.Equal(26, before - sim.State.Player.CurrentHp, "Ebb 26 at A10");
        Assert.Equal(33, ae.Block, "Ebb gains 33 block");
        Assert.SequenceEqual(new[] { "EYE_LASERS_MOVE", "INCREASING_INTENSITY_MOVE", "EBB_MOVE", "EYE_LASERS_MOVE" }, MoveSequence(sim, 0, 4));
        Assert.Equal(4, ae.GetPower<StrengthPower>()!.Amount, "first Increasing Intensity gives 4 Strength at A10");
    }
}
