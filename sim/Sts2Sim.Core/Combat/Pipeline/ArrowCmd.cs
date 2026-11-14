namespace Sts2Sim.Core.Combat.Pipeline;

/// <summary>
/// v0.113.0 Commands/ArrowCmd.cs (Fool arrows). Line numbers are the reference-assembly decompile
/// (decompiled-d009478a Commands/ArrowCmd.cs, 296 lines); the flat output/decompiled/v0.113.0 file has the same bodies at
/// :1130-1317 with the async state machines at :82-1129. UI parts (screen shake, NImpaledArrowVfx, attacker-anim callbacks,
/// CustomScaledWait) and CombatHistory.ArrowShot (no reader in the game) are not ported.
///
/// Rules: a shot takes the LAST available slot and always fires AfterArrowShot (arrow null when none is available). With no
/// arrow the attack is not executed (ShootArrowAtTarget returns false). Impale: run the attack, find or apply the applier's
/// IMPALED_POWER (amount 1), add the arrow, AfterArrowImpaled, then destroy the arrow (DestroyAfterImpaled) or, if the target
/// died, dislodge it. Arrows come back only by dislodging (3 powered hits, death, escape, RECALL/UPROOT/WREST).
/// </summary>
public static class ArrowCmd
{
    // :31-34 `player.PlayerCombatState?.GainArrow()`.
    public static ArrowSlot GainArrowSlot(PlayerState player)
    {
        ArgumentNullException.ThrowIfNull(player);
        return player.GainArrow();
    }

    // :36-48
    private static void RetrieveArrow(ArrowSlot arrowSlot)
    {
        if (arrowSlot.Status == ArrowStatus.Destroyed)
        {
            throw new InvalidOperationException("Destroyed arrows cannot be retrieved");
        }
        if (arrowSlot.Status == ArrowStatus.Retrieved)
        {
            throw new InvalidOperationException("This arrow has already been retrieved");
        }
        arrowSlot.Status = ArrowStatus.Retrieved;
        arrowSlot.DestroyAfterImpaled = false;
    }

    // :55-58
    public static bool PlayerHasAnyArrows(PlayerState player) => TryGetNextArrowToShoot(player) != null;

    // :63-66
    public static int GetAvailableArrowCount(PlayerState player) => player.AvailableArrowCount;

    // :68-75 `Arrows.LastOrDefault(a => a.IsAvailable)`.
    private static ArrowSlot? TryGetNextArrowToShoot(PlayerState player)
    {
        var arrows = player.Arrows;
        for (int i = arrows.Count - 1; i >= 0; i--)
        {
            if (arrows[i].IsAvailable)
            {
                return arrows[i];
            }
        }
        return null;
    }

    // :77-80
    public static bool CreatureIsImpaledByArrow(CreatureState creature) => creature.GetPower<ImpaledPower>() != null;

    // :82-89
    public static bool CreatureIsImpaledByPlayersArrow(CreatureState creature, PlayerState player) => GetImpaledPowerOf(creature, player) != null;

    // `target.GetPowerInstances<ImpaledPower>().FirstOrDefault(p => p.Applier == player.Creature)` (:191, :235, :259).
    public static ImpaledPower? GetImpaledPowerOf(CreatureState creature, PlayerState player)
    {
        var powers = creature.Powers;
        for (int i = 0; i < powers.Count; i++)
        {
            if (powers[i] is ImpaledPower impaled && impaled.ApplierId == player.CombatId)
            {
                return impaled;
            }
        }
        return null;
    }

    // :102-114: the Func variant (BLOSSOM_SHOT, RAIN_SHOT). Returns whether an arrow was shot.
    public static bool ShootArrowAtTarget(CombatState cs, CreatureState target, PlayerState player, CardInstance? card, Action? actionToPerform = null)
    {
        if (target.IsDead)
        {
            return false;
        }
        var arrow = TryShootArrow(cs, player, card);
        if (arrow != null)
        {
            ImpaleTarget(cs, target, arrow, actionToPerform, card);
        }
        return arrow != null;
    }

    // :127-139: the AttackCommand variant. The command is executed only when an arrow was shot (no arrow, no attack).
    public static bool ShootArrowAtTarget(CombatState cs, CreatureState target, PlayerState player, AttackCommand attackCommand)
    {
        ArgumentNullException.ThrowIfNull(attackCommand);
        if (target.IsDead)
        {
            return false;
        }
        var arrow = TryShootArrow(cs, player, CardPlayCard(attackCommand));
        if (arrow != null)
        {
            ImpaleTarget(cs, target, arrow, attackCommand);
        }
        return arrow != null;
    }

    // :147-162. AfterArrowShot fires whether or not an arrow was available.
    public static ArrowSlot? TryShootArrow(CombatState cs, PlayerState player, CardInstance? source)
    {
        ArgumentNullException.ThrowIfNull(cs);
        ArgumentNullException.ThrowIfNull(player);
        if (!CombatStatus.IsAttached(cs, player))
        {
            // :149-153 `player.Creature.CombatState == null` -> null, no hook.
            return null;
        }
        var arrowSlot = TryGetNextArrowToShoot(player);
        if (arrowSlot != null)
        {
            arrowSlot.Status = ArrowStatus.Away;
        }
        Hook.AfterArrowShot(cs, player, arrowSlot, source);
        return arrowSlot;
    }

    // :169-207. AfterArrowImpaled gets source null on this path (:198); the dislodge on a kill gets the card (:205).
    private static void ImpaleTarget(CombatState cs, CreatureState target, ArrowSlot arrowSlot, AttackCommand attackCommand)
    {
        if (target.IsDead)
        {
            return;
        }
        var card = CardPlayCard(attackCommand);
        attackCommand.Execute();
        var impaledInstance = FindOrApplyImpaled(cs, target, arrowSlot, card);
        impaledInstance.AddArrow(arrowSlot);
        Hook.AfterArrowImpaled(cs, impaledInstance, arrowSlot, null);
        FinishImpale(cs, target, impaledInstance, arrowSlot, card);
    }

    // :214-251. AfterArrowImpaled gets the card on this path (:242).
    public static void ImpaleTarget(CombatState cs, CreatureState target, ArrowSlot arrowSlot, Action? actionToPerform, CardInstance? card)
    {
        if (target.IsDead)
        {
            return;
        }
        actionToPerform?.Invoke();
        var impaledInstance = FindOrApplyImpaled(cs, target, arrowSlot, card);
        impaledInstance.AddArrow(arrowSlot);
        Hook.AfterArrowImpaled(cs, impaledInstance, arrowSlot, card);
        FinishImpale(cs, target, impaledInstance, arrowSlot, card);
    }

    // :191-196 / :235-240: a new mutable IMPALED_POWER is applied with amount 1, applier = the arrow owner, cardSource = card.
    // PowerCmd.Apply does nothing for a creature that cannot receive powers (removed after dying to the attack, combat ending); the
    // game then keeps using the unattached instance, and so does the sim.
    private static ImpaledPower FindOrApplyImpaled(CombatState cs, CreatureState target, ArrowSlot arrowSlot, CardInstance? card)
    {
        var owner = arrowSlot.Owner;
        var impaledInstance = GetImpaledPowerOf(target, owner);
        if (impaledInstance == null)
        {
            impaledInstance = new ImpaledPower();
            PowerCmd.Apply(cs, impaledInstance, target, 1m, owner, card);
        }
        return impaledInstance;
    }

    // :199-206 / :243-250
    private static void FinishImpale(CombatState cs, CreatureState target, ImpaledPower impaledInstance, ArrowSlot arrowSlot, CardInstance? card)
    {
        if (arrowSlot.DestroyAfterImpaled)
        {
            DestroyArrow(cs, target, impaledInstance, arrowSlot);
        }
        else if (target.IsDead && impaledInstance.ContainsArrow(arrowSlot))
        {
            DislodgeArrow(cs, impaledInstance, card);
        }
    }

    // :253-262: RECALL / UPROOT / WREST. Throws if the target has no IMPALED_POWER; picks the player's own (First, throws if absent).
    public static void DislodgeArrow(CombatState cs, CreatureState target, PlayerState player, CardInstance? source)
    {
        if (!CreatureIsImpaledByArrow(target))
        {
            throw new InvalidOperationException("This creature has no arrow to dislodge");
        }
        var power = GetImpaledPowerOf(target, player) ?? throw new InvalidOperationException("Sequence contains no matching element");
        DislodgeArrow(cs, power, source);
        power.RemoveIfNoArrows(cs);
    }

    // :272-283: the oldest arrow leaves the power. A DestroyAfterImpaled arrow is destroyed (no hook, no retrieval); any other
    // fires AfterArrowDislodged and is then retrieved.
    public static void DislodgeArrow(CombatState cs, ImpaledPower impaledArrow, CardInstance? source)
    {
        var arrow = impaledArrow.RemoveFirstArrow(cs);
        if (arrow.DestroyAfterImpaled)
        {
            arrow.Status = ArrowStatus.Destroyed;
            return;
        }
        Hook.AfterArrowDislodged(cs, impaledArrow, arrow, source);
        RetrieveArrow(arrow);
    }

    // :285-295
    private static void DestroyArrow(CombatState cs, CreatureState target, ImpaledPower impaledInstance, ArrowSlot arrow)
    {
        if (arrow.Status == ArrowStatus.Destroyed)
        {
            return;
        }
        if (target.IsAlive)
        {
            impaledInstance.ForceRemoveArrow(cs, arrow);
        }
        arrow.Status = ArrowStatus.Destroyed;
    }

    // v0.113.0 Commands/CreatureCmd.cs:696-699 (decompiled-d009478a): Escape first runs DislodgeAllArrows(source null) on every
    // IMPALED_POWER of the escaping creature (a snapshot, `.ToList()`).
    public static void DislodgeAllArrowsOnEscape(CombatState cs, CreatureState creature)
    {
        var powers = creature.Powers;
        List<ImpaledPower>? impaled = null;
        for (int i = 0; i < powers.Count; i++)
        {
            if (powers[i] is ImpaledPower p)
            {
                (impaled ??= new List<ImpaledPower>(1)).Add(p);
            }
        }
        if (impaled == null)
        {
            return;
        }
        for (int i = 0; i < impaled.Count; i++)
        {
            impaled[i].DislodgeAllArrows(cs, null);
        }
    }

    // v0.113.0 Entities.Cards/CardPile.cs:266-273 (decompiled-d009478a :105-112): a Shoot card entering a combat pile while the
    // combat is in progress gives its owner one arrow slot when the owner's character has no base slots and no slot yet. Called by
    // CardPile.AddInternal's combat overload. The character comes from CharacterRegistry (unknown ids count as 0 base slots).
    public static void OnCardAddedToCombatPile(CombatState cs, CardPile pile, CardInstance card)
    {
        if (!pile.IsCombatPile || !cs.IsInProgress || !cs.IsV0113)
        {
            return;
        }
        if (!card.HasTag(CardTag.Shoot))
        {
            return;
        }
        var owner = CombatStatus.CardOwner(cs, card);
        if (owner.Arrows.Count != 0 || BaseArrowSlotCount(owner) != 0)
        {
            return;
        }
        GainArrowSlot(owner);
    }

    public static int BaseArrowSlotCount(PlayerState player)
        => CharacterRegistry.TryGet(player.CharacterId, out var character) ? character.BaseArrowSlotCount : 0;

    // `attackCommand.CardPlay.Card` (:133, :195, :205).
    private static CardInstance? CardPlayCard(AttackCommand attackCommand) => attackCommand.CardPlay?.Card;
}
