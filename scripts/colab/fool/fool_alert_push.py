#!/usr/bin/env python3
"""fool_alert_push.py --run RUN [--key KEY.json --bucket BUCKET [--prefix runs]] [--dry-run]

The trainer's --alert-cmd target (the training process itself runs it for every alert it fires: alerts.py CmdNotifier,
the alert row as one JSON object on stdin, no shell, 30 s timeout). It
  1. appends the row to RUN/alerts-pushed.jsonl with a "pushed" field (uploaded | dry-run | failed: ...), and
  2. uploads the row as the object PREFIX/<basename RUN>/alerts/<UTC time>-<rule>-u<update>.json to the bucket,
so an alert reaches the bucket within seconds, whether or not anybody's laptop is awake.
Without --bucket, or with --dry-run, or with FOOL_DRY_RUN=1 in the environment, nothing leaves the machine (step 1 only,
"pushed": "dry-run"). The key file is read by the storage client only; this script never prints it.
Exit 0 when the row was uploaded or the run is dry; 1 when the upload failed (the trainer logs "alert-cmd exited 1").
Usage in the trainer command (an argument list, not a shell string):
  --alert-cmd "python3 /content/sts2/fool/fool_alert_push.py --run RUN --key /content/sts2/gcs-sts2-ckpt.json --bucket B"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--key")
    ap.add_argument("--bucket")
    ap.add_argument("--prefix", default="runs")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    raw = sys.stdin.read()
    try:
        row = json.loads(raw) if raw.strip() else {}
    except ValueError:
        row = {"rule": "unparsed", "raw": raw[:2000]}
    if not isinstance(row, dict):
        row = {"rule": "unparsed", "raw": str(row)[:2000]}
    run = Path(a.run)
    run.mkdir(parents=True, exist_ok=True)
    dry = a.dry_run or not a.bucket or not a.key or os.environ.get("FOOL_DRY_RUN") == "1"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    rule = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(row.get("rule") or "alert"))[:60]
    upd = row.get("update")
    name = f"{a.prefix}/{run.name}/alerts/{stamp}-{rule}-u{upd}.json"
    status = "dry-run"
    rc = 0
    if not dry:
        try:
            from google.cloud import storage   # preinstalled on Colab
            bucket = storage.Client.from_service_account_json(a.key).bucket(a.bucket)
            bucket.blob(name).upload_from_string(json.dumps(row, ensure_ascii=False, default=str),
                                                 content_type="application/json", timeout=20)
            status = "uploaded"
        except Exception as e:      # noqa: BLE001 - any failure is recorded, never raised into the trainer
            status = f"failed: {type(e).__name__}: {str(e)[:200]}"
            rc = 1
    with open(run / "alerts-pushed.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(row, pushed=status, object=name), ensure_ascii=False, default=str) + "\n")
    print(f"alert {rule} u{upd}: {status} ({name})")
    return rc


if __name__ == "__main__":
    sys.exit(main())
