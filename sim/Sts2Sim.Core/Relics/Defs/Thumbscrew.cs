namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/Thumbscrew.cs:7. Event relic (MuseumOfTorture).
public sealed class Thumbscrew : RelicModel
{
    public const string RelicId = "THUMBSCREW";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    // Models.Relics/Thumbscrew.cs:11-25: the owner's multi-hit Attack cards hit once more
    public override int ModifyAttackHitCount(CombatState cs, AttackCommand attack, int hitCount)
    {
        if (hitCount <= 1)
        {
            return hitCount;
        }
        if (attack.ModelSource is not { Type: CardType.Attack } cardModel)
        {
            return hitCount;
        }
        if (!ReferenceEquals(CombatStatus.CardOwner(cs, cardModel), Owner))
        {
            return hitCount;
        }
        return hitCount + 1;
    }
}
