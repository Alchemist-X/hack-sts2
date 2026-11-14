namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3; Fool2Epoch). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Quiver.cs,
// read through decompiled-d009478a Models.Cards/Quiver.cs. Cost 1, Power, Rare, Self (:88). Vars (:85): RepeatVar(1) - the game's
// own key "Repeat" (this is a real RepeatVar in the game, not a HitCount stand-in). OnPlay (:61-64): for i < Repeat.BaseValue,
// ArrowCmd.GainArrowSlot(Owner); each new slot is available at once. Upgrade (:105-107): Repeat +1. TriggerAnim is UI.
[VersionExclusive("0.113.0")]
public sealed class Quiver : CardDef
{
    public const string CardId = "QUIVER";
    public const int Cost = 1;
    public const int BaseSlots = 1;
    public const decimal SlotsUpgrade = 1m;

    public Quiver()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new RepeatVar(BaseSlots)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        for (int i = 0; i < card.Vars.Repeat.BaseValue; i++)
        {
            ArrowCmd.GainArrowSlot(owner);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Repeat.UpgradeValueBy(SlotsUpgrade);
    }
}
