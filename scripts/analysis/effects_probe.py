#!/usr/bin/env python3
"""Do the effect descriptors carry what the student learned about its ids? (design point 7 of the effects work;
docs/model-effects-2026-11-14.md)

Freeze the student's card / relic / power (and potion) embedding tables. Fit the descriptor encoder
(`sts2train.effects.EffectEncoder`, the model's own module) + a linear head per kind to predict each id's embedding from
its descriptor, on 80 % of the ids a Silent A10 run can meet (sim/tools/effects/review/review_set.json); report on the
held-out 20 %: mean cosine similarity and explained variance (1 - SSE / SST, SST around the training ids' mean), per
kind, over 5 random splits (early stopping on an inner 20 % of the training ids, checked every 10 steps). Baselines on the same splits: the mean embedding of the training ids, and a text-only
model (the 64-number text vector + kind embedding -> the same MLP width -> head).

Leakage guard: the encoder reads referenced card / power ids through the student's own embedding rows; the rows of
the held-out ids are zeroed in those reference tables, so a held-out card cannot see its own embedding through a
self-reference (a power card naming its power is still allowed to see the power's row when the power is in training).

    uv run --project sim/tools/train python scripts/analysis/effects_probe.py tmp/ckpt/student-k20-u4440.pt \
        --tables sim/tools/effects/out/v0.111.0 --out tmp/effects-probe/probe.json --threads 2
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

from sts2train import effects as E

KINDS = ("cards", "relics", "powers", "potions")
EMB = {"cards": "card_emb.weight", "relics": "relic_emb.weight", "powers": "power_emb.weight",
       "potions": "potion_emb.weight"}


class Probe(nn.Module):
    def __init__(self, layout: dict, dims: dict, mode: str):
        super().__init__()
        self.mode = mode
        if mode == "descriptor":
            self.enc = E.EffectEncoder(layout, {"cards": dims["cards"], "powers": dims["powers"]})
        else:                                   # text only: text vector + kind embedding -> the item MLP's shape
            self.kind = nn.Embedding(len(E.EFFECT_KINDS), E.KIND_EMB)
            self.mlp = nn.Sequential(nn.Linear(layout["text_dim"] + E.KIND_EMB, E.ITEM_H), nn.ReLU(),
                                     nn.Linear(E.ITEM_H, E.D_E))
        self.head = nn.ModuleDict({k: nn.Linear(E.D_E, dims[k]) for k in dims})

    def forward(self, k: str, rows, text, refs):
        ki = E.EFFECT_KINDS.index(k)
        if self.mode == "descriptor":
            h = self.enc(rows, text, ki, refs)
        else:
            h = self.mlp(torch.cat([text, self.kind.weight[ki].expand(text.shape[0], -1)], -1))
        return self.head[k](h)


def metrics(pred: torch.Tensor, y: torch.Tensor, mean: torch.Tensor) -> dict:
    cos = torch.nn.functional.cosine_similarity(pred, y, dim=-1)
    sse = float(((pred - y) ** 2).sum())
    sst = float(((y - mean) ** 2).sum())
    return {"cos": float(cos.mean()), "ev": 1.0 - sse / max(sst, 1e-12), "n": int(y.shape[0])}


def run_split(split_seed: int, data: dict, layout: dict, emb: dict, args) -> dict:
    rng = np.random.default_rng(split_seed)
    tr, te = {}, {}
    for k, ids in data["ids"].items():
        p = rng.permutation(len(ids))
        n_te = max(1, int(round(len(ids) * 0.2)))
        te[k], tr[k] = ids[p[:n_te]], ids[p[n_te:]]
    refs = {}
    for k in ("cards", "powers"):                        # the held-out ids' own rows hidden from the references
        r = emb[k].clone()
        r[torch.as_tensor(te[k], dtype=torch.long)] = 0
        refs[k] = r
    out = {"split_seed": split_seed}
    for k in data["ids"]:
        y_tr, y_te = emb[k][tr[k]], emb[k][te[k]]
        out.setdefault("mean", {})[k] = metrics(y_tr.mean(0, keepdim=True).expand_as(y_te), y_te, y_tr.mean(0))
    dims = {k: emb[k].shape[1] for k in data["ids"]}
    # early stopping on an inner validation split of the training ids (20 %), never on the held-out ids
    fit, val = {}, {}
    for k in data["ids"]:
        p = rng.permutation(len(tr[k]))
        n_v = max(1, int(round(len(tr[k]) * 0.2)))
        val[k], fit[k] = tr[k][p[:n_v]], tr[k][p[n_v:]]
    for mode in ("descriptor", "text"):
        torch.manual_seed(split_seed)
        m = Probe(layout, dims, mode)
        opt = torch.optim.Adam(m.parameters(), lr=args.lr, weight_decay=args.wd)
        scale = {k: float(emb[k][tr[k]].var(0).sum()) for k in data["ids"]}

        def loss_on(ids):
            out_ = 0.0
            for k in data["ids"]:
                i = torch.as_tensor(ids[k], dtype=torch.long)
                pred = m(k, data["rows"][k][i], data["text"][k][i], refs)
                out_ = out_ + ((pred - emb[k][i]) ** 2).sum(-1).mean() / scale[k]
            return out_

        best, best_step, best_state = math.inf, 0, copy.deepcopy(m.state_dict())
        for step in range(1, args.steps + 1):
            m.train()
            opt.zero_grad()
            loss = loss_on(fit)
            loss.backward()
            opt.step()
            if step % 10 == 0:
                m.eval()
                with torch.no_grad():
                    v = float(loss_on(val))
                if v < best:
                    best, best_step, best_state = v, step, copy.deepcopy(m.state_dict())
        m.load_state_dict(best_state)
        out.setdefault("best_step", {})[mode] = best_step
        out.setdefault("val_loss", {})[mode] = best
        m.eval()
        with torch.no_grad():
            for k in data["ids"]:
                i, j = torch.as_tensor(te[k], dtype=torch.long), torch.as_tensor(tr[k], dtype=torch.long)
                mu = emb[k][j].mean(0)
                out.setdefault(mode, {})[k] = metrics(m(k, data["rows"][k][i], data["text"][k][i], refs), emb[k][i], mu)
                out.setdefault(mode + "_train", {})[k] = metrics(m(k, data["rows"][k][j], data["text"][k][j], refs),
                                                                 emb[k][j], mu)
        out.setdefault("final_loss", {})[mode] = float(loss.detach())
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("checkpoint")
    ap.add_argument("--tables", default="sim/tools/effects/out/v0.111.0",
                    help="descriptor tables (default v0.111.0: the game version the student was trained on)")
    ap.add_argument("--review-set", default="sim/tools/effects/review/review_set.json")
    ap.add_argument("--splits", type=int, default=5)
    ap.add_argument("--steps", type=int, default=600)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--wd", type=float, default=1e-3)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    t0 = time.time()
    sd = torch.load(a.checkpoint, map_location="cpu", weights_only=False)["model"]
    emb = {k: sd[EMB[k]].detach().float().clone() for k in KINDS}
    tables = E.load_tables(a.tables)
    review = json.loads(Path(a.review_set).read_text())
    data = {"ids": {}, "rows": {}, "text": {}, "names": {}}
    for k in KINDS:
        V = emb[k].shape[0]
        names = tables.vocab[k][:V]
        idx = {n: i for i, n in enumerate(names)}
        ids = np.array(sorted(idx[n] for n in review[k] if n in idx and idx[n] >= 2), dtype=np.int64)
        data["ids"][k] = ids
        data["rows"][k] = torch.as_tensor(tables.rows[k][:V].copy()).long()
        data["text"][k] = torch.as_tensor(tables.text[k][:V].copy())
        data["names"][k] = len(ids)
    print(f"student {a.checkpoint}; tables {tables.source} ({tables.layout['game_version']}); review-set ids per kind "
          f"{data['names']}", flush=True)
    # how far the rows are from their init: nn.Embedding draws N(0, 1), so an untrained row has norm ~ sqrt(dim)
    norms = {k: {"mean_row_norm_over_sqrt_dim": float(emb[k][data["ids"][k]].norm(dim=-1).mean() / emb[k].shape[1] ** 0.5),
                 "mean_abs_cos_between_rows": float((lambda z: (z @ z.T).abs().fill_diagonal_(0).sum()
                                                    / (z.shape[0] * (z.shape[0] - 1)))(
                     torch.nn.functional.normalize(emb[k][data["ids"][k]], dim=-1)))} for k in KINDS}
    print("embedding rows (review-set ids): " + "; ".join(
        f"{k} |row|/sqrt(dim) {v['mean_row_norm_over_sqrt_dim']:.3f}, mean |cos| between rows "
        f"{v['mean_abs_cos_between_rows']:.3f}" for k, v in norms.items()), flush=True)
    results = [run_split(s, data, tables.layout, emb, a) for s in range(a.splits)]
    summary = {}
    for mode in ("mean", "text", "descriptor", "text_train", "descriptor_train"):
        for k in KINDS:
            for met in ("cos", "ev"):
                v = [r[mode][k][met] for r in results]
                summary.setdefault(mode, {}).setdefault(k, {})[met] = {
                    "mean": float(np.mean(v)), "sd": float(np.std(v, ddof=1)) if len(v) > 1 else 0.0,
                    "per_split": [round(x, 4) for x in v]}
    for mode in ("mean", "text", "descriptor"):
        print(f"{mode:>10}: " + "; ".join(
            f"{k} cos {summary[mode][k]['cos']['mean']:.3f}±{summary[mode][k]['cos']['sd']:.3f} "
            f"EV {summary[mode][k]['ev']['mean']:+.3f}±{summary[mode][k]['ev']['sd']:.3f}" for k in KINDS))
    print("early-stopping steps: " + "; ".join(f"{m} {[r['best_step'][m] for r in results]}"
                                                for m in ("descriptor", "text")))
    print("train fit (descriptor): " + "; ".join(
        f"{k} cos {summary['descriptor_train'][k]['cos']['mean']:.3f} EV {summary['descriptor_train'][k]['ev']['mean']:+.3f}"
        for k in KINDS))
    rec = {"checkpoint": a.checkpoint, "tables": tables.source, "game_version": tables.layout["game_version"],
           "ids": data["names"], "splits": a.splits, "steps": a.steps, "lr": a.lr, "wd": a.wd,
           "summary": summary, "embedding_rows": norms,
           "best_steps": {m: [r["best_step"][m] for r in results] for m in ("descriptor", "text")},
           "per_split": results, "seconds": round(time.time() - t0, 1)}
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(rec, indent=1))
    print(f"done in {rec['seconds']} s", flush=True)
    return 0 if all(math.isfinite(summary["descriptor"][k]["ev"]["mean"]) for k in KINDS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
