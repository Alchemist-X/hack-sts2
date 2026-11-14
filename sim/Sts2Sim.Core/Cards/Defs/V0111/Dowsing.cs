using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// FROZEN COPY (v0.111.0 rules) of Cards/Defs/Dowsing.cs as of commit 06a2c25 (pre-migration), class renamed.
// v0.111.0 Models.Cards/Dowsing.cs:59,96,104,121: maxRooms 5 (Rooms var 5, BaseValue 5 - RoomsEntered, completes at 5), and no
// ModifyUnknownMapPointRoomTypes override (v0.113.0 Dowsing.cs:97,144-166 added it and lowered maxRooms to 4). A frozen copy because
// the v0.113.0 listener overrides one more hook. See docs/version-migration-playbook.md "Gating old rules".
[RulesUntil(GameVersions.V0111)]
public sealed class DowsingV0111 : CardDef
{
    public const string CardId = "DOWSING";
    public const int Cost = -1;
    public const int MaxRooms = 5;
    public const string RoomsKey = "Rooms";
    public const string AbundanceCardId = "ABUNDANCE";
    public const ushort StateTag = 0xCB63;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Unplayable });

    public DowsingV0111()
        : base(CardId, Cost, CardType.Quest, CardRarity.Quest, TargetType.None)
    {
    }

    public override int MaxUpgradeLevel => 0;

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DynamicVar(RoomsKey, MaxRooms)
    };

    public override CardExtraState? CreateExtraState() => new DowsingState();

    public override AbstractModel? CreateListener(CardInstance card) => new DowsingListener(card);

    public static int GetRoomsEntered(CardInstance card) => ((DowsingState)card.Extra!).RoomsEntered;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
    }

    private static void SetRoomsEntered(CardInstance card, int value)
    {
        ((DowsingState)card.Extra!).RoomsEntered = value;
        card.Vars[RoomsKey].BaseValue = MaxRooms - value;
    }

    private sealed class DowsingState : CardExtraState
    {
        public int RoomsEntered { get; set; }

        public override CardExtraState DeepClone() => (DowsingState)MemberwiseClone();

        public override void WriteCanonical(CanonicalWriter w)
        {
            w.WriteTag(StateTag);
            w.WriteInt32(RoomsEntered);
        }
    }

    private sealed class DowsingListener : CardListener
    {
        public DowsingListener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new DowsingListener(newOwner);

        public override void BeforeRoomEntered(RunState rs, AbstractRoom room)
        {
            if (!Card.IsInDeck || rs.CurrentRooms.Count > 1)
            {
                return;
            }
            var coord = rs.CurrentMapCoord;
            var currentMapPoint = coord.HasValue ? rs.Map?.GetPoint(coord.Value) : null;
            if (currentMapPoint == null || currentMapPoint.PointType != MapPointType.Unknown)
            {
                return;
            }
            SetRoomsEntered(Card, GetRoomsEntered(Card) + 1);
            if (GetRoomsEntered(Card) >= MaxRooms)
            {
                PlayerCmd.CompleteQuest(rs, Card);
                CardCmd.TransformDeckCardTo(rs, Card, AbundanceCardId);
            }
        }
    }
}
