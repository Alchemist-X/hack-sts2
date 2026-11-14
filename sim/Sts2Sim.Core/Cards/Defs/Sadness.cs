using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Status). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Sadness.cs: unplayable
// Status with Retain, not generated in combat, not upgradable (:10-19). Its effects live in the Fool cards that read it.
[VersionExclusive("0.113.0")]
public sealed class Sadness : CardDef
{
    public const string CardId = "SADNESS";
    public const int Cost = -1;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Retain, CardKeyword.Unplayable });

    public Sadness()
        : base(CardId, Cost, CardType.Status, CardRarity.Status, TargetType.None)
    {
    }

    public override bool CanBeGeneratedInCombat => false;

    public override int MaxUpgradeLevel => 0;

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
    }
}
