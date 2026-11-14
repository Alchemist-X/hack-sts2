using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Quietus.cs (111
// lines), read through decompiled-d009478a Models.Cards/Quietus.cs. Cost 1, Skill, Rare, Self (:89), Exhaust (:86), no tag,
// PowerVar<QuietusPower>(2) (:84, key "QuietusPower"), +1 on upgrade (:107-109). OnPlay (:48): apply QUIETUS_POWER to the
// owner, applier the owner, this card as source. The arrow hover tip is UI.
[VersionExclusive("0.113.0")]
public sealed class Quietus : CardDef
{
    public const string CardId = "QUIETUS";
    public const int Cost = 1;
    public const string PowerKey = nameof(QuietusPower);
    public const decimal BasePower = 2m;
    public const decimal PowerUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Quietus()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<QuietusPower>(BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        PowerCmd.Apply<QuietusPower>(cs, owner, card.Vars[PowerKey].BaseValue, owner, card); // :48
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerKey].UpgradeValueBy(PowerUpgrade);
    }
}
