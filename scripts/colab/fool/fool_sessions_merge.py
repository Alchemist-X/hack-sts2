"""fool_sessions_merge.py TARGET INCOMING SESSION [--keep NAME ...]   (runs on the Tokyo VM; stdlib only)

Merges ONE session's entry from INCOMING (the Mac's colab-cli sessions.json, copied next to TARGET) into TARGET (the
Tokyo VM's ~/.config/colab-cli/sessions.json) and leaves every other entry of TARGET exactly as it is.

Why (2026-11-15, second session next to a live one): `fool_provision.sh keepalive` used to scp the Mac's whole
sessions.json over the VM's. With a live session already pinged from the VM that overwrite (a) replaces the live
session's entry with the Mac's copy (the VM's colab CLI refreshes proxy tokens and writes them back: the Mac's copy can
be older), (b) drops the live entry altogether if the Mac's file lacks it (the keepalive could then neither ping nor stop
the live runtime), and (c) is not atomic (the VM's CLI can read a half-written file during a ping).

Rules: SESSION must be in INCOMING (else exit 3, TARGET untouched); the new TARGET is written to a temporary file in
the same directory and renamed over TARGET (atomic); INCOMING is unlinked afterwards; mode 600. Every NAME given with
--keep (the sessions in the keepalive's sessions.txt) must be in the merged result, else exit 4 and TARGET untouched.
Prints only session names, never a token or an URL.
"""
import json
import os
import sys
import tempfile


def load(path):
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        s = f.read()
    if not s.strip():
        return {}
    d = json.loads(s)
    if not isinstance(d, dict):
        raise ValueError(f"{path} is not a JSON object")
    return d


def merge(target, incoming, session, keep=()):
    inc = load(incoming)
    if session not in inc:
        print(f"merge: {session} is not in the incoming file (names: {sorted(inc)}): target untouched")
        return 3
    cur = load(target)
    before = sorted(cur)
    cur[session] = inc[session]
    missing = [k for k in keep if k and k not in cur]
    if missing:
        print(f"merge: the keepalive lists {missing} but neither file has them: target untouched")
        return 4
    d = os.path.dirname(os.path.abspath(target))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".sessions-merge.", dir=d)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(cur, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    if os.path.abspath(incoming) != os.path.abspath(target):
        os.unlink(incoming)
    print(f"merge: {session} merged; before {before}; after {sorted(cur)}")
    return 0


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    target, incoming, session = argv[:3]
    keep = []
    rest = argv[3:]
    while rest:
        if rest[0] == "--keep" and len(rest) > 1:
            keep.append(rest[1])
            rest = rest[2:]
        else:
            print(f"merge: unknown argument {rest[0]}")
            return 2
    return merge(target, incoming, session, keep)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
