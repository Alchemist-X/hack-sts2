using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5; ported with the melody kernel K9 as its Ki example). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/KiRest.cs: cost 2, Skill, Uncommon, Self (:212), tag Ki (:167),
// Energy 5 (:187), +1 on upgrade (:232). OnPlay (:111-135): ENERGY_NEXT_TURN_POWER Energy (applier and source: the owner
// and this card), then RETAIN_HAND_POWER 1 when a Wah or a Cho card was played this turn (HasWahOrChoMelody, :199-210).
// Melody VFX and the power-up animation are not ported.
[VersionExclusive("0.113.0")]
public sealed class KiRest : CardDef
{
    public const string CardId = "KI_REST";
    public const int Cost = 2;
    public const int BaseEnergy = 5;
    public const decimal EnergyUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Ki });

    public KiRest()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new EnergyVar(BaseEnergy)
    };

    // KiRest.cs:199-210
    public static bool HasWahOrChoMelody(CombatState cs, PlayerState owner)
        => MelodyCmd.PlayedWahThisTurn(cs, owner) || MelodyCmd.PlayedChoThisTurn(cs, owner);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var kiRest = play.Card;
        var owner = kiRest.Owner;
        PowerCmd.Apply<EnergyNextTurnPower>(cs, owner, kiRest.Vars.Energy.IntValue, owner, kiRest);
        if (HasWahOrChoMelody(cs, owner))
        {
            PowerCmd.Apply<RetainHandPower>(cs, owner, 1m, owner, kiRest);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
    }
}
