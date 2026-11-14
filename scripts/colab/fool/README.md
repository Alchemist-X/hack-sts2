# scripts/colab/fool — the first Fool training run on one Colab A100 (prepared, not launched)

Plan, budget, stop rules and commands: `docs/fool-run-plan-2026-11-14.md`. This file only lists the pieces.

| file | runs on | what it does |
| --- | --- | --- |
| `fool_bundle.sh` | Mac | builds `tmp/colab/sts2fool-<sha>.tar.gz` from one commit (library, wheels, seed sets, effect tables, these scripts); `--no-aot` = inspection-only build without the linux library; `--dry-run` |
| `fool_provision.sh` | Mac | `new` / `keepalive` / `stage` / `start` / `status` of the runtime; `--dry-run` prints every cloud command instead of running it |
| `fool_go.sh` | VM | launcher (started by `start_line.sh`): runs the chain, plus a dead-man timer that ends everything at the budget's hard end; `--dry-run` |
| `fool_chain.sh` | VM | the whole run: stage 0 (convert the student, CUDA check, baselines, GPU smoke, verdict), stage 1 (warm-up + three learning-rate phases under the stop rules), stage 2 (final evaluations, Chinese report, upload, `final/DONE`); `--dry-run` |
| `fool_guard.py` | VM | the stop rules, decided from the run's own files every minute (`guard.jsonl`); `--dry-run` |
| `fool_alert_push.py` | VM | the trainer's `--alert-cmd`: each alert to `alerts-pushed.jsonl` and to the bucket at once; `--dry-run` |
| `fool_status.py` | VM | `fool-status.{json,txt}` (the chain uploads them every 5 minutes); `--dry-run` |
| `fool_cuda_check.py` | VM | stage 0: the converted checkpoint loads on the device, the effect residual cache works there; `--dry-run` |
| `fool_smoke_check.py` | VM | stage 0 verdict: `STAGE0_PASS` or `STAGE0_FAIL` with every check listed; `--dry-run` |
| `fool_report.py` | VM | `final/summary.md` (plain Chinese) + `summary.json`; `--dry-run` prints it |
| `fool_fetch.sh` | Mac | optional, read-only: status / alerts / results from the bucket; `--dry-run` |
| `fool_common.py` | both | shared helpers (budget arithmetic, paired statistics, evaluation readers) |
| `alert-rules.json` | VM | alert overrides for the main run (reference-KL alert off, approx_kl alert at 0.02) |

Tests (no torch, no GPU, no network): `python3 -I scripts/colab/fool/tests/test_fool_py.py` (23 unit tests) and
`bash scripts/colab/fool/tests/test_fool_chain.sh` (stub chain, 54 checks, about 30 s).
