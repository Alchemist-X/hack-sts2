using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

public sealed class ForgottenRitual : CardDef
{
    public const string CardId = "FORGOTTEN_RITUAL";
    public const int Cost = 1;
    public const int BaseEnergy = 3;
    public const decimal EnergyUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public ForgottenRitual()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var forgottenRitual = play.Card;
        // v0.113.0 (Models.Cards/ForgottenRitual.cs:73,134): energy only if the owner exhausted a card this turn
        // (v0.111.0 Models.Cards/ForgottenRitual.cs OnPlay: energy unconditionally)
        if (cs.IsV0113 && !WasCardExhaustedThisTurn(cs, forgottenRitual))
        {
            return;
        }
        PlayerCmd.GainEnergy(cs, forgottenRitual.Vars.Energy.IntValue, forgottenRitual.Owner);
    }

    private static bool WasCardExhaustedThisTurn(CombatState cs, CardInstance card)
    {
        int ownerId = card.Owner.CombatId;
        return cs.History.AnyThisTurn<CardExhaustedEntry>(cs, e => e.Stamp.ActorId == ownerId);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
    }
}
