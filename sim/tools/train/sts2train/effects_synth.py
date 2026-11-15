"""A synthetic "next descriptor version" of a descriptor table set, for testing `sts2train refresh-effects --extend`
without the real next tables (docs/model-effects-refresh-2026-11-15.md).

`make_plus_tables(src, out, ...)` copies the tables of `src` to `out` with the three kinds of change a new descriptor
version makes, each on a few chosen items:

- a corrected row: one value of an existing column changed (`corrected`);
- an enum member appended at the end of an existing enum (default "effect", member "synthetic_effect"), with the item
  mask column of that member ("eff:synthetic_effect", appended after the last column), used by one item (`enum_row`:
  its clause 0 reads the new member, its mask entry is set);
- an appended clause column read as a number ("syn_num", one column per clause, a new `clause_fields_v<N>` list),
  filled for a few items (`num_rows`);
- an appended item-level categorical column ("syn_kind", with a new enum of the same name), filled for a few items
  (`cat_rows`);
- optionally (`bits_row`) a member appended to the enum that the bits columns read ("trig_filter"), set as a bit of
  one item's clause-0 filter_mask.

The descriptor version is raised by one. Never written into the repository's tables (a test / check directory only).
Returns {"touched": {kind: [names]}, "changes": [sentences], "items": {role: [[kind, name]]}} (roles: corrected,
enum_member, bits_member, new_num_column, new_cat_column).
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

KINDS = ("cards", "relics", "potions", "powers")


def _load(src: Path):
    man = json.loads((src / "manifest.json").read_text())
    tabs = {k: json.loads((src / man["tables"][k]["json"]).read_text()) for k in KINDS}
    return man, tabs


def make_plus_tables(src, out, *, corrected=("cards", None, "c0.amount", 3), enum_row=("powers", None),
                     num_rows=(("cards", None, 2), ("relics", None, 5), ("potions", None, 7)),
                     cat_rows=(("powers", None, 1), ("cards", None, 2), ("relics", None, 1)),
                     bits_row=None, enum="effect", member="synthetic_effect", mask_prefix="eff", num_col="syn_num",
                     cat_col="syn_kind") -> dict:
    """See the module docstring. Each item is (kind, name or None, ...): None = the first item of that kind (from id 2
    on) that has at least one clause and is not used by another change."""
    src, out = Path(src), Path(out)
    man, tabs = _load(src)
    fields = list(man["fields"])
    K = int(man["max_clauses"])
    pos = {f: i for i, f in enumerate(fields)}
    used: dict = {k: set() for k in KINDS}
    touched: dict = {k: [] for k in KINDS}
    changes = []
    items: dict = {}

    def pick(kind, name, role):
        t = tabs[kind]
        if name is not None:
            i = t["vocab"].index(name)
        else:
            i = next(i for i in range(2, len(t["vocab"]))
                     if t["rows"][i][pos["n_clauses"]] > 0 and i not in used[kind])
        used[kind].add(i)
        touched[kind].append(t["vocab"][i])
        items.setdefault(role, []).append([kind, t["vocab"][i]])
        return i

    def add_column(name, fill=0):
        fields.append(name)
        pos[name] = len(fields) - 1
        for k in KINDS:
            for r in tabs[k]["rows"]:
                r.append(fill)

    # (a) a corrected value in an existing column
    kind, name, col, delta = corrected
    i = pick(kind, name, "corrected")
    tabs[kind]["rows"][i][pos[col]] += int(delta)
    changes.append(f"{kind} {tabs[kind]['vocab'][i]}: {col} {tabs[kind]['rows'][i][pos[col]] - delta} -> "
                   f"{tabs[kind]['rows'][i][pos[col]]}")
    # (b) an appended enum member, used by one item, with its mask column appended after the last column
    man["enums"][enum] = list(man["enums"][enum]) + [member]
    new_ix = len(man["enums"][enum]) - 1
    add_column(f"{mask_prefix}:{member}")
    kind, name = enum_row
    i = pick(kind, name, "enum_member")
    tabs[kind]["rows"][i][pos[f"c0.{enum}"]] = new_ix
    tabs[kind]["rows"][i][pos[f"{mask_prefix}:{member}"]] = 1
    changes.append(f"enum {enum} + member {member} (index {new_ix}); {kind} {tabs[kind]['vocab'][i]}: c0.{enum} -> "
                   f"{new_ix}, {mask_prefix}:{member} = 1")
    if bits_row is not None:
        man["enums"]["trig_filter"] = list(man["enums"]["trig_filter"]) + ["synthetic_filter"]
        b = len(man["enums"]["trig_filter"]) - 1
        kind, name = bits_row
        i = pick(kind, name, "bits_member")
        v = (tabs[kind]["rows"][i][pos["c0.filter_mask"]] | (1 << b)) & 0xFFFFFFFF
        # the tables are int32: bit 31 (the 32nd member) is the sign bit; a 33rd member does not fit at all
        if b > 31:
            raise ValueError("trig_filter would need more than 32 bits: the int32 tables cannot hold its masks")
        tabs[kind]["rows"][i][pos["c0.filter_mask"]] = v - (1 << 32) if v >= (1 << 31) else v
        changes.append(f"enum trig_filter + member synthetic_filter (bit {b}); {kind} {tabs[kind]['vocab'][i]}: "
                       f"c0.filter_mask |= 1 << {b}")
    # (c1) an appended clause column read as a number
    v = int(man["descriptor_version"]) + 1
    man[f"clause_fields_v{v}"] = [num_col]
    if "clause_columns" in man:
        man["clause_columns"][num_col] = ["num", None]
    for k in range(K):
        add_column(f"c{k}.{num_col}")
    for kind, name, val in num_rows:
        i = pick(kind, name, "new_num_column")
        tabs[kind]["rows"][i][pos[f"c0.{num_col}"]] = int(val)
        changes.append(f"{kind} {tabs[kind]['vocab'][i]}: c0.{num_col} = {val}")
    # (c2) an appended item-level categorical column (a new enum of the same name)
    man["enums"][cat_col] = ["none", "alpha", "beta"]
    add_column(cat_col)
    for kind, name, val in cat_rows:
        i = pick(kind, name, "new_cat_column")
        tabs[kind]["rows"][i][pos[cat_col]] = int(val)
        changes.append(f"{kind} {tabs[kind]['vocab'][i]}: {cat_col} = {man['enums'][cat_col][val]}")
    man["descriptor_version"] = v
    man["fields"] = fields
    out.mkdir(parents=True, exist_ok=True)
    for k in KINDS:
        t = dict(tabs[k], fields=fields, descriptor_version=v)
        man["tables"][k] = dict(man["tables"][k], cols=len(fields))
        man["tables"][k].pop("bin", None)
        (out / man["tables"][k]["json"]).write_text(json.dumps(t))
        shutil.copyfile(src / man["tables"][k]["text"], out / man["tables"][k]["text"])
    (out / "manifest.json").write_text(json.dumps(man))
    return {"touched": {k: v for k, v in touched.items() if v}, "changes": changes, "items": items}


ID_COLUMN_KINDS = {"card_id": "cards", "relic_id": "relics", "potion_id": "potions", "power_id": "powers"}


def shows_items(spec, x: dict, kind_ids: dict):
    """[B] bool tensor: the decision (a batch of model inputs `x`, torch) shows one of `kind_ids` ({kind: set of
    vocabulary ids}): a column named *card_id / *relic_id / *potion_id / *power_id of any integer buffer holding an id
    of that kind, an item_id / item_id_<k> (reward / shop / prompt option / event option value) equal to an id of ANY
    of the kinds (conservative), a
    reward-choice card, or a draw / discard / exhaust pile count of one of the card ids."""
    import torch

    ids = {k: torch.tensor(sorted(v) or [-1]) for k, v in kind_ids.items()}
    none = torch.tensor([-1])
    any_ids = torch.tensor(sorted(set().union(*kind_ids.values())) or [-1])
    B = x["global_i"].shape[0]
    hit = torch.zeros(B, dtype=torch.bool)
    for buf, cols in spec.cols.items():
        if buf not in x or not isinstance(cols, dict) or x[buf].dtype.is_floating_point:
            continue
        for c, j in cols.items():
            base = re.sub(r"_\d+$", "", c)            # event_option_values: item_id_0 / item_id_1
            kind = next((k for suf, k in ID_COLUMN_KINDS.items() if base.endswith(suf)), None)
            if base == "item_id":
                want = any_ids
            elif kind is not None:
                want = ids.get(kind, none)
            else:
                continue
            hit |= torch.isin(x[buf][..., j], want).reshape(B, -1).any(1)
    if "reward_choices" in x:            # the reward choices' card columns sit after reward_index, option, alt_id
        rc = spec.cols["reward_choices"]
        v = x["reward_choices"][..., rc["reward_index"] + 3 + spec.cols["hand"]["card_id"]]
        hit |= torch.isin(v, ids.get("cards", none)).reshape(B, -1).any(1)
    cards = sorted(kind_ids.get("cards", ()))
    if cards:
        for name in ("draw_counts", "discard_counts", "exhaust_counts"):
            if name in x:
                cnt = x[name].float().view(B, -1, 2).sum(-1)
                hit |= (cnt[:, torch.tensor(cards, dtype=torch.long)] > 0).any(1)
    return hit
