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
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Core.Unlocks;

namespace Sts2Sim.Tests;

/// <summary>
/// Fool content batch C6 (melody powers, CONDUCTORS_BATON, OCARINA, BOTTLED_SONG). Values and rules from
/// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.{Cards,Powers,Relics,Potions}/*.cs (async bodies read through
/// decompiled-d009478a). The melody cards used to drive the powers are the ported WAH_BLAST (Wah, 14 to all enemies),
/// CHO_LIMBS (Cho, 5 block twice) and KI_REST (Ki, ENERGY_NEXT_TURN 5).
/// </summary>
public static class V0113FoolC6Tests
{
    private static readonly IdleMonster IdleDef = new();

    // ---------------------------------------------------------------------------------------------- registration

    public static void Test_V0113FoolC6_ModelsAreRegisteredVersionExclusiveAndSlugged()
    {
        var cardTypes = new[] { typeof(Lullaby), typeof(Motif), typeof(SongPath), typeof(ViolentChord), typeof(Tune), typeof(LostLute) };
        foreach (var t in cardTypes)
        {
            var def = (CardDef)Activator.CreateInstance(t)!;
            Assert.True(CardRegistry.TryGet(def.Id, out var registered) && registered.GetType() == t, $"{def.Id} is registered");
            Assert.Equal(def.Id, DeterministicHash.Slugify(t.Name), $"{def.Id} slug");
            Assert.False(GameVersions.IsIncluded(t, GameVersions.V0111), $"{def.Id} stays out of 0.111.0");
            Assert.True(GameVersions.IsIncluded(t, GameVersions.V0113));
        }
        var powerTypes = new[]
        {
            typeof(LullabyPower), typeof(MotifPower), typeof(SongPathPower), typeof(ViolentChordPower), typeof(TunePower),
            typeof(FreeCardPower), typeof(LostLutePower), typeof(ConductorsBatonPower),
        };
        foreach (var t in powerTypes)
        {
            var power = (PowerModel)Activator.CreateInstance(t)!;
            Assert.Equal(power.Id, DeterministicHash.Slugify(t.Name), $"{power.Id} slug");
            Assert.Equal(t, PowerRegistry.Create(power.Id).GetType(), $"{power.Id} is registered");
            Assert.Equal(PowerType.Buff, power.Type, $"{power.Id} is a buff");
            Assert.Equal(t == typeof(ConductorsBatonPower) ? PowerStackType.Single : PowerStackType.Counter, power.StackType, power.Id);
            Assert.False(GameVersions.IsIncluded(t, GameVersions.V0111), $"{power.Id} stays out of 0.111.0");
        }
        Assert.Equal(typeof(ConductorsBaton), RelicRegistry.Create(ConductorsBaton.RelicId).GetType());
        Assert.Equal(typeof(Ocarina), RelicRegistry.Create(Ocarina.RelicId).GetType());
        Assert.Equal(RelicRarity.Rare, new ConductorsBaton().Rarity, "ConductorsBaton.cs:96");
        Assert.Equal(RelicRarity.Uncommon, new Ocarina().Rarity, "Ocarina.cs:98");
        Assert.False(GameVersions.IsIncluded(typeof(ConductorsBaton), GameVersions.V0111));
        Assert.False(GameVersions.IsIncluded(typeof(Ocarina), GameVersions.V0111));
        Assert.Equal(typeof(BottledSong), PotionRegistry.Create(BottledSong.PotionId).GetType());
        Assert.False(GameVersions.IsIncluded(typeof(BottledSong), GameVersions.V0111));
        var potion = new BottledSong();
        Assert.Equal(PotionRarity.Uncommon, potion.Rarity, "BottledSong.cs:136");
        Assert.Equal(PotionUsage.CombatOnly, potion.Usage, "BottledSong.cs:138");
        Assert.Equal(TargetType.AnyPlayer, potion.TargetType, "BottledSong.cs:140");
        Assert.SequenceEqual(new[] { CardTag.Wah, CardTag.Cho, CardTag.Ki }, BottledSong.MelodyTags, "GAPS.md section 4: blob 6, 7, 8");
        Assert.SequenceEqual(new[] { CardTag.Wah, CardTag.Cho, CardTag.Ki }, Ocarina.MelodyTags, "GAPS.md section 4");
        Assert.Equal(0.75m, ConductorsBatonPower.DamageDecrease, "ConductorsBatonPower.cs:95");
        Assert.Equal("DamageDecrease", ConductorsBatonPower.DamageDecreaseKey);
    }

    public static void Test_V0113FoolC6_CardDefsBaseAndUpgrade()
    {
        var cs = NewCombat();
        AddMonster(cs);
        // (id, cost, rarity, var key, base, upgraded value, upgraded cost, innate when upgraded)
        var rows = new (string Id, int Cost, CardRarity Rarity, string Key, decimal Base, decimal Up, int UpCost, bool UpInnate)[]
        {
            (Lullaby.CardId, 0, CardRarity.Rare, "LullabyPower", 20m, 20m, 0, true),               // Lullaby.cs:110,121,141
            (Motif.CardId, 2, CardRarity.Uncommon, "MotifPower", 1m, 1m, 1, false),                // Motif.cs:117,120,140
            (SongPath.CardId, 1, CardRarity.Uncommon, "SongPathPower", 5m, 7m, 1, false),          // SongPath.cs:82,91,111
            (ViolentChord.CardId, 1, CardRarity.Uncommon, "ViolentChordPower", 9m, 12m, 1, false), // ViolentChord.cs:112,115,135
            (Tune.CardId, 2, CardRarity.Uncommon, "Energy", 1m, 1m, 1, false),                     // Tune.cs:116,119,139
            (LostLute.CardId, 3, CardRarity.Ancient, "LostLutePower", 1m, 1m, 2, false),           // LostLute.cs:117,120,140
        };
        foreach (var row in rows)
        {
            var card = cs.CreateCard(row.Id, cs.Player);
            Assert.Equal(row.Cost, card.EnergyCost.Base, $"{row.Id} cost");
            Assert.Equal(CardType.Power, card.Type, row.Id);
            Assert.Equal(row.Rarity, card.Def.Rarity, row.Id);
            Assert.Equal(TargetType.Self, card.TargetType, row.Id);
            Assert.Equal(0, card.Def.CanonicalTags.Count, $"{row.Id} has no tags");
            Assert.False(MelodyCmd.IsMelodyCard(card.Def), $"{row.Id} is not a melody card");
            Assert.False(card.HasKeyword(CardKeyword.Innate), $"{row.Id} base is not Innate");
            Assert.False(card.HasKeyword(CardKeyword.Exhaust), row.Id);
            Assert.SequenceEqual(new[] { row.Key }, card.Vars.All.Select(v => v.Name).ToArray(), $"{row.Id} var keys (the game's CanonicalVars)");
            Assert.Equal(row.Base, card.Vars[row.Key].BaseValue, $"{row.Id} base value");
            CardCmd.Upgrade(cs, card);
            Assert.Equal(row.Up, card.Vars[row.Key].BaseValue, $"{row.Id} upgraded value");
            Assert.Equal(row.UpCost, card.EnergyCost.Base, $"{row.Id} upgraded cost");
            Assert.Equal(row.UpInnate, card.HasKeyword(CardKeyword.Innate), $"{row.Id} upgraded Innate");
        }
        Assert.True(cs.CreateCard(Tune.CardId, cs.Player).Vars["Energy"] is EnergyVar, "Tune.cs:116 EnergyVar");
    }

    public static void Test_V0113FoolC6_CardsApplyTheirPowerWithTheVarAmount()
    {
        var cases = new (string CardId, Func<CreatureState, int> Amount, int Base, int Upgraded)[]
        {
            (Lullaby.CardId, c => c.GetPowerAmount<LullabyPower>(), 20, 20),
            (Motif.CardId, c => c.GetPowerAmount<MotifPower>(), 1, 1),
            (SongPath.CardId, c => c.GetPowerAmount<SongPathPower>(), 5, 7),
            (ViolentChord.CardId, c => c.GetPowerAmount<ViolentChordPower>(), 9, 12),
            (Tune.CardId, c => c.GetPowerAmount<TunePower>(), 1, 1),
            (LostLute.CardId, c => c.GetPowerAmount<LostLutePower>(), 1, 1),
        };
        foreach (var c in cases)
        {
            var cs = NewCombat();
            AddMonster(cs);
            var card = AddToHand(cs, c.CardId);
            CardCmd.AutoPlay(cs, card, null);
            Assert.Equal(c.Base, c.Amount(cs.Player), $"{c.CardId} applies its power");
            var up = AddToHand(cs, c.CardId);
            CardCmd.Upgrade(cs, up);
            CardCmd.AutoPlay(cs, up, null);
            Assert.Equal(c.Base + c.Upgraded, c.Amount(cs.Player), $"{c.CardId}+ stacks its upgraded amount (Counter)");
        }
        // applier and card source are the owner and the card (PowerCmd.Apply(..., Owner.Creature, this))
        var cs2 = NewCombat();
        AddMonster(cs2);
        CardCmd.AutoPlay(cs2, AddToHand(cs2, SongPath.CardId), null);
        Assert.Equal(cs2.Player.CombatId, cs2.Player.GetPower<SongPathPower>()!.ApplierId);
    }

    // ---------------------------------------------------------------------------------------------- LULLABY_POWER

    public static void Test_V0113FoolC6_LullabyBlocksOnceWhenAllThreeMelodiesArePlayed()
    {
        var cs = NewCombat();
        AddMonster(cs, 200);
        PowerCmd.Apply<DexterityPower>(cs, cs.Player, 2m, cs.Player, null);
        PowerCmd.Apply<LullabyPower>(cs, cs.Player, 20m, cs.Player, null);
        Play(cs, WahBlast.CardId);
        Play(cs, KiRest.CardId);
        Assert.Equal(0, cs.Player.Block, "two melodies: nothing yet");
        Play(cs, ChoLimbs.CardId);
        // CHO_LIMBS 2 x (5 + 2 Dexterity) = 14, then LULLABY 20 Unpowered (Dexterity does not apply)
        Assert.Equal(14 + 20, cs.Player.Block, "LullabyPower.cs:56-60: Amount block, Unpowered");
        Assert.True(cs.Player.GetPower<LullabyPower>()!.ProccdThisTurn);
        Play(cs, KiRest.CardId);
        Assert.Equal(34, cs.Player.Block, "once per turn");
        // a clone carries the flag and hashes it
        var clone = cs.DeepClone();
        Assert.True(clone.Player.GetPower<LullabyPower>()!.ProccdThisTurn, "cloned flag");
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        var power = cs.Player.GetPower<LullabyPower>()!;
        ulong before = StateHasher.Hash(cs);
        // BeforeSideTurnStart of the owner's side resets the flag (:128-136); another side does not
        power.BeforeSideTurnStart(cs, CombatSide.Enemy, new List<CreatureState>(cs.Monsters));
        Assert.True(power.ProccdThisTurn, "the enemy side's turn start does not reset");
        power.BeforeSideTurnStart(cs, CombatSide.Player, new List<CreatureState> { cs.Player });
        Assert.False(power.ProccdThisTurn, "the owner's turn start resets");
        Assert.NotEqual(before, StateHasher.Hash(cs), "the flag is part of the hash");
        Assert.True(clone.Player.GetPower<LullabyPower>()!.ProccdThisTurn, "the clone is independent");
    }

    public static void Test_V0113FoolC6_LullabyAppliedAfterAllThreeWaitsForNextTurn()
    {
        var cs = NewCombat();
        AddMonster(cs, 200);
        Play(cs, WahBlast.CardId);
        Play(cs, KiRest.CardId);
        Play(cs, ChoLimbs.CardId);
        Assert.Equal(10, cs.Player.Block);
        // AfterApplied (:119-126): all three already played -> ProccdThisTurn, no block this turn
        CardCmd.AutoPlay(cs, AddToHand(cs, Lullaby.CardId), null);
        Assert.True(cs.Player.GetPower<LullabyPower>()!.ProccdThisTurn, "set in AfterApplied");
        Play(cs, ChoLimbs.CardId);
        Assert.Equal(20, cs.Player.Block, "only CHO_LIMBS block");
        // next turn: the flag resets, and LULLABY fires once all three are played again
        NextPlayerTurn(cs);
        Assert.False(cs.Player.GetPower<LullabyPower>()!.ProccdThisTurn);
        cs.Player.Block = 0;
        Play(cs, KiRest.CardId);
        Play(cs, ChoLimbs.CardId);
        Play(cs, WahBlast.CardId);
        Assert.Equal(10 + 20, cs.Player.Block, "Wah as the third melody triggers it");

        // AfterApplied with only two melodies does not set the flag
        cs = NewCombat();
        AddMonster(cs, 200);
        Play(cs, WahBlast.CardId);
        Play(cs, KiRest.CardId);
        PowerCmd.Apply<LullabyPower>(cs, cs.Player, 20m, cs.Player, null);
        Assert.False(cs.Player.GetPower<LullabyPower>()!.ProccdThisTurn);
    }

    public static void Test_V0113FoolC6_LullabyNeedsTheCombatInProgress()
    {
        var cs = NewCombat();
        AddMonster(cs, 200);
        PowerCmd.Apply<LullabyPower>(cs, cs.Player, 20m, cs.Player, null);
        Play(cs, WahBlast.CardId);
        Play(cs, KiRest.CardId);
        var cho = AddToHand(cs, ChoLimbs.CardId);
        var play = new CardPlay(cs, cho, null);
        cs.History.AppendCardPlayStarted(cs, play);
        cs.History.AppendCardPlayFinished(cs, play);
        cs.IsInProgress = false;
        cs.Player.GetPower<LullabyPower>()!.AfterCardPlayed(cs, play);
        Assert.Equal(0, cs.Player.Block, "CombatManager.Instance.IsInProgress is checked (:56)");
        cs.IsInProgress = true;
        cs.Player.GetPower<LullabyPower>()!.AfterCardPlayed(cs, play);
        Assert.Equal(20, cs.Player.Block);
    }

    // ---------------------------------------------------------------------------------------------- MOTIF_POWER

    public static void Test_V0113FoolC6_MotifDrawsOnTheFirstPlayOfEachTag()
    {
        var cs = NewCombat();
        AddMonster(cs, 500);
        FillDrawPile(cs, 10);
        PowerCmd.Apply<MotifPower>(cs, cs.Player, 1m, cs.Player, null);
        Play(cs, StrikeIronclad.CardId, cs.Monsters[0]);
        Assert.Equal(0, cs.Player.Hand.Count, "an untagged card draws nothing");
        Play(cs, WahBlast.CardId);
        Assert.Equal(1, cs.Player.Hand.Count, "first Wah: draw 1 x Amount (MotifPower.cs:59-78)");
        Play(cs, WahBlast.CardId);
        Assert.Equal(1, cs.Player.Hand.Count, "second Wah: started Wah plays = 2, nothing");
        Play(cs, ChoLimbs.CardId);
        Assert.Equal(2, cs.Player.Hand.Count, "first Cho draws although it is not the first melody");
        Play(cs, KiRest.CardId);
        Assert.Equal(3, cs.Player.Hand.Count, "first Ki");
        // next turn the counts start over
        NextPlayerTurn(cs);
        Play(cs, KiRest.CardId);
        Assert.Equal(4, cs.Player.Hand.Count, "first Ki of the new turn");
    }

    public static void Test_V0113FoolC6_MotifScalesWithAmountAndIgnoresReplays()
    {
        var cs = NewCombat();
        AddMonster(cs, 500);
        FillDrawPile(cs, 10);
        PowerCmd.Apply<MotifPower>(cs, cs.Player, 1m, cs.Player, null);
        PowerCmd.Apply<MotifPower>(cs, cs.Player, 1m, cs.Player, null);
        Assert.Equal(2, cs.Player.GetPowerAmount<MotifPower>());
        var wah = AddToHand(cs, WahBlast.CardId);
        wah.BaseReplayCount = 1;
        CardCmd.AutoPlay(cs, wah, null);
        Assert.Equal(2, cs.Player.Hand.Count, "the first play draws 1 x 2; the replay is the second started Wah play and draws nothing");
    }

    // ---------------------------------------------------------------------------------------------- LOST_LUTE_POWER

    public static void Test_V0113FoolC6_LostLuteAutoplaysFromTheDrawPileOnFirstTagPlays()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 500);
        PowerCmd.Apply<LostLutePower>(cs, cs.Player, 1m, cs.Player, null);
        // draw pile top to bottom: KI_REST, Strike, Strike, Strike
        var ki = cs.CreateCard(KiRest.CardId, cs.Player);
        cs.Player.DrawPile.AddInternal(ki);
        for (int i = 0; i < 3; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        }
        Play(cs, WahBlast.CardId);
        // Wah first: autoplay the top card (KI_REST); that is the first Ki -> autoplay the next one (a Strike, 6)
        Assert.Equal(500 - 14 - 6, m.CurrentHp, "LostLutePower.cs:78: AutoPlayFromDrawPile(n x Amount, Top), chained by the autoplayed Ki");
        Assert.Equal(5, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "the KI_REST was played");
        Assert.Equal(2, cs.Player.DrawPile.Count);
        Play(cs, WahBlast.CardId);
        Assert.Equal(500 - 14 - 6 - 28, m.CurrentHp, "second Wah (two hits after a Ki): nothing autoplayed");
        Assert.Equal(2, cs.Player.DrawPile.Count);
        // Amount 2: a first Cho autoplays two cards
        PowerCmd.Apply<LostLutePower>(cs, cs.Player, 1m, cs.Player, null);
        Play(cs, ChoLimbs.CardId);
        Assert.Equal(0, cs.Player.DrawPile.Count, "1 x 2 cards");
        Assert.Equal(500 - 14 - 6 - 28 - 12, m.CurrentHp, "two Strikes");
        // a Strike (no tag) triggers nothing
        int discard = cs.Player.DiscardPile.Count;
        cs.Player.DrawPile.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        Play(cs, StrikeIronclad.CardId, m);
        Assert.Equal(1, cs.Player.DrawPile.Count);
        Assert.Equal(discard + 1, cs.Player.DiscardPile.Count);
    }

    // ---------------------------------------------------------------------------------------------- SONG_PATH_POWER

    public static void Test_V0113FoolC6_SongPathBlocksOnTheFirstChoPlayOnly()
    {
        var cs = NewCombat();
        AddMonster(cs, 500);
        PowerCmd.Apply<DexterityPower>(cs, cs.Player, 1m, cs.Player, null);
        PowerCmd.Apply<SongPathPower>(cs, cs.Player, 5m, cs.Player, null);
        Play(cs, WahBlast.CardId);
        Play(cs, KiRest.CardId);
        Assert.Equal(0, cs.Player.Block, "Wah and Ki do nothing");
        Play(cs, ChoLimbs.CardId);
        Assert.Equal(2 * (5 + 1) + 5, cs.Player.Block, "first Cho: Amount 5, Unpowered (no Dexterity) (SongPathPower.cs:54-57)");
        Play(cs, ChoLimbs.CardId);
        Assert.Equal(12 + 5 + 12, cs.Player.Block, "second Cho: nothing");
        NextPlayerTurn(cs);
        cs.Player.Block = 0;
        var cho = AddToHand(cs, ChoLimbs.CardId);
        cho.BaseReplayCount = 1;
        CardCmd.AutoPlay(cs, cho, null);
        Assert.Equal(12 + 5 + 12, cs.Player.Block, "new turn: the first play triggers, its replay is not the first play");
    }

    // ---------------------------------------------------------------------------------------------- VIOLENT_CHORD_POWER

    public static void Test_V0113FoolC6_ViolentChordHitsAllEnemiesOnTheFirstWahPlay()
    {
        var cs = NewCombat();
        var a = AddMonster(cs, 200);
        var b = AddMonster(cs, 200);
        PowerCmd.Apply<StrengthPower>(cs, cs.Player, 3m, cs.Player, null);
        PowerCmd.Apply<ViolentChordPower>(cs, cs.Player, 9m, cs.Player, null);
        Play(cs, KiRest.CardId);
        Play(cs, ChoLimbs.CardId);
        Assert.Equal(200, a.CurrentHp, "Ki and Cho do nothing");
        Play(cs, WahBlast.CardId);
        // WAH_BLAST 2 x (14 + 3 Strength) after a Ki; VIOLENT_CHORD 9 Unpowered (no Strength) to every hittable enemy
        Assert.Equal(200 - 34 - 9, a.CurrentHp, "ViolentChordPower.cs:57-60");
        Assert.Equal(200 - 34 - 9, b.CurrentHp, "all hittable enemies");
        Play(cs, WahBlast.CardId);
        Assert.Equal(200 - 34 - 9 - 34, a.CurrentHp, "second Wah: nothing");
        // a dead enemy is not hit; the replay of the first Wah of a new turn is not the first play
        NextPlayerTurn(cs);
        b.CurrentHp = 0;
        var wah = AddToHand(cs, WahBlast.CardId);
        wah.BaseReplayCount = 1;
        CardCmd.AutoPlay(cs, wah, null);
        // no Cho / Ki this turn: WAH_BLAST hits once (17); the first play adds 9, the replay does not
        Assert.Equal(200 - 34 - 9 - 34 - 17 - 9 - 17, a.CurrentHp, "first play: 17 + 9, replay: 17");
        Assert.Equal(0, b.CurrentHp, "the dead enemy is not hit");
    }

    // ---------------------------------------------------------------------------------------------- TUNE_POWER / FREE_CARD_POWER

    public static void Test_V0113FoolC6_TuneGivesFreeCardsAtTheEndOfAKiTurn()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var tune = Assert.NotNull(PowerCmd.Apply<TunePower>(cs, cs.Player, 2m, cs.Player, null));
        var players = new List<CreatureState> { cs.Player };
        tune.AfterSideTurnEnd(cs, CombatSide.Player, players);
        Assert.False(cs.Player.HasPower<FreeCardPower>(), "no Ki played: nothing");
        Play(cs, WahBlast.CardId);
        tune.AfterSideTurnEnd(cs, CombatSide.Player, players);
        Assert.False(cs.Player.HasPower<FreeCardPower>(), "a Wah is not a Ki");
        Play(cs, KiRest.CardId);
        tune.AfterSideTurnEnd(cs, CombatSide.Enemy, new List<CreatureState>(cs.Monsters));
        Assert.False(cs.Player.HasPower<FreeCardPower>(), "the enemy side's turn end: nothing (TunePower.cs:55)");
        tune.AfterSideTurnEnd(cs, CombatSide.Player, players);
        var free = Assert.NotNull(cs.Player.GetPower<FreeCardPower>());
        Assert.Equal(2, free.Amount, "FREE_CARD_POWER Amount (TunePower.cs:58)");
        Assert.Equal(cs.Player.CombatId, free.ApplierId, "applier: the owner");
    }

    public static void Test_V0113FoolC6_FreeCardPowerMakesHandCardsFreeAndSpendsOnePerPlay()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 200);
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        var wah = AddToHand(cs, WahBlast.CardId);
        var tune = AddToHand(cs, Tune.CardId);
        var inDraw = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        cs.Player.DrawPile.AddInternal(inDraw);
        PowerCmd.Apply<FreeCardPower>(cs, cs.Player, 2m, cs.Player, null);
        Assert.Equal(0, Cost(cs, strike), "Attack in hand: 0 (FreeCardPower.cs:101-126)");
        Assert.Equal(0, Cost(cs, wah), "cost 2 Attack: 0");
        Assert.Equal(0, Cost(cs, tune), "Power: 0 (every card type)");
        Assert.Equal(1, Cost(cs, inDraw), "not in hand or play: unchanged");
        CardCmd.AutoPlay(cs, strike, m);
        Assert.Equal(1, cs.Player.GetPowerAmount<FreeCardPower>(), "BeforeCardPlayed from the play pile: Decrement (:49-64)");
        Assert.Equal(0, Cost(cs, wah), "still free");
        CardCmd.AutoPlay(cs, wah, null);
        Assert.False(cs.Player.HasPower<FreeCardPower>(), "spent");
        Assert.Equal(2, Cost(cs, tune), "full cost again");
    }

    public static void Test_V0113FoolC6_TuneAndFreeCardThroughTheTurnLoop()
    {
        var cs = CombatLoop.CreateCombat(71UL, Enumerable.Repeat(StrikeIronclad.CardId, 10).ToList(), "V0113_FOOL_C6_LOOP", 0, Spawn(new WaitingMonster(60)));
        var p = cs.Player;
        PowerCmd.Apply<TunePower>(cs, p, 1m, p, null);
        Play(cs, KiRest.CardId);
        CombatLoop.EndPlayerTurn(cs);
        Assert.Equal(1, p.GetPowerAmount<FreeCardPower>(), "the player's side turn end saw this turn's Ki");
        CombatLoop.RunEnemyTurn(cs);
        Assert.Equal(1, p.GetPowerAmount<FreeCardPower>(), "kept through the enemy turn");
        CombatLoop.StartPlayerTurn(cs);
        int energy = p.Energy;
        Assert.True(energy >= 3);
        Assert.Equal(0, Cost(cs, p.Hand.Cards[0]));
        CombatLoop.Step(cs, GameAction.Play(0, 0));
        Assert.Equal(energy, p.Energy, "the free card spent no energy");
        Assert.False(p.HasPower<FreeCardPower>());
        Assert.Equal(1, Cost(cs, p.Hand.Cards[0]), "the next Strike costs 1");
        CombatLoop.EndPlayerTurn(cs);
        Assert.False(p.HasPower<FreeCardPower>(), "no Ki this turn: no new FREE_CARD_POWER");
    }

    // ---------------------------------------------------------------------------------------------- CONDUCTORS_BATON

    public static void Test_V0113FoolC6_ConductorsBatonPowerReducesPoweredAttacksUntilTheOwnersTurn()
    {
        var cs = NewCombat();
        var m = AddMonster(cs);
        var power = Assert.NotNull(PowerCmd.Apply<ConductorsBatonPower>(cs, cs.Player, 1m, cs.Player, null));
        int hp = cs.Player.CurrentHp;
        DamageCmd.Attack(cs, 12).FromMonster(m).Execute();
        Assert.Equal(hp - 9, cs.Player.CurrentHp, "12 x 0.75 (ConductorsBatonPower.cs:97-109)");
        CreatureCmd.Damage(cs, cs.Player, 8m, ValueProp.Unpowered, m);
        Assert.Equal(hp - 9 - 8, cs.Player.CurrentHp, "unpowered damage is not reduced");
        Assert.Equal(1m, power.ModifyDamageMultiplicative(cs.Run, m, 10m, ValueProp.Move, cs.Player, null, null), "other targets: 1");
        power.AfterSideTurnStart(cs, CombatSide.Enemy, new List<CreatureState>(cs.Monsters));
        Assert.True(cs.Player.HasPower<ConductorsBatonPower>(), "the enemy turn start keeps it");
        power.AfterSideTurnStart(cs, CombatSide.Player, new List<CreatureState> { cs.Player });
        Assert.False(cs.Player.HasPower<ConductorsBatonPower>(), "removed at the owner's side turn start (:55-57)");
    }

    public static void Test_V0113FoolC6_ConductorsBatonGivesThePowerOncePerTurnAtThreeMelodies()
    {
        var cs = NewCombat();
        AddMonster(cs, 300);
        var baton = (ConductorsBaton)RelicCmd.Obtain(cs.Run, new ConductorsBaton(), cs.Player);
        Play(cs, WahBlast.CardId);
        Play(cs, WahBlast.CardId);
        Play(cs, ChoLimbs.CardId);
        Assert.False(cs.Player.HasPower<ConductorsBatonPower>(), "two distinct melodies");
        Play(cs, KiRest.CardId);
        Assert.Equal(1, cs.Player.GetPowerAmount<ConductorsBatonPower>(), "MelodiesThisTurn >= 3 (ConductorsBaton.cs:58-62)");
        Assert.True(baton.TriggeredThisTurn);
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        // remove the power: the flag keeps it from coming back this turn
        PowerCmd.Remove(cs, cs.Player.GetPower<ConductorsBatonPower>());
        Play(cs, KiRest.CardId);
        Assert.False(cs.Player.HasPower<ConductorsBatonPower>(), "once per turn");
        // the owner's side turn start clears the flag; the enemy side's does not
        ulong before = StateHasher.Hash(cs);
        baton.BeforeSideTurnStart(cs, CombatSide.Enemy, new List<CreatureState>(cs.Monsters));
        Assert.True(baton.TriggeredThisTurn);
        NextPlayerTurn(cs);
        Assert.False(baton.TriggeredThisTurn);
        Assert.NotEqual(before, StateHasher.Hash(cs));
        Play(cs, KiRest.CardId);
        Play(cs, ChoLimbs.CardId);
        Assert.False(cs.Player.HasPower<ConductorsBatonPower>(), "last turn's melodies do not count");
        Play(cs, WahBlast.CardId);
        Assert.True(cs.Player.HasPower<ConductorsBatonPower>());
        // the combat must be in progress
        cs = NewCombat();
        AddMonster(cs, 300);
        baton = (ConductorsBaton)RelicCmd.Obtain(cs.Run, new ConductorsBaton(), cs.Player);
        Play(cs, WahBlast.CardId);
        Play(cs, ChoLimbs.CardId);
        var ki = AddToHand(cs, KiRest.CardId);
        var play = new CardPlay(cs, ki, null);
        cs.History.AppendCardPlayStarted(cs, play);
        cs.History.AppendCardPlayFinished(cs, play);
        cs.IsInProgress = false;
        baton.AfterCardPlayed(cs, play);
        Assert.False(baton.TriggeredThisTurn, "CombatManager.Instance.IsInProgress (:58)");
    }

    public static void Test_V0113FoolC6_ConductorsBatonThroughTheTurnLoop()
    {
        var cs = CombatLoop.CreateCombat(73UL, Enumerable.Repeat(StrikeIronclad.CardId, 10).ToList(), "V0113_FOOL_C6_LOOP", 0, Spawn(new WaitingMonster(200, bite: 12)));
        var p = cs.Player;
        RelicCmd.Obtain(cs.Run, new ConductorsBaton(), p);
        Play(cs, WahBlast.CardId);
        Play(cs, ChoLimbs.CardId);
        Play(cs, KiRest.CardId);
        Assert.True(p.HasPower<ConductorsBatonPower>());
        p.Block = 0;
        int hp = p.CurrentHp;
        CombatLoop.EndPlayerTurn(cs);
        CombatLoop.RunEnemyTurn(cs);
        Assert.Equal(hp - 9, p.CurrentHp, "the 12 bite is reduced to 9 during the enemy turn");
        Assert.True(p.HasPower<ConductorsBatonPower>(), "still there until the player's side turn starts");
        CombatLoop.StartPlayerTurn(cs);
        Assert.False(p.HasPower<ConductorsBatonPower>(), "removed at the player's side turn start");
    }

    // ---------------------------------------------------------------------------------------------- OCARINA

    public static void Test_V0113FoolC6_OcarinaMelodyCardsComeFromThePoolsInOrder()
    {
        var cs = NewCombat(UnlockProfile.All);
        var list = Ocarina.MelodyCards(Defs(StrikeIronclad.CardId, KiRest.CardId, DefendIronclad.CardId, WahBlast.CardId, ChoLimbs.CardId));
        Assert.SequenceEqual(new[] { KiRest.CardId, WahBlast.CardId, ChoLimbs.CardId }, list.Select(d => d.Id), "the pool cards' order is kept; untagged cards dropped");
        // UnlockedCharacterCards: the unlocked character pools in order, each pool's unlocked cards in order
        var rs = cs.Run;
        var expected = rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113)
            .SelectMany(p => p.GetUnlockedCards(rs.Unlocks, CardPools.MultiplayerConstraintFor(rs))).Select(d => d.Id).ToList();
        Assert.SequenceEqual(expected, Ocarina.UnlockedCharacterCards(rs).Select(d => d.Id));
        Assert.Equal(5, rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113).Count, "Fool locked: five character pools");
        Assert.Equal(0, Ocarina.MelodyCards(Ocarina.UnlockedCharacterCards(rs)).Count, "no melody card outside the Fool pool");
        // The Fool unlocked (the v0.113.0 default since fool/int): six pools, the melody cards are the Fool pool's, in its order.
        var fool = NewCombat(UnlockProfile.AllIncludingFool).Run;
        Assert.Equal(6, fool.Unlocks.CharacterCardPoolsFor(fool.IsV0113).Count);
        var melody = Ocarina.MelodyCards(Ocarina.UnlockedCharacterCards(fool)).Select(d => d.Id).ToList();
        Assert.True(melody.Count > 0 && melody.All(id => ReferenceEquals(CardPools.PoolOf(id), CardPools.Fool)), string.Join(",", melody));
        Assert.SequenceEqual(CardPools.Fool.GetUnlockedCards(fool.Unlocks, CardPools.MultiplayerConstraintFor(fool)).Select(d => d.Id).Where(melody.Contains), melody);
    }

    public static void Test_V0113FoolC6_OcarinaGeneratesOneMelodyCardIntoTheHand()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var ocarina = (Ocarina)RelicCmd.Obtain(cs.Run, new Ocarina(), cs.Player);
        var pools = Defs(StrikeIronclad.CardId, WahBlast.CardId, ChoLimbs.CardId, KiRest.CardId);
        // expected pick: the same call on a clone (GetDistinctForCombat(owner, list, 1, CombatCardGeneration))
        var clone = cs.DeepClone();
        var defs = new[] { WahBlast.CardId, ChoLimbs.CardId, KiRest.CardId }.Select(CardRegistry.Get).ToList();
        string expected = CardFactory.GetDistinctForCombat(clone, clone.Player, defs, 1, clone.Run.Rng.CombatCardGeneration).Single().Id;
        var cards = ocarina.GenerateFrom(cs, pools);
        Assert.Equal(1, cards.Count);
        Assert.Equal(expected, cards[0].Id, "Ocarina.cs:61 CombatCardGeneration draw over the melody list");
        Assert.Equal(1, cs.Player.Hand.Count);
        Assert.True(ReferenceEquals(cards[0], cs.Player.Hand.Cards[0]), "into the hand (:63)");
        Assert.False(cards[0].EnergyCost.HasLocalModifiers, "OCARINA does not make the card free");
        Assert.Equal(cards[0].EnergyCost.Base, Cost(cs, cards[0]));
        // a pool with no melody card: nothing, and no RNG draw
        var before = cs.DeepClone();
        Assert.Equal(0, ocarina.GenerateFrom(cs, Defs(StrikeIronclad.CardId)).Count);
        Assert.Equal(StateHasher.Hash(before), StateHasher.Hash(cs), "an empty list changes nothing (:59 list.Count > 0)");
    }

    public static void Test_V0113FoolC6_OcarinaOnlyOnTurnOneForItsOwner()
    {
        // With the Fool unlocked, UnlockProfile.CharacterCardPoolsFor(v0.113.0) needs the FOOL pool: until batch I that query
        // throws KeyNotFoundException, after batch I it yields melody cards. Either way it shows whether BeforeHandDraw queried.
        var cs = NewCombat(UnlockProfile.AllIncludingFool);
        AddMonster(cs);
        var ocarina = (Ocarina)RelicCmd.Obtain(cs.Run, new Ocarina(), cs.Player);
        cs.Player.TurnNumber = 2;
        ocarina.BeforeHandDraw(cs, cs.Player);
        Assert.Equal(0, cs.Player.Hand.Count, "turn 2: nothing (Ocarina.cs:56 TurnNumber <= 1)");
        var other = new PlayerState(7, StartingDecks.IroncladCharacterId, 80, 80, 3);
        cs.Player.TurnNumber = 1;
        ocarina.BeforeHandDraw(cs, other);
        Assert.Equal(0, cs.Player.Hand.Count, "another player's hand draw: nothing");
        bool queried;
        try
        {
            ocarina.BeforeHandDraw(cs, cs.Player);
            queried = cs.Player.Hand.Count == 1;
        }
        catch (KeyNotFoundException)
        {
            queried = true;
        }
        Assert.True(queried, "turn 1, own draw: the unlocked character pools are queried");

        // with the Fool locked (five pools) turn 1 adds nothing and draws no RNG
        cs = NewCombat(UnlockProfile.All);
        AddMonster(cs);
        ocarina = (Ocarina)RelicCmd.Obtain(cs.Run, new Ocarina(), cs.Player);
        cs.Player.TurnNumber = 1;
        ulong h = StateHasher.Hash(cs);
        ocarina.BeforeHandDraw(cs, cs.Player);
        Assert.Equal(0, cs.Player.Hand.Count);
        Assert.Equal(h, StateHasher.Hash(cs));
    }

    // ---------------------------------------------------------------------------------------------- BOTTLED_SONG

    public static void Test_V0113FoolC6_BottledSongOneFreeCardPerMelodyInWahChoKiOrder()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var potion = Slot(cs, new BottledSong());
        // the pool order puts Ki first; the result order is the tag order Wah, Cho, Ki
        var pools = Defs(KiRest.CardId, StrikeIronclad.CardId, ChoLimbs.CardId, WahBlast.CardId);
        var cards = potion.GenerateFrom(cs, cs.Player, pools);
        Assert.SequenceEqual(new[] { WahBlast.CardId, ChoLimbs.CardId, KiRest.CardId }, cards.Select(c => c.Id), "BottledSong.cs:91-100 per tag");
        Assert.SequenceEqual(cards.Select(c => c.InstanceId), cs.Player.Hand.Cards.Select(c => c.InstanceId), "all to the hand in that order (:102)");
        foreach (var card in cards)
        {
            Assert.Equal(0, Cost(cs, card), $"{card.Id} is free this turn (:98 SetToFreeThisTurn)");
        }
        NextPlayerTurn(cs);
        Assert.Equal(2, Cost(cs, cs.Player.Hand.Cards[0]), "only this turn");
    }

    public static void Test_V0113FoolC6_BottledSongDrawsOncePerTagWithTheGenerationRng()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var potion = Slot(cs, new BottledSong());
        // one card per tag: each tag's pick is its own GetDistinctForCombat call on CombatCardGeneration
        var pools = Defs(WahBlast.CardId, ChoLimbs.CardId, KiRest.CardId);
        var clone = cs.DeepClone();
        var rng = clone.Run.Rng.CombatCardGeneration;
        var expected = new List<string>();
        foreach (var id in new[] { WahBlast.CardId, ChoLimbs.CardId, KiRest.CardId })
        {
            expected.Add(CardFactory.GetDistinctForCombat(clone, clone.Player, new[] { CardRegistry.Get(id) }, 1, rng).First().Id);
        }
        var cards = potion.GenerateFrom(cs, cs.Player, pools);
        Assert.SequenceEqual(expected, cards.Select(c => c.Id));
        Assert.Equal(clone.Run.Rng.CombatCardGeneration.Counter, cs.Run.Rng.CombatCardGeneration.Counter, "three independent draws on CombatCardGeneration");
        // no melody card at all: nothing added
        Assert.Equal(0, potion.GenerateFrom(cs, cs.Player, Defs(StrikeIronclad.CardId)).Count);
        Assert.Equal(3, cs.Player.Hand.Count);
    }

    public static void Test_V0113FoolC6_BottledSongUseWithTheFivePortedPoolsAddsNothing()
    {
        var cs = NewCombat(UnlockProfile.All);
        AddMonster(cs);
        var potion = Slot(cs, new BottledSong());
        Assert.Throws<ArgumentNullException>(() => Slot(cs, new BottledSong()).OnUseWrapper(cs.Run, null), "AssertValidForTargetedPotion");
        potion = Slot(cs, new BottledSong());
        potion.OnUseWrapper(cs.Run, cs.Player);
        Assert.Equal(0, cs.Player.Hand.Count, "Fool locked: the five other pools hold no melody card");
        Assert.True(cs.History.PotionUsedEntries.Any(e => e.PotionId == BottledSong.PotionId), "the use is recorded");
        // The Fool unlocked: one free card per melody tag, Wah, Cho, Ki (BottledSong.cs:91-100), from the Fool pool.
        cs = NewCombat(UnlockProfile.AllIncludingFool);
        AddMonster(cs);
        Slot(cs, new BottledSong()).OnUseWrapper(cs.Run, cs.Player);
        Assert.Equal(3, cs.Player.Hand.Count, "one card per tag");
        Assert.True(cs.Player.Hand.Cards.All(c => ReferenceEquals(CardPools.PoolOf(c.Id), CardPools.Fool)));
    }

    // ---------------------------------------------------------------------------------------------- helpers

    private static int Cost(CombatState cs, CardInstance card) => card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All);

    private static CardInstance AddToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
        return card;
    }

    private static void Play(CombatState cs, string cardId, CreatureState? target = null)
    {
        var card = AddToHand(cs, cardId);
        CardCmd.AutoPlay(cs, card, target);
    }

    private static void FillDrawPile(CombatState cs, int count)
    {
        for (int i = 0; i < count; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        }
    }

    // a new player turn for the history (HistoryStamp.HappenedThisTurn) and the owner's BeforeSideTurnStart listeners
    private static void NextPlayerTurn(CombatState cs)
    {
        cs.RoundNumber++;
        cs.Player.TurnNumber++;
        var participants = new List<CreatureState> { cs.Player };
        foreach (var power in cs.Player.Powers.ToList())
        {
            power.BeforeSideTurnStart(cs, CombatSide.Player, participants);
        }
        foreach (var relic in cs.Player.Relics.ToList())
        {
            relic.BeforeSideTurnStart(cs, CombatSide.Player, participants);
        }
        foreach (var card in cs.Player.Hand.Cards)
        {
            card.EnergyCost.EndOfTurnCleanup();
        }
    }

    // stands in for the unlocked cards of the character pools (the FOOL pool and catalog rows come in batch I, and CardPool
    // resolves its ids through the catalog)
    private static List<CardDef> Defs(params string[] cardIds) => cardIds.Select(CardRegistry.Get).ToList();

    private static T Slot<T>(CombatState cs, T potion) where T : PotionModel
    {
        potion.AttachTo(cs.Player);
        cs.Player.PotionSlots[0] = potion;
        return potion;
    }

    private static CombatState NewCombat(UnlockProfile? unlocks = null)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, StartingDecks.IroncladStartingHp, StartingDecks.IroncladStartingHp, StartingDecks.IroncladMaxEnergy);
        player.Energy = 3;
        var run = RunState.CreateStandalone(player, new RunRngSet(new Rng(5UL)), 0, unlocks);
        var cs = new CombatState(run, player, "V0113_FOOL_C6");
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), IdleDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C6_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private static Action<CombatState> Spawn(MonsterDef def) => cs =>
    {
        int hp = def.MaxInitialHp(cs);
        cs.Monsters.Add(new MonsterState(cs.AllocateCreatureId(), def, hp, hp, null, null));
    };

    private sealed class IdleMonster : MonsterDef
    {
        public IdleMonster()
            : base("V0113_FOOL_C6_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    private sealed class WaitingMonster : MonsterDef
    {
        private readonly int _hp;
        private readonly int _bite;

        public WaitingMonster(int hp, int bite = 0)
            : base("V0113_FOOL_C6_LOOP_DUMMY")
        {
            _hp = hp;
            _bite = bite;
        }

        public override int MinInitialHp(CombatState cs) => _hp;

        public override int MaxInitialHp(CombatState cs) => _hp;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self)
        {
            int damage = _bite;
            MoveStateDef move = damage > 0
                ? new MoveStateDef("C6_BITE", (c, s, _) => DamageCmd.Attack(c, damage).FromMonster(s).Execute(), new SingleAttackIntent(damage)) { FollowUpStateId = "C6_BITE" }
                : new MoveStateDef("C6_WAIT", static (_, _, _) => { }) { FollowUpStateId = "C6_WAIT" };
            return new MonsterMoveStateMachineDef(new AiStateDef[] { move }, move);
        }
    }
}
