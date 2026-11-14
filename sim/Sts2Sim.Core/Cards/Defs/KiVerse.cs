using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, Fool5Epoch, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/KiVerse.cs:
// cost 1, Skill, Rare, Self (:147), tag Ki (:135-141). Var: PowerVar<KiVersePower>(1), key "KiVersePower" (read through
// decompiled-d009478a Models.Cards/KiVerse.cs:15). OnPlay (:94-105): power-up animation and melody VFX (not ported), then
// KI_VERSE_POWER DynamicVars["KiVersePower"] (applier and source: the owner and this card). Upgrade (:165-168): KiVersePower +1.
[VersionExclusive("0.113.0")]
public sealed class KiVerse : CardDef
{
    public const string CardId = "KI_VERSE";
    public const int Cost = 1;
    public const decimal BasePower = 1m;
    public const decimal PowerUpgrade = 1m;
    public const string PowerVarKey = nameof(KiVersePower);

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Ki });

    public KiVerse()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<KiVersePower>(BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var kiVerse = play.Card;
        var owner = kiVerse.Owner;
        PowerCmd.Apply<KiVersePower>(cs, owner, kiVerse.Vars[PowerVarKey].BaseValue, owner, kiVerse); // KiVerse.cs:94
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerVarKey].UpgradeValueBy(PowerUpgrade); // KiVerse.cs:167
    }
}
