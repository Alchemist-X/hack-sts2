namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/BowSmack.cs (178
// lines), read through decompiled-d009478a Models.Cards/BowSmack.cs. Cost 1, Attack, Common, AnyEnemy (:155), DamageVar(8, Move)
// then EnergyVar(1) (:148-151), damage +3 on upgrade (:174-176; the energy does not upgrade). OnPlay: reads whether the target
// has any player's IMPALED_POWER BEFORE the hit (:75, ArrowCmd.CreatureIsImpaledByArrow), deals the damage (:76, a plain
// attack, not FromArrow), then gains Energy.IntValue energy if the target was impaled (:97). ShouldGlowGoldInternal (:129-138)
// is UI.
[VersionExclusive("0.113.0")]
public sealed class BowSmack : CardDef
{
    public const string CardId = "BOW_SMACK";
    public const int Cost = 1;
    public const decimal BaseDamage = 8m;
    public const decimal DamageUpgrade = 3m;
    public const int BaseEnergy = 1;

    public BowSmack()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        bool wasImpaled = ArrowCmd.CreatureIsImpaledByArrow(target); // :75
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute(); // :76
        if (wasImpaled)
        {
            PlayerCmd.GainEnergy(cs, card.Vars.Energy.IntValue, CombatStatus.CardOwner(cs, card)); // :97
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}
