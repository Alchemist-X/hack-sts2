namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/EpicRetrieval.cs
// (236 lines), read through decompiled-d009478a Models.Cards/EpicRetrieval.cs. Cost 2, Attack, Uncommon, AnyEnemy (:187),
// DamageVar(15, Move) then EnergyVar(3) (:180-183), upgrade +5 damage and +1 energy (:221-224). OnPlay (:128): a plain attack
// (not FromArrow). Its AfterArrowDislodged (:207, body :63): when an arrow leaves an IMPALED_POWER whose applier is this
// card's owner and the dislodge source is this very card, gain Energy.BaseValue energy. That happens when this attack kills
// an impaled enemy (IMPALED_POWER.AfterDeath passes the killing card, K6) or lands the powered hit that brings HitCounter to 0
// (IMPALED_POWER.AfterDamageReceived passes the damage's card source). Card identity is compared by InstanceId, so the
// listener survives cloning. ShouldGlowGoldInternal / NextHitWillDislodgeArrowFrom (:167-178, HitCounter == 1) are UI.
[VersionExclusive("0.113.0")]
public sealed class EpicRetrieval : CardDef
{
    public const string CardId = "EPIC_RETRIEVAL";
    public const int Cost = 2;
    public const decimal BaseDamage = 15m;
    public const decimal DamageUpgrade = 5m;
    public const int BaseEnergy = 3;
    public const decimal EnergyUpgrade = 1m;

    public EpicRetrieval()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new EnergyVar(BaseEnergy)
    };

    public override AbstractModel? CreateListener(CardInstance card) => new Listener(card);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute(); // :128
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
    }

    private sealed class Listener : CardListener
    {
        public Listener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new Listener(newOwner);

        // :207 `power.Applier == base.Owner.Creature && source == this`, then :63 GainEnergy(Energy.BaseValue, Owner).
        public override void AfterArrowDislodged(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
        {
            var owner = CombatStatus.CardOwner(cs, Card);
            if (power.ApplierId != owner.CombatId)
            {
                return;
            }
            if (source == null || source.InstanceId != Card.InstanceId)
            {
                return;
            }
            PlayerCmd.GainEnergy(cs, Card.Vars.Energy.BaseValue, owner);
        }
    }
}
