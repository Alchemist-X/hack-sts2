# The Fool as a training target: readiness (2026-11-14)

Branch `integ/v0113-fool` (not pushed) is **the trunk for Fool training**. It merges `fool/int` (the Fool ported into
the v0.113.0 simulator) into `integ/v0113-all` (the model work: inputs v2, effect descriptors, training monitor), adds
what a Fool training run needs, and merges `fool/replay` (both of the user's recorded Fool runs replay decision by
decision; one rule fix for every character on v0.113.0). Every number below was measured on the final code
(merge ad0f7bd + the two test commits after it), CPU, this Mac, under the memory guard.

## In plain words

- **The trainer can train on the Fool.** One branch holds the Fool simulator and the newest model. The model has an
  optional input set for the Fool (`--inputs-fool`): arrows (ready, away in enemies, destroyed), the melody symbols lit
  this turn, Encore and Mythic Form, arrows stuck in each enemy and its hit counter, the hit count and calculated number
  shown on each hand card, and each card's tags (Strike, Shoot, Wah, Cho, Ki, ...). The Silent model converts to read
  them without changing a single output (`sts2train transplant-fool`), so training starts from it.
- **The simulator plays the Fool like the game.** Both recorded Fool runs (62HT28MSUWTR, A0, won; E7CN98EFUTH6, A1,
  died on Act 2 floor 18) replay decision by decision from their seed to their recorded end: 625 of 625 compared
  decisions agree. This found one real bug, valid for every character on v0.113.0: taking a treasure relic drew one
  random number too few. It is fixed; all v0.113.0 numbers here are on the fixed rules.
- **The effect descriptors understand the Fool** (descriptor version 6). An independent audit of 90 sampled items of
  the 702 a Fool run can meet found 4 wrong rows (Stretch, Quietus's power, Show Off, Pocketwatch) where the author of
  version 5 had reported 0. Version 6 fixes each by a general rule and closes most of the Fool's incomplete patterns:
  the sample now judges 75 right, 15 incomplete, 0 wrong (before: 65 / 21 / 4), the whole set 578 / 124 / 0. The
  after-counts are the judgement of the rules' author, not a second independent audit.
- **Nothing old changed by accident.** The converted student plays the 128 Silent development games exactly like the
  unconverted one on all three rule settings (old rules, new rules with the Fool locked, new rules default), and the
  unconverted one exactly like the reference runs. The observation buffers that existed before the Fool are
  byte-identical for non-Fool play (pinned digest on v0.111.0 rules, equal before and after the Fool encoder work).
  These plays were measured with the version-5 descriptor tables; with version 6 the converted student's outputs
  are bit-equal to the unconverted one on 1,388 real decisions, but the 128-game replays, the baselines and the CPU
  training smoke below were not re-run.
- **Fool baselines.** A random policy reaches mean progress 0.103 (A0) / 0.076 (A10). The Silent student, which has
  never seen a Fool card, reaches 0.366 (A0) / 0.262 (A10), 0 wins: it gets to the Act 1 boss in 105 of 128 A0 games
  (HP 77 % on entry) but beats it in only 33 (31 %), and wins no Act 2 boss (0 of 16).
- **The training loop works with everything on.** A short CPU run on the Fool from the converted student, with all
  input sets, the full monitor, an in-training evaluation on the Fool A0 set every 2 updates and alerts, ran three
  sessions (each resumed from the previous one's checkpoint) with finite losses. Its last evaluation was 0.4069
  (+0.041 paired against the start, 95 % [+0.013, +0.069] after only 6 small updates; not a training result).
- **What is not proven:** GPU training (CPU only here), any training longer than 6 updates, the Fool's arrow slots
  against the game (the recordings do not hold them), Ascension above 1 against the game, and an independent
  re-check of the version-6 descriptor judgement.

## Fool training run on a GPU machine (exact commands)

From the Silent student `student-k20-u4440.pt` (not committed; copy it to the machine). The simulator library must be
built from this branch (`dotnet build sim/Sts2Sim.sln -c Release`) and the trainer venv synced
(`uv sync --project sim/tools/train`).

```bash
T=sim/tools/train/.venv/bin/sts2train
RUN=runs/fool-a0-01
mkdir -p $RUN/checkpoints
$T transplant-inputs  student-k20-u4440.pt --out s-v2.pt       # model inputs v2 (zero outlets)
$T transplant-effects s-v2.pt  --out s-v2e.pt                  # effect descriptors, this library's v6 tables
$T transplant-fool    s-v2e.pt --out $RUN/checkpoints/ckpt-0004440.pt   # inputs for the Fool (4 zero outlets)

# reference evaluation of the start point (the paired baseline of the eval_regression alert)
$T eval --seedset fool-a0-dev-s128 --checkpoint $RUN/checkpoints/ckpt-0004440.pt --out $RUN/../fool-a0-u4440 \
    --device cuda --loop-breaker off --macros all --policy greedy

$T train --resume auto --out $RUN --device cuda \
    --characters FOOL --ascension 0 \
    --inputs-v2 --inputs-effects --inputs-fool \
    --diag-all \
    --eval-every 50 --eval-seedset fool-a0-dev-s128 --loop-breaker off \
    --eval-at-every 200 --eval-at-seedset fool-a10-dev-s128 --eval-at-modes greedy-off \
    --alert-baseline-eval $RUN/../fool-a0-u4440 --alert-cmd "tee -a $RUN/alert-cmd.jsonl" \
    --lr LR --envs N --rollout R --minibatch M [--minutes MIN | --max-updates U]
```

Read before launching:
- **A resumed checkpoint brings the student's last run configuration.** Without overrides the run would use the k20
  run's final values: `lr` 1.25e-05, `--no-best`, the periodic loop breaker on, and fixed-endpoint evaluations every
  100 updates on `silent-a10-dev-v1` (all seen in the CPU smoke). Pass `--lr`, `--envs`, `--rollout`, `--minibatch`,
  `--eval-at-every`, `--eval-at-seedset` and `--loop-breaker` explicitly; `--best` undoes `--no-best` if wanted.
- `--alert-cmd` is an argument list, not a shell command (no `;`, `>>`, pipes): `tee -a FILE` works, a shell string
  fails with "alert-cmd exited 1" in the log.
- The input flags travel in the checkpoint (`arch`: `inputs_v2`, `inputs_effects`, `inputs_fool`); passing them again is
  allowed, dropping them is refused ("a resume cannot change the architecture"). Resuming a checkpoint without the Fool
  inputs with `--inputs-fool` is refused with a pointer to `transplant-fool`.
- A fresh model instead of the student: `--inputs-v2 --inputs-effects --inputs-fool --preset ...` (any combination;
  all off = the old model op for op).
- Rules: v0.113.0 is the default (the Fool exists only there); the default profile has the Fool unlocked.
  `STS2_FOOL_LOCKED=1` and `STS2_GAME_VERSION=0.111.0` are regression switches only; never set them for Fool training.
- Standalone evaluation (as for the baselines below): `$T eval --seedset fool-a0-dev-s128 --checkpoint CK --out OUT
  --threads 5 --device cpu --loop-breaker off --macros all --policy greedy` (the same for `fool-a10-dev-s128`).
- Monitor: on by default; `--diag-all` adds every group. The "use of new inputs" group lists `fool_arrows`,
  `fool_enemy`, `fool_hand`, `fool_tags` next to the v2 and effect outlets (weight norm, output ratio, active share,
  ablation KL, value change; update sizes per outlet).
- `--overlap double` is refused with the Fool inputs (as with v2: the lane rollout copies the version-1 buffers only).
- Descriptor tables: `sim/tools/effects/out/v0.113.0` (version 6, 496 columns). A checkpoint keeps its own tables;
  `sts2train refresh-effects CK --out NEW [--new-layout]` replaces them (v4 or v5 -> v6 needs `--new-layout`, which
  zeroes the effect outlets; a checkpoint converted before version 6 should be converted again from the student).
- Not run on a GPU here: the commands above are the CPU-verified ones with `--device cuda`; the eval-at path on a Fool
  set was not run (it uses the same seed-set loader as `--eval-seedset`, which was).

## The model inputs for the Fool

| Input (buffer) | Where it enters | Outlet (bias-free, zero-initialised) | Features |
| --- | --- | --- | --- |
| `arrows` [10] | first pre-activation of the global (player / state) token encoder | `fool_arrows` 11 x d | symlog of slots, retrieved, away, destroyed, melody_wah / cho / ki / n, encore_plays_left, mythic_form_upgraded; "has arrow slots" |
| `enemy_arrows` [6, 2] | first pre-activation of each enemy token | `fool_enemy` 3 x d | symlog of impaled arrows and hit counter; "impaled" |
| `hand_calc` [10, 3] | first pre-activation of each hand card | `fool_hand` 11 x d | symlog of hits_preview and calc_value, `var_emb(calc_var_id)` (8), "has a calculated var" |
| `card_tags` (static table) | residual on the card table (every card-id read: hand, piles, deck, rewards, shop, prompts, candidates) | `fool_tags` 16 x 48 | the tag bits (CardTag order: Strike, Defend, Minion, OstyAttack, Shiv, Wah, Cho, Ki, Shoot) |

The tag table is not in the state dict: the model reads the table of the library it runs on (like the static card table
of inputs v2); `check_spec_compat` refuses a Fool model whose checkpoint spec lacks the Fool buffers, the tag table or
the CardTag members, and reports changed tag rows as "other differences". On the student (d = 384) the Fool inputs add
10,368 parameters (4 tensors): 20,264,336 -> 20,274,704.

## Effect descriptors for the Fool (descriptor version 5)

`sim/tools/effects/rules_fool.py` (rules over the text's sentences and the def's tags; same principles as before: never
state something false, unknown markers instead of guesses, rules not per-item patches, only what the player sees).
Appended, nothing renumbered: triggers `arrow_shot`, `impale`, `dislodge`, `melody_gained`; effects `shoot` (the attack
fires a Retrieved Arrow and impales), `dislodge`, `arrow_slot`, `gain_melody`, `extra_hits`, `aim_mod`; conditions
`has_arrow`, `enemy_impaled`, `has_melody` (filter wah / cho / ki), `dislodges_arrow`, `all_melodies`,
`first_play_this_turn`; card filters `shoot`, `wah`, `cho`, `ki`, `tarot`; counts `melodies`,
`sadness_created_this_combat`; family `aim`. The melody tag rule: a card whose def declares Wah / Cho / Ki lights that
Melody when it is the first such card played this turn. Layout: the 460 v4 columns unchanged + 17 summary columns.

Rows that changed (against the merge): only Fool content in the old columns (63 cards, 7 relics, 2 potions, 13 powers,
FERTILIZER included) plus 5 non-Fool cards improved by two general rules on both rule versions: FIEND_FIRE, FLAK_CANNON,
SECOND_WIND, STOKE now count `cards_exhausted`, and PERFECTED_STRIKE's flat +2/3 (false: it is per card containing
"Strike") becomes an unknown per-card count. The v0.111.0 tables keep every old column; the new columns are zero.

### Judgement (strict standard; the rules' author judged them: no independent audit)

Review set: `review_set.py --version v0.113.0 --character FOOL` (`sim/tools/effects/review/review_set_fool.json`):
Fool pool (84 single-player cards), colorless, event, curse and status cards, the 22 tarots and the cards members
create; shared, event, fallback and Fool relics; every potion; the powers members and act monsters apply.
178 items were judged fresh on the v5 tables (every Fool item, every row that changed, every row that differs between
v0.111.0 and v0.113.0, every item without a Silent judgement); the other 524 inherit the Silent strict v4 verdict (their
row is the same on both versions).

| kind | items | right | incomplete | wrong |
| --- | ---: | ---: | ---: | ---: |
| cards | 229 | 197 | 32 | 0 |
| relics | 274 | 222 | 52 | 0 |
| potions | 67 | 60 | 7 | 0 |
| powers | 132 | 96 | 36 | 0 |

The first fresh pass found 15 wrong (DISLIKE_YOU, FLORESCENCE, GROWTH, KI_VERSE, QUIETUS, SERRATED_ARROWS,
TRICK_SHOT, WAH_HAMMER, WAH_SYMPHONY, BOTTLED_SONG, DISLIKE_YOU_POWER, KI_VERSE_POWER, QUIETUS_POWER,
SERRATED_ARROWS_POWER, LOST_LUTE_POWER); each was fixed by a rule and re-judged. Every incomplete item with what is
missing: `sim/tools/effects/review/REVIEW_FOOL.md` (data: `judgements_fool.json`).

### Descriptor version 6: the independent audit and its fixes

An independent auditor (`sim/tools/effects/review/audit_fool_2026-11-14.json`) judged 90 items drawn at random (50 of
the 149 Fool-specific items, 40 of the other 553) on their own: 65 right, 21 incomplete, **4 wrong**, against the 0 wrong
above. Wrong: Stretch's power ("gain Block" where the code says a Block modifier for the next card), Quietus's power
(its x Amount multiplier encoded like Aim's + Amount), Show Off (its growing Aim encoded as damage), Pocketwatch (a
card-play trigger where the relic is a next-turn draw modifier). Version 6 (`sim/tools/effects/rules_v6.py`; appended
only: effect `destroy_arrow`, amount kind `times_per_stack`, count `melody_cards_in_piles`, per-clause columns
`obj_card`, `choose_from`, `choose_from_upg`, one summary column; 477 -> 496 columns) fixes them by general rules:

1. a text clause never replaces a code modifier of a different kind unless its trigger is when the modifier acts (fixes
   Stretch and Pocketwatch; the other 39 text-gain / code-modifier pairs in the vocabulary are turn- or combat-start
   draws and energy and stay as they were);
2. a power whose multiplier hook returns its own Amount multiplies by its stacks (Quietus's power and Hang's power);
3. "permanently increase this card's X" must name damage, Block or a status (Show Off's Aim -> power_mod Aim), else an
   explicit unknown;
4. a text with no decoded clause gets an explicit unknown clause instead of a zero row (Beacon of Hope, Die For You;
   Judgement is now decoded: kill when the enemy has 30 or less HP).

Then the incomplete patterns, Fool items first: counts (Lost Lute and the "top card" plays, Cho Chorus's ALL, The
Lovers' and every "fill your Hand", Cho Ki's regained Stretch, Wah Symphony's melody cards), which card (Mourning Blow's
"this", Ecstasy's / Punch of Joy's Sadness as `obj_card`, Bottled Song's free cards), Ki Chant's and Toolbox's "choose 1
of N" (`choose_from`), Cho Firm's "gain Block an additional time", Quietus's destroyed Arrow. 44 rows of the v0.113.0
tables changed (22 of v0.111.0).

| judged | right | incomplete | wrong |
| --- | ---: | ---: | ---: |
| audit sample, v5 (the auditor) | 65 | 21 | 4 |
| audit sample, v6 (the rules' author) | 75 | 15 | 0 |
| Fool-specific 50: v5 -> v6 | 34 -> 42 | 13 -> 8 | 3 -> 0 |
| other 40: v5 -> v6 | 31 -> 33 | 8 -> 7 | 1 -> 0 |
| whole set 702: v5 (its author) -> v6 (the rules' author) | 575 -> 578 | 127 -> 124 | 0 -> 0 |

**The v6 numbers are my own judgement as the author of the v6 rules, with the auditor's strictness; nobody else has
checked them.** Only the 37 changed rows of the set were re-judged; 10 of them went right -> incomplete because the
auditor's strictness counts two gaps the v5 judge had accepted ("free to play this turn" names the created cards' types,
not the cards; "the top card" of the Draw Pile is not marked as the top). Still open (non-Fool, no rule yet): what a
restriction restricts (Sozu, No Block, Juzu Bracelet), Bread's "all other turns", Pael's Wing's sacrifice trigger, Crab
Rage's "ally", History Course's copy of the last Attack, and the incomplete rows the sample did not reach.

Checks on the v6 tables: generator tests 97 OK; version diff (old ids a prefix, same columns, every changed row
explained); trainer suite 479 passed, 1 skipped; the student converted with the v6 tables (transplant-inputs ->
transplant-effects -> transplant-fool) is bit-equal to the unconverted one on 699 Silent A10 and 689 Fool A0 real
decisions (11 decision types each, `scripts/analysis/effects_check.py equal`).

## Seed sets (frozen 2026-11-14)

| id (file) | games | seeds | sha256 |
| --- | ---: | --- | --- |
| `fool-a0-dev-v1` (`fool-a0-dev-s128.json`) | 128 | D1A0FO001..128, FOOL, A0 | bcb3228c9e498e126bf722ebadcdb8757cfb4f88ffaaeff990d9c32fa1b7a779 |
| `fool-a10-dev-v1` (`fool-a10-dev-s128.json`) | 128 | D1A10FO001..128, FOOL, A10 | 593b51d1b19c64ae469cebedc271632cc97a85f7a81bdfb486ca02cfc1ff69b7 |

Role `dev` (so training refuses / skips them, `isolation.HOLDOUT_ROLES`); disjoint, as seed texts and as 64-bit run
seeds, from all 1,176 seeds of the 10 existing sets and from each other. No blind set (the user's decision). `FOOL` was
added to the seed-set character lists (`sts2vec.protocol.CHARACTERS`, `sts2eval.seedsets.CHARACTERS`); the default
training mix (`ALL_CHARACTERS`) is unchanged.

## Baselines on the final code (fixed rules; CPU, greedy, loop breaker off, macros all)

Mean progress with a 95 % t interval; wins with a Wilson interval. Evaluation directories (not committed):
`<scratch>/night/fool/final-work/ev-fool-{a0,a10}-{rand,stu}`.

| policy | set | mean progress | median | wins | games ending in act 1 / 2 / 3 |
| --- | --- | --- | ---: | --- | --- |
| random (`sts2vec eval --policy random --seed 0`, macros off) | fool-a0 | 0.1034 [0.0957, 0.1111] | 0.098 | 0 (Wilson 0-2.9 %) | 128 / 0 / 0 |
| random | fool-a10 | 0.0760 [0.0695, 0.0825] | 0.078 | 0 (0-2.9 %) | 128 / 0 / 0 |
| Silent student, transplanted (all three input sets), no Fool training | fool-a0 | 0.3660 [0.3407, 0.3914] | 0.314 | 0 (0-2.9 %) | 95 / 33 / 0 |
| the same | fool-a10 | 0.2618 [0.2436, 0.2800] | 0.275 | 0 (0-2.9 %) | 119 / 9 / 0 |

Against the same evaluations before the treasure fix: random A0 122 identical / 6 hash-only, A10 125 / 3, means
unchanged; student A0 26 identical / 82 hash-only / 20 with different actions (0.3653 -> 0.3660), A10 48 / 79 / 1
(0.2615 -> 0.2618). For scale, the same student as the Silent on its own development set: 0.5432 (default profile),
0.5510 (Fool locked).

Where runs end. Random: every game dies in Act 1, nearly all in hallway fights (A0: 105 monster, 18 elite, 5 event
fights; A10: 113 / 13 / 2), mostly to the weak openers (Shrinker Beetle, Seapunk, Toadpoles, Fuzzy Wurm Crawler).

### Failure anatomy of the student on the Fool sets

From the per-game summaries (`final-work/anatomy.py`).

| | fool-a0 | fool-a10 |
| --- | --- | --- |
| runs ending in act 1: at the boss / elite / hallway | 72 / 16 / 7 | 54 / 49 / 16 |
| runs ending in act 2: at the boss / elite / hallway | 16 / 5 / 12 | 2 / 2 / 5 |
| reached the Act 1 boss (floor 17) | 105 of 128, HP on entry 77 % of max | 63 of 128, HP 72 % |
| Act 1 boss won | 33 of 105 (31 %) | 9 of 63 (14 %) |
| Act 2 boss won | 0 of 16 (HP on entry 74 %) | 0 of 2 (HP 49 %) |

Act 1 bosses (A0, entered / won): The Kin 11 / 6, Ceremonial Beast 22 / 8, Soul Fysh 20 / 7, Waterfall Giant 21 / 7,
Lagavulin Matriarch 15 / 3, Vantom 16 / 2. A10: Ceremonial Beast 14 / 2, Soul Fysh 15 / 1, Vantom 12 / 2, Waterfall
Giant 8 / 2, Lagavulin Matriarch 8 / 0, The Kin 6 / 2. Act 2 bosses at A0: Knowledge Demon 0 / 7, Kaiser Crab 0 / 6,
The Insatiable 0 / 3.

Reading: at A0 the student routes and survives Act 1 hallways well (HP is high on entering the boss) and then loses
the boss fight; at A10 the Act 1 elites are the second wall (49 runs end there: Terror Eel 13, Bygone Effigy 12, Phrog
Parasite 9, Byrdonis 6, Skulking Colony 5, Phantasmal Gardeners 4). It plays Fool cards with weights that never saw
them, so the boss losses are where Fool training should show first. The deck at the end has a median of 17 cards (A0)
and 4 relics.

## Gates on the final code

| gate | result |
| --- | --- |
| C# build + full suite (`STS2SIM_V0113_RECORDINGS` set) | 0 errors; **1,660 passed, 0 failed** (RecordingParity 62HT28MSUWTR 165 identical / 37 not comparable, E7CN98EFUTH6 40 / 2; includes `FoolReplayTests` and the Fool soak) |
| pre-Fool buffers digest (the test that the Fool observation work left the 43 older buffers byte-identical for non-Fool play) | v0.111.0 twin `Test_VecFool_PreExistingBuffersUnchangedForNonFoolPlay_V0111`: e68a916d3f206d7a, measured equal on `fool/base` 674ab7b (before the Fool encoder work) and on the trunk. v0.113.0 test: re-pinned once 9b554f1ffd9002e2 -> 05a0d816f47c8db7 for the treasure fix only; control reproduced here: the trunk with only the treasure draw disabled gives exactly 9b554f1ffd9002e2 (and `fool/base` gives it too). No other golden moved |
| replay of both recorded Fool runs (`Sts2Sim.Diff g3` on bundles re-exported with the trunk's `Sts2Sim.Core`) | 625 / 625 compared decisions agree; 62HT 122 / 122 segments, 48 / 48 floors; E7CN 42 / 42, 18 / 18; both reach the recorded end |
| vec pytest / eval pytest (whole) / trainer pytest (whole) | 136 passed / 86 passed / **479 passed, 0 failed, 1 skipped** (pre-existing skip, also in earlier runs: `test_inputs_v2::test_transplant_equal_on_real_decisions[card_reward]`, its random-play sample reaches no card_reward decision) |
| `test_runlog::test_cli_refuses_large_preset_on_cpu` (the known failure) | fixed: the test had its own copy of the large preset's parameter count (15,816,894), which went stale when the 28 Fool card_vars added 224 parameters (live 15,817,118; `test_smoke.test_preset_sizes` had been updated). The code was right; the test now derives the count from the live schema |
| old rules (`STS2_GAME_VERSION=0.111.0`), student, 128 Silent A10 dev games vs `evalcmp/v0111-base` | 128 identical, mean 0.489506578125 |
| new rules, Fool locked (`STS2_FOOL_LOCKED=1`), vs `fool/replay-eval-v0113-locked` | 128 identical, mean 0.550991726562 |
| new rules default, vs `fool/replay-eval-v0113-default` | 128 identical, mean 0.543246226562 |
| the three again with the fully transplanted student (inputs v2 + effects v5 + Fool) vs the untransplanted runs | 128 / 128 identical each (same three means) |
| transplant (rebuilt here) | student 19,667,104 -> v2 20,126,992 -> v2 + effects (v5) 20,264,336 -> + Fool 20,274,704 parameters (weights 870973d17bd1f6fd -> 116353a0f6682ea9 -> 84f832c1b8c0ce3f -> 9b8f84e976acea9a) |
| bit-equality on real decisions (`effects_check.py equal`, earlier on this branch, unchanged code paths) | Silent A10 and Fool A0: 11 decision types each, all bit-equal |
| in-training evaluation smoke (below) | pass |

### In-training evaluation smoke (Fool A0, CPU)

Script `<scratch>/night/fool/final-work/smoke.sh` + `smoke3.sh`: from the transplanted student, all three input sets,
`--diag-all`, 32 envs x 16 steps, minibatch 128, `--eval-every 2 --eval-seedset fool-a0-dev-s128` (128 games: the
trainer has no option for fewer), alerts on with an extra probe rule that fires on every metrics row, `--alert-cmd`,
`--alert-baseline-eval` = the standalone u4440 evaluation.

- Three sessions, 4440 -> 4442 -> 4444 -> 4446, each `--resume auto` from the previous session's checkpoint; losses
  finite (approx KL at most 0.0014, grad norm 1.6-4.1); each metrics row carries 28 `inputs.fool_*` and 16
  `upd.in.fool_*` fields.
- In-training evaluations: u4442 0.3685, u4444 0.3849 (both with the loop breaker on, inherited from the student's
  config), u4446 0.4069 [0.3767, 0.4371] with `--loop-breaker off` (paired against the standalone u4440 evaluation:
  +0.0409, 95 % [+0.0133, +0.0685]; 6 updates of 512 steps each, so this is a smoke, not a training result). About
  105-118 s per 128-game evaluation on 5 threads.
- Alerts: the probe fired once per session (rate limit 1,800 s), 3 rows in `alerts.jsonl`. `--alert-cmd` with a shell
  string failed ("alert-cmd exited 1", logged, the run went on: the option is an argument list); with `tee -a FILE` the
  row arrived in the file. `eval_regression` was made sensitive in session 3 (drop -1, consecutive 1) with u4444 as
  baseline and did not fire, correctly: progress rose.
- Session 3 overrode the inherited `eval_at_every` 100 (`--eval-at-every 0`) and the loop breaker; both took effect.

## What is proven and what is not

Proven (CPU, this Mac, final code):
- the merge is green: C# 1,660 / 1,660, Python 136 + 86 + 479 (1 pre-existing skip), 0 failures;
- the simulator reproduces both recorded Fool runs decision by decision to their end (625 / 625);
- the Fool inputs and the v5 descriptors are function-preserving on the student: identical 128-game plays on all three
  rule settings, bit-equal outputs on real decisions;
- the 43 old observation buffers are byte-identical for non-Fool play, rule-independently (v0.111.0 digest, equal on
  `fool/base` and the trunk);
- the old rule set and the Fool-locked profile reproduce their reference runs exactly;
- a Fool training run with every input set, the full monitor, in-training evaluation on a Fool set and alerts trains,
  evaluates and resumes; every Fool outlet gets a gradient (earlier smoke on this branch).

Not proven:
- GPU (CUDA / MPS) training and evaluation; the `--eval-at` path on a Fool seed set;
- any learning beyond 6 updates; whether the +0.04 after 6 updates persists;
- the Fool's arrow slots against the game (not in the 0.4.x recordings; recorder 0.4.2 records them but is not
  installed), Ascension above 1 against the game, the six WHISPERING_EARRING fights' first turns, multiplayer;
- the descriptor judgement by anyone but its author.

## Commits

e171c90 merge fool/int; 6d99590 tables regenerated; 452e5a2 trainer --inputs-fool, transplant-fool, monitor, seed sets;
3ff995c descriptor v5 rules; b7e3014 Fool review; d17d0b6 readiness document, `effects_grads.py --set/--character`, two
spec-contract tests; ad0f7bd merge fool/replay; 70c6922 digest test (v0.111.0 twin, v0.113.0 re-pin); c7341ed
large-preset refusal test; then the documents. Work files (not committed): `<scratch>/night/fool/final-work/`
(checkpoints `ckpt/`, evaluations `ev-*`, smoke `smoke/`, scripts) and `<scratch>/night/fool/final-replay/`.
