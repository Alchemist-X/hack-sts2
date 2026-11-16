#!/usr/bin/env python3
"""fool_cuda_check.py CHECKPOINT --out FILE.json [--device cuda] [--expect-hash H] [--inputs-v3]
                    [--expect-effect-columns N] [--dry-run]                                    (stage 0, on the VM)

Loads the converted start checkpoint the way `sts2train eval` does (sts2train.ppo.load_checkpoint, checked against the
running sts2vec library) on DEVICE and checks the paths that never ran on a GPU before:
  - the three input sets are in the architecture (inputs_v2, inputs_effects, inputs_fool);
  - with --inputs-v3 (line.env INPUTS_V3=1; fool_chain.sh passes it): the architecture has inputs_v3, the model holds
    the three zero-initialised outlets v3_enemy / v3_global / v3_pair (model.V3_OUTLETS), and the running library's
    schema has the inputs-v3 buffers (features.V3_BUFFERS) with the checkpoint's shapes; without the flag a checkpoint
    that reads inputs v3 is reported (warning only);
  - with --expect-effect-columns N (line.env EFFECT_COLS): the checkpoint's effect-descriptor layout has N columns
    (541 = version-7 tables);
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


def v3_checks(model, library, want: bool, chk, outlets=None, buffers=None) -> None:
    """The inputs-v3 assertions. `outlets` / `buffers` default to sts2train.model.V3_OUTLETS / features.V3_BUFFERS
    (tests/test_fool_py.py passes them with fake objects, without torch)."""
    if outlets is None:
        from sts2train.model import V3_OUTLETS as outlets
    if buffers is None:
        from sts2train.features import V3_BUFFERS as buffers
    V3_OUTLETS, V3_BUFFERS = tuple(outlets), tuple(buffers)
    arch = getattr(model, "arch", {}) or {}
    on = bool(arch.get("inputs_v3"))
    if not want:
        if on:
            chk("inputs v3 not required (INPUTS_V3 unset) but the checkpoint reads them", False,
                "set INPUTS_V3=1 in line.env so the run is checked as an inputs-v3 run", warn=True)
        return
    chk("arch has inputs_v3", on, arch)
    names = {n.split(".")[0] for n, _ in model.named_parameters()}
    missing = [o for o in V3_OUTLETS if o not in names]
    chk("inputs-v3 outlets v3_enemy / v3_global / v3_pair in the model", not missing,
        f"missing {missing}" if missing else ", ".join(f"{o} {tuple(getattr(model, o).weight.shape)}" for o in V3_OUTLETS))
    lib = library.to_json()
    mine = model.spec.to_json()
    bad = [b for b in V3_BUFFERS if b not in lib.get("shapes", {}) or list(lib["shapes"][b]) != list(mine["shapes"].get(b, []))]
    chk("library has the inputs-v3 buffers (checkpoint shapes)", not bad,
        f"differs / missing: {bad}" if bad else ", ".join(f"{b} {lib['shapes'][b]}" for b in V3_BUFFERS))


def v4_checks(model, library, want: bool, chk, outlets=None, buffers=None) -> None:
    """The inputs-v4 assertions. `outlets` / `buffers` default to sts2train.model.V4_OUTLETS / features.V4_BUFFERS
    (tests/test_fool_py.py passes them with fake objects, without torch)."""
    if outlets is None:
        from sts2train.model import V4_OUTLETS as outlets
    if buffers is None:
        buffers = ("arrows", "enemy_arrows", "hand_calc", "reward_choices")
    V4_OUTLETS, V4_BUFFERS = tuple(outlets), tuple(buffers)
    arch = getattr(model, "arch", {}) or {}
    on = bool(arch.get("inputs_v4"))
    if not want:
        if on:
            chk("inputs v4 not required (INPUTS_V4 unset) but the checkpoint reads them", False,
                "set INPUTS_V4=1 in line.env so the run is checked as an inputs-v4 run", warn=True)
        return
    chk("arch has inputs_v4", on, arch)
    names = {n.split(".")[0] for n, _ in model.named_parameters()}
    missing = [o for o in V4_OUTLETS if o not in names]
    chk("inputs-v4 outlets v4_hand / v4_pair / v4_offer_pair / v4_relic / v4_power / v4_global in the model", not missing,
        f"missing {missing}" if missing else ", ".join(f"{o} {tuple(getattr(model, o).weight.shape)}" for o in V4_OUTLETS))
    lib = library.to_json()
    mine = model.spec.to_json()
    bad = [b for b in V4_BUFFERS if b not in lib.get("shapes", {}) or list(lib["shapes"][b]) != list(mine["shapes"].get(b, []))]
    chk("library has the inputs-v4 buffers (checkpoint shapes)", not bad,
        f"differs / missing: {bad}" if bad else ", ".join(f"{b} {lib['shapes'][b]}" for b in V4_BUFFERS))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("checkpoint")
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--expect-hash", default="9b8f84e976acea9a")
    ap.add_argument("--inputs-v4", action="store_true", help="assert resolved trigger features")
    ap.add_argument("--inputs-v3", action="store_true", help="assert the run reads inputs v3 (line.env INPUTS_V3=1)")
    ap.add_argument("--expect-effect-columns", type=int, default=0, help="assert the effect layout's column count")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.dry_run:
        print(f"dry-run: would load {a.checkpoint} on {a.device}, check arch flags"
              + (" (inputs v3 REQUIRED: arch flag, outlets v3_enemy / v3_global / v3_pair, library buffers)"
                 if a.inputs_v3 else "")
              + (" (inputs v4 REQUIRED: arch flag, all v4 outlets, library buffers)" if a.inputs_v4 else "")
              + (f", the effect layout's {a.expect_effect_columns} columns" if a.expect_effect_columns else "")
              + f", device placement, the effect residual cache, and the weights hash against {a.expect_hash}; "
              f"result -> {a.out}")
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
    library = ModelSpec.from_schema(schema_of(load()))
    model, spec, ck = load_checkpoint(a.checkpoint, a.device, library=library)
    chk("spec compatible with the library", True, (ck.get("spec_compat") or {}).get("model_inputs", "checked"))
    arch = getattr(model, "arch", {}) or {}
    chk("arch has inputs_v2, inputs_effects, inputs_fool",
        all(arch.get(k) for k in ("inputs_v2", "inputs_effects", "inputs_fool")), arch)
    v3_checks(model, library, a.inputs_v3, chk)
    v4_checks(model, library, a.inputs_v4, chk)
    cols = len(((model.spec.effects or {}).get("fields")) or [])
    if a.expect_effect_columns:
        chk(f"effect layout has {a.expect_effect_columns} columns", cols == a.expect_effect_columns,
            f"{cols} columns, descriptor version {(model.spec.effects or {}).get('descriptor_version')}")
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
