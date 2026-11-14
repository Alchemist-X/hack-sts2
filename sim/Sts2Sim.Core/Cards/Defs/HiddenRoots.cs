namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/HiddenRoots.cs:
// cost 1, Power, Uncommon, Self (:114-116), var PowerVar<HiddenRootsPower> 3 (key "HiddenRootsPower", :110), upgrade +1
// (:133-136). OnPlay (:81): HIDDEN_ROOTS_POWER of the var's BaseValue on the owner, applier the owner, source this card.
// HIDDEN_ROOTS_POWER was ported earlier (Powers/Defs/HiddenRootsPower.cs); checked against Models.Powers/HiddenRootsPower.cs for
// this batch: Buff, Counter, AfterSideTurnStart of its owner's side applies STRETCH_POWER Amount (applier owner, no card source,
// ThrowingPlayerChoiceContext) - the port matches. The PowerUp animation is not ported.
[VersionExclusive("0.113.0")]
public sealed class HiddenRoots : CardDef
{
    public const string CardId = "HIDDEN_ROOTS";
    public const int Cost = 1;
    public const string PowerKey = "HiddenRootsPower";
    public const decimal BasePower = 3m;
    public const decimal PowerUpgrade = 1m;

    public HiddenRoots()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // HiddenRoots.cs:110
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<HiddenRootsPower>(BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var hiddenRoots = play.Card;
        PowerCmd.Apply<HiddenRootsPower>(cs, hiddenRoots.Owner, hiddenRoots.Vars[PowerKey].BaseValue, hiddenRoots.Owner, hiddenRoots); // HiddenRoots.cs:81
    }

    // HiddenRoots.cs:133-136
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerKey].UpgradeValueBy(PowerUpgrade);
    }
}
