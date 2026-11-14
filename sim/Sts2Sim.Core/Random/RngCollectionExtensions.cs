namespace Sts2Sim.Core.Random;

public static class RngCollectionExtensions
{
    public static List<T> StableShuffle<T>(this List<T> list, Rng rng) where T : IComparable<T>
    {
        list.Sort();
        return UnstableShuffle(list, rng);
    }

    public static List<T> StableShuffle<T>(this List<T> list, Rng rng, IComparer<T> comparer)
    {
        list.Sort(comparer);
        return UnstableShuffle(list, rng);
    }

    public static List<T> StableShuffle<T>(this List<T> list, Rng rng, Comparison<T> comparison)
    {
        list.Sort(comparison);
        return UnstableShuffle(list, rng);
    }

    public static List<T> UnstableShuffle<T>(this List<T> list, Rng rng)
    {
        // v0.113.0 Extensions/ListExtensions.cs:23: one NextUnsignedLong from the caller's RNG seeds a fresh Rng that does the swaps
        // (drawn even for lists of 0 or 1 element). v0.111.0 (ListExtensions.cs:21-36) swapped with the caller's RNG directly.
        if (rng.ReseededShuffle)
        {
            rng = new Rng(rng.NextUnsignedLong());
        }
        int num = list.Count;
        while (num > 1)
        {
            num--;
            int num2 = rng.NextInt(num + 1);
            int num3 = num2;
            int num4 = num;
            T val = list[num];
            T val2 = list[num2];
            list[num3] = val;
            list[num4] = val2;
        }
        return list;
    }

    public static IEnumerable<T> TakeRandom<T>(this IEnumerable<T> collection, int count, Rng rng)
    {
        return UnstableShuffle(collection.ToList(), rng).Take(count);
    }
}
