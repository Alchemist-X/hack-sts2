using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Potions;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Core.Unlocks;

namespace Sts2Sim.Tests;

// The Fool skeleton (batch I of night/fool/PLAN.md): the character (v0.113.0 Models.Characters/Fool.cs), the Fool card, relic
// and potion pools in the game's order with their FOOL2..FOOL7 epoch gates, the catalog rows, the unlock profile (Fool runs
// accepted, the default profile still Fool-locked) and the save registry row of SHOW_OFF. Values below are read from the
// v0.113.0 decompile; none of this was checked against the running game.
public static class V0113FoolSkeletonTests
{
    private static readonly string[] FoolDeck =
    {
        "STRIKE_FOOL", "STRIKE_FOOL", "STRIKE_FOOL", "STRIKE_FOOL", "STRIKE_FOOL",
        "DEFEND_FOOL", "DEFEND_FOOL", "DEFEND_FOOL", "DEFEND_FOOL", "FOOLISH_SHOT"
    };

    // v0.113.0 Models.CardPools/FoolCardPool.cs:29-118 (GenerateAllCards), the game's order
    private static readonly string[] FoolPoolOrder =
    {
        "ALL_IS_WELL", "ANGUISH", "ARCHERY", "ARROW_STAB", "BLOSSOM_SHOT", "BLOT_OUT_THE_SKY", "BOUNCE", "BOW_SMACK", "BRACE",
        "BRIGHTEN_UP", "CHO_BARBS", "CHO_CHORUS", "CHO_FIRM", "CHO_KI", "CHO_LIMBS", "CHO_READY", "CODA", "COMPOST",
        "COVERING_FIRE", "DEEP_STRETCH", "DEFEND_FOOL", "DISLIKE_YOU", "DIVINE_SHOT", "ECSTASY", "ENCORE", "ENNUI", "ENRAPTURE",
        "ENSEMBLE", "EPIC_RETRIEVAL", "EXPLOSIVE_ARROWS", "FLORESCENCE", "GROWTH", "HARMONIC_SHIELD", "HEAVY_SHOT",
        "HIDDEN_ROOTS", "HOBBLING_SHOT", "HONING", "JEST", "KI_CHANT", "KI_HOP", "KI_REST", "KI_VERSE", "KI_WHIP", "LOCKED_IN",
        "FOOLISH_SHOT", "LOST_LUTE", "LULLABY", "MELODIC_SHOT", "MOTIF", "MOURNING_BLOW", "MYTHIC_FORM", "NAIL", "NOCK",
        "PUNCH_OF_JOY", "QUICK_SHOT", "QUIETUS", "QUIVER", "RAIN_SHOT", "RAPID_SHOT", "RECALL", "REPEAT_SHOT", "RHYTHM_STRIKE",
        "RUMMAGE", "SELF_DEPRECATE", "SERRATED_ARROWS", "SHOW_OFF", "SIMPLETON", "SKY_SHOT", "SONG_PATH", "SORROWFUL_STRIKE",
        "STEADY_CADENCE", "STRIKE_FOOL", "TIMBER", "TRICK_SHOT", "TUNE", "UPROOT", "VIOLENT_CHORD", "VITRIOL", "WAH_BLAST",
        "WAH_CHO", "WAH_CHO_KI", "WAH_HAMMER", "WAH_KI", "WAH_SYMPHONY", "WAH_SWEEP", "WAH_TOUCH", "WHISTLING_ARROWS", "WREST",
        "YAH", "YOGA"
    };

    // Models.Cards/{Compost,CoveringFire,Enrapture,Ensemble,SelfDeprecate,Yoga}.cs: CardMultiplayerConstraint.MultiplayerOnly
    private static readonly string[] MultiplayerOnly = { "COMPOST", "COVERING_FIRE", "ENRAPTURE", "ENSEMBLE", "SELF_DEPRECATE", "YOGA" };

    // Timeline.Epochs/Fool2Epoch.cs, Fool5Epoch.cs, Fool7Epoch.cs Cards
    private static readonly string[] Fool2Cards = { "ARROW_STAB", "QUIVER", "BLOSSOM_SHOT" };
    private static readonly string[] Fool5Cards = { "WAH_TOUCH", "KI_VERSE", "CHO_LIMBS" };
    private static readonly string[] Fool7Cards = { "SORROWFUL_STRIKE", "ENNUI", "GROWTH" };

    private static UnlockProfile AllPlus(params string[] epochs)
        => new(UnlockProfile.AllEpochIds.Concat(epochs), UnlockProfile.AllEncounterIds, UnlockProfile.AllNumberOfRuns);

    private static IReadOnlyList<string> UnlockedFoolCards(UnlockProfile unlocks)
        => CardPools.Fool.GetUnlockedCards(unlocks, CardMultiplayerConstraint.SingleplayerOnly).Select(c => c.Id).ToList();

    private static IReadOnlyList<string> Expected(params string[][] lockedGroups)
        => FoolPoolOrder.Where(id => !MultiplayerOnly.Contains(id) && !lockedGroups.Any(g => g.Contains(id))).ToList();

    private static RunState NewRun(string seed, string character, UnlockProfile? unlocks)
    {
        var player = new PlayerState(0, character, 80, 80, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(seed), 0, unlocks);
        player.PlayerRng = new PlayerRngSet(RngSeeds.PlayerSet(seed, 0));
        return rs;
    }

    public static void Test_V0113FoolSkeleton_CharacterDefinitionMatchesTheGame()
    {
        Assert.True(CharacterRegistry.AllIds.Contains("FOOL"), "the Fool is registered");
        var fool = CharacterRegistry.Get(Fool.CharacterId);
        Assert.True(fool is Fool);
        Assert.Equal(77, fool.StartingHp, "Fool.cs:40");
        Assert.Equal(99, fool.StartingGold, "Fool.cs:44");
        Assert.Equal(1, fool.BaseArrowSlotCount, "Fool.cs:42");
        Assert.Equal(3, fool.MaxEnergy, "CharacterModel.cs:61 (not overridden)");
        Assert.Equal(0, fool.BaseOrbSlotCount, "CharacterModel.cs:65 (not overridden)");
        Assert.SequenceEqual(FoolDeck, fool.StartingDeck, "Fool.cs:52-64, in order");
        Assert.SequenceEqual(new[] { "SONG_BOW" }, fool.StartingRelics, "Fool.cs:66");
        Assert.Equal(0, fool.StartingPotions.Count);
        Assert.Equal("DEFECT", fool.UnlocksAfterRunAs, "Fool.cs:36");
        Assert.Equal(5, fool.ArchitectAttackVfxCount, "Fool.cs:90-106");
        Assert.Equal("FOOL", fool.CardPoolId);
        Assert.Equal(RelicPools.FoolRelicPool, fool.RelicPoolId);
        Assert.Equal(PotionPools.FoolPotionPool, fool.PotionPoolId);
        Assert.True(ReferenceEquals(CardPools.Fool, CardPools.ForCharacter(fool.CardPoolId)));
        Assert.Equal(RelicPools.FoolRelicPool, RelicCatalog.RelicPoolForCharacter(fool.Id));
        Assert.Equal(PotionPools.FoolPotionPool, PotionPools.ForCharacter(fool.Id).Id);
        var exclusive = (VersionExclusiveAttribute?)Attribute.GetCustomAttribute(typeof(Fool), typeof(VersionExclusiveAttribute));
        Assert.Equal("0.113.0", Assert.NotNull(exclusive).GameVersion);
        var start = RunLoop.GetCharacterStart(Fool.CharacterId);
        Assert.Equal(77, start.StartingHp);
        Assert.Equal(99, start.StartingGold);
        Assert.Equal(3, start.MaxEnergy);
        Assert.SequenceEqual(FoolDeck, start.StartingDeck);
        foreach (var id in FoolDeck.Distinct())
        {
            Assert.True(CardRegistry.Defs.Contains(id), id + " (starting card) is registered");
            Assert.True(ReferenceEquals(CardPools.Fool, CardRegistry.Get(id).Pool), id + " resolves to the Fool pool");
        }
    }

    public static void Test_V0113FoolSkeleton_FoolRunStartsAtNeowWithTheStartingKit()
    {
        var sim = RunSim.NewRun(new RunConfig("FOOLSKEL1", Fool.CharacterId, 0) { Unlocks = UnlockProfile.AllIncludingFool, GameVersion = GameVersions.V0113 });
        var rs = sim.State;
        Assert.Equal(RunPhase.Event, sim.Phase, "a veteran profile starts on the Neow point");
        var room = Assert.NotNull(RoomStack.CurrentRoom(rs) as EventRoom);
        Assert.Equal("NEOW", room.CanonicalEvent.Id);
        var player = rs.Players[0];
        Assert.Equal("FOOL", player.CharacterId);
        Assert.Equal(77, player.MaxHp);
        Assert.Equal(77, player.CurrentHp, "A0: full HP after the Neow arrival");
        Assert.Equal(99, player.Gold);
        Assert.Equal(3, player.BaseMaxEnergy);
        Assert.SequenceEqual(FoolDeck, player.Deck.Select(c => c.Def.Id));
        Assert.True(rs.Unlocks.FoolUnlocked);
        Assert.Equal(UnlockProfile.AllIncludingFool.Digest, rs.Unlocks.Digest, "the given profile is kept (FOOL1 already revealed)");
        Assert.Equal(6, rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113).Count);
        if (RelicRegistry.Models.Contains("SONG_BOW"))
        {
            Assert.SequenceEqual(new[] { "SONG_BOW" }, player.Relics.Select(r => r.Id), "Fool.cs:66");
            Assert.False(rs.Fidelity.Entries.Any(e => e.Site.StartsWith(RunLoop.UnportedStartingRelicSite, StringComparison.Ordinal)));
        }
        else
        {
            // SONG_BOW is ported by content batch C3; until it is merged the run starts without it and says so.
            Assert.Equal(0, player.Relics.Count);
            Assert.True(rs.Fidelity.Entries.Any(e => e.Site == RunLoop.UnportedStartingRelicSite + " (SONG_BOW)"), "the missing starting relic is recorded");
        }
        Assert.True(sim.LegalActions().Count > 0);
        var clone = sim.Clone();
        Assert.Equal(sim.StateHash(), clone.StateHash());

        // A10: Ascender's Bane joins the starting deck (StartingDecks.ApplyAscensionEffectsToDeck), HP as any character.
        var a10 = RunSim.NewRun(new RunConfig("FOOLSKEL1", Fool.CharacterId, 10) { Unlocks = UnlockProfile.AllIncludingFool, GameVersion = GameVersions.V0113 });
        Assert.SequenceEqual(FoolDeck.Append("ASCENDERS_BANE"), a10.State.Players[0].Deck.Select(c => c.Def.Id));
        Assert.Equal(77, a10.State.Players[0].MaxHp);
    }

    public static void Test_V0113FoolSkeleton_FoolRunRevealsFool1OnTheDefaultProfile()
    {
        // The game offers only the characters of UnlockState.Characters (Unlocks/UnlockState.cs:31-58): a Fool run has
        // FOOL1_EPOCH revealed. FOOL2..FOOL7 stay as given, so the default profile gives the "just unlocked" Fool pools.
        // Under the Fool-locked default (STS2_FOOL_LOCKED; the default before fool/int) only FOOL1 is added.
        RunConfig config;
        using (UnlockProfile.UseFoolLocked())
        {
            config = new RunConfig("FOOLSKEL2", Fool.CharacterId, 0) { GameVersion = GameVersions.V0113 };
        }
        Assert.True(ReferenceEquals(UnlockProfile.All, config.Unlocks));
        var rs = RunLoop.CreateForNewRun(config);
        Assert.True(rs.Unlocks.FoolUnlocked);
        Assert.Equal(UnlockProfile.All.WithFoolUnlocked(true).Digest, rs.Unlocks.Digest);
        Assert.True(ReferenceEquals(rs.Unlocks, Assert.NotNull(rs.Config).Unlocks), "the run's config carries the profile it plays with");
        Assert.False(rs.Unlocks.IsEpochRevealed(UnlockProfile.Fool2EpochId));
        Assert.SequenceEqual(Expected(Fool2Cards, Fool5Cards, Fool7Cards), UnlockedFoolCards(rs.Unlocks));
        // The fool/int default (Fool unlocked: every Fool epoch revealed, as the user's profile) keeps its profile as it is.
        using (UnlockProfile.UseFoolLocked(false))
        {
            var full = RunLoop.CreateForNewRun(new RunConfig("FOOLSKEL2", Fool.CharacterId, 0) { GameVersion = GameVersions.V0113 });
            Assert.True(ReferenceEquals(UnlockProfile.AllIncludingFool, full.Unlocks));
            Assert.True(UnlockProfile.FoolEpochIds.All(full.Unlocks.IsEpochRevealed));
            Assert.Equal(84, UnlockedFoolCards(full.Unlocks).Count(), "every single-player Fool pool card");
        }
        var player = new PlayerState(0, Fool.CharacterId, 77, 77, 3);
        using (GameVersions.Use(GameVersions.V0113))
        {
            Assert.True(RunState.CreateForNewRun(player, Array.Empty<ActModel>(), 0, "FOOLSKEL2").Unlocks.FoolUnlocked);
        }
        // Another character's profile is untouched (same instance).
        Assert.True(ReferenceEquals(UnlockProfile.All, UnlockProfile.All.ForRunAs(CardPools.SilentCharacterId, GameVersions.V0113)));
        Assert.True(ReferenceEquals(UnlockProfile.AllIncludingFool, UnlockProfile.AllIncludingFool.ForRunAs(Fool.CharacterId, GameVersions.V0113)));
        Assert.Throws<NotSupportedException>(() => UnlockProfile.All.ForRunAs(Fool.CharacterId, GameVersions.V0111), "no Fool on v0.111.0");
        Assert.Throws<NotSupportedException>(() => RunLoop.CreateForNewRun(config with { GameVersion = GameVersions.V0111 }));
    }

    public static void Test_V0113FoolSkeleton_CardPoolOrderAndEpochGates()
    {
        var pool = CardPools.Fool;
        Assert.Equal("FOOL_CARD_POOL", pool.Id);
        Assert.Equal("fool", pool.Title, "FoolCardPool.cs:13");
        Assert.False(pool.IsColorless);
        Assert.SequenceEqual(FoolPoolOrder, pool.AllCardIds, "FoolCardPool.cs:29-118 order");
        Assert.SequenceEqual(FoolPoolOrder, pool.AllCards.Select(c => c.Id));
        Assert.Equal(90, pool.AllCardIds.Distinct().Count());
        Assert.SequenceEqual(MultiplayerOnly, pool.AllCards.Where(c => c.MultiplayerConstraint == CardMultiplayerConstraint.MultiplayerOnly).Select(c => c.Id));
        Assert.SequenceEqual(new[] { "FOOL2_EPOCH", "FOOL5_EPOCH", "FOOL7_EPOCH" }, pool.EpochGates.Select(g => g.EpochId), "FoolCardPool.cs:122-138");

        // every epoch combination keeps the pool order and drops exactly the gated cards
        Assert.SequenceEqual(Expected(), UnlockedFoolCards(UnlockProfile.AllIncludingFool), "all seven Fool epochs: 84 single-player cards");
        Assert.Equal(84, UnlockedFoolCards(UnlockProfile.AllIncludingFool).Count);
        Assert.SequenceEqual(Expected(Fool2Cards, Fool5Cards, Fool7Cards), UnlockedFoolCards(UnlockProfile.All), "no Fool epoch: 75 cards");
        Assert.SequenceEqual(Expected(Fool5Cards, Fool7Cards), UnlockedFoolCards(AllPlus("FOOL1_EPOCH", "FOOL2_EPOCH")));
        Assert.SequenceEqual(Expected(Fool2Cards, Fool7Cards), UnlockedFoolCards(AllPlus("FOOL5_EPOCH")));
        Assert.SequenceEqual(Expected(Fool2Cards), UnlockedFoolCards(AllPlus("FOOL5_EPOCH", "FOOL7_EPOCH", "FOOL3_EPOCH", "FOOL4_EPOCH", "FOOL6_EPOCH")));
        Assert.SequenceEqual(
            FoolPoolOrder.Where(id => !Fool2Cards.Contains(id) && !Fool5Cards.Contains(id) && !Fool7Cards.Contains(id)),
            CardPools.Fool.GetUnlockedCards(UnlockProfile.None, CardMultiplayerConstraint.MultiplayerOnly).Select(c => c.Id),
            "multiplayer keeps the MultiplayerOnly cards");
    }

    public static void Test_V0113FoolSkeleton_CatalogRowsFollowTheGame()
    {
        foreach (var id in FoolPoolOrder)
        {
            Assert.True(CardCatalog.TryGet(id, out var entry), id + " has a catalog row");
            if (CardRegistry.Defs.TryGetCurrent(id, out var def))
            {
                Assert.Equal(entry.Type, def.Type, id);
                Assert.Equal(entry.Rarity, def.Rarity, id);
                Assert.Equal(entry.TargetType, def.TargetType, id);
                Assert.Equal(entry.CanonicalCost, def.CanonicalCost, id);
                Assert.Equal(entry.CostsX, def.CostsX, id);
            }
            else
            {
                Assert.True(CardCatalog.ResolveCurrent(id) is UnportedCardDef, id + " stays a placeholder until its batch lands");
            }
        }
        // spot checks against the decompile (Models.Cards/<Class>.cs constructor and overrides)
        void Row(string id, CardType type, CardRarity rarity, TargetType target, int cost, bool x = false,
            CardMultiplayerConstraint mp = CardMultiplayerConstraint.None, bool inCombat = true)
        {
            var e = CardCatalog.Get(id);
            Assert.Equal(type, e.Type, id);
            Assert.Equal(rarity, e.Rarity, id);
            Assert.Equal(target, e.TargetType, id);
            Assert.Equal(cost, e.CanonicalCost, id);
            Assert.Equal(x, e.CostsX, id);
            Assert.Equal(mp, e.MultiplayerConstraint, id);
            Assert.Equal(inCombat, e.CanBeGeneratedInCombat, id);
            Assert.True(e.CanBeGeneratedByModifiers, id);
        }
        Row("STRIKE_FOOL", CardType.Attack, CardRarity.Basic, TargetType.AnyEnemy, 1);
        Row("DEFEND_FOOL", CardType.Skill, CardRarity.Basic, TargetType.Self, 1);
        Row("FOOLISH_SHOT", CardType.Attack, CardRarity.Basic, TargetType.AnyEnemy, 1);
        Row("BRACE", CardType.Skill, CardRarity.Uncommon, TargetType.Self, 0, x: true);
        Row("REPEAT_SHOT", CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy, 0, x: true);
        Row("CODA", CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy, 6);
        Row("DIVINE_SHOT", CardType.Attack, CardRarity.Ancient, TargetType.AnyEnemy, 0);
        Row("LOST_LUTE", CardType.Power, CardRarity.Ancient, TargetType.Self, 3);
        Row("MYTHIC_FORM", CardType.Power, CardRarity.Rare, TargetType.Self, 3, inCombat: false);
        Row("WAH_BLAST", CardType.Attack, CardRarity.Uncommon, TargetType.AllEnemies, 2);
        Row("RECALL", CardType.Skill, CardRarity.Common, TargetType.AnyEnemy, 1);
        Row("COMPOST", CardType.Power, CardRarity.Uncommon, TargetType.Self, 0, mp: CardMultiplayerConstraint.MultiplayerOnly);
        Row("ENRAPTURE", CardType.Skill, CardRarity.Uncommon, TargetType.AnyAlly, 1, mp: CardMultiplayerConstraint.MultiplayerOnly);
        Row("YOGA", CardType.Skill, CardRarity.Uncommon, TargetType.AllAllies, 1, mp: CardMultiplayerConstraint.MultiplayerOnly);
        Row("SELF_DEPRECATE", CardType.Skill, CardRarity.Rare, TargetType.AllAllies, 1, mp: CardMultiplayerConstraint.MultiplayerOnly);
        // the Fool tokens and SADNESS were catalogued before (Token / Status pools)
        foreach (var id in new[] { "JOY", "THE_SHOT", "SADNESS", "JUDGEMENT", "THE_DEVIL", "WHEEL_OF_FORTUNE" })
        {
            Assert.True(CardCatalog.Contains(id), id);
        }
    }

    public static void Test_V0113FoolSkeleton_RelicPoolOrderAndEpochGates()
    {
        var all = new[] { "BIZARRE_LAMP", "CONDUCTORS_BATON", "EXERCISE_MAT", "FERTILIZER", "OCARINA", "SONG_BOW", "TWINE", "WHITTLING_KNIFE" };
        Assert.SequenceEqual(all, RelicPools.Get(RelicPools.FoolRelicPool).AllRelicIds, "FoolRelicPool.cs GenerateAllRelics order");
        Assert.SequenceEqual(
            new[]
            {
                RelicPools.IroncladRelicPool, RelicPools.SilentRelicPool, RelicPools.RegentRelicPool, RelicPools.NecrobinderRelicPool,
                RelicPools.DefectRelicPool, RelicPools.FoolRelicPool
            },
            RelicPools.AllRelicPools.Take(6).Select(p => p.Id), "ModelDb.cs:203-205: character pools in AllCharacters order");
        foreach (var id in all)
        {
            Assert.Equal(RelicPools.FoolRelicPool, RelicPools.PoolOf(id), id);
            Assert.True(RelicCatalog.Contains(id), id + " has a rarity");
        }
        Assert.Equal(RelicRarity.Starter, RelicCatalog.RarityOf("SONG_BOW"));
        Assert.Equal(RelicRarity.Shop, RelicCatalog.RarityOf("BIZARRE_LAMP"));
        IReadOnlyList<string> Unlocked(UnlockProfile p) => RelicCatalog.GetUnlockedRelics(RelicPools.FoolRelicPool, p);
        Assert.SequenceEqual(new[] { "BIZARRE_LAMP", "SONG_BOW" }, Unlocked(UnlockProfile.All), "Fool3 and Fool6 hidden");
        Assert.SequenceEqual(new[] { "BIZARRE_LAMP", "EXERCISE_MAT", "FERTILIZER", "OCARINA", "SONG_BOW" }, Unlocked(AllPlus("FOOL3_EPOCH")));
        Assert.SequenceEqual(new[] { "BIZARRE_LAMP", "CONDUCTORS_BATON", "SONG_BOW", "TWINE", "WHITTLING_KNIFE" }, Unlocked(AllPlus("FOOL6_EPOCH")));
        Assert.SequenceEqual(all, Unlocked(UnlockProfile.AllIncludingFool));
        // the Fool gates touch only the Fool pool; the other pools see the same relics with or without them
        foreach (var pool in RelicPools.AllRelicPools.Where(p => p.Id != RelicPools.FoolRelicPool))
        {
            Assert.SequenceEqual(RelicCatalog.GetUnlockedRelics(pool.Id, UnlockProfile.All), RelicCatalog.GetUnlockedRelics(pool.Id, UnlockProfile.AllIncludingFool), pool.Id);
        }
    }

    public static void Test_V0113FoolSkeleton_PotionPoolOrderAndEpochGate()
    {
        var pool = PotionPools.Get(PotionPools.FoolPotionPool);
        // GAPS.md section 9: Fool4Epoch.Potions order, not alphabetical
        Assert.SequenceEqual(new[] { "PRECISION_POTION", "BOTTLED_SONG", "CRYSTALLINE_EUPHORIA" }, pool.AllPotions.Select(p => p.Id));
        Assert.SequenceEqual(new[] { PotionRarity.Common, PotionRarity.Uncommon, PotionRarity.Rare }, pool.AllPotions.Select(p => p.Rarity));
        Assert.True(pool.AllPotions.All(p => p.CanBeGeneratedInCombat));
        Assert.Equal(0, pool.GetUnlockedPotions(UnlockProfile.All).Count, "FoolPotionPool.GetUnlockedPotions: empty until FOOL4_EPOCH");
        Assert.Equal(0, pool.GetUnlockedPotions(UnlockProfile.All.WithFoolUnlocked(true)).Count);
        Assert.SequenceEqual(pool.AllPotions, pool.GetUnlockedPotions(AllPlus(UnlockProfile.Fool4EpochId)));
        Assert.SequenceEqual(
            new[]
            {
                PotionPools.IroncladPotionPool, PotionPools.SilentPotionPool, PotionPools.RegentPotionPool, PotionPools.NecrobinderPotionPool,
                PotionPools.DefectPotionPool, PotionPools.FoolPotionPool
            },
            PotionPools.AllPotionPools.Take(6).Select(p => p.Id), "ModelDb.cs:184-186: character pools in AllCharacters order");
        foreach (var p in pool.AllPotions)
        {
            Assert.Equal(PotionPools.FoolPotionPool, PotionPools.PoolOf(p.Id), p.Id);
            Assert.True(ReferenceEquals(p, PotionPools.Canonical(p.Id)), p.Id);
        }
    }

    public static void Test_V0113FoolSkeleton_UnlockEpochsAndDefaultSwitch()
    {
        Assert.SequenceEqual(new[] { "FOOL1_EPOCH", "FOOL2_EPOCH", "FOOL3_EPOCH", "FOOL4_EPOCH", "FOOL5_EPOCH", "FOOL6_EPOCH", "FOOL7_EPOCH" }, UnlockProfile.FoolEpochIds);
        foreach (var id in UnlockProfile.FoolEpochIds)
        {
            Assert.True(UnlockProfile.IsValidEpoch(id), id);
            Assert.False(UnlockProfile.All.IsEpochRevealed(id), id + " is not in the default profile");
            Assert.True(UnlockProfile.AllIncludingFool.IsEpochRevealed(id), id);
        }
        // fool/int flipped the switch: v0.113.0 runs that name no profile have the Fool unlocked (the game's UnlockState.all,
        // the user's profile); v0.111.0 runs keep All; STS2_FOOL_LOCKED / UseFoolLocked select All on v0.113.0.
        Assert.True(UnlockProfile.FoolContentComplete, "every Fool model is merged (fool/int)");
        Assert.True(ReferenceEquals(UnlockProfile.AllIncludingFool, UnlockProfile.DefaultFor(GameVersions.V0113)) != UnlockProfile.ProcessFoolLocked,
            "v0.113.0 default: the Fool unlocked (unless STS2_FOOL_LOCKED is set for this process)");
        Assert.True(ReferenceEquals(UnlockProfile.All, UnlockProfile.DefaultFor(GameVersions.V0111)), "v0.111.0 default: All (no Fool)");
        using (UnlockProfile.UseFoolLocked(false))
        {
            Assert.True(ReferenceEquals(UnlockProfile.AllIncludingFool, UnlockProfile.DefaultFor(GameVersions.V0113)));
            Assert.True(ReferenceEquals(UnlockProfile.AllIncludingFool, new RunConfig("X", CardPools.SilentCharacterId, 0) { GameVersion = GameVersions.V0113 }.Unlocks));
            Assert.True(ReferenceEquals(UnlockProfile.All, new RunConfig("X", CardPools.SilentCharacterId, 0) { GameVersion = GameVersions.V0111 }.Unlocks),
                "a config on v0.111.0 rules takes the v0.111.0 default whatever the process rules are");
            Assert.True(ReferenceEquals(UnlockProfile.All, new RunConfig("X", CardPools.SilentCharacterId, 0) { Unlocks = UnlockProfile.All, GameVersion = GameVersions.V0113 }.Unlocks),
                "an explicit profile wins");
            using (GameVersions.Use(GameVersions.V0113))
            {
                Assert.True(ReferenceEquals(UnlockProfile.AllIncludingFool, UnlockProfile.Default));
                Assert.True(ReferenceEquals(UnlockProfile.AllIncludingFool, RunState.CreateStandalone(new PlayerState(0, CardPools.SilentCharacterId, 70, 70, 3), new RunRngSet("X"), 0).Unlocks));
            }
            using (GameVersions.Use(GameVersions.V0111))
            {
                Assert.True(ReferenceEquals(UnlockProfile.All, UnlockProfile.Default));
            }
            using (UnlockProfile.UseFoolLocked())
            {
                Assert.True(ReferenceEquals(UnlockProfile.All, UnlockProfile.DefaultFor(GameVersions.V0113)), "Fool-locked switch");
                Assert.True(ReferenceEquals(UnlockProfile.All, new RunConfig("X", CardPools.SilentCharacterId, 0) { GameVersion = GameVersions.V0113 }.Unlocks));
            }
        }
        Assert.False(UnlockProfile.ParseFoolLocked(null));
        Assert.False(UnlockProfile.ParseFoolLocked("0"));
        Assert.True(UnlockProfile.ParseFoolLocked(" TRUE "));
        Assert.True(UnlockProfile.ParseFoolLocked("1"));
        Assert.Throws<ArgumentException>(() => UnlockProfile.ParseFoolLocked("maybe"));
        Assert.Equal("STS2_FOOL_LOCKED", UnlockProfile.FoolLockedEnvVar);
    }

    public static void Test_V0113FoolSkeleton_DefaultProfileKeepsTheOldBehaviourForOtherCharacters()
    {
        foreach (var character in CardPools.AllCharacterIds)
        {
            // The Fool-locked switch (STS2_FOOL_LOCKED) restores the pre-Fool default exactly.
            RunState rs;
            using (UnlockProfile.UseFoolLocked())
            {
                rs = RunLoop.CreateForNewRun(new RunConfig("FOOLSKEL3", character, 0) { GameVersion = GameVersions.V0113 });
            }
            Assert.True(ReferenceEquals(UnlockProfile.All, rs.Unlocks), character + ": the Fool-locked run keeps the old default profile");
            Assert.SequenceEqual(CardPools.AllCharacterIds, rs.Unlocks.CharactersFor(true), character);
            Assert.SequenceEqual(CardPools.AllCharacterCardPools, rs.Unlocks.CharacterCardPoolsFor(true), character + ": five pools, no Fool pool");
            Assert.False(rs.Fidelity.Entries.Any(e => e.Site.StartsWith(RunLoop.UnportedStartingRelicSite, StringComparison.Ordinal)), character);
        }
        var silent = NewRun("FOOLSKEL4", CardPools.SilentCharacterId, UnlockProfile.All);
        Assert.False(RelicRegistry.Create(Kaleidoscope.RelicId).IsAllowedAtNeow(silent, silent.Players[0]), "Fool locked: 5 pools != 6 characters");
    }

    public static void Test_V0113FoolSkeleton_SixPoolConsumersSeeTheFoolWhenUnlocked()
    {
        var rs = NewRun("FOOLSKEL5", CardPools.SilentCharacterId, UnlockProfile.AllIncludingFool);
        Assert.True(rs.IsV0113);
        Assert.SequenceEqual(CardPools.AllCharacterCardPoolsFor(true), rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113), "UnlockState.CharacterCardPools: six, the Fool's last");
        Assert.Equal(13, rs.Unlocks.CardPoolsFor(rs.IsV0113).Count);
        // Kaleidoscope.cs:120: unlocked character pools == AllCharacters (6 == 6)
        Assert.True(RelicRegistry.Create(Kaleidoscope.RelicId).IsAllowedAtNeow(rs, rs.Players[0]));
        // Orobas.cs:226 Sea Glass draws from UnlockState.Characters minus the player's
        Assert.SequenceEqual(new[] { "IRONCLAD", "REGENT", "NECROBINDER", "DEFECT", "FOOL" },
            rs.Unlocks.CharactersFor(rs.IsV0113).Where(c => c != CardPools.SilentCharacterId));
        // ColorfulPhilosophers.cs:110: the Fool pool is not counted for IsAllowed, but offered as a colour
        Assert.True(EventRegistry.Create(ColorfulPhilosophers.EventId).IsAllowed(rs));
        bool foolOffered = false;
        for (int i = 0; i < 40 && !foolOffered; i++)
        {
            var run = NewRun("PHILOFOOL" + i, CardPools.SilentCharacterId, UnlockProfile.AllIncludingFool);
            var ev = EventRegistry.Create(ColorfulPhilosophers.EventId);
            ev.BeginEvent(run, run.Players[0], false);
            foolOffered = ev.CurrentOptions.Any(o => o.StringArg == CardPools.FoolCharacterId);
        }
        Assert.True(foolOffered, "Colorful Philosophers offers the Fool colour on some seed");
        // Sea Glass with the Fool as its character draws from the Fool pool
        Assert.True(ReferenceEquals(CardPools.Fool, CardPools.ForCharacter("FOOL")));
    }

    public static void Test_V0113FoolSkeleton_SaveRegistryAcceptsTheFool()
    {
        Assert.SequenceEqual(new[] { "CurrentAim", "IncreasedAim" }, SavedPropertyRegistry.Cards["SHOW_OFF"].Select(s => s.Name), "ShowOff.cs:128-157");
        Assert.True(SavedPropertyRegistry.Cards["SHOW_OFF"].All(s => s.Condition == SavedPropertyCondition.AlwaysSave && s.Order == 0 && !s.IsModelId));
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113FoolSkeleton_OldRulesHaveNoFool()
    {
        Assert.SequenceEqual(new[] { "IRONCLAD", "SILENT", "REGENT", "NECROBINDER", "DEFECT" }, CardPools.AllCharacterIdsFor(false));
        Assert.SequenceEqual(CardPools.AllCharacterCardPools, CardPools.AllCharacterCardPoolsFor(false));
        var rs = NewRun("FOOLOLD", CardPools.SilentCharacterId, UnlockProfile.AllIncludingFool);
        Assert.False(rs.IsV0113);
        Assert.SequenceEqual(CardPools.AllCharacterIds, rs.Unlocks.CharactersFor(rs.IsV0113), "v0.111.0 ignores FOOL1_EPOCH");
        Assert.Equal(5, rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113).Count);
        Assert.Throws<NotSupportedException>(() => RunLoop.CreateForNewRun(new RunConfig("FOOLOLD", Fool.CharacterId, 0)));
        var silent = RunLoop.CreateForNewRun(new RunConfig("FOOLOLD", CardPools.SilentCharacterId, 0));
        Assert.True(ReferenceEquals(UnlockProfile.All, silent.Unlocks));
    }
}
