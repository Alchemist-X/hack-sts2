using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/KiHop.cs:
// cost 1, Attack, Common, AnyEnemy (:199), tag Ki (:171-177). Vars (:182-186): DamageVar(7, Move), CardsVar(2). OnPlay
// (:79-123): melody VFX (not ported); wasImpaled = ArrowCmd.CreatureIsImpaledByArrow(target) read BEFORE the attack (:123,
// any player's arrow); attack the target with Damage; then, if it was impaled, draw Cards (:110). A target the hit kills (whose
// arrows are dislodged) still draws, and a target first impaled by this hit does not. Upgrade (:218-222): Damage +1, Cards +1.
// ShouldGlowGoldInternal (:160-167) is UI.
[VersionExclusive("0.113.0")]
public sealed class KiHop : CardDef
{
    public const string CardId = "KI_HOP";
    public const int Cost = 1;
    public const decimal BaseDamage = 7m;
    public const int BaseCards = 2;
    public const decimal DamageUpgrade = 1m;
    public const decimal CardsUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Ki });

    public KiHop()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    // KiHop.cs:182-186
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // KiHop.cs:79
        var kiHop = play.Card;
        bool wasImpaled = ArrowCmd.CreatureIsImpaledByArrow(target); // KiHop.cs:123
        DamageCmd.Attack(cs, kiHop.Vars.Damage.BaseValue).FromCard(kiHop, play).Targeting(target).Execute(); // KiHop.cs:124-130
        if (wasImpaled)
        {
            CardPileCmd.Draw(cs, kiHop.Vars.Cards.BaseValue, kiHop.Owner); // KiHop.cs:108-110
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade); // KiHop.cs:220
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade); // KiHop.cs:221
    }
}
