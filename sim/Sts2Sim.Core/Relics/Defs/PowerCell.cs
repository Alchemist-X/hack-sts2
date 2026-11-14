namespace Sts2Sim.Core.Relics;

public sealed class PowerCell : RelicModel
{
    public const string RelicId = "POWER_CELL";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Rare;

    protected override IEnumerable<DynamicVar> CanonicalVars => new[]
    {
        new CardsVar(2)
    };

    public override void BeforeSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!participants.Contains(Owner) || Owner.TurnNumber > 1)
        {
            return;
        }
        if (!cs.IsV0113)
        {
            // v0.111.0 Models.Relics/PowerCell.cs:59: one shuffle of all zero-cost cards
            var oldCards = Owner.DrawPile.Cards
                .Where(c => !c.EnergyCost.CostsX && c.EnergyCost.GetWithModifiers(CostModifiers.Local) == 0)
                .ToList()
                .StableShuffle(cs.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(cs))
                .Take(DynamicVars.Cards.IntValue)
                .ToList();
            CardPileCmd.Add(cs, oldCards, PileType.Hand);
            return;
        }
        // v0.113.0: Models.Relics/PowerCell.cs:59-60 shuffles the non-Innate zero-cost cards first, then the Innate ones
        // (two shuffles, in that order), and takes from that concatenation, so Innate cards are picked last.
        var zeroCost = Owner.DrawPile.Cards
            .Where(c => !c.EnergyCost.CostsX && c.EnergyCost.GetWithModifiers(CostModifiers.Local) == 0)
            .ToList();
        var nonInnate = zeroCost.Where(c => !c.Keywords(cs).Contains(CardKeyword.Innate)).ToList()
            .StableShuffle(cs.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(cs));
        var innate = zeroCost.Where(c => c.Keywords(cs).Contains(CardKeyword.Innate)).ToList()
            .StableShuffle(cs.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(cs));
        var cards = nonInnate.Concat(innate)
            .Take(DynamicVars.Cards.IntValue)
            .ToList();
        CardPileCmd.Add(cs, cards, PileType.Hand);
    }
}
