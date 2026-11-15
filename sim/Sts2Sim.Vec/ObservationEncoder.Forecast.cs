using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.State;

namespace Sts2Sim.Vec;

// Inputs v3 (2026-11-15): enemy_forecast and enemy_forecast_x from the Core walker MoveForecast (sim/VEC.md "Inputs v3
// fields", H8). The encoder only copies the walker's Known flags, the count of moves done, the cycle length and the
// intents of the known steps through PlayerView.Intent (the same expressions as EncodeEnemies); it never reads the
// predicted moves' identities.
public static partial class ObservationEncoder
{
    static partial void EncodeEnemyForecast(CombatState cs, Span<int> forecast, Span<int> forecastX)
    {
        var monsters = cs.Monsters;
        int n = Math.Min(monsters.Count, Caps.Enemies);
        if (n == 0)
        {
            return;
        }
        int xw = Schema.EnemyForecastXFields.Length;
        int iw = Schema.ForecastIntentFields.Length;
        int stepW = Caps.EnemyIntents * iw;
        int rowW = Schema.ForecastSteps * stepW;
        var targets = S.Targets;
        targets[0] = cs.Player;
        try
        {
            for (int j = 0; j < n; j++)
            {
                var m = monsters[j];
                if (!m.IsEnemy || !m.IsAlive || !MoveForecast.Compute(cs, m, out var r))
                {
                    continue;
                }
                var x = forecastX.Slice(j * xw, xw);
                x[EfxCol.MovesDone] = r.MovesDone;
                if (r.Known1)
                {
                    x[EfxCol.Known1] = 1;
                    x[EfxCol.IntentN1] = WriteStep(cs, m, r.Intents1!, forecast.Slice(j * rowW, stepW), targets);
                }
                if (r.Known2)
                {
                    x[EfxCol.Known2] = 1;
                    x[EfxCol.IntentN2] = WriteStep(cs, m, r.Intents2!, forecast.Slice(j * rowW + stepW, stepW), targets);
                }
                x[EfxCol.CycleLen] = r.CycleLen;
            }
        }
        finally
        {
            targets[0] = null!;
        }
    }

    /// <summary>The first CAP_ENEMY_INTENTS intents of a forecast step, as EncodeEnemies writes enemy_intents; returns the rows written.</summary>
    private static int WriteStep(CombatState cs, MonsterState m, IReadOnlyList<AbstractIntent> list, Span<int> step, CreatureState[] targets)
    {
        int iw = Schema.ForecastIntentFields.Length;
        int ni = Math.Min(list.Count, Caps.EnemyIntents);
        for (int k = 0; k < ni; k++)
        {
            var view = PlayerView.Intent(cs, m, list[k], targets);
            var it = step.Slice(k * iw, iw);
            it[EfCol.Type] = (int)view.Type;
            it[EfCol.Damage] = view.Damage ?? 0;
            it[EfCol.Times] = view.Times ?? 0;
            it[EfCol.CardCount] = view.CardCount ?? 0;
        }
        return ni;
    }
}
