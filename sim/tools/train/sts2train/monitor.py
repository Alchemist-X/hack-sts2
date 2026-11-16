"""Training monitor: the diagnostics groups A-G (`sts2train.diagnostics`), in-process alerts H (`sts2train.alerts`)
and the optional Weights & Biases sink I (`sts2train.wandb_sink`), wired into `ppo.train` through a handful of
delimited hooks (search ppo.py for "monitor hook"). Everything lands in metrics.jsonl / alerts.jsonl with or without
an external service. docs/training-monitoring-2026-11-14.md explains each signal.

Read-only contract: with every group off the trainer runs exactly as without this module, and with groups on the
updates are still bit-identical (tests/test_monitor.py): the monitor never writes a parameter, an optimizer state, a
rollout array or a random generator the trainer uses. Its own sampling uses a private numpy Generator; loading the
reference checkpoint runs under ``torch.random.fork_rng`` (building a model draws from torch's global generator).

Groups and switches (CLI flags in brackets; DEFAULT_ON = the groups on by default; with the default periods (probe
every 10 updates, E / F every 50) they cost < 2 % of the update time on the CPU cost run:
docs/training-monitoring-2026-11-14.md, "Cost"):

    A  by_type    [--diag-by-type]   per decision type: share, |adv|, explained variance, candidates, p(chosen) at the
                                     rollout (free, every update); entropy, approx_kl, clipfrac, p(chosen) after the
                                     update on a stratified probe sample (every --diag-probe-every updates)
    B  adv        [--diag-adv]       advantage / return distribution before normalisation
    C  ref        [--diag-ref]       KL(student || reference), agreement, value difference (overall + by type) every
                                     --ref-every updates; the reference: --ref-checkpoint, default the kick teacher
    D  update     [--diag-update]    ||delta theta|| / ||theta|| overall and per module group; per-group grad norm
                                     before the clip
    E  inputs     [--diag-inputs]    zero-initialised input paths: weight norm (every update), output / base norm
                                     ratio and ablation KL on the probe sample (every --diag-every updates)
    F  plasticity [--diag-plasticity] dormant-unit fraction per layer, stable rank of the trunk features, on a fixed
                                     probe batch (saved at the first monitored update) every --diag-every updates
    G  sys        [--diag-sys]       load, RSS, host memory, disk, GPU utilisation / temperature
    H  alerts     [--alerts]         rules on every metrics / eval row -> alerts.jsonl (+ --alert-cmd, W&B alert)
    I  wandb      [--wandb]          mirror to W&B (off by default; key from the environment only)
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np
import torch

from . import diagnostics as D

GROUPS = ("by_type", "adv", "ref", "update", "inputs", "plasticity", "sys", "alerts", "wandb")
DEFAULT_ON = ("by_type", "adv", "update", "inputs", "plasticity", "sys", "alerts")   # ref: on when a teacher / --ref-checkpoint


@dataclass
class MonitorConfig:
    by_type: bool = True
    adv: bool = True
    ref: bool | None = None             # None = on when --ref-checkpoint is given or the run has a teacher
    update: bool = True
    inputs: bool = True
    plasticity: bool = True
    sys: bool = True
    alerts: bool = True
    wandb: bool = False
    probe_every: int = 10               # A's forward-based statistics (0 = never)
    probe_states: int = 1024            # stratified over the decision types
    ref_checkpoint: str = ""
    ref_every: int = 10
    ref_states: int = 4096
    diag_every: int = 50                # E's ratios / ablations and F
    ablate_states: int = 512
    plast_states: int = 1024
    sys_slow_every: int = 10
    seed: int = 0
    alert_rules: str = ""
    alert_cmd: str = ""
    alert_stop_on_nan: bool = False
    alert_baseline_eval: str = ""
    wandb_project: str = "sts2-train"
    wandb_entity: str = ""
    wandb_name: str = ""
    wandb_group: str = ""
    wandb_mode: str = ""
    wandb_tags: tuple = field(default_factory=tuple)

    @classmethod
    def all_off(cls) -> "MonitorConfig":
        return cls(**{g: False for g in GROUPS})

    @classmethod
    def from_dict(cls, d: dict) -> "MonitorConfig":
        names = {f.name for f in fields(cls)}
        bad = sorted(set(d) - names)
        if bad:
            raise ValueError(f"monitor: unknown settings {bad}")
        return cls(**d)


class Monitor:
    """Created by `ppo.train` before the rollout store (`extra_buffers`), attached after it (`attach`); hooks:
    `before_update` (parameter snapshot), `grad_probe` (MinibatchUpdater, before the clip), `after_update` (-> the
    fields added to the metrics row), `on_metrics`, `on_eval`, `on_nonfinite_loss`, `close`."""

    def __init__(self, mc: MonitorConfig, *, cfg, run, model, spec, device, amp: bool, static: bool,
                 teacher=None, library=None, upd0: int = 0, log=print, cfg_record: dict | None = None):
        self.mc, self.cfg, self.run, self.model, self.spec = mc, cfg, Path(run), model, spec
        self.device, self.amp, self.static, self.log = device, amp, static, log
        self.rng = np.random.default_rng([int(mc.seed), 0x5D1A6])
        self.typer = D.DecisionTyper(spec) if (mc.by_type or mc.ref or mc.inputs or mc.plasticity) else None
        self.store = self.updater = None
        self.t_diag = 0.0
        self.extra: dict = {}
        # C: reference policy
        self.ref = None
        self.ref_rec = None
        want_ref = mc.ref if mc.ref is not None else bool(mc.ref_checkpoint or getattr(cfg, "teacher", ""))
        if want_ref:
            path = mc.ref_checkpoint or getattr(cfg, "teacher", "")
            if not path:
                log("monitor: --diag-ref needs --ref-checkpoint (the run has no teacher); reference drift off")
            elif teacher is not None and not mc.ref_checkpoint:
                self.ref, self.ref_rec = teacher, {"path": path, "source": "kick teacher (shared)"}
            else:
                from .ppo import load_teacher
                with torch.random.fork_rng(devices=[]):
                    m, rec = load_teacher(path, library if library is not None else spec, cfg)
                self.ref = m.to(device)
                self.ref_rec = {**rec, "source": "--ref-checkpoint" if mc.ref_checkpoint else "teacher path"}
        # D / E
        self.outlets = D.find_outlets(model) if mc.inputs or mc.update else []
        self.usize = D.UpdateSize(model, set(self.outlets)) if mc.update else None
        self.sys = D.SysSampler(run, device, mc.sys_slow_every) if mc.sys else None
        self.plast_x = None
        self.plast_path = self.run / "diag_probe.pt"
        # H / I
        self.sink = None
        if mc.wandb:
            from .wandb_sink import WandbSink
            self.sink = WandbSink.create(run, project=mc.wandb_project, name=mc.wandb_name or None,
                                         entity=mc.wandb_entity or None, group=mc.wandb_group or None,
                                         tags=mc.wandb_tags, mode=mc.wandb_mode or None,
                                         config={"train": cfg_record or {}, "monitor": self.record()}, log=log)
        self.alerts = None
        if mc.alerts:
            from .alerts import AlertEngine, CmdNotifier, load_rules
            from .runlog import read_jsonl
            rules, cooldown = load_rules(mc.alert_rules)
            if getattr(cfg, "ei", False):
                rules += [
                    {"name": "ei_policy_kl_high", "type": "above", "field": "ei_probe_policy_kl_combat",
                     "threshold": 0.02, "for": 3},
                ]
            notifiers = []
            if mc.alert_cmd:
                notifiers.append(CmdNotifier(mc.alert_cmd, log))
            if self.sink is not None:
                notifiers.append(self.sink.alert)
            prior = []
            ev = self.run / "evals.jsonl"
            if ev.exists():
                prior = [r for r in read_jsonl(ev) if int(r.get("update", 0) or 0) <= upd0]
            self.alerts = AlertEngine(run, rules, cooldown_s=cooldown, notifiers=notifiers, log=log,
                                      stop_on_nan=mc.alert_stop_on_nan,
                                      baseline_eval=mc.alert_baseline_eval or None, prior_evals=prior)
        (self.run / "monitor.json").write_text(json.dumps(self.record(), indent=1, default=str))
        on = [g for g in GROUPS if self._on(g)]
        log(f"monitor: groups {', '.join(on) or 'none'}" + (f"; reference {self.ref_rec['path']}" if self.ref_rec
                                                             else "")
            + (f"; input outlets {', '.join(self.outlets)}" if self.outlets and mc.inputs else ""))

    def _on(self, g: str) -> bool:
        if g == "ref":
            return self.ref is not None
        if g == "wandb":
            return self.sink is not None
        if g == "alerts":
            return self.alerts is not None
        return bool(getattr(self.mc, g))

    def record(self) -> dict:
        return {"config": {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(self.mc).items()},
                "reference": self.ref_rec, "outlets": getattr(self, "outlets", []),
                "types": list(D.ALL_TYPES)}

    # ---- wiring
    def extra_buffers(self) -> tuple:
        return tuple(self.ref.input_buffers) if self.ref is not None else ()

    def attach(self, store, updater) -> None:
        self.store, self.updater = store, updater
        if self.usize is not None:
            updater.grad_probe = self.usize.grad_probe

    @property
    def any_on(self) -> bool:
        return any(self._on(g) for g in GROUPS)

    # ---- per update
    def before_update(self, upd: int) -> None:
        if self.usize is not None:
            self.usize.snapshot()

    def _forward(self, model, idx: np.ndarray, chunk: int = 1024):
        """(logp [n, R] float32, value [n]) of `model` on the flat store samples `idx`, R = the store's widest row
        count among them (chunks padded to it with -inf log-probability)."""
        st = self.store
        R = st.rows(idx)[0] if not self.static else st.obs["cand"].shape[2]
        lps, vs = [], []
        with D.eval_mode(model):
            for k in range(0, len(idx), chunk):
                part = idx[k:k + chunk]
                x = st.batch(part, static=self.static)
                lp, v = D.forward_logp(model, x, self.amp)
                if lp.shape[1] < R:
                    lp = torch.nn.functional.pad(lp, (0, R - lp.shape[1]), value=-1e9)
                lps.append(lp)
                vs.append(v)
        return torch.cat(lps), torch.cat(vs)

    def after_update(self, upd: int, *, adv: np.ndarray, ret: np.ndarray, idx_all: np.ndarray, row: dict) -> dict:
        """The monitor's fields for metrics row `upd` (called after the PPO update, before the row is written)."""
        t0 = time.monotonic()
        out: dict = {}
        mc, st = self.mc, self.store
        try:
            types = None
            if self.typer is not None and len(idx_all):
                types = self.typer.store_types(st)[idx_all]
            f_adv, f_ret = adv.reshape(-1)[idx_all], ret.reshape(-1)[idx_all]
            f_val = st.values.reshape(-1)[idx_all]
            if mc.by_type and types is not None:
                out.update(D.by_type_basic(types, f_adv, f_ret, f_val, st.cand_n_h.reshape(-1)[idx_all],
                                           st.logp.reshape(-1)[idx_all]))
            if mc.adv:
                out.update(D.dist_stats("adv", f_adv))
                out.update(D.dist_stats("ret", f_ret))
            if self.usize is not None:
                out.update(self.usize.stats())
            if mc.inputs and self.outlets:
                out.update(D.outlet_weight_norms(self.model, self.outlets))
            due = lambda every: every and upd % int(every) == 0  # noqa: E731
            do_probe = mc.by_type and due(mc.probe_every)
            do_ref = self.ref is not None and due(mc.ref_every)
            do_in = mc.inputs and self.outlets and due(mc.diag_every)
            if types is not None and (do_probe or do_ref or do_in):
                out.update(self._probe(upd, types, idx_all, do_probe, do_ref, do_in))
            if mc.plasticity and types is not None:
                if self.plast_x is None:
                    self._make_plast(types, idx_all)
                if due(mc.diag_every):
                    out.update(self._plasticity())
            if self.sys is not None:
                out.update(self.sys.sample())
        except Exception as e:      # diagnostics never end a run
            if not self.extra.get("warned"):
                self.log(f"monitor: diagnostics failed at update {upd} ({type(e).__name__}: {e}); continuing")
                self.extra["warned"] = True
            out["diag_error"] = f"{type(e).__name__}: {str(e)[:200]}"
        dt = time.monotonic() - t0
        self.t_diag += dt
        out["t_diag_s"] = round(dt, 4)
        return out

    def _shares(self, types: np.ndarray) -> dict:
        n = max(len(types), 1)
        return {t: float((types == i).sum()) / n for t, i in D.TYPE_ID.items()}

    def _probe(self, upd, types, idx_all, do_probe, do_ref, do_in) -> dict:
        st, mc = self.store, self.mc
        out = {}
        shares = self._shares(types)
        size = max(mc.probe_states if do_probe else 0, mc.ref_states if do_ref else 0,
                   mc.ablate_states if do_in else 0)
        sample = D.stratified_sample(types, idx_all, size, self.rng)
        if not len(sample):
            return out
        pos = np.searchsorted(idx_all, sample)
        s_types = types[pos]
        probe = D.OutletProbe(self.model, self.outlets) if do_in else None
        try:
            lp, v = self._forward(self.model, sample)
        finally:
            if probe is not None:
                probe.close()
        if do_probe:
            act = torch.from_numpy(st.actions.reshape(-1)[sample]).to(lp.device)
            old = torch.from_numpy(st.logp.reshape(-1)[sample]).to(lp.device)
            new = lp.gather(1, act.clamp(0, lp.shape[1] - 1).unsqueeze(1)).squeeze(1)
            from .ppo import LOG_RATIO_MAX
            logr = (new - old).clamp(max=LOG_RATIO_MAX)
            ratio = logr.exp()
            clip = float(getattr(self.cfg, "clip", 0.2))
            vals = {"entropy": D.entropy_of(lp), "approx_kl": (ratio - 1) - logr,
                    "clipfrac": ((ratio - 1).abs() > clip).float(), "p_new": new.exp()}
            vals = {k: t.float().cpu().numpy() for k, t in vals.items()}
            out.update(D.per_type_means(s_types, vals, shares, "", "probe"))
            out = {(k.replace(".n", ".probe_n") if (k.startswith("by_type.") and k.endswith(".n")) else k): v
                   for k, v in out.items()}
        if do_ref:
            rlp, rv = self._forward(self.ref, sample)
            R = max(lp.shape[1], rlp.shape[1])
            pad = lambda t: torch.nn.functional.pad(t, (0, R - t.shape[1]), value=-1e9)  # noqa: E731
            slp, rlp = pad(lp), pad(rlp)
            vals = {"kl": D.kl_of(slp, rlp), "agree": (slp.argmax(-1) == rlp.argmax(-1)).float(),
                    "v_absdiff": (v - rv).abs(), "v_diff": v - rv}
            vals = {kk: t.float().cpu().numpy() for kk, t in vals.items()}
            r = D.per_type_means(s_types, vals, shares, "ref_", "ref")
            out.update({kk: vv for kk, vv in r.items() if not kk.endswith(".ref_n")})
        if do_in:
            out.update(probe.ratios())
            out.update(D.static_outlet_ratio(self.model))
            out.update(D.effect_outlet_ratios(self.model))
            out.update(D.fool_tags_ratio(self.model))
            sub = D.stratified_sample(s_types, sample, mc.ablate_states, self.rng)
            spos = np.searchsorted(sample, sub)
            base_lp, base_v = lp[torch.from_numpy(spos).to(lp.device)], v[torch.from_numpy(spos).to(v.device)]
            for o in self.outlets:
                with D.ablated(self.model, o):
                    alp, av = self._forward(self.model, sub)
                R = max(base_lp.shape[1], alp.shape[1])
                pad = lambda t: torch.nn.functional.pad(t, (0, R - t.shape[1]), value=-1e9)  # noqa: E731
                kl = D.kl_of(pad(base_lp), pad(alp)).float().cpu().numpy()
                dv = (base_v - av).abs().float().cpu().numpy()
                r = D.per_type_means(s_types[spos], {"kl": kl, "dv": dv}, shares, "", None)
                per = {kk: vv for kk, vv in r.items() if kk.endswith(".kl") and not kk.startswith("by_type.combat.")}
                ws = [(shares.get(t, 0.0), r[f"by_type.{t}.kl"]) for t in D.PART_TYPES if f"by_type.{t}.kl" in r]
                w = sum(a for a, _ in ws)
                out[f"inputs.{o}.ablate_kl"] = sum(a * b for a, b in ws) / w if w > 0 else None
                if per:
                    top = max(per, key=per.get)
                    out[f"inputs.{o}.ablate_kl_top"] = per[top]
                    out[f"inputs.{o}.ablate_kl_top_type"] = top.split(".")[1]
                out[f"inputs.{o}.ablate_dv"] = float(dv.mean()) if len(dv) else None
        return out

    def _make_plast(self, types, idx_all) -> None:
        if self.plast_path.exists():
            try:
                self.plast_x = torch.load(self.plast_path, map_location="cpu", weights_only=True)
                return
            except Exception:
                self.plast_x = None
        sample = D.stratified_sample(types, idx_all, self.mc.plast_states, self.rng)
        x = self.store.batch(sample, static=True)
        self.plast_x = {k: t.detach().cpu().clone() for k, t in x.items()}
        try:
            torch.save(self.plast_x, self.plast_path)
        except Exception:
            pass

    def _plasticity(self) -> dict:
        x = {k: t.to(self.device) for k, t in self.plast_x.items()}
        if not self.static:
            n = int(x["cand_n"].max()) if len(x["cand_n"]) else 1
            x["cand"] = x["cand"][:, :max(n, 1)]
            gi = x["global_i"][:, self.spec.cols["global_i"]["prompt_option_n"]]
            p = int(gi.max()) if len(gi) else 1
            x["prompt_options"] = x["prompt_options"][:, :max(1, min(p, x["prompt_options"].shape[1]))]
        C = x["cand"].shape[1]
        valid = torch.arange(C, device=x["cand"].device).view(1, -1) < x["cand_n"].view(-1, 1)
        pr = D.PlasticityProbe(self.model, valid)
        try:
            with D.eval_mode(self.model), torch.no_grad(), D._autocast(self.amp):
                self.model(x)
        finally:
            pr.close()
        return pr.stats()

    # ---- rows
    def on_metrics(self, row: dict) -> None:
        if self.sink is not None:
            self.sink.log_metrics(row)
        if self.alerts is not None:
            if row.get("ei_gate_changed"):
                self.alerts.fire({"name": "ei_gate_off" if row.get("ei_gate_off") else "ei_gate_on"}, "",
                                 row.get("update"),
                                 f"EI label gate {'CLOSED (imitation stopped)' if row.get('ei_gate_off') else 'open'}: "
                                 f"independent gain {row.get('ei_independent_gain')} +- {row.get('ei_independent_gain_se')} "
                                 f"over {row.get('ei_independent_gain_n')} audited labels",
                                 {k: row.get(k) for k in ("ei_independent_gain", "ei_independent_gain_se",
                                                          "ei_independent_gain_n", "ei_gate_off")})
            if row.get("ei_alert_no_labels"):
                fields = ("ei_no_labels_updates", "ei_eligible_stream", "ei_eligible_endpoints", "ei_rejected")
                self.alerts.fire({"name": "ei_no_labels"}, "", row.get("update"),
                                 f"no accepted EI labels for {row['ei_no_labels_updates']} updates, "
                                 f"eligible endpoints {row.get('ei_eligible_endpoints')}, "
                                 f"rejections {row.get('ei_rejected')}", {k: row.get(k) for k in fields})
            self.alerts.on_metrics(row)     # may raise FloatingPointError (--alert-stop-on-nan)

    def on_eval(self, row: dict, eval_dir=None) -> None:
        try:
            if self.sink is not None:
                self.sink.log_eval(row, eval_dir)
            if self.alerts is not None:
                self.alerts.on_eval(row, eval_dir)
        except Exception as e:
            self.log(f"monitor: eval hook failed ({type(e).__name__}: {e})")

    def on_nonfinite_loss(self, upd: int, stats: dict) -> None:
        if self.alerts is not None:
            self.alerts.on_nonfinite_loss(upd, stats)
        if self.sink is not None:
            self.sink.log_metrics({"update": upd, **{k: v for k, v in stats.items()}})

    def close(self, summary: dict | None = None) -> None:
        if getattr(self, "_closed", False):
            return
        self._closed = True
        if self.sink is not None:
            if summary:
                self.sink.summary({k: v for k, v in summary.items() if k in ("updates", "env_steps", "episodes",
                                                                              "wins", "best_eval", "last_eval")})
            self.sink.finish()
        if self.updater is not None and getattr(self.updater, "grad_probe", None) is not None:
            self.updater.grad_probe = None


def build(mc: MonitorConfig | None, **kw) -> Monitor | None:
    """`Monitor` for `mc`, or None when `mc` is None or every group is off (the trainer then runs no monitor code)."""
    if mc is None:
        return None
    if not any(bool(getattr(mc, g)) for g in GROUPS if g != "ref") and not (mc.ref or mc.ref_checkpoint):
        return None
    return Monitor(mc, **kw)
