namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/MythicForm.cs (read
// through decompiled-d009478a Models.Cards/MythicForm.cs; GAPS.md section 10): cost 3, Power, Rare, Self (:118-120),
// CanBeGeneratedInCombat false (:116), no vars, no OnUpgrade override (the upgrade changes only what OnPlay does). OnPlay:
// MYTHIC_FORM_POWER 1 on the owner, applier the owner, source this card (:80); if this card is upgraded, IncrementUpgraded() on
// the returned power (:92-94; a second upgraded copy stacks Amount 2 and Upgraded 2). The PowerUp animation is not ported.
[VersionExclusive("0.113.0")]
public sealed class MythicForm : CardDef
{
    public const string CardId = "MYTHIC_FORM";
    public const int Cost = 3;
    public const decimal PowerAmount = 1m;

    public MythicForm()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    // MythicForm.cs:116
    public override bool CanBeGeneratedInCombat => false;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var mythicForm = play.Card;
        var owner = mythicForm.Owner;
        var mythicFormPower = PowerCmd.Apply<MythicFormPower>(cs, owner, PowerAmount, owner, mythicForm); // MythicForm.cs:80
        if (mythicForm.IsUpgraded)
        {
            mythicFormPower?.IncrementUpgraded(); // MythicForm.cs:92-94
        }
    }
}
