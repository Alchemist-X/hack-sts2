"""PPO on sts2vec, built for multi-hour runs on one GPU box (and still fine for a CPU / MPS smoke).

Objectives (``sts2train.objective``): ``protocol`` (default) = per-step change of the STS2-Bench v0.2 progress metric
(the function ``sts2vec eval`` scores with) + ``win_bonus`` at a Victory terminal, so an episode's return is its
protocol progress (+ bonus); ``win`` = the contract's reward (1 at a Victory terminal, else 0; CONTRACTS.md D5);
``shaped`` (LEGACY, ``--shaped``) = ``win`` + delta(total_floor) / 48 per step, the 2026-11-02 smoke objective.

``aux_heads`` (``--aux-heads``, off by default) adds a win-probability head and a combat-hp head on the state
(``sts2train.heads``: targets per rollout window, masked BCE / squared error weighted ``aux_coef``); the policy, value
head and PPO loss are unchanged. ``deck_counts`` (``--deck-counts``) switches the deck / pile encoders to count-aware
pooling (``model.Policy._deck_bag``). ``acq_shaping`` (``--acq-shaping``) adds potential-based shaping for deck size,
relics and upgrades to the reward PPO trains on (``objective.AcqShaping``; ``reward_mean`` / ``return_mean`` /
progress stay the objective's, the shaping is logged apart); ``hp_shaping_coef`` (``--hp-shaping-coef``) adds
potential-based HP shaping phi = coef x hp / max_hp the same way (``objective.HpShaping``, 0 = off: rewards are then
bit-identical to a build without it). ``rollout_loop_breaker`` (``--rollout-loop-breaker``)
applies the evaluation's loop breaker (``sts2train.loopbreak``) to the rollout sampling: back at an observation of its
last 64 decisions (a no-op or a cycle) a slot gives probability 0 to the candidates it took there (the stored
log-probs are the masked distribution's, so PPO's ratio is taken against the policy that actually sampled).
``harvest`` (``--harvest boss:N,elite:N,act2:N``) adds self-anchor starts (``sts2train.harvest``): determinized clones
of the policy's own boss / elite / act-2 combat entries in fresh-started episodes, kept as live pool entries in FIFO
rings, which the env's auto-reset start sequence then starts episodes from (``harvest_*`` metrics; ``fresh_*`` counts
fresh-entry starts only). ``explore_kinds`` / ``explore_eps`` (``--explore-kinds ChooseRestOption,BuyEntry --explore-eps
E``, ``sts2train.explore``): at a rollout decision with a row of those kinds, with probability E the action is drawn
uniformly from those rows; ``explore_logp`` (default ``decoupled``: log pi_old with the advantage x pi_old / b) sets
how PPO's ratio accounts for the mixture behaviour policy b (GAE / values stay b's), evaluation never explores (``explore_*`` metrics);
``explore_push`` (``--explore-push DELTA``, wave 12, needs ``--explore-logp policy``) takes the mixture draws out of the
PPO surrogate and gives them a bounded push term instead (``ppo_loss``; ``push_*`` metrics); ``explore_push_step``
(``--explore-push-step ETA``, wave 14) applies that push as its own row-scaled plain step after the Adam step instead of
inside the shared loss, budgeted per push group to DELTA nats of its own movement per epoch (wave 14b;
``MinibatchUpdater.push_step``; ``push_step_*`` / ``push_budget_*`` metrics). ``teacher`` / ``kick_coef`` /
``kick_value_coef`` / ``kick_hold_updates`` / ``kick_anneal_updates`` (``--teacher CKPT --kick-coef B0 ...``, wave 22,
teacher-guided start / kickstarting): a frozen teacher checkpoint of any architecture runs on every update minibatch
and the loss adds the annealed forward KL teacher -> student and a value regression to the teacher (``kick_on``,
``kick_coef_at``, ``load_teacher``, ``ppo_loss``; ``kick_*`` metrics). With these flags off the trainer computes exactly what it computed before. The periodic
eval's greedy policy runs with the loop breaker unless ``loop_breaker`` is off (``--loop-breaker off``).

Starts and seeds (README "Start modes, seeds and isolation"): ``start_mode`` ``pool`` (default; the fixed
``TRAIN<env_seed>`` pool, bit for bit the earlier trainer) or ``stream`` (``sts2train.seedstream``: every episode from a
never-used seed ``<prefix>-<CHARACTER>-<n>``, the counter in the checkpoint). ``seed`` derives ``init_seed`` /
``sample_seed`` / ``env_seed`` / ``start_seed``; ``rng_scheme`` legacy (pool mode without explicit init / sample seeds:
the old single torch stream) or decoupled (``seed_rngs``, ``init_rng``). Isolation from the frozen eval seed sets and
the blind-set gate: ``sts2train.isolation``; per-episode rows: ``sts2train.episodes``.

UI revisit cycles (``sts2train.cycles``, 2026-11-04): every rollout runs the cycle detector (counting only; actions,
rewards and RNG untouched): a verified zero-progress RestSite / Shop -> prompt -> cancel loop back to the same
observation is logged in ``cycles.jsonl`` (update, rollout step, slot, episode, room, floor, action path, length) and
counted per update (``cycles_total`` / ``cycles_rest`` / ``cycles_shop`` / ``cycle_steps`` / ``cycles_rejected`` /
``episodes_with_cycle`` / ``cycle_max_per_episode`` / ``cycle_cost_total``; each finished episode's count is the
``cycles`` field of its ``episodes.jsonl`` row). ``cycle_cost`` (``--cycle-cost c``, default 0) subtracts c from the
trainer's reward of the transition that closes a cycle, once per cycle (GAE, gamma, lambda and the value targets are
unchanged; the env, the objective's logged reward / return / progress and the acquisition shaping are untouched).
Fixed-endpoint evaluation: ``eval_at`` (``--eval-at u1,u2``) evaluates the live
model at those absolute updates on ``eval_at_seedset`` (default silent-a10-dev-v1) in each of ``eval_at_modes``
(``sts2train.evaluate`` modes: greedy-on, greedy-off, sample-off) into ``evals/u<N>/<mode>/`` with a ``mode`` row in
evals.jsonl and the checkpoint kept as ``checkpoints/pinned-<N>.pt``; these rows never select ``best.pt``.
``no_best`` (``--no-best``) turns ``best.pt`` off altogether (the periodic eval stays a monitor).

Long-run machinery: checkpoints every N updates and every M minutes (atomic, last K kept, ``best.pt`` by eval
progress among clean evals: ``best_skip_reason``), ``--resume <ckpt>|auto`` (model, optimizer, counters, RNG states;
the env restarts from fresh episodes),
``metrics.jsonl`` (one row per update), ``status.json`` (rewritten every update), periodic protocol evaluation on a
seed set (``sts2vec.evaluate`` through ``sts2train.evaluate``) into ``evals/``, a wall-clock budget (``max_hours``),
graceful stop on SIGINT / SIGTERM (checkpoint, then exit), bf16 autocast on CUDA behind ``amp``. Layout of the run
directory: ``sts2train.runlog``.

The model reads every shape, vocabulary size and column index from the env's published schema at start-up
(``ModelSpec.from_schema``); buffers it does not use are ignored, so a library with extra observation buffers (a new
``encoder_version``) trains unchanged. ``--resume`` accepts a checkpoint whose spec differs from the library's only
outside the model's inputs (``features.check_spec_compat``: the 27 input buffers' shapes and column maps, the vocabulary
and embedded-enum sizes, the pointer enums' members and card_vars must be identical; encoder_version, appended buffers
and enums the model does not embed may differ) or, among the inputs, only by embedded enums that gained members at
their end ("widened": their embedding tables keep the checkpoint's rows, the new rows and their Adam moments start at
zero), and refuses any other checkpoint before the env is built; config.json records both encoder versions and the
compat record (``resume_compat.model_inputs`` identical / widened, ``widened_enums``). ``floor_step_cap`` is passed to
``VecEnv`` only when set, and only if this sts2vec's ``VecEnv`` accepts it (unset = the env's default: 80 with a
library that implements the cap); the cap in effect is recorded in config.json (``env.floor_step_cap``) and
FLOOR_STALL truncations are counted per update.

Speed (``sts2train bench-update`` measures it): the update and the rollout run without host<->device syncs inside a
minibatch / step (row cuts from host-side counts, minibatch indices uploaded once per epoch, statistics copied back
once per update, no distribution argument validation, pinned asynchronous uploads on CUDA). ``compile`` =
``default`` / ``reduce-overhead`` wraps the minibatch forward + loss (``MinibatchUpdater``) and the rollout forward
(``InferenceRunner``) in ``torch.compile`` (``reduce-overhead`` adds CUDA graphs); it implies ``static_rows`` (the
candidate / prompt-option tables always ``max_rows`` wide, so shapes never change). The default, ``compile = off``
without static rows, computes exactly what the trainer computed before these changes.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import inspect
import math
import os
import platform
import signal
import socket
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from sts2vec import STATUS, PoolSpec, VecEnv, load, random_actions, schema_of
from sts2vec.pool import ALL_CHARACTERS
from sts2vec.runstats import RunStats

from .cycles import CycleDetector
from .cycles import update_stats as cycle_update_stats
from .episodes import EPISODE_HOOKS, EpisodeLog
from .features import (FOOL_BUFFERS, FOOL_ENUMS, V2_BUFFERS, V2_ENUMS, V3_BUFFERS, ModelSpec, RolloutStore, SpecMismatch, bind_spec, check_spec_compat,
                       describe_widened, input_buffers, obs_to_device, widen_spec)
from . import effects as effects_mod
from .harvest import Harvester, format_harvest, parse_harvest
from .heads import AUX_STAT_NAMES, HEAD_OUTPUTS, AuxTargets, aux_losses
from .isolation import IsolationGuard, check_blind_eval, check_legacy_pool, check_save_seeds
from .explore import LOGP_MODES as EXPLORE_LOGP_MODES
from .explore import KindExplorer, format_kinds, parse_kinds
from .loopbreak import LoopBreaker
from .macro_mc import MacroMCTracker, StrategicMacroSpec, sample_macro_counterfactual
from .winner_sil import WinnerSILTracker
from .model import (EFFECT_BUFFERS, EFFECT_OUTLETS, FOOL_OUTLETS, PRESETS, V2_OUTLETS, V3_OUTLETS, V4_OUTLETS, Policy,
                    activation_bytes_per_sample, arch_of, model_arch,
                    param_count,
                    transplant_effects_state_dict, transplant_fool_state_dict, transplant_optimizer_state,
                    transplant_state_dict, transplant_v3_state_dict, transplant_v4_state_dict, widen_state_dict,
                    widened_tensors)
from .objective import OBJECTIVES, EpisodeRewards, annotate_shaping, boss_hp_stats, make_shaper
from .progress import ProgressTracker
from .runlog import CheckpointManager, JsonlWriter, atomic_torch_save, atomic_write_json, read_jsonl
from .overlap import OVERLAP_MODES, LaneStreamEnv, OverlapRollout, VecPair
from .seedstream import (START_MODES, PoolStarts, SeedStream, StreamEnv, lookahead_of, max_lookahead,
                         stream_prefix)
from .startpool import recent_sums, recent_view, split_stats, start_pool_from_config, uses_start_saves

ERR_BITS = STATUS["SIM_ERROR"] | STATUS["CONTENT_GAP"]
FLOOR_STALL = STATUS.get("FLOOR_STALL", 0)   # truncated by the env's floor_step_cap (0 with an sts2vec without it)
CKPT_FORMAT = 2
COMPILE_MODES = ("off", "default", "reduce-overhead")
STAT_NAMES = ("entropy", "value_loss", "policy_loss", "approx_kl", "clipfrac", "loss", "grad_norm")
DUAL_STAT_NAMES = ("dual_clipped",)  # after grad_norm (before AUX_STAT_NAMES) when dual_clip > 0 (stat_names)
PUSH_STAT_NAMES = ("push_share", "push_clamped", "push_dlogp", "push_loss")  # after DUAL when explore_push > 0
PUSH_STEP_STAT_NAMES = ("push_step_n", "push_step_dlogp", "push_step_hnorm",   # after PUSH when explore_push_step > 0
                        "push_budget_used", "push_budget_hit")
KICK_STAT_NAMES = ("kick_kl", "kick_v", "kick_agree")   # last (after AUX_STAT_NAMES) with the teacher-guided start
PUSH_STEP_H2_MIN = 1.0              # floor of ||grad mean log pi||^2 in the push step's lr ETA / ||h||^2 (push_step)
PUSH_STEP_RARE_LOGP = -3.0          # push_groups: explored samples with stored log pi_old below this (p < ~5%) are "rare"
LOG_RATIO_MAX = 20.0                # ppo_surrogate clamps log(pi_new / pi_old) here before exp (exp(20) ~ 4.9e8)
NEG_LIVE = -1e8                     # logits above this are live candidates (masked ones are model.NEG = -1e9)
LOCAL_PARAM_LIMIT = 3_000_000       # above this (or the large preset) cpu / mps training needs --allow-big-local
RNG_SCHEMES = ("legacy", "decoupled")
SEED_FIELDS = ("init_seed", "sample_seed", "env_seed", "start_seed")
NOT_INHERITED = (
    "allow_big_local", "allow_blind", "blind_purpose",
    "fresh_outlet_init", "ema_decay", "cosine_lr_min", "warmup_updates", "critic_warmup_updates", "live_best_path",
    "macro_mc_lr_scale", "best_metric", "stream_group_size", "macro_mc_grpo_weight",
    "macro_explore_temp", "macro_explore_eps", "macro_mc_ent_coef", "macro_ppo_pg_weight",
    "macro_greedy_combat", "macro_gc_frac", "macro_combat_kl_beta",
    "winner_sil_lr_scale", "winner_sil_beta_kl",
    "ei_late_act_bias", "ei_allow_harvest", "ei_nullspace_beta",
    "act1_boss_bonus", "double_boss_bonus", "macro_ucb_boost", "macro_discovery_is_floor",
    "macro_logit_l2", "cand_syn_lr_mult",
)   # never taken from a checkpoint's config
CRITIC_HEAD_PREFIXES = ("value_head.", "win_head.", "combat_head.")
MPS_HIGH_WATERMARK = "0.3"          # default PYTORCH_MPS_HIGH_WATERMARK_RATIO (a 24 GB Mac is a smoke box)


DEFAULT_HARVEST_START_SHARE = 0.33     # --harvest in --start-mode stream without --harvest-start-share


@dataclass
class TrainConfig:
    # env
    envs: int = 1024
    threads: int = 0                # env worker threads (0 = os.cpu_count())
    step_cap: int = 3000
    floor_step_cap: int | None = None   # VecEnv pass-through (stall truncation) when set and supported
    macros: str = ""                # VecEnv macros, "rest,shop" / "rest,shop,prompt" (= all; sim/VEC.md; "" = off); also the evals
    ascension: int = 0
    pool: int = 2048
    characters: tuple = ALL_CHARACTERS
    start_mode: str = "pool"        # pool (fixed TRAIN<env_seed> pool + start saves) | stream (sts2train.seedstream)
    seed_stream_prefix: str | None = None   # stream: seed text prefix (None = SP<env_seed>)
    stream_lookahead: int | None = None     # stream: entries generated ahead (None = auto: max(64, 2 envs), grown to
                                            # 1.25 x an update's starts; 0 = none: NewRun in the step)
    stream_prefetch: bool = True    # stream: create the lookahead's templates in a thread during the PPO update (else
                                    # synchronously once per update)
    stream_group_size: int = 1      # stream: >1 clones each fresh Floor-1 seed G times for paired-seed GRPO rollouts
    overlap: str = "off"            # off | double: env stepping of one half of the slots overlaps the other half's
                                    # policy forward (sts2train.overlap; two lane VecEnvs); a runtime knob
    start_saves: str | None = None  # directory of game .save files (recursive) to start episodes from (startpool.py)
    save_mix: float = 0.5           # fraction of episode starts from start_saves (pool entry multiplicities)
    save_copies: str = "determinized"   # further copies of a save: determinized (hidden state resampled) | exact
    harvest: str = ""               # self-anchor rings "boss:N,elite:N,act2:N[,any:N]" ("" = off; sts2train.harvest)
    harvest_prob: float = 0.25      # probability of keeping a detected combat entry as an anchor
    harvest_max_per_step: int = 64  # anchors captured per env step at most
    harvest_start_share: float | None = None    # stream mode: share of finished slots started from a live anchor
                                                # (None = 0.33 with --harvest in stream mode; pool mode: not used)
    # objective
    objective: str = "protocol"     # protocol | win | shaped (see sts2train.objective)
    win_bonus: float = 1.0          # protocol objective: extra reward at a Victory terminal (progress is 1.0 there)
    boss_bonus: float = 0.0         # wave 17: one-time reward at every act-2+ boss kill (act k -> k+1, k >= 1, and the
                                    # Victory terminal on top of win_bonus); in the return, never in progress (0 = off)
    act1_boss_bonus: float = 0.0    # Fool v13.0: one-time reward at Act 1 Boss kill (act 0 -> 1)
    double_boss_bonus: float = 0.0  # Fool v13.0: A10 DoubleBoss Act 3 Boss #1 kill (+HP preservation) bonus
    boss_hp_bonus: float = 0.0      # wave 20: reward B x boss_death_hp_frac at the terminal step of a death / step cap in
                                    # an act-boss fight (sts2train.bosshp); in the return, never in progress (0 = off)
    boss_hp_min_act: int = 2        # wave 20: lowest act (1-based) whose boss fights are measured / paid
    shaped: bool = False            # LEGACY flag: same as objective="shaped" (delta(total_floor) / shaped_floors)
    shaped_floors: float = 48.0
    acq_shaping: bool = False       # potential-based acquisition shaping on top of the objective (objective.AcqShaping)
    acq_deck_coef: float = 0.003    # potential per deck card above 10 (at most 12 of them)
    acq_relic_coef: float = 0.01    # potential per relic
    acq_upgrade_coef: float = 0.004  # potential per upgrade level in the deck
    hp_shaping_coef: float = 0.0    # potential-based HP shaping phi = coef x hp / max_hp (0 = off; objective.HpShaping)
    # PPO
    rollout: int = 32
    epochs: int = 2
    minibatch: int = 4096
    lr: float = 3e-4
    cosine_lr_min: float = 0.0      # > 0: smooth wall-clock/update cosine decay from lr -> cosine_lr_min within session
    warmup_updates: int = 0         # > 0: linear LR ramp from 0.2*lr -> lr over first N session updates (smooth resume!)
    critic_warmup_updates: int = 0  # > 0 (Fool v11.1): freeze actor/trunk for first N session updates (value/aux heads only -> KL === 0!)
    fresh_outlet_init: bool = False  # fresh non-resume scratch init: orthogonal(gain=0.10) on v2/effects/fool/v3/v4 outlets
    ema_decay: float = 0.0          # > 0: maintain Polyak EMA shadow weights on CPU and save checkpoints/ema.pt
    live_best_path: str | None = None  # optional compact weights-only live best sync path for remote keeper
    best_metric: str = "progress"   # "progress" (default) or "win_rate" ((win_rate, progress_mean) tie-broken)
    macro_mc_lr_scale: float = 0.0  # > 0: full-episode unbootstrapped macro MC credit assignment (lr * scale)
    macro_mc_grpo_weight: float = 0.65  # with stream_group_size > 1: blend weight on within-seed GRPO advantage
    macro_explore_temp: float = 1.0 # > 1.0: soften non-combat macro logits on explorer copies (slot % G != 0)
    macro_explore_eps: float = 0.0  # > 0.0: uniform legal-row exploration floor on non-combat macro menus (slot % G != 0)
    macro_ucb_boost: float = 0.0    # > 0.0 (Fool v13.0/v13.1): Gap-Aware Anti-Collapse UCB for low-pick-rate cards (<25%) on explorer copies
    macro_discovery_is_floor: float = 0.0  # > 0.0 (Fool v13.0): positive-advantage IS floor so rare winning discoveries escape 0%-pick collapse
    macro_logit_l2: float = 0.0     # > 0.0 (Fool v13.1): zero-mean strategic non-combat logit L2 to melt fossilized -10..-18 logit chasms
    cand_syn_lr_mult: float = 1.0   # > 1.0 (Fool v13.1): accelerated LR multiplier for CandSynergyBlock in opt_aux (100% ckpt-compatible!)
    macro_mc_ent_coef: float = 0.0  # > 0.0: dedicated macro-only entropy bonus inside Macro-MC (never inflates combat ent!)
    macro_ppo_pg_weight: float = 1.0  # < 1.0 (e.g. 0.0): decouple myopic PPO pg_loss from non-combat macro steps so Macro-GRPO owns macro!
    macro_greedy_combat: bool = False  # True (Fool v10.0 GCME): run greedy argmax combat on macro-evaluation copies (adv_w=0 in PPO) so Macro-GRPO & Winner-SIL evaluate true J_greedy(macro) with zero combat-sampling noise!
    macro_gc_frac: float = 0.75       # fraction of G copies using greedy combat under GCME (v11.0 uses 0.50 -> 4 greedy + 4 stochastic = 69% active combat PPO!)
    macro_combat_kl_beta: float = 0.0  # > 0 (Fool v11.0): Null-Space Combat-KL anchor weight during Macro-MC (prevents shared-trunk combat forgetting!)
    winner_sil_lr_scale: float = 0.0  # > 0.0: bounded-KL ReST-EM Winner-SIL on own winning Macro + Act 2+ Boss fights!
    winner_sil_beta_kl: float = 2.0   # trust-region KL anchor weight (alpha = w_surp / (beta_kl + w_surp))
    gamma: float = 1.0
    lam: float = 0.95
    clip: float = 0.2
    dual_clip: float = 0.0          # dual-clip constant c > 1 (Ye et al. 2020): A < 0 surrogate floored at c x A (0 = off)
    vf_coef: float = 0.5
    ent_coef: float = 0.01
    # entropy schedule (off = constant ent_coef): linear from ent_coef to ent_coef_final over ent_anneal_updates
    # updates starting after absolute update ent_anneal_start (None = the first session's start that enables it; the
    # resolved start is stored in the config, so a resume continues the schedule); see ent_coef_at
    ent_coef_final: float | None = None
    ent_anneal_updates: int = 0
    ent_anneal_start: int | None = None
    # teacher-guided start (wave 22, kickstarting): a frozen teacher checkpoint (any architecture, same model inputs /
    # macros / max_rows) adds kick_coef x KL(teacher || student) + kick_value_coef x 0.5 (v_S - v_T)^2 to the loss,
    # both coefficients held for kick_hold_updates updates, then linear to 0 at update hold + anneal (kick_coef_at).
    # On iff teacher is set and a coefficient is > 0 (kick_on); "" = off (bit-identical to the trainer without it)
    teacher: str = ""
    kick_coef: float = 0.0
    kick_value_coef: float = 0.0
    kick_hold_updates: int = 0
    kick_anneal_updates: int = 0
    # Policy-only Expert Iteration. Off keeps the original collection/optimizer path.
    ei: bool = False
    ei_states: int = 24
    ei_share: float = 0.30       # 0 = fixed count, otherwise measured wall-time share
    ei_max_states: int = 1024
    ei_batch_states: int = 32
    ei_k: int = 6
    ei_r: int = 8
    ei_rooms: str = "elite+boss"
    ei_temperature: float = 0.10
    ei_tilt: float = 1.0
    ei_coef: float = 0.2
    ei_ramp: int = 50
    ei_start_update: int | None = None
    ei_replay_size: int = 4096
    ei_batch_size: int = 16
    ei_ttl: int = 32
    ei_uses: int = 4
    ei_audit_fraction: float = 0.05
    ei_seed: int = 0
    ei_grad_cap: float = 0.25    # imitation gradient <= this fraction of the PPO gradient per step (0 = no cap)
    ei_shrink: float = 2.0       # standard errors a paired advantage is pulled toward zero (0 = first version)
    ei_gain_audit: float = 0.3   # share of accepted labels re-valued on fresh R32 copies
    ei_gate_min: int = 200       # audits before the gain gate may stop the imitation (0 = no gate)
    ei_mix: float = 0.3          # largest share a label moves to the search's choice (0 = exponential tilt rule)
    ei_late_act_bias: bool = False  # True (Fool v10.3): prioritize Act 3 (4x) & Act 2 (2x) Bosses over Act 1 (1x) in EI sampling
    ei_allow_harvest: bool = False  # True (Fool v12.0): permit EI to coexist with --harvest & --dual-clip (600+ live Boss states!)
    ei_nullspace_beta: float = 0.0  # > 0 (Fool v12.0): distill Boss FightSearch EI on isolated opt_aux with non-boss+macro Null-Space KL anchor!
    max_grad_norm: float = 0.5
    max_rows: int = 64              # training candidate / prompt-option rows (actions restricted to j < min(cand_n, 64))
    # model (sts2train.model.PRESETS)
    preset: str | None = None
    d: int = 96                     # d_model
    s: int = 256                    # state width
    depth: int = 0                  # transformer trunk blocks (0 = the original pooled-concat model)
    heads: int = 4
    ff_mult: int = 4
    deck_counts: bool = False       # count-aware deck / pile pooling + deck count features (architecture)
    inputs_v2: bool = False         # model inputs version 2 (architecture; model.Policy, `sts2train transplant-inputs`)
    inputs_effects: bool = False    # effect descriptors (architecture; sts2train.effects, `sts2train transplant-effects`)
    inputs_fool: bool = False       # inputs for the Fool (architecture; model.Policy, `sts2train transplant-fool`)
    inputs_v4: bool = False         # resolved public trigger features
    inputs_v3: bool = False         # inputs v3 (architecture; model.Policy, sts2train.derived, `sts2train transplant-v3`)
    cand_synergy: bool = False      # Fool v13.0: zero-init Candidate->Deck+Relic Cross-Attention + Candidate Self-Attention
    # auxiliary heads (sts2train.heads; architecture: part of the checkpoint's arch)
    aux_heads: bool = False         # win-probability + combat-hp heads on the state, trained with the PPO loss
    aux_coef: float = 0.1           # weight of their losses (masked BCE + masked squared error)
    aux_bootstrap: bool = True      # episodes / combats still running at the window end: target = the head there
    # runtime
    device: str = "cpu"             # cpu | mps | mlx | cuda[:i] | auto
    amp: bool = False               # bf16 autocast (CUDA / MPS / MLX)
    compile: str = "off"            # off | default | reduce-overhead: torch.compile of the update + rollout forwards
    static_rows: bool | None = None  # cand / prompt_options always max_rows wide (None = on iff compile != off)
    grad_ckpt: bool = False         # recompute the trunk blocks in backward (less activation memory, more compute)
    allow_big_local: bool = False   # override the cpu / mps size guard (never inherited from a checkpoint)
    torch_threads: int = 0          # 0 = min(os.cpu_count(), 16)
    seed: int = 0                   # derives the four seeds below when they are not given
    init_seed: int | None = None    # model initialisation (decoupled scheme: its own generator)
    sample_seed: int | None = None  # action sampling (torch) + minibatch shuffles (numpy)
    env_seed: int | None = None     # environment seeds: stream prefix SP<env_seed> / pool family TRAIN<env_seed>
    start_seed: int | None = None   # pool mode only: slot start offsets (env seed_text PPO<start_seed>), save copies
    rng_scheme: str | None = None   # legacy (pool mode without --init-seed / --sample-seed: one torch RNG seeded with
                                    # `seed` for init and sampling, as before) | decoupled; fixed at the run's start
    out: str = "tmp/train/run"
    # budget (whichever comes first; max_updates / max_env_steps count across resumes, max_hours is per session)
    max_hours: float = 1.0
    max_updates: int = 0
    max_env_steps: int = 0
    # checkpoints / logs / eval
    ckpt_every: int = 50            # updates (0 = off)
    ckpt_every_min: float = 15.0    # minutes (0 = off)
    keep_ckpts: int = 3             # newest ckpt-*.pt kept; best.pt / pinned-*.pt are never pruned
    pin_every: int = 0              # also keep checkpoints/pinned-<N>.pt every N updates (0 = off; never pruned)
    eval_every: int = 0             # updates (0 = off); a final eval also runs when a budget ends the session
    eval_seedset: str = "std-a0-v1"
    eval_threads: int = 0           # 0 = min(os.cpu_count(), 8)
    loop_breaker: bool = True       # the periodic eval's greedy policy runs with the loop breaker (sts2train.loopbreak)
    loop_breaker_k: int = 3         # returns to an observation before the breaker prefers leaving the screen
    rollout_loop_breaker: bool = False  # the breaker's mask on the rollout sampling distribution
    mask_drop_potion: bool = False  # wave 20: DiscardPotion rows illegal unless the belt is full and a potion is on offer
                                    # (model.Policy.drop_potion_masked; rollout, update and every eval of the model)
    # exploration for rare decision kinds (sts2train.explore; rollout only, never in evaluation)
    explore_kinds: str = ""         # RunActionKind names [:selector], comma-separated ("" = off)
    explore_eps: float = 0.0        # mixture weight of the uniform draw over the explore rows (0 = off)
    explore_logp: str = "decoupled"  # stored log-prob: decoupled (log pi_old, adv x pi_old / b) | mixture (log b) | policy
    explore_push: float = 0.0       # wave 12: mixture draws leave the surrogate, push term A x clamp(dlogp, +-DELTA) (0 = off)
    explore_push_coef: float = 1.0  # multiplier of that push term in the loss
    explore_push_step: float = 0.0  # wave 14: the push as its own row-scaled step of ETA nats after Adam (0 = off);
    #                                 wave 14b: at most ~DELTA (explore_push) nats of the push's own movement per group / epoch
    # UI revisit cycles (sts2train.cycles; always counted) and fixed-endpoint evaluation
    cycle_cost: float = 0.0         # subtracted from the trainer's reward of a transition that closes a cycle
    eval_at: tuple = ()             # absolute update numbers: evaluate eval_at_seedset in every eval_at_modes mode
    eval_at_seedset: str = "silent-a10-dev-v1"
    eval_at_modes: tuple = ("greedy-on", "greedy-off", "sample-off")
    eval_at_sample_seed: int = 1    # sample-mode play RNG seed of the eval_at evaluations (one play per game)
    eval_at_every: int = 0          # also run the eval_at protocol every N updates (0 = off)
    no_best: bool = False           # never select best.pt (the periodic eval only monitors)
    log_every: int = 10
    baseline_steps: int = 0         # uniform-random steps on the same env before training (0 = skip)
    episodes_log: bool = True       # <run>/episodes.jsonl: one row per episode (sts2train.episodes)
    allow_blind: bool = False       # the periodic eval may use a frozen blind seed set (never inherited)
    blind_purpose: str | None = None  # why (logged to <run>/blind-access.jsonl; never inherited)


CONFIG_FIELDS = {f.name for f in fields(TrainConfig)}


def resolve_config(given: dict, base: dict | None = None) -> TrainConfig:
    """dataclass defaults < `base` (a resumed checkpoint's config) < preset (`given["preset"]`) < other `given`."""
    cfg = asdict(TrainConfig())
    if base:
        cfg.update({k: v for k, v in base.items() if k in CONFIG_FIELDS and k not in NOT_INHERITED})
    preset = given.get("preset")
    if preset:
        if preset not in PRESETS:
            raise ValueError(f"preset {preset!r}: expected one of {sorted(PRESETS)}")
        cfg.update(PRESETS[preset])
    unknown = set(given) - CONFIG_FIELDS
    if unknown:
        raise ValueError(f"unknown config keys {sorted(unknown)}")
    cfg.update(given)
    cfg["characters"] = tuple(cfg["characters"])
    out = TrainConfig(**cfg)
    if out.shaped:
        out.objective = "shaped"
    if out.objective not in OBJECTIVES:
        raise ValueError(f"objective {out.objective!r}: expected one of {OBJECTIVES}")
    if not 0.0 <= float(out.save_mix) <= 1.0 or out.save_copies not in ("determinized", "exact"):
        raise ValueError(f"save_mix {out.save_mix} must be in [0, 1] and save_copies {out.save_copies!r} one of "
                         "determinized / exact")
    if out.compile not in COMPILE_MODES:
        raise ValueError(f"compile {out.compile!r}: expected one of {COMPILE_MODES}")
    out.harvest = format_harvest(parse_harvest(out.harvest))      # canonical spec, "" = off; raises on a bad spec
    if not 0.0 < float(out.harvest_prob) <= 1.0:
        raise ValueError(f"harvest_prob {out.harvest_prob} must be in (0, 1]")
    if int(out.harvest_max_per_step) < 1:
        raise ValueError(f"harvest_max_per_step {out.harvest_max_per_step} must be >= 1")
    if out.harvest_start_share is not None:
        if not 0.0 <= float(out.harvest_start_share) <= 1.0:
            raise ValueError(f"harvest_start_share {out.harvest_start_share} must be in [0, 1]")
        if out.start_mode != "stream" and given.get("harvest_start_share") is not None:
            raise ValueError("--harvest-start-share applies to --start-mode stream only (pool mode: anchors take the "
                             "env's auto-reset start sequence)")
    if out.harvest and out.start_mode == "stream" and out.harvest_start_share is None:
        out.harvest_start_share = DEFAULT_HARVEST_START_SHARE
    if out.compile == "reduce-overhead" and out.static_rows is False:
        raise ValueError("compile reduce-overhead (CUDA graphs) needs static shapes: drop --no-static-rows")
    if not float(out.aux_coef) >= 0.0:
        raise ValueError(f"aux_coef {out.aux_coef} must be >= 0")
    if isinstance(out.loop_breaker, str):
        if out.loop_breaker not in ("on", "off"):
            raise ValueError(f"loop_breaker {out.loop_breaker!r}: expected on / off")
        out.loop_breaker = out.loop_breaker == "on"
    if int(out.loop_breaker_k) < 1:
        raise ValueError(f"loop_breaker_k {out.loop_breaker_k} must be >= 1")
    if not isinstance(out.mask_drop_potion, bool):
        raise ValueError(f"mask_drop_potion {out.mask_drop_potion!r} must be true / false")
    resolve_seeds(out, given, base)
    if out.start_mode not in START_MODES:
        raise ValueError(f"start_mode {out.start_mode!r}: expected one of {START_MODES}")
    if out.start_mode == "stream":
        # wave 17: start saves compose with the stream (seedstream.StreamEnv.attach_saves: a finished slot starts from
        # a uniformly drawn save entry with probability save_mix, else anchors / the next stream seed)
        if uses_start_saves(out) and float(out.save_mix) >= 1.0:
            raise ValueError("--start-mode stream with --start-saves needs --save-mix < 1 (the stream supplies the "
                             "other starts; use --start-mode pool for saves only)")
        if out.baseline_steps:
            raise ValueError("--baseline-steps plays on the training env, which --start-mode stream reserves for the "
                             "seed stream: drop it or use --start-mode pool")
        if "start_seed" in given:
            raise ValueError("--start-seed applies to --start-mode pool only (slot offsets, save copies)")
        if out.stream_lookahead is not None and int(out.stream_lookahead) < 0:
            raise ValueError(f"stream_lookahead {out.stream_lookahead} must be >= 0 (None = auto)")
        stream_prefix(out)                  # validates an explicit prefix / the SP<env_seed> default
    elif "seed_stream_prefix" in given and given["seed_stream_prefix"]:
        raise ValueError("--seed-stream-prefix applies to --start-mode stream only")
    if out.overlap not in OVERLAP_MODES:
        raise ValueError(f"overlap {out.overlap!r}: expected one of {OVERLAP_MODES}")
    if out.overlap != "off":
        if out.inputs_v2 or out.inputs_fool or out.inputs_v3 or out.inputs_v4:
            raise ValueError(f"--inputs-v2 / --inputs-fool / --inputs-v3 with --overlap {out.overlap} is not supported (the lane "
                             "rollout copies the version-1 buffers only; run --overlap off)")
        if int(out.envs) < 2:
            raise ValueError(f"--overlap {out.overlap} needs --envs >= 2 (got {out.envs})")
        if uses_start_saves(out):
            raise ValueError(f"--overlap {out.overlap} takes fresh pools / the seed stream only: --start-saves must be "
                             "none (save copies are made through slot restores of one env)")
        if out.harvest:
            raise ValueError(f"--harvest with --overlap {out.overlap} is not supported: anchors are clones in one "
                             "env's pool and anchor starts restore them into any slot, while the two overlap lanes "
                             "have separate pools (run --harvest with --overlap off)")
    out.dual_clip = float(out.dual_clip)
    if not (out.dual_clip == 0.0 or (out.dual_clip > 1.0 and np.isfinite(out.dual_clip))):
        raise ValueError(f"dual_clip {out.dual_clip} must be 0 (off) or a finite number > 1 (Ye et al. 2020 use 3)")
    out.boss_bonus = float(out.boss_bonus)
    if not np.isfinite(out.boss_bonus):
        raise ValueError(f"boss_bonus {out.boss_bonus} must be a finite number (0 = off)")
    out.boss_hp_bonus = float(out.boss_hp_bonus)
    if not np.isfinite(out.boss_hp_bonus):
        raise ValueError(f"boss_hp_bonus {out.boss_hp_bonus} must be a finite number (0 = off)")
    out.boss_hp_min_act = int(out.boss_hp_min_act)
    if out.boss_hp_min_act not in (1, 2, 3):
        raise ValueError(f"boss_hp_min_act {out.boss_hp_min_act} must be 1, 2 or 3")
    out.hp_shaping_coef = float(out.hp_shaping_coef)
    if not (out.hp_shaping_coef >= 0.0 and np.isfinite(out.hp_shaping_coef)):
        raise ValueError(f"hp_shaping_coef {out.hp_shaping_coef} must be a finite number >= 0 (0 = off)")
    out.explore_kinds = format_kinds(parse_kinds(out.explore_kinds))     # canonical, "" = off; raises on bad syntax
    out.explore_eps = float(out.explore_eps)
    if not (0.0 <= out.explore_eps < 1.0):
        raise ValueError(f"explore_eps {out.explore_eps} must be in [0, 1) (0 = off)")
    if out.explore_eps > 0 and not out.explore_kinds and "explore_eps" not in given:
        out.explore_eps = 0.0               # --explore-kinds none on a resume turns an inherited explorer off
    if out.explore_eps > 0 and not out.explore_kinds:
        raise ValueError("--explore-eps > 0 needs --explore-kinds (RunActionKind names, e.g. ChooseRestOption,BuyEntry)")
    if out.explore_kinds and out.explore_eps == 0:
        if "explore_eps" in given:          # an explicit --explore-eps 0 is "off": drop the kinds with it
            out.explore_kinds = ""
        else:                               # kinds without an eps would silently run the control arm
            raise ValueError(f"--explore-kinds {out.explore_kinds} needs --explore-eps E > 0 (eps is 0: no "
                             "exploration would happen); pass --explore-eps, or --explore-kinds none")
    if out.explore_logp not in EXPLORE_LOGP_MODES:
        raise ValueError(f"explore_logp {out.explore_logp!r}: expected one of {EXPLORE_LOGP_MODES}")
    if out.explore_eps > 0 and out.explore_logp == "mixture":
        lim = float(out.clip) / (1.0 + float(out.clip))
        if out.explore_eps >= lim:
            raise ValueError(f"--explore-logp mixture at --explore-eps {out.explore_eps:g} >= clip / (1 + clip) = "
                             f"{lim:.4f}: the policy-drawn rows' start ratio 1 / (1 - E) is outside the clip window, so "
                             "they only get negative-advantage gradient (a drift independent of the advantages; "
                             "sts2train.explore docstring); use --explore-logp decoupled (default) or a smaller E")
    out.explore_push = float(out.explore_push)
    out.explore_push_coef = float(out.explore_push_coef)
    if not (out.explore_push >= 0.0 and np.isfinite(out.explore_push)):
        raise ValueError(f"explore_push {out.explore_push} must be 0 (off) or a finite number > 0 (nats, e.g. 1)")
    if not (out.explore_push_coef >= 0.0 and np.isfinite(out.explore_push_coef)):
        raise ValueError(f"explore_push_coef {out.explore_push_coef} must be a finite number >= 0")
    if out.explore_push > 0 and out.explore_eps == 0:
        if "explore_push" in given:
            raise ValueError(f"--explore-push {out.explore_push:g} needs an explorer (--explore-kinds K --explore-eps E "
                             "> 0 --explore-logp policy): without mixture draws there is nothing to push")
        out.explore_push = 0.0              # a resume that turned the explorer off drops the inherited push with it
    if out.explore_push > 0 and out.explore_logp != "policy":
        raise ValueError(f"--explore-push needs --explore-logp policy (got {out.explore_logp!r}): the push term is "
                         "A x clamp(log pi_new - log pi_old, +-DELTA) with the stored log pi_old of the explored row; "
                         "decoupled / mixture store a different log-prob or weight the advantage")
    out.explore_push_step = float(out.explore_push_step)
    if not (out.explore_push_step >= 0.0 and np.isfinite(out.explore_push_step)):
        raise ValueError(f"explore_push_step {out.explore_push_step} must be 0 (off) or a finite number > 0 (nats per "
                         "step, e.g. 0.5)")
    if out.explore_push_step > 0 and out.explore_push == 0:
        if "explore_push_step" in given:
            raise ValueError(f"--explore-push-step {out.explore_push_step:g} needs --explore-push DELTA > 0 (the trust "
                             "region of the step) with an explorer and --explore-logp policy")
        out.explore_push_step = 0.0         # the inherited push was dropped (explorer off on a resume): so is the step
    if out.explore_push_step > 0 and "explore_push_coef" in given:
        raise ValueError("--explore-push-coef applies to the wave-12 push inside the shared loss; with "
                         "--explore-push-step the push is a separate step of ETA nats and the coefficient is unused: "
                         "pass one of the two")
    out.cycle_cost = float(out.cycle_cost)
    if not (out.cycle_cost >= 0.0 and np.isfinite(out.cycle_cost)):
        raise ValueError(f"cycle_cost {out.cycle_cost} must be a finite number >= 0")
    out.eval_at = parse_eval_at(out.eval_at)
    modes = out.eval_at_modes.split(",") if isinstance(out.eval_at_modes, str) else list(out.eval_at_modes)
    out.eval_at_modes = tuple(m.strip() for m in modes if str(m).strip())
    from .evaluate import parse_mode

    for m in out.eval_at_modes:
        parse_mode(m)                       # ValueError on an unknown mode
    if out.eval_at and not out.eval_at_modes:
        raise ValueError("eval_at is set but eval_at_modes is empty")
    for k in ("eval_at_every", "pin_every", "critic_warmup_updates"):
        if int(getattr(out, k)) < 0:
            raise ValueError(f"{k} {getattr(out, k)} must be >= 0 (0 = off)")
        setattr(out, k, int(getattr(out, k)))
    if out.eval_at_every and not out.eval_at_modes:
        raise ValueError("eval_at_every is set but eval_at_modes is empty")
    resolve_ent_schedule(out, given)
    resolve_kick(out)
    if out.ei:
        from .ei import resolve_ei
        resolve_ei(out)
    return out


def kick_on(cfg) -> bool:
    """Teacher-guided start (wave 22) on: a teacher path and kick_coef > 0 or kick_value_coef > 0."""
    return bool(getattr(cfg, "teacher", "") or "") and (float(getattr(cfg, "kick_coef", 0.0) or 0.0) > 0.0
                                                        or float(getattr(cfg, "kick_value_coef", 0.0) or 0.0) > 0.0)


def resolve_kick(out: TrainConfig) -> None:
    """Validate the teacher-guided start (in place). ``teacher`` "" / "none" / "off" = no teacher; a coefficient > 0
    needs one. Kick on is refused together with --overlap double, --explore-push and --dual-clip (the supported matrix
    stays small: each of them changes the loss / the minibatch arguments), and with a schedule of length 0 (hold +
    anneal = 0: the coefficients would be 0 at every update). A resume inherits all five fields from the checkpoint;
    ``--kick-coef 0 --kick-value-coef 0 --teacher none`` turns it off (no teacher loaded, the pre-wave-22 path)."""
    t = out.teacher
    out.teacher = "" if t is None or str(t).strip().lower() in ("", "none", "off") else str(t)
    for k in ("kick_coef", "kick_value_coef"):
        v = float(getattr(out, k))
        if not (v >= 0.0 and np.isfinite(v)):
            raise ValueError(f"{k} {getattr(out, k)} must be a finite number >= 0 (0 = off)")
        setattr(out, k, v)
    for k in ("kick_hold_updates", "kick_anneal_updates"):
        if int(getattr(out, k)) < 0:
            raise ValueError(f"{k} {getattr(out, k)} must be >= 0")
        setattr(out, k, int(getattr(out, k)))
    if (out.kick_coef > 0 or out.kick_value_coef > 0) and not out.teacher:
        raise ValueError(f"--kick-coef {out.kick_coef:g} / --kick-value-coef {out.kick_value_coef:g}: a kick "
                         "coefficient > 0 needs --teacher CHECKPOINT (pass --kick-coef 0 --kick-value-coef 0 with "
                         "--teacher none to turn the teacher-guided start off)")
    if not kick_on(out):
        return
    if out.kick_hold_updates + out.kick_anneal_updates == 0:
        raise ValueError("the teacher-guided start needs --kick-hold-updates H and / or --kick-anneal-updates N > 0 "
                         "(the coefficients are B0 for updates <= H, then linear to 0 at update H + N)")
    if out.overlap != "off":
        raise ValueError(f"--teacher with --overlap {out.overlap} is not supported (run the teacher-guided start with "
                         "--overlap off)")
    if float(out.explore_push) > 0:
        raise ValueError("--teacher with --explore-push is not supported (the push changes the minibatch arguments "
                         "and the loss; drop one of the two)")
    if float(out.dual_clip) > 0:
        raise ValueError("--teacher with --dual-clip is not supported (drop one of the two)")


def kick_coef_at(cfg, update: int) -> tuple[float, float]:
    """(kick_coef, kick_value_coef) of (1-based, absolute) update `update` (the convention of `ent_coef_at`): the given
    values B0 / BV0 for update <= H (kick_hold_updates), then linear B0 x (H + N - update) / N down to exactly 0 at
    update H + N (N = kick_anneal_updates), 0 afterwards. (0.0, 0.0) when the kick is off."""
    if not kick_on(cfg):
        return 0.0, 0.0
    h, n, u = int(cfg.kick_hold_updates), int(cfg.kick_anneal_updates), int(update)
    if u <= h:
        frac = 1.0
    elif n > 0 and u < h + n:
        frac = (h + n - u) / n
    else:
        frac = 0.0
    return float(cfg.kick_coef) * frac, float(cfg.kick_value_coef) * frac


def load_teacher(path: str, library: ModelSpec, cfg: TrainConfig) -> tuple[Policy, dict]:
    """The frozen teacher of the teacher-guided start (on the CPU) and its record for config.json.

    Built with its own architecture from its checkpoint (`load_checkpoint` with `library`: the model inputs must pass
    `features.check_spec_compat`, a widened checkpoint is widened as for evaluation), with the student's DiscardPotion
    mask (``cfg.mask_drop_potion``) so both mask the same rows, in eval mode with requires_grad False. Refused
    (`SpecMismatch`) when its model inputs are incompatible with the library, its training max_rows differs from the
    student's or its macros differ from the student's (the rows it was trained to rank)."""
    from sts2vec.pool import parse_macros

    p = Path(path)
    if not p.is_file():
        raise SpecMismatch(f"--teacher {path}: no such checkpoint file")
    try:
        teacher, tspec, ck = load_checkpoint(p, "cpu", library=library, mask_drop_potion=bool(cfg.mask_drop_potion))
    except SpecMismatch as e:
        raise SpecMismatch(f"--teacher {path}: {e}") from e
    tcfg = ck.get("config") or {}
    t_rows = int(tcfg.get("max_rows", TrainConfig.max_rows))
    if t_rows != int(cfg.max_rows):
        raise SpecMismatch(f"--teacher {path}: the teacher was trained with max_rows {t_rows}, this run uses "
                           f"{cfg.max_rows} (the candidate rows both distributions range over must be the same)")
    t_mac, s_mac = parse_macros(tcfg.get("macros") or ""), parse_macros(cfg.macros or "")
    if t_mac != s_mac:
        raise SpecMismatch(f"--teacher {path}: the teacher was trained with macros {','.join(t_mac) or 'off'}, this "
                           f"run uses {','.join(s_mac) or 'off'} (pass the teacher's --macros)")
    teacher.eval()
    for q in teacher.parameters():
        q.requires_grad_(False)
    rec = {"path": str(p), "weights_hash": weights_hash(teacher), "checkpoint_weights_hash": ck.get("weights_hash"),
           "arch": teacher.arch, "params": param_count(teacher), "updates": ck.get("updates"),
           "encoder_version": tspec.encoder_version, "model_inputs": ck["spec_compat"]["model_inputs"],
           "widened_enums": ck["spec_compat"]["widened_enums"], "max_rows": t_rows, "macros": ",".join(t_mac),
           "mask_drop_potion": bool(cfg.mask_drop_potion),
           "checkpoint_mask_drop_potion": checkpoint_mask_drop_potion(ck)}
    return teacher, rec


def teacher_targets(teacher: Policy, xb: dict[str, torch.Tensor], amp: bool) -> tuple[torch.Tensor, torch.Tensor]:
    """The teacher's minibatch targets on `xb` (the very batch the student's loss receives): (log-probabilities over
    the candidate rows = log_softmax of its masked logits [B, R], value [B]), float32, no graph (torch.no_grad, the
    student's autocast setting). Masked rows have log-probability ~ -1e9 (probability exactly 0)."""
    with torch.no_grad(), _autocast(amp):
        logits, v = teacher(xb)
    return F.log_softmax(logits.float(), -1), v.float()


def ent_schedule_on(cfg) -> bool:
    return getattr(cfg, "ent_coef_final", None) is not None and int(getattr(cfg, "ent_anneal_updates", 0) or 0) > 0


def resolve_ent_schedule(out: TrainConfig, given: dict) -> None:
    """Validate the entropy schedule (in place). Both --ent-coef-final and --ent-anneal-updates (>= 1) turn it on; one
    without the other is refused. An inherited ent_anneal_start of a resumed schedule that this session turns off is
    dropped; an explicit --ent-anneal-start without a schedule is refused."""
    final, n = out.ent_coef_final, int(out.ent_anneal_updates or 0)
    if "ent_coef_final" in given and final is None and "ent_anneal_updates" not in given:
        n = 0                               # --ent-coef-final none: a resumed schedule off
    if n < 0:
        raise ValueError(f"ent_anneal_updates {n} must be >= 0")
    out.ent_anneal_updates = n
    if (final is None) != (n == 0):
        raise ValueError("the entropy schedule needs both --ent-coef-final X and --ent-anneal-updates N >= 1 "
                         f"(got ent_coef_final {final}, ent_anneal_updates {n})")
    if final is not None:
        out.ent_coef_final = float(final)
        if not (np.isfinite(out.ent_coef_final) and out.ent_coef_final >= 0.0):
            raise ValueError(f"ent_coef_final {final} must be a finite number >= 0")
    if out.ent_anneal_start is not None:
        if final is None:
            if "ent_anneal_start" in given:
                raise ValueError("--ent-anneal-start needs --ent-coef-final and --ent-anneal-updates")
            out.ent_anneal_start = None     # inherited from a resumed schedule this session turns off
        elif int(out.ent_anneal_start) < 0:
            raise ValueError(f"ent_anneal_start {out.ent_anneal_start} must be an update number >= 0")
        else:
            out.ent_anneal_start = int(out.ent_anneal_start)


def ent_coef_at(cfg, update: int) -> float:
    """The entropy coefficient of (1-based) update `update`: cfg.ent_coef without a schedule; with one, linear from
    ent_coef (updates <= ent_anneal_start + 1) to ent_coef_final (updates > ent_anneal_start + ent_anneal_updates):
    ent_coef + (final - ent_coef) * clamp((update - 1 - start) / N, 0, 1)."""
    if not ent_schedule_on(cfg):
        return float(cfg.ent_coef)
    start = int(cfg.ent_anneal_start or 0)
    frac = min(max((int(update) - 1 - start) / int(cfg.ent_anneal_updates), 0.0), 1.0)
    return float(cfg.ent_coef) + (float(cfg.ent_coef_final) - float(cfg.ent_coef)) * frac


def resolve_seeds(out: TrainConfig, given: dict, base: dict | None) -> None:
    """Fill the four seeds and the RNG scheme of a resolved config (in place).

    Fresh run: a seed not given is ``seed``; the scheme is ``legacy`` for --start-mode pool without --init-seed /
    --sample-seed (one torch RNG seeded with ``seed`` serves the model init and the sampling, numpy's minibatch RNG is
    seeded with ``seed``: what the trainer did before, bit for bit), else ``decoupled`` (``seed_rngs``,
    ``init_rng``). Resume: the checkpoint's values are kept unless given; a checkpoint without them ran the legacy
    scheme with init / sample seed = its ``seed`` (env / start seed follow ``seed`` as before: --seed on a resume of
    such a checkpoint still picks the pool family and offsets). --init-seed on a resume must equal the checkpoint's
    (the weights come from it); --sample-seed different from the checkpoint's re-seeds the sampling RNGs."""
    if out.rng_scheme is None:
        out.rng_scheme = "legacy" if base or (out.start_mode == "pool" and out.init_seed is None
                                               and out.sample_seed is None) else "decoupled"
    if out.rng_scheme not in RNG_SCHEMES:
        raise ValueError(f"rng_scheme {out.rng_scheme!r}: expected one of {RNG_SCHEMES}")
    base_seed = int((base or {}).get("seed", out.seed) or 0)
    if base and "init_seed" in given:
        was = base.get("init_seed")
        was = base_seed if was is None else int(was)
        if int(given["init_seed"]) != was:
            raise ValueError(f"--init-seed {given['init_seed']} on a resume: the weights come from the checkpoint "
                             f"(init_seed {was}); fork with the same --init-seed or start a fresh run")
    for k in SEED_FIELDS:
        if getattr(out, k) is None:
            setattr(out, k, base_seed if (base and k in ("init_seed", "sample_seed")) else int(out.seed))
        setattr(out, k, int(getattr(out, k)))


def eval_seedsets(cfg) -> list[str]:
    """The seed sets a run evaluates on: ``eval_seedset`` (with ``eval_every``) and ``eval_at_seedset`` (with
    ``eval_at``); the blind-set gate and the isolation guard's extra sets."""
    out = [cfg.eval_seedset] if getattr(cfg, "eval_every", 0) else []
    if (getattr(cfg, "eval_at", ()) or getattr(cfg, "eval_at_every", 0)) and cfg.eval_at_seedset not in out:
        out.append(cfg.eval_at_seedset)
    return out


def seed_of(cfg, name: str) -> int:
    """A seed field of a (possibly unresolved) config: the field, else ``seed``."""
    v = getattr(cfg, name, None)
    return int(cfg.seed if v is None else v)


def purpose_seed(seed: int, purpose: str) -> int:
    """A 63-bit seed for one use (init / sample / shuffle / baseline) of a user seed: two uses of one value never
    share a random stream."""
    return int.from_bytes(hashlib.sha256(f"sts2train:{purpose}:{int(seed)}".encode()).digest()[:8], "little") >> 1


def seed_rngs(cfg: TrainConfig) -> np.random.Generator:
    """Seed the trainer's sampling RNGs; -> the numpy minibatch RNG. legacy: ``torch.manual_seed(seed)`` (the model
    init draws from the same stream first) and ``default_rng(seed)``; decoupled: torch (every device) from
    ``sample_seed`` ("sample") and numpy from ``sample_seed`` ("shuffle"). The model init does not touch them
    (``init_rng``)."""
    if cfg.rng_scheme == "legacy":
        torch.manual_seed(cfg.seed)
        return np.random.default_rng(cfg.seed)
    torch.manual_seed(purpose_seed(seed_of(cfg, "sample_seed"), "sample"))
    return np.random.default_rng(purpose_seed(seed_of(cfg, "sample_seed"), "shuffle"))


@contextlib.contextmanager
def init_rng(cfg: TrainConfig):
    """Context of the model construction. legacy: nothing (the init consumes the global torch stream seeded by
    ``seed_rngs``); decoupled: its own CPU generator state from ``init_seed`` ("init"), the global CPU state restored
    afterwards and no accelerator RNG touched (the model is built on the CPU), so the init weights depend on
    ``init_seed`` only and the sampling stream does not depend on it."""
    if cfg.rng_scheme == "legacy":
        yield
        return
    with torch.random.fork_rng(devices=[]):
        torch.random.default_generator.manual_seed(purpose_seed(seed_of(cfg, "init_seed"), "init"))
        yield


def parse_eval_at(v) -> tuple[int, ...]:
    """Sorted distinct absolute update numbers (> 0) from "u500,1000" / [500, 1000] / ()."""
    items = v.split(",") if isinstance(v, str) else list(v or ())
    out = set()
    for x in items:
        t = str(x).strip().lower().lstrip("u")
        if not t:
            continue
        if not t.isdigit() or int(t) < 1:
            raise ValueError(f"eval_at: {x!r} is not an update number >= 1")
        out.add(int(t))
    return tuple(sorted(out))


def stat_names(cfg: TrainConfig) -> tuple[str, ...]:
    """Names of the per-minibatch statistics `MinibatchUpdater` returns: STAT_NAMES, then DUAL_STAT_NAMES with
    dual_clip > 0, then PUSH_STAT_NAMES with explore_push > 0, then PUSH_STEP_STAT_NAMES with explore_push_step > 0,
    then AUX_STAT_NAMES with aux_heads, then KICK_STAT_NAMES with the teacher-guided start (kick_on)."""
    return (STAT_NAMES + (DUAL_STAT_NAMES if float(getattr(cfg, "dual_clip", 0.0)) > 0 else ())
            + (PUSH_STAT_NAMES if float(getattr(cfg, "explore_push", 0.0)) > 0 else ())
            + (PUSH_STEP_STAT_NAMES if float(getattr(cfg, "explore_push_step", 0.0)) > 0 else ())
            + (AUX_STAT_NAMES if cfg.aux_heads else ())
            + (KICK_STAT_NAMES if kick_on(cfg) else ()))


def use_static_rows(cfg: TrainConfig) -> bool:
    return cfg.compile != "off" if cfg.static_rows is None else bool(cfg.static_rows)


def config_dict(cfg: TrainConfig) -> dict:
    return {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(cfg).items()}


# ------------------------------------------------------------------------------------------------ checkpoints


def weights_hash(model: torch.nn.Module) -> str:
    h = hashlib.sha256()
    for k, v in sorted(model.state_dict().items()):
        h.update(k.encode())
        h.update(v.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()[:16]


def save_checkpoint(path: Path, model: Policy, spec: ModelSpec, cfg: TrainConfig, extra: dict) -> str:
    """A weights-only checkpoint (eval / tests); training checkpoints add optimizer, counters and RNG states."""
    wh = weights_hash(model)
    state = {k: v.detach().cpu() for k, v in model.state_dict().items()}
    atomic_torch_save({"format": CKPT_FORMAT, "spec": spec.to_json(), "model": state, "config": config_dict(cfg),
                       "arch": model.arch, "weights_hash": wh, **head_record(model), **extra}, path)
    return wh


def head_record(model: Policy) -> dict:
    """{"heads": {output: definition}} for a model with aux heads (what `sts2train eval` can read out), else {}."""
    return {"heads": dict(HEAD_OUTPUTS)} if getattr(model, "aux_heads", False) else {}


def checkpoint_mask_drop_potion(ck: dict | None) -> bool:
    """--mask-drop-potion of a checkpoint's training config (checkpoints from before the option: off)."""
    return bool(((ck or {}).get("config") or {}).get("mask_drop_potion", False))


def load_checkpoint(path, device="cpu", library: ModelSpec | None = None,
                    mask_drop_potion: bool | None = None) -> tuple[Policy, ModelSpec, dict]:
    """A checkpoint's model on `device` (eval mode), its spec and the checkpoint dict.

    The model's DiscardPotion mask (`Policy.set_mask_drop_potion`) is `mask_drop_potion`, None = the checkpoint's
    training config (`checkpoint_mask_drop_potion`), so every path that loads a checkpoint here (sts2train eval, the
    report card, the probe, the lookahead) plays the policy the run trained; ``ck["mask_drop_potion"]`` records it.

    With `library` (the spec of the library the model will run on) the checkpoint must pass
    `features.check_spec_compat` (raises `SpecMismatch` otherwise) and ``ck["spec_compat"]`` holds the record; when it
    widens embedded enums, the model is built from `features.widen_spec` (the checkpoint's spec with the library's
    sizes of those enums) and loads the checkpoint through `model.widen_state_dict` (old rows kept, new rows zero)."""
    ck = torch.load(path, map_location="cpu", weights_only=False)
    spec = ModelSpec.from_json(ck["spec"])
    arch = arch_of(ck.get("arch") or ck.get("config"))
    widened: dict = {}
    if library is not None:
        ck["spec_compat"] = check_spec_compat(spec, library, what="evaluate", inputs_v2=arch["inputs_v2"],
                                              inputs_fool=arch["inputs_fool"], inputs_v3=arch["inputs_v3"], inputs_v4=arch["inputs_v4"])
        widened = ck["spec_compat"]["widened_enums"]
        if widened:
            spec = widen_spec(spec, library, widened)
        if arch["inputs_v2"] and library.card_static is not None:   # v2 reads the library's static card table
            spec.card_static = library.card_static
        if arch["inputs_fool"] and library.card_tags is not None:   # the Fool inputs read the library's tag table
            spec.card_tags = library.card_tags
    model = Policy(spec, **arch)
    model.load_state_dict(widen_state_dict(ck["model"], model, widened) if widened else ck["model"])
    if arch["inputs_effects"]:          # the model keeps its own descriptor tables; a difference is reported
        ck["effects_report"] = effects_report(model)
        if "spec_compat" in ck:
            ck["spec_compat"]["other_differences"] = list(ck["spec_compat"]["other_differences"]) + ck["effects_report"]
    ck["mask_drop_potion"] = checkpoint_mask_drop_potion(ck) if mask_drop_potion is None else bool(mask_drop_potion)
    model.set_mask_drop_potion(ck["mask_drop_potion"])
    torch_dev = "cpu" if str(device).lower() == "mlx" else device
    model.to(torch_dev).eval()
    return model, spec, ck


def effects_report(model: Policy) -> list[str]:
    """Where an effect-descriptor model's tables differ from the library's current ones (`effects.table_report`)."""
    try:
        tables = effects_mod.load_tables()
    except (OSError, ValueError, KeyError) as e:
        return [f"effect tables: the library's current tables cannot be read ({e}); the model keeps its own"]
    return effects_mod.table_report(model.spec.effects, tables)


def make_checkpoint(model: Policy, opt: torch.optim.Optimizer, spec: ModelSpec, cfg: TrainConfig, counters: dict,
                    rng: np.random.Generator, device: torch.device, **extra) -> dict:
    """A resumable training checkpoint: weights, optimizer, counters, RNG states, spec and config."""
    return {"format": CKPT_FORMAT, "spec": spec.to_json(), "config": config_dict(cfg), "arch": model.arch,
            "model": {k: v.detach().cpu() for k, v in model.state_dict().items()}, "weights_hash": weights_hash(model),
            "optimizer": opt.state_dict(), "updates": int(counters.get("updates", 0)),
            "env_steps": int(counters.get("env_steps", 0)), "counters": dict(counters), "rng": _rng_state(rng, device),
            "params": param_count(model), "encoder_version": spec.encoder_version, "saved_at": _now_iso(),
            **head_record(model), **extra}


def restore_checkpoint(ck: dict, model: Policy, opt: torch.optim.Optimizer | None, rng: np.random.Generator | None,
                       device: torch.device, lr: float | None = None, widened=None) -> dict | None:
    """Load weights (strict: parameter shapes must match), optimizer state (moved to the parameters' device) and RNG
    states from a `make_checkpoint` dict. `widened` (enum names, `features.check_spec_compat`'s "widened_enums"): the
    model was built with those enums grown by appended members; their embedding tables take the checkpoint's rows and
    zero rows for the new members (`model.widen_state_dict`), and so do those tables' Adam moments (steps kept).
    Returns what happened to each RNG state (`_set_rng_state`; None without `rng`)."""
    widened = sorted(widened or ())
    model.load_state_dict(widen_state_dict(ck["model"], model, widened) if widened else ck["model"])
    if opt is not None and ck.get("optimizer"):
        opt.load_state_dict(widen_optimizer_state(ck["optimizer"], ck["model"], model, widened) if widened
                            else ck["optimizer"])
        if lr is not None:
            for g in opt.param_groups:
                g["lr"] = lr
    if rng is not None:
        return _set_rng_state(rng, ck.get("rng"), device)
    return None


def widen_optimizer_state(opt_state: dict, ck_model: dict, model: Policy, widened) -> dict:
    """A checkpoint's optimizer state_dict (one parameter group over ``model.parameters()``, as `train` builds it) for
    `model` after `widen_state_dict`: each per-parameter tensor of a widened embedding table that has the checkpoint's
    shape (Adam's exp_avg / exp_avg_sq) gets zero rows for the new members; scalars (step) are kept."""
    names = [n for n, _ in model.named_parameters()]
    params = dict(model.named_parameters())
    out = dict(opt_state)
    out["state"] = dict(opt_state["state"])
    for key in widened_tensors(widened):
        i = names.index(key)
        if i not in out["state"]:
            continue
        old_shape, new_shape = tuple(ck_model[key].shape), tuple(params[key].shape)
        per = dict(out["state"][i])
        for k, v in per.items():
            if torch.is_tensor(v) and tuple(v.shape) == old_shape:
                w = v.new_zeros(new_shape)
                w[: old_shape[0]] = v
                per[k] = w
        out["state"][i] = per
    return out


def v2_spec(spec: ModelSpec, library: ModelSpec) -> ModelSpec:
    """`spec` (a version-1 checkpoint's, widened to `library` if needed) extended by what model inputs version 2 reads
    from `library`: the V2_BUFFERS' shapes and columns, the static card table (columns, shape, rows) and the
    V2_ENUMS' sizes and member names. Everything else (encoder_version included) stays `spec`'s."""
    d, lib = spec.to_json(), library.to_json()
    need = [b for b in V2_BUFFERS + ("card_static",) if b not in lib["shapes"]] + \
        [k for k in V2_ENUMS if k not in lib.get("enum_names", {})]
    if need or lib.get("card_static") is None:
        raise SpecMismatch(f"the library has no {need or ['card_static rows']}: model inputs version 2 needs a library "
                           "from 2026-11-04 on")
    for b in V2_BUFFERS + ("card_static",):
        d["shapes"][b] = list(lib["shapes"][b])
        d["cols"][b] = dict(lib["cols"][b])
    for k in V2_ENUMS:
        d["enums"][k] = lib["enums"][k]
        d["enum_names"][k] = list(lib["enum_names"][k])
    d["card_static"] = lib["card_static"]
    return ModelSpec.from_json(d)


def transplant_checkpoint(src, dst, library: ModelSpec, *, init_seed: int = 0, log=print) -> dict:
    """`sts2train transplant-inputs`: a version-1 checkpoint `src` -> a model inputs version 2 checkpoint `dst` that
    computes the same logits and values (docs/model-inputs-v2-2026-11-14.md).

    The checkpoint must pass `features.check_spec_compat` against `library` (identical or widened inputs; a widened
    checkpoint is widened first, as on resume). The new model has the checkpoint's size knobs and flags plus
    inputs_v2; every old tensor is copied (`model.transplant_state_dict`), the new parameters are the zero outlets and
    the inner reward-choices encoder drawn from `init_seed`. Optimizer (training checkpoints): every old parameter
    keeps its Adam moments and step, the new parameters start fresh (`model.transplant_optimizer_state`). Counters,
    RNG states and the rest of the checkpoint are kept, so `train --resume dst` continues the run's counters; the
    config gains inputs_v2. Returns the transplant record (also stored in dst under "transplant")."""
    src, dst = Path(src), Path(dst)
    ck = torch.load(src, map_location="cpu", weights_only=False)
    arch = arch_of(ck.get("arch") or ck.get("config"))
    if arch["inputs_v2"]:
        raise ValueError(f"{src} already has model inputs version 2")
    spec = ModelSpec.from_json(ck["spec"])
    compat = check_spec_compat(spec, library, what="transplant", inputs_fool=arch["inputs_fool"],
                               inputs_v3=arch["inputs_v3"], inputs_v4=arch["inputs_v4"])
    widened = compat["widened_enums"]
    if widened:
        spec = widen_spec(spec, library, widened)
    old = Policy(spec, **arch)
    old_state = widen_state_dict(ck["model"], old, widened) if widened else ck["model"]
    old.load_state_dict(old_state)                  # strict: the checkpoint is this architecture's version-1 model
    spec2 = v2_spec(spec, library)
    arch2 = dict(arch, inputs_v2=True)
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(int(init_seed))
        model = Policy(spec2, **{k: v for k, v in arch2.items()})
    state, rec = transplant_state_dict(old_state, model)
    model.load_state_dict(state)
    out = dict(ck)
    out.pop("spec_compat", None)
    cfg = dict(ck.get("config") or {})
    cfg["inputs_v2"] = True
    out.update(spec=spec2.to_json(), arch=model.arch, config=cfg,
               model={k: v.detach().cpu() for k, v in model.state_dict().items()}, weights_hash=weights_hash(model),
               params=param_count(model))
    opt_note = "none (weights-only checkpoint)"
    if ck.get("optimizer"):
        opt = ck["optimizer"]
        if widened:
            opt = widen_optimizer_state(opt, ck["model"], old, widened)
        out["optimizer"] = transplant_optimizer_state(opt, [n for n, _ in old.named_parameters()],
                                                      [n for n, _ in model.named_parameters()])
        opt_note = ("old parameters keep their Adam moments and step; the new parameters have no state (Adam starts "
                    "them fresh at their first update)")
    record = {"from": str(src), "from_weights_hash": ck.get("weights_hash") or weights_hash(old),
              "from_params": param_count(old), "params": param_count(model), "updates": ck.get("updates"),
              "init_seed": int(init_seed), "spec_compat": compat, "optimizer": opt_note, **rec,
              "at": _now_iso()}
    out["transplant"] = record
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_torch_save(out, dst)
    log(f"transplant-inputs: {src} ({record['from_params']:,} params, weights {record['from_weights_hash']}) -> {dst} "
        f"({record['params']:,} params, +{rec['new_params']:,} in {len(rec['new'])} new tensors, weights "
        f"{out['weights_hash']}); optimizer: {opt_note}")
    return record


def transplant_effects_checkpoint(src, dst, library: ModelSpec, *, init_seed: int = 0, vocab_names: dict | None = None,
                                  log=print) -> dict:
    """`sts2train transplant-effects`: a checkpoint without effect descriptors `src` -> one that reads them (`dst`) and
    computes the same logits and values (docs/model-effects-2026-11-14.md).

    Like `transplant_checkpoint`: the checkpoint must pass `features.check_spec_compat` against `library` (a widened
    checkpoint is widened first, as on resume: the v0.111.0 student on the v0.113.0 library); the new model has the
    checkpoint's size knobs and flags (inputs_v2 included) plus inputs_effects; every old tensor is copied, the new ones
    are the zero outlets, the encoder drawn from `init_seed` and the library's current descriptor tables (persistent
    buffers: they travel in `dst`; the spec records their versions and hashes). Adam: old parameters keep their
    moments and step, the new ones start fresh. Returns the transplant record (also in dst under "transplant_effects")."""
    src, dst = Path(src), Path(dst)
    ck = torch.load(src, map_location="cpu", weights_only=False)
    arch = arch_of(ck.get("arch") or ck.get("config"))
    if arch["inputs_effects"]:
        raise ValueError(f"{src} already reads effect descriptors")
    spec = ModelSpec.from_json(ck["spec"])
    compat = check_spec_compat(spec, library, what="transplant", inputs_v2=arch["inputs_v2"],
                               inputs_fool=arch["inputs_fool"], inputs_v3=arch["inputs_v3"], inputs_v4=arch["inputs_v4"])
    widened = compat["widened_enums"]
    if widened:
        spec = widen_spec(spec, library, widened)
    if arch["inputs_v2"] and library.card_static is not None:
        spec.card_static = library.card_static
    if arch["inputs_fool"] and library.card_tags is not None:
        spec.card_tags = library.card_tags
    old = Policy(spec, **arch)
    old_state = widen_state_dict(ck["model"], old, widened) if widened else ck["model"]
    old.load_state_dict(old_state)
    tables = effects_mod.load_tables()
    if vocab_names:                     # the library's id lists: the tables must follow them
        effects_mod.check_vocab(tables, vocab_names)
    spec2 = ModelSpec.from_json(copy.deepcopy(spec.to_json()))
    spec2.effects = effects_mod.spec_record(tables, {k: spec2.vocab[k] for k in effects_mod.EFFECT_KINDS})
    arch2 = dict(arch, inputs_effects=True)
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(int(init_seed))
        model = Policy(spec2, **arch2)
    state, rec = transplant_effects_state_dict(old_state, model)
    model.load_state_dict(state)
    out = dict(ck)
    out.pop("spec_compat", None)
    cfg = dict(ck.get("config") or {})
    cfg["inputs_effects"] = True
    out.update(spec=model.spec.to_json(), arch=model.arch, config=cfg,
               model={k: v.detach().cpu() for k, v in model.state_dict().items()}, weights_hash=weights_hash(model),
               params=param_count(model))
    opt_note = "none (weights-only checkpoint)"
    if ck.get("optimizer"):
        opt = ck["optimizer"]
        if widened:
            opt = widen_optimizer_state(opt, ck["model"], old, widened)
        out["optimizer"] = transplant_optimizer_state(opt, [n for n, _ in old.named_parameters()],
                                                      [n for n, _ in model.named_parameters()])
        opt_note = ("old parameters keep their Adam moments and step; the new parameters have no state (Adam starts "
                    "them fresh at their first update)")
    record = {"from": str(src), "from_weights_hash": ck.get("weights_hash") or weights_hash(old),
              "from_params": param_count(old), "params": param_count(model), "updates": ck.get("updates"),
              "init_seed": int(init_seed), "spec_compat": compat, "optimizer": opt_note,
              "descriptor_version": spec2.effects["descriptor_version"], "game_version": spec2.effects["game_version"],
              "tables_source": tables.source, **rec, "at": _now_iso()}
    out["transplant_effects"] = record
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_torch_save(out, dst)
    log(f"transplant-effects: {src} ({record['from_params']:,} params, weights {record['from_weights_hash']}) -> {dst} "
        f"({record['params']:,} params, +{rec['new_params']:,} in {len(rec['new'])} new tensors incl. "
        f"{len(EFFECT_BUFFERS)} table buffers, weights {out['weights_hash']}); descriptors "
        f"{record['game_version']} v{record['descriptor_version']} from {tables.source}"
        + (f"; widened {describe_widened(widened)}" if widened else "") + f"; optimizer: {opt_note}")
    return record


def fool_spec(spec: ModelSpec, library: ModelSpec) -> ModelSpec:
    """`spec` extended by what the inputs for the Fool read from `library`: the FOOL_BUFFERS' shapes and columns, the
    card tag table (columns, shape, rows) and the FOOL_ENUMS' sizes and member names. Everything else (encoder_version
    included) stays `spec`'s."""
    d, lib = spec.to_json(), library.to_json()
    need = [b for b in FOOL_BUFFERS + ("card_tags",) if b not in lib["shapes"]] + \
        [k for k in FOOL_ENUMS if k not in lib.get("enum_names", {})]
    if need or lib.get("card_tags") is None:
        raise SpecMismatch(f"the library has no {need or ['card_tags rows']}: the inputs for the Fool need a library "
                           "from fool/encoder (2026-11-14) on")
    for b in FOOL_BUFFERS + ("card_tags",):
        d["shapes"][b] = list(lib["shapes"][b])
        d["cols"][b] = dict(lib["cols"][b])
    for k in FOOL_ENUMS:
        d["enums"][k] = lib["enums"][k]
        d.setdefault("enum_names", {})[k] = list(lib["enum_names"][k])
    d["card_tags"] = lib["card_tags"]
    return ModelSpec.from_json(d)


def transplant_fool_checkpoint(src, dst, library: ModelSpec, *, log=print) -> dict:
    """`sts2train transplant-fool`: a checkpoint without the inputs for the Fool `src` -> one that reads them (`dst`)
    and computes the same logits and values (docs/fool-training-readiness-2026-11-14.md).

    Like `transplant_effects_checkpoint`: the checkpoint must pass `features.check_spec_compat` against `library` (a
    widened checkpoint is widened first, as on resume); the new model has the checkpoint's size knobs and flags
    (inputs_v2 / inputs_effects included) plus inputs_fool; every old tensor is copied, the four new tensors are the
    zero outlets (no inner encoder, so no init seed). Adam: old parameters keep their moments and step, the outlets
    start fresh. Returns the transplant record (also in dst under "transplant_fool")."""
    src, dst = Path(src), Path(dst)
    ck = torch.load(src, map_location="cpu", weights_only=False)
    arch = arch_of(ck.get("arch") or ck.get("config"))
    if arch["inputs_fool"]:
        raise ValueError(f"{src} already reads the inputs for the Fool")
    spec = ModelSpec.from_json(ck["spec"])
    compat = check_spec_compat(spec, library, what="transplant", inputs_v2=arch["inputs_v2"],
                               inputs_v3=arch["inputs_v3"], inputs_v4=arch["inputs_v4"])
    widened = compat["widened_enums"]
    if widened:
        spec = widen_spec(spec, library, widened)
    if arch["inputs_v2"] and library.card_static is not None:
        spec.card_static = library.card_static
    old = Policy(spec, **arch)
    old_state = widen_state_dict(ck["model"], old, widened) if widened else ck["model"]
    old.load_state_dict(old_state)
    spec2 = fool_spec(spec, library)
    if arch["inputs_effects"]:
        spec2.effects = copy.deepcopy(old.effects_record())
    arch2 = dict(arch, inputs_fool=True)
    model = Policy(spec2, **arch2)
    state, rec = transplant_fool_state_dict(old_state, model)
    model.load_state_dict(state)
    out = dict(ck)
    out.pop("spec_compat", None)
    cfg = dict(ck.get("config") or {})
    cfg["inputs_fool"] = True
    out.update(spec=model.spec.to_json(), arch=model.arch, config=cfg,
               model={k: v.detach().cpu() for k, v in model.state_dict().items()}, weights_hash=weights_hash(model),
               params=param_count(model))
    opt_note = "none (weights-only checkpoint)"
    if ck.get("optimizer"):
        opt = ck["optimizer"]
        if widened:
            opt = widen_optimizer_state(opt, ck["model"], old, widened)
        out["optimizer"] = transplant_optimizer_state(opt, [n for n, _ in old.named_parameters()],
                                                      [n for n, _ in model.named_parameters()])
        opt_note = ("old parameters keep their Adam moments and step; the new parameters have no state (Adam starts "
                    "them fresh at their first update)")
    record = {"from": str(src), "from_weights_hash": ck.get("weights_hash") or weights_hash(old),
              "from_params": param_count(old), "params": param_count(model), "updates": ck.get("updates"),
              "spec_compat": compat, "optimizer": opt_note, **rec, "at": _now_iso()}
    out["transplant_fool"] = record
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_torch_save(out, dst)
    log(f"transplant-fool: {src} ({record['from_params']:,} params, weights {record['from_weights_hash']}) -> {dst} "
        f"({record['params']:,} params, +{rec['new_params']:,} in {len(rec['new'])} new tensors, weights "
        f"{out['weights_hash']})" + (f"; widened {describe_widened(widened)}" if widened else "")
        + f"; optimizer: {opt_note}")
    return record


def _extend_effects(ck: dict, model: Policy, before: dict, old_names: list, tables, src: Path, dst: Path, *,
                    old_tables_dir=None, init_seed: int = 0, log=print) -> dict:
    """refresh-effects --extend (`Policy.extend_effect_tables`): the model keeps what it learned; Adam keeps the
    moments and step of every old parameter (an embedding that grew gets zero moment rows for its new members, as the
    vocabulary widening does), the new parameters start fresh."""
    old_enum_names = None
    if old_tables_dir is not None:
        old_t = effects_mod.load_tables(old_tables_dir)
        if not effects_mod.same_layout(before, old_t.layout):
            raise ValueError(f"--old-tables {old_t.source}: its column layout is not the checkpoint's (descriptor "
                             f"version {old_t.layout['descriptor_version']} vs {before.get('descriptor_version')})")
        bad = []
        for k in effects_mod.EFFECT_KINDS:
            r, t = effects_mod.fit(old_t, k, before["kinds"][k]["rows"])
            if effects_mod.table_hash(r, t) != before["kinds"][k]["hash"]:
                bad.append(k)
        if bad:
            raise ValueError(f"--old-tables {old_t.source}: its {', '.join(bad)} tables are not the checkpoint's (hash "
                             "differs): pass the tables the checkpoint was trained with")
        old_enum_names = old_t.enum_names
    old_params = {n: p.detach().clone() for n, p in model.named_parameters()}
    info = model.extend_effect_tables(tables, old_enum_names=old_enum_names, init_seed=init_seed)
    after = model.spec.effects
    new_names = [n for n, _ in model.named_parameters()]
    params = dict(model.named_parameters())
    kept = [n for n in old_names if n in params]
    if len(kept) != len(old_names):
        raise ValueError(f"refresh-effects --extend: parameters lost {sorted(set(old_names) - set(params))}")
    for n in old_names:                 # every old weight is kept (an embedding that grew: its old rows)
        o, w = old_params[n], params[n].detach()
        if not torch.equal(w[tuple(slice(0, s) for s in o.shape)], o):
            raise ValueError(f"refresh-effects --extend: {n} changed")
    out = dict(ck)
    out.update(spec=model.spec.to_json(), model={k: v.detach().cpu() for k, v in model.state_dict().items()},
               weights_hash=weights_hash(model), params=param_count(model))
    opt_note = "none (weights-only checkpoint)"
    if ck.get("optimizer"):
        opt = ck["optimizer"]
        groups = opt.get("param_groups") or []
        if len(groups) != 1 or list(groups[0]["params"]) != list(range(len(old_names))):
            raise ValueError("refresh-effects --extend: expected one optimizer parameter group over all parameters")
        pos = {n: i for i, n in enumerate(new_names)}
        state = {}
        for i, v in opt.get("state", {}).items():
            n = old_names[i]
            per = dict(v)
            shape = tuple(params[n].shape)
            for key, t in per.items():
                if torch.is_tensor(t) and t.dim() > 0 and tuple(t.shape) == tuple(old_params[n].shape) \
                        and tuple(t.shape) != shape:
                    z = t.new_zeros(shape)
                    z[: t.shape[0]] = t
                    per[key] = z
            state[pos[n]] = per
        g = dict(groups[0])
        g["params"] = list(range(len(new_names)))
        out["optimizer"] = {"state": state, "param_groups": [g]}
        opt_note = (f"{len(state)} old parameters keep their Adam moments and step ({len(info['grown'])} grown embeddings "
                    f"padded with zero moment rows); {len(info['new'])} new parameters start fresh")
    s = info["summary"]
    change = {k: {"from": before["kinds"][k]["hash"], "to": after["kinds"][k]["hash"]} for k in effects_mod.EFFECT_KINDS}
    vocab = tables.vocab
    rec = {"from": str(src), "source": tables.source, "tables": change, "game_version": after["game_version"],
           "at": _now_iso(), "extended": True, "init_seed": int(init_seed),
           "descriptor_version": {"from": before.get("descriptor_version"), "to": after.get("descriptor_version")},
           "columns": {"from": len(before.get("fields", [])), "to": len(after.get("fields", []))},
           "grown_enums": s["grown_enums"], "new_enums": s["new_enums"], "new_columns": len(s["new_columns"]),
           "new_part": s["new_part"], "grown_params": info["grown"], "new_params": info["new"],
           "zero_extensions": info["zero"], "optimizer": opt_note,
           "changed_items": {k: [vocab[k][i] for i in v] for k, v in info["changed"].items()},
           "from_weights_hash": ck.get("weights_hash"), "weights_hash": out["weights_hash"]}
    out.setdefault("effects_refresh", []).append(rec)
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_torch_save(out, dst)
    nchg = {k: len(v) for k, v in info["changed"].items()}
    log(f"refresh-effects --extend: {src} -> {dst}: descriptor version {rec['descriptor_version']['from']} -> "
        f"{rec['descriptor_version']['to']}, {rec['columns']['from']} -> {rec['columns']['to']} columns "
        f"({len(s['new_columns'])} new); grown enums {s['grown_enums'] or 'none'}; new enums {s['new_enums'] or 'none'}; "
        f"items whose descriptor changed {nchg}; every old weight kept, {len(info['grown'])} embeddings grew (new rows "
        f"zero), {len(info['zero'])} zero first-layer extensions, {len(info['new']) - len(info['zero'])} new column "
        f"modules (seed {init_seed}); optimizer: {opt_note}; weights {rec['from_weights_hash']} -> {rec['weights_hash']}")
    return change


def v3_spec(spec: ModelSpec, library: ModelSpec) -> ModelSpec:
    """`spec` extended by what inputs v3 read from `library`: the V3_BUFFERS' shapes and columns (no enum, no
    vocabulary, no table). Everything else (encoder_version included) stays `spec`'s."""
    d, lib = spec.to_json(), library.to_json()
    need = [b for b in V3_BUFFERS if b not in lib["shapes"] or b not in lib["cols"]]
    if need:
        raise SpecMismatch(f"the library has no {need}: inputs v3 need a library from inputs v3 (2026-11-15) on")
    for b in V3_BUFFERS:
        d["shapes"][b] = list(lib["shapes"][b])
        d["cols"][b] = dict(lib["cols"][b])
    return ModelSpec.from_json(d)


def transplant_v3_checkpoint(src, dst, library: ModelSpec, *, log=print) -> dict:
    """`sts2train transplant-v3`: a checkpoint without inputs v3 `src` -> one that reads them (`dst`) and computes the
    same logits, values and aux heads (docs/model-inputs-v3-2026-11-15.md).

    Like `transplant_fool_checkpoint`: the checkpoint must pass `features.check_spec_compat` against `library` (a
    widened checkpoint is widened first, as on resume); the new model has the checkpoint's size knobs and flags
    (inputs_v2 / inputs_effects / inputs_fool included) plus inputs_v3; every old tensor is copied, the three new
    tensors are the zero outlets (no inner encoder, so no init seed). Adam: old parameters keep their moments and step,
    the outlets start fresh. Returns the transplant record (also in dst under "transplant_v3")."""
    src, dst = Path(src), Path(dst)
    ck = torch.load(src, map_location="cpu", weights_only=False)
    arch = arch_of(ck.get("arch") or ck.get("config"))
    if arch["inputs_v3"]:
        raise ValueError(f"{src} already reads inputs v3")
    spec = ModelSpec.from_json(ck["spec"])
    compat = check_spec_compat(spec, library, what="transplant", inputs_v2=arch["inputs_v2"],
                               inputs_fool=arch["inputs_fool"])
    widened = compat["widened_enums"]
    if widened:
        spec = widen_spec(spec, library, widened)
    if arch["inputs_v2"] and library.card_static is not None:
        spec.card_static = library.card_static
    if arch["inputs_fool"] and library.card_tags is not None:
        spec.card_tags = library.card_tags
    old = Policy(spec, **arch)
    old_state = widen_state_dict(ck["model"], old, widened) if widened else ck["model"]
    old.load_state_dict(old_state)
    spec2 = v3_spec(spec, library)
    if arch["inputs_effects"]:
        spec2.effects = copy.deepcopy(old.effects_record())
    arch2 = dict(arch, inputs_v3=True)
    model = Policy(spec2, **arch2)
    state, rec = transplant_v3_state_dict(old_state, model)
    model.load_state_dict(state)
    out = dict(ck)
    out.pop("spec_compat", None)
    cfg = dict(ck.get("config") or {})
    cfg["inputs_v3"] = True
    out.update(spec=model.spec.to_json(), arch=model.arch, config=cfg,
               model={k: v.detach().cpu() for k, v in model.state_dict().items()}, weights_hash=weights_hash(model),
               params=param_count(model))
    opt_note = "none (weights-only checkpoint)"
    if ck.get("optimizer"):
        opt = ck["optimizer"]
        if widened:
            opt = widen_optimizer_state(opt, ck["model"], old, widened)
        out["optimizer"] = transplant_optimizer_state(opt, [n for n, _ in old.named_parameters()],
                                                      [n for n, _ in model.named_parameters()])
        opt_note = ("old parameters keep their Adam moments and step; the new parameters have no state (Adam starts "
                    "them fresh at their first update)")
    record = {"from": str(src), "from_weights_hash": ck.get("weights_hash") or weights_hash(old),
              "from_params": param_count(old), "params": param_count(model), "updates": ck.get("updates"),
              "spec_compat": compat, "optimizer": opt_note, **rec, "at": _now_iso()}
    out["transplant_v3"] = record
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_torch_save(out, dst)
    log(f"transplant-v3: {src} ({record['from_params']:,} params, weights {record['from_weights_hash']}) -> {dst} "
        f"({record['params']:,} params, +{rec['new_params']:,} in {len(rec['new'])} new tensors, weights "
        f"{out['weights_hash']})" + (f"; widened {describe_widened(widened)}" if widened else "")
        + f"; optimizer: {opt_note}")
    return record


def v4_spec(spec, library, model=None):
    from .resolved import compile_plan
    d = copy.deepcopy(spec.to_json())
    for b in ("arrows", "enemy_arrows", "hand_calc", "reward_choices", "card_tags"):
        d["shapes"][b] = library.shapes[b]
        d["cols"][b] = library.cols[b]
    d["card_tags"] = library.card_tags
    d["enum_names"]["CardTag"] = library.enum_names["CardTag"]
    d["enums"]["CardTag"] = library.enums["CardTag"]
    result = ModelSpec.from_json(d)
    result.resolved_v4 = compile_plan(result, model)
    return result


def transplant_v4_checkpoint(src, dst, library: ModelSpec, *, log=print) -> dict:
    """`sts2train transplant-v4`: a checkpoint without inputs v4 `src` -> one that reads them (`dst`) and computes the
    same logits, values and aux heads (docs/model-inputs-v4-2026-11-16.md).

    Like `transplant_fool_checkpoint`: the checkpoint must pass `features.check_spec_compat` against `library` (a
    widened checkpoint is widened first, as on resume); the new model has the checkpoint's size knobs and flags
    (inputs_v2 / inputs_effects / inputs_fool included) plus inputs_v4; every old tensor is copied, the six new
    tensors are the zero outlets (no inner encoder, so no init seed). Adam: old parameters keep their moments and step,
    the outlets start fresh. Returns the transplant record (also in dst under "transplant_v4")."""
    src, dst = Path(src), Path(dst)
    ck = torch.load(src, map_location="cpu", weights_only=False)
    arch = arch_of(ck.get("arch") or ck.get("config"))
    if arch["inputs_v4"]:
        raise ValueError(f"{src} already reads inputs v4")
    spec = ModelSpec.from_json(ck["spec"])
    compat = check_spec_compat(spec, library, what="transplant", inputs_v2=arch["inputs_v2"],
                               inputs_fool=arch["inputs_fool"], inputs_v3=arch["inputs_v3"])
    widened = compat["widened_enums"]
    if widened:
        spec = widen_spec(spec, library, widened)
    if arch["inputs_v2"] and library.card_static is not None:
        spec.card_static = library.card_static
    if arch["inputs_fool"] and library.card_tags is not None:
        spec.card_tags = library.card_tags
    old = Policy(spec, **arch)
    old_state = widen_state_dict(ck["model"], old, widened) if widened else ck["model"]
    old.load_state_dict(old_state)
    spec2 = v4_spec(spec, library, old)
    if arch["inputs_effects"]:
        spec2.effects = copy.deepcopy(old.effects_record())
    arch2 = dict(arch, inputs_v4=True)
    model = Policy(spec2, **arch2)
    state, rec = transplant_v4_state_dict(old_state, model)
    model.load_state_dict(state)
    out = dict(ck)
    out.pop("spec_compat", None)
    cfg = dict(ck.get("config") or {})
    cfg["inputs_v4"] = True
    out.update(spec=model.spec.to_json(), arch=model.arch, config=cfg,
               model={k: v.detach().cpu() for k, v in model.state_dict().items()}, weights_hash=weights_hash(model),
               params=param_count(model))
    opt_note = "none (weights-only checkpoint)"
    if ck.get("optimizer"):
        opt = ck["optimizer"]
        if widened:
            opt = widen_optimizer_state(opt, ck["model"], old, widened)
        out["optimizer"] = transplant_optimizer_state(opt, [n for n, _ in old.named_parameters()],
                                                      [n for n, _ in model.named_parameters()])
        opt_note = ("old parameters keep their Adam moments and step; the new parameters have no state (Adam starts "
                    "them fresh at their first update)")
    record = {"from": str(src), "from_weights_hash": ck.get("weights_hash") or weights_hash(old),
              "from_params": param_count(old), "params": param_count(model), "updates": ck.get("updates"),
              "spec_compat": compat, "optimizer": opt_note, **rec, "at": _now_iso()}
    out["transplant_v4"] = record
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_torch_save(out, dst)
    log(f"transplant-v4: {src} ({record['from_params']:,} params, weights {record['from_weights_hash']}) -> {dst} "
        f"({record['params']:,} params, +{rec['new_params']:,} in {len(rec['new'])} new tensors, weights "
        f"{out['weights_hash']})" + (f"; widened {describe_widened(widened)}" if widened else "")
        + f"; optimizer: {opt_note}")
    return record


def refresh_effects_checkpoint(src, dst, *, tables_dir=None, new_layout: bool = False, init_seed: int = 0,
                               extend: bool = False, old_tables_dir=None, log=print) -> dict:
    """`sts2train refresh-effects`: replace an effect-descriptor checkpoint's tables by the library's current ones
    (`tables_dir`, default `effects.effects_dir()`; the rows are the first ones of each table, as many as the
    checkpoint's vocabulary). Same column layout: everything else is kept. Another layout (a checkpoint with
    descriptor-version-2 tables and the library's version-4 ones) needs `new_layout`: the encoder is rebuilt for the new
    layout from `init_seed` and the outlets are zeroed (the model then computes exactly the model without effect
    descriptors; `Policy.set_effect_tables`); the optimizer keeps the state of every other parameter, the encoder and
    the outlets start fresh. A layout that only appends to the checkpoint's (descriptor version 6 -> 7: enum members
    appended, columns added) takes `extend` instead: everything learned is kept and the model computes bit-identical
    outputs for every item whose row did not change (`_extend_effects`, `Policy.extend_effect_tables`;
    `old_tables_dir` = the tables the checkpoint was trained with, to check that the enums only appended).
    Returns {kind: {"from", "to"}}."""
    src, dst = Path(src), Path(dst)
    ck = torch.load(src, map_location="cpu", weights_only=False)
    arch = arch_of(ck.get("arch") or ck.get("config"))
    if arch["inputs_v4"]:
        raise ValueError("refresh-effects on v4 requires explicit rule revalidation")
    if not arch["inputs_effects"]:
        raise ValueError(f"{src} does not read effect descriptors (convert it with `sts2train transplant-effects`)")
    spec = ModelSpec.from_json(ck["spec"])
    model = Policy(spec, **arch)
    model.load_state_dict(ck["model"])
    before = copy.deepcopy(model.spec.effects)
    old_names = [n for n, _ in model.named_parameters()]
    tables = effects_mod.load_tables(tables_dir)
    if extend and new_layout:
        raise ValueError("refresh-effects: --extend keeps the learned encoder, --new-layout throws it away; pick one")
    if extend and not effects_mod.same_layout(before, tables.layout):
        return _extend_effects(ck, model, before, old_names, tables, src, dst, old_tables_dir=old_tables_dir,
                               init_seed=init_seed, log=log)
    if not new_layout and not effects_mod.same_layout(before, tables.layout):
        raise ValueError(
            f"the tables of {tables.source} have another column layout than the model's (descriptor version "
            f"{tables.layout['descriptor_version']} vs {before.get('descriptor_version')}): `sts2train refresh-effects "
            "--extend` keeps what the model learned when the new layout only appends (enum members, columns); "
            "`--new-layout` rebuilds the encoder and zeroes the outlets")
    info = model.set_effect_tables(tables, new_layout=new_layout, init_seed=init_seed)
    after = model.spec.effects
    change = {k: {"from": before["kinds"][k]["hash"], "to": after["kinds"][k]["hash"]} for k in effects_mod.EFFECT_KINDS}
    out = dict(ck)
    out.update(spec=model.spec.to_json(), model={k: v.detach().cpu() for k, v in model.state_dict().items()},
               weights_hash=weights_hash(model))
    rec = {"from": str(src), "source": tables.source, "tables": change, "game_version": after["game_version"],
           "at": _now_iso()}
    if info["layout_changed"]:
        rec.update(layout_changed=True, descriptor_version={"from": before.get("descriptor_version"),
                                                            "to": after.get("descriptor_version")},
                   columns={"from": len(before.get("fields", [])), "to": len(after.get("fields", []))},
                   outlets_were_zero=info["outlets_were_zero"], init_seed=int(init_seed))
        out["params"] = param_count(model)
        out["config"] = dict(ck.get("config") or {})
        if ck.get("optimizer"):
            fresh = lambda n: n.startswith("eff_enc.") or n.split(".")[0] in EFFECT_OUTLETS  # noqa: E731
            new_names = [n for n, _ in model.named_parameters()]
            pos = {n: i for i, n in enumerate(new_names)}
            opt = ck["optimizer"]
            g = dict(opt["param_groups"][0])
            g["params"] = list(range(len(new_names)))
            out["optimizer"] = {"state": {pos[old_names[i]]: v for i, v in opt.get("state", {}).items()
                                          if not fresh(old_names[i]) and old_names[i] in pos},
                                "param_groups": [g]}
    out.setdefault("effects_refresh", []).append(rec)
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_torch_save(out, dst)
    if info["layout_changed"]:
        log(f"refresh-effects: column layout changed (descriptor version {rec['descriptor_version']['from']} -> "
            f"{rec['descriptor_version']['to']}, {rec['columns']['from']} -> {rec['columns']['to']} columns): encoder "
            f"rebuilt (seed {init_seed}), outlets zeroed (they were {'zero' if info['outlets_were_zero'] else 'NON-ZERO: what the old encoder taught them is dropped'})")
    log(f"refresh-effects: {src} -> {dst}: tables of {tables.source} ({after['game_version']}); "
        + "; ".join(f"{k} {v['from']} -> {v['to']}" + (" (same)" if v["from"] == v["to"] else "")
                    for k, v in change.items()))
    return change


def _rng_state(rng: np.random.Generator, device: torch.device) -> dict:
    st = {"numpy": rng.bit_generator.state, "torch": torch.get_rng_state()}
    if device.type == "cuda":
        st["cuda"] = torch.cuda.get_rng_state_all()
    if device.type == "mps" and hasattr(torch, "mps"):
        try:
            st["mps"] = torch.mps.get_rng_state()
        except Exception:
            pass
    return st


def _set_rng_state(rng: np.random.Generator, st: dict, device: torch.device) -> dict:
    """Write a checkpoint's RNG states back; -> {"numpy", "torch", "cuda"[, "mps"]: "ok" | "failed" | "absent"}
    (absent: not in the checkpoint, or not this device's; a failed accelerator state is reported, not raised)."""
    out = {"numpy": "absent", "torch": "absent", "cuda": "absent"}
    if not st:
        return out
    if "numpy" in st:
        rng.bit_generator.state = st["numpy"]
        out["numpy"] = "ok"
    if "torch" in st:
        torch.set_rng_state(st["torch"])
        out["torch"] = "ok"
    if device.type == "cuda" and "cuda" in st:
        try:
            torch.cuda.set_rng_state_all(st["cuda"])
            out["cuda"] = "ok"
        except Exception:
            out["cuda"] = "failed"
    if device.type == "mps":
        out["mps"] = "absent"
        if "mps" in st:
            try:
                torch.mps.set_rng_state(st["mps"])
                out["mps"] = "ok"
            except Exception:
                out["mps"] = "failed"
    return out


# ------------------------------------------------------------------------------------------------ env / device


def env_kwargs(cfg: TrainConfig, seed_text: str, env_cls=VecEnv) -> dict:
    """VecEnv keyword arguments; `floor_step_cap` only when set, and an error if this VecEnv does not take it. With
    `start_saves` the pool starts empty: `startpool.start_pool_from_config` adds the fresh and save entries. Stream
    mode: an empty pool and no auto-reset (`seedstream.StreamEnv` starts every episode), a template cache for the
    lookahead."""
    if getattr(cfg, "start_mode", "pool") == "stream":
        kw = dict(threads=cfg.threads or os.cpu_count() or 8, step_cap=cfg.step_cap, auto_reset=False,
                  seed_text=seed_text, pool=None,
                  pool_cache=max(4096, 2 * max(lookahead_of(cfg), max_lookahead(cfg.envs)) + 64))
    else:
        pool = PoolSpec(characters=tuple(cfg.characters), ascension=cfg.ascension,
                        count=0 if uses_start_saves(cfg) else cfg.pool, seed_prefix=f"TRAIN{seed_of(cfg, 'env_seed')}")
        kw = dict(threads=cfg.threads or os.cpu_count() or 8, step_cap=cfg.step_cap, auto_reset=True,
                  seed_text=seed_text, pool=pool, pool_cache=max(4096, cfg.pool))
    if cfg.floor_step_cap is not None:
        if "floor_step_cap" not in inspect.signature(env_cls.__init__).parameters:
            raise ValueError("floor_step_cap is set but this sts2vec VecEnv has no floor_step_cap parameter "
                             "(install an sts2vec with the stall truncation, or drop --floor-step-cap)")
        kw["floor_step_cap"] = int(cfg.floor_step_cap)
    if getattr(cfg, "macros", ""):
        if "macros" not in inspect.signature(env_cls.__init__).parameters:
            raise ValueError("macros is set but this sts2vec VecEnv has no macros parameter (install an sts2vec with "
                             "the room macros, or drop --macros)")
        kw["macros"] = cfg.macros
    return kw


def effective_floor_step_cap(env) -> int:
    """The floor stall cap the env enforces (0 = none): ``VecEnv.floor_step_cap`` when the library implements it."""
    if not getattr(env.schema, "supports_floor_step_cap", False):
        return 0
    return int(getattr(env, "floor_step_cap", 0) or 0)


def resume_compat(resume: dict, log=print) -> dict:
    """Check a resume checkpoint's spec against the library sts2vec loads (before any env exists, so a refused resume
    leaves the run directory untouched): `features.check_spec_compat`, raising `SpecMismatch` with every difference in
    the model's inputs. Returns the compat record for config.json (``model_inputs`` identical / widened)."""
    compat = check_spec_compat(resume["spec"], ModelSpec.from_schema(schema_of(load())), what="resume",
                               inputs_v2=arch_of(resume.get("arch") or resume.get("config"))["inputs_v2"],
                               inputs_fool=arch_of(resume.get("arch") or resume.get("config"))["inputs_fool"],
                               inputs_v3=arch_of(resume.get("arch") or resume.get("config"))["inputs_v3"],
                               inputs_v4=arch_of(resume.get("arch") or resume.get("config"))["inputs_v4"])
    if compat["other_differences"] or compat["widened_enums"]:
        inputs = "identical"
        if compat["widened_enums"]:
            inputs = (f"identical except for widened enums: {describe_widened(compat['widened_enums'])} (the "
                      "checkpoint's embedding rows are kept, the new rows start at zero)")
        log(f"resume across encoder versions: checkpoint {compat['checkpoint_encoder_version']} -> library "
            f"{compat['library_encoder_version']}; the model's inputs are {inputs}; other differences (not read by "
            f"the model): {'; '.join(compat['other_differences']) or 'none'}")
    return compat


class CompiledMismatchError(RuntimeError):
    """The torch.compile'd update / forward computes something else than eager (`check_compiled`)."""


class BigLocalRunError(RuntimeError):
    """A model too big for a cpu / mps box (see `check_local_size`)."""


def check_local_size(cfg: TrainConfig, n_params: int, act_per_sample: float, device: torch.device) -> None:
    """Refuse cpu / mps training of a model above LOCAL_PARAM_LIMIT parameters or of the large preset unless
    `allow_big_local` (the large preset is for --device cuda: one fp32 minibatch of 4096 saves ~30 GiB)."""
    if device.type not in ("cpu", "mps") or cfg.allow_big_local:
        return
    if n_params <= LOCAL_PARAM_LIMIT and cfg.preset != "large":
        return
    gib = act_per_sample * cfg.minibatch / 2 ** 30
    raise BigLocalRunError(
        f"refusing to train a {n_params:,}-parameter model" + (f" (preset {cfg.preset})" if cfg.preset else "")
        + f" on {device.type}: one PPO minibatch of {cfg.minibatch} saves an estimated {gib:.1f} GiB of activations "
        f"(fp32{', trunk checkpointing' if cfg.grad_ckpt else ''}; {act_per_sample / 2 ** 20:.2f} MiB/sample) on top of "
        f"the rollout store. Models above {LOCAL_PARAM_LIMIT:,} parameters and the large preset are for --device cuda; "
        f"use --preset smoke or small for a local smoke, or pass --allow-big-local to override.")


def cap_mps_memory(log=print) -> None:
    """Default the MPS allocator's high watermark to MPS_HIGH_WATERMARK (and the low one below it, which torch
    requires) unless set; must run before the first MPS allocation of the process."""
    hi = os.environ.setdefault("PYTORCH_MPS_HIGH_WATERMARK_RATIO", MPS_HIGH_WATERMARK)
    if "PYTORCH_MPS_LOW_WATERMARK_RATIO" not in os.environ:
        with contextlib.suppress(ValueError):
            os.environ["PYTORCH_MPS_LOW_WATERMARK_RATIO"] = f"{min(float(hi), 1.4) * 0.8:.3f}"
    log(f"MPS memory caps: high watermark {os.environ['PYTORCH_MPS_HIGH_WATERMARK_RATIO']}, low "
        f"{os.environ.get('PYTORCH_MPS_LOW_WATERMARK_RATIO')} (PYTORCH_MPS_*_WATERMARK_RATIO)")


def pick_device(name: str) -> torch.device:
    if str(name).lower() == "mlx":
        from .mlx_backend import mlx_available
        if not mlx_available():
            raise RuntimeError("--device mlx requires Apple Silicon macOS with `mlx` installed")
        return torch.device("cpu")
    if name == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda")
        if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")
    dev = torch.device(name)
    if dev.type == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("--device cuda but torch.cuda.is_available() is False")
    if dev.type == "mps" and not (getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()):
        raise RuntimeError("--device mps but the MPS backend is not available")
    return dev


def gpu_memory(device: torch.device | str) -> dict:
    if isinstance(device, str) and device.lower() == "mlx":
        from .mlx_backend import mlx_memory_stats
        return mlx_memory_stats()
    mb = 2 ** 20
    if device.type == "cuda":
        return {"gpu_mem_alloc_mb": round(torch.cuda.memory_allocated(device) / mb, 1),
                "gpu_mem_peak_mb": round(torch.cuda.max_memory_allocated(device) / mb, 1),
                "gpu_mem_reserved_mb": round(torch.cuda.memory_reserved(device) / mb, 1)}
    if device.type == "mps":
        with contextlib.suppress(Exception):
            return {"gpu_mem_alloc_mb": round(torch.mps.current_allocated_memory() / mb, 1),
                    "gpu_mem_reserved_mb": round(torch.mps.driver_allocated_memory() / mb, 1)}
    return {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def random_baseline(env: VecEnv, tracker: ProgressTracker, steps: int, seed: int, starts=None) -> dict:
    """Uniform-random policy on the training env (same pool/tracker): finished-episode floor and progress (split by
    fresh / save start when `starts`, the trainer's StartPool, is given)."""
    rng = np.random.default_rng(seed)
    obs = env.reset()
    tracker.observe(obs["aux"])
    start = env.info()["start_entry"].copy()
    eps = []
    errs = 0
    for _ in range(steps):
        obs, rew, term, trunc, status, info = env.step(random_actions(rng, obs["cand_n"]))
        done = (term | trunc).astype(bool)
        errs += int(np.count_nonzero(status & ERR_BITS))
        fin = tracker.finished(done, info["last_episode"])
        for e in fin:
            e["start_entry"] = int(start[e["slot"]])
        eps += fin
        tracker.observe(obs["aux"])
        start = info["start_entry"].copy()
    prog = [e["progress"] for e in eps if e["progress"] is not None]
    split = {k: v for k, v in split_stats(eps, starts).items() if k.split("_", 1)[1] in
             ("episodes", "wins", "progress_mean", "floor_mean")}
    return {"steps": steps, "episodes": len(eps), "floor_mean": float(np.mean([e["floor"] for e in eps])) if eps else None,
            "progress_mean": float(np.mean(prog)) if prog else None, "wins": sum(e["win"] for e in eps),
            "sim_error_or_gap": errs, **split}


def best_skip_reason(row: dict | None) -> str | None:
    """Why an eval row cannot become ``best_eval`` / ``best.pt`` (None = it can): the evaluation failed (``error``), it
    has no progress mean, not every game's history replayed (``replayable`` != ``games``: the replay audit failed, so
    the score is not reproducible), or a game ended ``crashed`` (SIM_ERROR / CONTENT_GAP) or ``error`` (a live slot
    without candidates). Among the remaining rows the highest ``progress_mean`` is best."""
    if not row:
        return "no eval"
    if row.get("error"):
        return f"evaluation failed: {row['error']}"
    if row.get("progress_mean") is None:
        return "no progress mean"
    games, replayable = row.get("games"), row.get("replayable")
    if not games or replayable != games:
        return f"replay audit: {replayable}/{games} games replayable"
    bad = [f"{n} {k}" for k in ("crashed", "error") if (n := int((row.get("results") or {}).get(k) or 0))]
    return f"games ended {', '.join(bad)}" if bad else None


def is_new_best(row: dict, best: dict | None, metric: str = "progress") -> bool:
    """Whether eval `row` replaces `best` as ``best_eval`` / ``best.pt``: `row` is clean (`best_skip_reason`) and there
    is no clean best yet (none, or one kept from before this rule that is not clean) or `row` beats `best` on the
    selected metric (``progress``: highest ``progress_mean``; ``win_rate``: highest ``wins/games``, tie-broken by
    ``progress_mean``; an exact tie keeps the earlier one)."""
    if best_skip_reason(row) is not None:
        return False
    if best is None or best_skip_reason(best) is not None:
        return True
    if metric == "win_rate":
        r_wr = float(row.get("wins", 0) or 0) / float(max(1, int(row.get("games", 1) or 1)))
        b_wr = float(best.get("wins", 0) or 0) / float(max(1, int(best.get("games", 1) or 1)))
        if r_wr != b_wr:
            return r_wr > b_wr
    return row["progress_mean"] > best["progress_mean"]


def _mean(xs) -> float | None:
    return float(np.mean(xs)) if len(xs) else None


def _episode_stats(eps: list[dict]) -> dict:
    prog = [e["progress"] for e in eps if e.get("progress") is not None]
    acts: dict[int, int] = {}
    for e in eps:
        acts[e["act"]] = acts.get(e["act"], 0) + 1
    n = len(eps)
    wins = sum(1 for e in eps if e["win"])
    return {"episodes": n, "wins": wins, "win_rate": wins / n if n else None, "progress_mean": _mean(prog),
            "progress_median": float(np.median(prog)) if prog else None,
            "floor_mean": _mean([e["floor"] for e in eps]), "return_mean": _mean([e["return"] for e in eps]),
            "steps_per_episode": _mean([e["steps"] for e in eps]), "act_reached": dict(sorted(acts.items()))}


# ------------------------------------------------------------------------------------------------ PPO step


def _autocast(amp: bool, device_type: str | None = None):
    if not amp:
        return contextlib.nullcontext()
    dt = device_type or ("cuda" if torch.cuda.is_available() else ("mps" if (getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()) else "cpu"))
    return torch.autocast(dt, dtype=torch.bfloat16) if dt in ("cuda", "mps") else contextlib.nullcontext()


def ppo_surrogate(newlogp: torch.Tensor, oldlogp: torch.Tensor, madv: torch.Tensor, *, clip: float,
                  dual_clip: float = 0.0, exclude: torch.Tensor | None = None
                  ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor | None]:
    """The PPO policy term: (pg = -mean surrogate, ratio, log ratio, dual-clip hit mask or None when off).

    Log-ratio guard (always on): logr = (newlogp - oldlogp).clamp(max=LOG_RATIO_MAX) before exp, so the ratio never
    overflows to inf and an A == 0 sample never yields inf x 0 = nan (run w9-e, 2026-11-06 06:35 EST: --explore-logp
    policy stores log pi_old of explored rows the policy gives ~0 probability, approx_kl 2.9e12 then nan). For
    logr <= LOG_RATIO_MAX the clamp is an exact no-op (values and gradient pass through unchanged: bit-identical to the
    unclamped formula); only rows above the bound differ (previously inf / nan or a ratio > 4.9e8).

    `dual_clip` c > 1 (Ye et al. 2020, dual-clip PPO): for A < 0 the surrogate min(r A, clip(r) A), unbounded below as
    r grows, becomes max(min(r A, clip(r) A), c A); A >= 0 unchanged. 0 = off: exactly the standard clipped objective
    (no extra ops on that path).

    `exclude` ([B] bool, --explore-push): those samples' surrogate term is 0 (torch.where: no gradient, no nan) and they
    are never counted as dual-clip hits; the mean stays over the whole minibatch, so every other sample's contribution
    is exactly what it is without `exclude`. None = no extra ops."""
    logr = (newlogp - oldlogp).clamp(max=LOG_RATIO_MAX)
    ratio = logr.exp()
    surr = torch.min(ratio * madv, ratio.clamp(1 - clip, 1 + clip) * madv)
    hit = None
    if dual_clip > 0:
        floor = dual_clip * madv
        neg = madv < 0
        hit = neg & (surr < floor)
        surr = torch.where(neg, torch.max(surr, floor), surr)
    if exclude is not None:
        surr = torch.where(exclude, torch.zeros_like(surr), surr)
        if hit is not None:
            hit = hit & ~exclude
    return -surr.mean(), ratio, logr, hit


def explore_push_term(newlogp: torch.Tensor, oldlogp: torch.Tensor, madv: torch.Tensor, explored: torch.Tensor, *,
                      delta: float) -> tuple[torch.Tensor, torch.Tensor]:
    """The bounded push of --explore-push DELTA (wave 12) -> (L_push, [push_share, push_clamped, push_dlogp, push_loss]).

    L_push = -mean over the explored samples of A x clamp(logp_new - logp_old, -DELTA, +DELTA): gradient A x grad log pi
    while |logp_new - logp_old| < DELTA, zero beyond (clamp's backward), i.e. a per-update trust region of DELTA nats per
    explored row, independent of the ratio exp(logp_new - logp_old) (which for a row at log pi ~ -80 is meaningless)
    and robust to bf16 noise on extreme logits. Non-explored samples contribute nothing (torch.where; a -inf /
    huge log ratio there cannot leak a nan). The mean is over the explored samples (0 when the minibatch has none).
    Statistics: push_share = explored / minibatch, push_clamped = share of explored with |dlogp| >= DELTA, push_dlogp =
    their mean (unclamped) dlogp, push_loss = L_push (before explore_push_coef)."""
    zero = torch.zeros_like(newlogp)
    dl = torch.where(explored, newlogp - oldlogp, zero)
    n_ex = explored.sum()
    den = n_ex.clamp_min(1).to(newlogp.dtype)
    push = -torch.where(explored, madv * dl.clamp(-delta, delta), zero).sum() / den
    with torch.no_grad():
        st = torch.stack([n_ex.to(newlogp.dtype) / explored.numel(),
                          (explored & (dl.abs() >= delta)).sum().to(newlogp.dtype) / den,
                          dl.sum() / den, push.detach()])
    return push, st


def ppo_loss(model: Policy, xb: dict[str, torch.Tensor], act: torch.Tensor, oldlogp: torch.Tensor,
             madv: torch.Tensor, vret: torch.Tensor, vold: torch.Tensor, *, clip: float, vf_coef: float,
             ent_coef: float, amp: bool = False, aux: tuple | None = None,
             aux_coef: float = 0.0, dual_clip: float = 0.0, explored: torch.Tensor | None = None,
             push: float = 0.0, push_coef: float = 1.0, kick: tuple | None = None, kick_coef=0.0,
             kick_value_coef=0.0) -> tuple[torch.Tensor, torch.Tensor]:
    """PPO minibatch loss (clipped policy + clipped value - entropy bonus; the forward under bf16 autocast when `amp`)
    and its detached statistics [entropy, value_loss, policy_loss, approx_kl, clipfrac, loss] as one float32 tensor.
    The policy term is `ppo_surrogate` (log-ratio clamp; dual clip when `dual_clip` > 0, which appends the share of
    samples on the dual-clip branch, `dual_clipped`, after loss). approx_kl / clipfrac use the clamped log ratio.
    `explored` ([B] bool mixture draws) with `push` > 0 (--explore-push, wave 12): those samples leave the surrogate
    (`ppo_surrogate` exclude) and add `push_coef` x `explore_push_term` instead; they stay in the value loss, the
    entropy and the aux heads; approx_kl / clipfrac are then over the non-explored samples only; the four push
    statistics follow dual_clipped. `push` = 0 (or `explored` None): the wave-11 loss, no extra ops.
    `aux` = (win_y, win_m, combat_y, combat_m) minibatch targets / masks of the aux heads: adds `aux_coef` x their
    losses (`heads.aux_losses`) and appends [win loss, combat loss, win target share, combat target share].
    `kick` = (t_logp [B, R], t_v [B]) float32 teacher targets on this minibatch (`teacher_targets`; the teacher-guided
    start, wave 22): adds `kick_coef` x kick_kl + `kick_value_coef` x kick_v with
        kick_kl = mean_B sum_rows p_T (log p_T - log p_S)     (forward KL, teacher -> student, fp32)
        kick_v  = 0.5 mean_B (v_S - v_T)^2
    (both log terms clamped at -1e4 like the entropy: a masked row has p_T = 0 exactly and contributes 0, never nan /
    inf) and appends [kick_kl, kick_v, kick_agree] (kick_agree = share of samples whose student argmax row is the
    teacher's) last. The coefficients may be 0-d tensors (updated in place: no recompile). None = no extra ops."""
    heads = None
    with _autocast(amp):
        if aux is None:
            logits, v = model(xb)
        else:
            logits, v, heads = model(xb, aux=True)
    logp_all = F.log_softmax(logits, -1)
    newlogp = logp_all.gather(1, act.unsqueeze(1)).squeeze(1)
    ent = -(logp_all.exp() * logp_all.clamp_min(-1e4)).sum(-1).mean()
    on = explored is not None and push > 0
    pg, ratio, logr, hit = ppo_surrogate(newlogp, oldlogp, madv, clip=clip, dual_clip=dual_clip,
                                         exclude=explored if on else None)
    vclip = vold + (v - vold).clamp(-clip, clip)
    vl = 0.5 * torch.max((v - vret) ** 2, (vclip - vret) ** 2).mean()
    loss = pg + vf_coef * vl - ent_coef * ent
    if on:
        lpush, pst = explore_push_term(newlogp, oldlogp, madv, explored, delta=push)
        loss = loss + push_coef * lpush
    if heads is not None:
        wl, cl, wf, cf_ = aux_losses(heads, *aux)
        loss = loss + aux_coef * (wl + cl)
    if kick is not None:
        t_logp, t_v = kick
        kkl = (t_logp.exp() * (t_logp.clamp_min(-1e4) - logp_all.float().clamp_min(-1e4))).sum(-1).mean()
        kv = 0.5 * ((v.float() - t_v) ** 2).mean()
        loss = loss + kick_coef * kkl + kick_value_coef * kv
    with torch.no_grad():
        if on:                  # the ratio path only: explored samples are not on it
            keep = ~explored
            nk = keep.sum().clamp_min(1).float()
            kl = torch.where(keep, (ratio - 1) - logr, torch.zeros_like(logr)).sum() / nk
            cf = (keep & ((ratio - 1).abs() > clip)).float().sum() / nk
        else:
            kl = ((ratio - 1) - logr).mean()
            cf = ((ratio - 1).abs() > clip).float().mean()
    st = [ent.detach(), vl.detach(), pg.detach(), kl, cf, loss.detach()]
    if hit is not None:
        st.append(hit.float().mean())
    if on:
        st += list(pst.unbind())
    if heads is not None:
        st += [wl.detach(), cl.detach(), wf, cf_]
    if kick is not None:
        with torch.no_grad():
            agree = (logits.argmax(-1) == t_logp.argmax(-1)).float().mean()
        st += [kkl.detach(), kv.detach(), agree]
    return loss, torch.stack(st)


def _macos_inductor_openmp() -> None:
    """macOS: inductor's CPU kernels would link Homebrew's libomp next to the libomp torch already loaded, and the
    second OpenMP runtime aborts the process (OMP Error #15). With OMP_PREFIX set, inductor takes omp.h from there and
    leaves the OpenMP symbols to the runtime already in the process."""
    if sys.platform != "darwin" or "OMP_PREFIX" in os.environ:
        return
    for prefix in ("/opt/homebrew/opt/libomp", "/usr/local/opt/libomp"):
        if os.path.exists(os.path.join(prefix, "include", "omp.h")):
            os.environ["OMP_PREFIX"] = prefix
            return


def compile_fn(fn, mode: str, static: bool = True):
    """`torch.compile(fn)` for `mode` default / reduce-overhead, None for off. `static` (fixed input shapes): a new
    shape recompiles rather than switching to dynamic kernels; otherwise shapes that change between calls become
    dynamic after the first recompile."""
    if mode == "off":
        return None
    if mode not in COMPILE_MODES:
        raise ValueError(f"compile {mode!r}: expected one of {COMPILE_MODES}")
    _macos_inductor_openmp()
    return torch.compile(fn, mode=None if mode == "default" else mode, dynamic=False if static else None)


def _cudagraphs(mode: str, device: torch.device) -> bool:
    return mode == "reduce-overhead" and device.type == "cuda"


class MinibatchUpdater:
    """One PPO minibatch step: forward + loss (`ppo_loss`, eager or `torch.compile`d), backward, grad-norm clip,
    optimizer step. Returns the step's statistics (`STAT_NAMES`) as a float32 device tensor: nothing here waits for
    the device, so consecutive minibatches queue back to back.

    `compiled=False` runs the eager function (the trainer uses it for a short last minibatch, whose shape would
    otherwise recompile the static-shape graph). Outputs of a CUDA-graph replay are overwritten by the next replay,
    so the returned statistics are a fresh tensor and gradients are cleared before the forward.

    With `cfg.aux_heads` the six PPO tensors are followed by the aux heads' four (win_y, win_m, combat_y, combat_m)
    and the statistics by AUX_STAT_NAMES (after grad_norm: `stat_names`); with `cfg.dual_clip` > 0 `dual_clipped`
    follows grad_norm (before the aux statistics). With `cfg.explore_push` > 0 an `explored` [B] bool tensor follows
    vold (before the aux targets) and PUSH_STAT_NAMES follow dual_clipped.

    With `cfg.explore_push_step` ETA > 0 (wave 14) the main loss is the push-on loss with the push coefficient 0 (the
    explored samples stay out of the surrogate and kl / clipfrac; the push statistics are measured as in wave 12) and
    the minibatch's Adam step is exactly the coefficient-0 step; then `push_step` applies the push as a separate plain
    step per explore item (`explored_item` keyword of the call: [B] int, -1 = not explored) and PUSH_STEP_STAT_NAMES
    follow the push statistics. The push step runs eager and is not part of `loss` (nor of `check_compiled`).
    (The `explored_item` keyword carries push group ids: `push_groups`.) The push step's per-group budget (wave 14b)
    persists across calls: the trainer calls `reset_push_budget` at the start of every epoch of every update.

    With the teacher-guided start (`kick_on`, wave 22) the teacher's minibatch targets (t_logp [B, R], t_v [B];
    `teacher_targets`, computed eagerly by the caller) follow the last tensor above (vold, or the aux targets) and
    KICK_STAT_NAMES follow the aux statistics; the two coefficients are 0-d device tensors (`set_kick_coef`)."""

    def __init__(self, model: Policy, opt: torch.optim.Optimizer, cfg: TrainConfig, amp: bool,
                 device: torch.device | str):
        self.model, self.opt = model, opt
        self.max_grad_norm = float(cfg.max_grad_norm)
        clip, vf_coef, ent_coef = float(cfg.clip), float(cfg.vf_coef), float(cfg.ent_coef)
        dual_clip = float(getattr(cfg, "dual_clip", 0.0))
        self.dual_clip = dual_clip
        self.split = dual_clip > 0      # grad_norm goes after the six PPO statistics (stat_names order)
        self.coefs = (vf_coef, ent_coef)
        self.ent_t = None
        if ent_schedule_on(cfg):        # a 0-d device tensor updated in place (set_ent_coef): no recompile per value
            self.ent_t = ent_coef = torch.tensor(ent_coef, dtype=torch.float32, device=device)
        self.aux = bool(getattr(cfg, "aux_heads", False))
        self.push = push = float(getattr(cfg, "explore_push", 0.0))
        push_coef = float(getattr(cfg, "explore_push_coef", 1.0))
        self.push_step_eta = float(getattr(cfg, "explore_push_step", 0.0)) if push > 0 else 0.0
        if self.push_step_eta > 0:
            push_coef = 0.0             # the push leaves the shared loss / clip / Adam: push_step applies it instead
        self.amp = amp
        self.n_dual = 1 if dual_clip > 0 else 0
        # wave 14b: the push's own trust region, a budget of DELTA nats of measured movement per group and epoch
        eta_ = self.push_step_eta
        self.push_budget_thr = push - min(eta_, push) / 2 if eta_ > 0 else 0.0
        self.push_budget_cap = math.ceil(push / eta_ - 1e-9) + 1 if eta_ > 0 else 0
        self._budget: dict[int, list[torch.Tensor]] = {}     # group id -> [used nats, steps] (0-d device float32)
        self.kick = kick_on(cfg)        # wave 22: two 0-d device tensors updated in place (set_kick_coef)
        self.kick_t = None
        self.kick_coefs = (0.0, 0.0)
        if self.kick:
            self.kick_coefs = (float(cfg.kick_coef), float(cfg.kick_value_coef))
            self.kick_t = tuple(torch.tensor(v, dtype=torch.float32, device=device) for v in self.kick_coefs)
            kick_c, kick_vc = self.kick_t
        self.split = self.split or self.aux or push > 0 or self.kick
        aux_coef = float(getattr(cfg, "aux_coef", 0.0))
        self.aux_coef = aux_coef

        if self.kick and self.aux:      # (kick excludes push / dual clip: resolve_kick)
            def loss_fn(xb, act, oldlogp, madv, vret, vold, win_y, win_m, combat_y, combat_m, t_logp, t_v):
                return ppo_loss(model, xb, act, oldlogp, madv, vret, vold, clip=clip, vf_coef=vf_coef,
                                ent_coef=ent_coef, amp=amp, aux=(win_y, win_m, combat_y, combat_m), aux_coef=aux_coef,
                                dual_clip=dual_clip, kick=(t_logp, t_v), kick_coef=kick_c, kick_value_coef=kick_vc)
        elif self.kick:
            def loss_fn(xb, act, oldlogp, madv, vret, vold, t_logp, t_v):
                return ppo_loss(model, xb, act, oldlogp, madv, vret, vold, clip=clip, vf_coef=vf_coef,
                                ent_coef=ent_coef, amp=amp, dual_clip=dual_clip, kick=(t_logp, t_v), kick_coef=kick_c,
                                kick_value_coef=kick_vc)
        elif push > 0 and self.aux:
            def loss_fn(xb, act, oldlogp, madv, vret, vold, explored, win_y, win_m, combat_y, combat_m):
                return ppo_loss(model, xb, act, oldlogp, madv, vret, vold, clip=clip, vf_coef=vf_coef,
                                ent_coef=ent_coef, amp=amp, aux=(win_y, win_m, combat_y, combat_m), aux_coef=aux_coef,
                                dual_clip=dual_clip, explored=explored, push=push, push_coef=push_coef)
        elif push > 0:
            def loss_fn(xb, act, oldlogp, madv, vret, vold, explored):
                return ppo_loss(model, xb, act, oldlogp, madv, vret, vold, clip=clip, vf_coef=vf_coef,
                                ent_coef=ent_coef, amp=amp, dual_clip=dual_clip, explored=explored, push=push,
                                push_coef=push_coef)
        elif self.aux:
            def loss_fn(xb, act, oldlogp, madv, vret, vold, win_y, win_m, combat_y, combat_m):
                return ppo_loss(model, xb, act, oldlogp, madv, vret, vold, clip=clip, vf_coef=vf_coef,
                                ent_coef=ent_coef, amp=amp, aux=(win_y, win_m, combat_y, combat_m), aux_coef=aux_coef,
                                dual_clip=dual_clip)
        else:
            def loss_fn(xb, act, oldlogp, madv, vret, vold):
                return ppo_loss(model, xb, act, oldlogp, madv, vret, vold, clip=clip, vf_coef=vf_coef,
                                ent_coef=ent_coef, amp=amp, dual_clip=dual_clip)

        self.eager = loss_fn
        self.compiled = compile_fn(loss_fn, cfg.compile, use_static_rows(cfg))
        self.grad_probe = None          # monitor hook (group D): called with the model between backward and the clip
        self.cudagraphs = _cudagraphs(cfg.compile, torch.device(device))

    def set_ent_coef(self, v: float) -> None:
        """The entropy schedule's coefficient for the next minibatches (only with a schedule: ent_schedule_on)."""
        if self.ent_t is None:
            raise RuntimeError("set_ent_coef needs an entropy schedule (ent_coef_final + ent_anneal_updates)")
        self.ent_t.fill_(float(v))
        self.coefs = (self.coefs[0], float(v))

    def set_kick_coef(self, coef: float, value_coef: float) -> None:
        """The teacher-guided start's coefficients for the next minibatches (`kick_coef_at`; only with kick_on)."""
        if self.kick_t is None:
            raise RuntimeError("set_kick_coef needs the teacher-guided start (--teacher with a kick coefficient > 0)")
        self.kick_t[0].fill_(float(coef))
        self.kick_t[1].fill_(float(value_coef))
        self.kick_coefs = (float(coef), float(value_coef))

    def loss(self, *args, compiled: bool = True):
        """`args` = (xb, act, oldlogp, madv, vret, vold[, explored][, win_y, win_m, combat_y, combat_m][, t_logp,
        t_v])."""
        if compiled and self.compiled is not None:
            if self.cudagraphs:
                torch.compiler.cudagraph_mark_step_begin()
            return self.compiled(*args)
        return self.eager(*args)

    def __call__(self, *args, compiled: bool = True, explored_item=None, ei_batch=None, ei_coef=0.0,
                 ei_grad_probe=False, ei_cap=0.0) -> torch.Tensor:
        """One minibatch step. `explored_item` ([B] int numpy / tensor, -1 = not explored; --explore-push-step only):
        the push group of each explored sample, one row-scaled step per group (the trainer passes `push_groups` of
        `KindExplorer.last_explored_item` and the stored log pi_old: explore item x rare / common); None = every
        explored sample (args[6]) is group 0."""
        self.opt.zero_grad(set_to_none=True)
        loss, st = self.loss(*args, compiled=compiled)
        loss.backward()
        self.ei_loss = None
        self.ei_seconds = 0.0
        self.ei_grad_metrics = {}
        if ei_batch is not None and ei_coef > 0:
            from .ei import imitation_loss
            t_ei = time.monotonic()
            # The imitation gradient is taken separately, so its size can be bounded against the PPO gradient of
            # the same parameters before the two are added (under Adam that ratio is what sets its influence).
            params = [p for p in self.model.parameters() if p.requires_grad]
            ei_loss = imitation_loss(self.model, ei_batch)
            grads = torch.autograd.grad(ei_loss, params, allow_unused=True)
            with torch.no_grad():
                pairs = [(p, g.detach()) for p, g in zip(params, grads) if g is not None]
                both = [(p.grad.detach().float(), g.float()) for p, g in pairs if p.grad is not None]
                norm_p = float(sum(a.pow(2).sum() for a, _ in both)) ** 0.5
                norm_e = ei_coef * float(sum(g.float().pow(2).sum() for _, g in pairs)) ** 0.5
                if not math.isfinite(norm_e):
                    raise FloatingPointError("nonfinite EI imitation gradient")
                ratio = norm_e / max(norm_p, 1e-20)
                scale = 1.0 if ei_cap <= 0 or ratio <= ei_cap else ei_cap / ratio
                self.ei_grad_metrics = dict(ei_gradient_norm_ratio=ratio, ei_gradient_scale=scale)
                if ei_grad_probe:
                    dot = ei_coef * float(sum((a * g).sum() for a, g in both))
                    self.ei_grad_metrics["ei_gradient_cosine"] = dot / max(norm_p * norm_e, 1e-20)
                for p, g in pairs:
                    if p.grad is None:
                        p.grad = g * (ei_coef * scale)
                    else:
                        p.grad.add_(g, alpha=ei_coef * scale)
            self.ei_loss = float(ei_loss.detach())
            self.ei_seconds = time.monotonic() - t_ei
        if self.grad_probe is not None:     # monitor hook: reads the unclipped gradients (no write)
            self.grad_probe(self.model)
        gn = torch.nn.utils.clip_grad_norm_(self.model.parameters(), self.max_grad_norm)
        if ei_batch is not None and not torch.isfinite(gn):
            raise FloatingPointError("nonfinite combined PPO/EI gradient norm")
        self.opt.step()
        if self.push_step_eta > 0:      # after the Adam step, outside the clip and the optimizer
            if explored_item is None:
                explored_item = np.where(args[6].detach().cpu().numpy(), 0, -1)
            pst = self.push_step(args[0], args[1], args[2], args[3], explored_item)
            k = 6 + self.n_dual + len(PUSH_STAT_NAMES)
            st = torch.cat([st[:k], pst, st[k:]])
        if self.split:          # [6 PPO] + grad_norm + [dual_clipped] + [push 4] + [push step 5] + [aux heads' 4]
            return torch.cat([st[:6], gn.detach().float().view(1), st[6:]])
        return torch.cat([st, gn.detach().float().view(1)])

    def critic_only_step(
        self,
        *args,
        opt_critic: torch.optim.Optimizer,
        critic_params: list[torch.nn.Parameter],
    ) -> torch.Tensor:
        """Critic+Aux-only warmup minibatch step (Fool v11.1):
        Updates ONLY value_head / win_head / combat_head via unclipped MSE + aux BCE/SE while ALL encoder / trunk /
        actor parameters stay frozen (`requires_grad=False`) -> exact 0.000000 policy drift (KL === 0)!"""
        xb, _act, _oldlogp, _madv, vret, _vold = args[:6]
        aux_off = 6 + (1 if self.push > 0 else 0)
        aux_t = args[aux_off:aux_off + 4] if self.aux else None
        opt_critic.zero_grad(set_to_none=True)
        heads = None
        with _autocast(self.amp):
            if aux_t is not None:
                logits, v, heads = self.model(xb, aux=True)
            else:
                logits, v = self.model(xb)
        vl = 0.5 * ((v.float() - vret.float()) ** 2).mean()
        loss = self.coefs[0] * vl
        aux_vals = None
        if heads is not None and aux_t is not None:
            wl, cl, wf, cf_ = aux_losses(heads, *aux_t)
            loss = loss + self.aux_coef * (wl + cl)
            aux_vals = [wl.detach(), cl.detach(), wf, cf_]
        loss.backward()
        gn = torch.nn.utils.clip_grad_norm_(critic_params, self.max_grad_norm)
        opt_critic.step()
        with torch.no_grad():
            logp_all = F.log_softmax(logits.float(), -1)
            ent = -(logp_all.exp() * logp_all.clamp_min(-1e4)).sum(-1).mean()
        z = torch.zeros((), dtype=torch.float32, device=v.device)
        st = [ent.detach(), vl.detach(), z, z, z, loss.detach(), gn.detach().float()]
        if self.dual_clip > 0:
            st.append(z)
        if self.push > 0:
            st += [z, z, z, z]
        if self.push_step_eta > 0:
            st += [z, z, z, z, z]
        if aux_vals is not None:
            st += aux_vals
        if self.kick:
            st += [z, z, z]
        return torch.stack(st)

    def _logp(self, xb: dict[str, torch.Tensor], act: torch.Tensor, amp: bool = False) -> torch.Tensor:
        with _autocast(amp):
            logits = self.model(xb)[0]
        return F.log_softmax(logits.float(), -1).gather(1, act.unsqueeze(1)).squeeze(1)

    def reset_push_budget(self) -> None:
        """Start a new budget window of the push step (wave 14b): every group's used nats and step count back to 0.
        The trainer calls it at the start of each epoch of each update (so with epochs E an update moves a group's
        rows by up to ~E x DELTA through the push)."""
        self._budget = {}

    def push_step(self, xb: dict[str, torch.Tensor], act: torch.Tensor, oldlogp: torch.Tensor, madv: torch.Tensor,
                  explored_item) -> torch.Tensor:
        """The row-scaled push step of --explore-push-step ETA (wave 14, budget wave 14b), applied to the model in
        place. -> [push_step_n, push_step_dlogp, push_step_hnorm, push_budget_used, push_budget_hit] (float32, on the
        device; one host read per call when a group is present: the eligibility test below).

        Per group i present in `explored_item` ([B] int, -1 = not explored; the trainer's groups are `push_groups`:
        explore item x rare / common), on its explored samples U_i of this minibatch whose stored log pi_old is finite
        (-inf / nan are left out; the rollout-based |log pi_new - log pi_old| < DELTA test of wave 14 no longer gates:
        the main PPO pass alone drifts the explored rows by ~8 nats per update on u7664, which used it up), in fp32
            g = grad L_push,  L_push = -mean_U A x log pi(a),
            h = grad mean_U log pi(a),
            theta <- theta - ETA / max(||h||^2, PUSH_STEP_H2_MIN) x g
        (plain step: no global clip, no Adam, no momentum; only the parameters autograd reaches from U move). To first
        order the step changes mean_U log pi by ETA x <mean A grad log pi, h> / ||h||^2, i.e. ETA x mean A when the rows'
        gradients are parallel (wave 13: SMITH rows ~238, removal rows ~754, nearly parallel across decisions). The
        floor keeps rows with ~no sensitivity (an explored row the policy already takes with p ~ 1: grad log pi ~ 0)
        from getting an unbounded step; at ||h||^2 < 1 the step is plain SGD with lr ETA and moves mean_U log pi by
        < ETA. U empty: g = 0, no parameter changes. Groups are stepped one after another (separate scales: SMITH vs
        removal rows differ ~3x; p ~ 1 draws of an item must not dilute its rare rows' scale: `push_groups`).

        Budget (wave 14b, the push's own trust region): per group the window (`reset_push_budget`; the trainer: one
        epoch of one update) accumulates used_i = sum over its steps of |the step's measured change of mean_U log pi|
        (fp32 forward before / after) and the step count. Group i takes a step while used_i < DELTA - min(ETA, DELTA) / 2
        (i.e. round(DELTA / ETA) steps of ~ETA, at least one; the half-step margin keeps a measured 0.4999 from buying
        a third step at DELTA 1, ETA 0.5) and fewer than ceil(DELTA / ETA) + 1 steps were taken (guard for mixed-sign
        advantages, whose |mean change| per step is small). The absolute value makes a downward push (A < 0) spend the
        budget too. Eligibility is decided on the host (wave 14c) before any work for a group: one device->host read per
        call carries every present group's budget test (the same float32 device comparisons as wave 14b) and the
        minibatch's finite log pi_old mask; an ineligible group (or one with no finite sample) runs no forward and no
        backward and leaves the parameters, its budget and the statistics untouched, which is what wave 14b's
        coefficient-0 pass produced (it added 0 / multiplied by 0; the group's budget entry is still opened, so it counts
        in push_budget_used / push_budget_hit as before). The decisions are those of the coefficient-0 path: a group
        steps at most once per call and the groups' budgets are independent, so each group's test depends only on its
        own state at the start of the call. Per step taken: one fp32 forward with grad, two autograd.grad, one no-grad
        forward after the step (the "before" log pi is the first forward's; no pass can be shared across groups, whose
        subsets differ, or across calls, between which the Adam step moves the parameters).

        Statistics over the samples of the steps actually taken: push_step_n = sum |U_i|, push_step_dlogp = the mean
        change of their log pi produced by their group's step, push_step_hnorm = the |U_i|-weighted mean of ||h_i||;
        push_budget_used = the mean over the window's groups (so far) of used_i in nats, push_budget_hit = the fraction
        of them that can take no further step."""
        item = explored_item.detach().cpu().numpy() if torch.is_tensor(explored_item) else np.asarray(explored_item)
        dev = act.device
        n_t = torch.zeros((), dtype=torch.float32, device=dev)
        dl_t, h_t = n_t.clone(), n_t.clone()
        params = [p for p in self.model.parameters() if p.requires_grad]
        eta, thr, cap = self.push_step_eta, self.push_budget_thr, self.push_budget_cap
        groups = np.unique(item[item >= 0]).tolist()
        for it in groups:                   # the window's entries, opened in group order (as wave 14b's loop did)
            if it not in self._budget:
                self._budget[it] = [n_t.new_zeros(()), n_t.new_zeros(())]
        if groups:                          # wave 14c: one host read of every group's budget test + the finite mask
            used = torch.stack([self._budget[it][0] for it in groups])
            steps = torch.stack([self._budget[it][1] for it in groups])
            host = torch.cat([((used < thr) & (steps < cap)).float(), torch.isfinite(oldlogp).float()]).cpu().numpy()
            ok_h, fin_h = host[:len(groups)] > 0, host[len(groups):] > 0
        for gi, it in enumerate(groups):
            sel = np.flatnonzero(item == it)
            if not (ok_h[gi] and fin_h[sel].any()):     # out of budget / no finite sample: wave 14b's coef-0 no-op
                continue
            b = self._budget[it]
            idx = torch.from_numpy(sel).to(dev)
            sub = {k: v.index_select(0, idx) for k, v in xb.items()}
            a_s, old_s, A_s = act.index_select(0, idx), oldlogp.index_select(0, idx), madv.index_select(0, idx)
            lp = self._logp(sub, a_s)                                   # fp32, with grad
            with torch.no_grad():
                u = torch.isfinite(old_s)
                n = u.sum().float()
                den = n.clamp_min(1.0)
            lp_u = torch.where(u, lp, torch.zeros_like(lp))
            g = torch.autograd.grad(-(A_s.float() * lp_u).sum() / den, params, retain_graph=True, allow_unused=True)
            h = torch.autograd.grad(lp_u.sum() / den, params, allow_unused=True)
            with torch.no_grad():
                h2 = torch.zeros((), dtype=torch.float32, device=dev)
                for h_ in h:
                    if h_ is not None:
                        h2 = h2 + h_.float().pow(2).sum()
                c = eta / h2.clamp_min(PUSH_STEP_H2_MIN)               # wave 14b: where(ok, this, 0), ok True here
                for p, g_ in zip(params, g):
                    if g_ is not None:
                        p.sub_(c.to(g_.dtype) * g_)
                lp_after = self._logp(sub, a_s)
                dsum = torch.where(u, lp_after - lp.detach(), torch.zeros_like(lp)).sum()   # (x ok = 1.0: exact)
                b[0] = b[0] + (dsum / den).abs()
                b[1] = b[1] + 1.0
                dl_t = dl_t + dsum
                n_t = n_t + n
                h_t = h_t + h2.sqrt() * n
        den = n_t.clamp_min(1.0)
        if self._budget:
            used = torch.stack([b[0] for b in self._budget.values()])
            steps = torch.stack([b[1] for b in self._budget.values()])
            b_used, b_hit = used.mean(), ((used >= thr) | (steps >= cap)).float().mean()
        else:
            b_used, b_hit = n_t.new_zeros(()), n_t.new_zeros(())
        return torch.stack([n_t, dl_t / den, h_t / den, b_used, b_hit])


def push_groups(item: np.ndarray, oldlogp: np.ndarray) -> np.ndarray:
    """The push step's normalisation groups (--explore-push-step): 2 x explore item + 1 for the rare explored samples
    (stored log pi_old < PUSH_STEP_RARE_LOGP), 2 x item for the others, -1 = not explored (`item` [B] int, -1 = not
    explored; `oldlogp` [B] host float). One explore item can hold rows of very different sensitivity: with
    ``--explore-kinds ChooseRestOption`` (no selector) the mixture draws include HEAL (p ~ 1, grad log pi ~ 0) next to
    SMITH (log pi ~ -90, ||grad log pi|| ~ 240); in one group the p ~ 1 samples dilute ||h||^2 by (k / n)^2 and the k
    rare samples move by ETA x n / k instead of ETA (wave-14 measurement: +13.8 nats of SMITH drift per 32 minibatches
    with half the draws HEAL, vs -0.2 for SMITH-only draws). Splitting by rarity gives each its own scale."""
    item = np.asarray(item).astype(np.int64)
    rare = np.asarray(oldlogp) < PUSH_STEP_RARE_LOGP
    return np.where(item >= 0, 2 * item + rare, -1)


def loss_scale(*, loss: float, policy_loss: float, value_loss: float, entropy: float, adv_abs_mean: float,
               vf_coef: float, ent_coef: float, kick_kl: float = 0.0, kick_v: float = 0.0, kick_coef: float = 0.0,
               kick_value_coef: float = 0.0) -> dict:
    """The magnitude `check_compiled` measures the compiled-vs-eager loss difference against (python floats in and
    out, eager-side statistics). The minibatch means can cancel to ~0 late in training while the per-sample terms stay
    O(1), so besides |loss| and the mean terms (|policy| + vf * |value| + ent * |entropy|) the scale takes the
    per-sample term magnitudes: mean |advantage| for the policy term (|ratio * A| with ratio ~1; advantages are
    normalised), vf * the value loss (already the mean of the non-negative per-sample 0.5 * max(unclipped, clipped)
    squared errors, so its mean is its per-sample magnitude) and ent * |entropy|. Returns the parts and `scale`.
    The teacher-guided start's terms (wave 22: kick_coef * kick_kl + kick_value_coef * kick_v, both means of
    non-negative per-sample terms) join both sums; with their defaults 0 the scale is exactly the one without them."""
    terms = abs(policy_loss) + vf_coef * abs(value_loss) + ent_coef * abs(entropy)
    per_sample = abs(adv_abs_mean) + vf_coef * abs(value_loss) + ent_coef * abs(entropy)
    if kick_coef or kick_value_coef:
        kick = kick_coef * abs(kick_kl) + kick_value_coef * abs(kick_v)
        terms, per_sample = terms + kick, per_sample + kick
    return {"scale_loss": abs(loss), "scale_terms": terms, "scale_per_sample": per_sample, "adv_abs_mean": adv_abs_mean,
            "scale": max(abs(loss), terms, per_sample, 1e-6)}


def loss_gate(loss_eager: float, loss_compiled: float, scale: float, *, amp: bool, tf32: bool = False) -> dict:
    """The loss half of `check_compiled`'s decision: |compiled - eager| / `scale` (`loss_scale`) against 1e-2 under
    bf16 autocast or TF32, 1e-4 in fp32."""
    rel = float(abs(loss_compiled - loss_eager) / scale)
    tol = 1e-2 if (amp or tf32) else 1e-4
    return {"loss_rel": rel, "tol_loss": tol, "loss_ok": bool(rel <= tol)}


def check_compiled(updater: MinibatchUpdater, args: tuple, *, amp: bool, tf32: bool = False) -> dict:
    """Eager vs compiled forward + backward of one minibatch `args` (no optimizer step; gradients are cleared after):
    the loss and every parameter's gradient norm. With CUDA graphs the compiled side runs three times (warm-up,
    record, replay) and the replay is compared. `ok` is False when the compiled path computes something else (beyond
    bf16 / TF32 rounding): a backend bug must stop a run rather than train it on wrong gradients.

    The loss difference is measured against the magnitude of its terms (`loss_scale`: the mean terms |policy| + vf *
    |value| + ent * |entropy| and the per-sample magnitudes mean |advantage| + vf * value loss + ent * |entropy|; the
    total and the policy mean can cancel to ~0; run w4-d, session 19, update 8664, 2026-11-06 04:38Z: bf16 noise of
    1.4e-4 on a mean-term scale of ~6e-3 failed the gate with every gradient within 3.8e-2), a parameter's
    gradient-norm difference against its norm floored at a fraction of the global norm (1e-3 fp32, 3e-3 TF32, 1e-2
    bf16): gradients that are rounding noise (c_bias.bias: the loss is invariant to a per-sample logit shift) must not
    fail the check, while a wrong gradient anywhere above that floor does."""
    model, opt = updater.model, updater.opt
    names, params = zip(*model.named_parameters())
    res = {}
    for kind, repeats in (("eager", 1), ("compiled", 3 if updater.cudagraphs else 1)):
        for _ in range(repeats):
            opt.zero_grad(set_to_none=True)
            loss, st = updater.loss(*args, compiled=kind == "compiled")
            loss.backward()
            gn = torch.stack([(p.grad if p.grad is not None else torch.zeros_like(p)).detach().float().norm()
                              for p in params])
            res[kind] = (st.detach().cpu().numpy().astype(np.float64), gn.cpu().numpy().astype(np.float64))
    opt.zero_grad(set_to_none=True)
    (se, ge), (sc, gc) = res["eager"], res["compiled"]
    i = {k: STAT_NAMES.index(k) for k in ("entropy", "value_loss", "policy_loss", "loss")}
    vf_coef, ent_coef = updater.coefs
    kick = {}
    if getattr(updater, "kick", False):     # wave 22: kick_kl / kick_v are the last three statistics' first two
        kick = dict(kick_kl=float(se[-3]), kick_v=float(se[-2]), kick_coef=updater.kick_coefs[0],
                    kick_value_coef=updater.kick_coefs[1])
    sc_ = loss_scale(loss=float(se[i["loss"]]), policy_loss=float(se[i["policy_loss"]]),
                     value_loss=float(se[i["value_loss"]]), entropy=float(se[i["entropy"]]),
                     adv_abs_mean=float(args[3].detach().float().abs().mean().cpu()),   # madv (MinibatchUpdater.loss)
                     vf_coef=vf_coef, ent_coef=ent_coef, **kick)
    lg = loss_gate(float(se[i["loss"]]), float(sc[i["loss"]]), sc_["scale"], amp=amp, tf32=tf32)
    loss_rel, tol_loss = lg["loss_rel"], lg["tol_loss"]
    g_e, g_c = float(np.sqrt((ge ** 2).sum())), float(np.sqrt((gc ** 2).sum()))
    floor = (1e-2 if amp else 3e-3 if tf32 else 1e-3) * g_e
    grel = np.abs(gc - ge) / np.maximum(ge, max(floor, 1e-12))
    worst = int(np.argmax(grel)) if len(grel) else 0
    tol_grad = 0.60 if amp else 0.05 if tf32 else 1e-3
    out = {"loss_eager": float(se[i["loss"]]), "loss_compiled": float(sc[i["loss"]]), "loss_rel": loss_rel,
           "grad_norm_eager": g_e, "grad_norm_compiled": g_c, "worst_param": names[worst],
           "worst_param_grad_rel": float(grel[worst]) if len(grel) else 0.0, "tol_loss": tol_loss,
           "tol_grad": tol_grad, "replayed": updater.cudagraphs, **sc_}
    out["ok"] = bool(loss_rel <= tol_loss and out["worst_param_grad_rel"] <= tol_grad)
    return out


def check_compiled_forward(runner: "InferenceRunner", x: dict[str, torch.Tensor], *, amp: bool,
                           tf32: bool = False) -> dict:
    """Eager vs compiled rollout forward on `x`: largest difference of the live logits / values relative to their
    scale (with CUDA graphs: the third, replayed, call)."""
    le, ve = runner.forward(x, compiled=False)
    for _ in range(3 if runner.cudagraphs else 1):
        lc, vc = runner.forward(x)
    live = le > NEG_LIVE
    scale_l = float(le[live].abs().max().clamp_min(1.0)) if bool(live.any()) else 1.0
    dl = float((lc - le)[live].abs().max()) / scale_l if bool(live.any()) else 0.0
    dv = float((vc - ve).abs().max()) / float(ve.abs().max().clamp_min(1.0))
    tol = 5e-2 if amp else 1e-2 if tf32 else 1e-4
    return {"logits_rel": dl, "value_rel": dv, "tol": tol, "ok": bool(dl <= tol and dv <= tol)}


DROP_POTION_METRICS = ("drop_potion_actions", "drop_potion_rows_masked", "drop_potion_mask_fallbacks")


def drop_potion_stats(model: Policy, store: RolloutStore) -> dict:
    """This rollout's DiscardPotion metrics (wave 20), from the stored model inputs and actions: drop_potion_actions
    (decisions whose taken row is a DiscardPotion row; counted with the mask off too), drop_potion_rows_masked (legal
    DiscardPotion rows the model's mask removed, summed over decisions) and drop_potion_mask_fallbacks (decisions
    whose legal rows would all have been removed, played unmasked); both 0 with the mask off. The store holds the
    very tensors the rollout forward ran on, so this is the mask the samples were drawn under (both overlap lanes)."""
    if hasattr(store, "drop_potion_stats"):
        return store.drop_potion_stats(model)
    ids = model._drop_ids
    if isinstance(ids, str):                # a spec without the names (never the live library's)
        return {k: (None if k == "drop_potion_actions" else 0) for k in DROP_POTION_METRICS}
    with torch.no_grad():
        cand = store.obs["cand"].flatten(0, 1)
        dev = cand.device
        ok = torch.from_numpy(store.valid.reshape(-1)).to(dev)
        a = torch.from_numpy(store.actions.reshape(-1)).to(dev).clamp(0, cand.shape[1] - 1)
        kind = cand[..., ids["kind_col"]].gather(1, a.view(-1, 1)).squeeze(1)
        out = [((kind == ids["kind"]) & ok).sum()]
        if model.mask_drop_potion:
            x = {k: store.obs[k].flatten(0, 1) for k in ("cand", "cand_n", "global_i", "potions", "rewards", "shop")}
            valid = torch.arange(cand.shape[1], device=dev).view(1, -1) < x["cand_n"].view(-1, 1)
            masked, fb = model.drop_potion_masked(x, valid)
            out += [(masked.sum(1) * ok).sum(), (fb & ok).sum()]
        vals = torch.stack(out).cpu().tolist()
    vals += [0] * (3 - len(vals))
    return dict(zip(DROP_POTION_METRICS, (int(v) for v in vals)))


class InferenceRunner:
    """The rollout's policy forward (no grad; bf16 autocast when `amp`; eager or `torch.compile`d) and the action
    sampling: `sample(x)` -> (actions, log-probs, values) on the device. The categorical distribution skips its
    argument validation (two device syncs per step); the samples and log-probs are the validated ones'."""

    def __init__(self, model: Policy, amp: bool, compile_mode: str = "off", device: torch.device | str = "cpu", *,
                 static: bool = True):
        self.model = model

        def forward(x):
            with _autocast(amp):
                return model(x)

        self.eager = forward
        self.compiled = compile_fn(forward, compile_mode, static)
        self.cudagraphs = _cudagraphs(compile_mode, torch.device(device))

    def forward(self, x: dict[str, torch.Tensor], *, compiled: bool = True) -> tuple[torch.Tensor, torch.Tensor]:
        with torch.no_grad():
            if compiled and self.compiled is not None:
                if self.cudagraphs:
                    torch.compiler.cudagraph_mark_step_begin()
                return self.compiled(x)
            return self.eager(x)

    def sample(self, x: dict[str, torch.Tensor], *, compiled: bool = True, adjust=None, explore=None):
        """`adjust` (logits -> logits, e.g. ``LoopBreaker.apply``) runs on the logits before sampling, eager.
        `explore` ((logits, dist, a, logp) -> (a, logp, adv weights or None), ``explore.KindExplorer`` bound to the
        step; rollout only) replaces the policy's draw by the mixture's; its weights are left in ``explore_w``."""
        logits, value = self.forward(x, compiled=compiled)
        if adjust is not None:
            logits = adjust(logits)
        self.last_logits = logits
        dist = torch.distributions.Categorical(logits=logits, validate_args=False)
        a = dist.sample()
        if explore is not None:
            a, logp, self.explore_w = explore(logits, dist, a, dist.log_prob(a))
            return a, logp, value
        return a, dist.log_prob(a), value


# ------------------------------------------------------------------------------------------------ run planning


def plan_run(given: dict, resume: str | None = None, log=print) -> tuple[TrainConfig, dict | None, Path | None]:
    """Resolve the config of a fresh or resumed run -> (config, checkpoint dict or None, checkpoint path or None).

    `resume`: a checkpoint path, or "auto" = the newest checkpoint under `given["out"]` (a fresh run if none).
    On resume the checkpoint's config is the base and only `given` keys override it; the architecture must match."""
    given = dict(given)
    ck_path = None
    if resume == "auto":
        if not given.get("out"):
            raise ValueError("--resume auto needs --out RUN_DIR")
        ck_path = CheckpointManager(given["out"]).latest()
        if ck_path is None:
            log(f"resume auto: no checkpoint under {given['out']}/checkpoints, starting a fresh run")
    elif resume:
        ck_path = Path(resume)
        if not ck_path.exists():
            raise FileNotFoundError(f"--resume {resume}: no such checkpoint")
        if not given.get("out"):
            given["out"] = str(ck_path.parent.parent if ck_path.parent.name == "checkpoints" else ck_path.parent)
    ck = torch.load(ck_path, map_location="cpu", weights_only=False) if ck_path else None
    if ck is not None and "optimizer" not in ck:
        raise ValueError(f"{ck_path} is a weights-only checkpoint (no optimizer / counters); it cannot be resumed")
    cfg = resolve_config(given, ck.get("config") if ck else None)
    if ck is not None:
        want, have = arch_of(ck.get("arch") or ck.get("config")), arch_of(config_dict(cfg))
        if want != have:
            diff = {k: (want[k], have[k]) for k in want if want[k] != have.get(k)}
            raise ValueError(
                f"architecture mismatch: the checkpoint {ck_path} was trained as {want}, this run would build {have} "
                f"(differs in {', '.join(f'{k} {a} -> {b}' for k, (a, b) in diff.items())})"
                + (f"; --preset {given['preset']} sets {PRESETS[given['preset']]}" if given.get("preset") else "")
                + ". A resume cannot change the architecture (the weights and Adam state are shaped by it): drop the "
                "model / preset flags to resume, or start a fresh run with a new --out"
                + ("; to move a version-1 checkpoint to model inputs version 2, convert it first with `sts2train "
                   "transplant-inputs` and resume from its output" if have.get("inputs_v2") and not want.get("inputs_v2")
                   else "")
                + ("; to add effect descriptors to a checkpoint, convert it first with `sts2train transplant-effects` "
                   "and resume from its output" if have.get("inputs_effects") and not want.get("inputs_effects")
                   else "")
                + ("; to add the inputs for the Fool to a checkpoint, convert it first with `sts2train "
                   "transplant-fool` and resume from its output" if have.get("inputs_fool") and not want.get("inputs_fool")
                   else "")
                + ("; to add inputs v3 to a checkpoint, convert it first with `sts2train transplant-v3` and resume "
                   "from its output" if have.get("inputs_v3") and not want.get("inputs_v3") else "")
                + ("; to add inputs v4, convert first with `sts2train transplant-v4`"
                   if have.get("inputs_v4") and not want.get("inputs_v4") else ""))
    elif CheckpointManager(cfg.out).latest() is not None:
        raise ValueError(f"{cfg.out} already holds checkpoints: pass --resume auto (continue) or a new --out")
    return cfg, ck, ck_path


# ------------------------------------------------------------------------------------------------ training


def train(cfg: TrainConfig, log=print, resume: dict | None = None, resume_path: Path | None = None,
          given: dict | None = None, episode_hooks=(), monitor=None) -> dict:
    """Train until a budget ends the session (or SIGINT / SIGTERM). `resume` = a checkpoint dict from `plan_run`;
    `given` = the command line's explicit settings (recorded in config.json ``sessions[]``); `episode_hooks` =
    callables added to ``episodes.EPISODE_HOOKS`` for this call (fields of the episodes.jsonl rows); `monitor` = a
    ``monitor.MonitorConfig`` (diagnostics / alerts / W&B; None or every group off = no monitor code runs).

    Before anything is created: an eval seed set (``eval_seedset`` with ``eval_every``, ``eval_at_seedset`` with
    ``eval_at``) with games of a frozen blind set is refused unless ``allow_blind`` + ``blind_purpose``
    (``isolation.check_blind_eval``), and a legacy start pool that holds a holdout game is refused
    (``isolation.check_legacy_pool``); stream mode skips such seeds instead (``seedstream``)."""
    session_start = time.monotonic()
    run = Path(cfg.out)
    blind_eval = (check_blind_eval(cfg.eval_seedset, allow_blind=cfg.allow_blind, purpose=cfg.blind_purpose)
                  if cfg.eval_every else None)
    blind_eval_at = (check_blind_eval(cfg.eval_at_seedset, allow_blind=cfg.allow_blind, purpose=cfg.blind_purpose)
                     if cfg.eval_at or cfg.eval_at_every else None)     # --eval-at(-every): the same gate (sts2train.cycles x isolation)
    guard = IsolationGuard.from_seedsets(extra=eval_seedsets(cfg))
    if cfg.start_mode == "pool":
        isolation = check_legacy_pool(cfg, guard)          # raises IsolationError
    else:
        isolation = {**guard.record(), "mode": "stream", "collisions_skipped": None, "refused": False}
    run.mkdir(parents=True, exist_ok=True)
    use_mlx = str(cfg.device).lower() == "mlx"
    device = pick_device(cfg.device)
    device_label = "mlx" if use_mlx else str(device)
    if device.type == "mps":
        cap_mps_memory(log)
    torch.set_num_threads(cfg.torch_threads or min(os.cpu_count() or 4, 16))
    amp = bool(cfg.amp) and (use_mlx or device.type in ("cuda", "mps"))
    if cfg.amp and not amp:
        log(f"note: --amp only applies on CUDA/MPS/MLX; running {device_label} in float32")
    if use_mlx and cfg.overlap != "off":
        raise ValueError("--device mlx requires --overlap off")
    if device.type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    static = False if use_mlx else use_static_rows(cfg)
    rng = seed_rngs(cfg)                # legacy: torch.manual_seed(seed) + default_rng(seed), as before

    c = dict(updates=0, env_steps=0, episodes=0, wins=0, sim_error=0, content_gap=0, illegal=0, overflow_cand=0,
             floor_stall=0, wall_s=0.0, sessions=0, starts=0, dropped=0, cycles=0)
    best_eval = last_eval = None
    if resume is not None:
        c.update({k: v for k, v in (resume.get("counters") or {}).items() if k in c})
        c["updates"] = int(resume.get("updates", c["updates"]))
        c["env_steps"] = int(resume.get("env_steps", c["env_steps"]))
        best_eval, last_eval = resume.get("best_eval"), resume.get("last_eval")
    if cfg.no_best:                         # --no-best: nothing selects, a resumed best_eval is not carried on
        best_eval = None
    c["sessions"] += 1
    upd0 = c["updates"]
    if cfg.ei and cfg.ei_start_update is None:
        cfg.ei_start_update = upd0
    ent_sched = ent_schedule_on(cfg)
    if ent_sched and cfg.ent_anneal_start is None:  # counted from this session's first update; stored -> resumes go on
        cfg.ent_anneal_start = upd0

    if cfg.start_mode == "stream":      # the env's own start sequence is never used (no auto-reset, empty pool)
        seed_text = f"SPENV{seed_of(cfg, 'env_seed')}"
    else:                               # the slots' start offsets into the fixed pool (VecEnv slot seeds)
        start_seed = seed_of(cfg, "start_seed")
        seed_text = f"PPO{start_seed}" if resume is None else f"PPO{start_seed}R{upd0}"
    compat = resume_compat(resume, log) if resume is not None else None   # raises SpecMismatch
    teacher = teacher_rec = None        # wave 22: the frozen teacher (CPU until the student moves to the device)
    if kick_on(cfg):                    # raises SpecMismatch before any env exists
        teacher, teacher_rec = load_teacher(cfg.teacher, ModelSpec.from_schema(schema_of(load())), cfg)
    ei = None
    raw_ei = None
    if cfg.ei:
        from .ei import ExpertIteration, scratch_slots
        from .ei_env import TrainingView
        raw_ei = VecEnv(cfg.envs + scratch_slots(cfg), **env_kwargs(cfg, seed_text))
        try:
            env = TrainingView(raw_ei, cfg.envs)
        except BaseException:
            raw_ei.close()
            raise
    else:
        env = (VecEnv if cfg.overlap == "off" else VecPair)(cfg.envs, **env_kwargs(cfg, seed_text))
    old_handlers: dict = {}
    ov = None                           # --overlap double: the lane rollout (sts2train.overlap)
    mon = None                          # monitor hook: sts2train.monitor (read-only diagnostics, alerts, W&B)
    try:
        if cfg.start_mode == "stream":
            stream = SeedStream(stream_prefix(cfg), cfg.characters, cfg.ascension, guard=guard,
                                state=(resume or {}).get("seed_stream"))
            if cfg.overlap == "off":
                env = StreamEnv(
                    env, stream, lookahead=lookahead_of(cfg), prefetch=cfg.stream_prefetch,
                    adaptive=cfg.stream_lookahead is None, group_size=int(cfg.stream_group_size))
            else:
                env = LaneStreamEnv(
                    env, stream, lookahead=lookahead_of(cfg), prefetch=cfg.stream_prefetch,
                    adaptive=cfg.stream_lookahead is None)
            if stream.resumed_prefix and stream.resumed_prefix != stream.prefix:
                log(f"seed stream: prefix {stream.resumed_prefix} -> {stream.prefix}; the counter continues at "
                    f"{stream.state.next}")
        spec = ModelSpec.from_schema(env.schema)
        bind_spec(spec)
        if compat is not None and compat["library_encoder_version"] != spec.encoder_version:
            raise SpecMismatch(f"the env loaded encoder_version {spec.encoder_version}, the resume check saw "
                               f"{compat['library_encoder_version']}")
        floor_cap = effective_floor_step_cap(env)
        starts = start_pool_from_config(env, cfg, log=log)     # None = config.pool.fresh only (also on --resume)
        if starts is not None:                             # human saves' run seeds vs the frozen eval seed sets
            isolation = dict(isolation, **check_save_seeds(starts, guard))
            if cfg.start_mode == "stream":                 # saves = pool ids 0..K-1, before the stream issues
                env.attach_saves(starts, float(cfg.save_mix), seed=cfg.seed)
        track = env if cfg.start_mode == "stream" else PoolStarts(env, starts, (resume or {}).get("start_counts"))
        carried_stream = (resume or {}).get("seed_stream") if cfg.start_mode == "pool" else None
        harvester = None                                   # self-anchor starts (--harvest; rings start empty)
        if cfg.harvest:
            _mexp_h = (float(getattr(cfg, "macro_explore_temp", 1.0)) > 1.001 or float(getattr(cfg, "macro_explore_eps", 0.0)) > 1e-6)
            _h_stride = int(getattr(cfg, "stream_group_size", 1)) if (_mexp_h and int(getattr(cfg, "stream_group_size", 1)) > 1) else 1
            _h_on_pol = max(1, _h_stride // 4) if _h_stride > 1 else 1
            _h_prob = min(0.85, float(cfg.harvest_prob) * (_h_stride / float(_h_on_pol))) if _h_stride > 1 else float(cfg.harvest_prob)
            harvester = Harvester(env, parse_harvest(cfg.harvest), prob=_h_prob,
                                  max_per_step=cfg.harvest_max_per_step, seed=cfg.seed, starts=starts, log=log,
                                  stream=cfg.start_mode == "stream", state=(resume or {}).get("harvest"),
                                  slot_stride=_h_stride, slot_on_policy=_h_on_pol)
            if cfg.start_mode == "stream":                 # finished slots start from a live anchor at this share
                env.attach_anchors(harvester, cfg.harvest_start_share, seed=cfg.seed)
            log(harvester.describe() + (f" [pure copy-0..{_h_on_pol - 1} stride={_h_stride} prob={_h_prob:.2f}]" if _h_stride > 1 else ""))
        arch = model_arch(cfg)                             # size knobs + the optional parts that are on
        if cfg.inputs_effects:          # effect descriptors: the library's tables (they must follow its vocabularies)
            eff_tables = effects_mod.load_tables()
            lists = env.schema.vocab.lists
            effects_mod.check_vocab(eff_tables, {k: [lists[k].name(i) for i in range(len(lists[k]))]
                                                 for k in effects_mod.EFFECT_KINDS})
            spec.effects = effects_mod.spec_record(eff_tables, {k: spec.vocab[k] for k in effects_mod.EFFECT_KINDS})
            ck_eff = ((resume or {}).get("spec") or {}).get("effects")
            if ck_eff:                  # resume: the checkpoint's layout and tables (loaded with its weights)
                rec = copy.deepcopy(ck_eff)
                for k, r in rec["kinds"].items():
                    if r["rows"] != spec.vocab[k]:              # widened: the new ids' rows come from the library
                        rec["kinds"][k] = dict(r, rows=spec.vocab[k], hash=None, vocab_hash=None)
                spec.effects = rec
        with init_rng(cfg):                                # decoupled: the init has its own generator (init_seed)
            if arch.get("inputs_v4") and spec.resolved_v4 is None:
                spec.resolved_v4 = copy.deepcopy((resume or {}).get("spec", {}).get("resolved_v4"))
                if spec.resolved_v4 is None:
                    spec = v4_spec(spec, spec)
            model = Policy(spec, **arch)                   # on the CPU until the size guard has passed
            if resume is None and cfg.fresh_outlet_init:
                n_init_out = 0
                for o_name in (V2_OUTLETS + EFFECT_OUTLETS + FOOL_OUTLETS + V3_OUTLETS + V4_OUTLETS):
                    mod = getattr(model, o_name, None)
                    if mod is not None and hasattr(mod, "weight"):
                        torch.nn.init.orthogonal_(mod.weight, gain=0.10)
                        n_init_out += 1
                log(f"fresh_outlet_init: orthogonal(gain=0.10) applied to {n_init_out} v2/effects/fool/v3/v4 outlets")
        init_hash = weights_hash(model) if resume is None else None
        model.grad_ckpt = bool(cfg.grad_ckpt)
        model.set_mask_drop_potion(cfg.mask_drop_potion)   # runtime switch: before any compile traces the forward
        n_params = param_count(model)
        act = activation_bytes_per_sample(model, spec, rows=cfg.max_rows)
        check_local_size(cfg, n_params, act, device)
        mb_gib = act * cfg.minibatch / 2 ** 30
        log(f"model: {n_params:,} parameters ({', '.join(f'{k}={v}' for k, v in arch.items())}); estimated saved "
            f"activations {act / 2 ** 20:.2f} MiB/sample -> {mb_gib:.2f} GiB per minibatch of {cfg.minibatch} (fp32"
            + (", trunk checkpointing" if cfg.grad_ckpt else "") + ("; bf16 autocast roughly halves it)" if amp else ")"))
        if device.type == "cuda":
            free, total = torch.cuda.mem_get_info(device)
            need = mb_gib * 2 ** 30 * (0.55 if amp else 1.0)
            if need > 0.7 * free:
                log(f"WARNING: the minibatch's activations (~{need / 2 ** 30:.1f} GiB) exceed 70% of the free GPU memory "
                    f"({free / 2 ** 30:.1f} of {total / 2 ** 30:.1f} GiB): expect an out-of-memory error; use --amp, "
                    f"--grad-checkpoint or a smaller --minibatch")
        t = time.monotonic()
        if cfg.start_mode == "stream":
            env.prime()                                    # the first envs + lookahead stream entries
        warmed = env.pool.warm()
        warm_s = time.monotonic() - t
        log(f"library {env.lib.path} ({env.lib.mode}) {env.lib.version()}; pool warm: {warmed} templates in "
            f"{warm_s:.1f} s; {cfg.envs} envs x {env.threads} threads; floor_step_cap "
            + (f"{floor_cap} (FLOOR_STALL truncation)" if floor_cap else "off"))
        log(f"seeds: seed {cfg.seed} -> init {cfg.init_seed}, sample {cfg.sample_seed}, env {cfg.env_seed}, start "
            f"{cfg.start_seed} (rng scheme {cfg.rng_scheme}); start mode {cfg.start_mode}"
            + (f": seed stream {env.stream.prefix}-<character>-<n> from n = {env.stream.state.next} (lookahead "
               f"{env.lookahead}{' auto' if env.adaptive else ''}, prefetch "
               f"{'background' if env.prefetch_enabled else 'off' if not env.lookahead else 'sync'}); isolation: "
               f"the generator skips the {len(guard.by_seed)} run seeds of {len(guard.sets)} holdout sets"
               if cfg.start_mode == "stream" else
               f": {isolation['start_seeds_checked']} pool seeds checked against {len(guard.sets)} holdout sets "
               f"({len(guard.by_seed)} run seeds): no collision"))
        rewards = EpisodeRewards(cfg.objective, spec.aux_fields, env.schema["last_episode"].fields, cfg.envs,
                                 cfg.ascension, win_bonus=cfg.win_bonus, shaped_floors=cfg.shaped_floors,
                                 boss_bonus=cfg.boss_bonus, boss_hp_bonus=cfg.boss_hp_bonus,
                                 boss_hp_min_act=cfg.boss_hp_min_act, schema=env.schema,
                                 act1_boss_bonus=float(getattr(cfg, "act1_boss_bonus", 0.0)),
                                 double_boss_bonus=float(getattr(cfg, "double_boss_bonus", 0.0)))
        log(f"objective: {cfg.objective}" + (f" (win bonus {cfg.win_bonus})" if cfg.objective == "protocol" else "")
            + (f"; boss bonus {cfg.boss_bonus:g} at every act-2+ boss kill (act k -> k+1 with k >= 1, and a win), in "
               f"the return, not in progress" if cfg.boss_bonus else "")
            + (f"; boss HP bonus {cfg.boss_hp_bonus:g} x boss_death_hp_frac at a death / step cap in an act-"
               f"{cfg.boss_hp_min_act}+ boss fight, in the return, not in progress" if cfg.boss_hp_bonus else "")
            + ("" if rewards.boss_hp is not None else
               f"; boss HP fraction off (the library lacks {', '.join(rewards.boss_hp_missing)})"))
        acq_coefs = {"deck": cfg.acq_deck_coef, "relic": cfg.acq_relic_coef, "upgrade": cfg.acq_upgrade_coef}
        hp_coef = float(cfg.hp_shaping_coef)
        shaper = make_shaper(spec.aux_fields, spec.cols["deck"], cfg.envs, cfg.gamma, acq=bool(cfg.acq_shaping),
                             acq_coefs=acq_coefs, hp_coef=hp_coef)
        if cfg.acq_shaping:
            log(f"acquisition shaping: phi = {cfg.acq_deck_coef} x min(deck - 10, 12) + {cfg.acq_relic_coef} x relics + "
                f"{cfg.acq_upgrade_coef} x upgrades (0 at episode end), F = gamma phi(s') - phi(s) added to the "
                f"{cfg.objective} reward; reward_mean / return_mean / progress stay unshaped")
        if hp_coef:
            log(f"HP shaping: phi = {hp_coef:g} x hp / max_hp (0 at episode end), F = gamma phi(s') - phi(s) added to the "
                f"{cfg.objective} reward (an episode's HP shaping telescopes to -{hp_coef:g} x hp0 / max_hp0); "
                f"reward_mean / return_mean / progress stay unshaped")
        aux_tg = None
        if cfg.aux_heads:
            aux_tg = AuxTargets(spec.aux_fields, env.schema["last_episode"].fields, cfg.rollout, cfg.envs,
                                bootstrap=cfg.aux_bootstrap)
            log(f"aux heads: win_prob (BCE to the episode outcome) + combat_hp_pred (squared error), weight "
                f"{cfg.aux_coef}; running episodes / combats at the window end: "
                + ("bootstrapped from the heads" if cfg.aux_bootstrap else "masked"))

        if cfg.mask_drop_potion:
            log("DiscardPotion mask (--mask-drop-potion): a legal drop row stays only with a full belt and a potion on "
                "offer (an unclaimed potion reward / a stocked, affordable shop potion); applied in the model's forward, "
                "so rollouts, the PPO update and every eval of this model see it; metrics drop_potion_rows_masked / "
                "drop_potion_actions / drop_potion_mask_fallbacks")
        breaker = None
        if cfg.rollout_loop_breaker:
            breaker = LoopBreaker(spec, cfg.envs, k=cfg.loop_breaker_k,     # the library's spec: leave kinds by name
                                  skip_neg=cfg.mask_drop_potion)
            log(f"rollout loop breaker: back at an observation of its last {breaker.window} decisions a slot gives "
                f"probability 0 to the candidates it took there; back there {cfg.loop_breaker_k} times or more, only "
                f"the rows that leave the screen stay (when legal)")
        explorer = None                 # --explore-kinds / --explore-eps (sts2train.explore): rollout sampling only
        if cfg.explore_eps > 0:
            explorer = KindExplorer(spec, cfg.explore_kinds, cfg.explore_eps,
                                    purpose_seed(seed_of(cfg, "sample_seed"), "explore"), logp_mode=cfg.explore_logp,
                                    clip=cfg.clip)
            log(explorer.describe())
        # --- UI revisit cycles (sts2train.cycles): counted in every rollout; --cycle-cost charges the closing step ---
        cycles = CycleDetector(spec, cfg.envs, card_name=env.schema.vocab.cards.name)   # the library's spec
        # --- run-state fields of episodes.jsonl (sts2vec.runstats; logging only, off with --no-episodes-log) ---
        run_stats = RunStats(env.schema, cfg.envs) if cfg.episodes_log else None
        cyc_cost = float(cfg.cycle_cost)
        log("UI revisit cycles (RestSite / Shop -> DeckUpgrade / DeckRemove prompt -> back to the same observation): "
            + (f"cost {cyc_cost} on the trainer's reward of each closing transition" if cyc_cost else "counted only"))
        if cfg.overlap != "off":         # per-lane trackers (per-slot independent); the composites replace the full ones
            def lane_trackers(n: int) -> dict:
                return {"rewards": EpisodeRewards(cfg.objective, spec.aux_fields, env.schema["last_episode"].fields, n,
                                                  cfg.ascension, win_bonus=cfg.win_bonus,
                                                  shaped_floors=cfg.shaped_floors, boss_bonus=cfg.boss_bonus,
                                                  boss_hp_bonus=cfg.boss_hp_bonus,
                                                  boss_hp_min_act=cfg.boss_hp_min_act, schema=env.schema,
                                                  act1_boss_bonus=float(getattr(cfg, "act1_boss_bonus", 0.0)),
                                                  double_boss_bonus=float(getattr(cfg, "double_boss_bonus", 0.0))),
                        "shaper": make_shaper(spec.aux_fields, spec.cols["deck"], n, cfg.gamma,
                                              acq=bool(cfg.acq_shaping), acq_coefs=acq_coefs, hp_coef=hp_coef),
                        "breaker": LoopBreaker(spec, n, k=cfg.loop_breaker_k, skip_neg=cfg.mask_drop_potion)
                        if cfg.rollout_loop_breaker else None,
                        "cycles": CycleDetector(spec, n, card_name=env.schema.vocab.cards.name),
                        "run_stats": RunStats(env.schema, n) if cfg.episodes_log else None}

            ov = OverlapRollout(env, lane_trackers, aux_full=aux_tg, explorer=explorer)
            cycles, breaker = ov.cycles, ov.breaker
            run_stats = None                    # per lane (OverlapRollout)
            shaper = ov.shaper
            log(f"overlap {cfg.overlap}: lanes {[hi - lo for lo, hi in ov.pair.bounds]} (two VecEnvs); the env step of "
                f"one lane runs in a worker thread while the other lane's forward runs")
        eval_at = set(cfg.eval_at)
        if eval_at:
            log(f"fixed-endpoint evals at updates {sorted(eval_at)}: {cfg.eval_at_seedset} x {list(cfg.eval_at_modes)}"
                + (" (sample seed " + str(cfg.eval_at_sample_seed) + ")" if any(m.startswith("sample")
                                                                             for m in cfg.eval_at_modes) else ""))
        if cfg.eval_at_every:
            log(f"periodic fixed-endpoint evals every {cfg.eval_at_every} updates: {cfg.eval_at_seedset} x "
                f"{list(cfg.eval_at_modes)} (checkpoints pinned)")
        if cfg.pin_every:
            log(f"pinned checkpoints every {cfg.pin_every} updates (checkpoints/pinned-<N>.pt, never pruned)")
        if ent_sched:
            log(f"entropy schedule: {cfg.ent_coef:g} -> {cfg.ent_coef_final:g} linear over updates "
                f"{cfg.ent_anneal_start + 1}..{cfg.ent_anneal_start + cfg.ent_anneal_updates + 1} (then constant); this "
                f"session starts at {ent_coef_at(cfg, upd0 + 1):.6g}")
        if cfg.no_best:
            log("--no-best: no evaluation selects best.pt")
        if teacher is not None:
            h_, n_ = cfg.kick_hold_updates, cfg.kick_anneal_updates
            k0 = kick_coef_at(cfg, upd0 + 1)
            log(f"teacher-guided start: teacher {teacher_rec['path']} ({teacher_rec['params']:,} parameters, "
                f"{', '.join(f'{k}={v}' for k, v in teacher_rec['arch'].items())}; weights {teacher_rec['weights_hash']}, "
                f"model inputs {teacher_rec['model_inputs']}), frozen, at update time on every minibatch; loss + "
                f"kick_coef x KL(teacher || student) + kick_value_coef x 0.5 (v_S - v_T)^2 with ({cfg.kick_coef:g}, "
                f"{cfg.kick_value_coef:g}) for updates <= {h_}, linear to 0 at update {h_ + n_}; this session starts "
                f"at ({k0[0]:.6g}, {k0[1]:.6g})")
        # ---

        baseline = None
        if cfg.baseline_steps and resume is None:
            t = time.monotonic()
            tracker = ProgressTracker(spec.aux_fields, env.schema["last_episode"].fields, cfg.envs, cfg.ascension)
            baseline = random_baseline(env, tracker, cfg.baseline_steps, cfg.seed + 1 if cfg.rng_scheme == "legacy"
                                       else purpose_seed(seed_of(cfg, "sample_seed"), "baseline"), starts)
            baseline["seconds"] = round(time.monotonic() - t, 2)
            log(f"random baseline ({cfg.baseline_steps} steps x {cfg.envs}): {baseline}")

        model = model.to(device)
        if teacher is not None:             # never compiled, never in the optimizer, never in a checkpoint
            teacher = teacher.to(device)
        _adam_kw = {"foreach": True} if device.type in ("cuda", "mps") else {}
        opt = torch.optim.Adam(model.parameters(), lr=cfg.lr, eps=1e-5, **_adam_kw)
        rng_restored = None
        best_src = None
        if resume is not None:
            rng_restored = restore_checkpoint(resume, model, opt, rng, device, lr=cfg.lr,
                                              widened=compat["widened_enums"])
            if cfg.inputs_effects:
                log("effect descriptors: the checkpoint's tables are kept; "
                    + ("; ".join(effects_report(model)) or "they equal the library's current tables"))
            ck_cfg = resume.get("config") or {}
            ck_sample = ck_cfg.get("sample_seed")
            ck_sample = int(ck_cfg.get("seed", 0) or 0) if ck_sample is None else int(ck_sample)
            if int(cfg.sample_seed) != ck_sample:          # a fork with a new sampling seed: re-seed, not restore
                torch.manual_seed(purpose_seed(cfg.sample_seed, "sample"))
                rng.bit_generator.state = np.random.default_rng(
                    purpose_seed(cfg.sample_seed, "shuffle")).bit_generator.state
                rng_restored = {k: f"reseeded (sample_seed {ck_sample} -> {cfg.sample_seed})" for k in rng_restored}
            best_eval, last_eval, best_src = evals_history(resume_path, run, upd0, cfg.eval_seedset, best_eval,
                                                           last_eval, metric=cfg.best_metric)
            if cfg.no_best:                     # --no-best: the recomputed best is not carried on either
                best_eval = None
            log(f"resumed from {resume_path} at update {upd0:,} ({c['env_steps']:,} env steps, session {c['sessions']})"
                + (f"; widened {describe_widened(compat['widened_enums'])}" if compat["widened_enums"] else "")
                + f"; rng {rng_restored}; best_eval from {best_src['source']}")
        elif cfg.inputs_effects:
            eff = model.spec.effects
            log(f"effect descriptors: {eff['game_version']} descriptor version {eff['descriptor_version']} from "
                f"{eff.get('source')}; table hashes "
                + ", ".join(f"{k} {v['rows']} rows {v['hash']}" for k, v in eff["kinds"].items()))
        adam_step = optimizer_step(opt)
        if cfg.ei:
            ei = ExpertIteration(raw_ei, cfg.envs, model, cfg, device, amp, run,
                                 state=(resume or {}).get("expert_iteration"))
            log(f"EI {ei.fingerprint[:12]} S={cfg.ei_states} target_share={cfg.ei_share:g} "
                f"K={cfg.ei_k} R={cfg.ei_r} scratch={raw_ei.num_envs - cfg.envs} "
                f"replay={len(ei.replay.rows)} origin={cfg.ei_start_update}")
        updater = MinibatchUpdater(model, opt, cfg, amp, device)
        runner = InferenceRunner(model, amp, cfg.compile, device, static=static)
        mlx_backend = None
        if use_mlx:
            from .mlx_backend.store_mlx import RolloutStoreMLX
            from .mlx_backend.trainer_mlx import MLXTrainerBackend
            mlx_backend = MLXTrainerBackend(model, cfg, log=log)
            if resume is not None and resume.get("mlx_optimizer"):
                if mlx_backend.restore_optimizer_state(resume.get("mlx_optimizer")):
                    log("MLX optimizer state restored from checkpoint")
        tf32 = device.type == "cuda" and torch.backends.cuda.matmul.allow_tf32
        compile_check: dict = {}            # eager vs compiled, once per session (first rollout step / minibatch)
        log(f"device: {device_label}" + (" [bf16 autocast]" if (amp and not use_mlx) else " [mlx bf16 mx.compile]" if (use_mlx and amp) else " [mlx fp32 mx.compile]" if use_mlx else "")
            + (" [trunk checkpointing]" if cfg.grad_ckpt else "")
            + (f" [torch.compile {cfg.compile}: the first update compiles]" if (cfg.compile != "off" and not use_mlx) else "")
            + (f" [static rows: cand / prompt_options {cfg.max_rows} wide]" if static else ""))

        dtypes = {k: env.buffers[k].dtype for k in env.buffers.arrays}
        # --- monitor hook: build (loads a --ref-checkpoint under fork_rng; its input buffers join the store) ---
        from .monitor import build as build_monitor
        mon = build_monitor(monitor, cfg=cfg, run=run, model=model, spec=spec, device=device, amp=amp, static=static,
                            teacher=teacher, library=ModelSpec.from_schema(schema_of(load())), upd0=upd0, log=log,
                            cfg_record=config_dict(cfg))
        # ---
        # the buffers the student and (kick) the teacher read: each model reads its own from the shared batch
        bufs = tuple(dict.fromkeys(model.input_buffers + (teacher.input_buffers if teacher is not None else ())
                                   + (mon.extra_buffers() if mon is not None else ())))
        if bufs != input_buffers(False, False) and ov is not None:
            raise ValueError("model inputs version 2 with --overlap double is not supported (run --overlap off)")
        if use_mlx:
            store = RolloutStoreMLX(spec, cfg.rollout, cfg.envs, cfg.max_rows, dtypes, buffers=bufs)
        else:
            store = RolloutStore(spec, cfg.rollout, cfg.envs, cfg.max_rows, dtypes, device, buffers=bufs)
        macro_exp_on = (ov is None and (float(getattr(cfg, "macro_explore_temp", 1.0)) > 1.001 or float(getattr(cfg, "macro_explore_eps", 0.0)) > 1e-6))
        macro_gc_on = (ov is None and bool(getattr(cfg, "macro_greedy_combat", False)) and int(getattr(cfg, "stream_group_size", 1)) >= 4)
        macro_ppo_pg_w = float(getattr(cfg, "macro_ppo_pg_weight", 1.0))
        macro_decouple_on = (ov is None and float(getattr(cfg, "macro_mc_lr_scale", 0.0)) > 0.0 and macro_ppo_pg_w < 1.0 - 1e-6)
        adv_w = (np.ones((cfg.rollout, cfg.envs), dtype=np.float32)       # --explore-logp decoupled / macro_exp / GCME / decoupled macro PPO
                 if ((explorer is not None and cfg.explore_logp == "decoupled") or macro_exp_on or macro_gc_on or macro_decouple_on) else None)
        ex_mask = (np.zeros((cfg.rollout, cfg.envs), dtype=bool)          # --explore-push: the mixture draws
                   if explorer is not None and cfg.explore_push > 0 else None)
        ex_item = (np.full((cfg.rollout, cfg.envs), -1, dtype=np.int8)    # --explore-push-step: their explore item
                   if ex_mask is not None and cfg.explore_push_step > 0 else None)
        log(f"rollout store: {store.nbytes / 2**20:.0f} MiB on {device_label}")
        if mon is not None:                 # monitor hook: the store to read, the updater's grad probe (group D)
            mon.attach(store, updater)

        ckpts = CheckpointManager(run, cfg.keep_ckpts)
        metrics = JsonlWriter(run / "metrics.jsonl", keep_upto=upd0)
        evals = JsonlWriter(run / "evals.jsonl", keep_upto=upd0)
        episodes_log = EpisodeLog(run / "episodes.jsonl", keep_upto=upd0, enabled=cfg.episodes_log)
        dropped_now = 0
        if resume is not None:          # the checkpoint's in-flight episodes never finish: logged, never reused
            infl = resume.get("inflight")
            if infl is not None:
                rows = [{"slot": a, "n": b, "seed_text": t, "steps": k} for a, b, t, k in
                        zip(infl["slot"], infl["n"], infl["seed_text"], infl["steps"])]
                for r_, sk in zip(rows, infl.get("start_kind") or ()):      # --harvest in stream mode
                    r_["start_kind"] = sk
                episodes_log.write_special(upd0, c["sessions"], rows, "dropped")
                dropped_now = len(rows)
            else:                       # a checkpoint from before the in-flight record: every slot was running
                dropped_now = int((resume.get("config") or {}).get("envs", 0) or 0)
            c["dropped"] += dropped_now
        cycle_log = JsonlWriter(run / "cycles.jsonl", keep_upto=upd0)             # one row per closed cycle
        last_ckpt_path = resume_path if resume is not None else None
        last_ckpt_upd = upd0 if resume is not None else -1
        if cfg.eval_every:
            from sts2vec.protocol import load_seedset

            load_seedset(cfg.eval_seedset)          # fail now, not hours in, on an unknown seed set

        prev_cfg = {}
        if (run / "config.json").exists():
            import json

            with contextlib.suppress(Exception):
                prev_cfg = json.loads((run / "config.json").read_text())
        sessions = list(prev_cfg.get("sessions", []))[: c["sessions"] - 1]
        sessions.append({"session": c["sessions"], "started_at": _now_iso(), "update_start": upd0,
                         "resumed_from": str(resume_path) if resume_path else None, "host": socket.gethostname(),
                         "pid": os.getpid(), "device": str(device), "amp": amp, "compile": cfg.compile,
                         "static_rows": static, "torch": torch.__version__,
                         "cuda_device": torch.cuda.get_device_name(device) if device.type == "cuda" else None,
                         "python": platform.python_version(), "cpu_count": os.cpu_count(), "env_threads": env.threads,
                         "bundle": os.environ.get("STS2TRAIN_BUNDLE"), "encoder_version": spec.encoder_version,
                         "checkpoint_encoder_version": compat["checkpoint_encoder_version"] if compat else None,
                         "model_inputs": compat["model_inputs"] if compat else None,
                         "widened_enums": compat["widened_enums"] if compat else None,
                         "given": given, "config_diff": config_diff(resume, cfg),
                         "seeds": seeds_record(cfg), "rng_restored": rng_restored, "adam_step": adam_step,
                         "init_weights_hash": init_hash, "start_mode": cfg.start_mode,
                         "seed_stream_next": env.stream.state.next if cfg.start_mode == "stream" else None,
                         "dropped_at_start": dropped_now, "best_eval_source": best_src,
                         **({"teacher": teacher_rec} if teacher_rec is not None else {})})
        from sts2vec.evaluate import repo_sha

        atomic_write_json(run / "config.json", {
            "config": config_dict(cfg), "arch": arch, "params": n_params, "encoder_version": spec.encoder_version,
            "checkpoint_encoder_version": compat["checkpoint_encoder_version"] if compat else None,
            "resume_compat": compat,
            "library": {"path": str(env.lib.path), "mode": env.lib.mode, "version": env.lib.version()},
            "env": {"step_cap": cfg.step_cap, "floor_step_cap": floor_cap,
                    "floor_step_cap_supported": bool(getattr(env.schema, "supports_floor_step_cap", False)),
                    **({"macros": list(env.macros)} if getattr(env, "macros", ()) else {})},
            "repo_sha": repo_sha(), "sessions": sessions, "start_pool": starts.summary() if starts else None,
            "start_mode": cfg.start_mode, "seeds": seeds_record(cfg),
            "isolation": dict(isolation, collisions_skipped=env.stream.state.skipped) if cfg.start_mode == "stream"
            else isolation, "seed_stream": track.record(), "blind_eval": blind_eval,
            "blind_eval_at": blind_eval_at,
            "harvest": harvester.record() if harvester is not None else None})

        stop = {"signal": None}

        def on_signal(signum, frame):
            if stop["signal"] is not None and signum == signal.SIGINT:
                raise KeyboardInterrupt
            stop["signal"] = signal.Signals(signum).name
            log(f"{stop['signal']}: stopping after this update (checkpoint first); send SIGINT again to abort")

        if threading.current_thread() is threading.main_thread():
            for sg in (signal.SIGINT, signal.SIGTERM):
                old_handlers[sg] = signal.signal(sg, on_signal)

        def save(upd: int) -> Path:
            nonlocal last_ckpt_path, last_ckpt_upd
            if mlx_backend is not None:
                mlx_backend.sync_to_torch(model)
            if cfg.start_mode == "stream":
                extra = {"seed_stream": track.state_dict()}
            else:                       # a pool session keeps a stream's counter for a later stream session
                extra = dict(track.state_dict(), **({"seed_stream": carried_stream} if carried_stream else {}))
            if harvester is not None:   # the run's harvest counters (the rings are not kept: a resume starts empty)
                extra["harvest"] = harvester.state_dict()
            if ei is not None:
                extra["expert_iteration"] = ei.state_dict()
            if mlx_backend is not None:
                extra["mlx_optimizer"] = mlx_backend.export_optimizer_state()
            state = make_checkpoint(model, opt, spec, cfg, dict(c, updates=upd), rng, device, best_eval=best_eval,
                                    last_eval=last_eval, inflight=track.inflight(), **extra)
            last_ckpt_path = ckpts.save(state, upd)
            last_ckpt_upd = upd
            if ema_state is not None and ema_n >= 2:
                ema_path = run / "checkpoints" / "ema.pt"
                atomic_torch_save({
                    "format": CKPT_FORMAT, "spec": spec.to_json(),
                    "model": {k: v.clone() for k, v in ema_state.items()},
                    "config": config_dict(cfg), "arch": model.arch,
                    "updates": upd, "env_steps": c["env_steps"], "ema_updates": ema_n,
                    **head_record(model),
                }, ema_path)
            return last_ckpt_path

        def run_eval(upd: int) -> dict | None:
            nonlocal best_eval, last_eval
            from .evaluate import evaluate_model

            if last_ckpt_upd != upd:
                save(upd)
            out = run / "evals" / f"u{upd:07d}"
            t = time.monotonic()
            model.eval()
            try:
                if blind_eval is not None:      # allowed (--allow-blind --purpose): every access is logged
                    check_blind_eval(cfg.eval_seedset, allow_blind=cfg.allow_blind, purpose=cfg.blind_purpose,
                                     log_dir=run, weights_hash=weights_hash(model))
                rep = evaluate_model(model, spec, cfg.eval_seedset, str(out), weights_hash=weights_hash(model),
                                     checkpoint=str(last_ckpt_path), threads=cfg.eval_threads or min(os.cpu_count() or 4, 8),
                                     device=device_label, loop_breaker=cfg.loop_breaker,
                                     loop_breaker_k=cfg.loop_breaker_k, log=lambda m: None,
                                     allow_blind=cfg.allow_blind, blind_purpose=cfg.blind_purpose,
                                     macros=cfg.macros or None)
            except Exception as e:  # an eval failure must not end a multi-hour run
                log(f"eval at update {upd} failed: {type(e).__name__}: {e}")
                row = {"update": upd, "env_steps": c["env_steps"], "seedset": cfg.eval_seedset,
                       "error": f"{type(e).__name__}: {e}", "seconds": round(time.monotonic() - t, 2)}
                evals.write(row)
                return row
            h = rep["headline"]
            row = {"update": upd, "env_steps": c["env_steps"], "wall_s": round(c["wall_s"], 1), "time": _now_iso(),
                   "seedset": cfg.eval_seedset, "progress_mean": h["progress_mean"],
                   "progress_ci95": h.get("progress_ci95"), "progress_median": h.get("progress_median"),
                   "wins": h["wins"], "games": h["games"], "win_rate": h["wins"] / max(h["games"], 1),
                   "floor_mean": h.get("floor_mean"), "results": h.get("results"), "act_reached": h.get("act_reached"),
                   "replayable": h.get("replayable"), "weights_hash": weights_hash(model),
                   "checkpoint": _rel(last_ckpt_path, run), "dir": _rel(out, run),
                   "seconds": round(time.monotonic() - t, 2)}
            lb = rep.get("loop_breaker")
            if lb:
                row.update(loop_breaker=lb["mode"], loop_breaks=lb["loop_breaks"], no_op_actions=lb["no_op_actions"],
                           cycle_revisits=lb.get("cycle_revisits"))
            skip = best_skip_reason(row)
            if skip:
                row["best_skip"] = skip
            evals.write(row)
            if mon is not None:                 # monitor hook: W&B eval row + per-game table, eval alerts
                mon.on_eval(row, out)
            last_eval = row
            if not cfg.no_best and is_new_best(row, best_eval, metric=cfg.best_metric):   # best.pt: clean eval best
                best_eval = row
                ckpts.mark_best(last_ckpt_path)
                if cfg.live_best_path:
                    save_checkpoint(Path(cfg.live_best_path), model, spec, cfg,
                                    {"updates": upd, "env_steps": c["env_steps"], "best_eval": row})
            pm = row["progress_mean"]
            log(f"[eval u{upd}] {cfg.eval_seedset}: progress {'n/a' if pm is None else format(pm, '.4f')} "
                f"wins {row['wins']}/{row['games']} floor {row['floor_mean']} ({row['seconds']:.1f} s)"
                + (f" loop breaks {lb['loop_breaks']}" if lb and lb["loop_breaks"] else "")
                + (" *best*" if best_eval is row else "") + (f" [not eligible for best.pt: {skip}]" if skip else ""))
            return row

        def run_eval_at(upd: int) -> list[dict]:
            """Fixed-endpoint evaluation (--eval-at): every eval_at_modes mode on eval_at_seedset, the checkpoint
            pinned; one evals.jsonl row per mode (``mode``, ``eval_at``); never selects best.pt."""
            from .evaluate import evaluate_model, parse_mode

            if last_ckpt_upd != upd:
                save(upd)
            pinned = ckpts.pin(last_ckpt_path, upd)
            wh = weights_hash(model)
            model.eval()
            rows = []
            for mode in cfg.eval_at_modes:
                pol, br = parse_mode(mode)
                out = run / "evals" / f"u{upd:07d}" / mode
                t = time.monotonic()
                base = {"update": upd, "env_steps": c["env_steps"], "wall_s": round(c["wall_s"], 1), "time": _now_iso(),
                        "seedset": cfg.eval_at_seedset, "mode": mode, "eval_at": True, "policy": pol,
                        "breaker": "on" if br else "off",
                        "sample_seed": int(cfg.eval_at_sample_seed) if pol == "sample" else None,
                        "weights_hash": wh, "checkpoint": _rel(pinned, run), "dir": _rel(out, run)}
                try:
                    if blind_eval_at is not None:   # allowed (--allow-blind --purpose): every access is logged
                        check_blind_eval(cfg.eval_at_seedset, allow_blind=cfg.allow_blind, purpose=cfg.blind_purpose,
                                         log_dir=run, weights_hash=wh)
                    rep = evaluate_model(model, spec, cfg.eval_at_seedset, str(out), weights_hash=wh,
                                         checkpoint=str(pinned),
                                         threads=cfg.eval_threads or min(os.cpu_count() or 4, 8), device=device_label,
                                         loop_breaker=br, loop_breaker_k=cfg.loop_breaker_k, policy=pol,
                                         sample_seed=cfg.eval_at_sample_seed, repeat=0, log=lambda m: None,
                                         allow_blind=cfg.allow_blind, blind_purpose=cfg.blind_purpose,
                                         macros=cfg.macros or None)
                except Exception as e:  # an eval failure must not end a multi-hour run
                    log(f"eval-at u{upd} {mode} failed: {type(e).__name__}: {e}")
                    row = {**base, "error": f"{type(e).__name__}: {e}", "seconds": round(time.monotonic() - t, 2)}
                    evals.write(row)
                    rows.append(row)
                    continue
                h, cy, lb = rep["headline"], rep.get("cycles") or {}, rep.get("loop_breaker") or {}
                row = {**base, "progress_mean": h["progress_mean"], "progress_ci95": h.get("progress_ci95"),
                       "progress_median": h.get("progress_median"), "wins": h["wins"], "games": h["games"],
                       "win_rate": h["wins"] / max(h["games"], 1), "floor_mean": h.get("floor_mean"),
                       "results": h.get("results"), "act_reached": h.get("act_reached"),
                       "replayable": h.get("replayable"), "stuck": (h.get("results") or {}).get("stuck"),
                       "cycles": cy.get("cycles"), "cycles_rest": cy.get("cycles_rest"),
                       "cycles_shop": cy.get("cycles_shop"), "games_with_cycle": cy.get("games_with_cycle"),
                       "loop_breaks": lb.get("loop_breaks"), "games_with_loop_breaks": lb.get("games_with_loop_breaks"),
                       "seconds": round(time.monotonic() - t, 2)}
                evals.write(row)
                if mon is not None:             # monitor hook
                    mon.on_eval(row, out)
                rows.append(row)
            log(f"[eval-at u{upd}] {cfg.eval_at_seedset}: " + "; ".join(
                f"{r['mode']} " + (f"error {r['error']}" if r.get("error") else
                                   f"progress {r['progress_mean']:.4f} stuck {r['stuck']} cycles {r['cycles']} in "
                                   f"{r['games_with_cycle']} games breaker games {r['games_with_loop_breaks']}")
                for r in rows))
            return rows

        recent: deque = deque(maxlen=20)
        errors_seen: dict[str, int] = {}
        totals_t = dict(env_s=0.0, infer_s=0.0, update_s=0.0, eval_s=0.0, ckpt_s=0.0)
        session_steps = 0
        state = "running"

        last_sps: float | None = None

        def write_status(upd: int, state: str, reason: str | None = None) -> None:
            r_eps = sum(x["episodes"] for x in recent)
            atomic_write_json(run / "status.json", {
                "state": state, "stop_reason": reason, "update": upd, "env_steps": c["env_steps"],
                "episodes": c["episodes"], "wins": c["wins"], "wall_s": round(c["wall_s"], 1),
                "session": c["sessions"], "session_s": round(time.monotonic() - session_start, 1),
                "env_steps_per_s": last_sps,
                "env_steps_per_s_session": round(session_steps / max(time.monotonic() - train_start, 1e-9), 1),
                "recent": {"updates": len(recent), "episodes": r_eps,
                           "progress_mean": (sum(x["progress_sum"] for x in recent) / r_eps) if r_eps else None,
                           "win_rate": (sum(x["wins"] for x in recent) / r_eps) if r_eps else None,
                           "floor_mean": (sum(x["floor_sum"] for x in recent) / r_eps) if r_eps else None,
                           **recent_view(recent)},
                **({"harvest_live": harvester.live()} if harvester is not None else {}),
                "best_eval": best_eval, "last_eval": last_eval,
                "last_checkpoint": _rel(last_ckpt_path, run),
                "last_checkpoint_update": last_ckpt_upd if last_ckpt_upd >= 0 else None,
                "objective": cfg.objective, "params": n_params, "device": device_label, "amp": amp,
                "max_hours": cfg.max_hours, "max_updates": cfg.max_updates, "max_env_steps": cfg.max_env_steps,
                "start_mode": cfg.start_mode, "starts": c["starts"], "dropped_total": c["dropped"], **track.metrics(),
                "pid": os.getpid(), "host": socket.gethostname(), "updated_at": _now_iso()})

        hooks_on = bool(EPISODE_HOOKS) or bool(episode_hooks)
        obs = env.reset()
        track.count_starts(None, env.info())           # pool mode: the reset's starts (stream: counted itself)
        if ov is None:
            rewards.reset(obs["aux"], start_entry=env.info()["start_entry"], obs=obs)
        if harvester is not None:                       # --harvest is refused with --overlap double
            harvester.reset(obs, env.info()["start_entry"])
        macro_mc = None
        macro_is_comb_col = spec.aux_fields.index("is_combat")
        macro_cand_kind_col = int((spec.cols.get("cand") or {}).get("kind", 0))
        macro_cand_card_col = int((spec.cols.get("cand") or {}).get("card_id", 7))
        macro_strat_spec = StrategicMacroSpec(spec)
        s_grp_eff = max(1, int(getattr(cfg, "stream_group_size", 1)))
        _n_on_pol = max(1, s_grp_eff // 4) if s_grp_eff > 1 else 1
        _ucb_boost = float(getattr(cfg, "macro_ucb_boost", 0.0))
        _ucb_half = min(s_grp_eff, _n_on_pol + max(1, s_grp_eff // 4))
        ucb_slot_scale_np = np.where(
            ((np.arange(cfg.envs) % s_grp_eff) >= _n_on_pol) & ((np.arange(cfg.envs) % s_grp_eff) < _ucb_half),
            1.0, 0.0
        ).astype(np.float32) if (s_grp_eff > 1 and _ucb_boost > 0.0) else np.ones(cfg.envs, dtype=np.float32)
        ucb_slot_scale_gpu = torch.from_numpy(ucb_slot_scale_np).to(device) if _ucb_boost > 0.0 else None
        _gc_frac = float(getattr(cfg, "macro_gc_frac", 0.75))
        _n_gc = max(_n_on_pol + 1, min(s_grp_eff - 1, int(round(s_grp_eff * _gc_frac)))) if macro_gc_on else s_grp_eff
        gc_slots = ((np.arange(cfg.envs) % s_grp_eff) < _n_gc) if macro_gc_on else np.zeros(cfg.envs, dtype=bool)
        if macro_gc_on:
            macro_exp_slots = ((np.arange(cfg.envs) % s_grp_eff) >= _n_on_pol) & gc_slots
            log(f"gcme: Greedy-Combat Macro Evaluation enabled (G={s_grp_eff} -> {_n_on_pol} greedy+onpol_macro [harvest], "
                f"{_n_gc - _n_on_pol} greedy+explore_macro, {s_grp_eff - _n_gc} stoch_combat; G_mc={_n_gc} zero-noise causal macro groups)")
        else:
            macro_exp_slots = ((np.arange(cfg.envs) % s_grp_eff) >= _n_on_pol) if s_grp_eff > 1 else np.ones(cfg.envs, dtype=bool)
        if ov is None and float(getattr(cfg, "macro_mc_lr_scale", 0.0)) > 0.0:
            s_grp = int(getattr(cfg, "stream_group_size", 1))
            grpo_w = float(getattr(cfg, "macro_mc_grpo_weight", 0.65))
            mc_grp = _n_gc if macro_gc_on else s_grp
            macro_mc = MacroMCTracker(spec, cfg.envs, store.buffers, cfg.max_rows,
                                      group_size=mc_grp, grpo_weight=grpo_w,
                                      hp_shaping_coef=float(cfg.hp_shaping_coef),
                                      on_policy_copies=_n_on_pol,
                                      slot_stride=s_grp_eff,
                                      slot_mask=(gc_slots if macro_gc_on else None))
            init_anc = harvester.is_anchor(env.info()["start_entry"]) if harvester is not None else None
            macro_mc.reset_all(init_anc)
            log(f"macro_mc: full-episode unbootstrapped macro credit assignment enabled "
                f"(lr_scale={cfg.macro_mc_lr_scale:g}, mc_ent={float(getattr(cfg, 'macro_mc_ent_coef', 0.0)):g}, ppo_pg_w={macro_ppo_pg_w:g}"
                + (f", paired_grpo G={mc_grp}/{s_grp} w={grpo_w:.2f}" if mc_grp > 1 else "")
                + (f", strategic_exp T={float(cfg.macro_explore_temp):g} eps={float(cfg.macro_explore_eps):g}" if macro_exp_on else "")
                + ")")
        winner_sil = None
        if ov is None and float(getattr(cfg, "winner_sil_lr_scale", 0.0)) > 0.0:
            winner_sil = WinnerSILTracker(
                spec, cfg.envs, store.buffers, cfg.max_rows,
                macro_slot_mask=(gc_slots if macro_gc_on else None),
                boss_slot_mask=(~gc_slots if macro_gc_on else None),
            )
            init_anc_s = harvester.is_anchor(env.info()["start_entry"]) if harvester is not None else None
            winner_sil.reset_all(init_anc_s)
            log(f"winner_sil: bounded-KL ReST-EM Winner-SIL enabled "
                f"(lr_scale={float(cfg.winner_sil_lr_scale):g}, beta_kl={float(cfg.winner_sil_beta_kl):g}, "
                f"streams={'GreedyMacroWin+StochAct2+BossWin' if macro_gc_on else 'MacroWin+Act2+BossWin'})")
        # Isolated Adam optimizer for Macro-MC, Winner-SIL & Null-Space EI (Fool v10.2/v12.0): prevents auxiliary
        # steps from corrupting PPO's Adam first/second moments (m_t, v_t) between updates!
        ei_ns_beta = float(getattr(cfg, "ei_nullspace_beta", 0.0)) if ei is not None else 0.0
        cand_syn_lr_mult = max(0.1, float(getattr(cfg, "cand_syn_lr_mult", 1.0)))
        if macro_mc is not None or winner_sil is not None or ei_ns_beta > 0.0:
            syn_params = [p for n, p in model.named_parameters() if n.startswith("cand_syn.")]
            base_aux_params = [p for n, p in model.named_parameters() if not n.startswith("cand_syn.")]
            if syn_params and abs(cand_syn_lr_mult - 1.0) > 1e-6:
                opt_aux = torch.optim.Adam(
                    [
                        {"params": base_aux_params, "lr": cfg.lr, "lr_mult": 1.0},
                        {"params": syn_params, "lr": cfg.lr * cand_syn_lr_mult, "lr_mult": cand_syn_lr_mult},
                    ],
                    eps=1e-5,
                    **_adam_kw,
                )
                log(f"cand_syn_lr_mult: opt_aux CandSynergyBlock accelerated {cand_syn_lr_mult:.1f}x ({sum(p.numel() for p in syn_params):,} params)")
            else:
                opt_aux = torch.optim.Adam([{"params": list(model.parameters()), "lr": cfg.lr, "lr_mult": 1.0}], eps=1e-5, **_adam_kw)
        else:
            opt_aux = None
        # Critic+Aux-only warmup optimizer (Fool v11.1): eliminates value-scale shock & empty-Harvest Act-1 flood on
        # every weights-only resume, reward change, or ascension jump (A8->A9->A10) with EXACT KL === 0.000000!
        critic_warm_n = max(0, int(getattr(cfg, "critic_warmup_updates", 0)))
        critic_params = [p for n, p in model.named_parameters() if n.startswith(CRITIC_HEAD_PREFIXES)]
        non_critic_params = [p for n, p in model.named_parameters() if not n.startswith(CRITIC_HEAD_PREFIXES)]
        opt_critic = (
            torch.optim.Adam(critic_params, lr=max(float(cfg.lr) * 10.0, 4.0e-4), eps=1e-5)
            if (critic_warm_n > 0 and critic_params) else None
        )
        if opt_critic is not None:
            log(f"critic_warmup: freezing actor/trunk for first {critic_warm_n} session updates "
                f"(value/aux heads only, {sum(p.numel() for p in critic_params):,} params, "
                f"lr={opt_critic.param_groups[0]['lr']:.1e}, KL=0.000000 exact)")
        comb_kl_beta = float(getattr(cfg, "macro_combat_kl_beta", 0.0))
        comb_branch = (
            np.zeros((cfg.rollout, cfg.envs), dtype=bool)
            if (macro_mc is not None and comb_kl_beta > 0.0 and ov is None) else None
        )
        non_boss_branch = (
            np.zeros((cfg.rollout, cfg.envs), dtype=bool)
            if (ei is not None and ei_ns_beta > 0.0 and ov is None) else None
        )
        ei_mn_pt = spec.cols["map_nodes"]["point_type"] if non_boss_branch is not None else -1
        ei_mn_cur = spec.cols["map_nodes"]["current"] if non_boss_branch is not None else -1
        ei_pt_boss = (spec.enum_names["MapPointType"].index("Boss")
                      if (non_boss_branch is not None and "Boss" in spec.enum_names.get("MapPointType", ())) else -1)
        if non_boss_branch is not None:
            log(f"ei_nullspace: isolated opt_aux Boss FightSearch distillation with full-distribution KL anchor (beta={ei_ns_beta:g})")
        r_obj = None
        if shaper is not None:
            if ov is None:
                shaper.reset(obs["aux"], obs["deck"])
            r_obj = np.zeros((cfg.rollout, cfg.envs), dtype=np.float32)     # the objective's reward (unshaped)
        if ov is None:
            cycles.observe(obs, episode_ids=env.info()["episode_id"])      # --- sts2train.cycles: first observations
        else:
            ov.reset()                                                      # every lane's trackers
        cyc_r = None
        if cyc_cost:                                                        # the cycle cost charged per step
            cyc_r = np.zeros((cfg.rollout, cfg.envs), dtype=np.float32)
            if r_obj is None:
                r_obj = np.zeros((cfg.rollout, cfg.envs), dtype=np.float32)
        train_start = time.monotonic()
        last_ckpt_t = train_start
        last_update_s = 0.0
        ema_param_keys = {k for k, _ in model.named_parameters()}
        ema_state: dict[str, torch.Tensor] | None = (
            {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            if float(getattr(cfg, "ema_decay", 0.0)) > 0.0 else None
        )
        ema_n = 0
        upd = upd0
        reason = None
        write_status(upd, state)

        while True:
            elapsed = time.monotonic() - session_start
            if stop["signal"]:
                reason = f"signal {stop['signal']}"
            elif cfg.max_updates and upd >= cfg.max_updates:
                reason = "max_updates"
            elif cfg.max_env_steps and c["env_steps"] >= cfg.max_env_steps:
                reason = "max_env_steps"
            elif cfg.max_hours and elapsed + last_update_s > cfg.max_hours * 3600:
                reason = "max_hours"
            if reason:
                break
            t_iter = time.monotonic()
            if device.type == "cuda":
                torch.cuda.reset_peak_memory_stats(device)
            elif use_mlx:
                mlx_backend.reset_peak_memory()
            ep_this: list[dict] = []
            env_s = infer_s = 0.0
            n_steps = se_n = cg_n = il_n = over_n = fs_n = 0
            model.eval()
            ov_st = None
            if ov is None:
                for t in range(cfg.rollout):
                    t0 = time.monotonic()
                    cand_n = obs["cand_n"].copy()
                    if ei is not None:
                        ei.count_decisions(obs)
                    if aux_tg is not None:
                        aux_tg.before(t, obs["aux"])
                    x = None if use_mlx else obs_to_device(obs, device, max_rows=cfg.max_rows, static=static, buffers=store.buffers)
                    if (not use_mlx) and runner.compiled is not None and "forward" not in compile_check:
                        compile_check["forward"] = chk = check_compiled_forward(runner, x, amp=amp, tf32=tf32)
                        log(f"compiled rollout forward vs eager: logits rel {chk['logits_rel']:.2e}, values rel "
                            f"{chk['value_rel']:.2e} (tol {chk['tol']:g}): {'OK' if chk['ok'] else 'MISMATCH'}")
                        if not chk["ok"]:
                            raise CompiledMismatchError(f"the compiled rollout forward disagrees with eager ({chk}); "
                                                        f"rerun with --compile off")
                    ex_kw = {}
                    lp_beh_override = None
                    is_macro_t = (obs["aux"][:, macro_is_comb_col] == 0) & (cand_n > 1)
                    if explorer is not None:            # the mixture draw (rollout only; obs is still this step's)
                        ex_kw["explore"] = lambda lg, d_, a_, lp_: explorer(obs, lg, d_, a_, lp_, update=upd + 1, t=t)
                    elif macro_exp_on or macro_gc_on:
                        is_comb_t = obs["aux"][:, macro_is_comb_col] != 0
                        fresh_t = macro_mc.fresh_ok if macro_mc is not None else (
                            ~harvester.is_anchor(env.info()["start_entry"]) if harvester is not None else np.ones(cfg.envs, dtype=bool)
                        )
                        m_mask = (macro_exp_slots & is_macro_t & fresh_t) if macro_exp_on else np.zeros(cfg.envs, dtype=bool)
                        gc_mask = (gc_slots & fresh_t & is_comb_t & (cand_n > 0)) if macro_gc_on else np.zeros(cfg.envs, dtype=bool)
                        if m_mask.any() or gc_mask.any():
                            beh_box = [None]
                            if use_mlx:
                                ck_gpu = None
                                cc_gpu = None
                            else:
                                ck_gpu = x["cand"][:, :, macro_cand_kind_col] if m_mask.any() else None
                                cc_gpu = x["cand"][:, :, macro_cand_card_col] if (m_mask.any() and _ucb_boost > 0.0) else None
                            ucb_t = macro_mc.ucb_bonus_tensor(_ucb_boost, device) if (m_mask.any() and _ucb_boost > 0.0 and macro_mc is not None) else None
                            ucb_def_t = macro_mc.ucb_deficit_tensor(device) if (m_mask.any() and _ucb_boost > 0.0 and macro_mc is not None) else None
                            if m_mask.any():
                                if macro_mc is not None:
                                    _t_eff, _e_eff = macro_mc.adaptive_explore_params(
                                        float(cfg.macro_explore_temp), float(cfg.macro_explore_eps)
                                    )
                                else:
                                    _t_eff, _e_eff = float(cfg.macro_explore_temp), float(cfg.macro_explore_eps)
                            else:
                                _t_eff, _e_eff = 1.0, 0.0
                            def _macro_ex(lg, d_, a_, lp_, _mm=m_mask, _gm=gc_mask, _box=beh_box, _ck=ck_gpu, _cc=cc_gpu, _ub=ucb_t, _ud=ucb_def_t, _te=_t_eff, _ee=_e_eff):
                                if _mm.any():
                                    if _ck is None:
                                        cw = lg.shape[1]
                                        c_arr = obs["cand"][:, :min(cw, obs["cand"].shape[1])]
                                        if c_arr.shape[1] < cw:
                                            c_arr = np.pad(c_arr, ((0, 0), (0, cw - c_arr.shape[1]), (0, 0)))
                                        _ck = torch.from_numpy(np.ascontiguousarray(c_arr[:, :, macro_cand_kind_col]))
                                        if _ucb_boost > 0.0:
                                            _cc = torch.from_numpy(np.ascontiguousarray(c_arr[:, :, macro_cand_card_col]))
                                    a_o, lp_b, lp_p = sample_macro_counterfactual(
                                        lg, a_, lp_, _mm,
                                        temp=_te,
                                        eps=_ee,
                                        cand_kind=_ck,
                                        strat_spec=macro_strat_spec,
                                        cand_card_id=_cc,
                                        ucb_card_bonus=_ub,
                                        ucb_card_deficit=_ud,
                                        ucb_slot_scale=ucb_slot_scale_gpu,
                                    )
                                    _box[0] = lp_b
                                    w_is = torch.exp((lp_p - lp_b).clamp(-20.0, 0.0)).cpu().numpy().astype(np.float32)
                                else:
                                    a_o, lp_p = a_, lp_
                                    w_is = np.ones(lg.shape[0], dtype=np.float32)
                                if _gm.any():
                                    gm_t = torch.as_tensor(_gm, dtype=torch.bool, device=lg.device)
                                    a_gr = lg.argmax(dim=-1)
                                    lp_all = F.log_softmax(lg.float(), dim=-1)
                                    lp_gr = lp_all.gather(1, a_gr.unsqueeze(1)).squeeze(1).to(lp_p.dtype)
                                    a_o = torch.where(gm_t, a_gr, a_o)
                                    lp_p = torch.where(gm_t, lp_gr, lp_p)
                                    w_is[_gm] = 0.0  # Zero off-policy combat PG in PPO; V(s) & aux learn true greedy-combat values!
                                return a_o, lp_p, w_is
                            ex_kw["explore"] = _macro_ex
                            lp_beh_override = beh_box
                    if use_mlx:
                        mlx_seed = int(rng.integers(0, 2**31 - 1))
                        a_np, logp_np, val_np = mlx_backend.infer_sample(
                            obs,
                            max_rows=cfg.max_rows,
                            rng_seed=mlx_seed,
                            adjust=(None if breaker is None else (lambda lg: breaker.apply(obs, lg))),
                            **ex_kw,
                        )
                        if adv_w is not None:
                            if ex_kw and mlx_backend.explore_w is not None:
                                adv_w[t] = mlx_backend.explore_w
                            else:
                                adv_w[t] = 1.0
                        if ex_mask is not None:
                            ex_mask[t] = explorer.last_explored
                        if ex_item is not None:
                            ex_item[t] = explorer.last_explored_item
                        store.put_obs(t, obs)
                        valid = cand_n > 0
                        a_np[~valid] = -1
                        if breaker is not None:
                            breaker.commit(a_np)
                        cycles.commit(a_np, obs)
                        if run_stats is not None:
                            run_stats.observe(obs)
                        store.actions[t] = np.maximum(a_np, 0)
                        store.logp[t] = logp_np
                        store.values[t] = val_np
                        store.valid[t] = valid
                    else:
                        if breaker is None:
                            a, logp, value = runner.sample(x, **ex_kw)
                        else:                               # obs is still this step's (the env steps below)
                            a, logp, value = runner.sample(x, adjust=lambda lg: breaker.apply(obs, lg), **ex_kw)
                        if adv_w is not None:
                            if ex_kw and getattr(runner, "explore_w", None) is not None:
                                adv_w[t] = runner.explore_w
                            else:
                                adv_w[t] = 1.0
                        if ex_mask is not None:
                            ex_mask[t] = explorer.last_explored
                        if ex_item is not None:
                            ex_item[t] = explorer.last_explored_item
                        store.put(t, x, obs)
                        a_np = a.cpu().numpy().astype(np.int32)
                        valid = cand_n > 0
                        a_np[~valid] = -1
                        if breaker is not None:
                            breaker.commit(a_np)
                        cycles.commit(a_np, obs)            # sts2train.cycles: the actions taken here (obs still this step's)
                        if run_stats is not None:           # episodes.jsonl fields: the observation decided at (pre-step)
                            run_stats.observe(obs)
                        store.actions[t] = np.maximum(a_np, 0)
                        store.logp[t] = logp.cpu().numpy()
                        store.values[t] = value.cpu().numpy()
                        store.valid[t] = valid
                    if comb_branch is not None:
                        comb_branch[t] = (obs["aux"][:, macro_is_comb_col] != 0) & valid & (cand_n > 1)
                    if non_boss_branch is not None:
                        # Full-distribution Null-Space Anchor (Fool v12.1): anchor ALL live branching states
                        # (Boss + Elite + Hallway + Macro) so sharp-flip EI overrides on 16 searched Boss states
                        # NEVER smear global Boss combat entropy (fixes v12.0 ent 0.266->0.432 blowup)!
                        non_boss_branch[t] = valid & (cand_n > 1)
                    if macro_mc is not None:
                        lp_beh_np = lp_beh_override[0].cpu().numpy() if (lp_beh_override is not None and lp_beh_override[0] is not None) else store.logp[t]
                        macro_mc.record_before_step(obs, store.actions[t], store.logp[t], store.values[t], valid, beh_logp=lp_beh_np)
                    if winner_sil is not None:
                        winner_sil.record_before_step(obs, store.actions[t], mlx_backend.last_logits if use_mlx else runner.last_logits, valid)
                    t1 = time.monotonic()
                    obs, rew, term, trunc, status, info = env.step(a_np)
                    t2 = time.monotonic()
                    done = (term | trunc).astype(bool)
                    if harvester is not None:           # combat entries of fresh-started episodes -> anchors
                        harvester.step(obs, done, info["start_entry"], status, upd + 1, t)
                    if breaker is not None:             # auto-reset slots start new episodes
                        breaker.reset(done)
                    r, fin = rewards.step(rew, done, info["last_episode"], obs["aux"], start_entry=info["start_entry"],
                                          obs=obs)
                    if done.any():
                        track.count_starts(done, info)          # pool mode: the auto-reset starts
                    if fin:
                        track.annotate(fin)                     # seed_text / seed_n / start_kind of each ended episode
                    if macro_mc is not None:
                        nxt_anc = harvester.is_anchor(info["start_entry"]) if harvester is not None else None
                        macro_mc.record_after_step(r, term, trunc, fin, nxt_anc)
                    if winner_sil is not None:
                        nxt_anc_s = harvester.is_anchor(info["start_entry"]) if harvester is not None else None
                        winner_sil.record_after_step(obs, term, trunc, fin, nxt_anc_s)
                    if fin and hooks_on:
                        for e in fin:
                            e["update"], e["t"] = upd + 1, t
                            e["fields"] = EPISODE_HOOKS.fields(e, episode_hooks)
                    if run_stats is not None and fin:   # from the pre-step snapshot + last_episode (not obs: the
                        run_stats.attach(fin, info["last_episode"])     # successors' first observations)
                    if aux_tg is not None:
                        aux_tg.after(t, term, trunc, info["last_episode"], obs["aux"])
                    if shaper is not None:              # shaping: PPO trains on r + F, the logs keep r apart
                        f_acq, ended = shaper.step(done, obs["aux"], obs["deck"])
                        annotate_shaping(fin, ended, shaper)
                        r_obj[t] = r
                        r = r + f_acq
                    # --- sts2train.cycles hook: did this transition close a verified UI revisit cycle (cost once) ---
                    closed = cycles.after_step(obs, done, fin, episode_ids=info["episode_id"], t=t)
                    if cyc_r is not None:
                        if shaper is None:
                            r_obj[t] = r
                        cyc_r[t] = np.float32(cyc_cost) * closed
                        r = r - cyc_r[t]
                    if adv_w is not None and macro_decouple_on:
                        # Decoupled Dual-Horizon Actor-Critic: damp/zero myopic PPO pg_loss on non-combat macro steps
                        # (preserving full PPO gradient on combat AND on UI-cycle-closing steps!) so Macro-GRPO owns macro!
                        dec_mask = is_macro_t & (closed == 0)
                        adv_w[t, dec_mask] *= np.float32(macro_ppo_pg_w)
                    # ---
                    store.rewards[t] = r
                    store.dones[t] = done
                    se = int(np.count_nonzero(status & STATUS["SIM_ERROR"]))
                    cg = int(np.count_nonzero(status & STATUS["CONTENT_GAP"]))
                    il = int(np.count_nonzero(status & STATUS["ILLEGAL_ACTION"]))
                    if se or cg:
                        for slot, text in env.slot_errors().items():
                            key = text.splitlines()[0][:160] if text else "?"
                            errors_seen[key] = errors_seen.get(key, 0) + 1
                    se_n, cg_n, il_n = se_n + se, cg_n + cg, il_n + il
                    fs_n += int(np.count_nonzero(status & FLOOR_STALL)) if FLOOR_STALL else 0
                    over_n += int(np.count_nonzero(cand_n > cfg.max_rows))
                    n_steps += int(np.count_nonzero(valid))
                    infer_s += t1 - t0
                    env_s += t2 - t1
                    ep_this += fin
            else:                               # --overlap double: lanes A / B, env step and forward overlapped
                def check_forward(x_):
                    if runner.compiled is not None and "forward" not in compile_check:
                        compile_check["forward"] = chk = check_compiled_forward(runner, x_, amp=amp, tf32=tf32)
                        log(f"compiled rollout forward vs eager: logits rel {chk['logits_rel']:.2e}, values rel "
                            f"{chk['value_rel']:.2e} (tol {chk['tol']:g}): {'OK' if chk['ok'] else 'MISMATCH'}")
                        if not chk["ok"]:
                            raise CompiledMismatchError(f"the compiled rollout forward disagrees with eager ({chk}); "
                                                        f"rerun with --compile off")

                ov_st = ov.rollout(upd=upd, store=store, runner=runner, device=device, max_rows=cfg.max_rows,
                                   static=static, track=track, steps=cfg.rollout, cycle_cost=cyc_cost, r_obj=r_obj,
                                   cyc_r=cyc_r, adv_w=adv_w, ex_mask=ex_mask, ex_item=ex_item, hooks_on=hooks_on, episode_hooks=episode_hooks,
                                   episode_fields=EPISODE_HOOKS.fields, errors_seen=errors_seen,
                                   check_forward=check_forward if runner.compiled is not None else None)
                env_s, infer_s = ov_st["env_s"], ov_st["infer_s"]
                n_steps, se_n, cg_n, il_n = ov_st["n_steps"], ov_st["se_n"], ov_st["cg_n"], ov_st["il_n"]
                over_n, fs_n, ep_this = ov_st["over_n"], ov_st["fs_n"], ov_st["ep_this"]
                obs = env.obs
            # bootstrap value of the state after the rollout
            t0 = time.monotonic()
            aux_np, aux_st = (), {}
            if use_mlx:
                last_v, win_b, cmb_b = mlx_backend.infer_bootstrap(obs, max_rows=cfg.max_rows, aux=(aux_tg is not None))
                if aux_tg is not None:
                    *aux_np, aux_st = aux_tg.targets(win_b, cmb_b)
                    in_cmb = obs["aux"][:, spec.aux_fields.index("is_combat")] != 0
                    aux_st.update(aux_win_prob_mean=float(win_b.mean()),
                                  aux_combat_pred_mean=float(cmb_b[in_cmb].mean()) if in_cmb.any() else None)
            else:
                x_last = obs_to_device(obs, device, max_rows=cfg.max_rows, static=static, buffers=store.buffers)
                _, last_v = runner.forward(x_last)
                last_v = last_v.cpu().numpy()
                if aux_tg is not None:                  # the heads at the state after the window (bootstrap targets)
                    with torch.no_grad(), _autocast(amp):
                        _, _, hb = model(x_last, aux=True)
                    win_b, cmb_b = (torch.sigmoid(hb[k]).cpu().numpy() for k in ("win_logit", "combat_logit"))
                    *aux_np, aux_st = aux_tg.targets(win_b, cmb_b)
                    in_cmb = obs["aux"][:, spec.aux_fields.index("is_combat")] != 0
                    aux_st.update(aux_win_prob_mean=float(win_b.mean()),
                                  aux_combat_pred_mean=float(cmb_b[in_cmb].mean()) if in_cmb.any() else None)
            infer_s += time.monotonic() - t0
            adv = np.zeros_like(store.rewards)
            gae = np.zeros(cfg.envs, dtype=np.float32)
            for t in reversed(range(cfg.rollout)):
                nv = last_v if t == cfg.rollout - 1 else store.values[t + 1]
                nonterm = 1.0 - store.dones[t]
                delta = store.rewards[t] + cfg.gamma * nv * nonterm - store.values[t]
                gae = delta + cfg.gamma * cfg.lam * nonterm * gae
                adv[t] = gae
            ret = adv + store.values
            sess_u = (upd - upd0) + 1
            in_critic_warmup = (opt_critic is not None) and (sess_u <= critic_warm_n)
            if use_mlx and ei is not None and not in_critic_warmup:
                mlx_backend.sync_to_torch(model)
            ei_search_s = ei.phase(env, upd + 1) if (ei is not None and not in_critic_warmup) else 0.0
            if mon is not None:                 # monitor hook: parameter snapshot (group D)
                mon.before_update(upd + 1)

            if cfg.start_mode == "stream":
                env.prefetch()                      # the lookahead's templates, in a thread while the update runs

            # PPO update: minibatches gathered on the device; every epoch's minibatch indices go up in one copy, row
            # cuts come from host counts and the statistics come back once, so the minibatches queue without a sync
            t_up = time.monotonic()
            # Optional session cosine LR decay + warmup (cleanly disabled when both are 0!)
            if (not in_critic_warmup) and (cfg.cosine_lr_min > 0.0 or cfg.warmup_updates > 0):
                s_u = max(1, sess_u - critic_warm_n)
                eff_max_u = max(1, (cfg.max_updates - upd0 - critic_warm_n)) if (cfg.max_updates and cfg.max_updates > upd0 + critic_warm_n) else 0
                f_u = (s_u - 1) / eff_max_u if eff_max_u > 0 else 0.0
                f_t = (time.monotonic() - session_start) / max(1.0, cfg.max_hours * 3600.0) if cfg.max_hours > 0.0 else 0.0
                frac_lr = min(1.0, max(f_u, f_t))
                if cfg.cosine_lr_min > 0.0:
                    lr_now = cfg.cosine_lr_min + 0.5 * (cfg.lr - cfg.cosine_lr_min) * (1.0 + math.cos(math.pi * frac_lr))
                else:
                    lr_now = cfg.lr
                if cfg.warmup_updates > 0 and s_u <= cfg.warmup_updates:
                    lr_now *= 0.2 + 0.8 * (s_u / float(cfg.warmup_updates))
                if use_mlx:
                    mlx_backend.set_lr(lr_now)
                for pg_opt in opt.param_groups:
                    pg_opt["lr"] = lr_now
                if opt_aux is not None:
                    for pg_aux in opt_aux.param_groups:
                        pg_aux["lr"] = lr_now * float(pg_aux.get("lr_mult", 1.0))
            if ent_sched:
                ent_now = ent_coef_at(cfg, upd + 1)
                if use_mlx:
                    mlx_backend.set_ent_coef(ent_now)
                else:
                    updater.set_ent_coef(ent_now)
            if teacher is not None:             # wave 22: this update's kick coefficients (in place, no recompile)
                kick_now = kick_coef_at(cfg, upd + 1)
                updater.set_kick_coef(*kick_now)
            model.train()
            idx_all = np.flatnonzero(store.valid.reshape(-1))
            f_adv = adv.reshape(-1)
            if adv_w is not None:
                # Active-PG weighted advantage normalization (Fool v10.1):
                # Compute (a_mean, a_std) strictly over adv_w-weighted active PG samples so zero-weighted
                # greedy-combat / decoupled-macro transitions NEVER shift mean(n_adv[adv_w > 0]) negative
                # and flatten combat entropy! Guarantees E_active[n_adv] == 0.0 exactly.
                fw = adv_w.reshape(-1)[idx_all].astype(np.float64)
                w_sum = float(fw.sum())
                if w_sum > 1e-6:
                    fa = f_adv[idx_all].astype(np.float64)
                    a_mean = float((fa * fw).sum() / w_sum)
                    a_std = float(np.sqrt(max(0.0, ((fa - a_mean) ** 2 * fw).sum() / w_sum))) + 1e-8
                else:
                    a_mean, a_std = 0.0, 1.0
            else:
                a_mean, a_std = float(f_adv[idx_all].mean()), float(f_adv[idx_all].std()) + 1e-8
            to = lambda a_: torch.from_numpy(np.ascontiguousarray(a_)).to(device)  # noqa: E731
            d_act, d_logp = to(store.actions.reshape(-1)), to(store.logp.reshape(-1))
            n_adv = (f_adv - a_mean) / a_std
            if adv_w is not None:               # decoupled PPO: importance weight pi_old / b on the advantage
                n_adv = n_adv * adv_w.reshape(-1)
            d_adv = to(n_adv.astype(np.float32))
            d_ret, d_val = to(ret.reshape(-1)), to(store.values.reshape(-1))
            mbs = [np.sort(perm[k:k + cfg.minibatch]) for perm in (rng.permutation(idx_all) for _ in range(cfg.epochs))
                   for k in range(0, len(perm), cfg.minibatch)]
            d_mbs = torch.split(to(np.concatenate(mbs)), [len(m) for m in mbs]) if mbs else ()
            d_aux = tuple(to(a_.reshape(-1)) for a_ in aux_np)      # win_y, win_m, combat_y, combat_m (aux heads)
            d_exp = (to(ex_mask.reshape(-1)),) if ex_mask is not None else ()      # --explore-push: mixture draws

            def mb_args(mb_h, mb):
                xb = store.batch(mb, rows=None if static else store.rows(mb_h), static=static)
                return (xb, d_act[mb], d_logp[mb], d_adv[mb], d_ret[mb], d_val[mb], *(a_[mb] for a_ in d_exp),
                        *(a_[mb] for a_ in d_aux),
                        *(teacher_targets(teacher, xb, amp) if teacher is not None else ()))   # wave 22 (eager)

            n_pe = max(1, len(mbs) // cfg.epochs)       # minibatches per epoch (every epoch has the same count)
            mc_st = None
            sil_st = None
            if use_mlx:
                aux_flats = tuple(a_.reshape(-1).astype(np.float32) for a_ in aux_np)
                if in_critic_warmup:
                    stats = mlx_backend.run_ppo_minibatches(
                        store, mbs, store.actions.reshape(-1), store.logp.reshape(-1),
                        n_adv.astype(np.float32), ret.reshape(-1).astype(np.float32),
                        store.values.reshape(-1).astype(np.float32), aux_flats, critic_only=True,
                    )
                    if macro_mc is not None:
                        mc_st = mlx_backend.macro_mc_step(
                            macro_mc, store, None, rng,
                            lr_scale=0.35, macro_ent_coef=0.0, max_batch=1024, max_steps=2,
                            critic_only=True,
                        )
                    if sess_u == critic_warm_n:
                        mlx_backend.reset_critic_moments()
                    if ema_state is not None:
                        mlx_backend.sync_to_torch(model)
                        with torch.no_grad():
                            for k_e, v_m in model.state_dict().items():
                                ema_state[k_e].copy_(v_m.detach().cpu())
                else:
                    if ei is not None:
                        ei.before_learning(upd + 1)
                    ei_plan = ei.learning_plan(upd + 1, len(mbs)) if ei is not None else {}
                    ei_ns_ckl = float("nan")
                    stats = mlx_backend.run_ppo_minibatches(
                        store, mbs, store.actions.reshape(-1), store.logp.reshape(-1),
                        n_adv.astype(np.float32), ret.reshape(-1).astype(np.float32),
                        store.values.reshape(-1).astype(np.float32), aux_flats, critic_only=False,
                    )
                    if ei is not None and ei_plan and ei.coef > 0.0:
                        ei_ns_ckl = mlx_backend.ei_nullspace_step(
                            ei, ei_plan, store, non_boss_branch, rng, ei_ns_beta=ei_ns_beta,
                        )
                    if ei is not None:
                        ei.after_learning()
                        if np.isfinite(ei_ns_ckl):
                            ei.grad_metrics["ei_ns_ckl"] = ei_ns_ckl
                    if macro_mc is not None:
                        mc_st = mlx_backend.macro_mc_step(
                            macro_mc, store, comb_branch, rng,
                            lr_scale=float(cfg.macro_mc_lr_scale),
                            macro_ent_coef=float(getattr(cfg, "macro_mc_ent_coef", 0.0)),
                            max_batch=1024, max_steps=2,
                            combat_kl_beta=comb_kl_beta,
                            discovery_is_floor=float(getattr(cfg, "macro_discovery_is_floor", 0.0)),
                            macro_logit_l2=float(getattr(cfg, "macro_logit_l2", 0.0)),
                            critic_only=False,
                        )
                    if winner_sil is not None:
                        mlx_backend.sync_to_torch(model)
                        sil_st = winner_sil.step_update(
                            model, opt_aux if opt_aux is not None else opt, device,
                            amp=False, max_grad_norm=cfg.max_grad_norm,
                            lr_scale=float(cfg.winner_sil_lr_scale),
                            beta_kl=float(cfg.winner_sil_beta_kl), max_steps=2,
                        )
                        from .mlx_backend.weights_bridge import load_torch_state_dict_into_mlx
                        load_torch_state_dict_into_mlx(mlx_backend.model, model.state_dict())
                    if ema_state is not None:
                        mlx_backend.sync_to_torch(model)
                        ema_n += 1
                        d_ema = min(float(cfg.ema_decay), (ema_n + 1.0) / (ema_n + 10.0))
                        with torch.no_grad():
                            for k_e, v_m in model.state_dict().items():
                                v_cpu = v_m.detach().cpu()
                                if (k_e in ema_param_keys) and v_cpu.is_floating_point():
                                    ema_state[k_e].lerp_(v_cpu, 1.0 - d_ema)
                                else:
                                    ema_state[k_e].copy_(v_cpu)
                mlx_backend.refresh_eff_cache()
                mlx_backend.clear_cache()
            elif in_critic_warmup:
                stats = []
                try:
                    for p_nc in non_critic_params:
                        p_nc.requires_grad_(False)
                    for mb_h, mb in zip(mbs, d_mbs):
                        stats.append(updater.critic_only_step(
                            *mb_args(mb_h, mb), opt_critic=opt_critic, critic_params=critic_params
                        ))
                    if macro_mc is not None:
                        mc_st = macro_mc.step_update(
                            model, opt_critic, device,
                            amp=amp, clip=cfg.clip, dual_clip=cfg.dual_clip,
                            vf_coef=cfg.vf_coef, aux_coef=cfg.aux_coef,
                            ent_coef=ent_now if ent_sched else cfg.ent_coef,
                            max_grad_norm=cfg.max_grad_norm,
                            lr_scale=0.35,
                            macro_ent_coef=0.0,
                            max_batch=(1024 if device.type == "mps" else 2048),
                            max_steps=2,
                            critic_only=True,
                        )
                finally:
                    for p_nc in non_critic_params:
                        p_nc.requires_grad_(True)
                stats = torch.stack(stats).cpu().numpy() if stats else None
                if sess_u == critic_warm_n:
                    # Reset any stale Adam moments for the recalibrated critic heads in main/aux optimizers
                    for p_c in critic_params:
                        opt.state.pop(p_c, None)
                        if opt_aux is not None:
                            opt_aux.state.pop(p_c, None)
                if ema_state is not None:
                    with torch.no_grad():
                        for k_e, v_m in model.state_dict().items():
                            ema_state[k_e].copy_(v_m.detach().cpu())
            else:
                if updater.compiled is not None and "update" not in compile_check and mbs \
                        and len(mbs[0]) == cfg.minibatch:
                    compile_check["update"] = chk = check_compiled(updater, mb_args(mbs[0], d_mbs[0]), amp=amp, tf32=tf32)
                    log(f"compiled minibatch update vs eager: loss {chk['loss_compiled']:.6g} vs {chk['loss_eager']:.6g} "
                        f"(rel {chk['loss_rel']:.2e} of scale {chk['scale']:.3g} = max(|loss| {chk['scale_loss']:.3g}, "
                        f"terms {chk['scale_terms']:.3g}, per-sample {chk['scale_per_sample']:.3g} with mean |adv| "
                        f"{chk['adv_abs_mean']:.3g}), tol {chk['tol_loss']:g}), worst parameter gradient norm "
                        f"{chk['worst_param']} rel {chk['worst_param_grad_rel']:.2e} (tol {chk['tol_grad']:g}): "
                        f"{'OK' if chk['ok'] else 'MISMATCH'}")
                    if not chk["ok"]:
                        raise CompiledMismatchError(f"the compiled PPO update disagrees with eager ({chk}); rerun with "
                                                    f"--compile off")
                f_item = (push_groups(ex_item.reshape(-1), store.logp.reshape(-1))     # --explore-push-step (host)
                          if ex_item is not None else None)
                if ei is not None:
                    ei.before_learning(upd + 1)
                ei_plan = ei.learning_plan(upd + 1, len(mbs)) if ei is not None else {}
                ei_ns_mode = (ei is not None and ei_ns_beta > 0.0 and opt_aux is not None)
                ei_ns_ckl = float("nan")
                stats = []
                for k_mb, (mb_h, mb) in enumerate(zip(mbs, d_mbs)):
                    if f_item is not None and k_mb % n_pe == 0:
                        updater.reset_push_budget()         # wave 14b: the push budget is per epoch of the update
                    ei_kw = {}
                    if (not ei_ns_mode) and k_mb in ei_plan:
                        ei_kw = dict(ei_batch=ei.learn_batch(ei_plan[k_mb]), ei_coef=ei.coef, ei_cap=cfg.ei_grad_cap,
                                     ei_grad_probe=(upd % 25 == 0 and k_mb == min(ei_plan)))
                    stats.append(updater(*mb_args(mb_h, mb), compiled=len(mb_h) == cfg.minibatch,
                                         **({"explored_item": f_item[mb_h]} if f_item is not None else {}), **ei_kw))
                    if ei_kw:
                        ei.learned(ei_plan[k_mb], updater.ei_loss, updater.ei_seconds, updater.ei_grad_metrics)
                        ei.grad_metrics.update(updater.ei_grad_metrics)
                stats = torch.stack(stats).cpu().numpy() if stats else None
                if opt_aux is not None:
                    cur_lr = opt.param_groups[0]["lr"]
                    for pg_aux in opt_aux.param_groups:
                        pg_aux["lr"] = cur_lr
                if ei_ns_mode and ei_plan and ei.coef > 0.0:
                    # Null-Space Boss FightSearch EI distillation (Fool v12.0):
                    # Distills accepted Boss FightSearch overrides on isolated opt_aux while anchoring ALL
                    # non-boss combat + macro states at D_KL === 0.0000 (+ proximal Fisher KL repair)!
                    from .ei import imitation_loss as _ei_imitation_loss
                    nb_all = np.flatnonzero(non_boss_branch.reshape(-1)) if non_boss_branch is not None else np.array([], dtype=np.int64)
                    e_anchor = None
                    if len(nb_all) >= 64:
                        nb_take = min(512, len(nb_all))
                        nb_idx_h = np.sort(rng.choice(nb_all, size=nb_take, replace=False))
                        nb_idx_d = torch.from_numpy(nb_idx_h).to(device)
                        nb_xb = store.batch(nb_idx_d, rows=None if static else store.rows(nb_idx_h), static=static)
                        with torch.no_grad(), _autocast(amp):
                            nb_ref_lg, _ = model(nb_xb)
                        nb_ref_lp = F.log_softmax(nb_ref_lg.float(), dim=-1)
                        nb_ref_p = nb_ref_lp.exp()
                        e_anchor = (nb_xb, nb_ref_p, nb_ref_lp)

                    def _ei_anchor_kl() -> torch.Tensor:
                        a_xb, a_rp, a_rlp = e_anchor
                        with _autocast(amp):
                            a_lg, _ = model(a_xb)
                        a_lp = F.log_softmax(a_lg.float(), dim=-1)
                        a_w = min(a_lp.shape[-1], a_rp.shape[-1])
                        rp, rlp, lp = a_rp[:, :a_w], a_rlp[:, :a_w], a_lp[:, :a_w]
                        return torch.where(rp > 1e-12, rp * (rlp - lp), torch.zeros_like(lp)).sum(dim=-1).mean()

                    ei_lr_s = min(0.35, max(0.10, float(ei.coef) * 1.2))
                    orig_aux_lrs = [pg_a["lr"] for pg_a in opt_aux.param_groups]
                    n_ei_steps = 0
                    try:
                        for pg_a, blr in zip(opt_aux.param_groups, orig_aux_lrs):
                            pg_a["lr"] = blr * ei_lr_s
                        for _k_ei in sorted(ei_plan)[:3]:
                            ids_ei = ei_plan[_k_ei]
                            t_ei_s = time.monotonic()
                            eb = ei.learn_batch(ids_ei)
                            opt_aux.zero_grad(set_to_none=True)
                            with _autocast(amp):
                                l_im = _ei_imitation_loss(model, eb)
                            l_tot = l_im + (ei_ns_beta * _ei_anchor_kl() if e_anchor is not None else 0.0)
                            if torch.isfinite(l_tot):
                                l_tot.backward()
                                torch.nn.utils.clip_grad_norm_(model.parameters(), cfg.max_grad_norm)
                                opt_aux.step()
                                n_ei_steps += 1
                            ei.learned(ids_ei, float(l_im.detach()), time.monotonic() - t_ei_s, {})
                        if e_anchor is not None and n_ei_steps > 0:
                            with torch.no_grad():
                                ckl_ei = float(_ei_anchor_kl().item())
                            if np.isfinite(ckl_ei) and ckl_ei > 0.0005:
                                opt_aux.zero_grad(set_to_none=True)
                                l_fix = ei_ns_beta * _ei_anchor_kl()
                                if torch.isfinite(l_fix):
                                    l_fix.backward()
                                    torch.nn.utils.clip_grad_norm_(model.parameters(), cfg.max_grad_norm)
                                    opt_aux.step()
                                    with torch.no_grad():
                                        ckl_ei = float(_ei_anchor_kl().item())
                            ei_ns_ckl = ckl_ei
                    finally:
                        for pg_a, blr in zip(opt_aux.param_groups, orig_aux_lrs):
                            pg_a["lr"] = blr
                if ei is not None:
                    ei.after_learning()
                    if np.isfinite(ei_ns_ckl):
                        ei.grad_metrics["ei_ns_ckl"] = ei_ns_ckl
                if macro_mc is not None:
                    c_anchor = None
                    if comb_branch is not None and len(macro_mc.ready) >= 512:
                        c_all = np.flatnonzero(comb_branch.reshape(-1))
                        if len(c_all) >= 64:
                            c_take = min(1024, len(c_all))
                            c_idx_h = np.sort(rng.choice(c_all, size=c_take, replace=False))
                            c_idx_d = torch.from_numpy(c_idx_h).to(device)
                            c_xb = store.batch(c_idx_d, rows=None if static else store.rows(c_idx_h), static=static)
                            with torch.no_grad(), _autocast(amp, device.type):
                                c_ref_lg, _ = model(c_xb)
                                c_ref_lp = F.log_softmax(c_ref_lg.float(), dim=-1)
                                c_ref_p = c_ref_lp.exp()
                            c_anchor = (c_xb, c_ref_p, c_ref_lp)
                    mc_st = macro_mc.step_update(
                        model, opt_aux if opt_aux is not None else opt, device,
                        amp=amp, clip=cfg.clip, dual_clip=cfg.dual_clip,
                        vf_coef=cfg.vf_coef, aux_coef=cfg.aux_coef,
                        ent_coef=ent_now if ent_sched else cfg.ent_coef,
                        max_grad_norm=cfg.max_grad_norm,
                        lr_scale=float(cfg.macro_mc_lr_scale),
                        macro_ent_coef=float(getattr(cfg, "macro_mc_ent_coef", 0.0)),
                        max_batch=(1024 if device.type == "mps" else 2048),
                        max_steps=2,
                        combat_anchor=c_anchor,
                        combat_kl_beta=comb_kl_beta,
                        discovery_is_floor=float(getattr(cfg, "macro_discovery_is_floor", 0.0)),
                        macro_logit_l2=float(getattr(cfg, "macro_logit_l2", 0.0)),
                    )
                if winner_sil is not None:
                    sil_st = winner_sil.step_update(
                        model, opt_aux if opt_aux is not None else opt, device,
                        amp=amp,
                        max_grad_norm=cfg.max_grad_norm,
                        lr_scale=float(cfg.winner_sil_lr_scale),
                        beta_kl=float(cfg.winner_sil_beta_kl),
                        max_steps=2,
                    )
                if ema_state is not None:
                    ema_n += 1
                    d_ema = min(float(cfg.ema_decay), (ema_n + 1.0) / (ema_n + 10.0))
                    with torch.no_grad():
                        for k_e, v_m in model.state_dict().items():
                            v_cpu = v_m.detach().cpu()
                            if (k_e in ema_param_keys) and v_cpu.is_floating_point():
                                ema_state[k_e].lerp_(v_cpu, 1.0 - d_ema)
                            else:
                                ema_state[k_e].copy_(v_cpu)
            if device.type == "mps":
                torch.mps.empty_cache()
            update_s = time.monotonic() - t_up
            ei_metrics = ei.metrics(upd + 1, time.monotonic() - t_iter - ei_search_s, len(mbs)) if (ei is not None and not in_critic_warmup) else {}
            if stats is not None and not np.isfinite(stats[:, STAT_NAMES.index("loss")]).all():
                if mon is not None:             # monitor hook: report before the (unchanged) stop
                    mon.on_nonfinite_loss(upd + 1, dict(zip(stat_names(cfg), (float(x) for x in
                                                                             np.nanmean(stats, 0)))))
                raise FloatingPointError(f"non-finite loss at update {upd + 1}")
            sm = dict(zip(stat_names(cfg), (float(x) for x in np.mean(stats, 0)))) if stats is not None else {}
            if stats is not None and cfg.explore_push_step > 0:    # the update's pushed samples: a sum, weighted means
                names_ = stat_names(cfg)
                n_ = stats[:, names_.index("push_step_n")].astype(np.float64)
                sm["push_step_n"] = float(n_.sum())
                for k_ in ("push_step_dlogp", "push_step_hnorm"):
                    sm[k_] = (float((stats[:, names_.index(k_)] * n_).sum() / n_.sum()) if n_.sum() > 0 else None)
                ends = np.arange(min(n_pe, len(stats)) - 1, len(stats), n_pe)  # the last minibatch of each epoch
                for k_ in ("push_budget_used", "push_budget_hit"):          # the window's end state, mean of epochs
                    sm[k_] = float(stats[ends, names_.index(k_)].mean())
            ret_v, val_v = ret.reshape(-1)[idx_all], store.values.reshape(-1)[idx_all]
            var_r = float(np.var(ret_v)) if len(ret_v) else 0.0
            ev = (1.0 - float(np.var(ret_v - val_v)) / var_r) if var_r > 1e-12 else None
            upd += 1
            c["updates"] = upd
            c["env_steps"] += n_steps
            session_steps += n_steps
            c["episodes"] += len(ep_this)
            c["wins"] += sum(1 for e in ep_this if e["win"])
            c["sim_error"] += se_n
            c["content_gap"] += cg_n
            c["illegal"] += il_n
            c["overflow_cand"] += over_n
            c["floor_stall"] += fs_n
            track.wait_prefetch()               # stream: the update's background prefetch is done (or joined here)
            tu = track.pop_update()
            c["starts"] += tu["starts"]
            es = _episode_stats(ep_this)
            ss = split_stats(ep_this, starts, harvester)  # fresh_* / save_* / harvest_* ({} without saves / anchors)
            hs = harvester.pop_stats() if harvester is not None else {}
            bs = pop_boss_counts([rewards] if ov is None else [L.rewards for L in ov.lanes])   # act-2+ boss kills
            bs.update(boss_hp_stats(ep_this, cfg.boss_hp_min_act))     # boss-fight deaths: boss HP removed (wave 20)
            bs.update(drop_potion_stats(model, store))          # DiscardPotion rows taken / masked (wave 20)
            lb_st = {}
            if breaker is not None:
                lb_n, no_n, cy_n = breaker.pop_counts()
                lb_st = {"loop_breaks": lb_n, "no_op_actions": no_n, "cycle_revisits": cy_n}
            ex_st = explorer.pop_stats() if explorer is not None else {}
            cy_counts, cy_events = cycles.pop()     # --- sts2train.cycles: this update's cycles
            cy_st = cycle_update_stats(cy_counts, ep_this, cyc_cost)
            c["cycles"] += cy_counts["cycles"]
            for cy_ev in cy_events:
                cycle_log.write({"update": upd, **cy_ev})
            recent.append({"episodes": len(ep_this), "wins": es["wins"],
                           "progress_sum": sum(e["progress"] or 0.0 for e in ep_this),
                           "floor_sum": sum(e["floor"] for e in ep_this), **recent_sums(ep_this, starts, harvester)})

            # checkpoint / eval
            t_ck = time.monotonic()
            now = t_ck
            if (cfg.ckpt_every and upd % cfg.ckpt_every == 0) or \
                    (cfg.ckpt_every_min and now - last_ckpt_t >= cfg.ckpt_every_min * 60):
                save(upd)
                last_ckpt_t = time.monotonic()
            if cfg.pin_every and upd % cfg.pin_every == 0:     # --pin-every: kept regardless of --keep-ckpts
                if last_ckpt_upd != upd:
                    save(upd)
                    last_ckpt_t = time.monotonic()
                ckpts.pin(last_ckpt_path, upd)
            ckpt_s = time.monotonic() - t_ck
            t_ev = time.monotonic()
            if cfg.eval_every and upd % cfg.eval_every == 0:
                run_eval(upd)
            t_ev_at = time.monotonic()
            if upd in eval_at or (cfg.eval_at_every and upd % cfg.eval_at_every == 0):
                run_eval_at(upd)
            eval_at_s = time.monotonic() - t_ev_at
            eval_s = time.monotonic() - t_ev
            t_end = time.monotonic()
            iter_s = t_end - t_iter
            c["wall_s"] += iter_s
            last_update_s = iter_s
            for k, v in (("env_s", env_s), ("infer_s", infer_s), ("update_s", update_s), ("eval_s", eval_s),
                         ("ckpt_s", ckpt_s)):
                totals_t[k] += v
            sps = n_steps / max(t_ck - t_iter, 1e-9)
            row = {"update": upd, "time": _now_iso(), "wall_s": round(c["wall_s"], 2),
                   "session_s": round(t_end - session_start, 2), "env_steps": c["env_steps"],
                   "env_steps_update": n_steps, "env_steps_per_s": round(sps, 1),
                   "env_steps_per_s_session": round(session_steps / max(t_end - train_start, 1e-9), 1),
                   "episodes_total": c["episodes"], **es, **ss, **hs, **bs,
                   "reward_mean": float((store.rewards if r_obj is None else r_obj).reshape(-1)[idx_all].mean())
                   if len(idx_all) else None,
                   **sm, **ei_metrics, **({} if "dual_clipped" in sm else {"dual_clipped": 0.0}), "explained_variance": ev,
                   **({"kick_coef": kick_now[0], "kick_value_coef": kick_now[1]} if teacher is not None else {}),
                   "t_env_s": round(env_s, 3), "t_infer_s": round(infer_s, 3), "t_update_s": round(update_s, 3),
                   "t_ckpt_s": round(ckpt_s, 3),
                   **({"ei_checkpoint_s": round(ckpt_s, 3)} if ei is not None else {}), "t_eval_s": round(eval_s, 3),
                   **({"t_eval_at_s": round(eval_at_s, 3)} if eval_at or cfg.eval_at_every else {}),
                   "t_other_s": round(iter_s - env_s - infer_s - update_s - ckpt_s - eval_s - ei_search_s, 3),
                   "t_total_s": round(iter_s, 3),
                   **({"t_overlap_wait_s": round(ov_st["wait_s"], 3), "t_rollout_s": round(ov_st["rollout_s"], 3)}
                      if ov_st is not None else {}),
                   "sim_error": se_n, "content_gap": cg_n, "illegal": il_n,
                   "cand_over_max_rows": over_n, "floor_stall": fs_n, "lr": opt.param_groups[0]["lr"],
                   "ent_coef": ent_now if ent_sched else cfg.ent_coef, "vf_coef": cfg.vf_coef, "clip": cfg.clip, "session": c["sessions"],
                   "session_update": upd - upd0, "starts_update": tu["starts"], "starts_total": c["starts"],
                   **track.metrics(), "dropped_total": c["dropped"],
                   **({"stream_start_failed": tu["start_failed"], "t_stream_s": round(tu["t_restart"], 3),
                       "t_prefetch_s": round(tu["t_prefetch"], 3), "t_prefetch_wait_s": round(tu["t_prefetch_wait"], 3)}
                      if cfg.start_mode == "stream" else {}),
                   **({"anchor_starts_update": tu["anchor_starts"], "anchor_start_failed": tu["anchor_start_failed"]}
                      if "anchor_starts" in tu else {}),
                   **({"save_starts_update": tu["save_starts"], "save_start_failed": tu["save_start_failed"]}
                      if "save_starts" in tu else {}),
                   **aux_st, **shaping_stats(store.rewards if cyc_r is None else store.rewards + cyc_r, r_obj, idx_all,
                                             ep_this, shaper), **lb_st, **cy_st, **ex_st,
                   "reward_sum_trained": float(store.rewards.reshape(-1)[idx_all].sum(dtype=np.float64)),
                   **gpu_memory(device_label if use_mlx else device)}
            if mon is not None:                 # monitor hook: the diagnostics fields (read-only)
                row.update(mon.after_update(upd, adv=adv, ret=ret, idx_all=idx_all, row=row))
            metrics.write(row)
            if mon is not None:                 # monitor hook: W&B row, alerts (may raise with --alert-stop-on-nan)
                mon.on_metrics(row)
            episodes_log.write_update(upd, c["sessions"], ep_this)
            failed_starts = track.pop_failed()
            if failed_starts:
                episodes_log.write_special(upd, c["sessions"], failed_starts, "start_failed")
                log(f"update {upd}: {len(failed_starts)} stream starts failed (seeds consumed): {failed_starts[:3]}")
            last_sps = round(sps, 1)
            write_status(upd, state)
            if upd == upd0 + 1 or upd % max(cfg.log_every, 1) == 0:
                fmt = lambda v, f: "nan" if v is None else format(v, f)  # noqa: E731
                log(f"update {upd} t={(t_end - train_start) / 60:.1f} min steps={c['env_steps']:,} sps={sps:,.0f} "
                    f"env={env_s:.2f}s infer={infer_s:.2f}s upd={update_s:.2f}s eps={len(ep_this)} "
                    f"prog={fmt(es['progress_mean'], '.4f')} floor={fmt(es['floor_mean'], '.2f')} wins={es['wins']} "
                    f"ent={fmt(sm.get('entropy'), '.3f')} kl={fmt(sm.get('approx_kl'), '.4f')} "
                    f"vl={fmt(sm.get('value_loss'), '.3f')} ev={fmt(ev, '.3f')}"
                    + (f" [critic-warmup {sess_u}/{critic_warm_n}]" if in_critic_warmup else "")
                    + (f" | EI labels={ei_metrics['ei_accepted']}/{ei_metrics['ei_searched']} "
                       f"accept={ei_metrics['ei_acceptance']:.3f} agree={ei_metrics['ei_search_network_agreement']} "
                       f"audit={ei_metrics['ei_audit_agreement']} share={ei_metrics['ei_search_share']:.3f} "
                       f"kl={ei_metrics['ei_imitation_kl']}"
                       + (f" ns_ckl={ei_metrics['ei_ns_ckl']:.4f}" if ei_metrics.get('ei_ns_ckl') is not None else "")
                       if ei_metrics else "")
                    + (f" ent_coef={ent_now:.5f}" if ent_sched else "")
                    + (f" dual_clipped={fmt(sm.get('dual_clipped'), '.4f')}" if cfg.dual_clip > 0 else "")
                    + (f" | kick coef={kick_now[0]:.4g},{kick_now[1]:.4g} kl={fmt(sm.get('kick_kl'), '.4f')} "
                       f"v={fmt(sm.get('kick_v'), '.4f')} agree={fmt(sm.get('kick_agree'), '.3f')}"
                       if teacher is not None else "")
                    + (f" push_share={fmt(sm.get('push_share'), '.5f')} push_clamped="
                       f"{fmt(sm.get('push_clamped'), '.4f')} push_dlogp={fmt(sm.get('push_dlogp'), '.4f')} "
                       f"push_loss={fmt(sm.get('push_loss'), '.5f')}" if cfg.explore_push > 0 else "")
                    + (f" push_step_n={fmt(sm.get('push_step_n'), '.0f')} push_step_dlogp="
                       f"{fmt(sm.get('push_step_dlogp'), '.4f')} push_step_hnorm={fmt(sm.get('push_step_hnorm'), '.1f')}"
                       f" push_budget_used={fmt(sm.get('push_budget_used'), '.3f')} push_budget_hit="
                       f"{fmt(sm.get('push_budget_hit'), '.2f')}"
                       if cfg.explore_push_step > 0 else "")
                    + (f" | fresh eps={ss['fresh_episodes']} prog={fmt(ss['fresh_progress_mean'], '.4f')} | save "
                       f"eps={ss['save_episodes']} gain={fmt(ss['save_progress_gain_mean'], '.4f')} "
                       f"prog={fmt(ss['save_progress_mean'], '.4f')} wins={ss['save_wins']}" if ss else "")
                    + (f" | shaped ret={fmt(row.get('shaped_return_mean'), '.4f')} shaping/step="
                       f"{fmt(row.get('shaping_mean'), '.5f')}" if shaper is not None else "")
                    + (f" | aux win_bce={fmt(sm.get('aux_win_loss'), '.4f')} combat_se="
                       f"{fmt(sm.get('aux_combat_loss'), '.4f')} p_win={fmt(aux_st.get('aux_win_prob_mean'), '.4f')}"
                       if aux_tg is not None else "")
                    + (f" | loop breaks={lb_st['loop_breaks']} no-ops={lb_st['no_op_actions']} "
                       f"cycles={lb_st['cycle_revisits']}" if lb_st else "")
                    + (f" | explore draws={ex_st['explore_steps']} at={ex_st['explore_decisions']} "
                       f"p_mass={fmt(ex_st['explore_policy_mass'], '.4f')}" if ex_st else "")
                    + f" | ui cycles={cy_st['cycles_total']} eps={cy_st['episodes_with_cycle']}"
                    + (f" cost={cy_st['cycle_cost_total']:.3f}" if cyc_cost else "")
                    + (f" | harvest +{hs['harvest_captured']} -{hs['harvest_released']} live "
                       + ",".join(f"{k}:{hs[f'harvest_live_{k}']}" for k in harvester.kinds)
                       + f" eps={ss['harvest_episodes']} gain={fmt(ss['harvest_progress_gain_mean'], '.4f')} share "
                       f"step={fmt(hs['harvest_step_share'], '.3f')} ep={fmt(ss['harvest_start_share'], '.3f')}"
                       if harvester is not None else "")
                    + (f" | mc n={int(mc_st['n'])} eps={int(mc_st['eps'])} w={int(mc_st['wins'])} "
                       + (f"grp={int(mc_st['groups'])} mix={int(mc_st['mixed'])} spr={mc_st['spread']:.2f} "
                          if mc_st.get('groups', 0) > 0 else "")
                       + f"ment={mc_st.get('ment', 0.0):.2f} "
                       + (f"skip={mc_st['c0_skip']*100:.0f}% " if np.isfinite(mc_st.get('c0_skip', float('nan'))) else "")
                       + (f"smth={mc_st['c0_smith']*100:.0f}% " if np.isfinite(mc_st.get('c0_smith', float('nan'))) else "")
                       + (f"dead={int(mc_st['dead_cards'])} " if 'dead_cards' in mc_st else "")
                       + (f"lgs={mc_st['logit_spread']:.1f} " if 'logit_spread' in mc_st else "")
                       + (f"disc={int(mc_st['disc_pos'])} " if 'disc_pos' in mc_st else "")
                       + f"kl={mc_st['kl']:.4f}"
                       + (f" ckl={mc_st['combat_kl']:.4f}" if np.isfinite(mc_st.get('combat_kl', float('nan'))) else "")
                       + f" vl={mc_st['vl']:.3f} wb={mc_st['wb']:.3f} g={mc_st['g_mean']:.2f}"
                       if mc_st is not None else "")
                    + (f" | sil n={int(sil_st['n'])} buf={int(sil_st['buf_m'])}m/{int(sil_st['buf_b'])}b "
                       f"+{int(sil_st['m_eps'])}w/+{int(sil_st['b_fights'])}bk kl={sil_st['kl']:.4f} "
                       f"a={sil_st['alpha']:.2f} pm={fmt(sil_st.get('p_macro'), '.2f')} pb={fmt(sil_st.get('p_boss'), '.2f')}"
                       if sil_st is not None else "")
                    + (f" gpu_peak={row.get('gpu_mem_peak_mb')}MB" if (device.type == "cuda" or use_mlx) else ""))

        # session end: checkpoint, final eval (budget stops only), status, summary
        log(f"stopping: {reason} at update {upd:,} ({c['env_steps']:,} env steps)")
        if upd > upd0 and last_ckpt_upd != upd:
            save(upd)
        elif mlx_backend is not None:
            mlx_backend.sync_to_torch(model)
        if cfg.eval_every and upd > upd0 and not stop["signal"] and (last_eval or {}).get("update") != upd:
            t = time.monotonic()
            run_eval(upd)
            totals_t["eval_s"] += time.monotonic() - t
        state = "stopped" if stop["signal"] else "finished"
        track.wait_prefetch()
        write_status(upd, state, reason)
        metrics.close()
        evals.close()
        episodes_log.close()
        inflight_end = track.inflight()
        cycle_log.close()
        train_s = time.monotonic() - train_start
        summary = {
            "config": config_dict(cfg), "objective": cfg.objective, "encoder_version": spec.encoder_version,
            "checkpoint_encoder_version": compat["checkpoint_encoder_version"] if compat else None,
            "floor_step_cap": floor_cap, "params": n_params, "arch": arch, "weights_hash": weights_hash(model),
            "device": device_label, "amp": amp,
            "stop_reason": reason, "session": c["sessions"], "update_start": upd0, "updates": upd,
            "session_updates": upd - upd0, "pool_warm_s": round(warm_s, 2), "pool_warmed": warmed,
            "baseline": baseline, "env_steps": c["env_steps"], "session_env_steps": session_steps,
            "session_train_s": round(train_s, 1), "session_s": round(time.monotonic() - session_start, 1),
            "env_steps_per_s_session": round(session_steps / max(train_s, 1e-9), 1),
            "time_split_s": {k: round(v, 1) for k, v in totals_t.items()},
            "env_only_steps_per_s": round(session_steps / max(totals_t["env_s"], 1e-9), 1),
            "episodes": c["episodes"], "wins": c["wins"], "sim_error": c["sim_error"],
            "content_gap": c["content_gap"], "illegal": c["illegal"], "cand_over_max_rows": c["overflow_cand"],
            "floor_stall": c["floor_stall"], "errors": errors_seen, "best_eval": best_eval, "last_eval": last_eval,
            "start_pool": starts.summary(brief=True) if starts else None, "compile": cfg.compile,
            "static_rows": static, "compile_check": compile_check or None,
            "last_checkpoint": str(last_ckpt_path) if last_ckpt_path else None,
            "start_mode": cfg.start_mode, "seeds": seeds_record(cfg), "starts": c["starts"],
            "dropped_total": c["dropped"], "inflight_at_end": len(inflight_end["slot"]),
            "seed_stream": {**track.record(), **track.metrics(),
                            **({"timing_s": {k: round(v, 3) if isinstance(v, float) else v
                                             for k, v in env.totals.items()}} if cfg.start_mode == "stream" else {})},
            "isolation": {k: v for k, v in (dict(isolation, collisions_skipped=env.stream.state.skipped)
                                            if cfg.start_mode == "stream" else isolation).items()
                          if k not in ("checked_sets", "exposed")},
            "episodes_log_rows": episodes_log.rows,
            "cycles": {**cycles.totals_dict(), "cost": cyc_cost, "run_total": c["cycles"]},
        }
        if teacher_rec is not None:
            summary["teacher"] = teacher_rec
        if harvester is not None:
            summary["harvest"] = harvester.totals()
        if explorer is not None:
            summary["explore"] = explorer.totals()
        if ov is not None:
            summary["overlap"] = {"mode": cfg.overlap, "lanes": [hi - lo for lo, hi in ov.pair.bounds],
                                  **{k + "_s": round(v, 2) for k, v in ov.totals.items()}}
        if breaker is not None:
            t_lb = breaker.totals()
            summary["rollout_loop_breaker"] = {k: t_lb[k] for k in ("k", "window", "loop_breaks", "no_op_actions",
                                                                    "cycle_revisits")}
        if mon is not None:                     # monitor hook
            summary["monitor"] = {"t_diag_s": round(mon.t_diag, 2),
                                   "alerts": mon.alerts.fired if mon.alerts is not None else None}
            mon.close(summary)
        atomic_write_json(run / "summary.json", summary)
        return summary
    except BaseException as e:
        with contextlib.suppress(Exception):
            if (run / "status.json").exists():
                import json

                st = json.loads((run / "status.json").read_text())
                st.update(state="aborted" if isinstance(e, KeyboardInterrupt) else "error",
                          stop_reason=f"{type(e).__name__}: {e}"[:500], updated_at=_now_iso())
                atomic_write_json(run / "status.json", st)
        raise
    finally:
        for sg, h in old_handlers.items():
            with contextlib.suppress(Exception):
                signal.signal(sg, h)
        if ov is not None:
            with contextlib.suppress(Exception):
                ov.close()
        if mon is not None:                     # monitor hook
            with contextlib.suppress(Exception):
                mon.close()
        env.close()


def seeds_record(cfg: TrainConfig) -> dict:
    """The resolved seeds of a config (config.json ``seeds``, ``sessions[]``, summary.json)."""
    return {"seed": int(cfg.seed), **{k: seed_of(cfg, k) for k in SEED_FIELDS}, "rng_scheme": cfg.rng_scheme,
            "seed_stream_prefix": stream_prefix(cfg) if cfg.start_mode == "stream" else None,
            "pool_family": f"TRAIN{seed_of(cfg, 'env_seed')}" if cfg.start_mode == "pool" else None}


def config_diff(resume: dict | None, cfg: TrainConfig) -> dict | None:
    """{key: [checkpoint value, this session's value]} for the config keys a resume changed (None for a fresh run)."""
    if resume is None:
        return None
    old = resume.get("config") or {}
    new = config_dict(cfg)
    return {k: [old.get(k), v] for k, v in new.items() if old.get(k) != v}


def optimizer_step(opt: torch.optim.Optimizer) -> int:
    """Adam's step count (the largest over the parameters; 0 for a fresh optimizer)."""
    steps = [st.get("step", 0) for st in opt.state.values()]
    return int(max((float(x) for x in steps), default=0))


def evals_history(resume_path, run: Path, upd0: int, seedset: str, best: dict | None,
                  last: dict | None, metric: str = "progress") -> tuple[dict | None, dict | None, dict]:
    """best_eval / last_eval of a resume, recomputed from the evals.jsonl of the checkpoint's own run directory (the
    rows up to the checkpoint's update): a checkpoint is written before the same update's eval, so its own
    best_eval / last_eval miss that eval (Q9). The best is the clean row (``is_new_best``) with the highest score on
    this session's eval seed set (another set's numbers are not comparable: none then); without that file the
    checkpoint's values stay. Fixed-endpoint rows (``eval_at``, ``--eval-at``) are neither best nor last: they never
    select best.pt. -> (best, last, {"source", "rows", "best_update", "checkpoint_best_update"})."""
    p = Path(resume_path) if resume_path else None
    src = None
    if p is not None:
        src = p.parent.parent if p.parent.name == "checkpoints" else p.parent
    rec = {"source": "checkpoint", "rows": 0, "best_update": (best or {}).get("update"),
           "checkpoint_best_update": (best or {}).get("update"), "evals": None}
    f = None if src is None else src / "evals.jsonl"
    if f is None or not f.exists():
        return best, last, rec
    rows = [r for r in read_jsonl(f) if int(r.get("update", 0) or 0) <= upd0]
    periodic = [r for r in rows if not r.get("eval_at")]
    new_best = None
    for r in periodic:
        if r.get("seedset") == seedset and is_new_best(r, new_best, metric=metric):
            new_best = r
    new_last = periodic[-1] if periodic else last
    rec.update(source="same run directory" if src.resolve() == run.resolve() else "source run directory",
               rows=len(rows), best_update=(new_best or {}).get("update"), evals=str(f))
    return new_best, new_last, rec


def pop_boss_counts(trackers) -> dict:
    """The update's act-2+ boss kill counts (``EpisodeRewards.pop_boss_counts``) summed over the reward trackers (one,
    or the two overlap lanes'): ``boss2_kills`` (= ``boss2_kills_transition`` + ``boss2_kills_win``) and
    ``boss_bonus_sum`` (the bonus paid; 0 with ``--boss-bonus`` 0, the kills are counted anyway)."""
    out: dict = {}
    for t in trackers:
        for k, v in t.pop_boss_counts().items():
            out[k] = out.get(k, 0) + v
    return out


def shaping_stats(rewards: np.ndarray, r_obj: np.ndarray | None, idx_all: np.ndarray, eps: list[dict],
                  shaper) -> dict:
    """Metrics of the shaping ({} without --acq-shaping / --hp-shaping-coef): the mean shaped reward PPO trained on
    and the mean shaping per step (valid steps of the window; all parts), the finished episodes' shaped return and
    shaping sum, the mean acquisition potential now (with --acq-shaping); with HP shaping: ``hp_shaping_mean`` (per
    slot-step of the window), ``hp_shaping_sum`` (the window's total), ``hp_shaping_return_mean`` (finished
    episodes' HP shaping sums) and ``hp_potential_mean`` (now)."""
    if shaper is None:
        return {}
    shaped = rewards.reshape(-1)[idx_all]
    obj = r_obj.reshape(-1)[idx_all]
    out = {"reward_mean_shaped": float(shaped.mean()) if len(shaped) else None,
           "shaping_mean": float((shaped - obj).mean()) if len(shaped) else None,
           "shaped_return_mean": _mean([e["shaped_return"] for e in eps if "shaped_return" in e]),
           "shaping_return_mean": _mean([e["shaping"] for e in eps if "shaping" in e])}
    win = shaper.pop_window()
    if "acq" in shaper.parts:
        out["acq_potential_mean"] = float(shaper.part_phi("acq").mean())
    if "hp" in shaper.parts:
        s_hp, n_hp = win["hp"]
        out.update(hp_shaping_mean=s_hp / n_hp if n_hp else None, hp_shaping_sum=s_hp,
                   hp_shaping_return_mean=_mean([e["hp_shaping"] for e in eps if "hp_shaping" in e]),
                   hp_potential_mean=float(shaper.part_phi("hp").mean()))
    return out


def _rel(p: Path | None, run: Path) -> str | None:
    """`p` relative to the run directory when it lies inside it (status / eval rows), else as given."""
    if p is None:
        return None
    try:
        return str(Path(p).resolve().relative_to(run.resolve()))
    except ValueError:
        return str(p)


def curve(run_dir: str | os.PathLike) -> tuple[list[dict], list[dict]]:
    """(metrics rows, eval rows) of a run directory."""
    run = Path(run_dir)
    return read_jsonl(run / "metrics.jsonl"), read_jsonl(run / "evals.jsonl")
