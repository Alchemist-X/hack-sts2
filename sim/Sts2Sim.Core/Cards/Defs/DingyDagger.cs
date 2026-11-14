namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Event pool; WaterfallOfObviousSecrets). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/
// DingyDagger.cs: cost 0 Attack, Damage 7 (:113-115); upgradable without limit (MaxUpgradeLevel 999999999, :111), each upgrade
// adds 3 + the new upgrade level (:153; CardModel.UpgradeInternal increments the level before OnUpgrade, as the sim does).
// Title / portrait tiers (dingy < 3 <= fine < 6 <= pristine) are presentation only.
[VersionExclusive("0.113.0")]
public sealed class DingyDagger : CardDef
{
    public const string CardId = "DINGY_DAGGER";
    public const int Cost = 0;
    public const decimal BaseDamage = 7m;
    public const int UpgradeBase = 3;
    public const int UnboundedUpgradeLevel = 999999999;

    public DingyDagger()
        : base(CardId, Cost, CardType.Attack, CardRarity.Event, TargetType.AnyEnemy)
    {
    }

    public override int MaxUpgradeLevel => UnboundedUpgradeLevel;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var dingyDagger = play.Card;
        DamageCmd.Attack(cs, dingyDagger.Vars.Damage.BaseValue).FromCard(dingyDagger, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(UpgradeBase + card.UpgradeLevel);
    }
}
