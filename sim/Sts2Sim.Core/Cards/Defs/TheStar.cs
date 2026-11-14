using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheStar.cs:108,:97,:137-148,:168-169.
// Order (state machine): EnergyNextTurnPower(Energy) first, then DrawCardsNextTurnPower(Cards).
[VersionExclusive("0.113.0")]
public sealed class TheStar : CardDef
{
    public const string CardId = "THE_STAR";
    public const int Cost = 0;
    public const int BaseCards = 3;
    public const int BaseEnergy = 3;
    public const decimal CardsUpgrade = 1m;
    public const decimal EnergyUpgrade = 1m;
    public const string DrawCardsNextTurnPowerId = "DRAW_CARDS_NEXT_TURN_POWER";
    public const string EnergyNextTurnPowerId = "ENERGY_NEXT_TURN_POWER";

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheStar()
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
        var theStar = play.Card;
        var owner = theStar.Owner;
        PowerCmd.Apply(cs, PowerRegistry.Create(EnergyNextTurnPowerId), owner, theStar.Vars.Energy.IntValue, owner, theStar);
        PowerCmd.Apply(cs, PowerRegistry.Create(DrawCardsNextTurnPowerId), owner, theStar.Vars.Cards.BaseValue, owner, theStar);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
    }
}
