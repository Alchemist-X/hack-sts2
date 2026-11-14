using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C6). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ViolentChord.cs
// (read through decompiled-d009478a Models.Cards/ViolentChord.cs for the async body). Cost 1 Power Uncommon Self (:115), PowerVar<ViolentChordPower>(9) (:112), OnPlay applies VIOLENT_CHORD_POWER (:81), upgrade: +3 (:135).
// No tags (the game class has no Tags / CanonicalTags override). The power-up animation and the hover tips are not ported.
[VersionExclusive("0.113.0")]
public sealed class ViolentChord : CardDef
{
    public const string CardId = "VIOLENT_CHORD";
    public const int Cost = 1;
    public const string PowerVarKey = "ViolentChordPower";
    public const decimal BasePower = 9m;

    public ViolentChord()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // CanonicalVars: new PowerVar<ViolentChordPower>(9m) (key "ViolentChordPower")
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<ViolentChordPower>(BasePower)
    };

    // OnPlay: PowerCmd.Apply<ViolentChordPower>(owner, DynamicVars["ViolentChordPower"].BaseValue, applier owner, source this card)
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        PowerCmd.Apply<ViolentChordPower>(cs, owner, card.Vars[PowerVarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerVarKey].UpgradeValueBy(3m); // ViolentChord.cs:133-136
    }
}
