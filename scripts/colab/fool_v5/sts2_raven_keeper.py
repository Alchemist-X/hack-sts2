#!/usr/bin/env python3
"""24/7 Colab Ascension Gauntlet Supervisor for STS2 Fool RL v5 on Raven server.

Modeled directly on hack-balatro's battle-tested raven_keeper.py, with strict isolation:
  - Operates exclusively inside `/data/raven/hack-sts2-fool-v5/`
  - ONLY manages Colab sessions prefixed `sts2-fool-` (NEVER touches `balatro-*` sessions!)
  - Enforces strict `MAX_TOTAL_SESSIONS = 2` check before provisioning
  - Handles keepalive on IDLE kernels, CU spend & rate guards, 3-strike auth-error guard,
    incremental backup of logs/metrics/summary/checkpoints/A10-frozen-test JSON, and auto-resume!
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path


REM_ROOT = "/content/sts2-fool-v5/work"
SESSION_PREFIX = "sts2-fool-"
MAX_TOTAL_SESSIONS = 2

GPU_CANDIDATES = [
    ("A100", False, "sts2-fool-a100-v5"),
    ("A100", True,  "sts2-fool-a100hm-v5"),
    ("G4",   False, "sts2-fool-g4-v5"),
    ("H100", False, "sts2-fool-h100-v5"),
    ("L4",   False, "sts2-fool-l4-v5"),
    ("T4",   True,  "sts2-fool-t4hm-v5"),
    ("T4",   False, "sts2-fool-t4-v5"),
]

GPU_TIER_RANK = {
    "H100": 0,
    "G4": 1,
    "A100": 2,
    "A100-hm": 3,
    "L4": 4,
    "T4-hm": 5,
    "T4": 6,
}


def gpu_rank(label: str) -> int:
    s = (label or "").upper()
    if "H100" in s:
        return 0
    if "G4" in s or "RTX" in s:
        return 1
    if "A100" in s:
        return 3 if ("HM" in s or "HIGH" in s) else 2
    if "L4" in s:
        return 4
    if "T4" in s:
        return 5 if ("HM" in s or "HIGH" in s) else 6
    return 99


def parse_hardware_label(status_line: str) -> str:
    m = re.search(r"Hardware:\s*([A-Za-z0-9_-]+)", status_line)
    if not m:
        return ""
    hw = m.group(1)
    if "High-RAM" in status_line and hw.upper() in ("A100", "T4"):
        return f"{hw}-hm"
    return hw


def log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    print(f"[{ts}] {msg}", flush=True)


def run(cmd: list[str], timeout: int = 45, env: dict | None = None) -> tuple[int, str, str]:
    e = os.environ.copy()
    e["PATH"] = f"{Path.home() / '.local' / 'bin'}:{e.get('PATH', '')}"
    if env:
        e.update(env)
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, env=e)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", f"TIMEOUT({timeout}s)"
    except Exception as ex:
        return -2, "", repr(ex)


def clean_lines(s: str) -> list[str]:
    return [
        ln for ln in s.splitlines()
        if not ln.startswith("[colab] A new version")
        and not ln.startswith("[colab] Run 'colab")
        and not ln.startswith("[colab] To silence")
        and ln.strip()
    ]


def parse_usage_cu(uout: str) -> tuple[float | None, float | None, int | None]:
    balance: float | None = None
    rate: float | None = None
    active: int | None = None
    for ln in clean_lines(uout):
        low = ln.lower()
        if "balance" in low:
            m = re.search(r"(\d+(?:\.\d+)?)", ln.split(":", 1)[-1])
            if m:
                balance = float(m.group(1))
        if "usage rate:" in low:
            m = re.search(r"(\d+(?:\.\d+)?)", ln.split(":", 1)[-1])
            if m:
                rate = float(m.group(1))
        if "active assignments:" in low:
            m = re.search(r"(\d+)", ln.split(":", 1)[-1])
            if m:
                active = int(m.group(1))
    return balance, rate, active


def count_active_sessions() -> tuple[int, list[str]]:
    _, sout, _ = run(["colab", "--auth=adc", "sessions"], timeout=30)
    names: list[str] = []
    for ln in clean_lines(sout):
        m = re.match(r"^\[([^\]]+)\]", ln)
        if m:
            names.append(m.group(1))
    return len(names), names


def ensure_shared_perms(work_dir: Path) -> None:
    subprocess.run(["chmod", "-R", "a+rX,g+rwX", str(work_dir)], check=False, stderr=subprocess.DEVNULL)


def dl(session: str, rem: str, loc: Path, timeout: int = 120, only_if_changed: bool = False) -> tuple[bool, int | str]:
    loc.parent.mkdir(parents=True, exist_ok=True)
    tmp = loc.with_name(loc.name + ".part")
    rc, _, err = run(["colab", "--auth=adc", "download", "-s", session, rem, str(tmp)], timeout=timeout)
    if rc == 0 and tmp.exists() and tmp.stat().st_size > 0:
        if only_if_changed and loc.exists() and loc.stat().st_size == tmp.stat().st_size:
            h_old = hashlib.sha256(loc.read_bytes()).hexdigest()
            h_new = hashlib.sha256(tmp.read_bytes()).hexdigest()
            if h_old == h_new:
                tmp.unlink()
                return True, loc.stat().st_size
        os.replace(tmp, loc)
        os.chmod(loc, 0o664)
        return True, loc.stat().st_size
    if tmp.exists():
        tmp.unlink()
    return False, err[-140:]


def stop_session(session: str) -> None:
    if not session or not session.startswith(SESSION_PREFIX):
        log(f"REFUSING to stop non-sts2-fool session '{session}'!")
        return
    log(f"STOPPING Colab session '{session}'...")
    rc, out, err = run(["colab", "--auth=adc", "stop", "-s", session], timeout=60)
    log(f"stop rc={rc} out={' | '.join(clean_lines(out))[-160:]} err={err[-120:]}")


def pick_resume(work_dir: Path, state: dict, args: argparse.Namespace) -> tuple[int, Path | None]:
    ckpt_dir = work_dir / "checkpoints"
    stages = [int(x) for x in args.stages.split(",")]
    # Check highest stage with an existing best_w or champion checkpoint
    for asc in sorted(stages, reverse=True):
        if asc < args.start_asc:
            continue
        champ = ckpt_dir / f"a{asc}_champion.pt"
        if champ.exists() and champ.stat().st_size > 1_000_000:
            next_stages = [s for s in stages if s > asc]
            if next_stages:
                return next_stages[0], champ
            return asc, champ
        bw = ckpt_dir / f"a{asc}_best_w.pt"
        lbw = ckpt_dir / f"a{asc}_live_best_w.pt"
        bw_ok = bw.exists() and bw.stat().st_size > 1_000_000
        lbw_ok = lbw.exists() and lbw.stat().st_size > 1_000_000
        if bw_ok and lbw_ok:
            # Prefer mid-round live_best_w.pt if it is meaningfully newer than end-of-round best_w.pt
            if lbw.stat().st_mtime > bw.stat().st_mtime + 60.0:
                return asc, lbw
            return asc, bw
        if bw_ok:
            return asc, bw
        if lbw_ok:
            return asc, lbw
    if args.init_ckpt and Path(args.init_ckpt).exists():
        return args.start_asc, Path(args.init_ckpt)
    return args.start_asc, None


def launch_on_session(
    sess: str,
    label: str,
    work_dir: Path,
    state: dict,
    rem_min: float,
    args: argparse.Namespace,
) -> bool:
    bundle_tar = work_dir / "bundle" / "sts2-fool-v5.tar.gz"
    if not bundle_tar.exists():
        log(f"ERROR: missing bundle {bundle_tar}")
        return False

    start_asc, ckpt_path = pick_resume(work_dir, state, args)
    launch_idx = int(state.get("launch_count", 0))
    seed_epoch_eff = args.seed_epoch + launch_idx * 50

    log(
        f"  Launching on {label} ({sess}): start_asc=A{start_asc} ckpt={ckpt_path.name if ckpt_path else 'SCRATCH'} "
        f"rem={rem_min:.0f}m round={args.round_minutes:.0f}m seed_epoch={seed_epoch_eff}"
    )
    run(["colab", "--auth=adc", "status", "-s", sess], timeout=30)

    uploads = [(bundle_tar, "/content/sts2-fool-v5.tar.gz")]
    if ckpt_path is not None:
        uploads.append((ckpt_path, "/content/resume_init.pt"))
    sum_loc = work_dir / "gauntlet_summary.json"
    if sum_loc.exists() and sum_loc.stat().st_size > 10:
        uploads.append((sum_loc, "/content/resume_summary.json"))

    for loc, rem in uploads:
        ok = False
        for attempt in range(1, 4):
            urc, uout, uerr = run(["colab", "--auth=adc", "upload", "-s", sess, str(loc), rem], timeout=240)
            if urc == 0:
                ok = True
                break
            log(f"  upload {rem} attempt {attempt}/3 failed (rc={urc}): {(uerr or uout)[-140:]}")
            time.sleep(5)
        if not ok:
            return False

    # Build optional flags cleanly with no blank lines in shell script
    opt_lines = []
    if ckpt_path is not None:
        opt_lines.append("  --init-ckpt /content/resume_init.pt \\\\")
    if args.compile:
        opt_lines.append("  --compile \\\\")
    opt_block = ("\n".join(opt_lines) + "\n") if opt_lines else ""

    # Auto-scale minibatch for 16GB T4 vs 24-80GB L4/A100/H100
    mb_eff = min(args.minibatch_size, 2048) if "T4" in label.upper() else args.minibatch_size
    cmd_mb = str(mb_eff)
    launch_py = Path("/tmp/sts2_fool_v5_launch.py")
    launch_py.write_text(f"""import os, shutil, subprocess
os.makedirs("/content/sts2-fool-v5", exist_ok=True)
os.makedirs("{REM_ROOT}", exist_ok=True)
if os.path.exists("/content/resume_summary.json") and not os.path.exists("{REM_ROOT}/gauntlet_summary.json"):
    shutil.copy2("/content/resume_summary.json", "{REM_ROOT}/gauntlet_summary.json")
subprocess.check_call(["tar", "-xzf", "/content/sts2-fool-v5.tar.gz", "-C", "/content/sts2-fool-v5"])
ncpu = int(subprocess.check_output("nproc", shell=True, text=True).strip())
spec = subprocess.check_output("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader && echo CPUS=$(nproc) && free -h | head -n 2 && ldd --version | head -n 1", shell=True, text=True)
print(spec.strip())
sh = f'''#!/usr/bin/env bash
set -euo pipefail
trap 'touch /content/sts2_fool_v5.done' EXIT
export PYTHONUNBUFFERED=1
export DOTNET_GCTotalPhysicalMemory=17179869184
export STS2VEC_AOT_LIB=/content/sts2-fool-v5/lib/Sts2Sim.Vec.so
export PYTHONPATH=/content/sts2-fool-v5/sim/tools/vec:/content/sts2-fool-v5/sim/tools/train
echo "=== [STS2 Fool v5 {args.wave_tag} {label} ncpu={{ncpu}} start=A{start_asc} seed_epoch={seed_epoch_eff}] $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
python3 -u -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none')"
python3 -u -m fool_v5.gauntlet \\\\
  --work-dir {REM_ROOT} \\\\
  --seedsets-dir /content/sts2-fool-v5/seedsets \\\\
  --wave-tag {args.wave_tag} \\\\
  --stages {args.stages} \\\\
  --start-asc {start_asc} \\\\
  --a10-target-wr {args.a10_target_wr:.4f} \\\\
  --dll /content/sts2-fool-v5/lib/Sts2Sim.Vec.so \\\\
  --seed-epoch {seed_epoch_eff} \\\\
  --round-minutes {args.round_minutes:.1f} \\\\
  --max-total-minutes {max(15.0, rem_min - 5.0):.1f} \\\\
  --round-steps {args.round_steps} \\\\
  --num-envs {args.num_envs} \\\\
  --group-size {args.group_size} \\\\
  --rollout-len {args.rollout_len} \\\\
  --minibatch-size {cmd_mb} \\\\
  --ppo-epochs {args.ppo_epochs} \\\\
  --threads {{ncpu}} \\\\
  --d-model {args.d_model} \\\\
  --eval-every {args.eval_every} \\\\
{opt_block}  --dev-games 128
touch /content/sts2_fool_v5.done
'''
open("/content/run_sts2_fool_v5.sh", "w").write(sh)
os.chmod("/content/run_sts2_fool_v5.sh", 0o755)
if os.path.exists("/content/sts2_fool_v5.done"): os.remove("/content/sts2_fool_v5.done")
with open("/content/sts2_fool_v5.log", "wb") as lf:
    p = subprocess.Popen(["bash", "/content/run_sts2_fool_v5.sh"], stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True)
open("/content/sts2_fool_v5.pid", "w").write(str(p.pid))
print("LAUNCHED pid=", p.pid)
""")
    erc, eout, eerr = run(["colab", "--auth=adc", "exec", "-s", sess, "--timeout", "120", "-f", str(launch_py)], timeout=140)
    if erc != 0:
        log(f"  exec launch failed rc={erc}: {eerr[-220:]}")
        return False
    log(f"  LAUNCH OK: {' | '.join(clean_lines(eout))[-260:]}")
    state["launch_count"] = launch_idx + 1
    state["session"] = sess
    state["gpu_label"] = label
    state["active_seed_epoch"] = seed_epoch_eff
    return True


def provision_and_launch(
    work_dir: Path, state: dict, rem_min: float, args: argparse.Namespace, *, baseline_other_rate: float | None = None
) -> str | None:
    n_act, names = count_active_sessions()
    if n_act >= MAX_TOTAL_SESSIONS:
        log(f"[provision] Already {n_act} active Colab sessions ({names}) >= MAX_TOTAL_SESSIONS={MAX_TOTAL_SESSIONS}; waiting!")
        return None
    if baseline_other_rate is None:
        _, u0, _ = run(["colab", "--auth=adc", "usage"], timeout=25)
        _, r0, _ = parse_usage_cu(u0)
        baseline_other_rate = float(r0 or 0.0)
    for gpu, hm, sess in GPU_CANDIDATES:
        cmd = ["colab", "--auth=adc", "new", "--gpu", gpu, "-s", sess]
        if hm:
            cmd.append("--high-mem")
        label = f"{gpu}{'-hm' if hm else ''}"
        log(f"[provision] Trying {label} ({sess})...")
        rc, out_p, err = run(cmd, timeout=70, env={"COLAB_CLI_ASSIGN_RETRIES": "0"})
        if rc != 0:
            log(f"  {label} unavailable (rc={rc}): {(err or out_p)[-140:]}")
            continue
        _, uout, _ = run(["colab", "--auth=adc", "usage"], timeout=30)
        bal, rate, active = parse_usage_cu(uout)
        if bal is not None:
            state.setdefault("start_balance_cu", bal)
            state["last_balance_cu"] = bal
        est_self_rate = max(0.0, float(rate) - baseline_other_rate) if rate is not None else None
        if est_self_rate is not None and est_self_rate > args.max_self_rate:
            log(f"  {label} est_self_rate={est_self_rate:.2f}/hr > {args.max_self_rate:.2f} cap; stopping {sess}.")
            stop_session(sess)
            continue
        log(f"  ASSIGNED {label} ({sess}): bal={bal} CU, est_self_rate={est_self_rate}/hr, total_rate={rate}/hr, active={active}")
        if est_self_rate is not None:
            state["self_rate_cu_hr"] = round(est_self_rate, 2)
        if launch_on_session(sess, label, work_dir, state, rem_min, args):
            return sess
        stop_session(sess)
        return None
    return None


def try_upgrade_gpu(
    old_sess: str,
    work_dir: Path,
    state: dict,
    rem_min: float,
    args: argparse.Namespace,
    *,
    at_round_boundary: bool = False,
) -> str | None:
    """Fast automatic GPU upgrade detector targeting A100 (and A100-hm/G4/H100), every --upgrade-interval seconds!

    - Always attempts a zero-downtime probe FIRST (never interrupts old_sess on miss!).
      On snatch, verifies net self rate <= max_self_rate, syncs latest weights from old_sess,
      launches v5.1 on the faster VM, and IMMEDIATELY stops old_sess so steady-state active sessions
      remains strictly <= MAX_TOTAL_SESSIONS.
    - If zero-downtime probe fails due to session-slot limits AND we are at a clean round boundary,
      briefly releases ONLY our own sts2-fool-* slot to probe A100/A100-hm/G4/H100 with immediate L4 fallback.
      NEVER touches non-sts2-fool sessions (e.g. balatro-*)!
    """
    cur_label = str(state.get("gpu_label") or "")
    cur_rank = gpu_rank(cur_label)
    if cur_rank < int(args.upgrade_below_rank):
        return None
    faster = [
        c for c in GPU_CANDIDATES
        if gpu_rank(f"{c[0]}{'-hm' if c[1] else ''}") < cur_rank and c[2] != old_sess
    ]
    if not faster:
        return None

    n_act, names = count_active_sessions()
    state["last_upgrade_probe_epoch"] = time.time()

    # Path 1: Zero-downtime probe every --upgrade-interval (e.g. 5 min) — zero disruption to running L4 on miss!
    _, u0, _ = run(["colab", "--auth=adc", "usage"], timeout=25)
    _, total_before, _ = parse_usage_cu(u0)
    log(f"[GPU-UPGRADE] Probing target A100+ faster than {cur_label or old_sess} (active={n_act}, boundary={at_round_boundary})...")
    slot_blocked = False
    for gpu, hm, new_sess in faster:
        cmd = ["colab", "--auth=adc", "new", "--gpu", gpu, "-s", new_sess]
        if hm:
            cmd.append("--high-mem")
        label = f"{gpu}{'-hm' if hm else ''}"
        rc, out_p, err = run(cmd, timeout=70, env={"COLAB_CLI_ASSIGN_RETRIES": "0"})
        if rc != 0:
            msg = (err or out_p)[-160:]
            log(f"  [GPU-UPGRADE] {label} unavailable (rc={rc}): {msg}")
            low_m = msg.lower()
            if "too many" in low_m or "maximum" in low_m or "active session" in low_m or "simultaneous" in low_m:
                slot_blocked = True
            continue
        _, uout, _ = run(["colab", "--auth=adc", "usage"], timeout=30)
        bal, total_after, _ = parse_usage_cu(uout)
        est_new_rate = max(0.0, float(total_after) - float(total_before or 0.0)) if total_after is not None else None
        if est_new_rate is not None and est_new_rate > args.max_self_rate:
            log(f"  [GPU-UPGRADE] {label} est_rate={est_new_rate:.2f}/hr > {args.max_self_rate:.2f} cap; stopping {new_sess}.")
            stop_session(new_sess)
            continue
        log(f"*** [GPU-UPGRADE] SNATCHED {label} ({new_sess}, est_rate={est_new_rate}/hr)! Syncing latest weights from {old_sess}... ***")
        sync_all(old_sess, work_dir, state, args)
        if est_new_rate is not None:
            state["self_rate_cu_hr"] = round(est_new_rate, 2)
        ok = launch_on_session(new_sess, label, work_dir, state, rem_min, args)
        if not ok:
            log(f"  [GPU-UPGRADE] Handoff launch on {new_sess} failed; stopping {new_sess} and keeping {old_sess}!")
            stop_session(new_sess)
            return None
        stop_session(old_sess)
        state["gpu_upgrades"] = int(state.get("gpu_upgrades", 0)) + 1
        log(f"*** [GPU-UPGRADE SUCCESS] Migrated {old_sess} ({cur_label}) -> {new_sess} ({label}); slower VM stopped! ***")
        return new_sess

    # Path 2: At a clean round boundary, if we couldn't snatch while holding L4 (or slot limit blocked),
    # briefly release our L4 slot to deploy the newest bundle + retry A100+ with instant L4 fallback!
    if at_round_boundary:
        log(
            f"*** [GPU-UPGRADE @ ROUND BOUNDARY] Active={n_act} ({names}, slot_blocked={slot_blocked}); "
            f"syncing {old_sess} ({cur_label}) then probing A100+ with instant L4 fallback! ***"
        )
        sync_all(old_sess, work_dir, state, args)
        stop_session(old_sess)
        time.sleep(3)
        _, u_base, _ = run(["colab", "--auth=adc", "usage"], timeout=25)
        _, other_rate, _ = parse_usage_cu(u_base)
        other_rate_f = float(other_rate or 0.0)
        new_sess = provision_and_launch(work_dir, state, rem_min, args, baseline_other_rate=other_rate_f)
        if new_sess is not None:
            new_lbl = str(state.get("gpu_label") or "")
            if gpu_rank(new_lbl) < cur_rank:
                state["gpu_upgrades"] = int(state.get("gpu_upgrades", 0)) + 1
                log(f"*** [GPU-UPGRADE SUCCESS @ BOUNDARY] Upgraded {cur_label} -> {new_lbl} ({new_sess})! ***")
            else:
                log(f"[GPU-UPGRADE @ BOUNDARY] Faster GPUs busy; cleanly resumed with latest bundle on {new_lbl} ({new_sess}).")
            return new_sess
        log("[GPU-UPGRADE @ BOUNDARY] Provision deferred; keeper will retry on next tick.")
        state["session"] = "auto"
        return "auto"

    log(f"[GPU-UPGRADE] No A100+ available yet; continuing smoothly on {old_sess} ({cur_label}).")
    return None


def sync_all(session: str, work_dir: Path, state: dict, args: argparse.Namespace) -> tuple[bool, bool, bool]:
    """Returns (alive, done, goal_achieved)."""
    if not session or session == "auto":
        return False, False, False

    rc_s, out_s, err_s = run(["colab", "--auth=adc", "status", "-s", session], timeout=35)
    lines_s = clean_lines(out_s)
    if "unauthorized" in (err_s + "\n" + out_s).lower():
        state["auth_err_streak"] = int(state.get("auth_err_streak", 0)) + 1
        log(f"AUTH ERROR (streak={state['auth_err_streak']}): {err_s[-140:]}")
        return False, False, False
    state["auth_err_streak"] = 0
    if rc_s != 0 or any("not found" in ln.lower() for ln in lines_s):
        log(f"SESSION LOST ({session}) rc={rc_s} lines={lines_s}")
        return False, False, False

    log("STATUS: " + lines_s[0])
    hw_lbl = parse_hardware_label(lines_s[0])
    if hw_lbl:
        state["gpu_label"] = hw_lbl
    pid_alive = True
    done_flag = False
    if any("Status: IDLE" in ln for ln in lines_s):
        ka = Path("/tmp/sts2_fool_v5_ka.py")
        ka.write_text(
            "import os\n"
            "p=open('/content/sts2_fool_v5.pid').read().strip() if os.path.exists('/content/sts2_fool_v5.pid') else ''\n"
            "alive=False\n"
            "if p.isdigit() and os.path.exists(f'/proc/{p}/status'):\n"
            "    st=open(f'/proc/{p}/status').read()\n"
            "    alive=('State:\\tZ' not in st)\n"
            "print('KA', 'pid='+p, 'alive='+str(alive), 'done='+str(os.path.exists('/content/sts2_fool_v5.done')))\n"
        )
        rk, kout, kerr = run(["colab", "--auth=adc", "exec", "-s", session, "-f", str(ka)], timeout=35)
        klines = clean_lines(kout)
        if rk == 0 and klines:
            log("KEEPALIVE: " + klines[-1])
            if "alive=False" in klines[-1]:
                pid_alive = False
            if "done=True" in klines[-1]:
                done_flag = True
        else:
            log(f"KEEPALIVE warn rc={rk}: {kerr[-120:]}")

    _, uout, _ = run(["colab", "--auth=adc", "usage"], timeout=25)
    bal, rate, active = parse_usage_cu(uout)
    if bal is not None:
        state.setdefault("start_balance_cu", bal)
        state["last_balance_cu"] = bal
        state["cu_spent_total_acct"] = round(float(state["start_balance_cu"]) - bal, 2)
    log(f"USAGE: bal={bal} CU rate={rate}/hr active={active}")

    # Download logs & summary
    tag = f"{args.wave_tag}_r{max(0, int(state.get('launch_count', 1)) - 1)}"
    ok_log, _ = dl(session, "/content/sts2_fool_v5.log", work_dir / "logs" / f"gauntlet_{tag}.log", 60)
    if ok_log:
        shutil.copy2(work_dir / "logs" / f"gauntlet_{tag}.log", work_dir / "logs" / "gauntlet_latest.log")
        tail = (work_dir / "logs" / "gauntlet_latest.log").read_text(errors="replace").splitlines()[-6:]
        for ln in tail:
            log(f"  | {ln[:170]}")

    sum_loc = work_dir / "gauntlet_summary.json"
    ok_sum, _ = dl(session, f"{REM_ROOT}/gauntlet_summary.json", sum_loc, 35)
    goal_achieved = False
    if ok_sum:
        sm = json.loads(sum_loc.read_text())
        backed = state.setdefault("backed_stage_best", {})
        for sk, sr in sm.get("stages", {}).items():
            asc = int(sr["ascension"])
            bv = float(sr.get("best_val_wr", 0.0))
            bp = float(sr.get("best_val_prog", 0.0))
            log(f"  Stage {sk}: cleared={sr.get('cleared')} val_wr={bv:.4f} val_prog={bp:.4f} rounds={sr.get('rounds',0)} test_ab2={sr.get('test_ab2_wr','-')}")
            score = bv + 0.001 * bp
            if score > float(backed.get(sk, -1.0)):
                ok_bw, bsz = dl(session, f"{REM_ROOT}/a{asc}_best_w.pt", work_dir / "checkpoints" / f"a{asc}_best_w.pt", 180)
                if ok_bw and isinstance(bsz, int) and bsz > 1_000_000:
                    backed[sk] = score
                    log(f"  [BACKUP] a{asc}_best_w.pt ({bsz/1e6:.1f} MB, wr={bv:.4f})")
            # Also sync mid-round live best_w.pt and end-of-round latest_w.pt (only overwrite if content changed so mtime stays truthful!)
            dl(session, f"{REM_ROOT}/a{asc}_live_best_w.pt", work_dir / "checkpoints" / f"a{asc}_live_best_w.pt", 180, only_if_changed=True)
            dl(session, f"{REM_ROOT}/a{asc}_latest_w.pt", work_dir / "checkpoints" / f"a{asc}_latest_w.pt", 180, only_if_changed=True)
            if sr.get("cleared"):
                cp = work_dir / "checkpoints" / f"a{asc}_champion.pt"
                if not cp.exists():
                    ok_c, csz = dl(session, f"{REM_ROOT}/a{asc}_champion.pt", cp, 180)
                    if ok_c:
                        log(f"  [CHAMPION] a{asc}_champion.pt ({csz/1e6:.1f} MB)")
            if asc == 10 and float(sr.get("test_ab2_wr", 0.0)) >= 0.50:
                dl(session, f"{REM_ROOT}/a10_test_ab2_512.json", work_dir / "reports" / "a10_test_ab2_512.json", 35)
                dl(session, f"{REM_ROOT}/a10_best_w.pt", work_dir / "checkpoints" / "a10_best_w.pt", 180)
                if sr.get("cleared") and float(sr.get("test_ab2_wr", 0.0)) >= args.a10_target_wr:
                    goal_achieved = True

    ensure_shared_perms(work_dir)
    if done_flag or (not pid_alive):
        log(f"Detected completion (done={done_flag}, pid_alive={pid_alive}).")
        return True, True, goal_achieved
    return True, False, goal_achieved


def main() -> None:
    ap = argparse.ArgumentParser(description="STS2 Fool RL v5 Raven Colab Keeper")
    ap.add_argument("--work-dir", type=Path, default=Path("/data/raven/hack-sts2-fool-v5"))
    ap.add_argument("--session", default="auto")
    ap.add_argument("--wave-tag", default="v5w1")
    ap.add_argument("--stages", default="0,5,7,8,9,10")
    ap.add_argument("--start-asc", type=int, default=0)
    ap.add_argument("--a10-target-wr", type=float, default=0.54)
    ap.add_argument("--init-ckpt", default=None)
    ap.add_argument("--seed-epoch", type=int, default=1)
    ap.add_argument("--round-minutes", type=float, default=75.0)
    ap.add_argument("--round-steps", type=int, default=40_000_000)
    ap.add_argument("--num-envs", type=int, default=512)
    ap.add_argument("--group-size", type=int, default=8)
    ap.add_argument("--rollout-len", type=int, default=128)
    ap.add_argument("--minibatch-size", type=int, default=4096)
    ap.add_argument("--ppo-epochs", type=int, default=3)
    ap.add_argument("--d-model", type=int, default=256)
    ap.add_argument("--eval-every", type=int, default=20)
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--max-wall-hours", type=float, default=24.0)
    ap.add_argument("--auto-resume", action="store_true")
    ap.add_argument("--launch-existing", action="store_true", help="Upload & launch onto --session before entering sync loop")
    ap.add_argument("--upgrade-gpu", action="store_true", default=True, help="Auto-probe faster GPUs (H100/G4/A100) when on L4/T4")
    ap.add_argument("--no-upgrade-gpu", dest="upgrade_gpu", action="store_false")
    ap.add_argument("--upgrade-interval", type=int, default=300, help="Min seconds between faster-GPU upgrade probes (default 300s = 5 min)")
    ap.add_argument("--upgrade-below-rank", type=int, default=4, help="Probe upgrade when current GPU rank >= this (4=L4/T4)")
    ap.add_argument("--max-self-rate", type=float, default=12.5, help="Max CU/hr for our own sts2-fool session")
    args = ap.parse_args()

    work_dir: Path = args.work_dir
    for sub in ("logs", "checkpoints", "reports", "bundle"):
        (work_dir / sub).mkdir(parents=True, exist_ok=True)
    state_path = work_dir / "keeper_state.json"
    state: dict = {"started_epoch": time.time(), "launch_count": 0, "session": args.session}
    if state_path.exists():
        try:
            old = json.loads(state_path.read_text())
            state.update(old)
        except Exception:
            pass
    if args.session != "auto":
        state["session"] = args.session
    # Initialize seen_rounds_for_upgrade from existing summary so restarts never false-trigger on old rounds
    if "seen_rounds_for_upgrade" not in state:
        sum_init = work_dir / "gauntlet_summary.json"
        if sum_init.exists():
            try:
                sm0 = json.loads(sum_init.read_text())
                state["seen_rounds_for_upgrade"] = int(
                    sm0.get("total_rounds_done", sum(int(v.get("rounds", 0)) for v in sm0.get("stages", {}).values()))
                )
            except Exception:
                state["seen_rounds_for_upgrade"] = 0
        else:
            state["seen_rounds_for_upgrade"] = 0

    def save_state():
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2))
        os.replace(tmp, state_path)

    t0 = time.time()
    max_wall_s = args.max_wall_hours * 3600.0
    log(f"=== STS2 FOOL V5 KEEPER STARTED wave={args.wave_tag} stages={args.stages} max_wall={args.max_wall_hours}h ===")

    if args.launch_existing and args.session != "auto":
        if launch_on_session(args.session, args.session, work_dir, state, max_wall_s / 60.0, args):
            save_state()
            time.sleep(min(90, args.interval))
        else:
            log(f"Failed initial launch on existing session {args.session}; falling back to auto.")
            state["session"] = "auto"
            save_state()

    while True:
        elapsed_s = time.time() - t0
        rem_min = max(0.0, (max_wall_s - elapsed_s) / 60.0)
        sess = str(state.get("session") or "auto")
        log(f"--- TICK elapsed={elapsed_s/60.0:.1f}m rem={rem_min:.1f}m session={sess} ---")

        if sess == "auto":
            if rem_min < 15.0:
                log("Wall budget exhausted before launch; exiting.")
                break
            new_sess = provision_and_launch(work_dir, state, rem_min, args)
            save_state()
            if new_sess is None:
                time.sleep(180)
                continue
            time.sleep(args.interval)
            continue

        alive, done, goal_achieved = sync_all(sess, work_dir, state, args)
        save_state()

        if int(state.get("auth_err_streak", 0)) >= 3:
            log("Stopping keeper after 3 consecutive auth errors.")
            break

        if goal_achieved:
            log("GOAL ACHIEVED! Stopping Colab session cleanly.")
            stop_session(sess)
            state["session"] = "auto"
            save_state()
            break

        if not alive:
            state["session"] = "auto"
            save_state()
            if args.auto_resume and rem_min >= 20.0:
                log("Auto-resuming on a fresh Colab session...")
                continue
            break

        if done or rem_min <= 4.0:
            log(f"Stopping session '{sess}' (done={done}, rem_min={rem_min:.1f}m)...")
            stop_session(sess)
            state["session"] = "auto"
            save_state()
            if done and args.auto_resume and rem_min >= 30.0:
                # Re-check if A10 not yet cleared; if not, continue next wave automatically
                sum_loc = work_dir / "gauntlet_summary.json"
                if sum_loc.exists():
                    sm = json.loads(sum_loc.read_text())
                    if sm.get("stages", {}).get("A10", {}).get("cleared"):
                        log("A10 already cleared in summary; exiting keeper cleanly.")
                        break
                log("A10 not yet cleared and wall budget remains; launching continuation!")
                continue
            break

        # Automatic GPU upgrade probe (Balatro v4.3 style + 2-slot-safe round-boundary detection!)
        if args.upgrade_gpu and rem_min >= 45.0:
            cur_rank = gpu_rank(str(state.get("gpu_label") or ""))
            if cur_rank >= int(args.upgrade_below_rank):
                now_ep = time.time()
                last_probe = float(state.get("last_upgrade_probe_epoch", 0.0))
                # Detect freshly completed round boundary from gauntlet_summary.json!
                at_boundary = False
                sum_loc = work_dir / "gauntlet_summary.json"
                if sum_loc.exists():
                    try:
                        sm = json.loads(sum_loc.read_text())
                        tot_rnds = int(sm.get("total_rounds_done", sum(int(v.get("rounds", 0)) for v in sm.get("stages", {}).values())))
                        last_fin = float(sm.get("last_round_finished_epoch", 0.0))
                        prev_seen_rnds = int(state.get("seen_rounds_for_upgrade", 0))
                        # Round boundary if rounds increased AND finished recently (or no timestamp yet)
                        if tot_rnds > prev_seen_rnds and (last_fin == 0.0 or (now_ep - last_fin) <= 900.0):
                            at_boundary = True
                            state["seen_rounds_for_upgrade"] = tot_rnds
                    except Exception:
                        pass

                if at_boundary or (now_ep - last_probe >= args.upgrade_interval):
                    upgraded = try_upgrade_gpu(sess, work_dir, state, rem_min, args, at_round_boundary=at_boundary)
                    save_state()
                    if upgraded is not None:
                        time.sleep(min(120, args.interval))
                        continue

        time.sleep(args.interval)

    log("=== STS2 FOOL V5 KEEPER EXITED ===")


if __name__ == "__main__":
    main()
