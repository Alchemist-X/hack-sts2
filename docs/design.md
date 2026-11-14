# hack-sts2 Design

Passive full-trajectory recorder for **Slay the Spire 2** (Godot 4 .NET, Early Access).
Goal: while a human plays the legally-owned game locally, record **every state and every
action** to versioned, append-only artifacts suitable for building an AI benchmark —
the STS2 counterpart of `hack-balatro`'s real-client trajectory pipeline.

Research basis (2026-07-14): see `docs/research-notes.md`. Data-cooperation agreement
with the developer is in place; recording is local-only, nothing is uploaded.

## Architecture

Two components, producer/analyzer split (balatrollm/balatrobench pattern):

```
┌────────────────────────────── game process ──────────────────────────────┐
│  Slay the Spire 2 (Godot 4 + .NET 9)                                     │
│  official mod loader ── loads ──► Sts2Recorder.dll  [ModInitializer]     │
│    • Harmony postfix patches on human-action funnels  → actions.jsonl    │
│    • CombatHistory tap (draws/damage/energy/…)        → events.jsonl     │
│    • throttled stable-state snapshots (hash-deduped)  → states.jsonl     │
│    • run-end archiver (.run + latest.mcr copies)      → native/          │
└───────────────────────────────────────────────────────────────────────────┘
                    writes to <output_root>/sessions/<run_id>/
┌──────────────────────────── offline tooling ─────────────────────────────┐
│  sts2rec (Python CLI): list / validate / archive-fallback / canonical    │
│  conversion to hack-balatro-style {meta, steps[]} trajectories, plus     │
│  report (markdown walkthrough) and pack (gzip old sessions)              │
└───────────────────────────────────────────────────────────────────────────┘
```

Key architectural decisions, and why:

1. **Official mod, not injection.** STS2 ships a first-party mod loader
   (`MegaCrit.Sts2.Core.Modding`, `[ModInitializer]` entry point, consent dialog,
   `mods/` folder). The game even ships `0Harmony.dll` 2.4.2. No proxy DLLs, no
   Lovely-style injectors needed — unlike Balatro.
2. **Event-driven capture, not state-diff inference.** hack-balatro's observer had to
   poll at 5 Hz and *reconstruct* actions by diffing states (lossy: <200 ms inputs
   slipped, round boundaries created phantom events). Here both the human UI and
   programmatic play funnel through the same game methods
   (`ActionQueueSynchronizer.RequestEnqueue(PlayCardAction)`, `PlayerCmd.EndTurn`,
   `NMapScreen.OnMapPointSelectedLocally`, reward/event/rest button handlers), so
   Harmony postfix patches capture the *exact* human action stream.
3. **Reuse STS2MCP's StateBuilder (MIT) as the observation serializer**, stripped of
   its two side effects (shop `OpenInventory()`, treasure `ForceClick()`). It is
   ~2,400 lines of hard-won screen→JSON mapping covering every screen type.
4. **Piggyback native artifacts.** The game already writes floor-level run summaries
   (`saves/history/<start_time>.run`, plain JSON, schema v8) and a deterministic
   binary command replay (`replays/latest.mcr`, overwritten each run). We archive
   both per session: the `.run` file cross-validates our recording; the `.mcr` is a
   free ground-truth action stream if we ever decode it.
5. **Two data channels.** Agent-visible observation (draw pile order hidden, seed
   hidden — matches what STS2MCP exposes to agents) vs privileged ground truth
   (seed, true draw order from `CardDrawnEntry`). Stored distinctly so benchmark
   evals can't leak hidden info.

## Session format (schema_version 1)

```
<output_root>/sessions/<run_id>/          # run_id = <start_unix>-<seed>
  manifest.json      # versions, run meta; finalized at run end (incomplete=true until)
  states.jsonl[.gz]  # full snapshots at stable decision points, hash-deduped
  actions.jsonl[.gz] # hooked human actions
  events.jsonl[.gz]  # fine-grained combat/run history entries
  native/
    run_history.run  # copy of the game's own .run file (post-run)
    replay.mcr       # copy of replays/latest.mcr (post-run, before next run clobbers it)
```

Streams are plain `.jsonl` while a run is live and become `.jsonl.gz` when the
session finalizes cleanly (see "Compression" below); `manifest.json`, `native/`
and `recorder.log` always stay plain.

Every JSONL line shares the envelope `{seq, t, type, ...}`:
`seq` = monotonically increasing per session (single writer thread), `t` = unix epoch
seconds (float). One session = one run (menu time between runs is not recorded).

- `states.jsonl`: `{seq, t, type:"state", trigger:"action"|"poll"|"phase",
  screen:"combat"|"map"|…, hash, state:{…full passive StateBuilder output…}}` —
  `hash` = first 16 hex chars of the SHA-256 of the CANONICAL serialization of
  the state (object keys sorted ordinally at every depth, arrays preserved), so
  hash equality — and therefore snapshot dedup — is independent of the state
  builder's key insertion order; consecutive identical snapshots are
  hash-deduped (not re-written). The stored `state` payload keeps the builder's
  original key order.
- `actions.jsonl`: `{seq, t, type:"action", source:"hook:<PatchId>",
  action:{kind, params:{…}}, status, state_seq:<seq of the associated
  pre-decision snapshot>}` — `status` (recorder ≥ 0.1, optional for older sessions) is the
  GameAction lifecycle: `"committed"` (already-final decisions such as map/shop
  picks) | `"executed"` | `"cancelled"` (enqueued then backed out). `sts2rec`
  accepts both the nested `params` object and the older inline spread.
  `state_seq` is `null` when the action fired before the first snapshot of the
  session (legacy recorders wrote `0` for this; `sts2rec` normalizes 0 → null).
  This is valid data, not a dangling reference: `sts2rec validate` accepts it,
  and `sts2rec canonical` uses the NEXT snapshot after the action as a
  best-effort `state_before`, flagging the step with
  `info.state_before_estimated = true` (`state_before` is null when the session
  has no later snapshot).
  **Decision capture (recorder ≥ 0.4.0).** For a decision capture the recorder
  builds the pre-choice snapshot synchronously at the decision input and pins
  its seq to the action, across async completion and any number of unrelated
  newer snapshots; `params._decision = {status:"captured"|"missing", stage}`
  marks such actions (`stage`: `before_input` | `opened` — the screen's
  readiness capture when no input was observed — | `unbound_choice` |
  `missing_event_input` | `missing_rest_input`). Decision snapshots carry
  `trigger: "decision:<stage>"`; `decision:updated` snapshots (candidate
  refresh, e.g. reroll, map/event page change) are observations only.
  `state_seq` is then NOT necessarily the latest snapshot before the action.
  A failed capture writes `state_seq: null` with `_decision.status:"missing"`;
  `sts2rec canonical` keeps `state_before: null` for it and never substitutes
  a future snapshot. Captured surfaces (always on): reward claims, the card
  reward screen and its alternatives (Skip / Reroll / relic options), card
  grids, choose-a-card / bundle / relic screens, in-combat hand and pile
  selections, map travel, event options and proceed, rest-site options, shop
  purchases and card removal, treasure relic picks, out-of-combat potion
  use/discard. Per-input combat actions (manual card play, end turn,
  in-combat potion use/discard) capture only when
  `decision_capture_combat_inputs` (`Sts2Recorder.conf`, default `false`) is
  on — each capture is a full main-thread state build — and otherwise keep the
  latest-snapshot `state_seq` with no `_decision`. The effective value is
  in the `recorder_config` event. Candidate data recorded for decisions:
  selection screens list every offered model (not only the visible UI holders)
  with `choice_index` (the game's synchronized choice index), `min_select` /
  `max_select` / `require_manual_confirmation` / `cancelable`, `selected`
  flags and `candidate_source`; the card reward lists `alternatives[]`
  (`id`, `title`, `choice_index`, `after_selected`) and `can_skip` means a
  real Skip option; cards carry a recorder-local `instance_id` (stable within
  one recorder process only, not across parts) matched by `card_instances` in
  `player_choice` params; events read the local event's `CurrentOptions`
  (`options_source`) and `event_option` params carry `index` and `text_key`;
  the map state gains `is_open` / `travel_enabled`. `sts2rec canonical` adds
  `info.decision_audit` and `sts2rec validate` warns on decision-coverage
  issues. See docs/recorder-decision-capture-2026-10-16.md.
- `events.jsonl`: `{seq, t, type:"event", entry:"card_drawn"|"damage_received"|…,
  data:{…}}` — privileged channel (true draw order lives here, never in states).
- `manifest.json`: `{schema_version, schema_minor, recorder_version, game:{version, commit,
  build_id, untested}, platform, profile, run:{seed, character, ascension,
  game_mode, start_time}, result:{win, abandoned, end_time}|null, counts,
  incomplete, part, compression, perf, degraded_hooks, mods}` — `schema_minor`
  (recorder ≥ 0.4.2, absent = 0): additive revisions of schema_version 1 that
  old readers may ignore (`1` = the Fool state below); `schema_version` stays
  `1`, because `sts2rec` refuses any other value. `part`
  (optional, default 1): resumed runs recorded across game restarts open a new
  session directory with a `-part2`/`-part3`… suffix on the run_id and carry
  the part number here. `compression` (recorder ≥ 0.2): `"gz"` when the
  streams were compressed at completion (or later by `sts2rec pack`), `null`
  for plain streams. `perf` (recorder ≥ 0.2, see "Snapshot throttling & perf
  counters"): `{snapshot_build_ms:{count, avg, max}, bytes_written:{states,
  actions, events}}`, refreshed on every Flush/Complete manifest rewrite;
  `bytes_written` counts uncompressed JSONL bytes.
  `seq` is session-global and strictly monotonic across all three streams.
  The canonical trajectory surfaces `status` as `steps[].info.action_status`
  (when recorded) and `part` as `meta.part`.

Validation contract for crash-terminated sessions: the recorder flushes all
JSONL streams before every manifest rewrite, but between rewrites the OS may
persist more lines than the last manifest checkpoint recorded (and a hard crash
can truncate the final line). Therefore `sts2rec validate` treats manifest
count mismatches as **errors only when `incomplete=false`** (cleanly finalized —
counts must match exactly); when `incomplete=true` the manifest is a periodic
checkpoint and count mismatches degrade to **warnings**, preserving the
crash-salvage story. Line-level integrity violations (malformed/truncated
lines, seq regressions, dangling `state_seq` references) remain errors in both
cases. Each session directory also contains a zero-byte `.claim` marker: it is
created with O_EXCL semantics by the recorder to atomically claim the directory
(two concurrent `Begin()` calls with the same run id get distinct `-partN`
directories), and tooling should ignore it.

Rationale: append-only JSONL per stream (NLE/MineRL/BASALT consensus + STS2MCP
issue #91's proposed shape), raw-fidelity capture with derived views generated
offline. Live streams stay uncompressed for appendability and crash salvage;
finished sessions are gzip-packed (next section).

## Fool state (recorder 0.4.2, schema_minor 1, game ≥ v0.113.0)

Additive only. Everything below is what the player sees on screen for the
local player (the Fool combat bar `NFoolCombatUi` / `NFoolArrowUi`, the
IMPALED_POWER icon and the arrow sprites on enemies); nothing hidden (no RNG,
no draw order, no per-arrow `DestroyAfterImpaled` flag, which the UI does not
draw). The fields are written only in combat and only when the game shows the
Fool bar for the local player: the character is the Fool, or has at least one
arrow slot (a non-Fool character gains one when a Shoot card enters its
combat piles), or has a lit melody symbol (`NFoolCombatUi.RefreshVisibility`).
Otherwise they are **absent** (never null-filled), so snapshots of every other
character are byte-identical to recorder 0.4.1 and their dedup hashes do not
move. Readers must treat every field as optional.

States (`state.player`, `state.battle.enemies[]`):

- `player.arrows = {slots, retrieved, away, destroyed, list:[{index, status,
  in_combat_id?}]}` — one row per arrow slot in the game's own order
  (`PlayerCombatState.Arrows`; a shot takes the **last** `Retrieved` slot).
  `status` is the game's `ArrowStatus` name: `Retrieved` (available, white
  icon), `Away` (impaled in a creature, faded icon), `Destroyed` (gone for the
  combat, icon hidden). `in_combat_id` (only on an `Away` row) is the
  `combat_id` of the enemy whose IMPALED_POWER holds that arrow; it is missing
  if no living or dead enemy holds it. `slots` counts all rows, `Destroyed`
  included.
- `player.melody = {wah, cho, ki, count}` — the three melody symbols, each
  true while `MelodyCmd.PlayedThisTurn(player, tag)` is (a finished play of a
  card with that tag this turn, by this player); `count` = lit symbols
  (`MelodyCmd.MelodiesThisTurn`).
- `enemy.impaled = {arrows, slots, hit_counter}` — only on enemies carrying
  the local player's IMPALED_POWER: `arrows` = how many of the player's arrows
  it holds (one sprite each), `slots` = their indexes into
  `player.arrows.list` in impale order (the first is dislodged next),
  `hit_counter` = the number on the IMPALED_POWER icon (powered hits by the
  player left before an arrow is dislodged; it is also that power's `amount`
  in `enemy.status`).
- `tags` on every card of `player.hand[]` and of `player.draw_pile[]` /
  `discard_pile[]` / `exhaust_pile[]`: the card's `CardTag` names in enum
  order without `None` (`Strike`, `Defend`, `Minion`, `OstyAttack`, `Shiv`,
  `Wah`, `Cho`, `Ki`, `Shoot`), `[]` for a card without tags. Written under
  the same condition as the blocks above. (Shoot / Wah / Cho / Ki are also
  keywords in the card text.)

Events (`events.jsonl`, local player's arrows only; `slot` is the index into
`player.arrows.list`, `-1` if unknown):

- `arrow_shot` (combat history `ArrowShotEntry`, recorded by every recorder on
  v0.113.0 with `entry_type` / `description`): 0.4.2 appends `slot`. Written
  only when an arrow was actually shot (none when no arrow was available).
- `arrow_impaled {slot, target_combat_id, target, arrows_in_target,
  hit_counter, card_source}` — prefix on `Hook.AfterArrowImpaled`, after the
  arrow was added to the target's IMPALED_POWER. `card_source` is null on the
  game's AttackCommand path (a game quirk, see the Fool port plan A3.5).
- `arrow_dislodged {slot, target_combat_id, target, arrows_in_target,
  hit_counter, card_source}` — prefix on `Hook.AfterArrowDislodged`, after the
  arrow left the power and before it is retrieved.
- `arrow_retrieved {slot, from:"Away", to:"Retrieved"}` and
  `arrow_destroyed {slot, from, to:"Destroyed"}` — from the slot's
  `ArrowStatusUpdated` event (the one the arrow icon listens to). A
  destroy-after-impale arrow produces `arrow_impaled` then `arrow_destroyed`
  with no `arrow_dislodged`, exactly as the game skips that hook.
- `arrow_slot_gained {slot, slots, status}` — `PlayerCombatState.ArrowsChanged`
  during combat (QUIVER, the non-Fool Shoot rule). The combat's starting
  slots are in the first combat snapshot, not in events.

`sts2rec` passes all of this through unchanged (`validate` checks the block
shapes and warns, never errors; `canonical` keeps the full state and adds
`meta.session_schema_minor` and, when the pre-action state has the Fool bar,
`info.fool` = `{arrows, melody, impaled}`; `report` counts the arrow events per
combat).

## Compression (gzip-at-complete)

When `Complete(result)` finalizes a session the recorder closes the three
JSONL streams, compresses each to `<stream>.jsonl.gz`
(`System.IO.Compression.GZipStream`, `CompressionLevel.Optimal`), decompresses
the result and byte-compares it against the original, and deletes the plain
files **only after every stream round-trips byte-identically**. On any failure
(write error, verification mismatch) the partial `.gz` files are removed, the
plain files are kept, the error is logged through the session's error channel
(`recorder.log`), and the manifest records `compression: null`. `manifest.json`,
`native/` and `recorder.log` are never compressed.

- **Why gzip, not Brotli**: Python must read sessions with zero third-party
  dependencies (repo policy — `sts2rec` is stdlib-only), and CPython has no
  stdlib Brotli. gzip is stdlib on both sides (`GZipStream` / `gzip`); Brotli's
  ~15% better ratio on JSONL does not beat keeping the toolchain
  dependency-free. Measured on the FakeGame synthetic session: 66% saved
  (2478 B → 836 B); real sessions with large repeated state payloads compress
  substantially better.
- **Crash-terminated sessions stay plain by design**: compression only runs on
  the clean `Complete()` path, so a session that never finalized remains
  directly greppable/salvageable plain JSONL. `sts2rec pack` (below) can
  compress it later, after salvage.
- **Post-Complete records are dropped**: once the streams are frozen and
  compressed, a late-firing game handler (between `OnEnded` and `CleanUp`)
  must not reopen them — such records are counted and the first drop leaves a
  rate-limited `recorder.log` notice. The finalized manifest counts stay
  authoritative.
- **Python reads both forms transparently**: `iter_jsonl` accepts `.jsonl` and
  `.jsonl.gz` (given a plain path whose file is missing it reads the `.gz`
  twin), and `validate` / `canonical` / `watch` / `report` resolve each stream
  via `resolve_stream_path`, preferring `.gz` when both exist (the compressed
  copy is the byte-verified one). `watch` treats a `.gz` stream as immutable
  and emits it once; if a live session compresses mid-watch, already-emitted
  records are skipped by count.
- `sts2rec pack <session> | --all [--root R] [--force]` applies the same
  compress → verify → delete semantics to old plain sessions offline and sets
  `manifest.compression = "gz"`. Incomplete sessions are refused without
  `--force` (never pack while the game is writing). `sts2rec sessions` shows a
  SIZE column and a COMP marker (`gz` / `-`).

## Snapshot throttling & perf counters

`StateTracker.CombatStateChanged` can burst many times per frame during action
resolution. Snapshot builds are the recorder's main CPU cost, so bursts are
**trailing-coalesced** (Core `SnapshotThrottle`, unit-tested without Godot):

- Poll window = `snapshot_min_interval_ms` from `Sts2Recorder.conf` (default
  150; 0 disables the throttle). Gates only the CombatStateChanged poll path.
- Burst window = `burst_min_interval_ms` (default 100; 0 disables) — a second,
  short trailing-coalesce window over the **phase triggers** (CombatSetUp,
  TurnStarted/TurnEnded, RoomEntered/RoomExited) and the **post-action deferred
  snapshot**, so adjacent triggers (TurnEnded+TurnStarted, rapid card plays)
  cost one main-thread state build instead of one each. The merged snapshot
  takes the latest requester's trigger label, and CombatSetUp's master-deck
  request (`includeDeck`) survives coalescing (OR over every merged request).
- A throttled request outside its window is taken immediately. Inside the
  window it is **never dropped**: the first one schedules exactly ONE trailing
  snapshot via the existing main-thread ProcessFrame pump (re-deferred
  frame-by-frame until the window expires); later requests inside the window
  coalesce into it. The last state of a burst is therefore always recorded —
  an action can at worst reference a snapshot ≤ window ms stale, and the
  post-action trailing snapshot still captures the settled state. This does
  not bound the age of observations for UI decisions that never emit
  CombatStateChanged — that is what decision capture (above) is for — and a
  post-action snapshot may precede the end of an animation/async resolution;
  it is not a settlement barrier.
- **Bypass list** (unconditional, throttle-free; they still reset both
  windows): the RunStarted header snapshot, CombatEnded/CombatWon, the
  terminal run-end snapshot — their snapshot must exist before
  Complete()/teardown can run — and decision captures (`decision:*`
  triggers, recorder ≥ 0.4.0), whose seq the action must reference. The terminal path cancels any pending trailing
  snapshot first; session teardown without a terminal (save-and-quit, CleanUp
  detach) instead takes a still-pending trailing snapshot immediately, so the
  last state of a burst is never lost from the part.
- The ProcessFrame pump drains only the callbacks queued before the frame's
  drain began, so a trailing callback that re-defers itself runs once per
  frame instead of spinning the main thread until its window expires.

Perf counters accumulate per session in Core and are written to the manifest
`perf` object on every Flush/Complete: `snapshot_build_ms` (count/avg/max of
the main-thread wall time per snapshot, including snapshots that hash-deduped)
and `bytes_written` (uncompressed bytes appended per stream). Since the
2026-11 perf port the timed span covers the PassiveStateBuilder build PLUS the
session's canonical hash and envelope serialization (the whole main-thread
snapshot cost); earlier sessions timed the build alone, so their numbers are
not directly comparable.

Optional perf detail (recorder ≥ 0.4.0; schema unchanged, readers must
tolerate its absence): `snapshot_build_ms` also carries `p95_upper_bound` /
`p99_upper_bound` from a fixed-memory histogram over the same measurement
(~19% bucket width, upper bounds; `count/avg/max` unchanged);
`capture_by_trigger_ms` splits that measurement by snapshot trigger
(`{count, avg, max, p95_upper_bound, p99_upper_bound}` per trigger, at most 32
triggers plus `other`); `states_deduplicated` counts hash-deduped snapshots;
`writer_queues.{states,actions,events}` reports current and peak queued
lines/bytes per JSONL writer; `decision_input_scopes` /
`nested_inputs_coalesced` count outer decision inputs and the synchronous
nested inputs that reused the outer capture without a build. See
docs/recorder-performance-2026-10-16.md.

Per-snapshot cost reductions (same recorded bytes): the dedup hash streams the
key-sorted canonical form straight into SHA-256 (no cloned tree, no
intermediate string); the payload is serialized only after the dedup check
passes, written straight from the node into the UTF-8 envelope; and the
popup/FTUE probes share one lazily built scene-tree walk instead of up to five.

Flush scheduling: the recurring save-heartbeat flush (`SaveManager.Saved`,
combat end) is **asynchronous** — the game thread only signals a dedicated
per-session flusher thread, which captures the per-stream line counts as one
cross-stream cut under the session lock, drains the writers to exactly those
counts (states first), fsyncs, and rewrites the manifest claiming exactly the
captured counts. A heartbeat with nothing new since the last published cut
skips the fsyncs and the rewrite; on a disk fault the previous checkpoint is
kept. The manifest may therefore briefly *undercount* the files (never
overcount), which the validation contract above already treats as a warning
for `incomplete=true` sessions. On `SaveManager.Saved` the native save copy
(`native/saves/`, its own writer thread) is captured first and the flush is
requested after it, so the cut covers its `run_saved` event. Session teardown
(CleanUp detach) flushes synchronously; `Dispose` waits for an in-flight async
flush, does a final synchronous drain + fsync + manifest rewrite, disposes the
JSONL and native writers, then stops the flusher. Terminal manifests
(Complete/Dispose) always win over an in-flight async flush.

Recorder config provenance: every session part records one
`recorder_config` event at session start (before the header snapshot)
carrying the effective `snapshot_min_interval_ms`,
`burst_min_interval_ms`, `sp_checksum_enabled` and `checksum_tracker_enabled`
(the game's ChecksumTracker gate after per-run init; null when unreadable).
`sp_checksum_enabled` (`Sts2Recorder.conf`, default `false`) decides whether
the recorder forces singleplayer checksums on (see docs/hook-map.md drift
tables); the `checksum` events themselves are recorded whenever the game
generates them. `sts2rec` treats `recorder_config` as non-state bookkeeping.

## Run reports

`sts2rec report <session> [-o out.md]` renders a human-readable markdown
walkthrough (also printed to stdout): header (character, seed, ascension,
result, duration, versions), per-floor timeline (from `room_entered` /
`floor_summary` events + map/shop/rest actions), per-combat summaries
(enemies, turns, cards played in order — cancelled plays excluded — damage
dealt/taken, HP/gold from the first post-combat snapshot), acquisitions and
deck evolution (from `*_obtained` / card-removal entries), and a counts +
storage footprint table (records, on-disk vs raw bytes, compression format
per stream). It is deliberately lenient: live/incomplete and crash-terminated
sessions render with `(no … recorded)` placeholders and a partial-data note
instead of failing, and unrecognized entry names simply do not populate the
heuristic sections.

## Canonical trajectory (offline, derived)

`sts2rec canonical <session>` merges the three streams into the same shape
hack-balatro standardized (`env/canonical_trajectory.py` there):

```json
{"meta": {"source": "sts2-real-client", "seed": "...", "game_version": "...",
          "result": {...} | null, ...},
 "prelude_events": [...],
 "steps": [{"step_idx": 0, "ts": ..., "state_before": {...}, "action": {"type": "...",
            "params": {...}}, "state_after": {...}, "reward": ..., "terminal": false,
            "info": {"events": [...]}}]}
```

Events are partitioned by action boundaries: step *i* gets exactly the events
with `action_i.seq < seq < action_{i+1}.seq` (unbounded above for the final
step), and events before the first action land in top-level `prelude_events` —
every event appears in exactly one place. `meta.result` always mirrors the
manifest result (or null), so zero-action sessions keep their outcome.

Unlike hack-balatro's observer, `action` here is exact (hooked), never
`reconstructed: true`.

## Version-drift policy (Early Access reality)

STS2 moved v0.98.1 → v0.108.0 in 4 months and updates broke STS2MCP twice
(v0.103, v0.107 — upstream issue #114). Therefore:

- The mod reads `release_info.json` at startup and stamps `game.version/commit`
  plus Steam `build_id` into every manifest.
- `KNOWN_GOOD_VERSIONS` allowlist in the mod: unknown version ⇒ still record, but
  set `manifest.game.untested = true` and log a loud warning in-game log.
- Every hook is applied individually inside try/catch: a missing method after a
  game update disables that one hook, records `manifest.degraded_hooks[]`, and the
  snapshot/poll fallback keeps the session usable (graceful degradation to
  hack-balatro-observer fidelity instead of total loss).
- The installed game build is pinned per machine; `scripts/install_mod.sh` rebuilds
  against whatever `sts2.dll` is present and records its hash.

## Scope of v1

- Singleplayer only (mod hard-disables recording in multiplayer runs; MP replay
  sync + mod-mismatch checks are not worth the risk — STS2MCP marks its own MP
  support beta).
- macOS-first (this machine), but no platform-specific code paths outside
  `paths.py` / csproj probing — the DLL is platform-agnostic.
- No screenshots in v1 (STS2 is not deterministic-replayable from our side yet;
  revisit after .mcr decoding).
- HTTP API: none. This mod is write-only-to-disk by design. Live inspection =
  `sts2rec watch` tailing the JSONL. (Run STS2MCP alongside if an agent needs to
  *play*; the two mods are independent.)

## Headless text environments

N isolated processes (`scripts/headless_provision.sh` + `headless_launch.sh`,
`sts2rec.env.Sts2Env`/`launch_pool`) share one ~172 MiB overlay runtime. Its
executable is an APFS clonefile and immutable Resources/Frameworks are symlinked
from the configured game installation. Each worker owns
only HOME, port, PID, log and trajectory directories. The sandbox MCP reads
`STS2_MCP_PORT`; the recorder reads `STS2_RECORDER_*`, so per-worker app/mod
clones are unnecessary. Launch is `--headless --force-steam=off`; policies use
`Sts2TextEnv`/`VectorSts2TextEnv` observations and legal actions, never pixels.

Verified on macOS arm64 v0.107.1: two concurrent workers bound ports 15601 and
15602 from the same runtime, used isolated Godot user-data directories, exposed
independent JSON states, and remained alive through a soak check at roughly
383 MiB RSS each at the main menu. See `docs/text-environment.md` for commands, training API,
information boundaries, and the explicit mid-combat checkpoint limitation.

## Provenance & licensing

- `mod/src/StateBuilder*.cs` and parts of `Helpers` are derived from
  [STS2MCP](https://github.com/Gennadiyev/STS2MCP) (MIT, © 2026 Yikun Ji
  (Kunologist)) — notice retained in `LICENSE` and file headers.
- This repo: MIT.
