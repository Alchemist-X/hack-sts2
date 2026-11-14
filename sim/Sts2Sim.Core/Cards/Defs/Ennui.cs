namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7; Fool7Epoch). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Ennui.cs: cost 1, Power, Rare, Self (:115). Var EnnuiPower 2
// (:112); upgrade +1 (:133-135). OnPlay (:81, :94): ENNUI_POWER EnnuiPower on the owner (applier owner, card source this
// card), then IncrementSadnessAmount on the returned power (null-conditional: nothing when the apply returned none). So each
// ENNUI played adds 1 to the Sadness cards the power gives per turn, while the amount (extra draw) stacks.
[VersionExclusive("0.113.0")]
public sealed class Ennui : CardDef
{
    public const string CardId = "ENNUI";
    public const int Cost = 1;
    public const string PowerVarName = "EnnuiPower";
    public const decimal BasePower = 2m;
    public const decimal PowerUpgrade = 1m;

    public Ennui()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    // Ennui.cs:112
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<EnnuiPower>(BasePower)
    };

    // Ennui.cs:81, :94 (val.GetResult()?.IncrementSadnessAmount())
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        PowerCmd.Apply<EnnuiPower>(cs, card.Owner, card.Vars[PowerVarName].BaseValue, card.Owner, card)?.IncrementSadnessAmount();
    }

    // Ennui.cs:133-135
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerVarName].UpgradeValueBy(PowerUpgrade);
    }
}
