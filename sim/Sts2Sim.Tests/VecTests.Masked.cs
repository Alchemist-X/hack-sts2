using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

public static unsafe partial class VecTests
{
    public static void Test_VecMasked_ExcludedSlotsAndFullMaskParity()
    {
        var env = NewEnv(4, 2, stepCap: 4, autoReset: false);
        var reference = NewEnv(4, 2, stepCap: 4, autoReset: false);
        using var nb = new NativeBuffers(4);
        using var rb = new NativeBuffers(4);
        env.Reset(default, default, nb.Table);
        reference.Reset(default, default, rb.Table);
        var actions = new[] { 0, 0, 0, 0 };
        for (int t = 0; t < 6; t++)
        {
            env.StepMasked(actions, new byte[] { 1, 1, 1, 1 }, nb.Table);
            reference.Step(actions, rb.Table);
            AssertBuffersEqual(nb, rb, $"full mask t={t}");
            Assert.SequenceEqual(Hashes(env), Hashes(reference));
        }
        // Includes ended slots, their nonzero signals, and a slot with an illegal action/error.
        env.Reset(new byte[] { 1, 0, 0, 0 }, default, nb.Table);
        env.StepMasked(new[] { int.MaxValue, 0, 0, 0 }, new byte[] { 1, 0, 0, 0 }, nb.Table);
        var before = CopyAll(nb);
        var hashes = Hashes(env);
        var errors = Enumerable.Range(0, 4).Select(i => env.Slots[i].LastError).ToArray();
        for (int t = 0; t < 4; t++)
        {
            env.StepMasked(actions, new byte[4], nb.Table);
            AssertOtherRowsUntouched(nb, before, new HashSet<int>(), "empty mask");
            Assert.SequenceEqual(hashes, Hashes(env));
            Assert.SequenceEqual(errors, Enumerable.Range(0, 4).Select(i => env.Slots[i].LastError));
        }
        env.Reset(new byte[] { 0, 1, 0, 0 }, default, nb.Table);
        before = CopyAll(nb);
        hashes = Hashes(env);
        env.StepMasked(actions, new byte[] { 0, 255, 0, 0 }, nb.Table);
        AssertOtherRowsUntouched(nb, before, new HashSet<int> { 1 }, "one mask");
        foreach (int i in new[] { 0, 2, 3 }) Assert.Equal(hashes[i], env.StateHash(i));
    }

    public static void Test_VecMasked_AbiAndValidation()
    {
        delegate* unmanaged<long, int*, byte*, void**, int> step = &Exports.StepMasked;
        Assert.Equal(-1, step(987654321, null, null, null));
        var env = NewEnv(2, 1);
        using var nb = new NativeBuffers(2);
        env.Reset(default, default, nb.Table);
        var before = CopyAll(nb);
        bool failed = false;
        try { env.StepMasked(new int[2], new byte[1], nb.Table); }
        catch (ArgumentException) { failed = true; }
        Assert.True(failed);
        AssertOtherRowsUntouched(nb, before, new HashSet<int>(), "invalid lengths");
        // Invalid managed arguments are checked before any slot mutation.
        failed = false;
        try { env.StepMasked(new int[1], new byte[2], nb.Table); }
        catch (ArgumentException) { failed = true; }
        Assert.True(failed);
        AssertOtherRowsUntouched(nb, before, new HashSet<int>(), "invalid actions");
    }
}
