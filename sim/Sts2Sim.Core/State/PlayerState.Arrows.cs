namespace Sts2Sim.Core.State;

// v0.113.0 Entities.Players/PlayerCombatState.cs (decompiled-d009478a :28, :126-128, :149-153, :181-185): the Fool's arrow slots.
// The game keeps them on PlayerCombatState, which exists only during a combat; the sim keeps them on PlayerState, resets them at
// combat start (CombatLoop.ResetCombatState, from CharacterDef.BaseArrowSlotCount) and clears them at combat end. The list is
// empty for every state without Fool content, and then it is neither copied into nor written to the canonical hash.
public sealed partial class PlayerState
{
    private List<ArrowSlot> _arrows = new();

    public IReadOnlyList<ArrowSlot> Arrows => _arrows;

    // PlayerCombatState.cs:128
    public int AvailableArrowCount
    {
        get
        {
            int count = 0;
            var arrows = _arrows;
            for (int i = 0; i < arrows.Count; i++)
            {
                if (arrows[i].IsAvailable)
                {
                    count++;
                }
            }
            return count;
        }
    }

    // PlayerCombatState.cs:181-185: a new slot is appended, Retrieved.
    public ArrowSlot GainArrow()
    {
        var slot = new ArrowSlot(this, _arrows.Count);
        _arrows.Add(slot);
        return slot;
    }

    // Combat start (PlayerCombatState.cs:149-153 builds a fresh list with BaseArrowSlotCount slots) and combat end.
    public void ResetArrows(int baseArrowSlotCount)
    {
        if (_arrows.Count != 0)
        {
            _arrows = new List<ArrowSlot>();
        }
        for (int i = 0; i < baseArrowSlotCount; i++)
        {
            GainArrow();
        }
    }

    private void CopyArrowsFrom(PlayerState source)
    {
        var sourceArrows = source._arrows;
        if (sourceArrows.Count == 0)
        {
            return;
        }
        _arrows = new List<ArrowSlot>(sourceArrows.Count);
        for (int i = 0; i < sourceArrows.Count; i++)
        {
            _arrows.Add(sourceArrows[i].CloneFor(this));
        }
    }

    // Written only when non-empty (StateCanonicalTags.PlayerArrows), so every arrow-free state hashes as before.
    private void WriteArrowsCanonical(CanonicalWriter w)
    {
        var arrows = _arrows;
        if (arrows.Count == 0)
        {
            return;
        }
        w.WriteTag(StateCanonicalTags.PlayerArrows);
        w.WriteCount(arrows.Count);
        for (int i = 0; i < arrows.Count; i++)
        {
            w.WriteInt32((int)arrows[i].Status);
            w.WriteBool(arrows[i].DestroyAfterImpaled);
        }
    }
}
