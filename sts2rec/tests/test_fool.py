"""Recorder 0.4.2 Fool state (docs/design.md "Fool state"): sts2rec accepts and passes it through.

The fixture is synthetic and tiny (two Fool combat snapshots around one Shoot card play); it is
shaped like the recorder's output, never copied from a real recording.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from sts2rec.canonical import build_canonical
from sts2rec.fool import check_fool_state, count_arrow_events, fool_view, has_fool_state
from sts2rec.report import build_report
from sts2rec.session import load_manifest, parse_manifest
from sts2rec.validate import validate_session

from .conftest import START_TIME, make_action, make_event, make_manifest, make_state, write_session

FOOL_SEED = "FOOLTEST01"


def _card(card_id: str, index: int, tags: list[str]) -> dict[str, Any]:
    return {"id": card_id, "instance_id": index + 1, "name": card_id, "type": "Attack", "cost": "1",
            "index": index, "target_type": "AnyEnemy", "can_play": True, "unplayable_reason": None,
            "tags": tags}


def _fool_state(*, away: bool, wah: bool) -> dict[str, Any]:
    rows = [{"index": 0, "status": "Away", "in_combat_id": 1} if away else {"index": 0, "status": "Retrieved"}]
    enemy: dict[str, Any] = {"entity_id": "CORPSE_SLUG_0", "combat_id": 1, "hp": 20, "max_hp": 25, "block": 0,
                             "status": []}
    if away:
        enemy["impaled"] = {"arrows": 1, "slots": [0], "hit_counter": 3}
        enemy["status"] = [{"id": "IMPALED_POWER", "amount": 3, "type": "None"}]
    return {
        "state_type": "monster",
        "player": {
            "character": "The Fool",
            "energy": 2,
            "hand": [_card("STRIKE_FOOL", 0, ["Strike"]), _card("FOOLISH_SHOT", 1, ["Shoot"])],
            "draw_pile": [{"name": "Defend", "cost": "1", "tags": ["Defend"]}],
            "discard_pile": [],
            "exhaust_pile": [],
            "arrows": {"slots": 1, "retrieved": 0 if away else 1, "away": 1 if away else 0, "destroyed": 0,
                       "list": rows},
            "melody": {"wah": wah, "cho": False, "ki": False, "count": 1 if wah else 0},
        },
        "battle": {"round": 1, "turn": "player", "enemies": [enemy]},
    }


def fool_records() -> dict[str, list[dict[str, Any]]]:
    t = START_TIME
    return {
        "states": [
            make_state(1, t + 1.0, "f1", **_fool_state(away=False, wah=False)),
            make_state(9, t + 9.0, "f2", **_fool_state(away=True, wah=True)),
        ],
        "actions": [
            make_action(2, t + 2.0, 1, card="FOOLISH_SHOT"),
            make_action(10, t + 10.0, 9, kind="end_turn"),
        ],
        "events": [
            make_event(3, t + 3.0, "arrow_shot", entry_type="ArrowShotEntry", description="FOOL shot arrow", slot=0),
            make_event(4, t + 4.0, "arrow_impaled", slot=0, target_combat_id=1, arrows_in_target=1,
                       hit_counter=3, card_source=None),
            make_event(5, t + 5.0, "damage_received", amount=6),
            make_event(11, t + 11.0, "arrow_dislodged", slot=0, target_combat_id=1, arrows_in_target=0,
                       hit_counter=3, card_source=None),
            make_event(12, t + 12.0, "arrow_retrieved", slot=0, **{"from": "Away", "to": "Retrieved"}),
        ],
    }


def write_fool_session(root: Path, records: dict[str, list[dict[str, Any]]] | None = None) -> Path:
    records = records if records is not None else fool_records()
    manifest = make_manifest(
        schema_minor=1,
        recorder_version="0.4.2",
        run={"seed": FOOL_SEED, "character": "FOOL", "ascension": 1, "game_mode": "standard",
             "start_time": START_TIME},
        counts={stream: len(lines) for stream, lines in records.items()},
    )
    return write_session(root / "sessions" / f"1773034386-{FOOL_SEED}", manifest, records)


def test_manifest_schema_minor_defaults_to_zero_and_reads_one(tmp_path: Path) -> None:
    assert parse_manifest(make_manifest()).schema_minor == 0
    assert load_manifest(write_fool_session(tmp_path)).schema_minor == 1


def test_validate_accepts_fool_session_without_warnings(tmp_path: Path) -> None:
    report = validate_session(write_fool_session(tmp_path))
    assert report.ok, report.errors
    assert not [w for w in report.warnings if w.startswith("fool state")], report.warnings


def test_validate_warns_but_never_errors_on_a_bad_fool_block(tmp_path: Path) -> None:
    records = fool_records()
    bad = records["states"][1]["state"]
    bad["player"]["arrows"]["away"] = 0
    bad["player"]["melody"]["count"] = 3
    bad["battle"]["enemies"][0]["impaled"]["slots"] = [4]
    report = validate_session(write_fool_session(tmp_path, records))
    assert report.ok, report.errors
    fool_warnings = [w for w in report.warnings if w.startswith("fool state: state seq=9")]
    assert any("player.arrows.away" in w for w in fool_warnings)
    assert any("player.melody.count" in w for w in fool_warnings)
    assert any("impaled.slots out of range" in w for w in fool_warnings)


def test_canonical_passes_fool_state_through(tmp_path: Path) -> None:
    trajectory = build_canonical(write_fool_session(tmp_path))
    assert trajectory["meta"]["session_schema_minor"] == 1
    assert trajectory["meta"]["character"] == "FOOL"
    first, second = trajectory["steps"]
    # The full snapshot is kept, with the new fields untouched.
    assert first["state_before"]["player"]["arrows"]["list"] == [{"index": 0, "status": "Retrieved"}]
    assert first["state_before"]["player"]["hand"][1]["tags"] == ["Shoot"]
    assert first["state_after"]["battle"]["enemies"][0]["impaled"] == {"arrows": 1, "slots": [0], "hit_counter": 3}
    # info.fool: compact view of the pre-action bar.
    assert first["info"]["fool"]["arrows"]["retrieved"] == 1
    assert first["info"]["fool"]["impaled"] == []
    assert second["info"]["fool"]["melody"]["wah"] is True
    assert second["info"]["fool"]["impaled"] == [
        {"combat_id": 1, "entity_id": "CORPSE_SLUG_0", "arrows": 1, "slots": [0], "hit_counter": 3}]
    # Arrow events land in the step they follow, unchanged.
    assert [e["entry"] for e in first["info"]["events"]] == ["arrow_shot", "arrow_impaled", "damage_received"]
    assert first["info"]["events"][0]["data"]["slot"] == 0
    assert [e["entry"] for e in second["info"]["events"]] == ["arrow_dislodged", "arrow_retrieved"]
    json.dumps(trajectory)  # still plain JSON


def test_canonical_without_fool_state_is_unchanged(session_dir: Path) -> None:
    trajectory = build_canonical(session_dir)
    assert trajectory["meta"]["session_schema_minor"] == 0
    assert all("fool" not in step["info"] for step in trajectory["steps"])


def test_report_counts_arrow_events(tmp_path: Path) -> None:
    text = build_report(write_fool_session(tmp_path))
    assert "- Arrows: shot 1, impaled 1, dislodged 1, retrieved 1" in text


def test_helpers_on_absent_and_present_blocks() -> None:
    assert fool_view(None) is None
    assert fool_view({"player": {"hp": 1}}) is None
    assert not has_fool_state({"player": {"hp": 1}})
    assert check_fool_state({"player": {"hp": 1}}) == []
    state = _fool_state(away=True, wah=False)
    assert has_fool_state(state)
    assert check_fool_state(state) == []
    broken = copy.deepcopy(state)
    broken["player"]["arrows"]["list"][0] = {"index": 0, "status": "Retrieved", "in_combat_id": 1}
    assert any("in_combat_id but is not Away" in p for p in check_fool_state(broken))
    assert count_arrow_events(["arrow_shot", "card_drawn", "arrow_shot", "arrow_destroyed"]) == {
        "arrow_shot": 2, "arrow_destroyed": 1}
