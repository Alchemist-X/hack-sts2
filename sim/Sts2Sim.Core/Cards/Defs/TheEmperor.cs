using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot, created by MythicForm)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheEmperor.cs:45,:79-86,:105.
[VersionExclusive("0.113.0")]
public sealed class TheEmperor : CardDef
{
    public const string CardId = "THE_EMPEROR";
    public const int Cost = 0;
    public const int BaseEnergy = 7;
    public const decimal EnergyUpgrade = 2m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheEmperor()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theEmperor = play.Card;
        PlayerCmd.GainEnergy(cs, theEmperor.Vars.Energy.IntValue, theEmperor.Owner);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
    }
}
