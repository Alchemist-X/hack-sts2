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
| End/start rows | Conditional amounts from an owned listener when ending the turn now | Enabled rows and their guards appear in the stage-3 table below |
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

## Stage 3 enabled support

Frozen support revision `stage3-r1` covers offer values, Hidden Roots, Archery, next-turn energy, Plating, Orichalcum and Storyteller. Motif requested/realized draws and next-turn draw use `stage3-r2`. Melody and VC receive `stage3-r3`, retaining the Wah Blast/Thumbscrew correction and masking Serpent Form play resolution. Existing stage-2 plans retain their previous hit-count behavior.

| Enabled family | Observable and supported scope |
| --- | --- |
| Violent Chord | Fresh Wah with active power, all supported legal candidates, combined direct and extra damage against every living enemy’s block + HP delta. |
| Symphony offers | Reward, shop, smith macro and upgrade-prompt rows. Current-deck and acquisition counts are explicit. Smith keeps the same count and supplies the upgraded amount. |
| Motif | Requested draws for fresh symbols. Realized draws use shared room and pile supply, No Draw/Fiddle suppression, and a guard for secondary draw/autoplay listeners including Iron Club. |
| Hidden Roots and Archery | Conditional next-start Stretch/Aim deltas. Exclude autoplay/creation chains and marked cards. Aim additionally excludes Whittling Knife. |
| EnergyNextTurn and Radiance | Conditional next-start energy against visible max energy plus the enabled source requests. Radiance contributes one regardless of remaining duration. |
| DrawCardsNextTurn, Clarity and Mind Rot | Requested draw modifiers. Verify the resulting next-start hand size with the base draw, room, pile supply and Ethereal removal. Mind Rot must follow the additive modifiers in public power order. Exclude enemy card/status/debuff intents, returns-to-hand, retained hands and secondary draws including Joss Paper. |
| Plating and Orichalcum | EOT block, checked through HP arithmetic when incoming attacks exceed all projected block and the player survives. Exclude pets, damage modifiers, extra turns, retaliation, other block/heal sources and EOT damage. |
| Storyteller | EOT Aim 3, checked jointly with any Archery gain at the next start under the Aim guard. |

Next-start rows project ending the turn immediately and are conditional on reaching the boundary. The oracle records terminal/non-next-turn branches separately. Per-source requested-draw rows keep their complete bit zero. `boundary_total` sums enabled source rows and keeps complete zero because additional boundary listeners remain masked. Boundary realized-draw columns stay zero.

| Masked family or column | Reason |
| --- | --- |
| Serpent Form play resolution | Additional random damage can end combat before the post-play melody observation. All play-resolution values are masked while it is active. |
| Lost Lute | Nested descendants require a source-tagged callback ledger. |
| Pen Nib distance | The stage-2 counter transition comparator failed. |
| Other ready relic output amounts | Individual output gates remain incomplete. Nunchaku energy and the established distance/readiness fields continue to ship. |
| Twine and Explosive Arrows | Independent output-attribution gates remain incomplete. |
| Other boundary listeners | Ritual, Tune, Mythic Form, BlockNextTurn, Ennui and Toric Toughness remain zero. |
| Boundary realized draw, total completeness, complete_resolution, per-target HP attribution | Shared realization and a complete listener ledger remain unavailable. |

## Stage 3 data and independent gates

Each set contains 512 games. ab-08, ab-09 and H4 are development data. The H2 summary format was inspected during input-loader development, and H2 decision-state replay began after the first guard freeze. The original H2 report is preserved. H2 identified Iron Club’s extra on-play draw and Joss Paper’s EOT draw, so those two guards changed and H3 was opened for independent confirmation. H3 was first replayed after the second guard freeze. The revised Motif and next-turn-draw gates use H3. The other families use H2.

| Set | Decisions | Legal plays | Matching final hashes |
| --- | --- | --- | --- |
| ab-08 | 184,630 | 462,093 | 512/512 |
| ab-09 | 186,080 | 465,078 | 512/512 |
| H4 | 160,751 | 408,757 | 512/512 |
| H2 r1 | 175,483 | 431,607 | 512/512 |
| H3 r2 | 178,249 | 438,150 | 512/512 |

| Comparator | ab-08 | ab-09 | H4 | H2 r1 | H3 r2 |
| --- | --- | --- | --- | --- | --- |
| Melody | 152,611/152,611 | 153,726/153,726 | 138,678/138,678 | 154,114/154,114 | 147,362/147,363 |
| Combined direct-damage comparator | 152,611/152,611 | 153,720/153,720 | 138,678/138,678 | 154,114/154,114 | 147,349/147,363 |
| Active VC + fresh Wah | 1,621/1,621 | 2,063/2,063 | 986/986 | 1,082/1,082 | 1,042/1,042 |
| Symphony unmodified hand_dmg | 164/164 | 172/172 | 110/110 | 157/157 | 136/136 |
| Deck count at reward → first fight | 1,817/1,817 | 1,383/1,383 | 1,492/1,492 | 1,678/1,678 | 1,356/1,356 |
| Deck count at shop → first fight | 553/553 | 568/568 | 482/482 | 553/553 | 431/431 |
| Deck count at smith → first fight | 3,520/3,520 | 3,501/3,501 | 3,041/3,041 | 3,389/3,389 | 3,404/3,404 |
| Taken Symphony count | 4/4 | 4/4 | 4/4 | 4/4 | 3/3 |
| Taken Symphony damage | 4/4 | 4/4 | 4/4 | 4/4 | 3/3 |
| Guarded Stretch channel | 82,847/82,847 | 84,020/84,020 | 77,210/77,210 | 83,356/83,356 | 83,573/83,573 |
| Guarded Aim channel, Archery + Storyteller | 82,431/82,431 | 83,382/83,382 | 76,951/76,951 | 82,713/82,713 | 82,979/82,979 |
| Generic next-start energy baseline | 17,461/17,461 | 17,088/17,088 | 15,432/15,432 | 17,845/17,845 | 17,526/17,537 |
| EnergyNextTurn present | 722/722 | 642/642 | 1,066/1,066 | 1,111/1,111 | 965/965 |
| Radiance present | 61/61 | 60/60 | 10/10 | 53/53 | 53/53 |
| First-next-turn hand size | 11,262/11,262 | 12,491/12,491 | 13,373/13,373 | 13,008/13,012 | 11,340/11,340 |
| Plating HP arithmetic | 184/184 | 167/167 | 137/137 | 246/246 | 183/183 |
| Orichalcum HP arithmetic | 45/45 | 48/48 | 47/47 | 57/57 | 42/42 |
| Storyteller present | 677/677 | 917/917 | 209/209 | 771/771 | 708/708 |
| Motif requested, uncensored occupancy | 721/721 | 4,620/4,620 | 9,708/9,708 | 1,054/1,058 | 1,262/1,262 |
| Motif realized occupancy | 722/722 | 4,624/4,624 | 9,727/9,727 | 1,067/1,071 | 1,262/1,262 |

Counts above are compared candidates, target previews or transition pairs as indicated. Every damage comparison checks the vector across all living enemies. Offer-to-fight counts include repeated pre-fight decisions. Requested Motif comparisons require enough hand room and supply to expose the complete requested count. The realized comparator additionally covers capped and suppressed draws.

| Non-zero source opportunities | ab-08 | ab-09 | H4 | H2 r1 | H3 r2 |
| --- | --- | --- | --- | --- | --- |
| VC fresh Wah | 1,621 | 2,063 | 986 | 1,082 | 1,042 |
| Hidden Roots | 5,398 | 8,326 | 6,554 | 5,183 | 6,579 |
| Archery | 201 | 2,328 | 642 | 347 | 504 |
| EnergyNextTurn | 722 | 642 | 1,066 | 1,111 | 965 |
| Radiance | 61 | 60 | 10 | 53 | 53 |
| DrawCardsNextTurn | 246 | 248 | 263 | 345 | 287 |
| Clarity | 29 | 18 | 10 | 26 | 22 |
| Mind Rot | 117 | 100 | 189 | 97 | 116 |
| Plating | 184 | 167 | 137 | 246 | 183 |
| Orichalcum | 45 | 48 | 47 | 57 | 42 |
| Storyteller | 677 | 917 | 209 | 771 | 708 |
| Motif requested | 162 | 840 | 1,724 | 240 | 252 |
| Motif realized | 163 | 844 | 1,743 | 244 | 252 |

Plating and Orichalcum comparisons require measurable overflow HP loss. Orichalcum has fewer than 100 eligible held-out opportunities, supplemented by synthetic zero-block, shared Plating/Orichalcum, saturated-block and pet-exclusion cases. Acquisition comparisons have four eligible first later unmodified observations on H2. Permanent deck edits, startup generation, intervening unaudited card bodies and potion/creation chains exclude the other acquisitions. Each exclusion is tracked from visible history.

### Diagnosed mismatches

- The former ab-09 damage miss is seed `E1A10FA164`, floor 29, turn 2, decision 261, candidate 0, Wah Blast+, AllEnemies, against Hunter Killer in enemy slot 0. The enemy had 71 HP, zero block and one Impaled arrow with hit counter 1. Strength −1 made the base per-hit amount 18 − 1 = 17. Serrated Arrows 25% made the visible first-hit preview floor(17 × 1.25) = 21. The first hit dislodged the last arrow, so the second dealt 17. HP fell 71 → 33, a delta of 38. Multiplying the preview by two predicted 42. Tender reduced Strength after the completed play. The pre-action VC amount was zero. The new direct comparator excludes Serrated plays when `counter + 3*(arrows-1) < hits` for any target. VC uses the same pre-action damage guard.

- H4 also exposed Wah Blast+ with Thumbscrew, seed `E1A10FA018`, floor 33, decision 352. The conditional two-hit attack receives a third hit. The old comparator predicted 36 and observed 54. The revised hit count is gated by the frozen melody revision.

- The original ab-08 diagnostics reproduce Stretch 122,974/123,011 and Aim 122,848/123,011. All 37 Stretch misses contain Simpleton (34) or Mayhem (3). All 163 Aim misses contain Whittling Knife (121), Simpleton (30) or Mayhem (12). Whittling Knife grants Aim after shuffling. The pre-action guards exclude these sources and pass the natural-next-start comparisons.

- H2 r1 has four Motif occupancy misses at seed `E1A10FA219`, decision 438, across Wah Touch, Strike, Defend and Wah Ki. Iron Club supplied one extra draw at its four-play threshold. Motif’s own requested counts were 1, 0, 0 and 2. The observed occupancy gains were 2, 1, 1 and 3. Revision r2 excludes Iron Club for the Motif adapter.

- H2 r1 has four next-start hand-size misses at seed `E1A10FA370`, decisions 91–94. Joss Paper’s EOT exhaust threshold drew a card after the hand flush, leaving six cards at the next decision. Revision r2 excludes Joss Paper for next-turn draw. The original H2 failures remain in the table and evidence files.

H3 additionally exposed 14 generic direct-comparator mismatches and one terminal melody mismatch under Serpent Form, all at seed `E1A10FA249`, decisions 320–327. The source applies four random unpowered damage after every card. Its terminal hit cleared the melody bar. Revision r3 masks these play-resolution candidates. VC and Motif amounts are zero for all 14 candidates. A production recheck confirms that their independent active-family denominators are unchanged. H2 has zero candidates affected by this mask. The original H3 generic comparator numbers above remain the pre-mask evidence.

EnergyNextTurn and Radiance amounts are zero in H3’s 11 generic energy-baseline misses. The source-present energy gates pass 965/965 and 53/53 on H3. The enabled source rows expose their contributions, and total completeness remains zero.

### Symphony offer values

| Set | All valued rows | Reward | Shop | Smith | Acquisition min / median / mean / max |
| --- | --- | --- | --- | --- | --- |
| ab-08 | 267 | 114 | 7 | 146 | 18 / 30 / 33.80 / 82 |
| ab-09 | 244 | 96 | 11 | 137 | 14 / 30 / 34.64 / 66 |
| H4 | 183 | 68 | 4 | 111 | 18 / 32 / 37.36 / 102 |
| H2 r1 | 229 | 97 | 6 | 126 | 18 / 34 / 34.35 / 82 |
| H3 r2 | 234 | 99 | 5 | 130 | 18 / 30 / 34.79 / 90 |

H2 acquisition damage has median 34 and mean 34.35. Two of 103 valued reward/shop rows reach at least 70. Rows include repeated visits to the same offer. Smith rows use the owned-card count and expose the upgraded damage separately. Histogram counts for every integer value and context are preserved in the JSON reports. The two original traces contain 143 reward acquisitions of Symphony, with additional shop acquisitions tracked by the new entry-point adapter.

## Stage 3 coverage

Coverage uses the stage-2 guards plus Serrated expiry and Serpent Form masks. The denominator is every legal PlayCard candidate. The following costs are sequential exclusions in the displayed order. Overlapping exclusion counts are also retained in each report.

| Guard | ab-08 | ab-09 | H4 | H2 r1 | H3 r2 |
| --- | --- | --- | --- | --- | --- |
| Unaudited card body | 96,761 | 99,306 | 72,256 | 79,657 | 96,424 |
| Card enchantment/affliction | 11,284 | 10,254 | 8,417 | 10,661 | 8,579 |
| Opaque player chain | 3,068 | 8,048 | 6,817 | 2,628 | 5,692 |
| Enemy power outside allowlist | 166,688 | 165,219 | 156,382 | 156,393 | 153,946 |
| Table saturation | 0 | 0 | 0 | 0 | 0 |
| Reactive/nested relic | 14,839 | 12,255 | 10,974 | 12,406 | 11,079 |
| Possible lethal damage | 16,139 | 15,896 | 15,114 | 15,460 | 14,893 |
| Lost Lute | 703 | 374 | 119 | 288 | 174 |
| Serpent Form mask | 0 | 0 | 0 | 0 | 14 |

| Coverage | ab-08 | ab-09 | H4 | H2 r1 | H3 r2 |
| --- | --- | --- | --- | --- | --- |
| Melody | 152,611 / 462,093 (33.03%) | 153,726 / 465,078 (33.05%) | 138,678 / 408,757 (33.93%) | 154,114 / 431,607 (35.71%) | 147,349 / 438,150 (33.63%) |
| Direct + listener damage subset | 152,611 / 462,093 (33.03%) | 153,720 / 465,078 (33.05%) | 138,678 / 408,757 (33.93%) | 154,114 / 431,607 (35.71%) | 147,349 / 438,150 (33.63%) |

Serrated expiry adds a damage-only exclusion of six ab-09 candidates. It leaves the melody output eligibility intact. The remaining coverage limits follow the audited body, enemy-power, nested-effect and survival boundaries. Per-target HP-complete remains zero.

## Stage 3 verification

The targeted trainer regression group passed 207 tests, with one skip and one warning. The final focused v4 run passed 36 tests. Launcher Python tests passed 71 tests. Both newly converted start checkpoints pass bit equality for logits, value and every auxiliary head on 1,904 real decisions across eight phases. CLI help was exercised through `transplant-v4 --help`.

The CPU benchmark used 2,048 real states, chunk 64, two threads and three repetitions. Off forward took 4.268455 s, on forward 4.515020 s, giving on/off 1.057764. Derived-only computation took 0.065218 s, or 1.5279% of the off forward. The A100 total-update performance gate requires the orchestrator’s measurement.

The final process audit used libproc and KERN_PROCARGS2 because the sandbox blocks native `ps`. Task-launched oracle, test, conversion and benchmark jobs have exited. Stub count is zero. Parent/tool infrastructure PIDs are 27293, 27294 and 27556. The complete command vectors and audit are saved under `ROOT/night/v4/scratch/stage3-process-audit.json`.

Frozen manifests embed the independent report-set mapping and per-set gate numerators/denominators. Detailed evidence paths and the final audit are recorded in `ROOT/night/v4/STEP-4.md`. The original stage-2 measurements below remain historical evidence.

## Stage 2 evidence archive

### Measured development agreement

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

### Masked and unverified scope

Motif/Lost Lute, Symphony acquisition/smith transitions, ready relic output amounts other than Nunchaku and boundary families require their own completed oracle gate. Formulas and synthetic checks alone do not make them shipping exact. Pen Nib remains masked after observed counter mismatches. Lullaby is included only through the combined block oracle; its rare nonzero count is reported together with Song Path. Twine, Explosive Arrows, reactive enemy powers and all increment-4 listeners are excluded unless explicitly gated here. `complete_resolution` stays zero; per-target realized extra HP loss is not claimed.

Without a source-tagged ledger, observation deltas cannot isolate direct/listener attribution, requested versus realized draw/creation, suppression of callbacks at terminal states, boundary ordering between multiple sources, or nested autoplay descendants. Natural next-turn mismatches are recorded as such, not relabeled rule bugs or a passing oracle.

### Simulator backlog (one later library rebuild)

- Optional aligned public listener state for the missing Shuriken/Kunai/Fan/Letter Opener/Kusarigama remainder; current Active status only establishes one remaining.
- Optional public tooltip fields for Panache raw potency, Sloth limit, Toric block amount, Ennui Sadness count; UI amount is not a universal potency.
- Approved public-history flags such as Yah fired / Centennial Puzzle used; otherwise unknown.
- Public pending-play stage and play-pile multiset for prompt/nested melody and all-pile counts.
- Optional visible offer-instance variables for permanent modifications and smith previews.
- Test-only source/stage/property event collector for damage/block/draw/creation commands and terminal suppression.

No hidden RNG, draw order, future random target, private arrow destroy marker or hidden source instance should be exposed. No such state is read by v4. CPU timing is a local diagnostic; the 3% total-update A100 budget still requires the orchestrator's interleaved forward/backward measurements.

### Local verification and cost setup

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

### Held-out ab-09 (opened only after the development gates)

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
