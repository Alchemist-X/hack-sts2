"""EI launcher contract, exercised without a GPU, torch or remote commands."""
import importlib.util
import io
import json
import os
import time
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("fool_ei",HERE/"fool_ei.py")
E=importlib.util.module_from_spec(spec);spec.loader.exec_module(E)


class ExpertIterationLauncherTests(unittest.TestCase):
    def test_knobs_validation(self):
        self.assertEqual(E.settings({})["ei_states"],24)
        self.assertEqual(E.settings({})["ei_share"],.3)
        for values in ({"EI":"2"},{"EI_USES":"5"},{"EI_SHARE":"1"},{"EI_K":"1"},
                       {"EI_AUDIT_FRACTION":"nan"},{"EI_R":"0"},{"EI_TEMPERATURE":"0"}):
            with self.assertRaises(ValueError):E.settings(values)

    def test_whitelist_and_chain_flags(self):
        provision=(HERE/"fool_provision.sh").read_text()
        chain=(HERE/"fool_chain.sh").read_text()
        self.assertIn('fool_ei.py" bundle',provision)
        for key in E.KNOBS:
            self.assertIn(key,provision)
            self.assertIn(key,chain)
        self.assertIn('EXTRA_A+=("${EI_FLAGS[@]}")',chain)
        self.assertIn('"expert_iteration"', (HERE/"fool_smoke_check.py").read_text())

    def test_dry_run_enabled_and_disabled(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"line.env"
            common='BUNDLE=/tmp/bundle\nRUN=/tmp/run\nSTUDENT=/tmp/start.pt\nCREATED=1800000000\n'
            for enabled in (0,1):
                path.write_text(common+f'EI={enabled}\nEI_SHARE=0.3\nEI_USES=3\n')
                result=subprocess.run(['bash',str(HERE/'fool_chain.sh'),str(path),'--dry-run'],capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn(f'EI={enabled} settings=',result.stdout)
                self.assertIn('--ei-share 0.3' if enabled else '--no-ei',result.stdout)
                self.assertIn('--ei-uses 3' if enabled else '--no-ei',result.stdout)
                self.assertIn('network alone on periodic 512 and final set',result.stdout)
                self.assertIn('S1 on the first 128 final games',result.stdout)
                self.assertEqual(list(Path(td).iterdir()),[path])

    def test_real_chain_ei_stage0_success_and_failure(self):
        for ok in (True, False):
            with self.subTest(ok=ok), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                run = root / "runs" / "r1"
                student = root / "student.pt"
                student.write_text("stub")
                values = dict(BUNDLE=root / "bundle", RUN=run, STUDENT=student, CREATED=int(time.time()) - 600,
                    STS=root / "sts", SYNC=0, DEVICE="cpu", TAG="ei", EI=1, EXTRA="--no-ei",
                    TRAIN=f"python3 {HERE}/tests/stubs.py train", EV=f"python3 {HERE}/tests/stubs.py ev",
                    CUDA_CHECK=f"python3 {HERE}/tests/stubs.py cuda", EI_CHECK=f"python3 {HERE}/tests/stubs.py ei-check",
                    START_MODE="checkpoint", SMOKE_PLAN="1", SMOKE_EVERY=1, SMOKE_AT_EVERY=1,
                    EVAL_EVERY=20, EVAL_AT_EVERY=60, WARM_U=0, WD_POLL=1, STATUS_EVERY_S=1,
                    SESSION_MAX=1, RECONT_H=0, RETRY_SLEEPS="0", LR_PLAN="0.0001:1", MIN_UPDATES=0,
                    START_MARGIN_S=0)
                spec = root / "line.env"
                spec.write_text("\n".join(f'{k}="{v}"' for k,v in values.items()) + "\n")
                calls = root / "calls"
                process = subprocess.run(["bash",str(HERE / "fool_chain.sh"),str(spec)],
                    env=dict(os.environ,STUB_EI_OK=str(int(ok)),STUB_CALLS=str(calls)),
                    capture_output=True,text=True,timeout=60)
                self.assertTrue(process.stdout.rstrip().endswith(": done"),process.stdout + process.stderr)
                if ok:
                    self.assertEqual(process.returncode,0,process.stdout + process.stderr)
                    stage0 = json.loads((run / "stage0.json").read_text())
                    self.assertTrue(stage0["pass"])
                    self.assertEqual(stage0["expert_iteration"]["seconds_per_searched_state"],.123)
                    self.assertTrue(all("ei=1" in line for line in calls.read_text().splitlines()))
                    self.assertIn("Expert Iteration", (run / "final" / "summary.md").read_text())
                else:
                    self.assertNotEqual(process.returncode,0)
                    self.assertFalse(calls.exists())
                    self.assertTrue((run / "STAGE0_FAIL").exists())

    def test_bundle_refuses_missing_ei_and_accepts_new_wheels(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'bundle.tar.gz'
            def wheel(files):
                b=io.BytesIO()
                with zipfile.ZipFile(b,'w') as z:
                    for k,v in files.items():z.writestr(k,v)
                return b.getvalue()
            files={'bundle/lib/Sts2Sim.Vec.so':b'ELF sts2vec_step_masked',
                   'bundle/fool/fool_chain.sh':b'EI_FLAGS stage0-ei.json',
                   'bundle/fool/fool_ei.py':b'', 'bundle/fool/fool_smoke_check.py':b'expert_iteration',
                   'bundle/wheels/sts2train_smoke-0.whl':wheel({'sts2train/ei.py':'', 'sts2train/ei_env.py':'',
                       'sts2train/ei_check.py':'','sts2train/ppo.py':'"expert_iteration"'}),
                   'bundle/wheels/sts2vec-0.whl':wheel({'sts2vec/loader.py':'sts2vec_step_masked'})}
            def write(contents):
                with tarfile.open(p,'w:gz') as t:
                    for name,value in contents.items():
                        info=tarfile.TarInfo(name);info.size=len(value);t.addfile(info,io.BytesIO(value))
            write(files);E.check_bundle(p,'bundle')
            files['bundle/lib/Sts2Sim.Vec.so'] = b'old library'
            write(files)
            with self.assertRaises(AssertionError):E.check_bundle(p,'bundle')
            files['bundle/lib/Sts2Sim.Vec.so'] = b'ELF sts2vec_step_masked'
            del files['bundle/fool/fool_ei.py'];write(files)
            with self.assertRaises((KeyError,AssertionError)):E.check_bundle(p,'bundle')


if __name__=='__main__':unittest.main()
