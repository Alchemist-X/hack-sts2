"""Effect descriptors: do the new parameters learn? (docs/model-effects-2026-11-14.md)

  python scripts/analysis/effects_grads.py START.pt RUN_DIR --out OUT.json [--threads 3] [--set effects|fool|all]
          [--character SILENT --ascension 10]

--set: the new parameters reported (effects = eff_*, the default; fool = the four Fool outlets fool_*; all = both and
the v2_* tensors); --character / --ascension: the random-play decisions (FOOL A0: decisions with Fool fields).

START.pt = a transplanted checkpoint (outlets zero); RUN_DIR = a train run resumed from it. Reports (1) the gradient
norm of every new parameter tensor under a policy-gradient + value loss on real decisions of every type (random-play
Silent A10 env; random advantages at sampled actions, value target 0.5), next to the norms of a few old tensors;
(2) how far each new tensor moved between START and the run's newest checkpoint; (3) the run's metrics rows (loss,
approx_kl, timings) of the v1 / v2 smoke runs next to it (RUN_DIR/../v2 when present; RUN_DIR/../v2e is the effects arm)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inputs_v2_check import collect  # noqa: E402


def main(argv=None) -> int:
    import torch
    import torch.nn.functional as F
    from sts2vec import load, schema_of

    from sts2train.features import ModelSpec, bind_spec, obs_to_torch
    from sts2train.model import EFFECT_OUTLETS, FOOL_OUTLETS, V2_OUTLETS as V2_ONLY
    from sts2train.ppo import load_checkpoint
    from sts2train.runlog import CheckpointManager, read_jsonl

    ap = argparse.ArgumentParser()
    ap.add_argument("start")
    ap.add_argument("run")
    ap.add_argument("--out", required=True)
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--set", default="effects", choices=("effects", "fool", "all"))
    ap.add_argument("--character", default="SILENT")
    ap.add_argument("--ascension", type=int, default=10)
    a = ap.parse_args(argv)
    prefixes = {"effects": ("eff_",), "fool": ("fool_",), "all": ("eff_", "fool_", "v2_")}[a.set]
    V2_OUTLETS = {"effects": EFFECT_OUTLETS, "fool": FOOL_OUTLETS,
                  "all": tuple(EFFECT_OUTLETS) + tuple(FOOL_OUTLETS) + tuple(V2_ONLY)}[a.set]
    torch.set_num_threads(a.threads)
    lib = ModelSpec.from_schema(schema_of(load()))
    bind_spec(lib)
    model, _, ck = load_checkpoint(a.start, library=lib)
    model.train()
    batches = collect(lib, (ck.get("config") or {}).get("macros") or "", 32, a.threads, character=a.character,
                      ascension=a.ascension)
    g = torch.Generator().manual_seed(0)
    model.zero_grad()
    for cat, b in sorted(batches.items()):
        x = obs_to_torch(b, "cpu", buffers=model.input_buffers)
        logits, v = model(x)
        logp = F.log_softmax(logits, -1)
        act = torch.distributions.Categorical(logits=logits.detach()).sample()
        adv = torch.randn(len(act), generator=g)
        loss = -(logp.gather(1, act[:, None]).squeeze(1) * adv).mean() + 0.5 * ((v - 0.5) ** 2).mean()
        loss.backward()
    grads = {n: float(p.grad.norm()) if p.grad is not None else None for n, p in model.named_parameters()
             if n.startswith(prefixes)}
    old = {n: float(p.grad.norm()) for n, p in model.named_parameters()
           if n in ("c_card.weight", "card_emb.weight", "relic_emb.weight", "power_emb.weight", "item_emb.weight")}
    start = ck["model"]
    newest = CheckpointManager(a.run).latest()
    end = torch.load(newest, map_location="cpu", weights_only=False)
    moved = {n: {"max_abs": float((end["model"][n] - start[n]).abs().max()),
                 "norm_start": float(start[n].norm()), "norm_end": float(end["model"][n].norm())}
             for n in start if n.startswith(prefixes) and n in dict(model.named_parameters())}
    rows = {}
    for arm in ("v2", "v2e"):
        p = Path(a.run).parent / arm / "metrics.jsonl"
        if p.exists():
            rows[arm] = [{k: r.get(k) for k in ("update", "loss", "policy_loss", "value_loss", "approx_kl", "entropy",
                                                 "grad_norm", "t_env", "t_infer", "t_update", "t_total")}
                         for r in read_jsonl(p)]
    out = {"start": a.start, "end_checkpoint": str(newest), "end_updates": end.get("updates"),
           "decision_types": sorted(batches), "grad_norm_new": grads, "grad_norm_old_reference": old,
           "outlets": list(V2_OUTLETS), "moved": moved, "metrics": rows}
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps({"grad_norm_new": grads, "moved_max_abs": {n: m["max_abs"] for n, m in moved.items()}}, indent=1))
    zero_grad = [n for n in grads if n.split(".")[0] in V2_OUTLETS and not grads[n]]
    not_moved = [n for n, m in moved.items() if n.split(".")[0] in V2_OUTLETS and m["max_abs"] == 0]
    print("outlets with zero gradient:", zero_grad, "outlets not moved:", not_moved)
    finite = all(np.isfinite(r["loss"]) for rs in rows.values() for r in rs if r.get("loss") is not None)
    print("losses finite:", finite)
    return 0 if finite else 1


if __name__ == "__main__":
    sys.exit(main())
