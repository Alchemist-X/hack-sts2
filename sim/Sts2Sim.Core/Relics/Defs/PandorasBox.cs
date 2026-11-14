namespace Sts2Sim.Core.Relics;

public sealed class PandorasBox : RelicModel
{
    public const string RelicId = "PANDORAS_BOX";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Ancient;

    public override bool HasUponPickupEffect => true;

    public const string StandaloneSite = "PandorasBox.AfterObtained: no PlayerRng (standalone combat); transforms skipped";

    public override void AfterObtained(RunState rs)
    {
        var rng = Owner.PlayerRng;
        if (rng == null)
        {
            rs.Fidelity.Record(FidelityFlag.ApproximatedRule, StandaloneSite);
            return;
        }
        var originals = Owner.Deck.Where(c => c != null && c.IsBasicStrikeOrDefend && c.IsRemovable).ToList();
        var transformations = new List<CardTransformation>(originals.Count);
        // v0.113.0: Owner.PlayerRng.Transformations (Models.Relics/PandorasBox.cs:50; was RunState.Rng.Niche)
        foreach (var c in originals)
        {
            transformations.Add(new CardTransformation(null, c, CardFactory.CreateRandomCardForTransform(rs, c, false, rng.Transformations)));
        }
        CardCmd.Transform(rs, transformations, null);
    }
}
