"""Debug helper: the test_checkpoint_extend setup; for every 'clean' random decision that differs, list every buffer
column holding a touched id (any kind) and whether the difference survives at batch size 1."""
import copy, sys, tempfile
from pathlib import Path
import numpy as np, torch
sys.path.insert(0, "sim/tools/train/tests")
from sts2vec import load, schema_of
from sts2train import effects as E
from sts2train.effects_synth import make_plus_tables, shows_items
from sts2train.features import ModelSpec, bind_spec, obs_to_torch
from sts2train.bench import random_obs
from sts2train.model import EFFECT_OUTLETS, Policy
from sts2train.ppo import load_checkpoint, make_checkpoint, refresh_effects_checkpoint, resolve_config
lib = ModelSpec.from_schema(schema_of(load())); bind_spec(lib)
v6 = E.load_tables(); d = Path(tempfile.mkdtemp())
info = make_plus_tables(v6.source, d / "plus", bits_row=("cards", None)); new_t = E.load_tables(d / "plus")
arch = {"d": 32, "s": 64, "depth": 1, "heads": 2, "ff_mult": 2, "aux_heads": True, "deck_counts": True, "inputs_v2": True, "inputs_effects": True}
spec = ModelSpec.from_json(copy.deepcopy(lib.to_json())); spec.effects = E.spec_record(v6, {k: spec.vocab[k] for k in E.EFFECT_KINDS})
torch.manual_seed(0); m = Policy(spec, **arch)
with torch.no_grad():
    for n in EFFECT_OUTLETS: getattr(m, n).weight.normal_(0, 0.3)
    for p in m.eff_enc.parameters(): p.add_(torch.randn_like(p) * 0.2)
opt = torch.optim.Adam(m.parameters(), lr=1e-3, eps=1e-5)
opt.zero_grad(); sum((p * torch.randn_like(p)).sum() for p in m.parameters()).backward(); opt.step()
torch.save(make_checkpoint(m, opt, spec, resolve_config(dict(arch)), {"updates": 3, "env_steps": 100}, np.random.default_rng(0), torch.device("cpu")), d / "v6.pt")
refresh_effects_checkpoint(d / "v6.pt", d / "v7.pt", tables_dir=new_t.source, extend=True, old_tables_dir=v6.source, log=print)
old, _, _ = load_checkpoint(d / "v6.pt", library=lib)
import os; os.environ["STS2_EFFECTS_DIR"] = new_t.source
new, _, _ = load_checkpoint(d / "v7.pt", library=lib)
touched = {k: {new_t.vocab[k].index(n) for n in v} for k, v in info["touched"].items()}
print("touched", touched)
allids = set().union(*touched.values())
with torch.no_grad():
    ro, rn = old._effect_residuals(), new._effect_residuals()
    for name in ro:
        dif = [j for j in range(ro[name].shape[0]) if not torch.equal(ro[name][j], rn[name][j])]
        print("residual rows differing", name, dif)
bufs = new.input_buffers
x = obs_to_torch(random_obs(lib, 64, np.random.default_rng(0), max_cand=16, max_prompt=16, buffers=bufs), "cpu", buffers=bufs)
hit = shows_items(lib, x, touched)
with torch.no_grad():
    a, b = old(x, aux=True), new(x, aux=True)
print("clean", int((~hit).sum()), "of 64")
for i in range(64):
    same = torch.equal(a[0][i], b[0][i]) and torch.equal(a[1][i], b[1][i]) and all(torch.equal(a[2][h][i], b[2][h][i]) for h in a[2])
    if hit[i] or same: continue
    xi = {k: v[i:i+1] for k, v in x.items()}
    with torch.no_grad():
        a1, b1 = old(xi, aux=True), new(xi, aux=True)
    s1 = torch.equal(a1[0], b1[0]) and torch.equal(a1[1], b1[1])
    which = [n for n in ("logits",) if not torch.equal(a[0][i], b[0][i])] + (["value"] if not torch.equal(a[1][i], b[1][i]) else []) + [h for h in a[2] if not torch.equal(a[2][h][i], b[2][h][i])]
    print("decision", i, "differs in", which, "batch1 same:", s1, "max abs", float((a[0][i] - b[0][i]).abs().max()), float((a[1][i] - b[1][i]).abs().max()))
    for buf, t in xi.items():
        if t.dtype.is_floating_point: continue
        cols = lib.cols.get(buf)
        vals = t.reshape(t.shape[0], -1, t.shape[-1]) if t.dim() >= 2 else t
        for j in range(t.shape[-1]):
            hits = set(int(v) for v in t[..., j].flatten().tolist()) & allids
            if hits:
                name = [c for c, q in (cols or {}).items() if q == j] if isinstance(cols, dict) else []
                print("   ", buf, j, name, sorted(hits))
