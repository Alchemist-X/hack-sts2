namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Coda.cs:
// cost 6, Attack, Rare, AnyEnemy (:130), no tag. Var (:127): DamageVar(40, Move). OnPlay (:68-95): cast animation (not
// ported), attack the target with Damage. Its own TryModifyEnergyCostInCombat (:134-151): for this card only, a cost above 0
// is lowered by 2 x MelodyCmd.MelodiesThisTurn(owner) (_costReductionPerMelody = 2), floor 0; with no melody it returns false
// and leaves the cost alone. Upgrade (:169-172): Damage +15 (cost unchanged). ShouldGlowGoldInternal is UI.
[VersionExclusive("0.113.0")]
public sealed class Coda : CardDef
{
    public const string CardId = "CODA";
    public const int Cost = 6;
    public const decimal BaseDamage = 40m;
    public const decimal DamageUpgrade = 15m;
    public const int CostReductionPerMelody = 2;

    public Coda()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override AbstractModel? CreateListener(CardInstance card) => new Listener(card);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // Coda.cs:68
        var coda = play.Card;
        DamageCmd.Attack(cs, coda.Vars.Damage.BaseValue).FromCard(coda, play).Targeting(target).Execute(); // Coda.cs:84-86
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade); // Coda.cs:171
    }

    private sealed class Listener : CardListener
    {
        public Listener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new Listener(newOwner);

        // Coda.cs:134-151
        public override bool TryModifyEnergyCostInCombat(CombatState cs, CardInstance card, decimal originalCost, out decimal modifiedCost)
        {
            modifiedCost = originalCost;
            if (!ReferenceEquals(card, Card))
            {
                return false;
            }
            if (originalCost <= 0m)
            {
                return false;
            }
            int num = CostReductionPerMelody * MelodyCmd.MelodiesThisTurn(cs, Card.Owner);
            if (num == 0)
            {
                return false;
            }
            modifiedCost = Math.Max(0m, originalCost - num);
            return true;
        }
    }
}
