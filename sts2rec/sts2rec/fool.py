"""The Fool's visible combat state (recorder >= 0.4.2, manifest schema_minor 1).

docs/design.md "Fool state": in combat snapshots, ``player.arrows``,
``player.melody``, ``enemy.impaled`` and per-card ``tags`` appear only when the
game shows the Fool bar for the local player; otherwise they are absent. Events
``arrow_shot`` (with ``slot`` from 0.4.2), ``arrow_impaled``,
``arrow_dislodged``, ``arrow_retrieved``, ``arrow_destroyed`` and
``arrow_slot_gained`` describe each arrow. Everything here is optional: older
sessions and other characters simply have none of it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

ARROW_STATUSES = frozenset({"Retrieved", "Away", "Destroyed"})
MELODY_KEYS = ("wah", "cho", "ki")
ARROW_EVENTS = (
    "arrow_shot",
    "arrow_impaled",
    "arrow_dislodged",
    "arrow_retrieved",
    "arrow_destroyed",
    "arrow_slot_gained",
)


def _player(state: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if not isinstance(state, Mapping):
        return None
    player = state.get("player")
    return player if isinstance(player, Mapping) else None


def _enemies(state: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    battle = state.get("battle")
    if not isinstance(battle, Mapping):
        return []
    enemies = battle.get("enemies")
    if not isinstance(enemies, list):
        return []
    return [enemy for enemy in enemies if isinstance(enemy, Mapping)]


def has_fool_state(state: Mapping[str, Any] | None) -> bool:
    """True when the snapshot carries the Fool bar (arrows or melody block)."""
    player = _player(state)
    return player is not None and ("arrows" in player or "melody" in player)


def fool_view(state: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Compact view of the Fool state of one snapshot, or None when absent.

    ``{"arrows": player.arrows, "melody": player.melody,
       "impaled": [{"combat_id", "entity_id", **enemy.impaled}, ...]}``
    """
    if state is None or not has_fool_state(state):
        return None
    player = _player(state)
    assert player is not None
    impaled = []
    for enemy in _enemies(state):
        block = enemy.get("impaled")
        if isinstance(block, Mapping):
            impaled.append({
                "combat_id": enemy.get("combat_id"),
                "entity_id": enemy.get("entity_id"),
                **block,
            })
    return {
        "arrows": player.get("arrows"),
        "melody": player.get("melody"),
        "impaled": impaled,
    }


def check_fool_state(state: Mapping[str, Any] | None) -> list[str]:
    """Shape problems in a snapshot's Fool fields (empty when fine or absent)."""
    problems: list[str] = []
    player = _player(state)
    if player is None:
        return problems
    arrows = player.get("arrows")
    slots = -1
    if arrows is not None:
        if not isinstance(arrows, Mapping) or "error" in arrows:
            problems.append("player.arrows is not an arrow block")
        else:
            rows = arrows.get("list")
            if not isinstance(rows, list):
                problems.append("player.arrows.list missing")
            else:
                slots = len(rows)
                if arrows.get("slots") != slots:
                    problems.append("player.arrows.slots != len(list)")
                counts = Counter(row.get("status") for row in rows if isinstance(row, Mapping))
                for status, key in (("Retrieved", "retrieved"), ("Away", "away"), ("Destroyed", "destroyed")):
                    if arrows.get(key) != counts.get(status, 0):
                        problems.append(f"player.arrows.{key} does not match list")
                for index, row in enumerate(rows):
                    if not isinstance(row, Mapping) or row.get("index") != index:
                        problems.append(f"player.arrows.list[{index}] has a wrong index")
                    elif row.get("status") not in ARROW_STATUSES:
                        problems.append(f"player.arrows.list[{index}] has unknown status {row.get('status')!r}")
                    elif "in_combat_id" in row and row.get("status") != "Away":
                        problems.append(f"player.arrows.list[{index}] has in_combat_id but is not Away")
    melody = player.get("melody")
    if melody is not None:
        if not isinstance(melody, Mapping) or any(not isinstance(melody.get(k), bool) for k in MELODY_KEYS):
            problems.append("player.melody is not a melody block")
        elif melody.get("count") != sum(1 for k in MELODY_KEYS if melody.get(k)):
            problems.append("player.melody.count does not match the lit symbols")
    if state is not None:
        for enemy in _enemies(state):
            block = enemy.get("impaled")
            if block is None:
                continue
            name = enemy.get("entity_id") or enemy.get("combat_id")
            if not isinstance(block, Mapping) or not isinstance(block.get("slots"), list):
                problems.append(f"enemy {name}: impaled is not an impaled block")
                continue
            if block.get("arrows") != len(block["slots"]):
                problems.append(f"enemy {name}: impaled.arrows != len(slots)")
            if slots >= 0 and any(not isinstance(i, int) or not 0 <= i < slots for i in block["slots"]):
                problems.append(f"enemy {name}: impaled.slots out of range")
    return problems


def count_arrow_events(entries: Iterable[str]) -> dict[str, int]:
    """Per arrow event name, how many of ``entries`` it is (zeros omitted)."""
    counts = Counter(entry for entry in entries if entry in ARROW_EVENTS)
    return {name: counts[name] for name in ARROW_EVENTS if counts[name]}
