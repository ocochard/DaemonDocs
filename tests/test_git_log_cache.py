#!/usr/bin/env python3
"""Phase 1b must not hold the corpus lock for minutes, nor flap on timeouts.

Measured 2026-12-06: `git log --follow` takes ~28s per file on the
FreeBSD tree and Phase 1b runs it on 17 files, all under the corpus lock,
so three runners started ~8 minutes apart. 28s also sat just under the old
30s timeout, so a loaded host could drop a file, change the corpus, and
force a full TF-IDF rebuild.

What is pinned here:
  1. a second lookup at the same file tip is served from the cache
     (no `git log` subprocess);
  2. a new commit touching the file invalidates its entry;
  3. a commit touching only another file does not;
  4. a timed-out lookup is not cached and is retried next time;
  5. the cache is persisted to disk and reloaded;
  6. main() collects the docs before taking the corpus lock and only
     merges under it.

Run: `python3 test_git_log_cache.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location(
    "gendoc", os.path.join(REPO, "generate-doc.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail and not ok:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


def git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True,
                   capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@example.invalid"})


def commit(repo, rel, text, msg):
    p = Path(repo, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", msg)


tmp = tempfile.mkdtemp(prefix="gitlog-cache-")
repo = os.path.join(tmp, "src")
os.makedirs(repo)
saved = (mod.INDEX_DIR, mod._GIT_LOG_CACHE_FILE, mod._GIT_LOG_CACHE)
mod.INDEX_DIR = Path(tmp, "index")
mod._GIT_LOG_CACHE_FILE = mod.INDEX_DIR / "git_log_cache.json"
mod._GIT_LOG_CACHE = None

real_run = subprocess.run
log_calls = []


def counting_run(cmd, *a, **k):
    if isinstance(cmd, list) and "log" in cmd:
        log_calls.append(cmd)
    return real_run(cmd, *a, **k)


mod.subprocess.run = counting_run
try:
    git(repo, "init", "-q")
    commit(repo, "sys/kern/a.c", "int a;\n", "kern: add the first version of a.c")
    commit(repo, "sys/kern/b.c", "int b;\n", "kern: add the first version of b.c")

    first = mod._extract_git_log(repo, "sys/kern/a.c")
    n0 = len(log_calls)
    second = mod._extract_git_log(repo, "sys/kern/a.c")
    check("1. lookup returns the commit subject",
          "first version of a.c" in first, repr(first))
    check("1. second lookup is served from the cache",
          second == first and len(log_calls) == n0,
          f"git log calls {n0} -> {len(log_calls)}")

    commit(repo, "sys/kern/b.c", "int b2;\n", "kern: change b.c only, not a.c")
    n1 = len(log_calls)
    mod._extract_git_log(repo, "sys/kern/a.c")
    check("3. commit to another file keeps a.c cached",
          len(log_calls) == n1)

    commit(repo, "sys/kern/a.c", "int a2;\n", "kern: second version of a.c")
    n2 = len(log_calls)
    third = mod._extract_git_log(repo, "sys/kern/a.c")
    check("2. new commit to a.c invalidates its entry",
          len(log_calls) == n2 + 1 and "second version" in third, third)

    mod._GIT_LOG_CACHE = None
    n3 = len(log_calls)
    fourth = mod._extract_git_log(repo, "sys/kern/a.c")
    check("5. cache persists to disk and reloads",
          fourth == third and len(log_calls) == n3)

    def timeout_run(cmd, *a, **k):
        if isinstance(cmd, list) and "log" in cmd:
            log_calls.append(cmd)
            raise subprocess.TimeoutExpired(cmd, 1)
        return real_run(cmd, *a, **k)

    mod._GIT_LOG_CACHE = None
    mod.subprocess.run = timeout_run
    mod._extract_git_log(repo, "sys/kern/b.c")
    mod.subprocess.run = counting_run
    n4 = len(log_calls)
    got = mod._extract_git_log(repo, "sys/kern/b.c")
    check("4. a timeout is not cached; the next lookup retries",
          len(log_calls) == n4 + 1 and "b.c" in got, got)

    src = Path(REPO, "generate-doc.py").read_text()
    main_src = src[src.index("\ndef main():"):]
    i_collect = main_src.find("collect_freebsd_docs(SRC_ROOT)")
    i_lock = main_src.find('with _shared_lock("corpus")')
    i_merge = main_src.find("merge_freebsd_docs(")
    check("6. docs are collected before the corpus lock",
          0 <= i_collect < i_lock, f"{i_collect} {i_lock}")
    check("6. merge happens under the lock", i_lock < i_merge)
    check("6. the old all-in-one call is gone from main()",
          not re.search(r"extract_freebsd_docs\(SRC_ROOT", main_src))
finally:
    mod.subprocess.run = real_run
    mod.INDEX_DIR, mod._GIT_LOG_CACHE_FILE, mod._GIT_LOG_CACHE = saved
    shutil.rmtree(tmp, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
