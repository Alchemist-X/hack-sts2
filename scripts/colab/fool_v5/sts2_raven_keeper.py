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
    ("H100", False, "sts2-fool-h100-v5"),
    ("G4",   False, "sts2-fool-g4-v5"),
    ("A100", False, "sts2-fool-a100-v5"),
    ("A100", True,  "sts2-fool-a100hm-v5"),
    ("L4",   False, "sts2-fool-l4-v5"),
    ("T4",   True,  "sts2-fool-t4hm-v5"),
    ("T4",   False, "sts2-fool-t4-v5"),
]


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


def dl(session: str, rem: str, loc: Path, timeout: int = 120) -> tuple[bool, int | str]:
    loc.parent.mkdir(parents=True, exist_ok=True)
    tmp = loc.with_name(loc.name + ".part")
    rc, _, err = run(["colab", "--auth=adc", "download", "-s", session, rem, str(tmp)], timeout=timeout)
    if rc == 0 and tmp.exists() and tmp.stat().st_size > 0:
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
        if bw.exists() and bw.stat().st_size > 1_000_000:
            return asc, bw
        lbw = ckpt_dir / f"a{asc}_live_best_w.pt"
        if lbw.exists() and lbw.stat().st_size > 1_000_000:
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
    launch_py.write_text(f"""import os, subprocess
os.makedirs("/content/sts2-fool-v5", exist_ok=True)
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


def provision_and_launch(work_dir: Path, state: dict, rem_min: float, args: argparse.Namespace) -> str | None:
    n_act, names = count_active_sessions()
    if n_act >= MAX_TOTAL_SESSIONS:
        log(f"[provision] Already {n_act} active Colab sessions ({names}) >= MAX_TOTAL_SESSIONS={MAX_TOTAL_SESSIONS}; waiting!")
        return None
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
        log(f"  ASSIGNED {label} ({sess}): bal={bal} CU, total_rate={rate}/hr, active={active}")
        if launch_on_session(sess, label, work_dir, state, rem_min, args):
            return sess
        stop_session(sess)
        return None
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
            # Also sync mid-round live best_w.pt so zero progress is lost on preemption!
            dl(session, f"{REM_ROOT}/a{asc}_live_best_w.pt", work_dir / "checkpoints" / f"a{asc}_live_best_w.pt", 180)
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

        time.sleep(args.interval)

    log("=== STS2 FOOL V5 KEEPER EXITED ===")


if __name__ == "__main__":
    main()
