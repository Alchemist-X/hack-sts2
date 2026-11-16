#!/usr/bin/env python3
"""fool_smoke_check.py --smoke SMOKE_RUN --main RUN --line-env FILE [--expect-device cuda] [--expect-compile default]
                       [--alert-dry] [--now EPOCH] [--dry-run]                       (stage 0 verdict, on the VM)

Reads the stage-0 smoke (two short trainer sessions in SMOKE_RUN, the second resumed from the first) and the start's
baseline evaluations (RUN/evals/baseline/{a0,a10}) and the CUDA load check (RUN/stage0-cuda.json), and decides whether
the main run may spend time. Every check is listed with ok / FAIL / WARN; any FAIL fails stage 0.
Writes RUN/stage0.json and exactly one of RUN/STAGE0_PASS, RUN/STAGE0_FAIL (the other is removed); exit 0 on pass.
The checks (what never ran on a GPU before):
  baseline_<tag> (one per set)  the start evaluated on the device: as many games as the set's name says (-s128 / -s512),
                               mean within BASE_TOL (0.03) of the reference (REF_EVAL for the periodic set, REF_EVAL_AT for
                               the watch set, else REF_<TAG>, else the CPU reference 0.3660 / 0.2618 of run 1): the start
                               plays the same on CUDA
  cuda_load                    fool_cuda_check.py passed (arch, device placement, effect residual cache on the device)
  config                       device, amp, compile as expected; the three input sets in the run's arch; Fool, A0
  updates / finite             every update START+1 .. SMOKE_END logged; loss, approx_kl, grad_norm, entropy finite
  compile_check                with compile on: train.log has the "compiled ... vs eager" lines and no MISMATCH
  monitor                      inputs.fool_* (ablation KL), upd.in.fool_*, by_type.*, sys.* fields present
  eval_<tag> (one per set)     in-training evaluation rows without error: periodic on EVAL_SET (with the set's game
                               count), the fixed-endpoint (eval-at) one on EVAL_AT_SET with its pinned checkpoint
  alert                        the probe rule fired (alerts.jsonl) and fool_alert_push.py uploaded it (alerts-pushed.jsonl
                               "uploaded"; "dry-run" accepted with --alert-dry)
  inputs_v3                    only with line.env INPUTS_V3=1: the CUDA check asserted inputs v3 (its "arch has
                               inputs_v3" and outlet checks ok), the smoke run's arch has inputs_v3, and the monitor
                               lists all three outlets (inputs.v3_{enemy,global,pair}.* and upd.in.v3_{...}.*)
  resume                       two sessions; the second starts at the update after the first one's last
  expert_iteration             only with EI=1: the eager GPU probe (stage0-ei.json) passed
  expert_iteration_smoke       only with EI=1: the smoke rows (compiled bf16 PPO step, then the imitation step) show
                               ei_searched > 0 (else FAIL); accepted labels with no row having ei_active_step_share > 0
                               and a finite ei_imitation_kl FAIL; no accepted label at all is a WARN (nothing proven)
  throughput                   seconds per update after the first row of each session, and the projected number of
                               updates until the training deadline; FAIL under MIN_UPDATES (300)
Run 2 (line.env): the sets come from EVAL_SET / EVAL_AT_SET, the references from REF_A0 / REF_A10 (run 1's own
evaluations of the start checkpoint; since 2026-11-16 REF_EVAL / REF_EVAL_AT name the periodic / watch set's reference
whatever the sets are called, and win over REF_<TAG>), the ascension from ASCENSION; a one-session smoke (SMOKE_PLAN="1") has no
resume to check (resume passed on the GPU in run 1, and the main run's first session is itself a resume) and needs one
periodic evaluation instead of two; its throughput comes from S_PER_UPDATE_REF (run 1's measured speed: the single
row holds the compile, about 11 minutes in run 1), else from that row (errs slow).
--dry-run: the same report, but no marker and no stage0.json is written.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fool_common as C  # noqa: E402

V4_OUTLETS = ("v4_hand", "v4_pair", "v4_offer_pair", "v4_relic", "v4_power", "v4_global")
V3_OUTLETS = ("v3_enemy", "v3_global", "v3_pair")      # = sts2train.model.V3_OUTLETS (this script imports no torch)
FIELDS = ("loss", "policy_loss", "value_loss", "approx_kl", "grad_norm", "entropy")


def check(smoke: Path, main: Path, env: dict, now: float, expect_device: str, expect_compile: str,
          alert_dry: bool) -> dict:
    out = []

    def add(name, ok, detail="", warn=False):
        out.append({"check": name, "ok": bool(ok), "warn_only": bool(warn), "detail": detail})

    start = int(env.get("START_UPDATE", C.START_UPDATE))
    end = int(env.get("SMOKE_END", start + 9))
    tol = float(env.get("BASE_TOL", 0.03))
    sets = C.run_sets(env)
    for st_ in sets:
        tag, sset = st_["tag"], st_["seedset"]
        ov = C.eval_overview(main / "evals" / "baseline" / tag)
        if not ov:
            add(f"baseline_{tag}", False, "no baseline evaluation")
            continue
        knob = C.ref_knob(env, sset, st_["primary"])[0]
        ref = C.ref_score(env, sset, st_["primary"])
        src = f"line.env {knob}" if knob else "CPU reference"
        n_want = st_["games"]
        n_ok = ov["games"] == n_want if n_want else ov["games"] > 0
        add(f"baseline_{tag}", n_ok and ref is not None and abs(ov["mean"] - ref) <= tol,
            f"{sset} ({'periodic' if st_['primary'] else 'watch'}): {ov['games']} games (want {n_want or 'any'}), "
            f"mean {ov['mean']:.4f} ({src} {ref if ref is None else round(ref, 4)}, tolerance {tol})")
    cj = C.read_json(main / "stage0-cuda.json", {}) or {}
    add("cuda_load", bool(cj.get("ok")), f"weights hash {cj.get('weights_hash')}, "
        + "; ".join(f"{c['check']}: {'ok' if c['ok'] else 'no'}" for c in cj.get("checks", [])[:12]))
    want_v4 = str(env.get("INPUTS_V4", "0")).strip() == "1"
    want_v3 = str(env.get("INPUTS_V3", "0")).strip() == "1"

    cfg = C.read_json(smoke / "config.json", {}) or {}
    cc, arch = cfg.get("config") or {}, cfg.get("arch") or {}
    sessions = [s for s in cfg.get("sessions") or [] if int(s.get("update_start") or 0) >= start]
    last_s = sessions[-1] if sessions else {}
    dev_ok = str(last_s.get("device") or cc.get("device") or "").startswith(expect_device)
    amp_ok = (not expect_device.startswith("cuda")) or bool(last_s.get("amp"))
    comp_ok = (last_s.get("compile") or cc.get("compile")) == expect_compile
    inp_ok = all(arch.get(k) for k in ("inputs_v2", "inputs_effects", "inputs_fool"))
    asc = int(env.get("ASCENSION", 0) or 0)
    char_ok = list(cc.get("characters") or []) == ["FOOL"] and int(cc.get("ascension", -1)) == asc
    add("config", dev_ok and amp_ok and comp_ok and inp_ok and char_ok,
        f"device {last_s.get('device')}, amp {last_s.get('amp')}, compile {last_s.get('compile')}, arch inputs "
        f"{[k for k in ('inputs_v2', 'inputs_effects', 'inputs_fool') if arch.get(k)]}, characters "
        f"{cc.get('characters')}, ascension {cc.get('ascension')}, cuda device {last_s.get('cuda_device')}")

    rows = [r for r in C.read_jsonl(smoke / "metrics.jsonl") if int(r.get("update") or 0) > start]
    ups = sorted({int(r["update"]) for r in rows})
    add("updates", ups == list(range(start + 1, end + 1)), f"logged {ups[:3]}..{ups[-3:]} (want {start + 1}..{end})")
    bad = [(r.get("update"), f) for r in rows for f in FIELDS if r.get(f) is not None and not C.finite(r.get(f))]
    add("finite", rows and not bad, f"non-finite: {bad[:5]}" if bad else f"{len(rows)} rows finite")

    log = ""
    try:
        log = (smoke / "train.log").read_text(errors="replace")
    except OSError:
        pass
    comp_lines = [l for l in log.splitlines() if re.search(r"compiled .* vs eager", l)]
    if expect_compile != "off":
        add("compile_check", comp_lines and not any("MISMATCH" in l for l in comp_lines),
            f"{len(comp_lines)} compile-check lines" + (f"; last: {comp_lines[-1][-160:]}" if comp_lines else ""))
    else:
        add("compile_check", True, "compile off: not applicable", warn=True)

    keys = set().union(*[set(r) for r in rows]) if rows else set()
    want = {"inputs.fool_*.ablate_kl": any(k.startswith("inputs.fool_") and k.endswith(".ablate_kl") for k in keys),
            "upd.in.fool_*": any(k.startswith("upd.in.fool_") for k in keys),
            "by_type.*": any(k.startswith("by_type.") for k in keys),
            "sys.*": any(k.startswith("sys.") for k in keys),
            "inputs.v2_* / effects": any(k.startswith("inputs.") and not k.startswith("inputs.fool_") for k in keys)}
    add("monitor", all(want.values()), ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in want.items()))
    if want_v3:
        cuda_v3 = {c.get("check"): bool(c.get("ok")) for c in cj.get("checks", [])}
        cv = [n for n in ("arch has inputs_v3", "inputs-v3 outlets v3_enemy / v3_global / v3_pair in the model",
                          "library has the inputs-v3 buffers (checkpoint shapes)") if not cuda_v3.get(n)]
        outl = {o: (any(k.startswith(f"inputs.{o}.") for k in keys), any(k.startswith(f"upd.in.{o}.") for k in keys))
                for o in V3_OUTLETS}
        mon_bad = [o for o, (i, u) in outl.items() if not (i and u)]
        add("inputs_v3", bool(arch.get("inputs_v3")) and not cv and not mon_bad,
            f"smoke arch inputs_v3 {bool(arch.get('inputs_v3'))}; CUDA check v3 assertions "
            + (f"MISSING / failed {cv}" if cv else "ok")
            + "; monitor " + ", ".join(f"{o} inputs.{'yes' if i else 'NO'} upd.in.{'yes' if u else 'NO'}"
                                       for o, (i, u) in outl.items()))
    elif arch.get("inputs_v3"):
        add("inputs_v3", True, "the smoke run reads inputs v3 but line.env has no INPUTS_V3=1: not asserted", warn=True)
    if want_v4:
        cuda_v4 = {c.get("check"): bool(c.get("ok")) for c in cj.get("checks", [])}
        cv = [n for n in ("arch has inputs_v4", "inputs-v4 outlets v4_hand / v4_pair / v4_offer_pair / v4_relic / v4_power / v4_global in the model",
                          "library has the inputs-v4 buffers (checkpoint shapes)") if not cuda_v4.get(n)]
        outl = {o: (any(k.startswith(f"inputs.{o}.") for k in keys), any(k.startswith(f"upd.in.{o}.") for k in keys))
                for o in V4_OUTLETS}
        mon_bad = [o for o, (i, u) in outl.items() if not (i and u)]
        add("inputs_v4", bool(arch.get("inputs_v4")) and not cv and not mon_bad,
            f"smoke arch inputs_v4 {bool(arch.get('inputs_v4'))}; CUDA check v4 assertions "
            + (f"MISSING / failed {cv}" if cv else "ok")
            + "; monitor " + ", ".join(f"{o} inputs.{'yes' if i else 'NO'} upd.in.{'yes' if u else 'NO'}"
                                       for o, (i, u) in outl.items()))
    elif arch.get("inputs_v4"):
        add("inputs_v4", True, "the smoke run reads inputs v4 but line.env has no INPUTS_V4=1: not asserted", warn=True)
    if expect_device.startswith("cuda"):
        add("monitor_gpu", "sys.gpu_util" in keys, "sys.gpu_util present" if "sys.gpu_util" in keys else
            "no sys.gpu_util (pynvml / nvidia-smi reading failed)", warn=True)

    n_sessions = len(str(env.get("SMOKE_PLAN", "6 3")).split())
    pr, wa = sets
    a0 = C.eval_rows(smoke, pr["seedset"], eval_at=False)
    need = 2 if n_sessions >= 2 else 1
    n_pr = pr["games"]
    add(f"eval_{pr['tag']}", len(a0) >= need
        and all((int(r.get("games") or 0) == n_pr) if n_pr else int(r.get("games") or 0) > 0 for r in a0),
        f"{pr['seedset']} (periodic): "
        + ("; ".join(f"u{r['update']} {C.num(r['progress_mean']):.4f} ({r.get('seconds')} s)" for r in a0) or "none"))
    a10 = C.eval_rows(smoke, wa["seedset"], eval_at=True)
    pinned = [r for r in a10 if (smoke / str(r.get("checkpoint") or "-")).is_file()]
    add(f"eval_{wa['tag']}", len(a10) >= 1 and len(pinned) == len(a10),
        f"{wa['seedset']} (fixed-endpoint): "
        + ("; ".join(f"u{r['update']} {C.num(r['progress_mean']):.4f} pinned {r.get('checkpoint')}" for r in a10)
           or "none"))
    errs = [r for r in C.read_jsonl(smoke / "evals.jsonl") if r.get("error")]
    if errs:
        add("eval_errors", False, "; ".join(f"u{r.get('update')} {r.get('seedset')}: {r.get('error')}" for r in errs[:3]))

    fired = [r for r in C.read_jsonl(smoke / "alerts.jsonl") if r.get("rule") == "stage0_probe"]
    pushed = [r for r in C.read_jsonl(smoke / "alerts-pushed.jsonl") if r.get("rule") == "stage0_probe"]
    good = [r for r in pushed if r.get("pushed") == "uploaded" or (alert_dry and r.get("pushed") == "dry-run")]
    add("alert", bool(fired) and bool(good), f"fired {len(fired)}, pushed {[r.get('pushed') for r in pushed][:3]}, "
        f"objects {[r.get('object') for r in good][:2]}")

    by_s = {}
    for r in rows:
        by_s.setdefault(r.get("session"), []).append(int(r["update"]))
    ss = sorted(by_s, key=lambda x: (str(type(x)), x))
    st = C.read_json(smoke / "status.json", {}) or {}
    if n_sessions >= 2:
        res_ok = len(ss) >= 2 and min(by_s[ss[1]]) == max(by_s[ss[0]]) + 1
        add("resume", res_ok and int(st.get("update") or 0) == end,
            f"sessions {[(s, min(by_s[s]), max(by_s[s])) for s in ss]}, status update {st.get('update')}")
    else:
        add("resume", int(st.get("update") or 0) == end,
            f"one session (SMOKE_PLAN {env.get('SMOKE_PLAN')}): status update {st.get('update')} (want {end}); the "
            "resume of a session passed on the GPU in run 1", warn=int(st.get("update") or 0) == end)

    # throughput: drop each session's first row (compile, env pool fill)
    first = {s: min(v) for s, v in by_s.items()}
    tt = [C.num(r.get("t_total_s")) for r in rows if int(r["update"]) != first.get(r.get("session"))
          and C.num(r.get("t_total_s"))]
    spu = sorted(tt)[len(tt) // 2] if tt else None
    spu_src = "rows after each session's first"
    if spu is None and C.num(env.get("S_PER_UPDATE_REF")):    # a one-update smoke: its only row holds the compile
        spu, spu_src = C.num(env.get("S_PER_UPDATE_REF")), "line.env S_PER_UPDATE_REF (run 1's measured speed)"
    if spu is None and rows:          # no reference either: the single row (compile + evals included: errs slow)
        one = [C.num(r.get("t_total_s")) for r in rows if C.num(r.get("t_total_s"))]
        if one:
            spu, spu_src = max(one), "the single smoke row, compile and evaluations included"
    b = C.budget(env)
    left = max(0.0, b["train_deadline"] - now) if b["created"] else None
    proj = int(left / spu) if (spu and left is not None) else None
    min_u = int(env.get("MIN_UPDATES", 300))
    add("throughput", spu is not None and (proj is None or proj >= min_u),
        f"median {spu if spu is None else round(spu, 1)} s/update ({spu_src}); projected "
        f"{proj} updates until the training deadline (minimum {min_u})")
    expert_iteration = None
    if str(env.get("EI", "0")) == "1":
        import math
        expert_iteration = C.read_json(main / "stage0-ei.json", {}) or {}
        loss = expert_iteration.get("first_imitation_loss")
        add("expert_iteration", cc.get("ei") is True and expert_iteration.get("ok")
            and expert_iteration.get("masked_step") and expert_iteration.get("searched", 0) > 0
            and expert_iteration.get("labels", 0) > 0 and isinstance(loss, (int, float)) and math.isfinite(loss)
            and expert_iteration.get("replay_resume"),
            f"masked step {expert_iteration.get('masked_step')}, searched {expert_iteration.get('searched')}, "
            f"labels {expert_iteration.get('labels')}, seconds/state {expert_iteration.get('seconds_per_searched_state')}, "
            f"first imitation loss {loss}, replay resume {expert_iteration.get('replay_resume')}")
        # The probe above runs eager with compile off; only the smoke ran the compiled bf16 PPO step followed by
        # the imitation step on the GPU, so its rows must show the search ran and, given labels, that a step used them.
        searched = [r for r in rows if (C.num(r.get("ei_searched")) or 0) > 0]
        accepted = [r for r in rows if (C.num(r.get("ei_accepted")) or 0) > 0]

        def trainable(r):   # labels that entered the replay (the 5 % held-out diagnostic labels never train)
            added = C.num(r.get("ei_replay_added"))
            if added is None:
                added = (C.num(r.get("ei_accepted")) or 0) - (C.num(r.get("ei_diagnostic_labels")) or 0)
            return added > 0 and (C.num(r.get("ei_coef")) or 0) > 0
        usable = [r for r in rows if trainable(r)]
        imitated = [r for r in rows if (C.num(r.get("ei_active_step_share")) or 0) > 0 and C.finite(r.get("ei_imitation_kl"))]
        smoke_ei = {"rows": len(rows), "rows_searched": len(searched), "rows_accepted": len(accepted),
                    "rows_imitated": len(imitated), "rows_trainable": len(usable),
                    "searched": sum(C.num(r.get("ei_searched")) or 0 for r in rows),
                    "accepted": sum(C.num(r.get("ei_accepted")) or 0 for r in rows)}
        expert_iteration["smoke"] = smoke_ei
        counts = (f"{len(rows)} smoke rows: {len(searched)} searched ({smoke_ei['searched']:g} states), "
                  f"{len(accepted)} with accepted labels ({smoke_ei['accepted']:g}), {len(imitated)} with an imitation step")
        if not searched:
            add("expert_iteration_smoke", False, counts + ": the search phase never ran in the smoke")
        elif usable and not imitated:
            add("expert_iteration_smoke", False, counts + ": labels entered the replay but no imitation step ran")
        elif not usable:
            add("expert_iteration_smoke", False, counts + ": warning only, no label entered the replay yet, so the compiled "
                "imitation step is not proven", warn=True)
        else:
            add("expert_iteration_smoke", True, counts)
    ok = all(c["ok"] or c["warn_only"] for c in out)
    return {"pass": ok, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "s_per_update": spu,
            "projected_updates": proj, "checks": out, **({"expert_iteration": expert_iteration} if expert_iteration else {})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", required=True)
    ap.add_argument("--main", required=True)
    ap.add_argument("--line-env", required=True)
    ap.add_argument("--expect-device", default="cuda")
    ap.add_argument("--expect-compile", default="default")
    ap.add_argument("--alert-dry", action="store_true", help="accept a dry-run alert push (stub / local tests)")
    ap.add_argument("--now", type=float)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    main_run = Path(a.main)
    r = check(Path(a.smoke), main_run, C.read_env(a.line_env), a.now or time.time(), a.expect_device,
              a.expect_compile, a.alert_dry)
    for c in r["checks"]:
        tag = "ok  " if c["ok"] else ("WARN" if c["warn_only"] else "FAIL")
        print(f"{tag} {c['check']}: {c['detail']}")
    print("stage 0:", "PASS" if r["pass"] else "FAIL")
    if not a.dry_run:
        C.write_json(main_run / "stage0.json", r)
        for m in ("STAGE0_PASS", "STAGE0_FAIL"):
            (main_run / m).unlink(missing_ok=True)
        (main_run / ("STAGE0_PASS" if r["pass"] else "STAGE0_FAIL")).write_text(r["time"] + "\n")
    return 0 if r["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
