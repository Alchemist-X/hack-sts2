namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool kernel K10). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Localization.DynamicVars/HitCountVar.cs.
// The game's key is "HitCount" (:11 defaultName), which is also the key CardInstance.CompareVarBaseValues orders by
// (CardInstance.HitCountGameKey): a card that carries a HitCountVar is ordered under its own name, with no mapping. The
// v0.111.0-era cards whose sim "Repeat" stands for the game's HitCount stay on RepeatVar (CardInstance.RepeatVarIsGameHitCount);
// this class is for the new v0.113.0 content. Not version-gated: a plain var, read only by the cards that declare it.
public class HitCountVar : DynamicVar
{
    public const string DefaultName = CardInstance.HitCountGameKey;

    // HitCountVar.cs:13-16
    public HitCountVar(int hits)
        : base(DefaultName, hits)
    {
    }

    // HitCountVar.cs:18-21
    public HitCountVar(string name, int hits)
        : base(name, hits)
    {
    }

    /// <summary>
    /// HitCountVar.cs:28-39 GetPreviewValue: the hit count the card shows. Without global hooks, or when the card is not in
    /// a combat pile (CardModel.CombatState == null, Models/CardModel.cs:1118-1129), the base hits; otherwise
    /// Hook.ModifyAttackHitCount on a 0-damage attack from the card with no CardPlay (DamageCmd.Attack(0m).FromCard(card, null)).
    /// Pure: nothing is executed.
    /// </summary>
    public static decimal GetPreviewValue(CombatState? cs, CardInstance card, int hits, bool runGlobalHooks)
    {
        ArgumentNullException.ThrowIfNull(card);
        if (!runGlobalHooks)
        {
            return hits;
        }
        if (cs == null || !card.IsInCombat(cs))
        {
            return hits;
        }
        return Hook.ModifyAttackHitCount(cs, DamageCmd.Attack(cs, 0m).FromCard(card, null), hits);
    }

    // HitCountVar.cs:23-26 UpdateCardPreview
    public decimal PreviewValue(CombatState? cs, CardInstance card, bool runGlobalHooks = true) => GetPreviewValue(cs, card, IntValue, runGlobalHooks);
}
