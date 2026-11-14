namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Event pool; given by the Byrdine relic). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/
// GodByrd.cs: cost 0 Skill, applies GOD_BYRD_POWER with amount = Damage 30 (+10), Unpowered (:48, :82-85, :105).
// GOD_BYRD_POWER is a new power (batch 3); it is applied by id, so this card needs that port before it can be played.
[VersionExclusive("0.113.0")]
public sealed class GodByrd : CardDef
{
    public const string CardId = "GOD_BYRD";
    public const int Cost = 0;
    public const decimal BaseDamage = 30m;
    public const decimal DamageUpgrade = 10m;
    public const string GodByrdPowerId = "GOD_BYRD_POWER";

    public GodByrd()
        : base(CardId, Cost, CardType.Skill, CardRarity.Event, TargetType.None)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Unpowered)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var godByrd = play.Card;
        var owner = godByrd.Owner;
        PowerCmd.Apply(cs, GodByrdPowerId, owner, godByrd.Vars.Damage.BaseValue, owner, godByrd);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}
