namespace Sts2Sim.Core.Combat.Pipeline;

/// <summary>
/// What ending the player's turn now costs, from rules applied to visible state (inputs v3 <c>combat_x</c>, sim/VEC.md
/// "Inputs v3 fields"). Damage at the end of this turn (status / curse cards in hand, the player's own powers),
/// HP lost at the start of the next player turn, and the HP left after the end of the turn and after the enemy turn if
/// nothing more is played. All numbers are integers in HP.
/// </summary>
public readonly record struct EndTurnPreviewResult(int EotBlockable, int EotUnblockable, int TurnStartHpLoss,
    int HpAfterEot, int HpAfterEnemyTurn, int SourcesN);

/// <summary>
/// Read-only end-of-turn damage sums (inputs v3, owner X). Pure: no hook with side effects is called, nothing is
/// simulated, no RNG is read, no state is written. Turn-end order (TurnFlow.TurnEnd.cs): <c>EndPlayerTurnPhaseOne</c>
/// (BeforeSideTurnEnd: REGRET stores the hand size) → <c>DoTurnEnd</c> (orbs, ethereal exhaust, then each
/// <c>HasTurnEndInHandEffect</c> card's <c>OnTurnEndInHand</c>) → flush → AfterSideTurnEnd (CONSTRICT, DEMISE, DOOM)
/// → AfterSideTurnEndLate (DISINTEGRATION); enemy side turn start (SANDPIT decrements and kills its target when it
/// reaches 0) → enemy moves (<paramref name="incomingDamage"/> of <see cref="TryCompute"/>) → player turn start
/// (POISON, INFERNO, CRIMSON_MANTLE).
/// <para>
/// Also (integration, 2026-11-15, from the real-play sanity check): the player's REGEN heal (first, capped at max HP) and
/// EXTRA_TURN_POWER (no enemy turn: no incoming damage, no SANDPIT decrement; next-turn-start losses still apply).
/// Not modelled (an estimate): block gained at the end of the turn (orbs, powers, relics), damage / HP-loss modifiers on
/// the player (Intangible, Buffer, Tungsten Rod, ...), effects of enemy moves other than their shown attack damage,
/// powers applied or changed during the enemy turn, the order of same-phase listeners.
/// </para>
/// </summary>
public static class EndTurnPreview
{
    /// <summary>
    /// The 11 card ids whose <c>HasTurnEndInHandEffect</c> is true at 509d552, classified (pinned by
    /// <c>Test_V3CombatX_TurnEndCardSetPinned</c>: a newly ported one fails until it is classified here).
    /// </summary>
    public static readonly IReadOnlyList<string> BlockableTurnEndCards = new[] { Burn.CardId, Decay.CardId, Infection.CardId, Toxic.CardId, Wither.CardId };

    public static readonly IReadOnlyList<string> UnblockableTurnEndCards = new[] { Beckon.CardId, BadLuck.CardId, Regret.CardId };

    /// <summary>Turn-end-in-hand cards that do not damage the player (Frail / Weak / gold).</summary>
    public static readonly IReadOnlyList<string> HarmlessTurnEndCards = new[] { Shame.CardId, Doubt.CardId, Debt.CardId };

    /// <summary>
    /// false (r = default) when the combat is not in progress, it is not the player's side, or the player is dead.
    /// <paramref name="incomingDamage"/> is the shown attack damage of the enemies at current modifiers (vec
    /// <c>global_i.incoming_damage</c>: sum over live enemies of attack-intent damage × times).
    /// </summary>
    public static bool TryCompute(CombatState cs, int incomingDamage, out EndTurnPreviewResult r)
    {
        r = default;
        if (!cs.IsInProgress || cs.CurrentSide != CombatSide.Player)
        {
            return false;
        }
        var player = cs.Player;
        if (player.IsDead)
        {
            return false;
        }
        int hp = player.CurrentHp;
        int block = player.Block;
        int blockable = 0;
        int unblockable = 0;
        int turnStart = 0;
        int sources = 0;

        // Cards in hand (all of them). BURN-type: CreatureCmd.Damage(owner, DamageVar, ...) deals damageVar.BaseValue
        // (CreatureCmd.cs:96-97; WITHER's fake upgrades raise BaseValue through UpgradeValueBy), props
        // Unpowered | Move: blockable. BECKON / BAD_LUCK: HpLoss.BaseValue, Unblockable. REGRET: the hand size stored
        // at BeforeSideTurnEnd (the hand is unchanged from now until then if nothing is played), Unblockable.
        var hand = player.Hand.Cards;
        for (int i = 0; i < hand.Count; i++)
        {
            var card = hand[i];
            if (!card.HasTurnEndInHandEffect)
            {
                continue;
            }
            int dmg;
            switch (card.Id)
            {
                case Burn.CardId:
                case Decay.CardId:
                case Infection.CardId:
                case Toxic.CardId:
                case Wither.CardId:
                    dmg = Math.Max(0, (int)card.Vars.Damage.BaseValue);
                    blockable += dmg;
                    break;
                case Beckon.CardId:
                case BadLuck.CardId:
                    dmg = Math.Max(0, (int)card.Vars.HpLoss.BaseValue);
                    unblockable += dmg;
                    break;
                case Regret.CardId:
                    dmg = hand.Count;
                    unblockable += dmg;
                    break;
                default:
                    dmg = 0;
                    break;
            }
            sources += dmg > 0 ? 1 : 0;
        }

        // The player's own powers.
        int constrictDemise = 0;     // AfterSideTurnEnd damage, before DOOM's check in the same phase (an estimate)
        int doom = 0;
        int regen = 0;               // integration 2026-11-15: REGEN heals first (BeforeSideTurnEndEarly)
        bool extraTurn = false;      // integration 2026-11-15: EXTRA_TURN_POWER > 0: no enemy turn before the next decision
        var powers = player.Powers;
        for (int i = 0; i < powers.Count; i++)
        {
            var p = powers[i];
            int amount;
            switch (p.Id)
            {
                case ConstrictPower.PowerId:          // AfterSideTurnEnd, Damage(Owner, Amount, Unpowered): blockable
                    amount = Math.Max(0, p.Amount);
                    blockable += amount;
                    constrictDemise += amount;
                    break;
                case DisintegrationPower.PowerId:     // AfterSideTurnEndLate, Unpowered: blockable
                    amount = Math.Max(0, p.Amount);
                    blockable += amount;
                    break;
                case DemisePower.PowerId:             // AfterSideTurnEnd, Unblockable | Unpowered
                    amount = Math.Max(0, p.Amount);
                    unblockable += amount;
                    constrictDemise += amount;
                    break;
                case PoisonPower.PowerId:             // next player turn start: k hits of A, A-1, ... (decrement after each)
                {
                    int a = p.Amount;
                    int k = a > 0 ? ((PoisonPower)p).TriggerCount(cs) : 0;
                    amount = 0;
                    for (int t = 0; t < k; t++)
                    {
                        amount += Math.Max(0, a - t);
                    }
                    turnStart += amount;
                    break;
                }
                case InfernoPower.PowerId:            // AfterPlayerTurnStart, Damage(Owner, SelfDamage, Unblockable | Unpowered)
                    amount = Math.Max(0, (int)((InfernoPower)p).SelfDamage);
                    turnStart += amount;
                    break;
                case CrimsonMantlePower.PowerId:
                    amount = Math.Max(0, (int)((CrimsonMantlePower)p).SelfDamage);
                    turnStart += amount;
                    break;
                case RegenPower.PowerId:              // BeforeSideTurnEndEarly: Heal(Owner, Amount), before every damage source
                    regen += Math.Max(0, p.Amount);
                    amount = 0;                       // a heal, not a damage source
                    break;
                case ExtraTurnPower.PowerId:          // ShouldTakeExtraTurn while Amount > 0 (v0.113.0; visible): the sides do
                    extraTurn |= p.Amount > 0;        // not switch, so no enemy turn (and no enemy turn start) follows
                    amount = 0;
                    break;
                case DoomPower.PowerId:               // AfterSideTurnEnd (player side): kills when CurrentHp <= Amount
                    doom = Math.Max(doom, p.Amount);
                    amount = 0;                       // counted below only when lethal
                    break;
                default:
                    amount = 0;
                    break;
            }
            sources += amount > 0 ? 1 : 0;
        }

        // REGEN's heal comes first and is capped at max HP (heal modifiers are not modelled).
        int hpStart = Math.Min(Math.Max(hp, player.MaxHp), hp + regen);
        int afterEot = Math.Max(0, hpStart - Math.Max(0, blockable - block) - unblockable);
        if (doom > 0 && afterEot > 0)
        {
            // DOOM (Neurosurge applies it to its player) checks CurrentHp <= Amount in AfterSideTurnEnd: after the hand
            // cards, before DISINTEGRATION (Late). Same-phase order with CONSTRICT / DEMISE is not modelled: both are
            // counted as already applied.
            int lateBlockable = 0;
            for (int i = 0; i < powers.Count; i++)
            {
                if (powers[i].Id == DisintegrationPower.PowerId)
                {
                    lateBlockable += Math.Max(0, powers[i].Amount);
                }
            }
            int earlyBlockable = blockable - lateBlockable;
            int hpAtDoom = Math.Max(0, hpStart - Math.Max(0, earlyBlockable - block) - unblockable);
            if (hpAtDoom <= doom)
            {
                afterEot = 0;
                sources++;
            }
        }

        int leftBlock = Math.Max(0, block - blockable);
        int afterEnemy = extraTurn
            ? Math.Max(0, afterEot - turnStart)
            : Math.Max(0, afterEot - Math.Max(0, incomingDamage - leftBlock) - turnStart);

        // SANDPIT (an enemy's power targeting the player) at 1 is removed at the enemy side's turn start and kills its
        // target (SandpitPower.AfterRemoved; PowerCmd.ModifyAmount removes a power whose amount reaches 0).
        var monsters = cs.Monsters;
        for (int j = 0; !extraTurn && j < monsters.Count; j++)
        {
            var m = monsters[j];
            if (!m.IsEnemy || !m.IsAlive)
            {
                continue;
            }
            var mp = m.Powers;
            for (int i = 0; i < mp.Count; i++)
            {
                var p = mp[i];
                if (p.Id == SandpitPower.PowerId && p.Amount == 1 && p.TargetId == player.CombatId)
                {
                    afterEnemy = 0;
                    sources++;
                }
            }
        }

        r = new EndTurnPreviewResult(blockable, unblockable, turnStart, afterEot, afterEnemy, sources);
        return true;
    }
}
