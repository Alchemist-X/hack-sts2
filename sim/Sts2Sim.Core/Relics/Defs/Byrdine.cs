using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/Byrdine.cs. Event relic (EventRelicPool). Same shape as BYRDPIP (pet summoned before
// every combat), but on pickup every BYRD_SWOOP becomes a GOD_BYRD (kept upgraded), and there is no swoop counter or
// Evolve rest-site option. GOD_BYRD (batch 2) and BYRDINE_MONSTER (batch 4) are [VersionExclusive("0.113.0")], so is this.
[VersionExclusive("0.113.0")]
public sealed class Byrdine : RelicModel
{
    public const string RelicId = "BYRDINE";

    // Models.Relics/Byrdine.cs:243 PlayerCmd.AddPet<ByrdineMonster>
    public const string PetMonsterId = "BYRDINE_MONSTER";

    public const string ByrdSwoopCardId = "BYRD_SWOOP";

    public const string GodByrdCardId = "GOD_BYRD";

    // Models.Relics/Byrdine.cs:256 HairOptions; :277 default HairOptions[0]
    public static readonly string[] HairOptions = { "hair/v1", "hair/v2", "hair/v3", "hair/v4" };

    public override string Id => RelicId;

    public override bool AddsPet => true;

    public override RelicRarity Rarity => RelicRarity.Event;

    public override bool HasUponPickupEffect => true;

    public override bool SpawnsPets => true;

    // [SavedProperty] Hair (Models.Relics/Byrdine.cs:258-270): cosmetic pet hair read by ByrdineMonster's skin, held so saves
    // import it. Nothing in the decompile rolls it (unlike Byrdpip's Skin), so it stays HairOptions[0] unless a save sets it.
    public string Hair { get; set; } = HairOptions[0];

    // Models.Relics/Byrdine.cs:315 (state machine :52-120)
    public override void AfterObtained(RunState rs)
    {
        var cs = rs.Combat;
        bool inProgress = cs != null && cs.IsInProgress;
        // :52 deck BYRD_SWOOPs; :55 plus every combat card while a combat is in progress
        var swoops = Owner.Deck.Where(c => c.Id == ByrdSwoopCardId).ToList();
        if (inProgress)
        {
            swoops.AddRange(Owner.AllPiles.SelectMany(p => p.Cards).Where(c => c.Id == ByrdSwoopCardId));
        }
        foreach (var current in swoops)
        {
            // :72-77 CardScope.CreateCard<GodByrd>; upgraded when the swoop was; CardCmd.Transform
            bool inCombat = cs != null && current.IsInCombat(cs);
            var godByrd = inCombat
                ? cs!.CreateCard(GodByrdCardId, current.Owner)
                : CardFactory.CreateRunCard(rs, CardRegistry.Get(GodByrdCardId), current.Owner);
            if (current.IsUpgraded)
            {
                CardCmd.Upgrade(inCombat ? cs : null, godByrd);
            }
            CardCmd.Transform(rs, current, godByrd);
        }
        if (inProgress)
        {
            SummonPet(cs!);
        }
    }

    // Models.Relics/Byrdine.cs:328 (state machine :127-160)
    public override void BeforeCombatStart(RunState rs)
    {
        SummonPet(rs.Combat ?? throw new InvalidOperationException(RelicId + ".BeforeCombatStart without combat"));
    }

    // Models.Relics/Byrdine.cs:341 (state machine :243)
    private void SummonPet(CombatState cs)
    {
        if (!MonsterRegistry.TryGet(PetMonsterId, out var def))
        {
            return;
        }
        PlayerCmd.AddPet(cs, Owner, def);
    }
}
