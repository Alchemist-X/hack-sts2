using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/MythicFormPower.cs
// (read through decompiled-d009478a Models.Powers/MythicFormPower.cs; GAPS.md section 10): Buff (:140), Counter (:142), var
// DynamicVar "Upgraded" 0 (:144), IncrementUpgraded() adds 1 to it (:163). BeforeHandDraw of its own player (:82-101): read
// upgradedCount = Upgraded once; Amount times: NextItem on CombatCardSelection over TarotCards.All filtered by IsAllowedInRun
// (in TarotCards order, :93); if a card came back, create it for the player, upgrade it when i < upgradedCount (:97-99), and add
// it to the hand as a generated card (:101). Flash is not ported.
//
// Sim state: Upgraded is a plain int (cloned by MemberwiseClone) and hashed in WriteExtraCanonical, so it only touches the hash of
// states that hold this power.
[VersionExclusive("0.113.0")]
public sealed class MythicFormPower : PowerModel
{
    public const string PowerId = "MYTHIC_FORM_POWER";

    public const string UpgradedKey = "Upgraded";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    /// <summary>The game's DynamicVars["Upgraded"] (MythicFormPower.cs:144): how many of each turn's tarots come upgraded.</summary>
    public int Upgraded { get; private set; }

    // MythicFormPower.cs:163-167
    public void IncrementUpgraded()
    {
        Upgraded++;
    }

    public override void BeforeHandDraw(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner as PlayerState))
        {
            return;
        }
        int upgradedCount = Upgraded; // MythicFormPower.cs:82
        for (int i = 0; i < Amount; i++)
        {
            // MythicFormPower.cs:93
            var cardModel = cs.Rng.CombatCardSelection.NextItem((IReadOnlyList<CardDef>)TarotCards.AllowedInRun(cs.Run));
            if (cardModel != null)
            {
                var card = cs.CreateCard(cardModel, player);
                if (i < upgradedCount)
                {
                    CardCmd.Upgrade(cs, card); // MythicFormPower.cs:97-99
                }
                CardPileCmd.AddGeneratedCardToCombat(cs, card, PileType.Hand, player); // MythicFormPower.cs:101
            }
        }
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteInt32(Upgraded);
    }
}
