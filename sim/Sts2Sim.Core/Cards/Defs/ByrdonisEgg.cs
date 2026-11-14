using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

public sealed class ByrdonisEgg : CardDef
{
    public const string CardId = "BYRDONIS_EGG";
    public const int Cost = -1;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Unplayable });

    public ByrdonisEgg()
        : base(CardId, Cost, CardType.Quest, CardRarity.Quest, TargetType.None)
    {
    }

    public override int MaxUpgradeLevel => 0;

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override AbstractModel? CreateListener(CardInstance card) => new ByrdonisEggListener(card);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
    }

    private sealed class ByrdonisEggListener : CardListener
    {
        public ByrdonisEggListener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new ByrdonisEggListener(newOwner);

        public override bool TryModifyRestSiteOptions(RunState rs, PlayerState player, ICollection<RestSiteOption> options)
        {
            if (!ReferenceEquals(player, Card.Owner))
            {
                return false;
            }
            // v0.113.0 (Models.Cards/ByrdonisEgg.cs:27): a second egg adds no second Hatch option. v0.111.0 ByrdonisEgg.cs:20-27
            // added one per egg.
            if (rs.IsV0113 && options.Any(o => o is HatchRestSiteOption))
            {
                return false;
            }
            options.Add(new HatchRestSiteOption(player));
            return true;
        }
    }
}
