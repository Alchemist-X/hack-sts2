using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C6). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/SongPath.cs
// (read through decompiled-d009478a Models.Cards/SongPath.cs for the async body). Cost 1 Power Uncommon Self (:91), PowerVar<SongPathPower>(5) (:82), OnPlay applies SONG_PATH_POWER (:48; no animation in this card), upgrade: +2 (:111).
// No tags (the game class has no Tags / CanonicalTags override). The power-up animation and the hover tips are not ported.
[VersionExclusive("0.113.0")]
public sealed class SongPath : CardDef
{
    public const string CardId = "SONG_PATH";
    public const int Cost = 1;
    public const string PowerVarKey = "SongPathPower";
    public const decimal BasePower = 5m;

    public SongPath()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // CanonicalVars: new PowerVar<SongPathPower>(5m) (key "SongPathPower")
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<SongPathPower>(BasePower)
    };

    // OnPlay: PowerCmd.Apply<SongPathPower>(owner, DynamicVars["SongPathPower"].BaseValue, applier owner, source this card)
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        PowerCmd.Apply<SongPathPower>(cs, owner, card.Vars[PowerVarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerVarKey].UpgradeValueBy(2m); // SongPath.cs:109-112
    }
}
