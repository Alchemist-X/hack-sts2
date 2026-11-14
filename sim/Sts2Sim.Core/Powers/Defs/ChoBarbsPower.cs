using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/ChoBarbsPower.cs. Temporary Thorns from the CHO_BARBS card (batch 2).
[VersionExclusive("0.113.0")]
public sealed class ChoBarbsPower : TemporaryThornsPower
{
    public const string PowerId = "CHO_BARBS_POWER";

    public const string OriginId = "CHO_BARBS";

    public override string Id => PowerId;

    public override string OriginModelId => OriginId;
}
