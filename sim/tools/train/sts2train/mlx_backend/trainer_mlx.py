"""Compiled Apple MLX training & evaluation engine for sts2train (Fool v13.x full feature parity).

Covers ALL hot compute paths with `mx.compile` Metal kernel fusion:
  - Rollout inference with per-update cached EffectEncoder residuals (`infer_sample`, `infer_bootstrap`).
  - Compiled PPO minibatch step (clipped PG, dual-clip, clipped VF, dynamic entropy, aux heads, kick, push).
  - Compiled Critic-Only Warmup step (exact KL === 0.000000, updates only value/win/combat heads).
  - Compiled Fool v13.2/v13.3 Macro-MC Paired-GRPO step (win-preserving stratified sampling, symmetric IS floor,
    margin-hinge logit L2 |lg|>5, Combat-KL Null-Space anchor + proximal Fisher repair, 4x CandSynergyBlock LR).
  - Compiled Null-Space Boss FightSearch EI distillation step + proximal anchor repair.
  - Compiled exact-fp32 (or bf16) evaluation policy wrappers for `sts2train.evaluate`.
"""

from __future__ import annotations

import functools
import math
import time
from typing import Any

import numpy as np
import torch
import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
from mlx.utils import tree_flatten, tree_map, tree_unflatten

from . import configure_mlx_memory
from .model_mlx import PolicyMLX
from .store_mlx import BUCKET_CAND, BUCKET_DECK, BUCKET_PROMPT, BUCKET_RELIC, RolloutStoreMLX, bucket_width, obs_to_mlx
from .weights_bridge import build_mlx_policy_from_torch, sync_mlx_to_torch

LOG_RATIO_MAX = 20.0
CRITIC_HEAD_KEYS = ("value_head", "win_head", "combat_head")


def _log_softmax(logits: mx.array) -> mx.array:
    return logits - mx.logsumexp(logits, axis=-1, keepdims=True)


def _bce_with_logits(logits: mx.array, targets: mx.array) -> mx.array:
    """Numerically stable elementwise binary cross-entropy with logits (float32)."""
    return mx.maximum(logits, 0.0) - logits * targets + mx.log1p(mx.exp(-mx.abs(logits)))


def _smooth_l1(pred: mx.array, target: mx.array, beta: float = 1.0) -> mx.array:
    diff = mx.abs(pred - target)
    return mx.where(diff < beta, 0.5 * (diff * diff) / beta, diff - 0.5 * beta)


def _pad_last_axis(a: mx.array, w: int, pad_val: float = 0.0) -> mx.array:
    cur = a.shape[-1]
    if cur == w:
        return a
    if cur > w:
        return a[..., :w]
    pad = mx.full((*a.shape[:-1], w - cur), pad_val, dtype=a.dtype)
    return mx.concatenate([a, pad], axis=-1)


def _to_numpy_tree(obj):
    if isinstance(obj, mx.array):
        mx.eval(obj)
        return np.array(obj, copy=True)
    if isinstance(obj, dict):
        return {k: _to_numpy_tree(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_numpy_tree(v) for v in obj]
    return obj


def _from_numpy_tree(obj):
    if isinstance(obj, np.ndarray):
        return mx.array(obj)
    if isinstance(obj, dict):
        return {k: _from_numpy_tree(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_numpy_tree(v) for v in obj]
    return obj


def _export_opt_state(opt) -> dict:
    """Serialize MLX Adam/MultiOptimizer state preserving exact nested structure (including empty dicts)."""
    mx.eval(opt.state)
    return _to_numpy_tree(opt.state)


def _restore_opt_state(opt, saved: dict) -> bool:
    """Restore previously exported MLX optimizer state IN PLACE so compiled state lists keep live references."""
    if not isinstance(saved, dict) or not saved:
        return False
    try:
        restored = _from_numpy_tree(saved)
        if not isinstance(restored, dict):
            return False
        opt.state.clear()
        opt.state.update(restored)
        mx.eval(opt.state)
        return True
    except Exception:
        return False


class MLXTrainerBackend:
    """Drop-in MLX neural compute engine orchestrated by `sts2train.ppo.train`."""

    def __init__(self, pt_model, cfg, log=print):
        self.hw = configure_mlx_memory(log=log)
        self.cfg = cfg
        self.bf16 = bool(getattr(cfg, "amp", True))
        self.static = False
        self.pt_model = pt_model
        self.model = build_mlx_policy_from_torch(pt_model)
        self.max_grad_norm = float(cfg.max_grad_norm)
        self.clip = float(cfg.clip)
        self.vf_coef = float(cfg.vf_coef)
        self.ent_coef = float(cfg.ent_coef)
        self.dual_clip = float(getattr(cfg, "dual_clip", 0.0))
        self.aux = bool(getattr(cfg, "aux_heads", False))
        self.aux_coef = float(getattr(cfg, "aux_coef", 0.0))
        self.push = float(getattr(cfg, "explore_push", 0.0))
        self.push_coef = float(getattr(cfg, "explore_push_coef", 1.0))
        self.kick_on = bool(getattr(cfg, "teacher", None) and (getattr(cfg, "kick_coef", 0.0) > 0 or getattr(cfg, "kick_value_coef", 0.0) > 0))
        self.kick_coefs = (float(getattr(cfg, "kick_coef", 0.0)), float(getattr(cfg, "kick_value_coef", 0.0)))

        # Main PPO Adam optimizer
        self.opt = optim.Adam(learning_rate=float(cfg.lr), eps=1e-5)
        self.lr_now = float(cfg.lr)

        # Isolated opt_aux for Macro-MC + EI Null-Space (with optional 4x CandSynergyBlock LR!)
        self.cand_syn_lr_mult = float(getattr(cfg, "cand_syn_lr_mult", 1.0))
        has_syn = bool(getattr(self.model, "_cand_synergy", False))
        if has_syn and abs(self.cand_syn_lr_mult - 1.0) > 1e-6:
            self._opt_aux_syn = optim.Adam(learning_rate=float(cfg.lr) * self.cand_syn_lr_mult, eps=1e-5)
            self._opt_aux_base = optim.Adam(learning_rate=float(cfg.lr), eps=1e-5)
            self.opt_aux = optim.MultiOptimizer(
                [self._opt_aux_syn, self._opt_aux_base],
                [lambda path, _: path.startswith("cand_syn.")],
            )
            syn_n = sum(v.size for k, v in tree_flatten(self.model.parameters()) if k.startswith("cand_syn."))
            if log is not None:
                log(f"MLX opt_aux: CandSynergyBlock accelerated {self.cand_syn_lr_mult:.1f}x ({syn_n:,} params)")
        else:
            self._opt_aux_syn = None
            self._opt_aux_base = optim.Adam(learning_rate=float(cfg.lr), eps=1e-5)
            self.opt_aux = self._opt_aux_base

        # Critic-only warmup optimizer
        critic_lr = max(float(cfg.lr) * 10.0, 4.0e-4)
        self.opt_critic = optim.Adam(learning_rate=critic_lr, eps=1e-5)
        self.critic_lr = critic_lr

        # Initialize optimizer states on current model parameters so `opt.state` is populated before mx.compile
        self.opt.init(self.model.trainable_parameters())
        self.opt_aux.init(self.model.trainable_parameters())
        self._critic_init_done = False

        # Cached effect residuals for fast rollout inference (refreshed after weights change)
        self._eff_res: dict[str, mx.array] | None = None
        self.last_logits: torch.Tensor | None = None
        self.explore_w: np.ndarray | None = None

        # Build compiled functions
        self._build_compiled_fns()
        self.refresh_eff_cache()

    def _build_compiled_fns(self) -> None:
        model = self.model
        bf16 = self.bf16
        clip = self.clip
        vf_coef = self.vf_coef
        dual_clip = self.dual_clip
        aux = self.aux
        aux_coef = self.aux_coef
        max_gn = self.max_grad_norm

        # 1. Compiled inference (no aux / with aux) with cached eff_res.
        # IMPORTANT: pass `inputs=model.state` so compiled functions read live updated weights after every step!
        @functools.partial(mx.compile, inputs=model.state)
        def _infer_plain(x_in, er):
            return model(x_in, aux=False, eff_res=er, bf16=bf16)

        @functools.partial(mx.compile, inputs=model.state)
        def _infer_aux(x_in, er):
            return model(x_in, aux=True, eff_res=er, bf16=bf16)

        @functools.partial(mx.compile, inputs=model.state)
        def _infer_sample_fast(x_in, er, key):
            lg, v = model(x_in, aux=False, eff_res=er, bf16=bf16)
            lp_all = _log_softmax(lg)
            a = mx.random.categorical(lg, key=key).astype(mx.int32)
            lp = mx.take_along_axis(lp_all, a[:, None], axis=1).squeeze(1)
            return a, lp, v, lg

        self._infer_plain = _infer_plain
        self._infer_aux = _infer_aux
        self._infer_sample_fast = _infer_sample_fast

        # 2. Compiled PPO minibatch step (standard path: optional aux + dual_clip)
        def _ppo_loss_core(m, x_in, act, oldlp, madv, vret, vold, ent_c, wy, wm, cy, cm):
            if aux:
                logits, v, heads = m(x_in, aux=True, bf16=bf16)
            else:
                logits, v = m(x_in, aux=False, bf16=bf16)
                heads = None
            lp_all = _log_softmax(logits)
            newlp = mx.take_along_axis(lp_all, act[:, None], axis=1).squeeze(1)
            ent = -(mx.exp(lp_all) * mx.maximum(lp_all, -1e4)).sum(axis=-1).mean()
            logr = mx.minimum(newlp - oldlp, LOG_RATIO_MAX)
            ratio = mx.exp(logr)
            surr = mx.minimum(ratio * madv, mx.clip(ratio, 1.0 - clip, 1.0 + clip) * madv)
            hit = None
            if dual_clip > 0.0:
                floor = dual_clip * madv
                neg = madv < 0.0
                hit = neg & (surr < floor)
                surr = mx.where(neg, mx.maximum(surr, floor), surr)
            pg = -surr.mean()
            vclip = vold + mx.clip(v - vold, -clip, clip)
            vl = 0.5 * mx.maximum((v - vret) ** 2, (vclip - vret) ** 2).mean()
            loss = pg + vf_coef * vl - ent_c * ent
            kl = ((ratio - 1.0) - logr).mean()
            cf = (mx.abs(ratio - 1.0) > clip).astype(mx.float32).mean()
            st = [ent, vl, pg, kl, cf, loss]
            if hit is not None:
                st.append(hit.astype(mx.float32).mean())
            if heads is not None:
                wl = (_bce_with_logits(heads["win_logit"], wy) * wm).sum() / mx.maximum(wm.sum(), 1.0)
                cl = (((mx.sigmoid(heads["combat_logit"]) - cy) ** 2) * cm).sum() / mx.maximum(cm.sum(), 1.0)
                loss = loss + aux_coef * (wl + cl)
                st[5] = loss
                st += [wl, cl, wm.mean(), cm.mean()]
            return loss, mx.stack(st)

        ppo_vg = nn.value_and_grad(model, _ppo_loss_core)
        ppo_state = [model.state, self.opt.state]

        @functools.partial(mx.compile, inputs=ppo_state, outputs=ppo_state)
        def _ppo_step(x_in, act, oldlp, madv, vret, vold, ent_c, wy, wm, cy, cm):
            (loss, st), grads = ppo_vg(model, x_in, act, oldlp, madv, vret, vold, ent_c, wy, wm, cy, cm)
            grads, gn = optim.clip_grad_norm(grads, max_norm=max_gn)
            self.opt.update(model, grads)
            return st, gn

        self._ppo_step = _ppo_step
        self._ppo_state = ppo_state

        # 3. Compiled Critic-only warmup step (compiled lazily once critic params are frozen)
        self._critic_step_fn = None
        self._critic_state = None

        # 4. Compiled Macro-MC step (critic_only=False with/without combat anchor, and critic_only=True)
        self._mc_step_plain = None
        self._mc_step_anchor = None
        self._mc_step_critic = None
        self._mc_ckl_eval = None
        self._mc_ckl_fix = None
        self._ei_step_anchor = None
        self._ei_step_plain = None
        self._ei_ckl_eval = None
        self._ei_ckl_fix = None

    def _ensure_critic_compiled(self) -> None:
        if self._critic_step_fn is not None:
            return
        model = self.model
        bf16 = self.bf16
        vf_coef = self.vf_coef
        aux = self.aux
        aux_coef = self.aux_coef
        max_gn = self.max_grad_norm

        self._freeze_non_critic()
        try:
            self.opt_critic.init(model.trainable_parameters())
            self._critic_init_done = True

            def _crit_loss(m, x_in, vret, wy, wm, cy, cm):
                if aux:
                    logits, v, heads = m(x_in, aux=True, bf16=bf16)
                else:
                    logits, v = m(x_in, aux=False, bf16=bf16)
                    heads = None
                vl = 0.5 * ((v - vret) ** 2).mean()
                loss = vf_coef * vl
                lp_all = _log_softmax(mx.stop_gradient(logits))
                ent = -(mx.exp(lp_all) * mx.maximum(lp_all, -1e4)).sum(axis=-1).mean()
                z = mx.array(0.0, dtype=mx.float32)
                st = [ent, vl, z, z, z, loss]
                if heads is not None:
                    wl = (_bce_with_logits(heads["win_logit"], wy) * wm).sum() / mx.maximum(wm.sum(), 1.0)
                    cl = (((mx.sigmoid(heads["combat_logit"]) - cy) ** 2) * cm).sum() / mx.maximum(cm.sum(), 1.0)
                    loss = loss + aux_coef * (wl + cl)
                    st[5] = loss
                    st += [wl, cl, wm.mean(), cm.mean()]
                return loss, mx.stack(st)

            c_vg = nn.value_and_grad(model, _crit_loss)
            c_state = [model.state, self.opt_critic.state]

            @functools.partial(mx.compile, inputs=c_state, outputs=c_state)
            def _crit_step(x_in, vret, wy, wm, cy, cm):
                (loss, st), grads = c_vg(model, x_in, vret, wy, wm, cy, cm)
                grads, gn = optim.clip_grad_norm(grads, max_norm=max_gn)
                self.opt_critic.update(model, grads)
                return st, gn

            self._critic_step_fn = _crit_step
            self._critic_state = c_state
        finally:
            model.unfreeze()

    def _freeze_non_critic(self) -> None:
        self.model.freeze()
        for k in CRITIC_HEAD_KEYS:
            sub = getattr(self.model, k, None)
            if sub is not None:
                sub.unfreeze()

    def refresh_eff_cache(self) -> None:
        if self.model._inputs_effects:
            self._eff_res = self.model.compute_effect_residuals(bf16=self.bf16)
            mx.eval(self._eff_res)
        else:
            self._eff_res = {}

    def set_lr(self, lr_now: float) -> None:
        self.lr_now = float(lr_now)
        self.opt.learning_rate = self.lr_now
        self._set_aux_lr(self.lr_now)

    def _set_aux_lr(self, base_lr: float) -> None:
        self._opt_aux_base.learning_rate = float(base_lr)
        if self._opt_aux_syn is not None:
            self._opt_aux_syn.learning_rate = float(base_lr) * self.cand_syn_lr_mult

    def set_ent_coef(self, ent_now: float) -> None:
        self.ent_coef = float(ent_now)

    def set_kick_coef(self, coef: float, value_coef: float) -> None:
        self.kick_coefs = (float(coef), float(value_coef))

    def sync_to_torch(self, pt_model=None) -> None:
        sync_mlx_to_torch(self.model, pt_model if pt_model is not None else self.pt_model)

    def reset_critic_moments(self) -> None:
        """Zero stale Adam first/second moments for critic heads after critic warmup (keeps compiled state tree intact)."""
        for opt_obj in (self.opt, self._opt_aux_base):
            if opt_obj is None:
                continue
            for k in CRITIC_HEAD_KEYS:
                if k in opt_obj.state:
                    opt_obj.state[k] = tree_map(lambda arr: mx.zeros_like(arr) if isinstance(arr, mx.array) else arr, opt_obj.state[k])
                    mx.eval(opt_obj.state[k])

    def export_optimizer_state(self) -> dict:
        return {
            "opt": _export_opt_state(self.opt),
            "opt_aux": _export_opt_state(self.opt_aux),
            "lr_now": self.lr_now,
        }

    def restore_optimizer_state(self, saved: dict | None) -> bool:
        if not isinstance(saved, dict):
            return False
        ok1 = _restore_opt_state(self.opt, saved.get("opt"))
        if saved.get("opt_aux"):
            _restore_opt_state(self.opt_aux, saved.get("opt_aux"))
        self.set_lr(self.lr_now)
        mx.eval(self.opt.state, self.opt_aux.state)
        self._build_compiled_fns()
        return ok1

    def clear_cache(self) -> None:
        mx.clear_cache()

    def reset_peak_memory(self) -> None:
        mx.reset_peak_memory()

    # ------------------------------------------------------------------ rollout inference

    def infer_sample(
        self,
        obs: dict[str, np.ndarray],
        *,
        max_rows: int,
        rng_seed: int,
        adjust=None,
        explore=None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Run compiled MLX rollout inference and return `(a_np int32, logp_np float32, value_np float32)`."""
        xm = obs_to_mlx(obs, max_rows=max_rows, static=self.static, bucket=True, buffers=self.model.input_buffers)
        if adjust is None and explore is None:
            key = mx.random.key(int(rng_seed) & 0xFFFFFFFF)
            a_m, lp_m, v_m, lg_m = self._infer_sample_fast(xm, self._eff_res, key)
            mx.eval(a_m, lp_m, v_m, lg_m)
            self.last_logits = torch.from_numpy(np.array(lg_m, dtype=np.float32, copy=True))
            self.explore_w = None
            return (
                np.array(a_m, dtype=np.int32),
                np.array(lp_m, dtype=np.float32),
                np.array(v_m, dtype=np.float32),
            )

        lg_m, v_m = self._infer_plain(xm, self._eff_res)
        mx.eval(lg_m, v_m)
        # Lightweight CPU torch tensor (~128 KB for [1024, 32]) preserves 100% parity with LoopBreaker/MacroExplore/KindExplorer!
        logits_t = torch.from_numpy(np.array(lg_m, dtype=np.float32, copy=True))
        if adjust is not None:
            logits_t = adjust(logits_t)
        self.last_logits = logits_t
        dist = torch.distributions.Categorical(logits=logits_t, validate_args=False)
        a_t = dist.sample()
        lp_t = dist.log_prob(a_t)
        if explore is not None:
            a_t, lp_t, self.explore_w = explore(logits_t, dist, a_t, lp_t)
        else:
            self.explore_w = None
        return (
            a_t.numpy().astype(np.int32),
            lp_t.numpy().astype(np.float32),
            np.array(v_m, dtype=np.float32),
        )

    def infer_bootstrap(
        self,
        obs: dict[str, np.ndarray],
        *,
        max_rows: int,
        aux: bool = False,
    ) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
        xm = obs_to_mlx(obs, max_rows=max_rows, static=self.static, bucket=True, buffers=self.model.input_buffers)
        if aux:
            _, v_m, h_m = self._infer_aux(xm, self._eff_res)
            win_b = mx.sigmoid(h_m["win_logit"])
            cmb_b = mx.sigmoid(h_m["combat_logit"])
            mx.eval(v_m, win_b, cmb_b)
            return np.array(v_m, dtype=np.float32), np.array(win_b, dtype=np.float32), np.array(cmb_b, dtype=np.float32)
        _, v_m = self._infer_plain(xm, self._eff_res)
        mx.eval(v_m)
        return np.array(v_m, dtype=np.float32), None, None

    # ------------------------------------------------------------------ PPO & Critic warmup updates

    def _format_stats_row(self, st_np: np.ndarray, gn_val: float) -> np.ndarray:
        """Insert `grad_norm` at index 6 to match `ppo.stat_names` layout exactly."""
        split = (self.dual_clip > 0.0) or self.aux or (self.push > 0.0) or self.kick_on
        if split:
            return np.concatenate([st_np[:6], np.array([gn_val], dtype=np.float32), st_np[6:]])
        return np.concatenate([st_np, np.array([gn_val], dtype=np.float32)])

    def run_ppo_minibatches(
        self,
        store: RolloutStoreMLX,
        mbs: list[np.ndarray],
        actions_flat: np.ndarray,
        logp_flat: np.ndarray,
        adv_flat: np.ndarray,
        ret_flat: np.ndarray,
        val_flat: np.ndarray,
        aux_flats: tuple[np.ndarray, ...],
        *,
        critic_only: bool = False,
    ) -> np.ndarray | None:
        if not mbs:
            return None
        rows_out = []
        ent_c = mx.array(self.ent_coef, dtype=mx.float32)
        z_dummy = mx.zeros((1,), dtype=mx.float32)

        if critic_only:
            self._ensure_critic_compiled()
            self._freeze_non_critic()
            try:
                for mb in mbs:
                    xb = store.batch_mlx(mb, static=self.static, bucket=True)
                    vret = mx.array(ret_flat[mb])
                    if self.aux and aux_flats:
                        wy = mx.array(aux_flats[0][mb])
                        wm = mx.array(aux_flats[1][mb])
                        cy = mx.array(aux_flats[2][mb])
                        cm = mx.array(aux_flats[3][mb])
                    else:
                        wy = wm = cy = cm = z_dummy
                    st, gn = self._critic_step_fn(xb, vret, wy, wm, cy, cm)
                    mx.eval(st, gn, self._critic_state)
                    st_np = np.array(st, dtype=np.float32)
                    # Insert dual_clip=0 slot if enabled to match stat_names order
                    if self.dual_clip > 0.0:
                        st_np = np.concatenate([st_np[:6], np.array([0.0], dtype=np.float32), st_np[6:]])
                    rows_out.append(self._format_stats_row(st_np, float(gn)))
            finally:
                self.model.unfreeze()
            return np.stack(rows_out, axis=0)

        for mb in mbs:
            xb = store.batch_mlx(mb, static=self.static, bucket=True)
            act = mx.array(actions_flat[mb].astype(np.int32))
            oldlp = mx.array(logp_flat[mb])
            madv = mx.array(adv_flat[mb])
            vret = mx.array(ret_flat[mb])
            vold = mx.array(val_flat[mb])
            if self.aux and aux_flats:
                wy = mx.array(aux_flats[0][mb])
                wm = mx.array(aux_flats[1][mb])
                cy = mx.array(aux_flats[2][mb])
                cm = mx.array(aux_flats[3][mb])
            else:
                wy = wm = cy = cm = z_dummy
            st, gn = self._ppo_step(xb, act, oldlp, madv, vret, vold, ent_c, wy, wm, cy, cm)
            mx.eval(st, gn, self._ppo_state)
            rows_out.append(self._format_stats_row(np.array(st, dtype=np.float32), float(gn)))
        return np.stack(rows_out, axis=0)

    # ------------------------------------------------------------------ Macro-MC Paired-GRPO in compiled MLX

    def _ensure_macro_mc_compiled(self, critic_only: bool) -> None:
        model = self.model
        bf16 = self.bf16
        max_gn = self.max_grad_norm

        if critic_only:
            if self._mc_step_critic is not None:
                return
            self._ensure_critic_compiled()
            self._freeze_non_critic()
            try:
                def _mc_crit_loss(m, xb, g_true, won, w_cal, aux_w):
                    if m.aux_heads:
                        _, v, heads = m(xb, aux=True, bf16=bf16)
                    else:
                        _, v = m(xb, aux=False, bf16=bf16)
                        heads = None
                    vl = (w_cal * _smooth_l1(v, g_true, beta=1.0)).mean()
                    loss = vl
                    wl = mx.array(0.0, dtype=mx.float32)
                    if heads is not None:
                        wl = (w_cal * _bce_with_logits(heads["win_logit"], won)).mean()
                        loss = loss + aux_w * wl
                    return loss, (vl, wl, v.mean())

                vg = nn.value_and_grad(model, _mc_crit_loss)
                st = [model.state, self.opt_critic.state]

                @functools.partial(mx.compile, inputs=st, outputs=st)
                def _step(xb, g_true, won, w_cal, aux_w):
                    (loss, aux_o), grads = vg(model, xb, g_true, won, w_cal, aux_w)
                    grads, _ = optim.clip_grad_norm(grads, max_norm=max_gn)
                    self.opt_critic.update(model, grads)
                    return loss, aux_o[0], aux_o[1], aux_o[2]

                self._mc_step_critic = _step
                self._mc_crit_state = st
            finally:
                model.unfreeze()
            return

        if self._mc_step_plain is not None:
            return

        def _combat_kl(m, c_xb, c_rp, c_rlp):
            c_lg, _ = m(c_xb, aux=False, bf16=bf16)
            c_lp = _log_softmax(c_lg)
            pos = c_rp > 1e-12
            return mx.where(pos, c_rp * (c_rlp - c_lp), 0.0).sum(axis=-1).mean()

        def _mc_core(m, xb, act, old_lp, g_true, adv_eff, won, is_strat, pg_mask_w, w_cal,
                     mc_clip, dual_clip, mc_vf_w, mc_ent_base, macro_ent_on, logit_l2_w, aux_w):
            if m.aux_heads:
                logits, v, heads = m(xb, aux=True, bf16=bf16)
            else:
                logits, v = m(xb, aux=False, bf16=bf16)
                heads = None
            lp_all = _log_softmax(logits)
            new_lp = mx.take_along_axis(lp_all, act[:, None], axis=1).squeeze(1)
            ent_per = -(mx.exp(lp_all) * mx.maximum(lp_all, -1e4)).sum(axis=-1)
            strat_den = is_strat.sum()
            ent = mx.where(strat_den > 0.5, (ent_per * is_strat).sum() / mx.maximum(strat_den, 1.0), ent_per.mean())

            legal_m = logits > -1e8
            legal_f = legal_m.astype(mx.float32)
            n_leg = mx.maximum(legal_f.sum(axis=-1, keepdims=True), 1.0)
            lg_zero = mx.where(legal_m, logits, 0.0)
            lg_mean = lg_zero.sum(axis=-1, keepdims=True) / n_leg
            lg_c = mx.where(legal_m, lg_zero - lg_mean, 0.0)
            lg_ex = nn.relu(mx.abs(lg_c) - 5.0)
            row_l2 = (lg_ex * lg_ex).sum(axis=-1) / n_leg.squeeze(-1)
            logit_l2_loss = mx.where(strat_den > 0.5, (row_l2 * is_strat).sum() / mx.maximum(strat_den, 1.0), row_l2.mean())

            lg_hi = mx.max(mx.where(legal_m, logits, -1e9), axis=-1)
            lg_lo = mx.min(mx.where(legal_m, logits, 1e9), axis=-1)
            row_spr = mx.maximum(lg_hi - lg_lo, 0.0)
            lg_spr = mx.where(strat_den > 0.5, (row_spr * is_strat).sum() / mx.maximum(strat_den, 1.0), row_spr.mean())

            vl = (w_cal * _smooth_l1(v, g_true, beta=1.0)).mean()
            logr = mx.clip(new_lp - old_lp, -2.5, 2.5)
            ratio = mx.exp(logr)
            s1 = ratio * adv_eff
            s2 = mx.clip(ratio, 1.0 - mc_clip, 1.0 + mc_clip) * adv_eff
            surr = mx.minimum(s1, s2)
            surr = mx.where((dual_clip > 1.0) & (adv_eff < 0.0), mx.maximum(surr, dual_clip * adv_eff), surr)
            cal_den = (is_strat * w_cal).sum()
            pg_loss = mx.where(cal_den > 1e-6, -(surr * pg_mask_w).sum() / mx.maximum(cal_den, 1e-6), mx.array(0.0, dtype=mx.float32))

            ent_reg = mx.where(macro_ent_on > 0.5, mx.clip((0.26 - mx.stop_gradient(ent)) / 0.12, 0.0, 1.0), 1.0)
            mc_ent_w = mc_ent_base * ent_reg
            loss = pg_loss + mc_vf_w * vl - mc_ent_w * ent + logit_l2_w * logit_l2_loss
            wl = mx.array(0.0, dtype=mx.float32)
            if heads is not None:
                wl = (w_cal * _bce_with_logits(heads["win_logit"], won)).mean()
                loss = loss + aux_w * wl
            kl = ((ratio - 1.0) - logr).mean()
            return loss, mx.stack([pg_loss, vl, wl, kl, v.mean(), ent, lg_spr])

        def _mc_with_anchor(m, xb, act, old_lp, g_true, adv_eff, won, is_strat, pg_mask_w, w_cal,
                            mc_clip, dual_clip, mc_vf_w, mc_ent_base, macro_ent_on, logit_l2_w, aux_w,
                            c_xb, c_rp, c_rlp, c_beta):
            loss, metrics = _mc_core(
                m, xb, act, old_lp, g_true, adv_eff, won, is_strat, pg_mask_w, w_cal,
                mc_clip, dual_clip, mc_vf_w, mc_ent_base, macro_ent_on, logit_l2_w, aux_w,
            )
            loss = loss + c_beta * _combat_kl(m, c_xb, c_rp, c_rlp)
            return loss, metrics

        aux_state = [model.state, self.opt_aux.state]
        vg_plain = nn.value_and_grad(model, _mc_core)
        vg_anc = nn.value_and_grad(model, _mc_with_anchor)
        vg_fix = nn.value_and_grad(model, lambda m, c_xb, c_rp, c_rlp, beta: beta * _combat_kl(m, c_xb, c_rp, c_rlp))

        @functools.partial(mx.compile, inputs=aux_state, outputs=aux_state)
        def _step_plain(*a):
            (loss, met), grads = vg_plain(model, *a)
            grads, _ = optim.clip_grad_norm(grads, max_norm=max_gn)
            self.opt_aux.update(model, grads)
            return loss, met

        @functools.partial(mx.compile, inputs=aux_state, outputs=aux_state)
        def _step_anc(*a):
            (loss, met), grads = vg_anc(model, *a)
            grads, _ = optim.clip_grad_norm(grads, max_norm=max_gn)
            self.opt_aux.update(model, grads)
            return loss, met

        @functools.partial(mx.compile, inputs=model.state)
        def _ckl_eval(c_xb, c_rp, c_rlp):
            return _combat_kl(model, c_xb, c_rp, c_rlp)

        @functools.partial(mx.compile, inputs=aux_state, outputs=aux_state)
        def _ckl_fix(c_xb, c_rp, c_rlp, beta):
            loss, grads = vg_fix(model, c_xb, c_rp, c_rlp, beta)
            grads, _ = optim.clip_grad_norm(grads, max_norm=max_gn)
            self.opt_aux.update(model, grads)
            return loss

        self._mc_step_plain = _step_plain
        self._mc_step_anchor = _step_anc
        self._mc_ckl_eval = _ckl_eval
        self._mc_ckl_fix = _ckl_fix
        self._mc_aux_state = aux_state

    def macro_mc_step(
        self,
        macro_mc,
        store: RolloutStoreMLX,
        comb_branch: np.ndarray | None,
        rng: np.random.Generator,
        *,
        lr_scale: float,
        macro_ent_coef: float = 0.0,
        max_batch: int = 1024,
        max_steps: int = 2,
        min_batch: int = 128,
        combat_kl_beta: float = 0.0,
        discovery_is_floor: float = 0.0,
        macro_logit_l2: float = 0.0,
        critic_only: bool = False,
    ) -> dict[str, float] | None:
        """Full Fool v13.2/v13.3 Macro-MC update executed natively in compiled MLX."""
        macro_mc._upd_idx += 1
        macro_mc._card_offered *= 0.992
        macro_mc._card_picked *= 0.992
        if macro_mc.group_size > 1:
            macro_mc._flush_aged_groups()
        if lr_scale <= 0.0 or len(macro_mc.ready) < min_batch:
            return None

        items = list(macro_mc.ready)
        macro_mc.ready.clear()
        ep_cnt = macro_mc._ep_done_window
        win_cnt = macro_mc._ep_wins_window
        grp_cnt = macro_mc._grpo_groups_window
        mix_cnt = macro_mc._grpo_mixed_window
        spread_mean = (macro_mc._grpo_spread_sum / float(grp_cnt)) if grp_cnt > 0 else 0.0
        c0_sk_tot = macro_mc._c0_card_pick + macro_mc._c0_card_skip
        c0_skip_rate = (macro_mc._c0_card_skip / float(c0_sk_tot)) if c0_sk_tot > 0 else float("nan")
        c0_rs_tot = macro_mc._c0_rest_smith + macro_mc._c0_rest_heal
        c0_smith_rate = (macro_mc._c0_rest_smith / float(c0_rs_tot)) if c0_rs_tot > 0 else float("nan")
        macro_mc._ep_done_window = 0
        macro_mc._ep_wins_window = 0
        macro_mc._grpo_groups_window = 0
        macro_mc._grpo_mixed_window = 0
        macro_mc._grpo_spread_sum = 0.0
        macro_mc._c0_card_pick = 0
        macro_mc._c0_card_skip = 0
        macro_mc._c0_rest_smith = 0
        macro_mc._c0_rest_heal = 0

        all_adv = np.array([r.adv_mc for r in items], dtype=np.float32)
        adv_mean = float(all_adv.mean())
        adv_std = max(float(all_adv.std()), 1e-6)

        cap = min(len(items), int(max_batch) * max(1, int(max_steps)))
        win_idxs = [idx for idx, r in enumerate(items) if r.won > 0.5]
        loss_idxs = [idx for idx, r in enumerate(items) if r.won <= 0.5]
        p_win_pop = len(win_idxs) / max(1.0, float(len(items)))
        win_frac_cap = max(0.25, min(0.60, p_win_pop + 0.10))
        win_cap = max(1, int(round(cap * win_frac_cap)))
        win_sel = [win_idxs[int(i)] for i in np.random.permutation(len(win_idxs))[:win_cap]] if len(win_idxs) > win_cap else list(win_idxs)
        rem_cap = max(0, cap - len(win_sel))
        loss_sel = [loss_idxs[int(i)] for i in np.random.permutation(len(loss_idxs))[:rem_cap]] if len(loss_idxs) > rem_cap else list(loss_idxs)
        comb = win_sel + loss_sel
        np.random.shuffle(comb)
        n_all, n_sel = float(len(items)), float(len(comb))
        w_win_val = (len(win_idxs) / n_all) / max(1e-6, len(win_sel) / n_sel) if win_sel else 1.0
        w_loss_val = (len(loss_idxs) / n_all) / max(1e-6, len(loss_sel) / n_sel) if loss_sel else 1.0
        sel = [items[i] for i in comb]
        chunks = [sel[k : k + int(max_batch)] for k in range(0, len(sel), int(max_batch)) if len(sel[k : k + int(max_batch)]) >= min_batch]
        if not chunks:
            return None

        self._ensure_macro_mc_compiled(critic_only=critic_only)

        # Build combat-KL anchor once before macro updates (if enabled)
        use_c_anchor = (not critic_only) and (comb_branch is not None) and (float(combat_kl_beta) > 0.0)
        c_xb_all = c_rp_all = c_rlp_all = None
        if use_c_anchor:
            c_all = np.flatnonzero(comb_branch.reshape(-1))
            if len(c_all) >= 64:
                c_take = min(512, len(c_all))
                c_idx = np.sort(rng.choice(c_all, size=c_take, replace=False))
                c_xb_all = store.batch_mlx(c_idx, static=self.static, bucket=True)
                self.refresh_eff_cache()
                c_lg, _ = self._infer_plain(c_xb_all, self._eff_res)
                c_rlp_all = _log_softmax(c_lg)
                c_rp_all = mx.exp(c_rlp_all)
                mx.eval(c_rp_all, c_rlp_all)
            else:
                use_c_anchor = False

        def _stack_batch_mlx(batch) -> dict[str, mx.array]:
            c_raw = max(1, min(macro_mc.max_rows, max(int(r.obs["cand_n"]) for r in batch)))
            c_w = bucket_width(c_raw, macro_mc.max_rows, BUCKET_CAND)
            has_gi = "global_i" in macro_mc.buffers
            p_raw = max(1, min(macro_mc.max_rows, max(int(r.obs["global_i"][macro_mc._prompt_col]) for r in batch))) if (has_gi and macro_mc._prompt_col >= 0) else macro_mc.max_rows
            p_w = bucket_width(p_raw, macro_mc.max_rows, BUCKET_PROMPT)
            d_raw = max(1, max(int(r.obs["global_i"][macro_mc._deck_col]) for r in batch)) if (has_gi and macro_mc._deck_col >= 0) else 96
            r_raw = max(1, max(int(r.obs["global_i"][macro_mc._relic_col]) for r in batch)) if (has_gi and macro_mc._relic_col >= 0) else 32
            xb: dict[str, mx.array] = {}
            for k in macro_mc.buffers:
                st = np.stack([r.obs[k] for r in batch], axis=0)
                if k == "cand":
                    st = st[:, :c_w] if st.shape[1] >= c_w else np.pad(st, ((0, 0), (0, c_w - st.shape[1]), (0, 0)))
                elif k == "prompt_options":
                    st = st[:, :p_w] if st.shape[1] >= p_w else np.pad(st, ((0, 0), (0, p_w - st.shape[1]), (0, 0)))
                elif k == "deck":
                    d_w = bucket_width(d_raw, st.shape[1], BUCKET_DECK)
                    if not (d_raw == 1 and bool((st[:, 1:, 0] != 0).any())):
                        st = st[:, :d_w]
                elif k == "relics":
                    r_w = bucket_width(r_raw, st.shape[1], BUCKET_RELIC)
                    if not (r_raw == 1 and bool((st[:, 1:, 0] != 0).any())):
                        st = st[:, :r_w]
                if st.dtype == np.uint8:
                    st = st.astype(np.int32)
                xb[k] = mx.array(np.ascontiguousarray(st))
            return xb

        aux_w = mx.array(max(self.aux_coef, 0.15) if self.aux else 0.0, dtype=mx.float32)
        mc_clip = mx.array(min(self.clip, 0.15), dtype=mx.float32)
        dual_c = mx.array(self.dual_clip, dtype=mx.float32)
        mc_vf_w = mx.array(min(self.vf_coef, 0.15), dtype=mx.float32)
        mc_ent_base = mx.array(max(float(macro_ent_coef), self.ent_coef), dtype=mx.float32)
        macro_ent_on = mx.array(1.0 if float(macro_ent_coef) > 0.0 else 0.0, dtype=mx.float32)
        l2_w = mx.array(float(macro_logit_l2), dtype=mx.float32)
        c_beta = mx.array(float(combat_kl_beta), dtype=mx.float32)

        pg_sum = vl_sum = wb_sum = kl_sum = g_sum = v_sum = wf_sum = ment_sum = lg_spr_sum = 0.0
        disc_pos_tot = 0
        combat_kl_after = float("nan")
        n_tot = n_done = 0

        orig_lr = self.lr_now
        try:
            if critic_only:
                self.opt_critic.learning_rate = self.critic_lr * float(lr_scale)
                self._freeze_non_critic()
            else:
                self._set_aux_lr(orig_lr * float(lr_scale))

            for batch in chunks:
                xb = _stack_batch_mlx(batch)
                act_np = np.array([r.act for r in batch], dtype=np.int32)
                old_np = np.array([r.old_logp for r in batch], dtype=np.float32)
                beh_np = np.array([r.beh_logp for r in batch], dtype=np.float32)
                g_np = np.array([r.g_true for r in batch], dtype=np.float32)
                adv_raw = np.array([r.adv_mc for r in batch], dtype=np.float32)
                won_np = np.array([r.won for r in batch], dtype=np.float32)
                strat_np = np.array([1.0 if r.is_strategic else 0.0 for r in batch], dtype=np.float32)
                pgw_np = np.array([r.pg_weight for r in batch], dtype=np.float32)
                wcal_np = np.where(won_np > 0.5, w_win_val, w_loss_val).astype(np.float32)

                adv = (adv_raw - adv_mean) / adv_std
                w_is = np.exp(np.clip(old_np - beh_np, -20.0, 0.0)).astype(np.float32)
                if float(discovery_is_floor) > 0.0:
                    w_is = np.maximum(w_is, float(discovery_is_floor))
                adv_eff = adv * w_is
                pg_mask_w = pgw_np * strat_np * wcal_np
                pg_w_sum = float(pg_mask_w.sum())
                if pg_w_sum > 1e-6:
                    adv_eff = adv_eff - float((adv_eff * pg_mask_w).sum()) / pg_w_sum
                else:
                    adv_eff = adv_eff - float(adv_eff.mean())

                disc_pos_tot += int(((adv > 0.0) & (old_np < -3.0) & (strat_np > 0.5)).sum())

                if critic_only:
                    loss_m, vl_m, wb_m, vmean_m = self._mc_step_critic(
                        xb, mx.array(g_np), mx.array(won_np), mx.array(wcal_np), aux_w
                    )
                    mx.eval(loss_m, vl_m, wb_m, vmean_m, self._mc_crit_state)
                    if not math.isfinite(float(loss_m)):
                        continue
                    pg_v, vl_v, wb_v, kl_v, vm_v, ment_v, spr_v = 0.0, float(vl_m), float(wb_m), 0.0, float(vmean_m), 0.0, 0.0
                else:
                    args_mc = (
                        xb, mx.array(act_np), mx.array(old_np), mx.array(g_np), mx.array(adv_eff.astype(np.float32)),
                        mx.array(won_np), mx.array(strat_np), mx.array(pg_mask_w.astype(np.float32)), mx.array(wcal_np),
                        mc_clip, dual_c, mc_vf_w, mc_ent_base, macro_ent_on, l2_w, aux_w,
                    )
                    if use_c_anchor:
                        loss_m, met = self._mc_step_anchor(*args_mc, c_xb_all, c_rp_all, c_rlp_all, c_beta)
                    else:
                        loss_m, met = self._mc_step_plain(*args_mc)
                    mx.eval(loss_m, met, self._mc_aux_state)
                    if not math.isfinite(float(loss_m)):
                        continue
                    pg_v, vl_v, wb_v, kl_v, vm_v, ment_v, spr_v = [float(x) for x in np.array(met, dtype=np.float32)]

                n_tot += len(batch)
                n_done += 1
                pg_sum += pg_v
                vl_sum += vl_v
                wb_sum += wb_v
                kl_sum += kl_v
                g_sum += float(g_np.mean())
                v_sum += vm_v
                wf_sum += float(won_np.mean())
                ment_sum += ment_v
                lg_spr_sum += spr_v

            if use_c_anchor and n_done > 0:
                ckl_m = self._mc_ckl_eval(c_xb_all, c_rp_all, c_rlp_all)
                mx.eval(ckl_m)
                ckl_now = float(ckl_m)
                if math.isfinite(ckl_now) and ckl_now > 0.0010:
                    fl = self._mc_ckl_fix(c_xb_all, c_rp_all, c_rlp_all, c_beta)
                    mx.eval(fl, self._mc_aux_state)
                    ckl_m2 = self._mc_ckl_eval(c_xb_all, c_rp_all, c_rlp_all)
                    mx.eval(ckl_m2)
                    ckl_now = float(ckl_m2)
                combat_kl_after = ckl_now
        finally:
            if critic_only:
                self.model.unfreeze()
                self.opt_critic.learning_rate = self.critic_lr
            else:
                self._set_aux_lr(orig_lr)

        if n_done == 0:
            return None
        inv = 1.0 / float(n_done)
        ment_cur = ment_sum * inv
        macro_mc.last_ment = 0.7 * macro_mc.last_ment + 0.3 * ment_cur
        off_seen = macro_mc._card_offered >= 5.0
        dead_cnt = int(np.sum(off_seen & ((macro_mc._card_picked / np.maximum(1.0, macro_mc._card_offered)) < 0.02)))
        return {
            "n": float(n_tot),
            "eps": float(ep_cnt),
            "wins": float(win_cnt),
            "groups": float(grp_cnt),
            "mixed": float(mix_cnt),
            "spread": float(spread_mean),
            "pg": pg_sum * inv,
            "vl": vl_sum * inv,
            "wb": wb_sum * inv,
            "kl": kl_sum * inv,
            "g_mean": g_sum * inv,
            "v_mean": v_sum * inv,
            "win_frac": wf_sum * inv,
            "ment": ment_cur,
            "combat_kl": combat_kl_after,
            "c0_skip": c0_skip_rate,
            "c0_smith": c0_smith_rate,
            "dead_cards": float(dead_cnt),
            "logit_spread": lg_spr_sum * inv,
            "disc_pos": float(disc_pos_tot),
        }

    # ------------------------------------------------------------------ Null-Space EI Distillation in MLX

    def _ensure_ei_compiled(self) -> None:
        if self._ei_step_plain is not None:
            return
        model = self.model
        bf16 = self.bf16
        max_gn = self.max_grad_norm

        def _imitation(m, xb, target, weight):
            logits, _ = m(xb, aux=False, bf16=bf16)
            lp = _log_softmax(logits)
            tgt = _pad_last_axis(target, lp.shape[-1], 0.0)
            terms = tgt * (mx.log(mx.maximum(tgt, 1e-30)) - lp)
            per = mx.where(tgt > 0.0, terms, 0.0).sum(axis=-1)
            return (per * weight).mean()

        def _anc_kl(m, a_xb, a_rp, a_rlp):
            a_lg, _ = m(a_xb, aux=False, bf16=bf16)
            a_lp = _log_softmax(a_lg)
            pos = a_rp > 1e-12
            return mx.where(pos, a_rp * (a_rlp - a_lp), 0.0).sum(axis=-1).mean()

        aux_state = [model.state, self.opt_aux.state]
        vg_plain = nn.value_and_grad(model, _imitation)
        vg_anc = nn.value_and_grad(model, lambda m, xb, tgt, w, axb, arp, arlp, beta: (_imitation(m, xb, tgt, w) + beta * _anc_kl(m, axb, arp, arlp), _imitation(m, xb, tgt, w)))
        vg_fix = nn.value_and_grad(model, lambda m, axb, arp, arlp, beta: beta * _anc_kl(m, axb, arp, arlp))

        @functools.partial(mx.compile, inputs=aux_state, outputs=aux_state)
        def _step_p(xb, tgt, w):
            loss, grads = vg_plain(model, xb, tgt, w)
            grads, _ = optim.clip_grad_norm(grads, max_norm=max_gn)
            self.opt_aux.update(model, grads)
            return loss

        @functools.partial(mx.compile, inputs=aux_state, outputs=aux_state)
        def _step_a(xb, tgt, w, axb, arp, arlp, beta):
            (tot, l_im), grads = vg_anc(model, xb, tgt, w, axb, arp, arlp, beta)
            grads, _ = optim.clip_grad_norm(grads, max_norm=max_gn)
            self.opt_aux.update(model, grads)
            return tot, l_im

        @functools.partial(mx.compile, inputs=model.state)
        def _eval_kl(axb, arp, arlp):
            return _anc_kl(model, axb, arp, arlp)

        @functools.partial(mx.compile, inputs=aux_state, outputs=aux_state)
        def _fix_kl(axb, arp, arlp, beta):
            loss, grads = vg_fix(model, axb, arp, arlp, beta)
            grads, _ = optim.clip_grad_norm(grads, max_norm=max_gn)
            self.opt_aux.update(model, grads)
            return loss

        self._ei_step_plain = _step_p
        self._ei_step_anchor = _step_a
        self._ei_ckl_eval = _eval_kl
        self._ei_ckl_fix = _fix_kl
        self._ei_aux_state = aux_state

    def ei_nullspace_step(
        self,
        ei,
        ei_plan: dict,
        store: RolloutStoreMLX,
        non_boss_branch: np.ndarray | None,
        rng: np.random.Generator,
        *,
        ei_ns_beta: float,
    ) -> float:
        """Compiled MLX Null-Space Boss FightSearch EI distillation (mirrors ppo.py:3606-3669)."""
        if not ei_plan or ei.coef <= 0.0:
            return float("nan")
        self._ensure_ei_compiled()
        a_xb = a_rp = a_rlp = None
        if non_boss_branch is not None and ei_ns_beta > 0.0:
            nb_all = np.flatnonzero(non_boss_branch.reshape(-1))
            if len(nb_all) >= 64:
                nb_idx = np.sort(rng.choice(nb_all, size=min(512, len(nb_all)), replace=False))
                a_xb = store.batch_mlx(nb_idx, static=self.static, bucket=True)
                self.refresh_eff_cache()
                a_lg, _ = self._infer_plain(a_xb, self._eff_res)
                a_rlp = _log_softmax(a_lg)
                a_rp = mx.exp(a_rlp)
                mx.eval(a_rp, a_rlp)

        ei_lr_s = min(0.35, max(0.10, float(ei.coef) * 1.2))
        orig_lr = self.lr_now
        beta_m = mx.array(float(ei_ns_beta), dtype=mx.float32)
        n_steps = 0
        ckl_ei = float("nan")
        try:
            self._set_aux_lr(orig_lr * ei_lr_s)
            for k_ei in sorted(ei_plan)[:3]:
                ids_ei = ei_plan[k_ei]
                t0 = time.monotonic()
                eb = ei.learn_batch(ids_ei)
                obs_np = {k: v.detach().cpu().numpy() for k, v in eb["obs"].items()}
                xb = obs_to_mlx(obs_np, max_rows=self.cfg.max_rows, static=self.static, bucket=True, buffers=self.model.input_buffers)
                tgt = mx.array(eb["target"].detach().cpu().float().numpy())
                wt = mx.array(eb["weight"].detach().cpu().float().numpy())
                if a_xb is not None:
                    l_tot, l_im = self._ei_step_anchor(xb, tgt, wt, a_xb, a_rp, a_rlp, beta_m)
                    mx.eval(l_tot, l_im, self._ei_aux_state)
                    l_val = float(l_im)
                else:
                    l_im = self._ei_step_plain(xb, tgt, wt)
                    mx.eval(l_im, self._ei_aux_state)
                    l_val = float(l_im)
                n_steps += 1
                ei.learned(ids_ei, l_val, time.monotonic() - t0, {})

            if a_xb is not None and n_steps > 0:
                c_m = self._ei_ckl_eval(a_xb, a_rp, a_rlp)
                mx.eval(c_m)
                ckl_ei = float(c_m)
                if math.isfinite(ckl_ei) and ckl_ei > 0.0005:
                    fl = self._ei_ckl_fix(a_xb, a_rp, a_rlp, beta_m)
                    mx.eval(fl, self._ei_aux_state)
                    c_m2 = self._ei_ckl_eval(a_xb, a_rp, a_rlp)
                    mx.eval(c_m2)
                    ckl_ei = float(c_m2)
        finally:
            self._set_aux_lr(orig_lr)
        return ckl_ei


def make_mlx_eval_runner(pt_model, *, bf16: bool = False):
    """Build a compiled MLX inference wrapper from any `TorchPolicy` for fast protocol evaluation (`evaluate.py`).

    Defaults to `bf16=False` (exact fp32 logits/argmax parity with PyTorch CPU while running ~2-2.5x faster on M5 Pro!).
    """
    configure_mlx_memory(log=None)
    mlx_model = build_mlx_policy_from_torch(pt_model)
    eff_res = mlx_model.compute_effect_residuals(bf16=bf16) if mlx_model._inputs_effects else {}
    if eff_res:
        mx.eval(eff_res)

    @functools.partial(mx.compile, inputs=mlx_model.state)
    def _fwd_plain(x_in, er):
        return mlx_model(x_in, aux=False, eff_res=er, bf16=bf16)

    @functools.partial(mx.compile, inputs=mlx_model.state)
    def _fwd_aux(x_in, er):
        return mlx_model(x_in, aux=True, eff_res=er, bf16=bf16)

    def run(obs: dict[str, np.ndarray], *, aux: bool = False):
        xm = obs_to_mlx(obs, max_rows=None, static=False, bucket=True, buffers=mlx_model.input_buffers)
        if aux:
            lg, v, h = _fwd_aux(xm, eff_res)
            mx.eval(lg, v, h["win_logit"], h["combat_logit"])
            return (
                torch.from_numpy(np.array(lg, dtype=np.float32, copy=True)),
                torch.from_numpy(np.array(v, dtype=np.float32, copy=True)),
                {
                    "win_logit": torch.from_numpy(np.array(h["win_logit"], dtype=np.float32, copy=True)),
                    "combat_logit": torch.from_numpy(np.array(h["combat_logit"], dtype=np.float32, copy=True)),
                },
            )
        lg, v = _fwd_plain(xm, eff_res)
        mx.eval(lg, v)
        return (
            torch.from_numpy(np.array(lg, dtype=np.float32, copy=True)),
            torch.from_numpy(np.array(v, dtype=np.float32, copy=True)),
        )

    return run, mlx_model
