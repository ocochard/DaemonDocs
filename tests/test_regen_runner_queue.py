#!/usr/bin/env python3
"""Queue handling in scripts/regen-runner.sh, run for real against a temp dir.

The runner is driven end to end with a fake repo: DAEMONDOCS_DIR points at
a directory whose `generate-doc.py` is empty and whose `.venv/bin/python`
is a shell stub that only records the chapter number. MODEL_ALIAS is set,
so no endpoint is contacted; WATCHDOG_POLL_SECS=1 keeps each chapter at
about a second. No generate-doc.py, no LLM, no live queue is touched.

Bugs pinned here (2026-12-06 audit):
  1. a blank line in queue.txt stopped the runner with chapters stranded;
  2. a lockf failure (lock timeout rc 75, or any other) produced empty
     output, was logged as "queue empty", and the runner exited;
  3. `--recover` ignored a lockf failure, then deleted the inflight record
     and logged "recovered": the chapter was lost;
  4. a plain restart `mv`ed the inflight file over an existing .stale,
     losing the earlier crash's chapter;
  5. --recover merged a multi-line record into one number (`tr -d`);
  6. a relative REGEN_DIR broke after the script cd's into the repo;
  7. an empty positional argument was dropped, shifting the later ones.

Requires FreeBSD lockf(1) and /bin/sh; skipped elsewhere.
Run: `python3 test_regen_runner_queue.py`. Exits non-zero on failure.
"""
import os
import shutil
import subprocess
import sys
import tempfile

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


if shutil.which("lockf") is None or not os.path.exists("/bin/sh"):
    print("SKIP: needs lockf(1) and /bin/sh")
    sys.exit(0)

LABEL = f"tqE{os.getpid()}"
URL = "http://127.0.0.1:9/v1"


def make_harness():
    top = tempfile.mkdtemp(prefix="runner-q-")
    qd = os.path.join(top, "q")
    repo = os.path.join(top, "repo")
    os.makedirs(qd)
    os.makedirs(os.path.join(repo, ".venv", "bin"))
    shutil.copy(RUNNER, os.path.join(qd, "runner.sh"))
    open(os.path.join(qd, "ab-verdicts.awk"), "w").close()
    open(os.path.join(repo, "generate-doc.py"), "w").close()
    py = os.path.join(repo, ".venv", "bin", "python")
    with open(py, "w") as f:
        # argv: generate-doc.py --force --chapter N
        f.write('#!/bin/sh\necho "$4 rat=$DAEMONDOCS_RATIONALE_ENUM" '
                '>> "$RECORD"\n')
    os.chmod(py, 0o755)
    return top, qd, repo


def run(top, qd, repo, *args, cwd=None, regen_dir=None):
    env = dict(os.environ)
    env.update({
        "DAEMONDOCS_DIR": repo,
        "MODEL_ALIAS": "test-alias",
        "WATCHDOG_POLL_SECS": "1",
        "RECORD": os.path.join(top, "record"),
    })
    env.pop("QUEUE_FILE", None)
    env.pop("REGEN_DIR", None)
    if regen_dir is not None:
        env["REGEN_DIR"] = regen_dir
    script = os.path.join(qd, "runner.sh") if regen_dir is None else \
        os.path.relpath(os.path.join(qd, "runner.sh"), cwd)
    p = subprocess.run(["/bin/sh", script, *args], env=env, cwd=cwd or top,
                       capture_output=True, text=True, timeout=120)
    return p.returncode


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return default


def recorded(top):
    return [l.split()[0] for l in read(os.path.join(top, "record")).split("\n")
            if l.strip()]


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


def break_lock(qd):
    # A lock file lockf cannot create: it exits 73 without running the
    # script, exactly like the rc 75 timeout as far as the runner can see.
    os.symlink("/nonexistent-dir-for-test/queue.lock",
               os.path.join(qd, "queue.lock"))


harnesses = []
try:
    # ---- 1. blank lines are skipped ------------------------------------
    print("1. blank lines in the queue")
    top, qd, repo = make_harness(); harnesses.append(top)
    write(os.path.join(qd, "queue.txt"), "\n1\n\n  \n2\n\t\n3\n\n")
    rc = run(top, qd, repo, LABEL, URL)
    log = read(os.path.join(qd, f"{LABEL}.log"))
    check("all three chapters ran, in order", recorded(top) == ["1", "2", "3"],
          f"{recorded(top)} rc={rc}\n{log}")
    check("queue left empty", read(os.path.join(qd, "queue.txt")).strip() == "")
    check("no inflight claim left",
          not os.path.exists(os.path.join(qd, f"queue.inflight.{LABEL}")))
    check("exit status 0", rc == 0, f"rc={rc}")

    # ---- 2. pop with a failing lock ------------------------------------
    print("2. lockf failure during pop")
    top, qd, repo = make_harness(); harnesses.append(top)
    write(os.path.join(qd, "queue.txt"), "4\n5\n")
    break_lock(qd)
    rc = run(top, qd, repo, LABEL, URL)
    log = read(os.path.join(qd, f"{LABEL}.log"))
    check("not reported as queue empty", "queue empty" not in log, log)
    check("error logged with the rc", "queue pop failed (rc=73)" in log, log)
    check("queue intact", read(os.path.join(qd, "queue.txt")) == "4\n5\n")
    check("nothing ran and exit status non-zero",
          recorded(top) == [] and rc != 0, f"{recorded(top)} rc={rc}")

    # ---- 3. --recover with a failing lock ------------------------------
    print("3. lockf failure during --recover")
    top, qd, repo = make_harness(); harnesses.append(top)
    inflight = os.path.join(qd, f"queue.inflight.{LABEL}")
    write(os.path.join(qd, "queue.txt"), "9\n")
    write(inflight + ".stale", "5\n")
    write(inflight, "7\n")
    break_lock(qd)
    rc = run(top, qd, repo, LABEL, URL, "--recover")
    log = read(os.path.join(qd, f"{LABEL}.log"))
    check("not logged as recovered", "recovered" not in log, log)
    check("both chapters kept in .stale",
          read(inflight + ".stale") == "5\n7\n", read(inflight + ".stale"))
    check("exit status non-zero, nothing ran",
          rc != 0 and recorded(top) == [], f"rc={rc} {recorded(top)}")

    # ---- 4/5. plain restarts append; --recover requeues line by line ----
    print("4. .stale accumulates; 5. --recover requeues each line")
    top, qd, repo = make_harness(); harnesses.append(top)
    inflight = os.path.join(qd, f"queue.inflight.{LABEL}")
    write(inflight, "4\n")
    run(top, qd, repo, LABEL, URL)
    write(inflight, "6\n")
    run(top, qd, repo, LABEL, URL)
    check("second crash appended, first kept",
          read(inflight + ".stale") == "4\n6\n", read(inflight + ".stale"))
    check("plain restarts re-queued nothing", recorded(top) == [])
    write(inflight, "8\n")
    write(os.path.join(qd, "queue.txt"), "10\n")
    rc = run(top, qd, repo, LABEL, URL, "--recover")
    check("--recover ran every preserved chapter, then the queue",
          recorded(top) == ["4", "6", "8", "10"], f"{recorded(top)} rc={rc}")
    check(".stale consumed", not os.path.exists(inflight + ".stale"))

    # ---- 6. relative REGEN_DIR -----------------------------------------
    print("6. relative REGEN_DIR")
    top, qd, repo = make_harness(); harnesses.append(top)
    write(os.path.join(qd, "queue.txt"), "11\n")
    rc = run(top, qd, repo, LABEL, URL, cwd=top, regen_dir="q")
    check("chapter ran with REGEN_DIR=q from the parent dir",
          recorded(top) == ["11"] and rc == 0, f"{recorded(top)} rc={rc}")
    check("chapter log written in the queue dir",
          os.path.exists(os.path.join(qd, f"{LABEL}-ch11.log")))

    # ---- 7. empty positional argument ----------------------------------
    print("7. empty positional argument")
    top, qd, repo = make_harness(); harnesses.append(top)
    write(os.path.join(qd, "queue.txt"), "12\n")
    rc = run(top, qd, repo, LABEL, URL, "", "1")
    log = read(os.path.join(qd, f"{LABEL}.log"))
    check("4th argument still reaches RATENUM",
          "rationale_enum=1" in log and "reviewer_thinking=1" in log, log)
    check("generate-doc.py saw it",
          "12 rat=1" in read(os.path.join(top, "record")),
          read(os.path.join(top, "record")))
finally:
    for t in harnesses:
        shutil.rmtree(t, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
