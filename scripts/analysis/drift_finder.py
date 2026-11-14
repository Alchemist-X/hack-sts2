#!/usr/bin/env python3
"""drift_finder.py — where does a simulator build first deviate from a reference build on recorded games?

  drift_finder.py --base-wt BASE_WORKTREE --new-wt NEW_WORKTREE --run-dir RUN_DIR --out OUT_DIR
                  [--seeds S1,S2,...] [--version 0.111.0] [--guard DN_LOCAL_SH] [--reuse]

Both worktrees must be built (``dotnet build`` + ``uv sync --project sim/tools/train``). The recorded action history
of every selected game of RUN_DIR (an evaluation run directory, normally played on the BASE build) is replayed step
by step on both builds by ``sim_step_trace.py`` (each with its own ``sim/tools/train/.venv/bin/python`` and simulator
library, ``STS2_GAME_VERSION=--version``), and the two traces are compared decision by decision:

  hash   the simulator state hash before the decision
  cands  the decoded legal candidate list
  obs    every integer observation buffer (vocabulary ids are append-only, so ids compare directly)

For each seed the FIRST step where anything differs is reported with: which of the three differ, the observation
fields that differ (decoded to names on both sides), the last actions taken before it, and the content in play there
(hand, deck, draw/discard piles, relics, potions, player and enemy powers, monsters, event). ``involved`` lists the
model ids that the difference touches (ids in the differing rows plus the cards / potions of the actions in the same
turn), which is what ``causes.md`` ranks.

Writes OUT_DIR/drift.json (all seeds) and OUT_DIR/report.md; traces stay in OUT_DIR/{base,new}/. ``--reuse`` skips the
replay when the traces exist. Standard library only (the tracer runs inside each worktree's virtualenv).
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ID_VOCAB = {"card_id": "cards", "relic_id": "relics", "potion_id": "potions", "power_id": "powers",
            "monster_id": "monsters", "enchant_id": "enchantments", "affliction_id": "afflictions",
            "orb_id": "orbs", "event_id": "events", "ancient_id": "events", "act_id": "acts",
            "boss_id": "encounters", "second_boss_id": "encounters", "treasure_relic_id": "relics"}
# buffers whose rows name the content in play (for the "content" block and for "involved")
CONTENT = ("hand", "deck", "relics", "potions", "powers_player", "enemies", "enemy_powers", "orbs", "allies",
           "ally_powers")


def run_trace(wt: Path, run_dir: str, out: Path, seeds: list[str], version: str | None, guard: str | None,
              canonical_at: str = "") -> None:
    py = wt / "sim/tools/train/.venv/bin/python"
    cmd = [str(py), str(HERE / "sim_step_trace.py"), run_dir, str(out), "--seeds", ",".join(seeds)]
    if canonical_at:
        cmd += ["--canonical-at", canonical_at]
    if guard:
        cmd = [guard, "--rss", "4000", "--"] + cmd
    env = dict(os.environ)
    if version:
        env["STS2_GAME_VERSION"] = version
    r = subprocess.run(cmd, cwd=wt, env=env)
    if r.returncode != 0:
        raise SystemExit(f"tracer failed in {wt} (exit {r.returncode})")


def read_trace(p: Path) -> list[dict]:
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return [json.loads(l) for l in f]


class Dec:
    def __init__(self, voc: dict):
        self.v = voc
        self.fields = voc["fields"]

    def name(self, kind: str, i: int) -> str:
        lst = self.v.get(kind) or []
        return lst[i] if 0 <= i < len(lst) else f"<{kind}:{i}>"

    def row(self, buf: str, r):
        """[k, f...] -> {"#": k, field: value-or-name}."""
        f = self.fields.get(buf)
        if not f or not isinstance(r, list):
            return r
        d = {"#": r[0]}
        for name, val in zip(f, r[1:]):
            if name in ID_VOCAB and val > 0:
                d[name] = self.name(ID_VOCAB[name], val)
            elif name.startswith("var_id_") and val > 0:
                cv = self.v.get("card_vars") or []
                d[name] = cv[val] if val < len(cv) else val
            elif buf == "rest" and name == "option_id":
                d[name] = self.name_enum("RestOption", val)
            else:
                d[name] = val
        return d

    def name_enum(self, e: str, i: int) -> str:
        lst = self.v["enums"].get(e) or []
        return lst[i] if 0 <= i < len(lst) else str(i)

    def count_key(self, k: str) -> str:
        i = int(k)
        return self.name("cards", i // 2) + ("+" if i % 2 else "")

    def ids_in(self, d) -> list[str]:
        if not isinstance(d, dict):
            return []
        return [v for k, v in d.items() if (k in ID_VOCAB) and isinstance(v, str)]


def obs_diff(a: dict, b: dict, da: Dec, db: Dec) -> list[dict]:
    out = []
    for buf in sorted(set(a) | set(b)):
        x, y = a.get(buf), b.get(buf)
        if x == y:
            continue
        if buf.endswith("_counts"):
            keys = sorted(set(x or {}) | set(y or {}), key=int)
            ch = {da.count_key(k): [(x or {}).get(k, 0), (y or {}).get(k, 0)] for k in keys
                  if (x or {}).get(k, 0) != (y or {}).get(k, 0)}
            out.append({"buffer": buf, "counts": ch})
        elif isinstance(x, dict) or isinstance(y, dict):
            ch = {k: [(x or {}).get(k), (y or {}).get(k)] for k in sorted(set(x or {}) | set(y or {}))
                  if (x or {}).get(k) != (y or {}).get(k)}
            out.append({"buffer": buf, "fields": ch})
        elif isinstance(x, list) and x and isinstance(x[0], list) or isinstance(y, list) and y and isinstance(y[0], list):
            rx = {r[0]: r for r in x or []}
            ry = {r[0]: r for r in y or []}
            rows = []
            for k in sorted(set(rx) | set(ry)):
                if rx.get(k) != ry.get(k):
                    bx = da.row(buf, rx[k]) if k in rx else None
                    by = db.row(buf, ry[k]) if k in ry else None
                    if bx and by:
                        ch = {f: [bx.get(f), by.get(f)] for f in bx if f != "#" and bx.get(f) != by.get(f)}
                        ctx = {f: v for f, v in bx.items() if f in ID_VOCAB}
                        rows.append({"row": k, **ctx, "changed": ch})
                    else:
                        rows.append({"row": k, "base": bx, "new": by})
            out.append({"buffer": buf, "rows": rows})
        else:
            out.append({"buffer": buf, "base": x, "new": y})
    return out


def content(o: dict, d: Dec) -> dict:
    c = {}
    for buf in CONTENT:
        rows = o.get(buf)
        if not rows:
            continue
        items = []
        for r in rows:
            dr = d.row(buf, r)
            ids = d.ids_in(dr)
            if not ids:
                continue
            extra = ""
            if buf == "hand":
                extra = f"+{dr.get('upgrade')}" if dr.get("upgrade") else ""
                extra += f"({dr.get('cost_current')})"
            elif buf in ("relics",) and dr.get("counter"):
                extra = f"[{dr.get('counter')}]"
            elif buf in ("powers_player", "enemy_powers", "ally_powers"):
                extra = f"x{dr.get('amount')}"
            elif buf == "enemies":
                extra = f" hp{dr.get('hp')}/{dr.get('max_hp')}"
            elif buf == "deck" and dr.get("upgrade"):
                extra = "+"
            items.append("/".join(ids) + extra)
        c[buf] = items
    gi = o.get("global_i") or {}
    if gi.get("event_id"):
        c["event"] = d.name("events", gi["event_id"])
    for k in ("draw_counts", "discard_counts", "exhaust_counts"):
        if o.get(k):
            c[k] = {d.count_key(i): n for i, n in o[k].items()}
    return c


def involved(diff: list[dict], prev: list[dict], cont: dict) -> list[str]:
    s: list[str] = []
    for d in diff:
        for r in d.get("rows") or []:
            for k, v in r.items():
                if k in ID_VOCAB and isinstance(v, str):
                    s.append(v)
            for side in ("base", "new"):
                if isinstance(r.get(side), dict):
                    s += [v for k, v in r[side].items() if k in ID_VOCAB and isinstance(v, str)]
            for f, (x, y) in (r.get("changed") or {}).items():
                for v in (x, y):
                    if f in ID_VOCAB and isinstance(v, str):
                        s.append(v)
        for k in (d.get("counts") or {}):
            s.append(k.rstrip("+"))
        if d.get("buffer") == "global_i":
            for f, (x, y) in (d.get("fields") or {}).items():
                if f == "event_id":
                    s.append(f"event_id {x}->{y}")
    for p in prev:
        for tok in (p.get("label") or "").split():
            if tok.isupper() and "_" in tok or tok.isupper() and len(tok) > 3:
                if tok not in ("PlayCard", "EndTurn") and not tok.startswith(("A=", "B=")):
                    s.append(tok)
    return list(dict.fromkeys(s))


# row k of these buffers belongs to enemy / hand slot k // div of the "owner" buffer
OWNER = {"enemy_intents": ("enemies", 3), "enemy_powers": ("enemies", 12), "hand_f": ("hand", 1),
         "hand_dmg": ("hand", 1), "hand_x": ("hand", 1), "ally_powers": ("allies", 8)}
# global fields whose change is about the enemies (all of them are named)
ENEMY_GLOBALS = {"incoming_damage", "incoming_hits"}


def primary(diff: list[dict], o: dict, d: Dec) -> list[str]:
    """Model ids the differing rows belong to (the strongest evidence for the responsible model)."""
    s: list[str] = []

    def owner_ids(buf: str, k: int) -> list[str]:
        if buf not in OWNER:
            return []
        ob, div = OWNER[buf]
        for r in o.get(ob) or []:
            if r[0] == k // div:
                return d.ids_in(d.row(ob, r))
        return []

    for x in diff:
        buf = x["buffer"]
        for r in x.get("rows") or []:
            s += owner_ids(buf, r["row"])
            s += [v for k, v in r.items() if k in ID_VOCAB and isinstance(v, str)]
            for side in ("base", "new"):
                if isinstance(r.get(side), dict):
                    s += [v for k, v in r[side].items() if k in ID_VOCAB and isinstance(v, str)]
            for f, (a, b) in (r.get("changed") or {}).items():
                s += [v for v in (a, b) if f in ID_VOCAB and isinstance(v, str)]
        s += [k.rstrip("+") for k in (x.get("counts") or {})]
        f = x.get("fields") or {}
        if buf == "global_i" and set(f) & ENEMY_GLOBALS:
            for r in o.get("enemies") or []:
                s += d.ids_in(d.row("enemies", r))
        if buf == "global_i" and "event_id" in f:
            s.append(f"event:{d.name('events', f['event_id'][0] or 0)}->{d.name('events', f['event_id'][1] or 0)}")
        if buf == "event_options" or buf == "event_option_values":
            ev = (o.get("global_i") or {}).get("event_id")
            if ev:
                s.append(d.name("events", ev))
    return list(dict.fromkeys(s))


def compare_seed(seed: str, ta: list[dict], tb: list[dict], da: Dec, db: Dec) -> dict:
    res = {"seed": seed, "steps": sum(1 for r in ta if not r.get("end"))}
    first = None
    for i, (x, y) in enumerate(zip(ta, tb)):
        kinds = []
        if x.get("hash") != y.get("hash"):
            kinds.append("hash")
        if x.get("end") or y.get("end"):
            if bool(x.get("end")) != bool(y.get("end")):
                kinds.append("end")
            if kinds:
                first = (i, kinds, x, y)
                break
            continue
        if x.get("cands") != y.get("cands"):
            kinds.append("cands")
        if x.get("obs") != y.get("obs"):
            kinds.append("obs")
        if kinds:
            first = (i, kinds, x, y)
            break
    if first is None:
        if len(ta) != len(tb):
            res["first"] = None
            res["kinds"] = ["length"]
        else:
            res["kinds"] = []
        return res
    i, kinds, x, y = first
    res["first"] = x.get("t", i)
    res["kinds"] = kinds
    res["phase"] = x.get("phase")
    res["act"], res["floor"] = x.get("act"), x.get("floor")
    # actions since the previous turn boundary (EndTurn) or the last 6
    prev = []
    for r in reversed(ta[max(0, i - 12):i]):
        lab = r["cands"][r["action"]] if 0 <= r["action"] < len(r.get("cands") or []) else f"#{r['action']}"
        prev.append({"t": r["t"], "phase": r.get("phase"), "label": lab, "hash": r["hash"]})
        if lab.startswith("EndTurn") and len(prev) > 1:
            break
    res["prev_actions"] = list(reversed(prev))
    if x.get("end") or y.get("end"):
        res["end"] = {"base": x, "new": y}
        res["diff"] = []
    else:
        res["diff"] = obs_diff(x["obs"], y["obs"], da, db)
        if "cands" in kinds:
            res["cands"] = {"base": x["cands"], "new": y["cands"]}
    prev_obs = next((r for r in reversed(ta[:i]) if not r.get("end")), None)
    src = x if not x.get("end") else prev_obs
    res["content"] = content(src["obs"], da) if src else {}
    # hash-first differences: show what the PREVIOUS observation already had in play (the action that diverged)
    res["primary"] = primary(res["diff"], src["obs"] if src else {}, da) if res["diff"] else []
    res["involved"] = involved(res["diff"], res["prev_actions"][-3:], res["content"])
    # the first later step where obs or cands differ (when the first difference is only the hash)
    if kinds == ["hash"]:
        for x2, y2 in zip(ta[i + 1:], tb[i + 1:]):
            if x2.get("end") or y2.get("end"):
                break
            if x2.get("cands") != y2.get("cands") or x2.get("obs") != y2.get("obs"):
                res["first_visible"] = x2["t"]
                res["visible_diff"] = obs_diff(x2["obs"], y2["obs"], da, db)
                res["visible_primary"] = primary(res["visible_diff"], x2["obs"], da)
                if x2.get("cands") != y2.get("cands"):
                    res["visible_cands"] = {"base": x2["cands"], "new": y2["cands"]}
                break
    return res


IDCH = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.+-abcdefghijklmnopqrstuvwxyz")


def strings_of(b: bytes) -> list[tuple[int, str]]:
    """(offset, text) of the length-prefixed (int32 LE) identifier-like strings in canonical bytes."""
    out, i, n = [], 0, len(b)
    while i + 4 <= n:
        L = int.from_bytes(b[i:i + 4], "little")
        if 3 <= L <= 80 and i + 4 + L <= n:
            seg = b[i + 4:i + 4 + L]
            if all(c in IDCH for c in seg) and any(65 <= c <= 90 for c in seg):
                out.append((i, seg.decode()))
                i += 4 + L
                continue
        i += 1
    return out


def canon_diff(a: bytes, b: bytes) -> dict:
    """First differing byte of two canonical dumps, the identifiers written just before it, and the identifier
    multiset difference (ids present on one side only)."""
    n = min(len(a), len(b))
    off = next((i for i in range(n) if a[i] != b[i]), n)
    sa, sb = strings_of(a), strings_of(b)
    before = [t for o, t in sa if o < off][-8:]
    after_a = [t for o, t in sa if o >= off][:4]
    after_b = [t for o, t in sb if o >= off][:4]
    from collections import Counter
    ca, cb = Counter(t for _, t in sa), Counter(t for _, t in sb)
    only_a = sorted((ca - cb).elements())
    only_b = sorted((cb - ca).elements())
    return {"len": [len(a), len(b)], "offset": off, "context_before": before, "base_after": after_a,
            "new_after": after_b, "bytes_base": a[off:off + 24].hex(), "bytes_new": b[off:off + 24].hex(),
            "ids_only_base": only_a[:30], "ids_only_new": only_b[:30]}


def fmt(r: dict) -> str:
    L = [f"## {r['seed']}"]
    if not r.get("kinds"):
        L.append("no difference: the traces are identical (hash, candidates and observation at every step)\n")
        return "\n".join(L)
    L.append(f"first difference at step {r.get('first')} (act {r.get('act')}, floor {r.get('floor')}, phase "
             f"{r.get('phase')}): {', '.join(r['kinds'])}")
    L.append(f"primary (owners of the differing rows): {', '.join(r.get('primary') or []) or '-'}")
    if r.get("visible_primary"):
        L.append(f"primary at the first visible difference: {', '.join(r['visible_primary'])}")
    L.append(f"involved (also the cards / potions of the last actions): {', '.join(r.get('involved') or []) or '-'}")
    L.append("actions before it: " + " | ".join(f"#{p['t']} {p['label']}" for p in r.get("prev_actions") or []))
    for d in r.get("diff") or []:
        L.append(f"- {d['buffer']}: " + json.dumps({k: v for k, v in d.items() if k != 'buffer'})[:1500])
    if r.get("cands"):
        L.append(f"- cands base: {r['cands']['base']}")
        L.append(f"- cands new:  {r['cands']['new']}")
    if r.get("end"):
        L.append(f"- end base: {json.dumps(r['end']['base'])[:400]}")
        L.append(f"- end new:  {json.dumps(r['end']['new'])[:400]}")
    if r.get("canon"):
        c = r["canon"]
        L.append(f"- canonical bytes (len {c['len'][0]} vs {c['len'][1]}): first difference at byte {c['offset']}, "
                 f"after {c['context_before']}; base then {c['base_after']} [{c['bytes_base']}], new then "
                 f"{c['new_after']} [{c['bytes_new']}]; ids only in base {c['ids_only_base']}, only in new "
                 f"{c['ids_only_new']}")
    if r.get("first_visible") is not None:
        L.append(f"first visible (obs/cands) difference at step {r['first_visible']}:")
        for d in r.get("visible_diff") or []:
            L.append(f"  - {d['buffer']}: " + json.dumps({k: v for k, v in d.items() if k != 'buffer'})[:1500])
        if r.get("visible_cands"):
            L.append(f"  - cands base: {r['visible_cands']['base']}")
            L.append(f"  - cands new:  {r['visible_cands']['new']}")
    c = r.get("content") or {}
    for k, v in c.items():
        L.append(f"  {k}: {v}")
    L.append("")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base-wt", required=True)
    ap.add_argument("--new-wt", required=True)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", default="")
    ap.add_argument("--version", default="0.111.0", help="STS2_GAME_VERSION for both builds ('' = unset)")
    ap.add_argument("--guard", default=None, help="memory guard wrapper (dn_local.sh)")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--no-canonical", action="store_true",
                    help="skip the canonical-bytes pass (builds without sim/Sts2Sim.Vec/DebugCanonical.cs)")
    a = ap.parse_args()
    out = Path(a.out)
    seeds = [s for s in a.seeds.split(",") if s]
    if not seeds:
        cfg = json.loads((Path(a.run_dir) / "config.json").read_text())
        seeds = [g["seed"] for g in cfg["seedset"]["games"]]
    for side, wt in (("base", a.base_wt), ("new", a.new_wt)):
        d = out / side
        if a.reuse and all((d / f"{s}.trace.jsonl.gz").exists() for s in seeds):
            continue
        run_trace(Path(wt), a.run_dir, d, seeds, a.version or None, a.guard)
    da = Dec(json.loads((out / "base" / "vocab.json").read_text()))
    db = Dec(json.loads((out / "new" / "vocab.json").read_text()))
    # schema level: the static card table is a model input at every decision
    cs_diff = []
    fa, fb = da.v.get("card_static_fields") or [], db.v.get("card_static_fields") or []
    if fa and fa == fb:
        for i, (x, y) in enumerate(zip(da.v["card_static"], db.v["card_static"])):
            if x != y:
                cs_diff.append({"card": da.name("cards", i),
                                "changed": {f: [p, q] for f, p, q in zip(fa, x, y) if p != q}})
    results = []
    for s in seeds:
        ta = read_trace(out / "base" / f"{s}.trace.jsonl.gz")
        tb = read_trace(out / "new" / f"{s}.trace.jsonl.gz")
        results.append(compare_seed(s, ta, tb, da, db))
    # second pass: canonical bytes at the first step whose state hash differs (what the hash saw)
    want = [f"{r['seed']}:{r['first']}" for r in results if "hash" in (r.get("kinds") or []) and r.get("first") is not None]
    if want and not a.no_canonical:
        for side, wt in (("base", a.base_wt), ("new", a.new_wt)):
            d = out / side / "canon"
            if a.reuse and all((d / f"{w.replace(':', '.')}.canon").exists() for w in want):
                continue
            run_trace(Path(wt), a.run_dir, d, [w.split(":")[0] for w in want], a.version or None, a.guard,
                      canonical_at=",".join(want))
        for r in results:
            w = f"{r['seed']}.{r.get('first')}.canon"
            pa, pb = out / "base" / "canon" / w, out / "new" / "canon" / w
            if pa.exists() and pb.exists():
                r["canon"] = canon_diff(pa.read_bytes(), pb.read_bytes())
                for t in r["canon"]["ids_only_base"] + r["canon"]["ids_only_new"] + r["canon"]["context_before"][-2:]:
                    r.setdefault("canon_ids", [])
                    if t not in r["canon_ids"]:
                        r["canon_ids"].append(t)
    (out / "drift.json").write_text(json.dumps(results, indent=1))
    (out / "card_static_diff.json").write_text(json.dumps(cs_diff, indent=1))
    with open(out / "report.md", "w", encoding="utf-8") as f:
        f.write(f"# drift report\n\nbase {a.base_wt}\nnew  {a.new_wt}\nrun  {a.run_dir}\nSTS2_GAME_VERSION={a.version}\n\n")
        f.write(f"## schema: card_static rows that differ ({len(cs_diff)})\n\n")
        for d in cs_diff:
            f.write(f"- {d['card']}: {json.dumps(d['changed'])}\n")
        f.write("\n")
        for r in results:
            f.write(fmt(r) + "\n")
    same = sum(1 for r in results if not r.get("kinds"))
    print(f"card_static rows that differ: {len(cs_diff)} " + ", ".join(d["card"] for d in cs_diff))
    print(f"{len(results)} seeds: {same} identical traces, {len(results) - same} drift -> {out}/report.md")
    for r in results:
        if r.get("kinds"):
            p = r.get("primary") or []
            c = r.get("canon") or {}
            print(f"  {r['seed']} step {r.get('first')} {'+'.join(r['kinds'])}: primary {', '.join(p)[:100]} | "
                  f"canon after {c.get('context_before', [])[-3:]} only-base {c.get('ids_only_base', [])[:4]} "
                  f"only-new {c.get('ids_only_new', [])[:4]} | visible {', '.join(r.get('visible_primary') or [])[:60]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
