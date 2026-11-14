using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool token, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Joy.cs:
// cost 0, Skill, Token, Self (:119-120), Exhaust (:115). Vars Energy 1, Cards 1 in that order (:109-112); upgrade +1 Energy
// (:138-140). OnPlay (state machine :64, :80): gain Energy energy, then draw Cards cards.
[VersionExclusive("0.113.0")]
public sealed class Joy : CardDef
{
    public const string CardId = "JOY";
    public const int Cost = 0;
    public const int BaseEnergy = 1;
    public const int BaseCards = 1;
    public const decimal EnergyUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Joy()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // Joy.cs:109-112
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new EnergyVar(BaseEnergy),
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var joy = play.Card;
        var owner = joy.Owner;
        // Joy.cs:64 PlayerCmd.GainEnergy(Energy.IntValue), then :80 CardPileCmd.Draw(Cards.BaseValue)
        PlayerCmd.GainEnergy(cs, joy.Vars.Energy.IntValue, owner);
        CardPileCmd.Draw(cs, joy.Vars.Cards.BaseValue, owner);
    }

    // Joy.cs:138-140
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
    }
}
