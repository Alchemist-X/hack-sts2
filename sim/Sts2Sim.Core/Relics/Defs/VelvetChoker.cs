namespace Sts2Sim.Core.Relics;

public sealed class VelvetChoker : RelicModel
{
    public const string RelicId = "VELVET_CHOKER";

    // Display copy of the live count, refreshed where the game raises DisplayAmountChanged.
    private int _cardsPlayedThisTurn;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Ancient;

    public override int DisplayAmount => _cardsPlayedThisTurn;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(6),
        new EnergyVar(1)
    };

    public int CardsPlayedThisTurn => _cardsPlayedThisTurn;

    // v0.113.0: the count is read from the combat history (CardPlayStarted entries of the owner this turn,
    // Models.Relics/VelvetChoker.cs:45-54) instead of a counter bumped in AfterCardPlayed, so a card whose play has
    // started already counts while it resolves.
    // v0.111.0 Models.Relics/VelvetChoker.cs:44: the counter bumped in AfterCardPlayed.
    private bool ShouldPreventCardPlay(CombatState cs)
        => (cs.IsV0113 ? GetCardsPlayedThisTurn(cs) : _cardsPlayedThisTurn) >= DynamicVars.Cards.IntValue;

    private int GetCardsPlayedThisTurn(CombatState cs)
    {
        if (!cs.IsInProgress)
        {
            return 0;
        }
        var owner = Owner;
        return cs.History.CountOf<CardPlayStartedEntry>(e => e.Stamp.HappenedThisTurn(cs) && e.CardPlay.PlayerId == owner.CombatId);
    }

    public override decimal ModifyMaxEnergy(CombatState cs, PlayerState player, decimal amount)
    {
        if (!ReferenceEquals(player, Owner))
        {
            return amount;
        }
        return amount + DynamicVars.Energy.BaseValue;
    }

    public override bool ShouldPlay(CombatState cs, CardInstance card, AutoPlayType autoPlayType)
    {
        if (!ReferenceEquals(CombatStatus.CardOwner(cs, card), Owner))
        {
            return true;
        }
        return !ShouldPreventCardPlay(cs);
    }

    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!cs.IsV0113)
        {
            // v0.111.0 Models.Relics/VelvetChoker.cs:66-69
            if (ReferenceEquals(CombatStatus.CardOwner(cs, cardPlay.Card), Owner))
            {
                _cardsPlayedThisTurn++;
            }
            return;
        }
        _cardsPlayedThisTurn = GetCardsPlayedThisTurn(cs);
    }

    public override void AfterRoomEntered(RunState rs, AbstractRoom room)
    {
        if (room is not CombatRoom)
        {
            return;
        }
        _cardsPlayedThisTurn = 0;
    }

    public override void AfterCombatEnd(RunState rs, CombatRoom? room)
    {
        _cardsPlayedThisTurn = 0;
    }

    public override void BeforeSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        _cardsPlayedThisTurn = 0;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteInt32(_cardsPlayedThisTurn);
    }
}
