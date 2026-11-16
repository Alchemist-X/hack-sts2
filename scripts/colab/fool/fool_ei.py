"""Standard-library launcher contract for Expert Iteration bundles and knobs."""
import argparse
import io
import json
import math
import tarfile
import zipfile

# Environment whitelist, CLI destinations, type and default.
KNOBS = {
    "EI_STATES": ("states", int, 24), "EI_SHARE": ("share", float, 0.30),
    "EI_MAX_STATES": ("max_states", int, 1024), "EI_BATCH_STATES": ("batch_states", int, 32),
    "EI_K": ("k", int, 6), "EI_R": ("r", int, 8), "EI_ROOMS": ("rooms", str, "elite+boss"),
    "EI_TEMPERATURE": ("temperature", float, 0.10), "EI_TILT": ("tilt", float, 1.0),
    "EI_COEF": ("coef", float, 0.2), "EI_RAMP": ("ramp", int, 50),
    "EI_REPLAY_SIZE": ("replay_size", int, 4096), "EI_BATCH_SIZE": ("batch_size", int, 16),
    "EI_TTL": ("ttl", int, 32), "EI_USES": ("uses", int, 4),
    "EI_AUDIT_FRACTION": ("audit_fraction", float, 0.05), "EI_SEED": ("seed", int, 0),
    # Label safeguards; zero is legal for each and switches that safeguard off.
    "EI_MIX": ("mix", float, 0.3), "EI_SHRINK": ("shrink", float, 2.0),
    "EI_GRAD_CAP": ("grad_cap", float, 0.25), "EI_GAIN_AUDIT": ("gain_audit", float, 0.3),
    "EI_GATE_MIN": ("gate_min", int, 200),
}


def settings(values):
    unknown = set(values) - set(KNOBS) - {"EI"}
    if unknown:
        raise ValueError(f"unknown EI knobs {sorted(unknown)}")
    if values.get("EI", "0") not in ("0", "1"):
        raise ValueError("EI must be 0 or 1")
    out = {"ei_" + name: typ(values.get(key, default)) for key, (name, typ, default) in KNOBS.items()}
    for key, value in out.items():
        if isinstance(value, (int, float)) and (not math.isfinite(value) or value < 0):
            raise ValueError(f"{key} must be finite and nonnegative")
    for key in ("states", "max_states", "batch_states", "k", "r", "replay_size", "batch_size", "ttl", "uses"):
        if out["ei_" + key] == 0:
            raise ValueError(f"ei_{key} must be positive")
    if out["ei_uses"] > 4 or out["ei_batch_states"] > 32 or out["ei_k"] < 2:
        raise ValueError("EI requires uses <= 4, batch_states <= 32 and K >= 2")
    if out["ei_states"] > out["ei_max_states"] or out["ei_rooms"] not in ("boss", "elite+boss"):
        raise ValueError("invalid EI state budget or rooms")
    if out["ei_share"] >= 1 or out["ei_audit_fraction"] > 1 or out["ei_temperature"] == 0:
        raise ValueError("invalid EI share, audit fraction or temperature")
    if out["ei_mix"] >= 1 or out["ei_gain_audit"] > 1:
        raise ValueError("EI mix must be under 1 and the gain audit share at most 1")
    if out["ei_mix"] > 0 and out["ei_shrink"] == 0:      # the trainer refuses it, but only on the GPU
        raise ValueError("a mixing label (EI_MIX > 0) needs EI_SHRINK > 0")
    return out


def check_bundle(path, root):
    with tarfile.open(path) as t:
        native = t.extractfile(root + "/lib/Sts2Sim.Vec.so").read()
        assert b"sts2vec_step_masked" in native
        chain = t.extractfile(root + "/fool/fool_chain.sh").read()
        assert b"EI_FLAGS" in chain and b"stage0-ei.json" in chain
        assert t.getmember(root + "/fool/fool_ei.py")
        assert b"expert_iteration" in t.extractfile(root + "/fool/fool_smoke_check.py").read()
        wheels = [m for m in t.getmembers() if "/wheels/sts2train_smoke-" in m.name and m.name.endswith(".whl")]
        assert len(wheels) == 1
        with zipfile.ZipFile(io.BytesIO(t.extractfile(wheels[0]).read())) as z:
            for name in ("ei", "ei_env", "ei_check"):
                assert z.getinfo(f"sts2train/{name}.py")
            assert b'"expert_iteration"' in z.read("sts2train/ppo.py")
            # the trainer in the bundle must know every knob the launcher passes
            assert b"ei_mix" in z.read("sts2train/ppo.py") and b'"mix"' in z.read("sts2train/cli.py")
            assert b"gate_min" in z.read("sts2train/cli.py")
        vec = [m for m in t.getmembers() if "/wheels/sts2vec-" in m.name and m.name.endswith(".whl")]
        assert len(vec) == 1
        with zipfile.ZipFile(io.BytesIO(t.extractfile(vec[0]).read())) as z:
            assert b"sts2vec_step_masked" in z.read("sts2vec/loader.py")
    # Native capability is checked on the GPU before any main training starts.


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("json", "flags", "bundle"))
    ap.add_argument("values", nargs="*")
    a = ap.parse_args(argv)
    if a.mode == "bundle":
        check_bundle(*a.values)
        return
    values = dict(v.split("=", 1) for v in a.values)
    resolved = settings(values)
    if a.mode == "json":
        print(json.dumps(resolved, sort_keys=True))
    elif values.get("EI", "0") == "1":
        print("--ei")
        for key, value in resolved.items():
            print("--" + key.replace("_", "-"))
            print(value)
    else:
        print("--no-ei")


if __name__ == "__main__":
    main()
