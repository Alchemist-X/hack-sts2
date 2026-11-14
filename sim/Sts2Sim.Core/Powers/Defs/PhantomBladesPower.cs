namespace Sts2Sim.Core.Powers;

public sealed class PhantomBladesPower : PowerModel
{
    public const string PowerId = "PHANTOM_BLADES_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // v0.113.0: Retain is now a dynamic keyword while the power is on its owner (Models.Powers/PhantomBladesPower.cs:31-42),
    // replacing the v0.111.0 permanent CardCmd.ApplyKeyword in AfterCardEnteredCombat / AfterApplied. AfterApplied and
    // AfterRemoved (:44-54) only raise KeywordsChanged on the shivs (UI), which the sim does not model.
    public override bool TryModifyKeywordsInCombat(CombatState cs, CardInstance card, ISet<CardKeyword> keywords)
    {
        if (!ReferenceEquals(CombatStatus.CardOwner(cs, card), Owner as PlayerState))
        {
            return false;
        }
        if (!card.HasTag(CardTag.Shiv))
        {
            return false;
        }
        return keywords.Add(CardKeyword.Retain);
    }

    public override decimal ModifyDamageAdditive(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (!props.IsPoweredAttack())
        {
            return 0m;
        }
        if (cardSource == null || !cardSource.HasTag(CardTag.Shiv))
        {
            return 0m;
        }
        if (!ReferenceEquals(dealer, Owner))
        {
            return 0m;
        }
        var cs = rs.Combat!;
        var owner = Owner;
        int num = cs.History.CountOf<CardPlayFinishedEntry>(e => e.Stamp.HappenedThisTurn(cs) && IsShiv(e.CardPlay.CardId) && owner is PlayerState p && e.CardPlay.PlayerId == p.CombatId);
        if (num > 0)
        {
            return 0m;
        }
        return Amount;
    }

    private static bool IsShiv(string cardId)
        => CardRegistry.TryGet(cardId, out var def) && def.CanonicalTags.Contains(CardTag.Shiv);
}
