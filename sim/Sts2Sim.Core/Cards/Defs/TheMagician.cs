using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheMagician.cs:108,:93-95,:144-151,:171.
// Order (state machine): add Repeat orb slots, then channel Repeat random orbs (CombatOrbGeneration).
[VersionExclusive("0.113.0")]
public sealed class TheMagician : CardDef
{
    public const string CardId = "THE_MAGICIAN";
    public const int Cost = 0;
    public const int BaseRepeat = 3;
    public const decimal RepeatUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheMagician()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new RepeatVar(BaseRepeat)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theMagician = play.Card;
        var owner = theMagician.Owner;
        OrbCmd.AddSlots(cs, owner, theMagician.Vars.Repeat.IntValue);
        for (int i = 0; i < theMagician.Vars.Repeat.IntValue; i++)
        {
            OrbCmd.Channel(cs, OrbModel.GetRandomOrb(cs.Run.Rng.CombatOrbGeneration), owner);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Repeat.UpgradeValueBy(RepeatUpgrade);
    }
}
