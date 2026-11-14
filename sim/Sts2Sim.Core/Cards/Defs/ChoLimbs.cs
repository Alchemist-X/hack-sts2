using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, Fool5Epoch, batch C4; ported with the melody kernel K9 as its Cho example). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ChoLimbs.cs: cost 2, Skill, Uncommon, Self (:187), tag Cho
// (:154), GainsBlock, Block 5 Move (:170), +2 on upgrade (:226). OnPlay (:99): gain the block twice. Its own
// TryModifyEnergyCostInCombat (:191-208): while a Wah or a Ki card was played this turn (HasWahOrKiMelody, :174-185) it
// costs 2 less, floor 0; a cost of 0 or less is left alone. Melody VFX and the cast animation are not ported.
[VersionExclusive("0.113.0")]
public sealed class ChoLimbs : CardDef
{
    public const string CardId = "CHO_LIMBS";
    public const int Cost = 2;
    public const decimal BaseBlock = 5m;
    public const decimal BlockUpgrade = 2m;
    public const int BlockTimes = 2;
    public const decimal MelodyCostReduction = 2m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Cho });

    public ChoLimbs()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move)
    };

    public override AbstractModel? CreateListener(CardInstance card) => new Listener(card);

    // ChoLimbs.cs:174-185
    public static bool HasWahOrKiMelody(CombatState cs, PlayerState owner)
        => MelodyCmd.PlayedWahThisTurn(cs, owner) || MelodyCmd.PlayedKiThisTurn(cs, owner);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var choLimbs = play.Card;
        for (int i = 0; i < BlockTimes; i++)
        {
            CreatureCmd.GainBlock(cs, choLimbs.Owner, choLimbs.Vars.Block, play);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }

    private sealed class Listener : CardListener
    {
        public Listener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new Listener(newOwner);

        // ChoLimbs.cs:191-208
        public override bool TryModifyEnergyCostInCombat(CombatState cs, CardInstance card, decimal originalCost, out decimal modifiedCost)
        {
            modifiedCost = originalCost;
            if (!ReferenceEquals(card, Card))
            {
                return false;
            }
            if (originalCost <= 0m)
            {
                return false;
            }
            if (!HasWahOrKiMelody(cs, Card.Owner))
            {
                return false;
            }
            modifiedCost = Math.Max(0m, originalCost - MelodyCostReduction);
            return true;
        }
    }
}
