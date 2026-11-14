"""In-process alerts (monitoring group H): rules evaluated inside the training process on every metrics row and every
evaluation row, so they fire while nobody's laptop is awake.

A firing appends one row to ``<run>/alerts.jsonl`` ({rule, key, update, time, message, values}), is rate-limited per
(rule, key) (`cooldown_s`, default 1800 s of wall time), and is handed to the notifiers (``--alert-cmd``: a command
that receives the row as one JSON object on stdin, run in a background thread with a 30 s timeout; the W&B alert when
that sink is on). No rule stops the run, except ``loss_not_finite`` with ``--alert-stop-on-nan`` (raises
FloatingPointError after the row is written). The trainer's own stop at a non-finite PPO loss (an older behaviour
that this module does not change) still happens; this module only reports it first.

Rule spec (``--alert-rules``: a JSON file path or an inline JSON text): a list of rule objects, or
{"cooldown_s": S, "rules": [...]}. An object whose "name" matches a default rule overrides that rule's keys
({"name": "approx_kl_high", "threshold": 0.1}); {"name": ..., "enabled": false} turns a rule off; a new name adds a
rule. Rule types:

    nonfinite        fields: [...]                        any listed field of the metrics row is NaN / inf
    above            field, threshold, for                field > threshold on `for` consecutive rows that have it
                     [when_no_kick: true]                 ... only while kick_coef is absent or 0
    below            field, threshold, for                field < threshold on `for` consecutive rows that have it
    above_median     field, factor, for, min_history      field > factor x the session median (>= min_history rows)
    below_median     field, fraction, for, min_history    field < fraction x the session median
    type_below       stat, threshold, for, min_n          by_type.<t>.<stat> < threshold for some decision type t
                                                          (only measurements with by_type.<t>.probe_n >= min_n)
    eval_regression  drop, consecutive, alpha, min_games  an evaluation series (seed set + mode) whose progress_mean
                                                          is below its best so far by more than `drop` for
                                                          `consecutive` evaluations in a row AND whose paired
                                                          per-seed difference against the pinned baseline evaluation
                                                          (--alert-baseline-eval DIR, else the series' first) has a
                                                          (1 - alpha) two-sided t interval entirely below 0
"""

from __future__ import annotations

import json
import math
import os
import shlex
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_RULES = (
    {"name": "loss_not_finite", "type": "nonfinite",
     "fields": ["loss", "policy_loss", "value_loss", "entropy", "grad_norm", "approx_kl"]},
    {"name": "approx_kl_high", "type": "above", "field": "approx_kl", "threshold": 0.05, "for": 5},
    {"name": "entropy_floor", "type": "type_below", "stat": "entropy", "threshold": 0.02, "for": 5, "min_n": 32},
    {"name": "sps_drop", "type": "below_median", "field": "env_steps_per_s", "fraction": 0.5, "for": 5,
     "min_history": 20},
    {"name": "update_size_jump", "type": "above_median", "field": "upd.ratio", "factor": 3.0, "for": 5,
     "min_history": 20},
    {"name": "eval_regression", "type": "eval_regression", "drop": 0.03, "consecutive": 2, "alpha": 0.05,
     "min_games": 8},
    {"name": "ref_kl_high", "type": "above", "field": "ref.kl", "threshold": 0.5, "for": 3, "when_no_kick": True},
    {"name": "host_memory_low", "type": "below", "field": "sys.mem_avail_frac", "threshold": 0.05, "for": 1},
    {"name": "disk_low", "type": "below", "field": "sys.disk_free_gb", "threshold": 5.0, "for": 1},
)
RULE_TYPES = ("nonfinite", "above", "below", "above_median", "below_median", "type_below", "eval_regression")
DEFAULT_COOLDOWN_S = 1800.0


def load_rules(spec: str | None) -> tuple[list[dict], float]:
    """(rules, cooldown_s) from the defaults and an optional spec (path or inline JSON). Raises ValueError on an
    unknown rule type or a malformed spec."""
    rules = {r["name"]: dict(r) for r in DEFAULT_RULES}
    cooldown = DEFAULT_COOLDOWN_S
    if spec:
        s = str(spec).strip()
        text = Path(s).read_text() if (not s.startswith(("[", "{")) and Path(s).is_file()) else s
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"--alert-rules: neither a JSON file nor JSON text ({e})") from e
        if isinstance(data, dict):
            cooldown = float(data.get("cooldown_s", cooldown))
            data = data.get("rules", [])
        if not isinstance(data, list):
            raise ValueError("--alert-rules: expected a list of rule objects or {\"rules\": [...]}")
        for r in data:
            if not isinstance(r, dict) or not r.get("name"):
                raise ValueError(f"--alert-rules: every rule needs a name ({r!r})")
            rules[r["name"]] = {**rules.get(r["name"], {}), **r}
    out = []
    for r in rules.values():
        if r.get("enabled", True) is False:
            continue
        if r.get("type") not in RULE_TYPES:
            raise ValueError(f"alert rule {r.get('name')}: unknown type {r.get('type')!r} (one of {RULE_TYPES})")
        out.append(r)
    return out, cooldown


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def t_quantile(p: float, df: int) -> float:
    """Student t quantile (Cornish-Fisher expansion around the normal quantile; |error| < 0.01 for df >= 5)."""
    from statistics import NormalDist

    z = NormalDist().inv_cdf(p)
    df = max(int(df), 1)
    return (z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2)
            + (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / (384 * df ** 3))


def paired(latest: dict, base: dict) -> dict | None:
    """Per-seed difference latest - base over the common game keys: {n, mean, sd, se}."""
    keys = sorted(set(latest) & set(base))
    d = [latest[k] - base[k] for k in keys if latest[k] is not None and base[k] is not None]
    n = len(d)
    if n < 2:
        return None
    m = sum(d) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in d) / (n - 1))
    return {"n": n, "mean": m, "sd": sd, "se": sd / math.sqrt(n)}


def game_progress(eval_dir) -> dict[str, float]:
    """{game key: progress} of a protocol eval directory (games/*.summary.json); {} when there is none."""
    out = {}
    p = Path(eval_dir) / "games" if eval_dir else None
    if p is None or not p.is_dir():
        return out
    for f in sorted(p.glob("*.summary.json")):
        try:
            s = json.loads(f.read_text())
        except Exception:
            continue
        v = _num(s.get("progress"))
        if v is not None:
            out[str(s.get("key") or f.name[: -len(".summary.json")])] = v
    return out


class CmdNotifier:
    """--alert-cmd: run the command (shlex-split, no shell) with the alert row as JSON on stdin, in a daemon thread
    (30 s timeout); a failure is logged, never raised."""

    def __init__(self, cmd: str, log=print):
        self.argv = shlex.split(cmd)
        self.log = log

    def __call__(self, row: dict) -> None:
        def go():
            try:
                r = subprocess.run(self.argv, input=json.dumps(row), text=True, capture_output=True, timeout=30,
                                   check=False)
                if r.returncode != 0:
                    self.log(f"alert-cmd exited {r.returncode} for alert {row.get('rule')}")
            except Exception as e:
                self.log(f"alert-cmd failed for alert {row.get('rule')}: {type(e).__name__}: {e}")

        threading.Thread(target=go, daemon=True).start()


class AlertEngine:
    def __init__(self, run_dir, rules: list[dict], *, cooldown_s: float = DEFAULT_COOLDOWN_S, notifiers=(),
                 log=print, stop_on_nan: bool = False, baseline_eval: str | None = None, clock=time.time,
                 prior_evals: list[dict] | None = None):
        self.path = Path(run_dir) / "alerts.jsonl"
        self.run_dir = Path(run_dir)
        self.rules = rules
        self.cooldown_s = float(cooldown_s)
        self.notifiers = list(notifiers)
        self.log = log
        self.stop_on_nan = bool(stop_on_nan)
        self.clock = clock
        self.last_fire: dict[tuple, float] = {}
        self.streak: dict[tuple, int] = {}
        self.hist: dict[str, list[float]] = {}
        self.fired = 0
        self.base_games = game_progress(baseline_eval) if baseline_eval else None
        self.base_src = str(baseline_eval) if baseline_eval else None
        self.series: dict[str, dict] = {}        # eval series -> {best, streak, base_games, base_update}
        for r in prior_evals or ():
            self._eval_series(r, game_progress(self._dir(r)), fire=False)

    # ---- plumbing
    def _dir(self, row: dict):
        d = row.get("dir")
        return None if not d else (self.run_dir / d if not os.path.isabs(d) else Path(d))

    def fire(self, rule: dict, key: str, update, message: str, values: dict, force: bool = False) -> dict | None:
        k = (rule["name"], key)
        now = self.clock()
        if not force and k in self.last_fire and now - self.last_fire[k] < float(rule.get("cooldown_s",
                                                                                          self.cooldown_s)):
            return None
        self.last_fire[k] = now
        row = {"rule": rule["name"], "key": key, "update": update,
               "time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "message": message,
               "values": values}
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, default=str) + "\n")
        except Exception as e:
            self.log(f"alerts.jsonl write failed: {e}")
        self.fired += 1
        self.log(f"ALERT {rule['name']}" + (f" [{key}]" if key else "") + f" at update {update}: {message}")
        for n in self.notifiers:
            try:
                n(row)
            except Exception as e:
                self.log(f"alert notifier failed: {type(e).__name__}: {e}")
        return row

    def _streak(self, k: tuple, hit: bool) -> int:
        self.streak[k] = self.streak.get(k, 0) + 1 if hit else 0
        return self.streak[k]

    # ---- metrics rows
    def on_metrics(self, row: dict) -> list[dict]:
        out = []
        upd = row.get("update")
        stop = False
        for r in self.rules:
            t = r["type"]
            if t == "nonfinite":
                bad = {f: row[f] for f in r.get("fields", ()) if f in row and row[f] is not None
                       and not math.isfinite(_num(row[f]) if _num(row[f]) is not None else float("nan"))}
                if bad:
                    a = self.fire(r, "", upd, f"non-finite {', '.join(bad)}", bad, force=True)
                    out += [a] if a else []
                    stop = True
            elif t in ("above", "below"):
                f = r["field"]
                v = _num(row.get(f))
                if v is None:
                    continue
                if r.get("when_no_kick") and (_num(row.get("kick_coef")) or 0.0) > 0:
                    self._streak((r["name"], f), False)
                    continue
                hit = v > float(r["threshold"]) if t == "above" else v < float(r["threshold"])
                if self._streak((r["name"], f), hit) >= int(r.get("for", 1)):
                    a = self.fire(r, "", upd, f"{f} = {v:.4g} {'>' if t == 'above' else '<'} {r['threshold']} for "
                                  f"{self.streak[(r['name'], f)]} rows", {f: v})
                    out += [a] if a else []
            elif t in ("above_median", "below_median"):
                f = r["field"]
                v = _num(row.get(f))
                if v is None or not math.isfinite(v):
                    continue
                h = self.hist.setdefault(f, [])
                med = sorted(h)[len(h) // 2] if len(h) >= int(r.get("min_history", 20)) else None
                h.append(v)
                if med is None:
                    continue
                hit = (v > float(r["factor"]) * med) if t == "above_median" else (v < float(r["fraction"]) * med)
                if self._streak((r["name"], f), hit) >= int(r.get("for", 1)):
                    a = self.fire(r, "", upd, f"{f} = {v:.4g} vs session median {med:.4g} for "
                                  f"{self.streak[(r['name'], f)]} rows", {f: v, "median": med})
                    out += [a] if a else []
            elif t == "type_below":
                stat = r["stat"]
                suf = f".{stat}"
                for k, v in row.items():
                    if not (k.startswith("by_type.") and k.endswith(suf)):
                        continue
                    ty = k[len("by_type."):-len(suf)]
                    if (_num(row.get(f"by_type.{ty}.probe_n")) or 0) < int(r.get("min_n", 1)) or _num(v) is None:
                        continue
                    if self._streak((r["name"], ty), _num(v) < float(r["threshold"])) >= int(r.get("for", 1)):
                        a = self.fire(r, ty, upd, f"{k} = {_num(v):.4g} < {r['threshold']} for "
                                      f"{self.streak[(r['name'], ty)]} measurements", {k: _num(v)})
                        out += [a] if a else []
        if stop and self.stop_on_nan:
            raise FloatingPointError(f"--alert-stop-on-nan: non-finite metrics at update {upd}")
        return out

    def on_nonfinite_loss(self, update: int, stats: dict) -> None:
        """The trainer is about to stop at a non-finite PPO loss: report it (always, no rate limit)."""
        r = next((r for r in self.rules if r["type"] == "nonfinite"), {"name": "loss_not_finite"})
        self.fire(r, "", update, "non-finite PPO loss: the trainer stops here", stats, force=True)

    # ---- evaluation rows
    def _eval_series(self, row: dict, games: dict, fire: bool = True) -> list[dict]:
        pm = _num(row.get("progress_mean"))
        if pm is None or row.get("error"):
            return []
        key = f"{row.get('seedset')}|{row.get('mode') or 'select'}"
        s = self.series.setdefault(key, {"best": None, "streak": 0, "base": self.base_games, "base_update":
                                         self.base_src})
        if s["base"] is None and games:
            s["base"], s["base_update"] = games, row.get("update")
        out = []
        best = s["best"]
        for r in self.rules:
            if r["type"] != "eval_regression" or not fire:
                continue
            below = best is not None and pm < best - float(r.get("drop", 0.03))
            s["streak"] = s["streak"] + 1 if below else 0
            if s["streak"] < int(r.get("consecutive", 2)):
                continue
            pr = paired(games, s["base"]) if (games and s["base"]) else None
            if pr is None or pr["n"] < int(r.get("min_games", 8)):
                continue
            hi = pr["mean"] + t_quantile(1 - float(r.get("alpha", 0.05)) / 2, pr["n"] - 1) * pr["se"]
            if hi < 0:
                a = self.fire(r, key, row.get("update"),
                              f"{key}: progress {pm:.4f} < best {best:.4f} - {r.get('drop', 0.03)} for {s['streak']} "
                              f"evals; paired vs baseline ({s['base_update']}) {pr['mean']:+.4f} (n {pr['n']}, upper "
                              f"{hi:+.4f})", {"progress_mean": pm, "best": best, "paired": pr, "upper": hi})
                out += [a] if a else []
        if best is None or pm > best:
            s["best"] = pm
        return out

    def on_eval(self, row: dict, eval_dir=None) -> list[dict]:
        games = game_progress(eval_dir if eval_dir is not None else self._dir(row))
        return self._eval_series(row, games)
