"""Bijective 1-to-1 PyTorch <-> Apple MLX checkpoint and state_dict bridge.

Guarantees:
  - Any PyTorch `Policy` checkpoint (.pt) loads cleanly into `PolicyMLX` with strict key/shape verification.
  - Exporting `PolicyMLX` back into a PyTorch `Policy` state_dict preserves exact parameter values,
    persistent effect/resolved buffers, and identical SHA-256 `weights_hash`.
  - Enables seamless switching between local M5 Pro MLX training and PyTorch CUDA/MPS/CPU eval/training/soup.
"""

from __future__ import annotations

import hashlib
import numpy as np
import torch
import mlx.core as mx
from mlx.utils import tree_flatten, tree_unflatten

from ..effects import EFFECT_KINDS
from ..features import ModelSpec
from ..model import Policy as TorchPolicy, arch_of
from .model_mlx import PolicyMLX


def build_mlx_policy_from_torch(pt_model: TorchPolicy) -> PolicyMLX:
    """Construct a `PolicyMLX` matching `pt_model`'s exact architecture and copy every weight & buffer."""
    mlx_model = PolicyMLX(pt_model.spec, **arch_of(pt_model.arch))
    mlx_model.set_mask_drop_potion(pt_model.mask_drop_potion)
    load_torch_state_dict_into_mlx(mlx_model, pt_model.state_dict())
    return mlx_model


_SEQ2_PREFIXES = ("state_mlp.", "value_head.", "win_head.", "combat_head.", "eff_enc.clause_mlp.", "eff_enc.item_mlp.")
_EXT_PREFIXES = ("eff_enc.clause_ext.", "eff_enc.item_ext.")


def mlx_key_to_torch(k: str) -> str:
    """Map an MLX parameter path (from `tree_flatten`) to its exact PyTorch `state_dict` key."""
    for pre in _SEQ2_PREFIXES:
        if k.startswith(pre):
            rest = k[len(pre) :]
            if rest.startswith("l0."):
                return pre + "0." + rest[3:]
            if rest.startswith("l2."):
                return pre + "2." + rest[3:]
    for pre in _EXT_PREFIXES:
        if k.startswith(pre):
            rest = k[len(pre) :]
            if rest.startswith("p"):
                return pre + rest[1:]
    return k


def load_torch_state_dict_into_mlx(mlx_model: PolicyMLX, torch_sd: dict[str, torch.Tensor]) -> None:
    """Strictly copy every trainable parameter and persistent effect buffer from PyTorch `state_dict` into `PolicyMLX`."""
    flat_mlx = dict(tree_flatten(mlx_model.parameters()))
    updates: list[tuple[str, mx.array]] = []
    mapped_torch_keys: set[str] = set()
    missing: list[str] = []
    bad_shape: list[str] = []

    for mk, cur in flat_mlx.items():
        tk = mlx_key_to_torch(mk)
        mapped_torch_keys.add(tk)
        if tk not in torch_sd:
            missing.append(tk)
            continue
        arr = torch_sd[tk].detach().cpu().float().numpy()
        if tuple(arr.shape) != tuple(cur.shape):
            bad_shape.append(f"{tk}: torch {arr.shape} vs mlx {cur.shape}")
            continue
        updates.append((mk, mx.array(arr, dtype=mx.float32)))

    # Verify no unexpected trainable keys in torch_sd (ignore persistent buffers eff_rows_*, eff_text_*, resolved.*)
    buf_prefixes = ("eff_rows_", "eff_text_", "resolved.")
    extra = sorted(k for k in torch_sd if k not in mapped_torch_keys and not k.startswith(buf_prefixes))
    if missing or bad_shape or extra:
        raise ValueError(
            f"PyTorch->MLX state_dict mismatch: missing={missing[:8]}, bad_shape={bad_shape[:6]}, extra={extra[:8]}"
        )

    mlx_model.update(tree_unflatten(updates))

    # Copy persistent effect descriptor buffers when present
    if mlx_model._inputs_effects:
        for kind in EFFECT_KINDS:
            rk, tk = f"eff_rows_{kind}", f"eff_text_{kind}"
            if rk in torch_sd:
                mlx_model._buf.eff_rows[kind] = mx.array(torch_sd[rk].detach().cpu().numpy(), dtype=mx.int32)
            if tk in torch_sd:
                mlx_model._buf.eff_text[kind] = mx.array(torch_sd[tk].detach().cpu().float().numpy(), dtype=mx.float32)

    mx.eval(mlx_model.parameters())


def export_mlx_to_torch_state_dict(
    mlx_model: PolicyMLX,
    template_sd: dict[str, torch.Tensor] | None = None,
) -> dict[str, torch.Tensor]:
    """Export `PolicyMLX` parameters (+ persistent buffers) into a standard PyTorch CPU `state_dict`.

    If `template_sd` is provided (e.g. from the companion `TorchPolicy` shell), key ordering & non-trainable
    `resolved.*` buffers match PyTorch's `state_dict()` identically (bit-identical `weights_hash`).
    """
    raw_flat = tree_flatten(mlx_model.parameters())
    mx.eval(*[v for _, v in raw_flat])
    flat = {mlx_key_to_torch(mk): v for mk, v in raw_flat}
    out: dict[str, torch.Tensor] = {}

    if template_sd is not None:
        for k, v in template_sd.items():
            if k in flat:
                out[k] = torch.from_numpy(np.array(flat[k], dtype=np.float32, copy=True)).to(v.dtype)
            elif k.startswith("eff_rows_") and mlx_model._inputs_effects:
                kind = k[len("eff_rows_") :]
                out[k] = torch.from_numpy(np.array(mlx_model._buf.eff_rows[kind], dtype=np.int32, copy=True))
            elif k.startswith("eff_text_") and mlx_model._inputs_effects:
                kind = k[len("eff_text_") :]
                out[k] = torch.from_numpy(np.array(mlx_model._buf.eff_text[kind], dtype=np.float32, copy=True))
            else:
                out[k] = v.detach().cpu().clone()
        return out

    for k, v in flat.items():
        out[k] = torch.from_numpy(np.array(v, dtype=np.float32, copy=True))
    if mlx_model._inputs_effects:
        for kind in EFFECT_KINDS:
            out[f"eff_rows_{kind}"] = torch.from_numpy(np.array(mlx_model._buf.eff_rows[kind], dtype=np.int32, copy=True))
            out[f"eff_text_{kind}"] = torch.from_numpy(np.array(mlx_model._buf.eff_text[kind], dtype=np.float32, copy=True))
    return out


def sync_mlx_to_torch(mlx_model: PolicyMLX, pt_model: TorchPolicy) -> None:
    """Copy current MLX parameters in-place into a CPU `TorchPolicy` (for checkpoint save / EMA / weights_hash)."""
    sd = export_mlx_to_torch_state_dict(mlx_model, template_sd=pt_model.state_dict())
    pt_model.load_state_dict(sd, strict=True)


def mlx_weights_hash(mlx_model: PolicyMLX, template_sd: dict[str, torch.Tensor] | None = None) -> str:
    """16-hex SHA-256 hash matching `sts2train.ppo.weights_hash` identically."""
    sd = export_mlx_to_torch_state_dict(mlx_model, template_sd=template_sd)
    h = hashlib.sha256()
    for k in sorted(sd):
        h.update(k.encode())
        h.update(sd[k].detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()[:16]
