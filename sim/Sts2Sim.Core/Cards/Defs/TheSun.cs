using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheSun.cs:66,:105,:94,:134-154,:174-175.
// Order (state machine): draw Cards, gain Energy, then one Soot into the discard pile.
[VersionExclusive("0.113.0")]
public sealed class TheSun : CardDef
{
    public const string CardId = "THE_SUN";
    public const int Cost = 0;
    public const int BaseCards = 2;
    public const int BaseEnergy = 2;
    public const decimal CardsUpgrade = 1m;
    public const decimal EnergyUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheSun()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards),
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theSun = play.Card;
        var owner = theSun.Owner;
        CardPileCmd.Draw(cs, theSun.Vars.Cards.BaseValue, owner);
        EnergyCmd.GainEnergy(cs, theSun.Vars.Energy.IntValue, owner);
        CardPileCmd.AddToCombatAndPreview(cs, owner, Soot.CardId, PileType.Discard, 1, owner);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}
