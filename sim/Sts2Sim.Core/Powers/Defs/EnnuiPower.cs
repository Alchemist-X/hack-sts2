using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C7; source ENNUI). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/EnnuiPower.cs: Buff (:95), Counter (:97), var Cards starting at 0
// (:99). ModifyHandDraw (:115-122): + Amount for the owner. BeforeHandDraw (:102, state machine :55-63): for the owner, Cards
// new SADNESS cards into the hand with the player as creator. IncrementSadnessAmount (:124-130): Cards += 1 (ENNUI calls it
// after each apply). The game's Cards var is power state; powers in the simulator have no DynamicVarSet, so it is the value
// field SadnessAmount, copied by MemberwiseClone and hashed in WriteExtraCanonical (a new power: no existing hash moves).
[VersionExclusive("0.113.0")]
public sealed class EnnuiPower : PowerModel
{
    public const string PowerId = "ENNUI_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    /// <summary>The game's DynamicVars.Cards.BaseValue (EnnuiPower.cs:99, CardsVar(0)).</summary>
    public decimal SadnessAmount { get; private set; }

    // EnnuiPower.cs:124-130
    public void IncrementSadnessAmount()
    {
        SadnessAmount += 1m;
    }

    // EnnuiPower.cs:115-122
    public override decimal ModifyHandDraw(CombatState cs, PlayerState player, decimal count)
    {
        if (!ReferenceEquals(player, Owner as PlayerState))
        {
            return count;
        }
        return count + Amount;
    }

    // EnnuiPower.cs:55-63
    public override void BeforeHandDraw(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner as PlayerState))
        {
            return;
        }
        var cards = new List<CardInstance>();
        for (int i = 0; i < SadnessAmount; i++)
        {
            cards.Add(cs.CreateCard(Sadness.CardId, player));
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, cards, PileType.Hand, player);
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteDecimal(SadnessAmount);
    }
}
