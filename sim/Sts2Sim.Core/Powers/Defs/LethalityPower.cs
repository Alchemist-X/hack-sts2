namespace Sts2Sim.Core.Powers;

public sealed class LethalityPower : PowerModel
{
    public const string PowerId = "LETHALITY_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override decimal ModifyDamageMultiplicative(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (!props.IsPoweredAttack())
        {
            return 1m;
        }
        if (cardSource == null)
        {
            return 1m;
        }
        var cs = rs.Combat!;
        if (!ReferenceEquals(CombatStatus.CardOwnerCreature(cs, cardSource), Owner))
        {
            return 1m;
        }
        var pile = cardSource.GetCombatPile(cs);
        if (pile != null && pile.Type == PileType.Play && cardSource.CurrentPlayIndex > 0)
        {
            return 1m;
        }
        var owner = Owner;
        int num = cs.History.CountOf<CardPlayStartedEntry>(e => e.Stamp.HappenedThisTurn(cs) && e.CardPlay.CardType == CardType.Attack && owner is PlayerState p && e.CardPlay.PlayerId == p.CombatId);
        // v0.113.0: Models.Powers/LethalityPower.cs:44 adds `cardPlay != null`; v0.111.0 LethalityPower.cs:44 has no such test.
        int num2 = pile != null && pile.Type == PileType.Play && (!rs.IsV0113 || cardPlay != null) ? 1 : 0;
        if (num > num2)
        {
            return 1m;
        }
        return 1m + (decimal)Amount / 100m;
    }
}
