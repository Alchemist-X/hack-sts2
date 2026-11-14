using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/KiWhip.cs:
// cost 1, Attack, Common, AnyEnemy (:167). Vars (:148-152): DamageVar(5, Move), EnergyVar(2). Tag Ki: the game declares it
// through a `Tags` override (:154), not CanonicalTags; the sim reads tags only from CanonicalTags (MelodyCmd, KI_VERSE_POWER),
// and CardModel.Tags defaults to CanonicalTags (Models/CardModel.cs, read through decompiled-d009478a CardModel.cs:614), so the
// observable tag set is the same. OnPlay (:74-103): melody VFX (not ported), attack the target with Damage, then
// ENERGY_NEXT_TURN_POWER Energy (applier and source: the owner and this card). Upgrade (:186-190): Damage +1, Energy +1.
[VersionExclusive("0.113.0")]
public sealed class KiWhip : CardDef
{
    public const string CardId = "KI_WHIP";
    public const int Cost = 1;
    public const decimal BaseDamage = 5m;
    public const int BaseEnergy = 2;
    public const decimal DamageUpgrade = 1m;
    public const decimal EnergyUpgrade = 1m;

    // KiWhip.cs:154 `Tags => { CardTag.Ki }`
    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Ki });

    public KiWhip()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    // KiWhip.cs:148-152
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // KiWhip.cs:74
        var kiWhip = play.Card;
        var owner = kiWhip.Owner;
        // KiWhip.cs:75-102
        DamageCmd.Attack(cs, kiWhip.Vars.Damage.BaseValue).FromCard(kiWhip, play).Targeting(target).Execute();
        // KiWhip.cs:103
        PowerCmd.Apply<EnergyNextTurnPower>(cs, owner, kiWhip.Vars.Energy.BaseValue, owner, kiWhip);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade); // KiWhip.cs:188
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade); // KiWhip.cs:189
    }
}
