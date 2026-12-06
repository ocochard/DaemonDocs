#!/usr/bin/env python3
"""Test that the default sysctl-graph project name follows symlinks.

codebase-memory-mcp names an index after the RESOLVED repo path. On the
build host HOME is a symlink (/home/X -> /usr/home/X), so the default
FREEBSD_SRC=${HOME}/freebsd-src derived "home-X-freebsd-src" while the
index is "usr-home-X-freebsd-src", and the sysctl fact-check silently
reported the project as not indexed.

Run: `python3 test_sysctl_project_name.py`. Exits non-zero on any failure.
"""
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail and not ok:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


tmp = tempfile.mkdtemp(prefix="daemondocs-sysctl-")
real = os.path.join(tmp, "real", "freebsd-src")
os.makedirs(real)
link = os.path.join(tmp, "link")
os.symlink(os.path.join(tmp, "real"), link)

os.environ["FREEBSD_SRC"] = os.path.join(link, "freebsd-src")
os.environ.pop("SYSCTL_GRAPH_PROJECT", None)
spec = importlib.util.spec_from_file_location(
    "gendoc", os.path.join(REPO, "generate-doc.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

print("1) default project name is derived from the resolved path")
want = os.path.realpath(real).strip("/").replace("/", "-")
got = mod.SYSCTL_GRAPH["project"]
check("symlinked FREEBSD_SRC resolves before naming", got == want,
      f"got {got!r}, want {want!r}")
check("the unresolved name is not used", "link-freebsd-src" not in got,
      f"got {got!r}")

shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILURE(S): {', '.join(failures)}")
    sys.exit(1)
print("all sysctl-project-name tests passed")
