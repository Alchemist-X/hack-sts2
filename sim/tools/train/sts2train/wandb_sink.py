"""Optional Weights & Biases sink (monitoring group I; ``--wandb``, off by default).

What it uploads: every metrics.jsonl row (panels grouped by the field prefix: ``by_type.card_reward.entropy`` ->
section ``by_type``, plain fields -> ``train``), every evals.jsonl row (section ``eval``), the run config and the
monitoring config, each alert (``wandb.alert``) and, per evaluation, a table with one row per game (seed, progress,
result, act, floor, killer, deck size, relics, HP on boss entry). Nothing else: no checkpoint, no trajectory, no
source file (``save_code=False``; no ``wandb.save`` / artifact calls).

The API key: only W&B itself reads it, from the environment variable WANDB_API_KEY or its own login state. This
module never reads, writes or logs it. ``wandb`` is an optional import: without the package, or when ``wandb.init``
fails (no key, no network), the trainer logs one line and carries on with the local files only.

Resume: the W&B run id is kept in ``<run>/wandb_run_id`` (an id is not a secret), so a resumed session continues
the same W&B run (``resume="allow"``). Every row is logged with the trainer's ``update`` as its x axis
(``define_metric``), so a resume that re-does updates does not trip W&B's monotonic step counter."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

ID_FILE = "wandb_run_id"
TABLE_COLUMNS = ("seed", "key", "character", "progress", "result", "act", "floor", "killer", "deck_size", "relics",
                 "boss_entry_hp", "boss_entry_hp_frac")


def wandb_key(field: str) -> str:
    """metrics field -> W&B key: the first dot becomes the section separator; plain fields go under train/."""
    if field == "update":
        return "update"
    if "." in field:
        sec, rest = field.split(".", 1)
        return f"{sec}/{rest}"
    return f"train/{field}"


def _scalar(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v if (not isinstance(v, float) or math.isfinite(v)) else None
    return None


def flat_scalars(row: dict, prefix: str = "") -> dict:
    """Numeric fields of a row (nested dicts flattened with '.'); strings / lists dropped."""
    out = {}
    for k, v in row.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flat_scalars(v, name + "."))
        else:
            s = _scalar(v)
            if s is not None:
                out[name] = s
    return out


def game_rows(eval_dir) -> list[list]:
    """One table row per game of a protocol eval directory (TABLE_COLUMNS)."""
    rows = []
    p = Path(eval_dir) / "games" if eval_dir else None
    if p is None or not p.is_dir():
        return rows
    for f in sorted(p.glob("*.summary.json")):
        try:
            s = json.loads(f.read_text())
        except Exception:
            continue
        deck = s.get("deck")
        relics = s.get("relics")
        be = s.get("boss_entry") or []
        last = be[-1] if be and isinstance(be[-1], dict) else {}
        hp, mx = last.get("hp"), last.get("max_hp")
        rows.append([str(s.get("seed")), s.get("key"), s.get("character"), s.get("progress"), s.get("result"),
                     s.get("act"), s.get("floor"), None if s.get("killer") is None else str(s.get("killer")),
                     len(deck) if isinstance(deck, list) else deck,
                     ",".join(map(str, relics)) if isinstance(relics, list) else relics,
                     hp, (hp / mx) if (isinstance(hp, (int, float)) and mx) else None])
    return rows


class WandbSink:
    """`create` returns None (after one log line) when the package or the login is missing; otherwise a live sink.
    Every method swallows its own errors after logging once: W&B trouble never stops training."""

    def __init__(self, wandb, run, log):
        self.wandb, self.run, self.log = wandb, run, log
        self.failed = False

    @classmethod
    def create(cls, run_dir, *, project: str, name: str | None = None, entity: str | None = None,
               group: str | None = None, tags=(), mode: str | None = None, config: dict | None = None, log=print,
               module=None):
        try:
            wandb = module
            if wandb is None:
                import wandb        # optional dependency
        except Exception:
            log("wandb: the package is not installed; local logging only (pip install wandb to use --wandb)")
            return None
        run_dir = Path(run_dir)
        idf = run_dir / ID_FILE
        run_id = idf.read_text().strip() if idf.is_file() else None
        if run_id is None:
            try:
                run_id = wandb.util.generate_id()
            except Exception:
                import secrets
                run_id = secrets.token_hex(4)
        kw = dict(project=project, name=name or run_dir.name, id=run_id, resume="allow", dir=str(run_dir),
                  config=config or {}, save_code=False, reinit=True)
        if entity:
            kw["entity"] = entity
        if group:
            kw["group"] = group
        if tags:
            kw["tags"] = list(tags)
        if mode:
            kw["mode"] = mode
        try:
            run = wandb.init(**kw)
        except Exception as e:
            log(f"wandb: init failed ({type(e).__name__}: {str(e)[:200]}); local logging only. Set WANDB_API_KEY "
                "in the environment (Colab: a secret) or run `wandb login` first")
            return None
        if run is None:
            log("wandb: init returned no run; local logging only")
            return None
        try:
            idf.write_text(str(getattr(run, "id", run_id)) + "\n")
        except Exception:
            pass
        try:
            wandb.define_metric("update")
            wandb.define_metric("*", step_metric="update")
        except Exception:
            pass
        log(f"wandb: logging to project {project}, run {getattr(run, 'name', name)} (id {getattr(run, 'id', run_id)}"
            f"{', mode ' + mode if mode else ''}); metrics / evals / alerts / per-game eval tables only")
        return cls(wandb, run, log)

    def _guard(self, what, fn):
        try:
            fn()
        except Exception as e:
            if not self.failed:
                self.log(f"wandb: {what} failed ({type(e).__name__}: {str(e)[:200]}); further W&B errors are "
                         "not logged")
            self.failed = True

    def log_metrics(self, row: dict) -> None:
        data = {}
        for k, v in row.items():        # a nested dict stays in its top-level field's section
            if isinstance(v, dict):
                data.update({f"{wandb_key(k)}.{kk}": vv for kk, vv in flat_scalars(v).items()})
            elif _scalar(v) is not None:
                data[wandb_key(k)] = _scalar(v)
        data["update"] = row.get("update")
        self._guard("log", lambda: self.wandb.log(data))

    def log_eval(self, row: dict, eval_dir=None) -> None:
        mode = row.get("mode") or "select"
        ss = str(row.get("seedset") or "eval").replace("/", "_")
        data = {f"eval/{ss}/{mode}/{k}": v for k, v in flat_scalars(row).items() if k != "update"}
        data["update"] = row.get("update")
        games = game_rows(eval_dir)
        if games:
            def tab():
                data[f"eval_games/{ss}/{mode}"] = self.wandb.Table(columns=list(TABLE_COLUMNS), data=games)
            self._guard("eval table", tab)
        self._guard("eval log", lambda: self.wandb.log(data))

    def alert(self, row: dict) -> None:
        def go():
            lvl = getattr(getattr(self.wandb, "AlertLevel", None), "WARN", None)
            kw = {"title": f"{row.get('rule')}" + (f" [{row.get('key')}]" if row.get("key") else ""),
                  "text": f"update {row.get('update')}: {row.get('message')}"}
            if lvl is not None:
                kw["level"] = lvl
            self.wandb.alert(**kw)
        self._guard("alert", go)

    def summary(self, d: dict) -> None:
        def go():
            for k, v in flat_scalars(d).items():
                self.run.summary[k] = v
        self._guard("summary", go)

    def finish(self) -> None:
        self._guard("finish", lambda: self.run.finish())
