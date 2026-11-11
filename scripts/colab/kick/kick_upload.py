#!/usr/bin/env python3
"""kick_upload.py --key KEY.json --bucket BUCKET --run RUN_DIR [--prefix runs] (PATH ... | --done)

VM side (kick_chain.sh). Uploads files that gcs_sync.py does not mirror: each PATH is relative to RUN_DIR, a file or
a directory (uploaded recursively), to gs://BUCKET/PREFIX/<basename RUN_DIR>/PATH. Every file is uploaded on every
call (they are small: final/summary.*, line.env). --done uploads the empty object PREFIX/<run>/final/DONE, the marker
kick_wait.sh polls for. Exit 1 when any upload failed (after 3 tries each). Uses the same service-account key as
gcs_sync.py; never prints it.
"""
import argparse, os, sys, time
from google.cloud import storage


def put(blob, path=None):
    for t in range(3):
        try:
            if path is None:
                blob.upload_from_string(b"", timeout=120)
            else:
                blob.upload_from_filename(path, timeout=600)
            return True
        except Exception as e:  # transient network errors
            print(f"FAIL {blob.name} (try {t + 1}): {e}", flush=True)
            time.sleep(5 * (t + 1))
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True); ap.add_argument("--bucket", required=True)
    ap.add_argument("--run", required=True); ap.add_argument("--prefix", default="runs")
    ap.add_argument("--done", action="store_true", help="upload the empty marker object final/DONE")
    ap.add_argument("paths", nargs="*")
    a = ap.parse_args()
    run = os.path.abspath(a.run.rstrip("/"))
    base = f"{a.prefix}/{os.path.basename(run)}"
    bucket = storage.Client.from_service_account_json(a.key).bucket(a.bucket)
    ok = True
    for rel in a.paths:
        p = os.path.join(run, rel)
        files = [p] if os.path.isfile(p) else [os.path.join(r, f) for r, _, fs in os.walk(p) for f in sorted(fs)]
        if not files:
            print(f"skip {rel}: nothing there", flush=True)
        for f in files:
            name = f"{base}/{os.path.relpath(f, run)}"
            if put(bucket.blob(name), f):
                print(f"up {name} {os.path.getsize(f)} B", flush=True)
            else:
                ok = False
    if a.done:
        if put(bucket.blob(f"{base}/final/DONE")):
            print(f"up {base}/final/DONE", flush=True)
        else:
            ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
