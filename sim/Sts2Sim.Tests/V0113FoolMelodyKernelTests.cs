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
/// Fool kernel, melody owner (K9-K13, K14 check) and the three example cards WAH_BLAST, CHO_LIMBS, KI_REST.
/// Citations: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.* (Commands/MelodyCmd.cs, Localization.DynamicVars/HitCountVar.cs,
/// CalculatedHitCountVar.cs, Models/CardModel.cs, Commands/CardPileCmd.cs, Entities.Cards/TarotCards.cs).
/// </summary>
public static class V0113FoolMelodyKernelTests
{
    private static readonly DummyMonster DummyMonsterDef = new();

    // ---------------------------------------------------------------------------------------------- K9 MelodyCmd

    public static void Test_V0113FoolMelody_NothingPlayedMeansNoMelody()
    {
        var cs = NewCombat();
        AddMonster(cs);
        Assert.False(MelodyCmd.PlayedWahThisTurn(cs, cs.Player));
        Assert.False(MelodyCmd.PlayedChoThisTurn(cs, cs.Player));
        Assert.False(MelodyCmd.PlayedKiThisTurn(cs, cs.Player));
        Assert.Equal(0, MelodyCmd.MelodiesThisTurn(cs, cs.Player));
        Assert.Equal(0, MelodyCmd.MelodyCardsPlayedThisTurn(cs, cs.Player));
        // an untagged card is no melody
        AutoPlayFromHand(cs, StrikeIronclad.CardId, cs.Monsters[0]);
        Assert.Equal(0, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "a Strike is not a melody");
        Assert.Equal(0, MelodyCmd.MelodyCardsPlayedThisTurn(cs, cs.Player));
    }

    public static void Test_V0113FoolMelody_PlayedTagsAndCounts()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.True(MelodyCmd.PlayedWahThisTurn(cs, cs.Player), "a finished Wah play");
        Assert.False(MelodyCmd.PlayedChoThisTurn(cs, cs.Player));
        Assert.False(MelodyCmd.PlayedKiThisTurn(cs, cs.Player));
        Assert.Equal(1, MelodyCmd.MelodiesThisTurn(cs, cs.Player));
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.Equal(1, MelodyCmd.MelodiesThisTurn(cs, cs.Player), "MelodiesThisTurn counts distinct tags (MelodyCmd.cs:135-141)");
        Assert.Equal(2, MelodyCmd.MelodyCardsPlayedThisTurn(cs, cs.Player), "MelodyCardsPlayedThisTurn counts plays (:143-146)");
        AutoPlayFromHand(cs, KiRest.CardId, null);
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        Assert.Equal(3, MelodyCmd.MelodiesThisTurn(cs, cs.Player));
        Assert.Equal(4, MelodyCmd.MelodyCardsPlayedThisTurn(cs, cs.Player));
    }

    public static void Test_V0113FoolMelody_OnlyFinishedPlaysCountAndOnlyThisTurn()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var wah = AddToHand(cs, WahBlast.CardId);
        var play = new CardPlay(cs, wah, null);
        cs.History.AppendCardPlayStarted(cs, play);
        Assert.False(MelodyCmd.PlayedWahThisTurn(cs, cs.Player), "a started, unfinished play does not count (CardPlaysFinished, :115-123)");
        Assert.True(MelodyCmd.IsFirstPlayThisTurn(cs, play, CardTag.Wah), "but it is the first started Wah play");
        cs.History.AppendCardPlayFinished(cs, play);
        Assert.True(MelodyCmd.PlayedWahThisTurn(cs, cs.Player));
        // next player turn: the entries no longer happened this turn (HistoryStamp.HappenedThisTurn)
        cs.RoundNumber++;
        cs.Player.TurnNumber++;
        Assert.False(MelodyCmd.PlayedWahThisTurn(cs, cs.Player), "last turn's Wah does not count");
        Assert.False(MelodyCmd.IsFirstPlayThisTurn(cs, play, CardTag.Wah), "last turn's play is not this turn's first");
        Assert.Equal(0, MelodyCmd.MelodiesThisTurn(cs, cs.Player));
    }

    public static void Test_V0113FoolMelody_IsFirstPlayThisTurnNeverForAReplay()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var wah = AddToHand(cs, WahBlast.CardId);
        // the play loop builds one CardPlay per play index (CardModel.cs OnPlayWrapper), so a replay is another CardPlay
        var first = new CardPlay(cs, wah, null) { PlayIndex = 0, PlayCount = 2 };
        var replay = new CardPlay(cs, wah, null) { PlayIndex = 1, PlayCount = 2 };
        cs.History.AppendCardPlayStarted(cs, first);
        cs.History.AppendCardPlayFinished(cs, first);
        cs.History.AppendCardPlayStarted(cs, replay);
        Assert.True(MelodyCmd.IsFirstPlayThisTurn(cs, first, CardTag.Wah));
        Assert.False(MelodyCmd.IsFirstPlayThisTurn(cs, replay, CardTag.Wah), "a replay is never the first play");
        Assert.False(MelodyCmd.IsFirstPlayThisTurn(cs, first, CardTag.Ki), "no Ki play started this turn");
        Assert.Equal(2, MelodyCmd.StartedPlaysThisTurn(cs, cs.Player, CardTag.Wah));
        // a later Ki card is the first Ki play although it is not the first play
        var ki = AddToHand(cs, KiRest.CardId);
        var kiPlay = new CardPlay(cs, ki, null);
        cs.History.AppendCardPlayStarted(cs, kiPlay);
        Assert.True(MelodyCmd.IsFirstPlayThisTurn(cs, kiPlay, CardTag.Ki));
        Assert.False(MelodyCmd.IsFirstPlayThisTurn(cs, kiPlay, CardTag.Wah), "the first Wah play was another play");
    }

    public static void Test_V0113FoolMelody_RealReplayWritesTwoStartedPlaysAndCounts()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var wah = AddToHand(cs, WahBlast.CardId);
        wah.BaseReplayCount = 1;
        CardCmd.AutoPlay(cs, wah, null);
        Assert.Equal(2, MelodyCmd.StartedPlaysThisTurn(cs, cs.Player, CardTag.Wah), "the replay is its own started play");
        var started = cs.History.CardPlaysStarted;
        Assert.NotEqual(started[0].CardPlay.PlayId, started[1].CardPlay.PlayId, "distinct plays");
        Assert.Equal(2, MelodyCmd.MelodyCardsPlayedThisTurn(cs, cs.Player), "replays count as melody plays");
        // an autoplay counts as well (it is a finished play)
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.True(MelodyCmd.PlayedKiThisTurn(cs, cs.Player));
    }

    public static void Test_V0113FoolMelody_NonSongTagThrows()
    {
        var cs = NewCombat();
        var wah = AddToHand(cs, WahBlast.CardId);
        Assert.Throws<InvalidOperationException>(() => MelodyCmd.PlayedThisTurn(cs, cs.Player, CardTag.Strike), "MelodyCmd.cs:118-121");
        Assert.Throws<InvalidOperationException>(() => MelodyCmd.IsFirstPlayThisTurn(cs, new CardPlay(cs, wah, null), CardTag.Shoot), "MelodyCmd.cs:128-131");
    }

    public static void Test_V0113FoolMelody_StateClonesAndHashesWithTheHistory()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone), "clone hash");
        Assert.True(MelodyCmd.PlayedWahThisTurn(clone, clone.Player), "the clone sees the Wah");
        AutoPlayFromHand(clone, KiRest.CardId, null);
        Assert.True(MelodyCmd.PlayedKiThisTurn(clone, clone.Player));
        Assert.False(MelodyCmd.PlayedKiThisTurn(cs, cs.Player), "the original is independent of the clone");
        Assert.NotEqual(StateHasher.Hash(cs), StateHasher.Hash(clone));
    }

    // ---------------------------------------------------------------------------------------------- example cards

    public static void Test_V0113FoolMelody_ExampleCardDefsFollowTheDecompile()
    {
        var defs = new CardDef[] { new WahBlast(), new ChoLimbs(), new KiRest() };
        foreach (var def in defs)
        {
            Assert.True(CardRegistry.TryGet(def.Id, out _), $"{def.Id} is registered");
            Assert.False(GameVersions.IsIncluded(def.GetType(), GameVersions.V0111), $"{def.Id} stays out of the 0.111.0 registry");
            Assert.True(GameVersions.IsIncluded(def.GetType(), "0.113.0"));
            Assert.Equal(def.Id, DeterministicHash.Slugify(def.GetType().Name), $"{def.Id} slug");
            Assert.True(MelodyCmd.IsMelodyCard(def), $"{def.Id} is a melody card");
        }
        var wah = new CardInstance(new WahBlast(), 1);
        Assert.Equal(2, wah.EnergyCost.Base, "WahBlast.cs:157 cost 2");
        Assert.Equal(TargetType.AllEnemies, wah.TargetType);
        Assert.SequenceEqual(new[] { CardTag.Wah }, wah.Def.CanonicalTags, "WahBlast.cs:122");
        Assert.Equal(14m, wah.Vars.Damage.BaseValue, "WahBlast.cs:140");
        wah.Upgrade();
        Assert.Equal(18m, wah.Vars.Damage.BaseValue, "WahBlast.cs:178 +4");

        var cho = new CardInstance(new ChoLimbs(), 2);
        Assert.Equal(2, cho.EnergyCost.Base, "ChoLimbs.cs:187 cost 2");
        Assert.Equal(CardType.Skill, cho.Type);
        Assert.SequenceEqual(new[] { CardTag.Cho }, cho.Def.CanonicalTags, "ChoLimbs.cs:154");
        Assert.True(cho.Def.GainsBlock);
        Assert.Equal(5m, cho.Vars.Block.BaseValue, "ChoLimbs.cs:170");
        cho.Upgrade();
        Assert.Equal(7m, cho.Vars.Block.BaseValue, "ChoLimbs.cs:226 +2");

        var ki = new CardInstance(new KiRest(), 3);
        Assert.Equal(2, ki.EnergyCost.Base, "KiRest.cs:212 cost 2");
        Assert.SequenceEqual(new[] { CardTag.Ki }, ki.Def.CanonicalTags, "KiRest.cs:167");
        Assert.Equal(5m, ki.Vars.Energy.BaseValue, "KiRest.cs:187");
        ki.Upgrade();
        Assert.Equal(6m, ki.Vars.Energy.BaseValue, "KiRest.cs:232 +1");
    }

    public static void Test_V0113FoolMelody_WahBlastHitsTwiceAfterChoOrKi()
    {
        // alone and after another Wah: one hit
        var cs = NewCombat();
        var a = AddMonster(cs);
        var b = AddMonster(cs);
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.Equal(26, a.CurrentHp, "one hit of 14 (no Cho / Ki this turn; the Wah play itself never counts)");
        Assert.Equal(26, b.CurrentHp, "all enemies");
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.Equal(12, a.CurrentHp, "a Wah does not make it hit twice");

        // after a Ki card: two hits
        cs = NewCombat();
        a = AddMonster(cs);
        AutoPlayFromHand(cs, KiRest.CardId, null);
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.Equal(12, a.CurrentHp, "2 x 14 after a Ki (WahBlast.cs:144-154)");

        // after a Cho card: two hits
        cs = NewCombat();
        a = AddMonster(cs);
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.Equal(12, a.CurrentHp, "2 x 14 after a Cho");
    }

    public static void Test_V0113FoolMelody_ChoLimbsCostsTwoLessAfterWahOrKiAndBlocksTwice()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var cho = AddToHand(cs, ChoLimbs.CardId);
        Assert.Equal(2, Cost(cs, cho), "no melody: cost 2");
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        Assert.Equal(10, cs.Player.Block, "5 block twice (ChoLimbs.cs:99)");
        Assert.Equal(2, Cost(cs, cho), "a Cho does not discount it");
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        Assert.Equal(0, Cost(cs, cho), "after a Wah: 2 - 2 (ChoLimbs.cs:191-208)");

        cs = NewCombat();
        AddMonster(cs);
        cho = AddToHand(cs, ChoLimbs.CardId);
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.Equal(0, Cost(cs, cho), "after a Ki: 0");
        // the discount reads only this card: another ChoLimbs is discounted by its own listener, a Strike not at all
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        Assert.Equal(1, Cost(cs, strike), "other cards keep their cost");
        // a zero cost is left alone (originalCost <= 0 returns false), and the floor is 0
        cho.EnergyCost.SetThisTurnOrUntilPlayed(1);
        Assert.Equal(0, Cost(cs, cho), "max(0, 1 - 2)");
        // a clone's listener reads the clone's history
        var clone = cs.DeepClone();
        var cloneCho = clone.Player.Hand.Cards[0];
        Assert.Equal(cho.Id, cloneCho.Id);
        Assert.Equal(0, Cost(clone, cloneCho), "the clone keeps the discount");
    }

    public static void Test_V0113FoolMelody_KiRestRetainsTheHandOnlyAfterWahOrCho()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.Equal(5, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "ENERGY_NEXT_TURN 5 (KiRest.cs:111)");
        Assert.False(cs.Player.HasPower<RetainHandPower>(), "no Wah / Cho: no RETAIN_HAND");
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.False(cs.Player.HasPower<RetainHandPower>(), "a Ki does not count for KI_REST");

        cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.True(cs.Player.HasPower<RetainHandPower>(), "after a Wah: RETAIN_HAND (KiRest.cs:133-135)");

        cs = NewCombat();
        AddMonster(cs);
        AutoPlayFromHand(cs, ChoLimbs.CardId, null);
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.True(cs.Player.HasPower<RetainHandPower>(), "after a Cho: RETAIN_HAND");
    }

    // ---------------------------------------------------------------------------------------------- K10 hit-count vars

    public static void Test_V0113FoolMelody_HitCountVarKeyPreviewAndOrder()
    {
        Assert.Equal("HitCount", HitCountVar.DefaultName, "HitCountVar.cs:11");
        Assert.Equal(CardInstance.HitCountGameKey, DynamicVarSet.HitCountName);
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(new HitsCard(), cs.Player);
        Assert.Equal(2, card.Vars.HitCount.IntValue);
        Assert.Equal(2, PlayerView.HitCount(card), "the encoder's hits column reads the HitCountVar");
        // not in a combat pile: the base hits (CardModel.CombatState == null)
        RelicCmd.Obtain(cs.Run, new Thumbscrew(), cs.Player);
        Assert.Equal(2m, CardPreview.Hits(cs, card, null), "outside the combat piles no hooks run");
        cs.Player.Hand.AddInternal(card);
        Assert.Equal(3m, CardPreview.Hits(cs, card, null), "in hand: Hook.ModifyAttackHitCount (Thumbscrew +1)");
        Assert.Equal(2m, card.Vars.HitCount.PreviewValue(cs, card, runGlobalHooks: false), "runGlobalHooks false: base");
        Assert.Equal(2, PlayerView.HitCount(card), "the unhooked count is unchanged");
        // the shuffle-order comparator orders by the game key with no Repeat mapping (CardModel.cs:3934-3951)
        var low = cs.CreateCard(new HitsCard(), cs.Player);
        var high = cs.CreateCard(new HitsCard(), cs.Player);
        high.Vars.HitCount.BaseValue = 4m;
        Assert.True(low.CompareTo(high, v0113: true, cs: null) < 0, "HitCount 2 sorts before 4");
        Assert.True(high.CompareTo(low, v0113: true, cs: null) > 0);
        Assert.Equal(0, low.CompareTo(high, v0113: false, cs: null), "v0.111.0 order stops at id and upgrade");
        // no v0.111.0-era card carries a HitCountVar: the RepeatVar mapping is untouched
        Assert.Equal(11, CardInstance.RepeatVarIsGameHitCount.Count);
        foreach (var id in CardRegistry.AllIds)
        {
            var def = CardRegistry.Get(id);
            if (GameVersions.IsIncluded(def.GetType(), GameVersions.V0111))
            {
                foreach (var v in def.CreateVars().All)
                {
                    Assert.False(v is HitCountVar or CalculatedHitCountVar, $"{id}: a v0.111.0 card carries a {v.GetType().Name}");
                }
            }
        }
    }

    public static void Test_V0113FoolMelody_CalculatedHitCountVarPreview()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(new CalculatedHitsCard(), cs.Player);
        cs.Player.Hand.AddInternal(card);
        var calculated = (CalculatedHitCountVar)card.Vars[CalculatedHitsCard.Key];
        // 1 + 1 x (melodies this turn)
        Assert.Equal(1m, calculated.Calculate(cs, card, null));
        Assert.Equal(1m, CardPreview.Hits(cs, card, null), "1 hit, Thumbscrew-free");
        AutoPlayFromHand(cs, WahBlast.CardId, null);
        AutoPlayFromHand(cs, KiRest.CardId, null);
        Assert.Equal(3m, CardPreview.Hits(cs, card, null), "1 + 2 melodies");
        RelicCmd.Obtain(cs.Run, new Thumbscrew(), cs.Player);
        Assert.Equal(4m, CardPreview.Hits(cs, card, null), "the hooks see the calculated count (CalculatedHitCountVar.cs:14-17)");
        Assert.Equal(3m, calculated.PreviewValue(cs, card, null, runGlobalHooks: false));
        // a card without either var has no hit preview
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        Assert.Null(CardPreview.Hits(cs, strike, null));
    }

    // ---------------------------------------------------------------------------------------------- K11 TransformIntoAfterPlay

    public static void Test_V0113FoolMelody_TransformIntoAfterPlayAfterTheLastPlay()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(new TransformCard(TransformCard.Mode.LastInSeries), cs.Player);
        cs.Player.Hand.AddInternal(card);
        card.BaseReplayCount = 1;
        var log = TransformCard.Log = new List<string>();
        CardCmd.AutoPlay(cs, card, null);
        Assert.SequenceEqual(new[] { "play 0", "after 0 inPlay=True", "play 1", "after 1 inPlay=True" }, log,
            "both plays run; AfterCardPlayed fires before the transform (CardModel.cs:2131-2149)");
        Assert.False(cs.Player.PlayPile.Contains(card), "the original left the play pile");
        Assert.True(card.HasBeenRemovedFromState, "the original is removed from the state");
        Assert.Null(card.TransformIntoAfterPlay, "the field is cleared after the transform");
        Assert.Equal(1, cs.Player.DiscardPile.Count, "the replacement goes to the result pile");
        Assert.Equal(StrikeIronclad.CardId, cs.Player.DiscardPile.Cards[0].Id);
        Assert.Equal(2, cs.History.CardPlaysFinished.Count);
        Assert.Equal(0, cs.Player.PlayPile.Count);
    }

    public static void Test_V0113FoolMelody_TransformIntoAfterPlayStopsTheRemainingPlays()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(new TransformCard(TransformCard.Mode.Always), cs.Player);
        cs.Player.Hand.AddInternal(card);
        card.BaseReplayCount = 2;
        var log = TransformCard.Log = new List<string>();
        CardCmd.AutoPlay(cs, card, null);
        Assert.SequenceEqual(new[] { "play 0", "after 0 inPlay=True" }, log, "the remaining 2 plays are skipped (break, CardModel.cs:2147)");
        Assert.Equal(1, cs.History.CardPlaysStarted.Count);
        Assert.Equal(StrikeIronclad.CardId, cs.Player.DiscardPile.Cards[0].Id);
    }

    public static void Test_V0113FoolMelody_TransformIntoAfterPlayResultPileFollowsTheOriginal()
    {
        // MOURNING_BLOW's result pile is the hand; the replacement lands there (the result location is the original's)
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(new TransformCard(TransformCard.Mode.Always, toHand: true), cs.Player);
        cs.Player.Hand.AddInternal(card);
        TransformCard.Log = new List<string>();
        CardCmd.AutoPlay(cs, card, null);
        Assert.Equal(1, cs.Player.Hand.Count);
        Assert.Equal(StrikeIronclad.CardId, cs.Player.Hand.Cards[0].Id, "the Strike replacement is in the hand");
        Assert.Equal(0, cs.Player.DiscardPile.Count);
    }

    public static void Test_V0113FoolMelody_TransformIntoAfterPlaySetOutsideOnPlayIsIgnored()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var card = cs.CreateCard(new TransformCard(TransformCard.Mode.Never), cs.Player);
        cs.Player.Hand.AddInternal(card);
        card.TransformIntoAfterPlay = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        TransformCard.Log = new List<string>();
        ulong before = StateHasher.Hash(cs);
        var clone = cs.DeepClone();
        Assert.Equal(before, StateHasher.Hash(clone), "the transient field is not hashed");
        Assert.Null(clone.Player.Hand.Cards[0].TransformIntoAfterPlay, "a clone starts without it (CardModel.cs:3056)");
        Assert.NotNull(card.TransformIntoAfterPlay, "the clone does not touch the original");
        CardCmd.AutoPlay(cs, card, null);
        Assert.Null(card.TransformIntoAfterPlay, "cleared before the play loop (CardModel.cs:1055-1059)");
        Assert.True(cs.Player.DiscardPile.Contains(card), "no transform: the card itself goes to the discard pile");
        Assert.False(card.HasBeenRemovedFromState);
    }

    // ---------------------------------------------------------------------------------------------- K12 autoplay modification

    public static void Test_V0113FoolMelody_AutoPlayFromDrawPileModifiesBeforePlay()
    {
        var cs = NewCombat();
        var monster = AddMonster(cs, 100);
        var top = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        var second = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        var third = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        cs.Player.DrawPile.AddInternal(top);
        cs.Player.DrawPile.AddInternal(second);
        cs.Player.DrawPile.AddInternal(third);
        var seen = new List<(int Id, PileType Pile)>();
        CardPileCmd.AutoPlayFromDrawPile(cs, cs.Player, 2, CardPilePosition.Top, forceExhaust: false, c =>
        {
            seen.Add((c.InstanceId, c.GetPileType(cs)));
            c.Upgrade();
        });
        Assert.Equal(2, seen.Count, "called once per picked card");
        Assert.Equal((top.InstanceId, PileType.Draw), seen[0], "called on the picked card while it is still in the draw pile (CardPileCmd.cs:1178-1180)");
        Assert.Equal((second.InstanceId, PileType.Draw), seen[1], "both cards are picked (and modified) before either is played");
        Assert.Equal(100 - 9 - 9, monster.CurrentHp, "both Strikes played upgraded (9 damage each)");
        Assert.True(cs.Player.DrawPile.Contains(third), "the third card is not touched");
        Assert.Equal(0, third.UpgradeLevel);

        // the 5-argument overload is unchanged: no modification
        cs.Player.DrawPile.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player), 0);
        CardPileCmd.AutoPlayFromDrawPile(cs, cs.Player, 1, CardPilePosition.Top, false);
        Assert.Equal(100 - 9 - 9 - 6, monster.CurrentHp, "an unmodified Strike deals 6");
    }

    // ---------------------------------------------------------------------------------------------- K13 tarots

    public static void Test_V0113FoolMelody_TarotCardsInGameOrder()
    {
        Assert.SequenceEqual(new[]
        {
            "JUDGEMENT", "THE_FOOL", "THE_HIGH_PRIESTESS", "THE_EMPEROR", "THE_EMPRESS", "THE_HANGED_MAN", "THE_HIEROPHANT",
            "THE_CHARIOT", "JUSTICE", "THE_MAGICIAN", "THE_MOON", "THE_TOWER", "STRENGTH", "DEATH", "TEMPERANCE", "THE_DEVIL",
            "THE_HERMIT", "THE_LOVERS", "THE_STAR", "THE_SUN", "THE_WORLD", "WHEEL_OF_FORTUNE",
        }, TarotCards.Ids, "TarotCards.cs:16-60");
        Assert.Equal(22, TarotCards.Ids.Distinct().Count());
        // every tarot class name slugs to its id (ModelDb ids are slugs of the class names)
        foreach (var className in new[] { "Judgement", "TheFool", "TheHighPriestess", "TheEmperor", "TheEmpress", "TheHangedMan", "TheHierophant",
            "TheChariot", "Justice", "TheMagician", "TheMoon", "TheTower", "Strength", "Death", "Temperance", "TheDevil", "TheHermit", "TheLovers",
            "TheStar", "TheSun", "TheWorld", "WheelOfFortune" })
        {
            Assert.True(TarotCards.Ids.Contains(DeterministicHash.Slugify(className)), className);
        }
        bool allPorted = TarotCards.Ids.All(id => CardRegistry.TryGet(id, out _));
        if (allPorted)
        {
            var all = TarotCards.All;
            Assert.SequenceEqual(TarotCards.Ids, all.Select(d => d.Id));
            foreach (var def in all)
            {
                Assert.Equal(CardRarity.Token, def.Rarity, $"{def.Id} is a token");
            }
        }
        else
        {
            Assert.Throws<KeyNotFoundException>(() => _ = TarotCards.All, "a partial list is never returned");
        }
    }

    public static void Test_V0113FoolMelody_IsAllowedInRun()
    {
        var cs = NewCombat();
        var rs = cs.Run;
        Assert.Equal(1, rs.Players.Count);
        Assert.True(TarotCards.IsAllowedInRun(new ConstraintCard(CardMultiplayerConstraint.None), rs));
        Assert.True(TarotCards.IsAllowedInRun(new ConstraintCard(CardMultiplayerConstraint.SingleplayerOnly), rs), "alone a SingleplayerOnly card is allowed");
        Assert.False(TarotCards.IsAllowedInRun(new ConstraintCard(CardMultiplayerConstraint.MultiplayerOnly), rs), "CardModel.cs:2873-2876");
    }

    // ---------------------------------------------------------------------------------------------- K14 extra turn

    public static void Test_V0113FoolMelody_ExtraTurnPowerWithoutApplier()
    {
        // THE_HANGED_MAN applies EXTRA_TURN_POWER 1 (Models.Cards/TheHangedMan.cs); the power never reads its applier
        var cs = NewCombat();
        AddMonster(cs);
        var power = Assert.NotNull(PowerCmd.Apply<ExtraTurnPower>(cs, cs.Player, 1m, null, null));
        Assert.True(power.ShouldTakeExtraTurn(cs, cs.Player));
        power.AfterTakingExtraTurn(cs, cs.Player);
        Assert.False(cs.Player.HasPower<ExtraTurnPower>());
    }

    // ---------------------------------------------------------------------------------------------- v0.111.0 unchanged

    public static void Test_V0113FoolMelody_PlayFlowHashUnchangedWithoutFoolContent()
    {
        // a play with no Fool content writes no new state: the hash of a state after a plain play matches the hash of the
        // same state built by hand through the unchanged primitives (same piles, history, energy, damage)
        var cs = NewCombat();
        var m = AddMonster(cs);
        var strike = AddToHand(cs, StrikeIronclad.CardId);
        strike.BaseReplayCount = 1;
        CardCmd.AutoPlay(cs, strike, m);
        Assert.True(cs.Player.DiscardPile.Contains(strike), "both plays then the discard pile");
        Assert.Equal(40 - 12, m.CurrentHp);
        Assert.Equal(2, cs.History.CardPlaysFinished.Count);
        Assert.False(strike.HasBeenRemovedFromState);
        Assert.Null(strike.TransformIntoAfterPlay);
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
    }

    // ---------------------------------------------------------------------------------------------- helpers

    private static int Cost(CombatState cs, CardInstance card) => card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All);

    private static CardInstance AddToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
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
        var cs = new CombatState(player, "V0113_FOOL_MELODY", 0, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyMonsterDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_MELODY_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class DummyMonster : MonsterDef
    {
        public DummyMonster()
            : base("V0113_FOOL_MELODY_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    private sealed class HitsCard : CardDef
    {
        public HitsCard()
            : base("V0113_FOOL_MELODY_HITS", 1, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
        {
        }

        protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[] { new DamageVar(3m, ValueProp.Move), new HitCountVar(2) };

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    private sealed class CalculatedHitsCard : CardDef
    {
        public const string Key = "CalculatedHits";

        private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> Melodies = static (cs, card, _) => MelodyCmd.MelodiesThisTurn(cs, card.Owner);

        public CalculatedHitsCard()
            : base("V0113_FOOL_MELODY_CALC_HITS", 0, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
        {
        }

        protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
        {
            new DamageVar(4m, ValueProp.Move),
            new CalculationBaseVar(1m),
            new CalculationExtraVar(1m),
            new CalculatedHitCountVar(Key).WithMultiplier(Melodies)
        };

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    private sealed class ConstraintCard : CardDef
    {
        private readonly CardMultiplayerConstraint _constraint;

        public ConstraintCard(CardMultiplayerConstraint constraint)
            : base("V0113_FOOL_MELODY_CONSTRAINT", 0, CardType.Skill, CardRarity.Token, TargetType.Self)
        {
            _constraint = constraint;
        }

        public override CardMultiplayerConstraint MultiplayerConstraint => _constraint;

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    // Sets TransformIntoAfterPlay to a new Strike (as MOURNING_BLOW sets a new SADNESS) and logs its plays and what its own
    // AfterCardPlayed listener sees.
    private sealed class TransformCard : CardDef
    {
        public enum Mode { Never, LastInSeries, Always }

        public static List<string> Log = new();

        private readonly Mode _mode;
        private readonly bool _toHand;

        public TransformCard(Mode mode, bool toHand = false)
            : base("V0113_FOOL_MELODY_TRANSFORM", 0, CardType.Skill, CardRarity.Common, TargetType.Self)
        {
            _mode = mode;
            _toHand = toHand;
        }

        public override AbstractModel? CreateListener(CardInstance card) => new Listener(card);

        public override CardLocation GetResultLocationForCardPlay(CombatState cs, CardInstance card)
        {
            var location = base.GetResultLocationForCardPlay(cs, card);
            return _toHand && location.PileType == PileType.Discard ? location with { PileType = PileType.Hand } : location;
        }

        public override void OnPlay(CombatState cs, CardPlay play)
        {
            Log.Add($"play {play.PlayIndex}");
            if (_mode == Mode.Always || (_mode == Mode.LastInSeries && play.PlayIndex == play.PlayCount - 1))
            {
                play.Card.TransformIntoAfterPlay = cs.CreateCard(StrikeIronclad.CardId, play.Card.Owner);
            }
        }

        private sealed class Listener : CardListener
        {
            public Listener(CardInstance card)
                : base(card)
            {
            }

            public override AbstractModel CloneFor(CardInstance newOwner) => new Listener(newOwner);

            public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
            {
                if (ReferenceEquals(cardPlay.Card, Card))
                {
                    Log.Add($"after {cardPlay.PlayIndex} inPlay={cs.Player.PlayPile.Contains(Card)}");
                }
            }
        }
    }
}
