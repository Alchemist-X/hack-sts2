namespace Sts2Sim.Core.Relics;

public sealed class Astrolabe : RelicModel
{
    public const string RelicId = "ASTROLABE";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Ancient;

    public override bool HasUponPickupEffect => true;

    protected override IEnumerable<DynamicVar> CanonicalVars => new[]
    {
        new CardsVar(3)
    };

    public const string StandaloneSite = "Astrolabe.AfterObtained: no PlayerRng (standalone combat); transforms skipped";

    public override void AfterObtained(RunState rs)
    {
        var rng = Owner.PlayerRng;
        if (rng == null && rs.IsV0113)
        {
            rs.Fidelity.Record(FidelityFlag.ApproximatedRule, StandaloneSite);
            return;
        }
        var prefs = new CardSelectorPrefs(CardSelectorPrefs.TransformSelectionPrompt, DynamicVars.Cards.IntValue);
        var val2 = RelicDeckPromptsR91.FromDeckForTransformation(rs, Owner, prefs, RelicId).ToList();
        foreach (var current in val2)
        {
            // v0.113.0: Owner.PlayerRng.Transformations (Models.Relics/Astrolabe.cs:102; was RunState.Rng.Niche)
            var cardModel = CardFactory.CreateRandomCardForTransform(rs, current, false, TransformRng(rs, rng));
            CardCmd.Upgrade(null, cardModel);
            CardCmd.Transform(rs, current, cardModel);
        }
    }

    // v0.113.0 draws on PlayerRng.Transformations; a v0.111.0 run keeps RunState.Rng.Niche (old recordings replay unchanged)
    private static Sts2Sim.Core.Random.Rng TransformRng(RunState rs, PlayerRngSet? rng) => rs.IsV0113 ? rng!.Transformations : rs.Rng.Niche;
}
