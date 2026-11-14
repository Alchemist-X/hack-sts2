using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahSymphony.cs:
// cost 2, Attack, Rare, AllEnemies (:146), tag Wah (:124), vars CalculationBase 6, ExtraDamage 4, CalculatedDamage Move in
// this order (:138-140), upgrade ExtraDamage +2 (:167). The multiplier (:140) counts the owner's cards in all five combat
// piles (PlayerCombatState.AllCards = Hand, Draw, Discard, Exhaust, Play; Entities.Players/PlayerCombatState.cs:111-123)
// that carry a Wah, Cho or Ki tag, so the card being played (in the play pile) counts itself. OnPlay (:87): one hit of the
// calculated damage on every opponent. Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahSymphony : CardDef
{
    public const string CardId = "WAH_SYMPHONY";
    public const int Cost = 2;
    public const decimal CalculationBase = 6m;
    public const decimal ExtraDamage = 4m;
    public const decimal ExtraDamageUpgrade = 2m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah });

    // WahSymphony.cs:140 (c.Tags is CanonicalTags unless a card overrides Tags; KERNEL.md: melody cards keep their tags in
    // CanonicalTags, which CardInstance.HasTag reads)
    private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> MelodyCardsInCombatPiles = static (_, card, _) =>
    {
        int count = 0;
        var piles = card.Owner.AllPiles;
        for (int p = 0; p < piles.Count; p++)
        {
            foreach (var c in piles[p].Cards)
            {
                if (c.HasTag(CardTag.Wah) || c.HasTag(CardTag.Cho) || c.HasTag(CardTag.Ki))
                {
                    count++;
                }
            }
        }
        return count;
    };

    public WahSymphony()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AllEnemies)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CalculationBaseVar(CalculationBase),
        new ExtraDamageVar(ExtraDamage),
        new CalculatedDamageVar(ValueProp.Move).WithMultiplier(MelodyCardsInCombatPiles)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var wahSymphony = play.Card;
        var calculatedDamage = wahSymphony.Vars.CalculatedDamage;
        // WahSymphony.cs:87
        DamageCmd.Attack(cs, (c, t) => calculatedDamage.Calculate(c, wahSymphony, t)).FromCard(wahSymphony, play).TargetingAllOpponents().Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.ExtraDamage.UpgradeValueBy(ExtraDamageUpgrade);
    }
}
