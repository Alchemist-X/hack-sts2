using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

public sealed class Dowsing : CardDef
{
    public const string CardId = "DOWSING";
    public const int Cost = -1;
    public const int MaxRooms = 4; // v0.113.0 (Models.Cards/Dowsing.cs:97); was 5
    public const int MaxRoomsV0111 = 5; // v0.111.0 Models.Cards/Dowsing.cs:96

    /// <summary>Rooms to complete the quest under the current rules version (v0.111.0 recordings replay on 5).</summary>
    public static int MaxRoomsNow => GameVersions.CurrentIsV0113 ? MaxRooms : MaxRoomsV0111;
    public const int CombatFreeAfterRooms = 3;
    public const string RoomsKey = "Rooms";
    public const string AbundanceCardId = "ABUNDANCE";
    public const ushort StateTag = 0xCB63;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Unplayable });

    public Dowsing()
        : base(CardId, Cost, CardType.Quest, CardRarity.Quest, TargetType.None)
    {
    }

    public override int MaxUpgradeLevel => 0;

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DynamicVar(RoomsKey, MaxRoomsNow)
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
        card.Vars[RoomsKey].BaseValue = GameVersions.CurrentIsV0113
            ? Math.Max(1, MaxRooms - value) // v0.113.0 Dowsing.cs:122
            : MaxRoomsV0111 - value; // v0.111.0 Dowsing.cs:121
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

        // v0.113.0 (Models.Cards/Dowsing.cs:144-166): from the third Unknown room on, Unknown points roll neither Monster nor Elite
        public override IReadOnlySet<RoomType> ModifyUnknownMapPointRoomTypes(RunState rs, IReadOnlySet<RoomType> roomTypes)
        {
            var val2 = new HashSet<RoomType>(roomTypes);
            if (rs.IsV0113 && GetRoomsEntered(Card) >= CombatFreeAfterRooms) // v0.111.0 has no such override
            {
                val2.Remove(RoomType.Monster);
                val2.Remove(RoomType.Elite);
            }
            return val2;
        }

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
            if (GetRoomsEntered(Card) >= (rs.IsV0113 ? MaxRooms : MaxRoomsV0111))
            {
                PlayerCmd.CompleteQuest(rs, Card);
                CardCmd.TransformDeckCardTo(rs, Card, AbundanceCardId);
            }
        }
    }
}
