#!/usr/bin/env python3
"""The runner's duplicate guard refuses a real second runner, and only that.

2026-12-08: all three improve-pass launches were refused with "a runner
for label ... is already alive" and PIDs that no longer existed. The
guard's own pgrep pipeline runs in forked subshells that carry the
runner's argv until they exec, so pgrep could list them. The guard now
keeps only candidates still alive after a one-second wait.

What is pinned here (real runner, fake repo, no endpoint contacted):
  1. while a runner for a label is alive, a second one is refused;
  2. with no runner alive, repeated starts are never refused (the race).

Run: `python3 test_runner_duplicate_guard.py`. Exits non-zero on failure.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RUNNER = os.path.join(REPO, "scripts", "regen-runner.sh")

failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail and not ok:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


top = tempfile.mkdtemp(prefix="runner-dup-")
qd = os.path.join(top, "q")
repo = os.path.join(top, "repo")
os.makedirs(qd)
os.makedirs(os.path.join(repo, ".venv", "bin"))
shutil.copy(RUNNER, os.path.join(qd, "runner.sh"))
open(os.path.join(qd, "ab-verdicts.awk"), "w").close()
open(os.path.join(repo, "generate-doc.py"), "w").close()
py = os.path.join(repo, ".venv", "bin", "python")
with open(py, "w") as f:
    f.write('#!/bin/sh\nsleep "${FAKE_CHAPTER_SECS:-0}"\n')
os.chmod(py, 0o755)

env = dict(os.environ)
env.update({"DAEMONDOCS_DIR": repo, "MODEL_ALIAS": "test-alias",
            "WATCHDOG_POLL_SECS": "1"})
for k in ("QUEUE_FILE", "REGEN_DIR", "DAEMONDOCS_IMPROVE"):
    env.pop(k, None)
ARGS = ["sh", "runner.sh", "dup", "http://127.0.0.1:9/v1"]

try:
    print("1) a live duplicate is refused")
    with open(os.path.join(qd, "queue.txt"), "w") as f:
        f.write("1\n")
    a = subprocess.Popen(ARGS, cwd=qd, env={**env, "FAKE_CHAPTER_SECS": "8"},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 20
    while time.time() < deadline and not os.path.exists(
            os.path.join(qd, "queue.inflight.dup")):
        time.sleep(0.2)
    b = subprocess.run(ARGS, cwd=qd, env=env, capture_output=True,
                       text=True, timeout=60)
    check("second runner exits non-zero", b.returncode != 0,
          f"rc={b.returncode}")
    check("and says a runner is already alive", "already alive" in b.stderr,
          b.stderr[-200:])
    a.wait(timeout=60)

    print("2) no runner alive: never refused")
    refused = 0
    for _ in range(6):
        c = subprocess.run(ARGS, cwd=qd, env=env, capture_output=True,
                           text=True, timeout=60)
        if "already alive" in c.stderr:
            refused += 1
    check("6 starts with nothing alive, 0 refusals", refused == 0,
          f"{refused} refused")
finally:
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
