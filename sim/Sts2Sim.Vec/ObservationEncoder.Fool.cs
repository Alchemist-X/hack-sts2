using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.State;

namespace Sts2Sim.Vec;

// The Fool observation fields (v0.113.0, appended 2026-11-14; sim/VEC.md "Fool fields"): what the Fool combat bar, the
// IMPALED_POWER icon and the card texts show that the earlier buffers do not carry. Game UI read for "visible":
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Nodes.Combat/NFoolCombatUi.cs (bar visibility :162-175, arrows :177-209,
// melody symbols :218-262), NFoolArrowUi.cs (white when Retrieved, faded when Away, hidden when Destroyed),
// Nodes.Vfx/NImpaledArrowVfx.cs (one sprite per impaled arrow), Models.Powers/ImpaledPower.cs (DisplayAmount = HitCounter).
// Recorder 0.4.2 names the same things player.arrows {slots, retrieved, away, destroyed}, player.melody {wah, cho, ki,
// count} and enemy.impaled {arrows, hit_counter}. Nothing hidden is read: not the per-arrow DestroyAfterImpaled flag
// (QUIETUS; the UI does not draw it), not the arrows' slot order (the bar draws statuses only), no RNG, no draw order.
public static partial class ObservationEncoder
{
    // arrows: slot counts by status, then the three melody symbols (MelodyCmd.PlayedThisTurn, as NFoolCombatUi.cs:236
    // lights them) and how many are lit. A player without slots and melodies (every non-Fool state without a Shoot or
    // melody card) writes zeros, which is also what "the bar is hidden" encodes.
    private static void EncodeArrows(CombatState cs, PlayerState player, Span<int> arrows)
    {
        var slots = player.Arrows;
        int retrieved = 0;
        int away = 0;
        int destroyed = 0;
        for (int i = 0; i < slots.Count; i++)
        {
            switch (slots[i].Status)
            {
                case ArrowStatus.Retrieved:
                    retrieved++;
                    break;
                case ArrowStatus.Away:
                    away++;
                    break;
                case ArrowStatus.Destroyed:
                    destroyed++;
                    break;
            }
        }
        arrows[ArrowCol.Slots] = slots.Count;
        arrows[ArrowCol.Retrieved] = retrieved;
        arrows[ArrowCol.Away] = away;
        arrows[ArrowCol.Destroyed] = destroyed;
        // ENCORE_POWER / MYTHIC_FORM_POWER (fool/int): the icon number and the tooltip's upgraded count, 0 without them.
        if (player.GetPower<EncorePower>() is { } encore)
        {
            arrows[ArrowCol.EncorePlaysLeft] = encore.PlaysRemaining;
        }
        if (player.GetPower<MythicFormPower>() is { } mythic)
        {
            arrows[ArrowCol.MythicFormUpgraded] = mythic.Upgraded;
        }
        if (cs.History.CardPlaysFinished.Count == 0)
        {
            return;
        }
        int wah = MelodyCmd.PlayedWahThisTurn(cs, player) ? 1 : 0;
        int cho = MelodyCmd.PlayedChoThisTurn(cs, player) ? 1 : 0;
        int ki = MelodyCmd.PlayedKiThisTurn(cs, player) ? 1 : 0;
        arrows[ArrowCol.MelodyWah] = wah;
        arrows[ArrowCol.MelodyCho] = cho;
        arrows[ArrowCol.MelodyKi] = ki;
        arrows[ArrowCol.MelodyN] = wah + cho + ki;
    }

    // enemy_arrows: row j = CombatState.Monsters[j] (the enemies row); the player's own IMPALED_POWER on it
    // (ArrowCmd.GetImpaledPowerOf = the game's `GetPowerInstances<ImpaledPower>().FirstOrDefault(p => p.Applier ==
    // player.Creature)`, ArrowCmd.cs:191). Dead and non-enemy slots stay zero, as in `enemies`.
    private static void EncodeEnemyArrows(CombatState cs, PlayerState player, Span<int> table)
    {
        if (player.Arrows.Count == 0)
        {
            return; // no slot, no arrow can be in an enemy
        }
        int w = Schema.EnemyArrowFields.Length;
        var monsters = cs.Monsters;
        int n = Math.Min(monsters.Count, Caps.Enemies);
        for (int j = 0; j < n; j++)
        {
            var m = monsters[j];
            if (!m.IsEnemy || !m.IsAlive || ArrowCmd.GetImpaledPowerOf(m, player) is not { } impaled)
            {
                continue;
            }
            var row = table.Slice(j * w, w);
            row[EaCol.ImpaledArrows] = impaled.ArrowCount;
            row[EaCol.HitCounter] = impaled.HitCounter;
        }
    }

    // hand_calc: row i = Hand.Cards[i] (the hand rows; overflowing cards are already flagged by EncodeHand).
    private static void EncodeHandCalc(CombatState cs, Span<int> table)
    {
        int w = Schema.HandCalcFields.Length;
        var cards = cs.Player.Hand.Cards;
        int n = Math.Min(cards.Count, Caps.Hand);
        for (int i = 0; i < n; i++)
        {
            var card = cards[i];
            var row = table.Slice(i * w, w);
            row[HcCol.HitsPreview] = HitsPreview(cs, card);
            var all = card.Vars.All;
            for (int k = 0; k < all.Count; k++)
            {
                // the first plain CalculatedVar (CalculatedCards, CalculatedStretch, CalculatedShivs, ...): calculated
                // damage / block / hits are subclasses, previewed in hand_f / hand_dmg / hits_preview. The game's preview is
                // CalculatedVar.UpdateCardPreview: PreviewValue = Calculate(target) (Localization.DynamicVars/CalculatedVar.cs:62-65),
                // no hooks; the hand shows it untargeted.
                if (all[k].GetType() == typeof(CalculatedVar) && all[k] is CalculatedVar { HasMultiplier: true } calc
                    && calc.Name != CalculatedHitsName)
                {
                    row[HcCol.CalcVarId] = Vocab.CardVar(calc.Name);
                    row[HcCol.CalcValue] = (int)calc.Calculate(cs, card, null);
                    break;
                }
            }
        }
    }

    private const string CalculatedHitsName = "CalculatedHits";

    // The hit count the card text shows in the hand (untargeted), with the global hooks (THUMBSCREW, ...):
    // - a HitCountVar "HitCount" or a CalculatedHitCountVar: CardPreview.Hits (HitCountVar.cs:23-39, CalculatedHitCountVar.cs:14-17);
    // - under the v0.113.0 rules, the older ports that keep the game's hit count in another var class: a plain
    //   CalculatedVar "CalculatedHits" (v0.113.0 declares all 14 such vars as CalculatedHitCountVar("CalculatedHits"),
    //   Models.Cards/*.cs) and the "Repeat" var of CardInstance.RepeatVarIsGameHitCount (the game's HitCountVar): the same
    //   hooked preview of their value; under v0.111.0 rules their plain value;
    // - otherwise the `hand` hits column (PlayerView.HitCount for a card with a damage var, else 0).
    private static int HitsPreview(CombatState cs, CardInstance card)
    {
        if (CardPreview.Hits(cs, card, null) is { } hooked)
        {
            return (int)hooked;
        }
        var vars = card.Vars;
        int? plain = null;
        if (vars.TryGet(CalculatedHitsName) is CalculatedVar { HasMultiplier: true } calculated)
        {
            plain = (int)calculated.Calculate(cs, card, null);
        }
        else if (CardInstance.RepeatVarIsGameHitCount.Contains(card.Id) && vars.TryGet(DynamicVarSet.RepeatName) is { } repeat)
        {
            plain = repeat.IntValue;
        }
        if (plain is { } hits)
        {
            return cs.IsV0113 ? (int)HitCountVar.GetPreviewValue(cs, card, hits, runGlobalHooks: true) : hits;
        }
        return HasDamageVar(card) ? PlayerView.HitCount(card) ?? 0 : 0;
    }
}
