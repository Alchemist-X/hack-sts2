namespace Sts2Sim.Core.Relics;

public sealed class NewLeaf : RelicModel
{
    public const string RelicId = "NEW_LEAF";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Ancient;

    public override bool HasUponPickupEffect => true;

    protected override IEnumerable<DynamicVar> CanonicalVars => new[]
    {
        new CardsVar(1)
    };

    public const string StandaloneSite = "NewLeaf.AfterObtained: no PlayerRng (standalone combat); transforms skipped";

    public override void AfterObtained(RunState rs)
    {
        var rng = Owner.PlayerRng;
        if (rng == null)
        {
            rs.Fidelity.Record(FidelityFlag.ApproximatedRule, StandaloneSite);
            return;
        }
        var prefs = new CardSelectorPrefs(CardSelectorPrefs.TransformSelectionPrompt, DynamicVars.Cards.IntValue);
        var val2 = RelicDeckPromptsR91.FromDeckForTransformation(rs, Owner, prefs, RelicId).ToList();
        foreach (var current in val2)
        {
            // v0.113.0: Owner.PlayerRng.Transformations (Models.Relics/NewLeaf.cs:102; was RunState.Rng.Niche)
            CardCmd.TransformToRandom(rs, current, rng.Transformations);
        }
    }
}
