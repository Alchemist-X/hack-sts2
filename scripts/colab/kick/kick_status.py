#!/usr/bin/env python3
"""kick_status.py RUN_DIR   (stdlib; VM side, `kick_provision.sh status`)

One line from status.json (state, update, env steps, wall hours, session, params, recent fresh progress) and one from
the last metrics.jsonl row (update, time, lr, kick_coef / kick_kl / kick_agree, entropy, approx_kl, t_total_s split,
env steps per second, GPU peak memory), plus the last periodic dev-128 eval row. Missing pieces print as n/a.
"""
import json, os, sys


def last_line(path):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - 65536))
            lines = [x for x in f.read().decode(errors="replace").splitlines() if x.strip()]
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError, IndexError):
        return None


def g(d, k, fmt="{}"):
    v = (d or {}).get(k)
    if v is None:
        return "n/a"
    try:
        return fmt.format(v)
    except (ValueError, TypeError):
        return str(v)


def main():
    run = sys.argv[1] if len(sys.argv) > 1 else "."
    try:
        st = json.load(open(os.path.join(run, "status.json")))
    except (OSError, ValueError):
        st = None
    if st:
        rec = st.get("recent") or {}
        wall = st.get("wall_s")
        print(f"status: {g(st, 'state')} ({g(st, 'stop_reason')}) update {g(st, 'update')} env_steps {g(st, 'env_steps')} "
              f"wall {wall / 3600 if wall else 0:.2f} h session {g(st, 'session')} params {g(st, 'params')} "
              f"recent fresh_progress {g(rec, 'fresh_progress_mean', '{:.3f}')} updated {g(st, 'updated_at')}")
    else:
        print(f"status: no status.json under {run}")
    m = last_line(os.path.join(run, "metrics.jsonl"))
    if m:
        print("last row: " + " ".join(f"{k} {g(m, k)}" for k in (
            "update", "time", "lr", "kick_coef", "kick_kl", "kick_agree", "entropy", "approx_kl", "explained_variance",
            "fresh_progress_mean", "t_total_s", "t_env_s", "t_infer_s", "t_update_s", "env_steps_per_s", "gpu_mem_peak_mb")))
    else:
        print("last row: no metrics.jsonl rows")
    ev = None
    try:
        with open(os.path.join(run, "evals.jsonl")) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("eval_at") and r.get("mode") == "greedy-off":
                    ev = r
    except OSError:
        pass
    print("last dev-128 greedy-off: " + (f"u{ev.get('update')} progress {g(ev, 'progress_mean', '{:.3f}')} "
                                         f"act {ev.get('act_reached')} wins {ev.get('wins')}" if ev else "n/a"))


if __name__ == "__main__":
    main()
