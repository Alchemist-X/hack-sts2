namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Uproot.cs (171
// lines), read through decompiled-d009478a Models.Cards/Uproot.cs. Cost 1, Skill, Uncommon, AnyEnemy (:148),
// PowerVar<VulnerablePower>(3) (:145, key "VulnerablePower"), +1 on upgrade (:167-169). OnPlay: only if the target is impaled
// by this player's arrow (:75; otherwise the state machine jumps to the end, :78-79): dislodge this player's arrows one at a
// time while any is left (:81-83, source this card), then apply Vulnerable to the target (:93, applier the owner). On a
// target with no arrow of this player nothing happens (no Vulnerable). ShouldGlowGoldInternal (:127-135) is UI.
[VersionExclusive("0.113.0")]
public sealed class Uproot : CardDef
{
    public const string CardId = "UPROOT";
    public const int Cost = 1;
    public const decimal BaseVulnerable = 3m;
    public const decimal VulnerableUpgrade = 1m;

    public Uproot()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<VulnerablePower>(BaseVulnerable)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        if (!ArrowCmd.CreatureIsImpaledByPlayersArrow(target, owner)) // :75
        {
            return;
        }
        while (ArrowCmd.CreatureIsImpaledByPlayersArrow(target, owner)) // :81
        {
            ArrowCmd.DislodgeArrow(cs, target, owner, card); // :83
        }
        PowerCmd.Apply<VulnerablePower>(cs, target, card.Vars.Vulnerable.BaseValue, owner, card); // :93
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Vulnerable.UpgradeValueBy(VulnerableUpgrade);
    }
}
