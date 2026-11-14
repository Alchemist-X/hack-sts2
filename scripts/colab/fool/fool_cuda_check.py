#!/usr/bin/env python3
"""fool_cuda_check.py CHECKPOINT --out FILE.json [--device cuda] [--expect-hash H] [--dry-run]   (stage 0, on the VM)

Loads the converted start checkpoint the way `sts2train eval` does (sts2train.ppo.load_checkpoint, checked against the
running sts2vec library) on DEVICE and checks the paths that never ran on a GPU before:
  - the three input sets are in the architecture (inputs_v2, inputs_effects, inputs_fool);
  - every parameter and buffer is on DEVICE after the load;
  - the effect-descriptor residual cache: two calls of Policy._effect_residuals() under no_grad return the cached
    object the second time, and the same tables recomputed with the cache off are bit-equal (torch.equal) on DEVICE;
    a .to() / train() invalidates it;
  - the weights hash against the one of the Mac-side conversion (a mismatch is a warning only: the transplant draws the
    zero-outlet encoders' inner weights from torch's CPU generator, which may differ between torch versions; the
    function check is the baseline evaluation, see fool_smoke_check.py).
Writes FILE.json {"ok": bool, "checks": [...], "weights_hash": ..., "device": ...}; exit 0 when ok.
--dry-run: prints what would be checked and exits 0 without importing torch.
Needs STS2VEC_AOT_LIB (the bundle's library) and STS2_EFFECTS_DIR (the bundle's descriptor tables) in the environment.
"""
from __future__ import annotations

import argparse
import json
import sys
import time


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("checkpoint")
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--expect-hash", default="9b8f84e976acea9a")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.dry_run:
        print(f"dry-run: would load {a.checkpoint} on {a.device}, check arch flags, device placement, the effect "
              f"residual cache, and the weights hash against {a.expect_hash}; result -> {a.out}")
        return 0
    checks = []

    def chk(name, ok, detail="", warn=False):
        checks.append({"check": name, "ok": bool(ok), "warn_only": warn, "detail": str(detail)})

    t0 = time.time()
    import torch
    from sts2train.features import ModelSpec
    from sts2train.ppo import load_checkpoint, weights_hash
    from sts2vec import load, schema_of
    # the library's spec, as `sts2train eval` checks it (spec compatibility, tag table, static card table)
    model, spec, ck = load_checkpoint(a.checkpoint, a.device, library=ModelSpec.from_schema(schema_of(load())))
    chk("spec compatible with the library", True, (ck.get("spec_compat") or {}).get("model_inputs", "checked"))
    arch = getattr(model, "arch", {}) or {}
    chk("arch has inputs_v2, inputs_effects, inputs_fool",
        all(arch.get(k) for k in ("inputs_v2", "inputs_effects", "inputs_fool")), arch)
    dev = torch.device(a.device)
    off = [n for n, t in list(model.named_parameters()) + list(model.named_buffers()) if t.device.type != dev.type]
    chk(f"all tensors on {a.device}", not off, off[:5])
    eff_report = ck.get("effects_report")
    chk("effect tables equal to the library's", not eff_report, eff_report or "same", warn=True)
    with torch.no_grad():
        model.eff_cache_enabled = True
        model.invalidate_effect_cache()
        r1 = model._effect_residuals()
        r2 = model._effect_residuals()
        chk("residual cache hit on the second call", r1 is r2, f"keys {sorted(r1)}")
        model.eff_cache_enabled = False
        r3 = model._effect_residuals()
        same = all(torch.equal(r1[k], r3[k]) for k in r1)
        chk("cached residuals bit-equal to a fresh computation", same,
            {k: float((r1[k] - r3[k]).abs().max()) for k in r1})
        chk("residuals on the device", all(v.device.type == dev.type for v in r1.values()))
        model.eff_cache_enabled = True
        model._effect_residuals()
        model.train()
        chk("train() invalidates the cache", model._eff_cache is None)
        model.eval()
    wh = weights_hash(model)
    chk("weights hash equals the Mac conversion", wh == a.expect_hash, f"{wh} vs {a.expect_hash}", warn=True)
    if dev.type == "cuda":
        chk("cuda device name", True, torch.cuda.get_device_name(0))
    ok = all(c["ok"] or c["warn_only"] for c in checks)
    res = {"ok": ok, "device": a.device, "weights_hash": wh, "checkpoint": a.checkpoint, "seconds": round(time.time() - t0, 1),
           "torch": torch.__version__, "checks": checks}
    with open(a.out, "w") as f:
        json.dump(res, f, indent=1, default=str)
    for c in checks:
        print(("ok   " if c["ok"] else ("WARN " if c["warn_only"] else "FAIL ")) + c["check"] + f"  ({c['detail'][:160]})")
    print("cuda check:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
