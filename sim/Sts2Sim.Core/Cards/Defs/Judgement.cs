using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Judgement.cs:
// cost 0, Skill, Token, AnyEnemy (:99-101), Exhaust (:95), var IntVar "Threshold" 30 (:93, :97), upgrade +10 (:118-121).
// OnPlay (:55-61): if the target is alive and its current HP is at most Threshold, SetCurrentHp(target, 0) (which kills it).
// VFX and audio (:58-60) are not ported.
[VersionExclusive("0.113.0")]
public sealed class Judgement : CardDef
{
    public const string CardId = "JUDGEMENT";
    public const int Cost = 0;
    public const string ThresholdKey = "Threshold";
    public const decimal BaseThreshold = 30m;
    public const decimal ThresholdUpgrade = 10m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Judgement()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // Judgement.cs:97
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new IntVar(ThresholdKey, BaseThreshold)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // Judgement.cs:55
        var judgement = play.Card;
        // Judgement.cs:56 `Target.IsAlive && Target.CurrentHp <= DynamicVars["Threshold"].IntValue`
        if (target.IsAlive && target.CurrentHp <= judgement.Vars[ThresholdKey].IntValue)
        {
            CreatureCmd.SetCurrentHp(cs, target, 0m); // Judgement.cs:61
        }
    }

    // Judgement.cs:118-121
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[ThresholdKey].UpgradeValueBy(ThresholdUpgrade);
    }
}
