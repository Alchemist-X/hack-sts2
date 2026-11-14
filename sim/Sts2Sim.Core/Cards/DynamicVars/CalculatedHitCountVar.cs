namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool kernel K10). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Localization.DynamicVars/CalculatedHitCountVar.cs.
// A CalculatedVar (CalculationBase + CalculationExtra x multiplier) whose preview runs through the hit-count hooks like
// HitCountVar. It has no default name; cards key it themselves (e.g. "CalculatedHits", RhythmStrike / MelodicShot).
public class CalculatedHitCountVar : CalculatedVar
{
    // CalculatedHitCountVar.cs:9-12
    public CalculatedHitCountVar(string name)
        : base(name)
    {
    }

    // CalculatedHitCountVar.cs:14-17 UpdateCardPreview: HitCountVar.GetPreviewValue(card, (int)Calculate(target), runGlobalHooks)
    public decimal PreviewValue(CombatState cs, CardInstance card, CreatureState? target, bool runGlobalHooks = true)
        => HitCountVar.GetPreviewValue(cs, card, (int)Calculate(cs, card, target), runGlobalHooks);
}
