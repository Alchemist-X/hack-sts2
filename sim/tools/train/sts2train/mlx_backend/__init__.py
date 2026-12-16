"""Apple Silicon MLX backend for sts2train (zero-copy unified memory + mx.compile Metal fusion).

100% checkpoint-compatible (.pt) with the PyTorch CPU/MPS/CUDA stack:
  - Resumes directly from any existing PyTorch checkpoint (including v13.x CandSynergyBlock checkpoints).
  - Saves standard PyTorch .pt checkpoints (with matching weights_hash) usable on CUDA/MPS/CPU eval & soup.
  - Enforces safe Metal cache/memory limits so macOS unified RAM is never exhausted.
"""

from __future__ import annotations

import os
import platform
import sys

_MLX_AVAILABLE: bool | None = None


def mlx_available() -> bool:
    """True when running on Apple Silicon macOS with `mlx` importable and a Metal GPU device available."""
    global _MLX_AVAILABLE
    if _MLX_AVAILABLE is not None:
        return _MLX_AVAILABLE
    if sys.platform != "darwin" or platform.machine() != "arm64":
        _MLX_AVAILABLE = False
        return False
    try:
        import mlx.core as mx  # noqa: F401
        _MLX_AVAILABLE = bool(mx.metal.is_available())
    except Exception:
        _MLX_AVAILABLE = False
    return _MLX_AVAILABLE


def configure_mlx_memory(log=print) -> dict:
    """Set safe MLX memory & Metal buffer cache limits on Apple Silicon unified memory.

    Respects optional env overrides:
      STS2_MLX_MEMORY_LIMIT_FRAC (default 0.65 of recommended working set, ~34-36 GiB on 64 GB Mac)
      STS2_MLX_CACHE_LIMIT_GB    (default 4.0 GiB — prevents allocator hoarding while keeping compiled buffers hot)
    """
    import mlx.core as mx

    info = mx.device_info() if hasattr(mx, "device_info") else mx.metal.device_info()
    total_bytes = int(info.get("memory_size", 0))
    rec_bytes = int(info.get("max_recommended_working_set_size", total_bytes))
    frac = float(os.environ.get("STS2_MLX_MEMORY_LIMIT_FRAC", "0.65"))
    frac = min(max(frac, 0.25), 0.85)
    mem_limit = int(rec_bytes * frac) if rec_bytes > 0 else 0
    cache_gb = float(os.environ.get("STS2_MLX_CACHE_LIMIT_GB", "4.0"))
    cache_limit = int(max(0.5, cache_gb) * (1024 ** 3))

    if mem_limit > 0 and hasattr(mx, "set_memory_limit"):
        mx.set_memory_limit(mem_limit)
    if hasattr(mx, "set_cache_limit"):
        mx.set_cache_limit(cache_limit)

    dev_name = str(info.get("device_name", "Apple-Silicon"))
    arch = str(info.get("architecture", ""))
    if log is not None:
        log(
            f"MLX device: {dev_name} ({arch}, {total_bytes / (1024 ** 3):.1f} GB RAM) | "
            f"mem_limit={mem_limit / (1024 ** 3):.1f} GB, cache_limit={cache_limit / (1024 ** 3):.1f} GB"
        )
    return {
        "device_name": dev_name,
        "architecture": arch,
        "total_gb": total_bytes / (1024 ** 3),
        "mem_limit_gb": mem_limit / (1024 ** 3),
        "cache_limit_gb": cache_limit / (1024 ** 3),
    }


def mlx_memory_stats() -> dict:
    """Active/peak/cache Metal memory in MiB (mirrors ppo.gpu_memory)."""
    if not mlx_available():
        return {}
    import mlx.core as mx
    mb = 1024.0 * 1024.0
    out = {}
    if hasattr(mx, "get_active_memory"):
        out["gpu_mem_alloc_mb"] = round(mx.get_active_memory() / mb, 1)
    if hasattr(mx, "get_cache_memory"):
        out["gpu_mem_reserved_mb"] = round((mx.get_active_memory() + mx.get_cache_memory()) / mb, 1)
    if hasattr(mx, "get_peak_memory"):
        out["gpu_mem_peak_mb"] = round(mx.get_peak_memory() / mb, 1)
    return out
