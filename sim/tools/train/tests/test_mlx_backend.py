"""Comprehensive parity, checkpoint round-trip, and end-to-end tests for sts2train.mlx_backend."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest
import torch

from sts2train.mlx_backend import mlx_available

pytestmark = pytest.mark.skipif(not mlx_available(), reason="Apple Silicon MLX not available")


def _ensure_effects_dir():
    if not os.environ.get("STS2_EFFECTS_DIR"):
        cand = Path(__file__).resolve().parents[2] / "effects" / "out" / "v0.113.0"
        if cand.is_dir():
            os.environ["STS2_EFFECTS_DIR"] = str(cand)


def _make_full_spec_and_model(preset: str = "small"):
    import sts2train.effects as effects_mod
    from sts2vec import load, schema_of
    from sts2train.features import ModelSpec, bind_spec
    from sts2train.model import PRESETS, Policy
    from sts2train.ppo import v4_spec

    _ensure_effects_dir()
    sch = schema_of(load())
    spec = ModelSpec.from_schema(sch)
    eff_tables = effects_mod.load_tables()
    spec.effects = effects_mod.spec_record(eff_tables, {k: spec.vocab[k] for k in effects_mod.EFFECT_KINDS})
    spec = v4_spec(spec, spec)
    bind_spec(spec)
    torch.manual_seed(123)
    arch = dict(
        PRESETS[preset],
        aux_heads=True,
        deck_counts=True,
        inputs_v2=True,
        inputs_effects=True,
        inputs_fool=True,
        inputs_v3=True,
        inputs_v4=True,
        cand_synergy=True,
    )
    m = Policy(spec, **arch)
    # Give zero-init outlets & cand_syn small non-zero weights so EVERY path is actively exercised!
    with torch.no_grad():
        for name in ("v2_static", "v2_rc_cand", "v2_rc_pool", "v2_route", "v2_route_cur", "v2_deck_cand",
                     "v2_event", "v2_shop_card", "eff_out_cards", "eff_out_relics", "eff_out_potions",
                     "eff_out_powers", "eff_out_item_cards", "eff_out_item_relics", "eff_out_item_potions",
                     "fool_arrows", "fool_enemy", "fool_hand", "fool_tags",
                     "v3_enemy", "v3_global", "v3_pair",
                     "v4_hand", "v4_pair", "v4_offer_pair", "v4_relic", "v4_power", "v4_global"):
            mod = getattr(m, name, None)
            if mod is not None:
                mod.weight.normal_(0.0, 0.05)
        m.cand_syn.out1.weight.normal_(0.0, 0.05)
        m.cand_syn.out1.bias.normal_(0.0, 0.02)
        m.cand_syn.out2.weight.normal_(0.0, 0.05)
        m.cand_syn.out2.bias.normal_(0.0, 0.02)
    m.set_mask_drop_potion(True)
    m.eval()
    return spec, m


def _collect_real_obs(n_envs: int = 16, steps: int = 15):
    from sts2vec import PoolSpec, VecEnv
    env = VecEnv(n_envs, pool=PoolSpec(characters=("FOOL",), ascension=10, count=n_envs * 2, seed_prefix="MLXTEST"), threads=4, macros="all")
    obs = env.reset()
    rng = np.random.default_rng(99)
    for _ in range(steps):
        cn = obs["cand_n"]
        act = np.where(cn > 0, rng.integers(0, np.maximum(cn, 1)), -1).astype(np.int32)
        obs, *_ = env.step(act)
    env.close()
    return obs


def test_mlx_derived_and_resolved_parity():
    import mlx.core as mx
    from sts2train import derived
    from sts2train.features import obs_to_device
    from sts2train.mlx_backend import derived_mlx
    from sts2train.mlx_backend.resolved_mlx import ResolvedMLX

    spec, pt_model = _make_full_spec_and_model("small")
    res_mlx = ResolvedMLX(spec)
    target_all = spec.enum_names["TargetType"].index("AllEnemies")
    obs = _collect_real_obs(n_envs=24, steps=20)
    xt = obs_to_device(obs, "cpu", max_rows=64, buffers=pt_model.input_buffers)
    xm = {k: mx.array(v.numpy()) for k, v in xt.items()}

    pt_p = derived.pair_features(xt, spec.cols, target_all).numpy()
    mx_p = np.array(derived_mlx.pair_features(xm, spec.cols, target_all))
    pt_bg, pt_be = derived.budget_features(xt, spec.cols)
    mx_bg, mx_be = derived_mlx.budget_features(xm, spec.cols)
    assert np.abs(pt_p - mx_p).max() < 1e-5
    assert np.abs(pt_bg.numpy() - np.array(mx_bg)).max() < 1e-5
    assert np.abs(pt_be.numpy() - np.array(mx_be)).max() < 1e-5

    pt_r = pt_model.resolved(xt)
    mx_r = res_mlx(xm)
    for k in ("hand", "pair", "offer", "relic", "power", "global"):
        assert np.abs(pt_r[k].numpy() - np.array(mx_r[k])).max() < 1e-5, f"v4 mismatch on {k}"


def test_mlx_policy_forward_backward_bucketing_and_hash_parity():
    import mlx.core as mx
    import mlx.nn as nn
    from mlx.utils import tree_flatten
    from sts2train.features import obs_to_device
    from sts2train.mlx_backend.store_mlx import obs_to_mlx
    from sts2train.mlx_backend.weights_bridge import (
        build_mlx_policy_from_torch,
        mlx_key_to_torch,
        mlx_weights_hash,
        sync_mlx_to_torch,
    )
    from sts2train.ppo import weights_hash

    spec, pt_model = _make_full_spec_and_model("small")
    mlx_model = build_mlx_policy_from_torch(pt_model)

    # Exact parameter count and SHA-256 weights_hash parity
    n_pt = sum(p.numel() for p in pt_model.parameters())
    n_mx = sum(v.size for _, v in tree_flatten(mlx_model.parameters()))
    assert n_pt == n_mx
    assert weights_hash(pt_model) == mlx_weights_hash(mlx_model, template_sd=pt_model.state_dict())

    obs = _collect_real_obs(n_envs=16, steps=12)
    xt = obs_to_device(obs, "cpu", max_rows=64, buffers=pt_model.input_buffers)
    xm = {k: mx.array(v.numpy()) for k, v in xt.items()}

    with torch.no_grad():
        lg_pt, v_pt, h_pt = pt_model(xt, aux=True)

    with mx.stream(mx.cpu):
        lg_mx, v_mx, h_mx = mlx_model(xm, aux=True, bf16=False)
        mx.eval(lg_mx, v_mx, h_mx["win_logit"], h_mx["combat_logit"])

    live = lg_pt.numpy() > -1e8
    assert np.abs(lg_pt.numpy() - np.array(lg_mx))[live].max() < 1e-4
    assert np.abs(v_pt.numpy() - np.array(v_mx)).max() < 1e-4
    assert np.abs(h_pt["win_logit"].numpy() - np.array(h_mx["win_logit"])).max() < 1e-4
    assert np.abs(h_pt["combat_logit"].numpy() - np.array(h_mx["combat_logit"])).max() < 1e-4

    # Bucketing invariance: bucketed obs_to_mlx produces identical live logits & values
    xm_b = obs_to_mlx(obs, max_rows=64, bucket=True, buffers=pt_model.input_buffers)
    with mx.stream(mx.cpu):
        lg_b, v_b = mlx_model(xm_b, aux=False, bf16=False)
        mx.eval(lg_b, v_b)
    cw = lg_pt.shape[1]
    assert np.abs(lg_pt.numpy() - np.array(lg_b)[:, :cw])[live].max() < 1e-4
    assert np.abs(v_pt.numpy() - np.array(v_b)).max() < 1e-4

    # Exact backward gradient parity on mx.cpu
    pt_model.train()
    pt_model.zero_grad()
    lg_pt, v_pt, h_pt = pt_model(xt, aux=True)
    loss_pt = (
        torch.log_softmax(lg_pt, -1)[:, 0].mean()
        + 0.5 * (v_pt ** 2).mean()
        + 0.1 * (h_pt["win_logit"] ** 2).mean()
        + 0.1 * (h_pt["combat_logit"] ** 2).mean()
    )
    loss_pt.backward()

    def _mloss(mod, x_in):
        lg, v, h = mod(x_in, aux=True, bf16=False)
        lp = lg - mx.logsumexp(lg, axis=-1, keepdims=True)
        return lp[:, 0].mean() + 0.5 * (v ** 2).mean() + 0.1 * (h["win_logit"] ** 2).mean() + 0.1 * (h["combat_logit"] ** 2).mean()

    with mx.stream(mx.cpu):
        loss_mx, mgrads = nn.value_and_grad(mlx_model, _mloss)(mlx_model, xm)
        mx.eval(loss_mx, mgrads)
    assert abs(loss_pt.item() - float(loss_mx)) < 1e-4

    flat_mg = {mlx_key_to_torch(k): np.array(v) for k, v in tree_flatten(mgrads)}
    pt_gn = float(np.sqrt(sum(float(p.grad.pow(2).sum()) for p in pt_model.parameters() if p.grad is not None)))
    mx_gn = float(np.sqrt(sum(float((g ** 2).sum()) for g in flat_mg.values())))
    assert abs(pt_gn - mx_gn) / max(pt_gn, 1e-6) < 1e-4

    # Sync back to PyTorch preserves exact hash
    sync_mlx_to_torch(mlx_model, pt_model)
    assert weights_hash(pt_model) == mlx_weights_hash(mlx_model, template_sd=pt_model.state_dict())


def test_mlx_end_to_end_train_warmup_ppo_macro_mc_and_pt_resume(tmp_path: Path):
    from sts2train.ppo import load_checkpoint, plan_run, resolve_config, train, weights_hash

    _ensure_effects_dir()
    out_dir = tmp_path / "mlx_smoke"
    cfg = resolve_config({
        "out": str(out_dir),
        "characters": ("FOOL",),
        "ascension": 10,
        "preset": "small",
        "envs": 16,
        "rollout": 16,
        "minibatch": 64,
        "epochs": 1,
        "max_updates": 2,
        "threads": 4,
        "device": "mlx",
        "amp": True,
        "allow_big_local": True,
        "aux_heads": True,
        "deck_counts": True,
        "inputs_v2": True,
        "inputs_effects": True,
        "inputs_fool": True,
        "inputs_v3": True,
        "inputs_v4": True,
        "cand_synergy": True,
        "cand_syn_lr_mult": 4.0,
        "mask_drop_potion": True,
        "dual_clip": 3.0,
        "critic_warmup_updates": 1,
        "start_mode": "stream",
        "stream_group_size": 4,
        "harvest": "boss:16,boss2:16",
        "harvest_start_share": 0.25,
        "macro_mc_lr_scale": 0.2,
        "macro_mc_grpo_weight": 0.85,
        "macro_explore_temp": 1.2,
        "macro_explore_eps": 0.03,
        "macro_ucb_boost": 2.0,
        "macro_discovery_is_floor": 0.08,
        "macro_logit_l2": 0.001,
        "macro_combat_kl_beta": 4.0,
        "macro_ppo_pg_weight": 0.0,
        "ema_decay": 0.99,
        "ckpt_every": 2,
        "eval_every": 0,
        "episodes_log": False,
        "macros": "all",
    })
    summary = train(cfg, log=lambda m: None)
    assert summary["updates"] == 2
    assert summary["device"] == "mlx"
    assert summary["amp"] is True

    rows = [json.loads(line) for line in (out_dir / "metrics.jsonl").read_text().splitlines() if line.strip()]
    assert len(rows) == 2
    # Update 1 was critic warmup -> exact KL === 0.0
    assert rows[0]["approx_kl"] == 0.0
    assert np.isfinite(rows[1]["loss"])
    assert np.isfinite(rows[1]["grad_norm"])

    # Checkpoint loads cleanly in PyTorch CPU with matching weights_hash
    ckpt_path = out_dir / "checkpoints" / "ckpt-0000002.pt"
    assert ckpt_path.is_file()
    pt_m, _, ck = load_checkpoint(ckpt_path, device="cpu")
    assert weights_hash(pt_m) == summary["weights_hash"]
    assert "mlx_optimizer" in ck

    # Resume 1 more update cleanly on MLX using restored mlx_optimizer
    cfg2, resume_ck, resume_path = plan_run({"max_updates": 3, "device": "mlx"}, resume=str(ckpt_path), log=lambda m: None)
    summary2 = train(cfg2, resume=resume_ck, resume_path=resume_path, log=lambda m: None)
    assert summary2["updates"] == 3


def test_mlx_evaluate_model_matches_cpu(tmp_path: Path):
    from sts2train.evaluate import evaluate_model
    from sts2train.ppo import weights_hash

    spec, pt_model = _make_full_spec_and_model("small")
    wh = weights_hash(pt_model)
    ss_path = tmp_path / "mini_ss.json"
    ss_path.write_text(
        json.dumps({
            "schema_version": 1,
            "name": "mlx-mini-test",
            "version": 1,
            "frozen": False,
            "ascension": 10,
            "content": "ported_only",
            "games": [
                {"key": f"FOOL-MLXE{i}", "seed": f"MLXE{i:03d}", "character": "FOOL", "ascension": 10}
                for i in range(4)
            ],
        }),
        encoding="utf-8",
    )
    rep_cpu = evaluate_model(
        pt_model, spec, str(ss_path), str(tmp_path / "out_cpu"),
        weights_hash=wh, threads=4, device="cpu", loop_breaker=False, policy="greedy",
        log=lambda m: None, macros="all",
    )
    rep_mlx = evaluate_model(
        pt_model, spec, str(ss_path), str(tmp_path / "out_mlx"),
        weights_hash=wh, threads=4, device="mlx", loop_breaker=False, policy="greedy",
        log=lambda m: None, macros="all",
    )
    assert rep_cpu["headline"]["games"] == 4
    assert rep_mlx["headline"]["games"] == 4
    assert rep_mlx["headline"]["results"]["stuck"] == 0
    assert abs(rep_cpu["headline"]["progress_mean"] - rep_mlx["headline"]["progress_mean"]) < 0.05


def test_mlx_compiled_inference_tracks_weight_updates_and_zero_kl():
    """Regression guard: all read-only @mx.compile inference & KL functions MUST bind `inputs=model.state`
    so compiled rollout / Combat-KL graphs always see updated weights and achieve ~0 KL at lr=0."""
    import mlx.core as mx
    from sts2train.mlx_backend.store_mlx import RolloutStoreMLX, obs_to_mlx
    from sts2train.mlx_backend.trainer_mlx import MLXTrainerBackend, _log_softmax
    from sts2train.ppo import resolve_config

    spec, pt_model = _make_full_spec_and_model("small")
    obs = _collect_real_obs(n_envs=16, steps=15)
    cfg = resolve_config({
        "out": "/tmp/unused_mlx_unit_test",
        "characters": ("FOOL",),
        "ascension": 10,
        "preset": "small",
        "envs": 16,
        "rollout": 2,
        "minibatch": 16,
        "epochs": 1,
        "lr": 1e-2,
        "device": "mlx",
        "amp": True,
        "aux_heads": True,
        "deck_counts": True,
        "inputs_v2": True,
        "inputs_effects": True,
        "inputs_fool": True,
        "inputs_v3": True,
        "inputs_v4": True,
        "cand_synergy": True,
        "dual_clip": 3.0,
    })
    be = MLXTrainerBackend(pt_model, cfg, log=None)
    be._ensure_macro_mc_compiled(critic_only=False)
    be._ensure_ei_compiled()

    xm = obs_to_mlx(obs, max_rows=cfg.max_rows, static=False, bucket=True, buffers=be.model.input_buffers)
    lg0, v0 = be._infer_plain(xm, be._eff_res)
    mx.eval(lg0, v0)
    lg0_np = np.array(lg0, dtype=np.float32)
    rlp0 = _log_softmax(lg0)
    rp0 = mx.exp(rlp0)
    mx.eval(rlp0, rp0)

    # Verify KL vs self before update is 0
    ckl0 = float(be._mc_ckl_eval(xm, rp0, rlp0))
    ekl0 = float(be._ei_ckl_eval(xm, rp0, rlp0))
    assert abs(ckl0) < 1e-4
    assert abs(ekl0) < 1e-4

    # Populate a 1-step store & run 1 real PPO update (lr=1e-2 moves weights significantly!)
    store = RolloutStoreMLX(
        spec, 1, 16, cfg.max_rows, {k: v.dtype for k, v in obs.items()}, buffers=be.model.input_buffers,
    )
    a0, lp0, val0 = be.infer_sample(obs, max_rows=cfg.max_rows, rng_seed=7)
    store.put_obs(0, obs)
    store.actions[0] = a0
    store.logp[0] = lp0
    store.values[0] = val0
    adv = np.linspace(-1.0, 1.0, 16, dtype=np.float32)
    ret = val0 + adv
    aux_flats = (np.zeros(16, dtype=np.float32),) * 4
    be.run_ppo_minibatches(
        store, [np.arange(16, dtype=np.int64)],
        store.actions.reshape(-1), store.logp.reshape(-1), adv, ret, store.values.reshape(-1), aux_flats,
    )
    be.refresh_eff_cache()

    # Compiled inference MUST track updated weights & match eager forward
    lg1_cmp, v1_cmp = be._infer_plain(xm, be._eff_res)
    lg1_eag, v1_eag = be.model(xm, aux=False, eff_res=be._eff_res, bf16=be.bf16)
    mx.eval(lg1_cmp, v1_cmp, lg1_eag, v1_eag)
    lg1_np = np.array(lg1_cmp, dtype=np.float32)
    live = lg0_np > -1e8
    assert np.abs(lg1_np - lg0_np)[live].max() > 1e-2, "compiled _infer_plain froze stale initial weights!"
    assert np.abs(lg1_np - np.array(lg1_eag, dtype=np.float32))[live].max() < 1e-3

    # Compiled Combat-KL / EI-KL evaluators MUST see updated weights (> 0 drift vs pre-update anchor!)
    ckl1 = float(be._mc_ckl_eval(xm, rp0, rlp0))
    ekl1 = float(be._ei_ckl_eval(xm, rp0, rlp0))
    assert ckl1 > 1e-4, f"_mc_ckl_eval froze stale weights (ckl1={ckl1})"
    assert ekl1 > 1e-4, f"_ei_ckl_eval froze stale weights (ekl1={ekl1})"

    # Now sample with updated weights and run PPO step at lr=0 -> approx_kl MUST be ~0!
    be.set_lr(0.0)
    a1, lp1, val1 = be.infer_sample(obs, max_rows=cfg.max_rows, rng_seed=11)
    store.put_obs(0, obs)
    store.actions[0] = a1
    store.logp[0] = lp1
    store.values[0] = val1
    st = be.run_ppo_minibatches(
        store, [np.arange(16, dtype=np.int64)],
        store.actions.reshape(-1), store.logp.reshape(-1), adv, ret, store.values.reshape(-1), aux_flats,
    )
    approx_kl = float(st[0, 3])
    assert approx_kl < 5e-4, f"rollout vs update log-prob mismatch at lr=0 (approx_kl={approx_kl})"
