#!/usr/bin/env python3
"""kick_smoke_summary.py RUN_DIR [--last N]   (stdlib; VM side, called by `kick_chain.sh --smoke`)

Prints what the smoke has to show before the 23-hour run starts: the model size (status.json params), seconds per
update for the last N metrics rows (t_total_s, t_env_s, t_infer_s, t_update_s) and their mean, the GPU memory fields
of the last row, kick_kl / kick_agree (and kick_coef when logged) of the first and last row, the projected updates
in 23 hours, and the compile-check lines of train.log ("compiled ... vs eager ... OK|MISMATCH"). Missing pieces print
as "n/a"; it never fails on them.
"""
import argparse, json, os


def rows(path):
    out = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run"); ap.add_argument("--last", type=int, default=5)
    a = ap.parse_args()
    m = rows(os.path.join(a.run, "metrics.jsonl"))
    try:
        st = json.load(open(os.path.join(a.run, "status.json")))
    except (OSError, ValueError):
        st = {}
    print(f"smoke {a.run}: {len(m)} metrics rows, status update {st.get('update', 'n/a')}, params {st.get('params', 'n/a')}, "
          f"state {st.get('state', 'n/a')} ({st.get('stop_reason', 'n/a')})")
    keys = ("t_total_s", "t_env_s", "t_infer_s", "t_update_s")
    tail = m[-a.last:]
    for r in tail:
        print(f"  u{r.get('update')}: " + "  ".join(f"{k} {r.get(k, 'n/a')}" for k in keys))
    later = [r for r in m[2:]] or m   # the first rows carry the compile
    if later:
        mean = {k: sum(float(r.get(k) or 0) for r in later) / len(later) for k in keys}
        print("  mean (rows after the first two): " + "  ".join(f"{k} {mean[k]:.2f}" for k in keys))
        if mean["t_total_s"] > 0:
            print(f"  projected: {3600 / mean['t_total_s']:.0f} updates/h, {23 * 3600 / mean['t_total_s']:.0f} in 23 h "
                  "(before periodic evals and checkpoints)")
    if m:
        gpu = "  ".join(f"{k} {v}" for k, v in m[-1].items() if k.startswith("gpu_mem"))
        print("  gpu: " + (gpu or "n/a"))
        for tag, r in (("first", m[0]), ("last", m[-1])):
            print(f"  kick {tag} (u{r.get('update')}): " + "  ".join(
                f"{k} {r.get(k, 'n/a')}" for k in ("kick_coef", "kick_value_coef", "kick_kl", "kick_agree", "kick_value_mse")))
    try:
        with open(os.path.join(a.run, "train.log")) as f:
            lines = [ln.rstrip() for ln in f if "vs eager" in ln or "CompiledMismatch" in ln]
    except OSError:
        lines = []
    print("  compile checks: " + ("none in train.log" if not lines else ""))
    for ln in lines:
        print("    " + ln[:220])


if __name__ == "__main__":
    main()
