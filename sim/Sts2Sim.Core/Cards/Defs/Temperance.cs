using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot, created by MythicForm)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Temperance.cs:47,:81-88,:108.
[VersionExclusive("0.113.0")]
public sealed class Temperance : CardDef
{
    public const string CardId = "TEMPERANCE";
    public const int Cost = 0;
    public const decimal BaseBlock = 30m;
    public const decimal BlockUpgrade = 5m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Temperance()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var temperance = play.Card;
        CreatureCmd.GainBlock(cs, temperance.Owner, temperance.Vars.Block, play);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}
