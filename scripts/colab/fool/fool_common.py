"""fool_common.py - shared helpers of the Fool run scripts (standard library only; runs on the Colab VM and the Mac).

Imported by fool_guard.py, fool_status.py, fool_smoke_check.py and fool_report.py through an explicit sys.path entry
(the scripts run with `python3 -I`, which does not put the script directory on sys.path).

Contents: line.env parsing, the unit-budget arithmetic (one place, so the chain, the status file and the report agree),
JSONL reading that tolerates a half-written last line, per-game results of a protocol evaluation directory, paired
per-seed differences with a t interval, Wilson intervals, and the boss funnel of an evaluation.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from statistics import NormalDist

A0_SET = "fool-a0-dev-s128"
A10_SET = "fool-a10-dev-s128"
# CPU reference numbers of the converted start (docs/fool-training-readiness-2026-11-14.md, final code)
CPU_REF = {A0_SET: 0.3660286953125, A10_SET: 0.2618}
START_UPDATE = 4440
START_WEIGHTS_HASH = "9b8f84e976acea9a"      # transplanted student on the Mac (torch 2.15.0, CPU)
STUDENT_SHA256 = "834b2a3efee69c1ee5aa273225ff04578946ff374e80e1a4def2e817512ffc5b"   # student-k20-u4440.pt
# run 2 (docs/fool-run2-plan-2026-11-15.md): the frozen final-only A/B set, used by the final stage and nothing else
AB_SET = "fool-a10-ab-s512"


def set_tag(seedset: str) -> str:
    """Short tag of a Fool seed set, the name of its baseline / final evaluation directory and the suffix of its
    per-set line.env knobs (REF_<TAG>, REG_MIN_DROP_<TAG>). The two development sets keep their run-1 / run-2 tags
    fool-a0-dev-s128 -> "a0" and fool-a10-dev-s128 -> "a10"; any other name drops the "fool-" prefix, the "-s<N>" size
    suffix, a "-dev" and every "-" (fool-a10-ab-s512 -> "a10ab", fool-a10-ab2-s512 -> "a10ab2"), so two different sets
    of one run never share a directory. (Before 2026-11-16 every name containing "-a10-" mapped to "a10": a run whose
    periodic and watch sets are both A10 sets would have written both baselines into evals/baseline/a10.)"""
    t = seedset[len("fool-"):] if seedset.startswith("fool-") else seedset
    t = re.sub(r"-s\d+$", "", t)
    t = re.sub(r"-dev$", "", t)
    t = re.sub(r"[^A-Za-z0-9]", "", t).lower()
    return t or "set"


def set_games(seedset: str):
    """The number of games of a seed set as its name states it ("-s<N>" suffix: fool-a10-dev-s128 -> 128,
    fool-a10-ab-s512 -> 512), else None (the caller then accepts any non-zero count)."""
    m = re.search(r"-s(\d+)$", seedset or "")
    return int(m.group(1)) if m else None


def run_sets(env: dict) -> list[dict]:
    """The run's two in-training evaluation sets, from line.env: EVAL_SET (periodic, every EVAL_EVERY updates, the
    primary curve that also selects best.pt and drives the drop-from-best rule; default fool-a0-dev-s128, run 1) and
    EVAL_AT_SET (fixed-endpoint, every EVAL_AT_EVERY updates with a pinned checkpoint; default fool-a10-dev-s128). Run 2
    swapped them; runs fool-a10-10 / -11 use fool-a10-ab-s512 (periodic) and fool-a10-dev-s128 (watch). Each entry:
    {"tag", "seedset", "eval_at", "primary", "games"}; the primary one comes first."""
    p = env.get("EVAL_SET") or A0_SET
    w = env.get("EVAL_AT_SET") or A10_SET
    return [{"tag": set_tag(p), "seedset": p, "eval_at": False, "primary": True, "games": set_games(p)},
            {"tag": set_tag(w), "seedset": w, "eval_at": True, "primary": False, "games": set_games(w)}]


def ref_knob(env: dict, seedset: str, primary=None):
    """(knob name, value) of the stage-0 reference of a set: REF_EVAL (the periodic EVAL_SET) / REF_EVAL_AT (the watch
    EVAL_AT_SET) when set, else REF_<TAG> (REF_A0 / REF_A10: runs 1 and 2, where the tag named the set), else (None,
    None). `primary` None = decided from line.env's EVAL_SET."""
    if primary is None:
        primary = seedset == (env.get("EVAL_SET") or A0_SET)
    for k in ("REF_EVAL" if primary else "REF_EVAL_AT", f"REF_{set_tag(seedset).upper()}"):
        v = num(env.get(k))
        if v is not None:
            return k, v
    return None, None


def ref_score(env: dict, seedset: str, primary=None):
    """The reference mean the start must reproduce in stage 0: line.env REF_EVAL / REF_EVAL_AT / REF_<TAG> (ref_knob;
    run 2 on: the source run's own evaluation of the start checkpoint on the same GPU type), else the CPU reference of
    the converted Silent student (run 1)."""
    v = ref_knob(env, seedset, primary)[1]
    return v if v is not None else CPU_REF.get(seedset)


# ------------------------------------------------------------------------------------------------ files
def read_env(path) -> dict:
    """KEY=VALUE lines of a line.env (shell quoting of the simple kind: "..." or '...'); comments and blanks ignored."""
    out = {}
    try:
        text = Path(path).read_text()
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            out[k] = v
    return out


def read_jsonl(path) -> list[dict]:
    """Rows of a JSONL file; a malformed line (a row being written) is skipped. NaN / Infinity are accepted."""
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    rows.append(r)
    except OSError:
        pass
    return rows


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj) -> None:
    """Atomic write (tmp + rename), so a reader never sees half a file."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def num(v):
    """float(v) or None (None, strings that are not numbers, booleans)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def finite(v) -> bool:
    x = num(v)
    return x is not None and math.isfinite(x)


# ------------------------------------------------------------------------------------------------ budget
def budget(env: dict) -> dict:
    """The unit budget in epochs. CREATED = runtime creation (UNIX time); BUDGET_UNITS / UNITS_PER_HOUR = the hours the
    budget buys; the chain ends (": done", which makes the keepalive stop the runtime) STOP_MARGIN_S before the money
    runs out, the final stage gets FINAL_S before that, and training ends at the training deadline."""
    created = int(float(env.get("CREATED", 0) or 0))
    units = float(env.get("BUDGET_UNITS", 60) or 60)
    uph = float(env.get("UNITS_PER_HOUR", 6.7) or 6.7)
    stop_margin = int(float(env.get("STOP_MARGIN_S", 900) or 900))
    final_s = int(float(env.get("FINAL_S", 1800) or 1800))
    money_end = created + int(units / uph * 3600)
    hard_end = money_end - stop_margin
    deadline = hard_end - final_s
    return {"created": created, "budget_units": units, "units_per_hour": uph, "money_end": money_end,
            "hard_end": hard_end, "train_deadline": deadline, "final_s": final_s, "stop_margin_s": stop_margin,
            "budget_hours": units / uph}


def units_used(env: dict, now: float) -> float:
    b = budget(env)
    return max(0.0, (now - b["created"]) / 3600.0 * b["units_per_hour"]) if b["created"] else 0.0


# ------------------------------------------------------------------------------------------------ statistics
def t_quantile(p: float, df: int) -> float:
    """Student t quantile (Cornish-Fisher around the normal; |error| < 0.01 for df >= 5), the same as alerts.py."""
    z = NormalDist().inv_cdf(p)
    df = max(int(df), 1)
    return (z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2)
            + (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / (384 * df ** 3))


def mean_ci(xs, alpha: float = 0.05) -> dict | None:
    xs = [float(x) for x in xs if finite(x)]
    n = len(xs)
    if n == 0:
        return None
    m = sum(xs) / n
    if n < 2:
        return {"n": n, "mean": m, "lo": None, "hi": None}
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    h = t_quantile(1 - alpha / 2, n - 1) * sd / math.sqrt(n)
    return {"n": n, "mean": m, "sd": sd, "lo": m - h, "hi": m + h}


def paired(latest: dict, base: dict, alpha: float = 0.05) -> dict | None:
    """Per-seed difference latest - base over the common game keys: n, mean, t interval, better / worse / same."""
    keys = sorted(set(latest) & set(base))
    d = [latest[k] - base[k] for k in keys if finite(latest[k]) and finite(base[k])]
    n = len(d)
    if n < 2:
        return None
    m = sum(d) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in d) / (n - 1))
    se = sd / math.sqrt(n)
    h = t_quantile(1 - alpha / 2, n - 1) * se
    return {"n": n, "mean": m, "sd": sd, "se": se, "lo": m - h, "hi": m + h,
            "better": sum(x > 1e-12 for x in d), "worse": sum(x < -1e-12 for x in d),
            "same": sum(abs(x) <= 1e-12 for x in d)}


def wilson(k: int, n: int, z: float = 1.959964) -> tuple:
    if n <= 0:
        return (None, None)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))


# ------------------------------------------------------------------------------------------------ evaluations
def game_summaries(eval_dir) -> list[dict]:
    p = Path(eval_dir) / "games" if eval_dir else None
    if p is None or not p.is_dir():
        return []
    out = []
    for f in sorted(p.glob("*.summary.json")):
        s = read_json(f)
        if isinstance(s, dict):
            s.setdefault("key", f.name[: -len(".summary.json")])
            out.append(s)
    return out


def game_progress(eval_dir) -> dict:
    """{game key: progress} of a protocol evaluation directory (games/*.summary.json), as alerts.game_progress."""
    out = {}
    for s in game_summaries(eval_dir):
        v = num(s.get("progress"))
        if v is not None:
            out[str(s.get("key"))] = v
    return out


def eval_overview(eval_dir, keys=None) -> dict | None:
    """Mean progress with its interval, wins with a Wilson interval, acts reached, and the boss funnel."""
    ss = game_summaries(eval_dir)
    if keys is not None:
        ss = [s for s in ss if s["key"] in keys]
    if not ss:
        return None
    prog = [num(s.get("progress")) for s in ss]
    ci = mean_ci([p for p in prog if p is not None]) or {}
    wins = sum(1 for s in ss if s.get("result") == "win")
    acts = {}
    for s in ss:
        a = str(s.get("act"))
        acts[a] = acts.get(a, 0) + 1
    boss = {}
    for s in ss:
        fights = s.get("fights") or []
        for be in s.get("boss_entry") or []:
            if not isinstance(be, dict):
                continue
            act = be.get("act")
            b = boss.setdefault(str(act), {"entered": 0, "won": 0, "hp_frac": []})
            b["entered"] += 1
            won = any(isinstance(f, dict) and f.get("floor") == be.get("floor") and f.get("result") == "won"
                      for f in fights) or (s.get("result") == "win" and act == 3)
            b["won"] += int(bool(won))
            if num(be.get("hp")) is not None and num(be.get("max_hp")):
                b["hp_frac"].append(num(be.get("hp")) / num(be.get("max_hp")))
    for b in boss.values():
        hp = b.pop("hp_frac")
        b["hp_entry_mean"] = (sum(hp) / len(hp)) if hp else None
    lo, hi = wilson(wins, len(ss))
    return {"games": len(ss), "mean": ci.get("mean"), "lo": ci.get("lo"), "hi": ci.get("hi"), "wins": wins,
            "win_lo": lo, "win_hi": hi, "acts_ended": dict(sorted(acts.items())), "boss": dict(sorted(boss.items())),
            "median": sorted(p for p in prog if p is not None)[len(ss) // 2] if prog else None}


def eval_rows(run, seedset: str, eval_at=None) -> list[dict]:
    """evals.jsonl rows of `seedset` without an error, by update (eval_at: True = only fixed-endpoint rows,
    False = only periodic rows, None = both). A re-done update keeps its last row."""
    by_u = {}
    for r in read_jsonl(Path(run) / "evals.jsonl"):
        if r.get("seedset") != seedset or r.get("error") or num(r.get("progress_mean")) is None:
            continue
        if eval_at is not None and bool(r.get("eval_at")) != eval_at:
            continue
        by_u[int(r.get("update") or 0)] = r
    return [by_u[u] for u in sorted(by_u)]


def eval_dir_of(run, row: dict):
    d = row.get("dir")
    if not d:
        return None
    return Path(d) if os.path.isabs(d) else Path(run) / d
