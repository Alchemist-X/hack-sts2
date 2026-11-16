# Model inputs v4: resolved public triggers (2026-11-16)

Python-only optional inputs for the Fool at Ascension 10. No simulator source, test project, ABI, observation column, or existing golden value is changed. `--inputs-v4` is independent of `--inputs-v3`, `--inputs-fool`, and `--inputs-v2`. The raw dependency union adds `arrows`, `enemy_arrows`, `hand_calc`, and `reward_choices`; adding dependencies never enables an older learned input path.

A frozen `spec.resolved_v4` records version, output columns, vocabulary names, adapter SHA-256, descriptor table hashes, compact rule constants and support flags. Existing v7 checkpoint descriptors supply the rule rows at transplant; older layouts are refused. `refresh-effects` refuses v4 checkpoints until a deliberate rule refresh and revalidation is implemented. Loading and forward use the frozen plan, not source files or simulator queries.

## Player meaning and formulas

| Feature | What a player would understand | Formula / scope |
|---|---|---|
| Melody gains, post-play bar, completion | Which new symbols this card lights, and whether it completes the bar | `fresh = tags & ~old`; `post = tags | old`; `completes = all(post) & ~all(old)`; settled, surviving simple plays only |
| Violent Chord | Extra damage to each enemy from the first Wah this turn | Live power amount × fresh Wah; unpowered, never added into `hand_dmg` |
| Song Path | Extra block from the first Cho this turn | Live power amount × fresh Cho; excludes unrelated block listeners from exact combined comparison |
| Motif | Requested draws for newly gained melody symbols | Power amount × sum(fresh); realized draws depend on hand room, pile supply and secondary listeners |
| Lullaby | Block for completing all three symbols | Power amount × completes; already-complete bar does not proc again |
| Lost Lute | Requested autoplays for new symbols | Power amount × sum(fresh); hidden card identities and all descendants unknown |
| Relic distance | How many matching plays remain before the relic triggers | Nunchaku and Tuning Fork use `N - counter % N`, N=10; Pen Nib's audited formula is also N=10 but its failed transition oracle masks it |
| Three-play relic readiness | Whether one more attack/skill will trigger it | Active ⇒ current remainder 2, remaining 1; otherwise current and remaining unknown; threshold 3 stays known |
| Power distance | Public progress without confusing progress with potency | Encore and Panache show remaining; Sloth and Tender show plays already made; unavailable limit/potency remains unknown |
| End/start rows | What this owned listener requests at the next named boundary | Plating block; Storyteller Aim 3; Orichalcum block 6 when its early sample sees zero; Ritual strength; Tune free cards; next-turn energy/draw; Radiance energy 1; Clarity draw 1; Hidden Roots Stretch; Archery Aim; Mythic requested cards/upgraded count |
| Arrow rows | Shots, impales, returns, and hit countdown after a safe fixed-target attack | For n old arrows, c countdown and h powered hits: `d=min(n,max(0,floor((h+3-c)/3)))`; old arrows receive hits before one new shot impales |
| Symphony offer | Hypothetical damage with this deck, and with the offered copy acquired | `6 + (4+2*min(upgrade,1))*M`; M counts melody cards once, not their tag count; acquisition uses M+1 |

`resolved.py` exports named column tuples for the complete fixed schema. Numeric contributions are sums of supported rules; complete=0 means additional effects can be unresolved. Masks and known bits remain literal 0/1; amounts use signed log1p. Unsupported rows are zero, never a negative pseudo-count. Random damage is a requested budget, never an expected per-target result. Source-less unpowered effects do not get Strength/Dexterity/Aim/Stretch twice.

The hand summary has 34 columns: 7 melody, 16 self effects, 3 scope effects, 8 completeness. Candidate summary has those 34 + 7 arrow + 5 target-kind columns. Offers have 10 columns, explicitly separating current-deck and acquired-deck scenarios. Source rows have 10 distance + two 20-column boundary stages; global has two 20-column totals. Later families retain fixed zero slots, so changing support requires explicit revalidation and a new frozen plan.

## Outlets and checkpoints

| Outlet | Destination |
|---|---|
| `v4_hand` | Hand-card first preactivation |
| `v4_pair` | Candidate preactivation after v3 pair |
| `v4_offer_pair` | Candidate preactivation, disjoint offer features |
| `v4_relic` | Relic row first preactivation |
| `v4_power` | Player power row first preactivation |
| `v4_global` | Global first preactivation |

All six are bias-free and zero initialized after every old parameter. Old parameters retain RNG order. `transplant-v4 SRC --out DST` preserves weights, old buffers and effect tables, optimizer moments/steps, counters, and provenance; new optimizer parameters have no Adam state until their first update. Both source checkpoints, with and without v3, pass `torch.equal` logits/value/all auxiliary heads on 1,904 identical real observations across eight phases. Synthetic tests cover plain/Fool/v3/full flags and depth 0/1. Evaluation reads the checkpoint arch flag through the common loader and live model; perturbed-outlet tests exercise in-training evaluation, standalone evaluation, and actual normal/best/pinned save paths.

Launcher: `INPUTS_V4=0/1` is in the fixed flag list and stage whitelist. `1` requires a pre-transplanted checkpoint, rejects old bundles missing checks, and composes with either v3 value. CUDA/smoke checks require the arch bit and all six monitor outlets. Monitoring inherits weight/gradient/activity/ratio/ablation probes. Fine-grained oracle results are offline evidence, not training telemetry.

## Measured development agreement

Development uses all 512 games of `ab-08`, replayed with 512/512 matching terminal hashes. 184,630 real decisions, 462,093 legal PlayCard candidates. Every candidate in the supported pre-action subset is deterministically branched; predicted quantities are computed from public tensors before branching.

| Adapter/comparator | Correct / compared | Distinct decision states | Nonzero opportunities | Result |
|---|---:|---:|---:|---|
| Melody post flags | 152,611 / 152,611 | 47,314 | 24,753 | Pass |
| Direct preview + Violent Chord, target block+HP delta | 152,611 / 152,611 | 47,314 | 1,621 | Pass |
| Direct block + Song Path/Lullaby | 145,379 / 145,379 | 44,969 | 32 | Rare under guards; synthetic first/repeated/multitag cases |
| Tuning Fork counter transition | 3,729 / 3,729 | 1,148 | 1,290 matching plays | Pass |
| Nunchaku counter transition | 3,430 / 3,430 | 1,074 | 2,250 matching plays | Pass |
| Fixed-target arrows | 92,101 / 92,101 | 38,282 | 11,813 | Pass |
| Nunchaku energy | 3,430 / 3,430 | 1,074 | 251 | Pass |
| Pen Nib counter transition | 3,307 / 3,333 | 1,125 | 2,129 matching plays | Masked |
| Natural next-start Hidden Roots stack delta | 122,974 / 123,011 | 123,011 | 19,215 pre-boundary presences | Diagnostic only; masked |
| Natural next-start Archery stack delta | 122,848 / 123,011 | 123,011 | 2,073 pre-boundary presences | Diagnostic only; masked |

Coverage after guards: melody/damage 33.02% of all legal plays; block 31.46%; arrow 19.93%. Before guards the denominator is 462,093 legal plays. Conservative guards exclude unknown bodies, nested plays, prompts, enchantments/afflictions, enemy reactive/cap/death powers, ambiguous saturation and possible lethal damage. VC survival includes its AoE; arrows also require no Quietus/Yah ambiguity. Block comparator additionally excludes Daughter of the Wind, Intimidating Helmet, Fan, Tuning Fork and Twine. Earlier failing comparisons remain in scratch/dev-1.json and dev-2.json; no golden values were replaced.

The first broad comparison found Daughter of the Wind's +1 block on attacks and Forgotten Soul's random exhaust damage, leading to explicit pre-action exclusions. Expanding to 128 games found Intimidating Helmet's +4 before a ≥2-energy play, also excluded. Tuning Fork's threshold is 10 skills; the stage-1 implication of 3 was corrected from both source and v7.

Holdout, arrow, test and benchmark results are appended below after final gating.

## Masked and unverified scope

Motif/Lost Lute, Symphony acquisition/smith transitions, ready relic output amounts other than Nunchaku and boundary families require their own completed oracle gate. Formulas and synthetic checks alone do not make them shipping exact. Pen Nib remains masked after observed counter mismatches. Lullaby is included only through the combined block oracle; its rare nonzero count is reported together with Song Path. Twine, Explosive Arrows, reactive enemy powers and all increment-4 listeners are excluded unless explicitly gated here. `complete_resolution` stays zero; per-target realized extra HP loss is not claimed.

Without a source-tagged ledger, observation deltas cannot isolate direct/listener attribution, requested versus realized draw/creation, suppression of callbacks at terminal states, boundary ordering between multiple sources, or nested autoplay descendants. Natural next-turn mismatches are recorded as such, not relabeled rule bugs or a passing oracle.

## Simulator backlog (one later library rebuild)

- Optional aligned public listener state for the missing Shuriken/Kunai/Fan/Letter Opener/Kusarigama remainder; current Active status only establishes one remaining.
- Optional public tooltip fields for Panache raw potency, Sloth limit, Toric block amount, Ennui Sadness count; UI amount is not a universal potency.
- Approved public-history flags such as Yah fired / Centennial Puzzle used; otherwise unknown.
- Public pending-play stage and play-pile multiset for prompt/nested melody and all-pile counts.
- Optional visible offer-instance variables for permanent modifications and smith previews.
- Test-only source/stage/property event collector for damage/block/draw/creation commands and terminal suppression.

No hidden RNG, draw order, future random target, private arrow destroy marker or hidden source instance should be exposed. No such state is read by v4. CPU timing is a local diagnostic; the 3% total-update A100 budget still requires the orchestrator's interleaved forward/backward measurements.

## Local verification and cost setup

The requested targeted trainer regression run passed **192 tests**, with one skip and one warning; the whole trainer suite was not run. The launcher Python suite passed **71 tests** and the shell-chain suite passed **141 checks**, including v4 with v3=0 and v3=1, missing CUDA assertions, and old-bundle refusal.

`inputs_v4_check.py equal` checks logits, value, every auxiliary head and argmax on identical real batches. `timing` accepts an NPZ of real observations, times the derived computation alone, and times off/on forwards over a 2,048-state sample in memory-bounded chunks. It prints absolute seconds and ratios. Chunk size is reported, not hidden as a single giant forward. Missing v3-only buffers may be zero-filled for timing only, never equality.

The sandbox denies `ps` and reopening `/dev/stderr`. The supplied heavy-command wrapper is still used, with a scratch PATH adapter reading only PID/PPID/RSS through libproc so its unchanged memory watchdog works. The launcher’s dry-run pass-through now writes fd 2 directly. No live cloud command was run.

CPU measurement (2 threads, 2,048 real probe states, chunk 64, three repetitions):
off 3.768093 s, on 4.101004 s, **on/off 1.08835**. Derived-only
0.037216 s, **derived/off 0.00988**. This exceeds a 3% CPU-forward increase;
it does not establish the A100 total-update gate. Do not assume the A100 gate has passed.

Additional masked-family evidence: Symphony grouped amount matches 5/5 eligible real
probe-state targets (separate dataset; no acquisition/smith transition proof). Motif
matches 94/94 candidates from 23 distinct development states, 14 nonzero, below the
required real-state gate. Shuriken/Kunai direct deltas were contaminated by Tender
at displayed count zero; no ready-effect values are enabled for those families.

## Held-out ab-09 (opened only after the development gates)

512/512 terminal replay hashes match. 186,080 decisions and 465,078 legal PlayCard candidates. No guard was tuned on this set. The pre-holdout frozen manifest and outcomes are preserved in `scratch/holdout.json`.

| Comparator | Correct / compared | Distinct states | Nonzero | Shipping result |
|---|---:|---:|---:|---|
| Melody | 153,726 / 153,726 | 47,205 | 25,849 | Enabled |
| Arrow | 90,228 / 90,228 | 37,374 | 11,314 | Enabled |
| Combined direct + VC damage | 153,725 / 153,726 | 47,205 | 2,063 | VC masked after holdout |
| Combined Song Path/Lullaby block | 146,629 / 146,629 | 44,928 | 952 | Enabled |
| Song Path present | 8,662 / 8,662 | 2,900 | 931 | Enabled |
| Lullaby present | 2,505 / 2,505 | 809 | 21 | Enabled, rare nonzero under guards + synthetic edge cases |
| Tuning Fork counter | 3,505 / 3,505 | 1,080 | 1,339 matching plays | Enabled |
| Nunchaku counter/energy | 3,013 / 3,013 | 939 | 1,878 matching / 182 energy procs | Enabled; development has 1,074 states |
| Pen Nib counter | 3,114 / 3,150 | 1,017 | 2,011 matching plays | Remains masked |

Holdout coverage: melody 33.05%, arrow 19.40%, combined block 31.53% of legal plays. One damage mismatch is seed E1A10FA164, decision 261, Wah Blast: preview-based combined prediction 42, observed block+HP delta 38, with Tender and mutable Strength, no active VC. Because a source ledger cannot distinguish direct-preview drift from listener attribution, the entire VC output is conservatively masked. The passing melody and arrow families are not widened or re-tuned. Shuriken/Kunai output amounts remain masked despite readiness columns: their combined stack-delta comparators are confounded by Tender/Rainbow Ring and have not passed a standalone effect gate.

Final support: melody, Song Path/Lullaby block, public distances except Pen Nib, Nunchaku requested energy, fixed-target nonlethal arrows. VC, Motif, Lost Lute, offer values, boundary values, other ready effect amounts, Twine/Explosive and unsupported descendants are zero with incomplete bits. The offer and boundary code is present for future isolated validation; enabling a failed family is an explicit feature-distribution change, not a resume-time environment toggle.

Final post-holdout tests: the requested regression group ran 195 passing tests,
one skip, one warning, and one new test assertion used an incorrect monitor-key
name. Correcting that assertion (keys are `inputs.<outlet>.active_frac`) gave
**27/27 v4 tests passing**. No existing golden value changed.

Final-plan conversion was rerun after the VC mask. Both source files again pass
bit equality on all 1,904 real decisions, eight phases, at batch chunk 32:
`equal-final-no-v3.json` and `equal-final-v3.json`. New parameters: 88,320.
Checkpoints and evidence are under the task's ignored scratch directory, never Git.

Consolidated final regression run: **197 passed, 1 skipped, 1 warning** across
v4, v3, v3-derived, v2, Fool, effect-model, resume-compatibility and model-smoke tests.
The final focused v4 run additionally covers rare Lullaby/Motif/Lost Lute formulas;
these synthetic cases do not unmask families that lack their real-data gate.

Final repeat after VC masking, same 2,048 real states / chunk 64 / two threads /
three repetitions: off 4.120057 s, on 4.174563 s, **ratio 1.01323**;
derived-only 0.037638 s, **derived/off 0.00914**. The earlier 1.08835 ratio is
retained above to show local timing variability. Neither run substitutes for
the A100 forward/backward total-update budget check.

The frozen manifest embeds separate development/holdout oracle numerators and
whether source-ledger attribution exists (false). `fired_effects` counts Song
Path and Lullaby separately even when both grant block on one play. Final focused
verification after the metadata and diagnostic-count changes: 27 passed.
