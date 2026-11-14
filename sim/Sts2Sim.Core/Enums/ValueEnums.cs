namespace Sts2Sim.Core;

[Flags]
public enum ValueProp
{
    None = 0,
    Unblockable = 2,
    Unpowered = 4,
    Move = 8,
    SkipHurtAnim = 0x10,
    // v0.113.0 ValueProps/ValueProp.cs:12 (Fool arrows).
    FromArrow = 0x20
}

[Flags]
public enum ModifyDamageHookType
{
    None = 0,
    Additive = 2,
    Multiplicative = 4,
    Cap = 8,
    All = 0xE
}

[Flags]
public enum HpLossHookPhase
{
    None = 0,
    BeforeOsty = 1,
    AfterOsty = 2,
    All = 3,
    // v0.113.0 Hooks/HpLossHookPhase.cs renumbers to BeforeWuppy 1, BeforeOsty 2, AfterOsty 4, All 6; the sim keeps its values
    // and appends BeforeWuppy. All stays BeforeOsty | AfterOsty (game All = 6 excludes BeforeWuppy); Hook.ModifyHpLost
    // (v0.113.0 Hooks/Hook.cs:11001, :11040) only acts on the two Osty flags. The Wuppy redirect in CreatureCmd is not ported.
    BeforeWuppy = 4
}
