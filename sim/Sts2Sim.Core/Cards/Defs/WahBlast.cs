using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4; ported with the melody kernel K9 as its Wah example). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahBlast.cs: cost 2, Attack, Uncommon, AllEnemies (:157), tag
// Wah (:122), Damage 14 Move (:140), +4 on upgrade (:178). OnPlay (:71-89): hits every opponent 2 times when a Cho or a Ki
// card was played this turn (HitsTwice, :144-154: MelodyCmd.PlayedChoThisTurn || PlayedKiThisTurn), else once. The hit
// count is read before the attack, so this play itself (a Wah card, still unfinished) never counts. Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahBlast : CardDef
{
    public const string CardId = "WAH_BLAST";
    public const int Cost = 2;
    public const decimal BaseDamage = 14m;
    public const decimal DamageUpgrade = 4m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah });

    public WahBlast()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AllEnemies)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    // WahBlast.cs:144-154
    public static bool HitsTwice(CombatState cs, PlayerState owner)
        => MelodyCmd.PlayedChoThisTurn(cs, owner) || MelodyCmd.PlayedKiThisTurn(cs, owner);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var wahBlast = play.Card;
        int hitCount = !HitsTwice(cs, wahBlast.Owner) ? 1 : 2;
        DamageCmd.Attack(cs, wahBlast.Vars.Damage.BaseValue).WithHitCount(hitCount).FromCard(wahBlast, play).TargetingAllOpponents().Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}
