namespace Sts2Sim.Core.Cards.Enchantments;

// FROZEN COPY (v0.111.0 rules) of Cards/Enchantments/Defs/Swift.cs as of commit 06a2c25 (pre-migration), class renamed.
// v0.111.0 Models.Enchantments/Swift.cs: OnPlay sets Status Disabled before drawing, and there is no AfterCardPlayed override
// (v0.113.0 Swift.cs:102-111 disables in AfterCardPlayed instead). A frozen copy because the hook set changed. See
// docs/version-migration-playbook.md "Gating old rules".
[RulesUntil(GameVersions.V0111)]
public sealed class SwiftV0111 : EnchantmentModel
{
    public const string EnchantmentId = "SWIFT";

    public override string Id => EnchantmentId;

    public override void OnPlay(CombatState cs, CardPlay? cardPlay)
    {
        if (Status == EnchantmentStatus.Normal)
        {
            Status = EnchantmentStatus.Disabled;
            CardPileCmd.Draw(cs, Amount, Card!.Owner);
        }
    }
}
