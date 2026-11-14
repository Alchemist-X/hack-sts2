"""Merge session streams into the hack-balatro-style canonical trajectory.

Output shape (docs/design.md, "Canonical trajectory"):

    {"meta": {...}, "prelude_events": [...],
     "steps": [{"step_idx", "ts", "state_before", "action",
                "state_after", "reward", "terminal", "info"}]}

Semantics:
- one step per hooked action, in seq order (seq is session-global, so it is a
  total order across streams);
- state_before  = payload of the snapshot the action references (state_seq);
                  when state_seq is null (the action fired before the first
                  snapshot; legacy recorders wrote 0), the NEXT snapshot after
                  the action is used as a best-effort state_before and the
                  step is flagged with info.state_before_estimated = true
                  (state_before is null if the session has no later snapshot);
- state_after   = payload of the first snapshot with seq > action.seq
                  (null when the run ended before another snapshot);
- info.events   = the events partitioned by action boundaries: step i holds
                  exactly the events with action_i.seq < event.seq <
                  action_{i+1}.seq (unbounded above for the final step);
                  events before the first action (e.g. combat-start draws)
                  land in the top-level "prelude_events" list. Invariant:
                  every event appears in exactly one place;
- meta.result   = the manifest result object (or null), so sessions with
                  zero recorded actions keep their outcome;
- terminal      = true only on the last step, and only when manifest.result
                  is set; the result object is also attached as info.result;
- reward        = null in v1: STS2 has no native scalar reward, and defining
                  one (win/loss shaping, HP delta, ...) is a benchmark-design
                  decision deferred to the analyzer layer.

Output is deterministic: same session bytes -> same trajectory dict.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .fool import fool_view
from .errors import CanonicalError, JsonlError, RecordError
from .decision_coverage import audit_decision
from .legal_actions import audit_action_space, derive_legal_actions
from .session import (
    ActionRecord,
    EventRecord,
    Manifest,
    RunResult,
    StateRecord,
    iter_jsonl,
    load_manifest,
    parse_action_record,
    parse_event_record,
    parse_state_record,
    resolve_stream_path,
)

REWARD_NOTE = (
    "reward is null in schema_version 1; derive rewards offline from "
    "info.result / state deltas"
)


def _discard_torn_final(_line_no: int, _error: JsonlError) -> None:
    """Torn-final-line contract (crash-terminated session): the malformed
    final line is the recorder's in-flight write at SIGKILL; drop it and
    build the trajectory from the intact records."""


def _load_stream(
    session_dir: Path,
    stream: str,
    parser: Any,
    *,
    tolerate_torn_final: bool = False,
) -> tuple[Any, ...]:
    path = resolve_stream_path(session_dir, stream)
    on_torn_final = _discard_torn_final if tolerate_torn_final else None
    try:
        return tuple(
            parser(raw, where=f"{path.name}:{line_no}")
            for line_no, raw in iter_jsonl(path, on_torn_final=on_torn_final)
        )
    except (JsonlError, RecordError) as error:
        raise CanonicalError(
            f"cannot build canonical trajectory: {error}"
        ) from error


def _result_payload(result: RunResult | None) -> dict[str, Any] | None:
    if result is None:
        return None
    return {
        "win": result.win,
        "abandoned": result.abandoned,
        "end_time": result.end_time,
    }


def _build_meta(manifest: Manifest, session_dir: Path) -> dict[str, Any]:
    return {
        "source": "sts2-real-client",
        "session_schema_version": manifest.schema_version,
        "session_schema_minor": manifest.schema_minor,
        "run_id": session_dir.name,
        "seed": manifest.run.seed,
        "character": manifest.run.character,
        "ascension": manifest.run.ascension,
        "game_mode": manifest.run.game_mode,
        "start_time": manifest.run.start_time,
        "game_version": manifest.game.version,
        "game_build_id": manifest.game.build_id,
        "recorder_version": manifest.recorder_version,
        "platform": manifest.platform,
        "incomplete": manifest.incomplete,
        "part": manifest.part,
        "degraded_hooks": list(manifest.degraded_hooks),
        "result": _result_payload(manifest.result),
        "reward_note": REWARD_NOTE,
    }


def _event_payload(event: EventRecord) -> dict[str, Any]:
    return {"seq": event.seq, "t": event.t, "entry": event.entry, "data": event.data}


def _action_payload(action: ActionRecord) -> dict[str, Any]:
    extras = {key: value for key, value in action.action.items() if key != "kind"}
    # Recorder >= 0.1 nests parameters as action.params ({kind, params:{...}});
    # earlier synthetic sessions spread them inline ({kind, ...}). Accept both.
    if set(extras) == {"params"} and isinstance(extras["params"], Mapping):
        params = dict(extras["params"])
    else:
        params = extras
    return {"type": action.action["kind"], "params": params}


def _partition_events(
    events: tuple[EventRecord, ...], action_seqs: list[int]
) -> tuple[list[dict[str, Any]], list[list[dict[str, Any]]]]:
    """Partition events by action boundaries (every event lands exactly once).

    Returns (prelude, buckets): prelude holds events with seq < action_0.seq;
    buckets[i] holds events with action_i.seq < seq < action_{i+1}.seq
    (unbounded above for the last bucket). With zero actions every event is
    prelude.
    """
    prelude: list[dict[str, Any]] = []
    buckets: list[list[dict[str, Any]]] = [[] for _ in action_seqs]
    for event in events:
        index = bisect_right(action_seqs, event.seq)
        target = prelude if index == 0 else buckets[index - 1]
        target.append(_event_payload(event))
    return prelude, buckets


def _build_step(
    step_idx: int,
    action: ActionRecord,
    states: tuple[StateRecord, ...],
    states_by_seq: dict[int, StateRecord],
    state_seqs: list[int],
    step_events: list[dict[str, Any]],
    is_last: bool,
    manifest: Manifest,
) -> dict[str, Any]:
    after_index = bisect_right(state_seqs, action.seq)
    state_after = states[after_index] if after_index < len(states) else None
    return _resolved_step(step_idx, action, states_by_seq.get(action.state_seq),
                          state_after, step_events, is_last, manifest)


def _resolved_step(step_idx: int, action: ActionRecord,
                   state_before: StateRecord | None, state_after: StateRecord | None,
                   step_events: list[dict[str, Any]], is_last: bool,
                   manifest: Manifest) -> dict[str, Any]:
    """Shared semantics for full scans and indexed reads; no nearest-state fallback."""
    state_before_estimated = False
    action_payload = _action_payload(action)
    capture = action_payload.get("params", {}).get("_decision", {})
    explicit_missing = isinstance(capture, dict) and capture.get("status") == "missing"
    if action.state_seq is None and explicit_missing:
        # A failed pre-input capture must not be replaced by a future observation.
        state_before = None
    elif action.state_seq is None:
        # Contract: the action fired before any snapshot existed. Best effort:
        # use the next snapshot after the action (i.e. state_after) as
        # state_before, flagged so consumers can tell it is not a true
        # pre-action observation.
        state_before = state_after
        state_before_estimated = True
    else:
        if state_before is None:
            raise CanonicalError(
                f"action seq={action.seq} references state_seq={action.state_seq}, "
                "which does not exist in states.jsonl (run `sts2rec validate` "
                "for a full report)"
            )
    info: dict[str, Any] = {
        "events": step_events,
        "action_seq": action.seq,
        "action_source": action.source,
        "state_before_seq": state_before.seq if state_before is not None else None,
        "state_after_seq": state_after.seq if state_after is not None else None,
    }
    if state_before is not None:
        info["legal_actions"] = derive_legal_actions(state_before.state)
        info["action_space_audit"] = audit_action_space(state_before.state, actions=info["legal_actions"])
        fool = fool_view(state_before.state)
        if fool is not None:
            # Recorder >= 0.4.2: the Fool bar as the player saw it before the action.
            info["fool"] = fool
    if state_before_estimated:
        info["state_before_estimated"] = True
    info["decision_audit"] = audit_decision(
        state_before.state if state_before is not None else None, action_payload)
    if action.status is not None:
        info["action_status"] = action.status
    terminal = False
    if is_last and manifest.result is not None:
        terminal = True
        info["result"] = _result_payload(manifest.result)
    return {
        "step_idx": step_idx,
        "ts": action.t,
        "state_before": state_before.state if state_before is not None else None,
        "action": action_payload,
        "state_after": state_after.state if state_after is not None else None,
        "reward": None,
        "terminal": terminal,
        "info": info,
    }


def build_canonical(session_dir: Path | str, *, cache_dir: Path | str | None = None,
                    action_seqs: set[int] | None = None) -> dict[str, Any]:
    """Build the canonical {meta, prelude_events, steps[]} trajectory."""
    if cache_dir is not None:
        from .indexed_reader import IndexedCanonicalReader
        with IndexedCanonicalReader(session_dir, cache_dir) as reader:
            return {"meta": reader.meta, "prelude_events": reader.prelude_events,
                    "steps": list(reader.steps(action_seqs))}
    session_dir = Path(session_dir)
    manifest = load_manifest(session_dir)
    # incomplete=true (crash-terminated): tolerate one torn FINAL line per
    # stream — the recorder's in-flight write at SIGKILL. Finalized sessions
    # keep strict parsing: any malformed line is corruption.
    tolerate = manifest.incomplete
    states: tuple[StateRecord, ...] = _load_stream(
        session_dir, "states", parse_state_record, tolerate_torn_final=tolerate
    )
    actions: tuple[ActionRecord, ...] = _load_stream(
        session_dir, "actions", parse_action_record, tolerate_torn_final=tolerate
    )
    events: tuple[EventRecord, ...] = _load_stream(
        session_dir, "events", parse_event_record, tolerate_torn_final=tolerate
    )

    ordered_states = tuple(sorted(states, key=lambda record: record.seq))
    ordered_actions = tuple(sorted(actions, key=lambda record: record.seq))
    ordered_events = tuple(sorted(events, key=lambda record: record.seq))
    states_by_seq = {record.seq: record for record in ordered_states}
    state_seqs = [record.seq for record in ordered_states]
    boundary_action_seqs = [record.seq for record in ordered_actions]

    prelude_events, step_events = _partition_events(ordered_events, boundary_action_seqs)
    steps = [
        _build_step(
            step_idx=index,
            action=action,
            states=ordered_states,
            states_by_seq=states_by_seq,
            state_seqs=state_seqs,
            step_events=step_events[index],
            is_last=(index == len(ordered_actions) - 1),
            manifest=manifest,
        )
        for index, action in enumerate(ordered_actions)
        if action_seqs is None or action.seq in action_seqs
    ]
    return {
        "meta": _build_meta(manifest, session_dir),
        "prelude_events": prelude_events,
        "steps": steps,
    }
