using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/BrightenUp.cs:
// cost 1, Skill, Rare, Self (:164), Exhaust (:149). Vars "Joy" 2, "Sadness" 2 in that order (:157-160); upgrade +1 Joy
// (:181-183). OnPlay state machine: TriggerAnim (:66), then (IL_0096, :110-116) the Sadness cards into the hand, then
// (IL_0147, :92-100) the Joy cards into the hand, each batch through AddGeneratedCardsToCombat with the owner as creator.
// The plan's one-liner says Joy first; the control flow is Sadness first (decompiled-d009478a BrightenUp.cs agrees). With a
// nearly full hand the Sadness cards therefore take the free slots and the Joy cards overflow.
[VersionExclusive("0.113.0")]
public sealed class BrightenUp : CardDef
{
    public const string CardId = "BRIGHTEN_UP";
    public const int Cost = 1;
    public const string JoyKey = "Joy";
    public const string SadnessKey = "Sadness";
    public const decimal BaseJoy = 2m;
    public const decimal BaseSadness = 2m;
    public const decimal JoyUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public BrightenUp()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // BrightenUp.cs:157-160
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DynamicVar(JoyKey, BaseJoy),
        new DynamicVar(SadnessKey, BaseSadness)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        // BrightenUp.cs:110-116 (IL_0096): Sadness first
        var sadness = new List<CardInstance>();
        for (int i = 0; i < card.Vars[SadnessKey].BaseValue; i++)
        {
            sadness.Add(cs.CreateCard(Sadness.CardId, owner));
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, sadness, PileType.Hand, owner);
        // BrightenUp.cs:92-100 (IL_0147): then Joy
        var joy = new List<CardInstance>();
        for (int j = 0; j < card.Vars[JoyKey].BaseValue; j++)
        {
            joy.Add(cs.CreateCard(Joy.CardId, owner));
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, joy, PileType.Hand, owner);
    }

    // BrightenUp.cs:181-183
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[JoyKey].UpgradeValueBy(JoyUpgrade);
    }
}
