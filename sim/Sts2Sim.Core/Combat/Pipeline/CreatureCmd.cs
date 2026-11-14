namespace Sts2Sim.Core.Combat.Pipeline;

public static partial class CreatureCmd
{

    public const string HandlePlayerDeathFidelitySite = "CreatureCmd.HandlePlayerDeath: CardPileCmd.RemoveFromCombat(cards) batch (Commands/CardPileCmd.cs:2205-2460) replaced by per-card removal";

    public static MonsterState Add<T>(CombatState cs, string? slotName = null) where T : MonsterDef, new()
    {
        var probe = new T();
        var def = MonsterRegistry.TryGet(probe.Id, out var registered) ? registered : probe;
        return Add(cs, def, CombatSide.Enemy, slotName);
    }

    public static MonsterState Add(CombatState cs, MonsterDef monster, CombatSide side = CombatSide.Enemy, string? slotName = null)
    {
        ArgumentNullException.ThrowIfNull(monster);
        var creature = MonsterSpawner.SpawnForAdd(cs, monster, side, slotName);
        if (!CombatStatus.IsAttached(cs, creature))
        {
            Add(cs, creature);
        }
        return creature;
    }

    public static void Add(CombatState cs, CreatureState creature)
    {
        ArgumentNullException.ThrowIfNull(creature);
        if (!cs.IsInProgress)
        {
            throw new InvalidOperationException("Attempted to add a creature outside of combat.");
        }
        if (creature is not MonsterState monster)
        {
            throw new ArgumentException("Players join a sim combat through the CombatState constructor (Combat/CombatState.cs:703-707 AddPlayer); CreatureCmd.Add adds monsters and pets.", nameof(creature));
        }
        if (CombatStatus.IsAttached(cs, monster))
        {
            throw new InvalidOperationException("Creature is already in this combat, but AddCreature was called on it again.");
        }
        if (monster.Side == CombatSide.Player)
        {
            cs.AddAlly(monster);
        }
        else
        {
            cs.AddMonster(monster);
        }
        if (!CombatStatus.IsAttached(cs, monster))
        {
            throw new InvalidOperationException("CombatState must already contain creature.");
        }
        MonsterLifecycle.SetUpForCombat(cs, monster);
        if (monster.SlotName != null)
        {
            MonsterSpawner.SortEnemiesBySlotName(cs, EncounterOf(cs));
        }
        MonsterLifecycle.AfterCreatureAdded(cs, monster);
        if (cs.CurrentSide != CombatSide.Enemy)
        {
            MonsterLifecycle.PrepareForNextTurn(cs, monster, rollNewMove: false);
        }
        AppendToRoomHistory(cs, monster);
        Hook.AfterCreatureAddedToCombat(cs, monster);
    }

    // Commands/CreatureCmd.cs:302-307: an enemy added mid-combat is appended (once per id) to the MonsterIds of the
    // current map point's last room entry, so spawned-then-removed minions stay in the floor summary. The room entry
    // is a record shared with clones, hence copy-on-write.
    internal static void AppendToRoomHistory(CombatState cs, MonsterState monster)
    {
        if (monster.Side != CombatSide.Enemy)
        {
            return;
        }
        var history = cs.Run.CurrentMapPointHistoryEntry;
        if (history == null || history.Rooms.Count == 0)
        {
            return;
        }
        var last = history.Rooms[^1];
        string id = monster.Def.Id;
        if (last.MonsterIds.Contains(id))
        {
            return;
        }
        var ids = new List<string>(last.MonsterIds.Count + 1);
        ids.AddRange(last.MonsterIds);
        ids.Add(id);
        history.Rooms[^1] = last with { MonsterIds = ids };
    }

    private static EncounterDef? EncounterOf(CombatState cs)
        => EncounterRegistry.TryGet(cs.EncounterId, out var encounter) ? encounter : null;

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, CreatureState target, DamageVar damageVar, CardInstance cardSource, CardPlay? cardPlay)
        => Damage(cs, target, damageVar.BaseValue, damageVar.Props, cardSource, cardPlay);

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, CreatureState target, decimal amount, ValueProp props, CardInstance? cardSource, CardPlay? cardPlay)
    {
        var dealer = cardSource == null ? null : CombatStatus.CardOwnerCreature(cs, cardSource);
        return Damage(cs, new[] { target }, amount, props, dealer, cardSource, cardPlay);
    }

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, IReadOnlyList<CreatureState> targets, DamageVar damageVar, CreatureState dealer)
        => Damage(cs, targets, damageVar.BaseValue, damageVar.Props, dealer);

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, IReadOnlyList<CreatureState> targets, decimal amount, ValueProp props, CreatureState dealer)
        => Damage(cs, targets, amount, props, dealer, null, null);

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, CreatureState target, DamageVar damageVar, CreatureState dealer)
        => Damage(cs, target, damageVar.BaseValue, damageVar.Props, dealer);

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, CreatureState target, decimal amount, ValueProp props, CreatureState dealer)
        => Damage(cs, new[] { target }, amount, props, dealer, null, null);

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, CreatureState target, DamageVar damageVar, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
        => Damage(cs, new[] { target }, damageVar.BaseValue, damageVar.Props, dealer, cardSource, cardPlay);

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, CreatureState target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
        => Damage(cs, new[] { target }, amount, props, dealer, cardSource, cardPlay);

    public static IReadOnlyList<DamageResult> Damage(CombatState cs, IReadOnlyList<CreatureState>? targets, DamageVar damageVar, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
        => Damage(cs, targets, damageVar.BaseValue, damageVar.Props, dealer, cardSource, cardPlay);

    // v0.113.0 Commands/CreatureCmd.cs:3951/:3957 add modifyDamageHookType (default All), passed to Hook.ModifyDamage; the only
    // non-default caller is Omnislice's splash (Cap). v0.111.0 always used All.
    public static IReadOnlyList<DamageResult> Damage(CombatState cs, IReadOnlyList<CreatureState>? targets, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay, ModifyDamageHookType modifyDamageHookType = ModifyDamageHookType.All)
    {
        if (targets == null)
        {
            return Array.Empty<DamageResult>();
        }
        if (dealer != null && dealer.IsDead)
        {
            var empty = new List<DamageResult>(targets.Count);
            for (int i = 0; i < targets.Count; i++)
            {
                empty.Add(new DamageResult(targets[i], props));
            }
            return empty;
        }
        var results = new List<DamageResult>(targets.Count);
        if (targets.Count == 0)
        {
            return results;
        }
        var targetList = new CreatureState[targets.Count];
        for (int i = 0; i < targetList.Length; i++)
        {
            targetList[i] = targets[i];
        }
        var rs = cs.Run;
        var combatState = CombatStatus.CombatOf(cs, targetList[0]);
        for (int t = 0; t < targetList.Length; t++)
        {
            var originalTarget = targetList[t];
            if (originalTarget.IsDead)
            {
                continue;
            }
            List<AbstractModel>? modifiers = null;
            decimal modifiedAmount = Hook.ModifyDamage(rs, combatState, originalTarget, dealer, amount, props, cardSource, cardPlay, modifyDamageHookType, ref modifiers);
            Hook.AfterModifyingDamageAmount(rs, combatState, cardSource, modifiers);
            Hook.BeforeDamageReceived(rs, combatState, originalTarget, modifiedAmount, props, dealer, cardSource);
            var blocker = CombatStatus.PetOwnerOf(cs, originalTarget) ?? originalTarget;
            int firstResult = results.Count;
            decimal damageRemaining = modifiedAmount;
            if (cs.IsV0113)
            {
                // v0.113.0 Commands/CreatureCmd.cs:3992-4004 (state machine :913-924): the pre-block target is asked with the
                // UNMODIFIED amount; if one answers it loses the modified amount first (HpLossHookPhase.BeforeWuppy runs no
                // listener, Hooks/Hook.cs:11001/:11040), its result goes first in this target's results, and only its overkill
                // reaches block / BeforeOsty / the unblocked target. v0.111.0 has no such step.
                var preBlockTarget = Hook.ModifyPreBlockDamageTarget(combatState, originalTarget, amount, props, dealer);
                if (preBlockTarget != null)
                {
                    modifiers = null;
                    decimal preBlockAmount = Hook.ModifyHpLost(rs, combatState, originalTarget, damageRemaining, props, dealer, cardSource, HpLossHookPhase.BeforeWuppy, ref modifiers);
                    var preBlockResult = CreatureInternals.LoseHpInternal(preBlockTarget, preBlockAmount, props);
                    results.Add(preBlockResult);
                    damageRemaining = preBlockResult.OverkillDamage;
                }
            }
            decimal blockedDamage = CreatureInternals.DamageBlockInternal(blocker, damageRemaining, props);
            modifiers = null;
            decimal unblockedDamage = Hook.ModifyHpLost(rs, combatState, originalTarget, Math.Max(damageRemaining - blockedDamage, 0m), props, dealer, cardSource, HpLossHookPhase.BeforeOsty, ref modifiers);
            Hook.AfterModifyingHpLostBeforeOsty(rs, combatState, modifiers);
            var unblockedDamageTarget = combatState == null ? originalTarget : Hook.ModifyUnblockedDamageTarget(combatState, originalTarget, unblockedDamage, props, dealer);
            modifiers = null;
            unblockedDamage = Hook.ModifyHpLost(rs, combatState, unblockedDamageTarget, unblockedDamage, props, dealer, cardSource, HpLossHookPhase.AfterOsty, ref modifiers);
            Hook.AfterModifyingHpLostAfterOsty(rs, combatState, modifiers);
            var unblockedDamageResult = CreatureInternals.LoseHpInternal(unblockedDamageTarget, unblockedDamage, props);
            results.Add(unblockedDamageResult);
            bool wasBlockBroken = originalTarget.Block <= 0 && blockedDamage > 0m;
            bool wasFullyBlocked = (props & ValueProp.Unblockable) == 0 && (blockedDamage > 0m || originalTarget.Block > 0) && (int)unblockedDamage == 0;
            if (ReferenceEquals(originalTarget, unblockedDamageTarget))
            {
                unblockedDamageResult.BlockedDamage = (int)blockedDamage;
                unblockedDamageResult.WasBlockBroken = wasBlockBroken;
                unblockedDamageResult.WasFullyBlocked = wasFullyBlocked;
            }
            else
            {
                modifiers = null;
                decimal originalTargetDamage = Hook.ModifyHpLost(rs, combatState, originalTarget, unblockedDamageResult.OverkillDamage, props, dealer, cardSource, HpLossHookPhase.AfterOsty, ref modifiers);
                Hook.AfterModifyingHpLostAfterOsty(rs, combatState, modifiers);
                var damageResult = originalTargetDamage > 0m
                    ? CreatureInternals.LoseHpInternal(originalTarget, originalTargetDamage, props)
                    : new DamageResult(originalTarget, props);
                damageResult.BlockedDamage = (int)blockedDamage;
                damageResult.WasBlockBroken = wasBlockBroken;
                damageResult.WasFullyBlocked = wasFullyBlocked;
                results.Add(damageResult);
            }
            for (int r = firstResult; r < results.Count; r++)
            {
                if (cs.IsInProgress && !CombatStatus.IsEnding(cs))
                {
                    var historyCombat = combatState ?? throw new InvalidOperationException("CreatureCmd.Damage: the first target is not in the combat, so the game records CombatHistory.DamageReceived against a null combat state (Commands/CreatureCmd.cs:3679, :3735-3738).");
                    historyCombat.History.AppendDamageReceived(historyCombat, results[r].Receiver, dealer, results[r], cardSource);
                }
            }
        }
        List<CreatureState>? killedCreatures = null;
        for (int i = 0; i < results.Count; i++)
        {
            var result = results[i];
            var originalTarget = result.Receiver;
            if (result.WasBlockBroken)
            {
                Hook.AfterBlockBroken(cs, originalTarget, dealer);
            }
            if (result.UnblockedDamage > 0)
            {
                Hook.AfterCurrentHpChanged(rs, combatState, originalTarget, -result.UnblockedDamage);
            }
            if (combatState != null)
            {
                Hook.AfterDamageGiven(combatState, dealer, result, props, originalTarget, cardSource);
            }
            if (!result.WasTargetKilled || !originalTarget.IsDead)
            {
                Hook.AfterDamageReceived(rs, combatState, originalTarget, result, props, dealer, cardSource);
            }
            else
            {
                (killedCreatures ??= new List<CreatureState>(2)).Add(originalTarget);
            }
        }
        if (killedCreatures != null)
        {
            // v0.113.0 Commands/CreatureCmd.cs:491 (decompiled-d009478a): the damage's card source reaches Kill and AfterDeath.
            Kill(cs, killedCreatures, cardSource);
        }
        return results;
    }

    public static decimal GainBlock(CombatState cs, CreatureState creature, BlockVar blockVar, CardPlay? cardPlay)
        => GainBlock(cs, creature, blockVar.BaseValue, blockVar.Props, cardPlay);

    public static decimal GainBlock(CombatState cs, CreatureState creature, decimal amount, ValueProp props, CardPlay? cardPlay)
    {
        if (CombatStatus.IsOverOrEnding(cs))
        {
            return 0m;
        }
        if (creature.IsDead)
        {
            return 0m;
        }
        var cardSource = cardPlay?.Card;
        Hook.BeforeBlockGained(cs, creature, amount, props, cardSource);
        decimal modifiedAmount = amount;
        List<AbstractModel>? modifiers = null;
        modifiedAmount = Hook.ModifyBlock(cs, creature, modifiedAmount, props, cardSource, cardPlay, ref modifiers);
        modifiedAmount = Math.Max(modifiedAmount, 0m);
        Hook.AfterModifyingBlockAmount(cs, modifiedAmount, cardSource, cardPlay, modifiers);
        if (modifiedAmount > 0m)
        {
            CreatureInternals.GainBlockInternal(creature, modifiedAmount);
            cs.History.AppendBlockGained(cs, creature, (int)modifiedAmount, props, cardPlay);
        }
        Hook.AfterBlockGained(cs, creature, modifiedAmount, props, cardSource);
        return modifiedAmount;
    }

    public static void LoseBlock(CombatState cs, CreatureState target, decimal amount, CreatureState? remover)
    {
        if (CombatStatus.IsOverOrEnding(cs) || target.IsDead || amount <= 0m)
        {
            return;
        }
        int block = target.Block;
        CreatureInternals.LoseBlockInternal(target, amount);
        if (block > 0 && target.Block <= 0)
        {
            Hook.AfterBlockBroken(cs, target, remover);
        }
    }

    public static void ClearBlock(CombatState cs, CreatureState creature)
    {
        if (!Hook.ShouldClearBlock(cs, creature, out var preventer))
        {
            Hook.AfterPreventingBlockClear(cs, preventer!, creature);
            return;
        }
        CreatureInternals.SetBlock(creature, 0);
    }

    public static void BeforeTurnStart(CombatState cs, CreatureState creature, CombatSide side)
    {
        CreatureInternals.BeforeTurnStart(creature);
    }

    public static void AfterTurnStart(CombatState cs, CreatureState creature, CombatSide side)
    {
        if (side == CombatSide.Player && creature is PlayerState player && player.TurnNumber == 1)
        {
            return;
        }
        ClearBlock(cs, creature);
    }

    public static void Heal(CombatState cs, CreatureState creature, decimal amount)
    {
        if (CombatStatus.IsEnding(cs) && !creature.IsPlayer)
        {
            return;
        }
        CreatureInternals.HealInternal(creature, amount);
        if (amount > 0m && CombatStatus.IsAttached(cs, creature))
        {
            Hook.AfterCurrentHpChanged(cs.Run, cs, creature, amount);
        }
    }

    public static void SetCurrentHp(CombatState cs, CreatureState creature, decimal amount)
    {
        decimal oldHp = creature.CurrentHp;
        CreatureInternals.SetCurrentHpInternal(creature, amount);
        if (amount != oldHp)
        {
            Hook.AfterCurrentHpChanged(cs.Run, CombatStatus.CombatOf(cs, creature), creature, amount - oldHp);
        }
        if (creature.IsDead)
        {
            Kill(cs, creature);
        }
    }

    public static decimal SetMaxHp(CombatState cs, CreatureState creature, decimal amount)
    {
        int oldMaxHp = creature.MaxHp;
        CreatureInternals.SetMaxHpInternal(creature, Math.Max(0m, amount));
        int newMaxHp = creature.MaxHp;
        if (creature.MaxHp <= 0)
        {
            Kill(cs, creature);
        }
        return newMaxHp - oldMaxHp;
    }

    public static void GainMaxHp(CombatState cs, CreatureState creature, decimal amount)
    {
        if (amount < 0m)
        {
            throw new ArgumentException("amount must be non-negative. Use LoseMaxHp for max HP loss.");
        }
        decimal gained = SetMaxHp(cs, creature, creature.MaxHp + amount);
        Heal(cs, creature, gained);
    }

    public static void LoseMaxHp(CombatState cs, CreatureState creature, decimal amount, bool isFromCard)
        => LoseMaxHp(cs, creature, amount, isFromCard, null);

    // v0.113.0 Commands/CreatureCmd.cs:4392 (state machine :3347): LoseMaxHp takes the source card instead of isFromCard and
    // passes it to Damage(choiceContext, creature, amount, props, cardSource, null) (:3886-3893), whose dealer is the card owner's
    // creature. Only caller with a card: Models.Cards/BrightestFlame.cs:94. v0.111.0 passed cardSource null (so no dealer).
    public static void LoseMaxHp(CombatState cs, CreatureState creature, decimal amount, CardInstance cardSource)
    {
        ArgumentNullException.ThrowIfNull(cardSource);
        LoseMaxHp(cs, creature, amount, isFromCard: true, cardSource);
    }

    private static void LoseMaxHp(CombatState cs, CreatureState creature, decimal amount, bool isFromCard, CardInstance? cardSource)
    {
        if (amount < 0m)
        {
            throw new ArgumentException("amount must be non-negative. Use GainMaxHp for max HP gain.");
        }
        decimal newMaxHp = creature.MaxHp - amount;
        if (newMaxHp < creature.CurrentHp)
        {
            var props = isFromCard ? (ValueProp.Unblockable | ValueProp.Unpowered | ValueProp.Move) : (ValueProp.Unblockable | ValueProp.Unpowered);
            Damage(cs, creature, creature.CurrentHp - newMaxHp, props, cs.IsV0113 ? cardSource : null, null);
        }
        SetMaxHp(cs, creature, Math.Max(1.0m, newMaxHp));
    }

    public static void Heal(RunState rs, CreatureState creature, decimal amount)
    {
        if (rs.Combat != null)
        {
            Heal(rs.Combat, creature, amount);
            return;
        }
        CreatureInternals.HealInternal(creature, amount);
    }

    public static void GainMaxHp(RunState rs, CreatureState creature, decimal amount)
    {
        if (rs.Combat != null)
        {
            GainMaxHp(rs.Combat, creature, amount);
            return;
        }
        if (amount < 0m)
        {
            throw new ArgumentException("amount must be non-negative. Use LoseMaxHp for max HP loss.");
        }
        int oldMaxHp = creature.MaxHp;
        CreatureInternals.SetMaxHpInternal(creature, Math.Max(0m, creature.MaxHp + amount));
        Heal(rs, creature, creature.MaxHp - oldMaxHp);
    }

    public static void LoseMaxHp(RunState rs, CreatureState creature, decimal amount, bool isFromCard)
    {
        if (rs.Combat != null)
        {
            LoseMaxHp(rs.Combat, creature, amount, isFromCard);
            return;
        }
        if (amount < 0m)
        {
            throw new ArgumentException("amount must be non-negative. Use GainMaxHp for max HP gain.");
        }
        decimal newMaxHp = creature.MaxHp - amount;
        if (newMaxHp < creature.CurrentHp)
        {
            Damage(rs, creature, creature.CurrentHp - newMaxHp, isFromCard ? (ValueProp.Unblockable | ValueProp.Unpowered | ValueProp.Move) : (ValueProp.Unblockable | ValueProp.Unpowered));
        }
        CreatureInternals.SetMaxHpInternal(creature, Math.Max(1.0m, newMaxHp));
    }

    public static DamageResult Damage(RunState rs, CreatureState target, decimal amount, ValueProp props)
    {
        if (rs.Combat != null)
        {
            var inCombat = Damage(rs.Combat, target, amount, props, null, null, null);
            return inCombat.Count > 0 ? inCombat[0] : new DamageResult(target, props);
        }
        if (target.IsDead)
        {
            return new DamageResult(target, props);
        }
        List<AbstractModel>? modifiers = null;
        decimal modifiedAmount = Hook.ModifyDamage(rs, null, target, null, amount, props, null, null, ModifyDamageHookType.All, ref modifiers);
        Hook.AfterModifyingDamageAmount(rs, null, null, modifiers);
        Hook.BeforeDamageReceived(rs, null, target, modifiedAmount, props, null, null);
        decimal blockedDamage = CreatureInternals.DamageBlockInternal(target, modifiedAmount, props);
        modifiers = null;
        decimal unblockedDamage = Hook.ModifyHpLost(rs, null, target, Math.Max(modifiedAmount - blockedDamage, 0m), props, null, null, HpLossHookPhase.BeforeOsty, ref modifiers);
        Hook.AfterModifyingHpLostBeforeOsty(rs, null, modifiers);
        modifiers = null;
        unblockedDamage = Hook.ModifyHpLost(rs, null, target, unblockedDamage, props, null, null, HpLossHookPhase.AfterOsty, ref modifiers);
        Hook.AfterModifyingHpLostAfterOsty(rs, null, modifiers);
        var result = CreatureInternals.LoseHpInternal(target, unblockedDamage, props);
        result.BlockedDamage = (int)blockedDamage;
        if (result.UnblockedDamage > 0)
        {
            Hook.AfterCurrentHpChanged(rs, null, target, -result.UnblockedDamage);
        }
        if (!result.WasTargetKilled || !target.IsDead)
        {
            Hook.AfterDamageReceived(rs, null, target, result, props, null, null);
        }
        else
        {
            Kill(rs, target);
        }
        return result;
    }

    public static void Kill(RunState rs, CreatureState creature, bool force = false)
    {
        ArgumentNullException.ThrowIfNull(rs);
        ArgumentNullException.ThrowIfNull(creature);
        if (rs.Combat != null)
        {
            Kill(rs.Combat, creature, force);
            return;
        }
        KillOutOfCombat(rs, creature, force, 0);
    }

    private static void KillOutOfCombat(RunState rs, CreatureState creature, bool force, int recursion)
    {
        if (creature is not PlayerState player)
        {
            return;
        }
        if (rs.Players.Count > 1 && !force)
        {
            Heal(rs, creature, 1m);
            return;
        }
        int currentHp = creature.CurrentHp;
        if (currentHp > 0)
        {
            CreatureInternals.LoseHpInternal(creature, currentHp, ValueProp.Unblockable | ValueProp.Unpowered);
            Hook.AfterCurrentHpChanged(rs, null, creature, -currentHp);
        }
        Hook.BeforeDeath(rs, null, creature);
        AbstractModel? preventer = null;
        if (force || creature.MaxHp <= 0 || Hook.ShouldDie(rs, null, creature, out preventer))
        {
            Hook.AfterDeath(rs, null, creature, false);
            if (creature.Powers.Count > 0)
            {
                throw new InvalidOperationException("CreatureCmd.Kill out of combat: a player carries powers outside a combat (Entities.Creatures/Creature.cs RemoveAllPowersAfterDeath).");
            }
            player.OrbQueue.Clear();
            player.DeactivateHooks();
            return;
        }
        if (recursion >= 10)
        {
            throw new InvalidOperationException("Combat is ending, but something is continually preventing the last creature from being killed!");
        }
        Hook.AfterDeath(rs, null, creature, true);
        Hook.AfterPreventingDeath(rs, null, preventer!, creature);
        if (creature.IsDead)
        {
            KillOutOfCombat(rs, creature, force, recursion + 1);
        }
    }

    public static void SetMaxAndCurrentHp(CombatState cs, CreatureState creature, decimal amount)
    {
        SetMaxHp(cs, creature, amount);
        SetCurrentHp(cs, creature, amount);
    }

    public static void Kill(CombatState cs, CreatureState creature, bool force = false)
    {
        Kill(cs, new[] { creature }, null, force);
    }

    // v0.113.0 Commands/CreatureCmd.cs:512-515 (decompiled-d009478a): Kill(creature, CardModel? cardSource, force).
    public static void Kill(CombatState cs, CreatureState creature, CardInstance? cardSource, bool force = false)
    {
        Kill(cs, new[] { creature }, cardSource, force);
    }

    public static void Kill(CombatState cs, IReadOnlyList<CreatureState> creatures, bool force = false)
    {
        Kill(cs, creatures, null, force);
    }

    // v0.113.0 Commands/CreatureCmd.cs:533-588: the card source is threaded to KillWithoutCheckingWinCondition and AfterDeath.
    // Kills that are not caused by card damage pass null, as in the game.
    public static void Kill(CombatState cs, IReadOnlyList<CreatureState> creatures, CardInstance? cardSource, bool force = false)
    {
        if (creatures.Count == 0)
        {
            return;
        }
        bool anyPlayer = false;
        var snapshot = new CreatureState[creatures.Count];
        for (int i = 0; i < snapshot.Length; i++)
        {
            snapshot[i] = creatures[i];
            anyPlayer |= snapshot[i].IsPlayer;
        }
        for (int i = 0; i < snapshot.Length; i++)
        {
            KillWithoutCheckingWinCondition(cs, snapshot[i], cardSource, force, 0);
        }
        if (anyPlayer && CombatStatus.AllPlayersDead(cs))
        {
            CombatStatus.LoseCombat(cs);
        }
        else if (cs.IsInProgress)
        {
            for (int i = 0; i < snapshot.Length; i++)
            {
                var creature = snapshot[i];
                if (creature is PlayerState deadPlayer && creature.IsDead && CombatStatus.IsAttached(cs, creature) && cs.CurrentSide == CombatSide.Player)
                {
                    PlayerCmd.EndTurn(cs, deadPlayer, canBackOut: false);
                }
            }
        }
    }

    private static void KillWithoutCheckingWinCondition(CombatState cs, CreatureState creature, CardInstance? cardSource, bool force, int recursion)
    {
        var combatState = CombatStatus.CombatOf(cs, creature);
        if (combatState == null && !creature.IsPlayer)
        {
            return;
        }
        if (!cs.IsInProgress && creature.IsPlayer && CombatStatus.PlayerCount(cs) > 1 && !force)
        {
            Heal(cs, creature, 1m);
            return;
        }
        var rs = cs.Run;
        int currentHp = creature.CurrentHp;
        if (currentHp > 0)
        {
            CreatureInternals.LoseHpInternal(creature, currentHp, ValueProp.Unblockable | ValueProp.Unpowered);
            Hook.AfterCurrentHpChanged(rs, combatState, creature, -currentHp);
        }
        Hook.BeforeDeath(rs, combatState, creature);
        AbstractModel? preventer = null;
        if (force || creature.MaxHp <= 0 || Hook.ShouldDie(rs, combatState, creature, out preventer))
        {
            InvokeDiedEvent(cs, creature);
            bool shouldRemoveFromCombat = combatState != null && Hook.ShouldCreatureBeRemovedFromCombatAfterDeath(combatState, creature);
            Hook.AfterDeath(rs, combatState, creature, cardSource, false);
            var teammates = new List<CreatureState>(4);
            if (combatState != null)
            {
                CombatStatus.GetTeammatesOf(combatState, creature, teammates);
                teammates.RemoveAll(static t => !t.IsAlive);
            }
            if (shouldRemoveFromCombat && creature.Side == CombatSide.Enemy && creature is MonsterState monster && cs.Monsters.Contains(monster))
            {
                MonsterLifecycle.RemoveCreature(cs, monster);
                if (!(monster.HasAi && monster.Ai.IsPerformingMove))
                {
                    cs.RemoveMonster(monster);
                }
            }
            bool isPrimaryEnemy = CombatStatus.IsPrimaryEnemy(creature);
            var removed = new List<PowerModel>(creature.Powers.Count);
            CreatureInternals.RemoveAllPowersAfterDeath(cs, creature, removed);
            for (int i = 0; i < removed.Count; i++)
            {
                removed[i].AfterRemoved(cs, creature);
            }
            if (creature.Side == CombatSide.Enemy)
            {
                if (isPrimaryEnemy && teammates.Count != 0 && AllSecondaryEnemies(teammates))
                {
                    Kill(cs, teammates, cardSource);
                }
            }
            else if (creature is PlayerState player)
            {
                player.OrbQueue.Clear();
                if (CombatStatus.IsOstyAlive(cs, player))
                {
                    Kill(cs, CombatStatus.GetOsty(cs, player)!, force);
                }
                player.DeactivateHooks();
                if (combatState != null)
                {
                    HandlePlayerDeath(cs, player);
                }
            }
            return;
        }
        if (recursion >= 10)
        {
            throw new InvalidOperationException("Combat is ending, but something is continually preventing the last creature from being killed!");
        }
        Hook.AfterDeath(rs, combatState, creature, cardSource, true);
        Hook.AfterPreventingDeath(rs, combatState, preventer!, creature);
        if (creature.IsDead)
        {
            KillWithoutCheckingWinCondition(cs, creature, cardSource, force, recursion + 1);
        }
    }

    private static void InvokeDiedEvent(CombatState cs, CreatureState creature)
    {
        var owner = CombatStatus.PetOwnerOf(cs, creature);
        if (owner == null)
        {
            return;
        }
        int index = owner.PetIds.IndexOf(creature.CombatId);
        if (index < 0)
        {
            return;
        }
        if (Hook.ShouldCreatureBeRemovedFromCombatAfterDeath(cs, creature))
        {
            owner.PetIds.RemoveAt(index);
        }
    }

    private static void HandlePlayerDeath(CombatState cs, PlayerState player)
    {
        if (!cs.IsInProgress || CombatStatus.AllCombatPlayersDead(cs))
        {
            return;
        }
        cs.Run.Fidelity.Record(FidelityFlag.ApproximatedRule, HandlePlayerDeathFidelitySite);
        if (cs.CardOrPotionEffectDepth <= 0)
        {
            var cards = new List<CardInstance>();
            cards.AddRange(player.Hand.Cards);
            cards.AddRange(player.DrawPile.Cards);
            cards.AddRange(player.DiscardPile.Cards);
            cards.AddRange(player.ExhaustPile.Cards);
            cards.AddRange(player.PlayPile.Cards);
            for (int i = 0; i < cards.Count; i++)
            {
                CardPileCmd.RemoveFromCombat(cs, cards[i]);
            }
        }
        EnergyCmd.SetEnergy(cs, 0m, player);
        StarsCmd.SetStars(cs, player, 0m);
    }

    private static bool AllSecondaryEnemies(List<CreatureState> creatures)
    {
        for (int i = 0; i < creatures.Count; i++)
        {
            if (!CombatStatus.IsSecondaryEnemy(creatures[i]))
            {
                return false;
            }
        }
        return true;
    }

    public static void Escape(CombatState cs, CreatureState creature)
    {
        if (creature.IsDead)
        {
            return;
        }
        if (!CombatStatus.IsAttached(cs, creature))
        {
            return;
        }
        if (creature is not MonsterState escaping)
        {
            throw new InvalidOperationException("CreatureCmd.Escape: the sim cannot remove a player from its combat (Combat/CombatState.cs:739-768 removes it from _allies and unattaches it).");
        }
        // v0.113.0 Commands/CreatureCmd.cs:696-699 (decompiled-d009478a; :1706-1815 in output/decompiled/v0.113.0): every IMPALED_POWER
        // on the escaping creature gives its arrows back first (source null). No IMPALED_POWER exists under v0.111.0 rules.
        ArrowCmd.DislodgeAllArrowsOnEscape(cs, escaping);
        var removed = new List<PowerModel>(creature.Powers.Count);
        CreatureInternals.RemoveAllPowersInternal(creature, removed);
        MonsterLifecycle.RemoveCreature(cs, escaping);
        cs.CreatureEscaped(escaping);
    }

    public static void Stun(CombatState cs, MonsterState creature, string? nextMoveId = null)
    {
        StunWithMove(cs, creature, static (_, _, _) => { }, nextMoveId);
    }

    public static void StunWithMove(CombatState cs, MonsterState creature, MovePerform stunMove, string? nextMoveId = null)
    {
        MonsterLifecycle.StunInternal(cs, creature, stunMove, nextMoveId);
    }
}
