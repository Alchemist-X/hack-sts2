using Sts2Sim.Core.State;

namespace Sts2Sim.Vec;

// Inputs v3 (appended 2026-11-15; sim/VEC.md "Inputs v3 fields"; spec: scratchpad night/v3/SPEC.md). The two encoders
// are partial methods so that the forecast (ObservationEncoder.Forecast.cs) and the end-of-turn sums
// (ObservationEncoder.CombatX.cs) are written in separate files by separate owners: until a file implements its
// method the call is removed by the compiler and the buffer stays zero (ClearObservation). Neither may touch `status`
// (no TableOverflow bit from these buffers: the digests of the older buffers include the status).
public static partial class ObservationEncoder
{
    /// <summary>enemy_forecast [Enemies * 2 * EnemyIntents * 4] and enemy_forecast_x [Enemies * 6]; zero-filled on entry.</summary>
    static partial void EncodeEnemyForecast(CombatState cs, Span<int> forecast, Span<int> forecastX);

    /// <summary>combat_x [7]; zero-filled on entry; <paramref name="gi"/> is global_i after EncodeEnemies.</summary>
    static partial void EncodeCombatX(CombatState cs, ReadOnlySpan<int> gi, Span<int> combatX);
}
