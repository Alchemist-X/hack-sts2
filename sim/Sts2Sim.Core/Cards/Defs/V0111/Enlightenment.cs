using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// FROZEN COPY (v0.111.0 rules) of Cards/Defs/Enlightenment.cs as of commit 06a2c25 (pre-migration), class renamed.
// v0.111.0 Models.Cards/Enlightenment.cs:12: CanonicalKeywords = { Exhaust } (v0.113.0 has none). A frozen copy because canonical
// keywords are prototype data. See docs/version-migration-playbook.md "Gating old rules".
[RulesUntil(GameVersions.V0111)]
public sealed class EnlightenmentV0111 : CardDef
{
    public const string CardId = "ENLIGHTENMENT";
    public const int Cost = 0;
    public const int MaxCost = 1;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public EnlightenmentV0111()
        : base(CardId, Cost, CardType.Skill, CardRarity.Event, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var enlightenment = play.Card;
        var hand = enlightenment.Owner.Hand.Cards;
        for (int i = 0; i < hand.Count; i++)
        {
            var current = hand[i];
            if (enlightenment.IsUpgraded)
            {
                current.EnergyCost.SetThisCombat(MaxCost, reduceOnly: true);
            }
            else
            {
                current.EnergyCost.SetThisTurnOrUntilPlayed(MaxCost, reduceOnly: true);
            }
        }
    }
}
