"""EI launcher contract, exercised without a GPU, torch or remote commands."""
import importlib.util
import io
import json
import os
import time
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("fool_ei",HERE/"fool_ei.py")
E=importlib.util.module_from_spec(spec);spec.loader.exec_module(E)
sys.path.insert(0,str(HERE));sys.path.insert(0,str(HERE/"tests"))
import fool_report  # noqa: E402
import fool_smoke_check  # noqa: E402
import fool_status  # noqa: E402
import test_fool_py as P  # noqa: E402  (its helpers; a module attribute, so its tests are not collected twice)

SAFEGUARDS={"EI_MIX":("ei_mix",.3),"EI_SHRINK":("ei_shrink",2.0),"EI_GRAD_CAP":("ei_grad_cap",.25),
            "EI_GAIN_AUDIT":("ei_gain_audit",.3),"EI_GATE_MIN":("ei_gate_min",200)}
GOOD_EI={"ei_searched":3,"ei_accepted":1,"ei_replay_added":1,"ei_coef":.004,"ei_active_step_share":.5,"ei_imitation_kl":.01}


class ExpertIterationLauncherTests(unittest.TestCase):
    def test_knobs_validation(self):
        self.assertEqual(E.settings({})["ei_states"],24)
        self.assertEqual(E.settings({})["ei_share"],.3)
        for values in ({"EI":"2"},{"EI_USES":"5"},{"EI_SHARE":"1"},{"EI_K":"1"},
                       {"EI_AUDIT_FRACTION":"nan"},{"EI_R":"0"},{"EI_TEMPERATURE":"0"}):
            with self.assertRaises(ValueError):E.settings(values)

    def test_safeguard_knobs_json_and_flags(self):
        resolved=E.settings({})
        for key,(name,default) in SAFEGUARDS.items():
            self.assertEqual(resolved[name],default)
            # zero switches a safeguard off: legal (shrink 0 only together with mix 0, as in the trainer)
            self.assertEqual(E.settings({key:"0",**({"EI_MIX":"0"} if key=="EI_SHRINK" else {})})[name],0)
        for values in ({"EI_MIX":"-0.1"},{"EI_MIX":"1.5"},{"EI_MIX":"1"},{"EI_SHRINK":"0"},{"EI_GAIN_AUDIT":"2"},
                       {"EI_SHRINK":"inf"},{"EI_GATE_MIN":"x"}):
            with self.assertRaises(ValueError):E.settings(values)
        out=io.StringIO()
        from contextlib import redirect_stdout
        with redirect_stdout(out):E.main(["json","EI_MIX=0.5","EI_GATE_MIN=0"])
        j=json.loads(out.getvalue())
        self.assertEqual((j["ei_mix"],j["ei_gate_min"],j["ei_grad_cap"]),(.5,0,.25))
        out=io.StringIO()
        with redirect_stdout(out):E.main(["flags","EI=1","EI_SHRINK=0.0","EI_MIX=0.0"])
        flags=out.getvalue().split()
        for flag,value in (("--ei-mix","0.0"),("--ei-shrink","0.0"),("--ei-grad-cap","0.25"),
                           ("--ei-gain-audit","0.3"),("--ei-gate-min","200")):
            self.assertEqual(flags[flags.index(flag)+1],value)
        out=io.StringIO()
        with redirect_stdout(out):E.main(["flags","EI=0","EI_MIX=0.5"])
        self.assertEqual(out.getvalue().split(),["--no-ei"])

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
                self.assertIn('"ei_mix": 0.3',result.stdout)
                self.assertIn('"ei_gate_min": 200',result.stdout)
                for flag in ('--ei-mix 0.3','--ei-shrink 2.0','--ei-grad-cap 0.25','--ei-gain-audit 0.3','--ei-gate-min 200'):
                    (self.assertIn if enabled else self.assertNotIn)(flag,result.stdout)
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
                    # the probe is written again after the smoke check: the smoke counts must survive it
                    self.assertGreater(stage0["expert_iteration"]["smoke"]["rows_imitated"],0)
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
                       'sts2train/ei_check.py':'','sts2train/ppo.py':'"expert_iteration" ei_mix',
                       'sts2train/cli.py':'"mix" gate_min'}),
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


class SmokeAndReportTests(unittest.TestCase):
    def smoke(self,rows):
        """A passing stage-0 smoke with EI=1 whose metrics rows carry `rows(update)` EI fields."""
        r,sm=P.TestSmokeCheck().make()
        cfg=json.loads((sm/"config.json").read_text());cfg["config"]["ei"]=True
        (sm/"config.json").write_text(json.dumps(cfg))
        (r.run/"stage0-ei.json").write_text(json.dumps(dict(ok=True,masked_step=True,searched=2,labels=1,
            seconds_per_searched_state=.1,first_imitation_loss=.01,replay_resume=True)))
        lines=[json.loads(l) for l in (sm/"metrics.jsonl").read_text().splitlines()]
        (sm/"metrics.jsonl").write_text("".join(json.dumps({**l,**rows(l["update"])})+"\n" for l in lines))
        res=fool_smoke_check.check(sm,r.run,P.env_for(created=P.NOW-1800,EI=1),P.NOW,"cuda","default",False)
        return res,{c["check"]:c for c in res["checks"]}["expert_iteration_smoke"]

    def test_smoke_pass_fail_warn(self):
        res,c=self.smoke(lambda u:GOOD_EI if u>=4445 else dict(GOOD_EI,ei_active_step_share=0.0))
        self.assertTrue(res["pass"],[x for x in res["checks"] if not x["ok"]])
        self.assertTrue(c["ok"]);self.assertIn("9 searched",c["detail"])
        self.assertEqual(res["expert_iteration"]["smoke"]["rows_imitated"],5)
        self.assertTrue(res["expert_iteration"]["ok"])
        # the search phase never ran
        res,c=self.smoke(lambda u:{"ei_searched":0,"ei_accepted":0})
        self.assertFalse(res["pass"]);self.assertFalse(c["ok"] or c["warn_only"]);self.assertIn("never ran",c["detail"])
        res,c=self.smoke(lambda u:{})                                      # an old trainer: no EI fields at all
        self.assertFalse(res["pass"]);self.assertEqual(res["expert_iteration"]["smoke"]["rows_searched"],0)
        # the only accepted label is a held-out diagnostic one, or the coefficient is 0: nothing can prove the step
        for cannot in ({"ei_replay_added":0,"ei_diagnostic_labels":1,"ei_active_step_share":0.0},
                       {"ei_coef":0.0,"ei_active_step_share":0.0}):
            res,c=self.smoke(lambda u:dict(GOOD_EI,**cannot))
            self.assertTrue(res["pass"],cannot);self.assertTrue(c["warn_only"]);self.assertIn("warning only",c["detail"])
        # an older row without ei_replay_added: accepted minus diagnostic decides
        res,c=self.smoke(lambda u:{"ei_searched":3,"ei_accepted":2,"ei_diagnostic_labels":1,"ei_coef":.004,
                                   "ei_active_step_share":0.0,"ei_imitation_kl":None})
        self.assertFalse(res["pass"]);self.assertIn("no imitation step ran",c["detail"])
        # labels entered the replay, but no imitation step (no active share, or a non-finite KL)
        for bad in ({"ei_active_step_share":0.0},{"ei_imitation_kl":None},{"ei_imitation_kl":float("nan")}):
            res,c=self.smoke(lambda u:dict(GOOD_EI,**bad))
            self.assertFalse(res["pass"],bad);self.assertIn("no imitation step ran",c["detail"])
        # searched, nothing accepted: a warning, the check passes
        res,c=self.smoke(lambda u:{"ei_searched":3,"ei_accepted":0})
        self.assertTrue(res["pass"]);self.assertFalse(c["ok"]);self.assertTrue(c["warn_only"])
        self.assertIn("warning only",c["detail"]);self.assertEqual(res["expert_iteration"]["smoke"]["accepted"],0)

    NEW={"ei_independent_gain":.0123,"ei_independent_gain_se":.004,"ei_independent_gain_n":250,"ei_gate_off":True,
         "ei_gradient_norm_ratio":.21,"ei_gradient_scale":.9,"ei_imitation_kl":.03,"ei_label_move":.4,
         "ei_probe_policy_kl_combat":.002,"ei_dropped_roots":2,"ei_search_share":.31,"ei_ppo_updates_per_hour":120.0}

    def test_status_and_report_lines(self):
        for new in (True,False):
            with self.subTest(new=new):
                r=P.Run()
                extra=dict(ei_searched=3,ei_accepted=1,**(self.NEW if new else {}))
                r.add_rows(4441,4460,**extra)
                if new:r.add_rows(4461,4462,**dict(extra,ei_gate_off=False,ei_independent_gain=.0125))
                env=P.env_for(EI=1)
                t=fool_status.text(fool_status.build(r.run,env,P.NOW,"1"))
                line=[l for l in t.splitlines() if l.startswith("EI gain")][0]
                md=fool_report.markdown(fool_report.build(r.run,env))
                ei=fool_report.build(r.run,env)["expert_iteration"]
                cn=[l for l in md.splitlines() if "标签是否有用" in l][0]
                if new:
                    self.assertIn("EI gain 0.0125 +- 0.004 over 250 audited labels, gate open",line)
                    for part in ("gradient ratio 0.21 scale 0.9","imitation KL 0.03","label move 0.4",
                                 "combat policy KL 0.002","dropped roots 2","search share 0.31","PPO updates/h 120"):
                        self.assertIn(part,line)
                    self.assertEqual((ei["gate_off_updates"],ei["dropped_roots"],ei["independent_gain"]),(20,44,.0125))
                    self.assertIs(ei["gate_off"],False)
                    self.assertIn("0.0125 ± 0.004（250 个复核标签）",cn);self.assertIn("关闭 20 次更新",cn)
                else:
                    self.assertIn("EI gain — +- — over — audited labels, gate —",line)
                    self.assertIsNone(ei["independent_gain"]);self.assertEqual(ei["gate_off_updates"],0)
                    self.assertIn("— ± —",cn)
                self.assertLessEqual(cn.count("。"),2)


if __name__=='__main__':unittest.main()
