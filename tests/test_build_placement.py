#!/usr/bin/env python3
"""Quoted source carries where the file is built.

ch24 canary 3 (2026-12-10): given only GICC_IAR's uses in
sys/arm/arm/gic.c, the reviewer called it "the 32-bit ARM driver" and the
writer put that in the chapter. sys/conf/files.arm64 builds it as
`standard`. Excerpts and register uses now say how each file is built.

What is pinned here, on a synthetic tree:
  1. sys/conf/files* give "<status> on <arch>", with options, continuation
     lines and the generic `files` ("every architecture") handled;
  2. a module Makefile adds "module <name>" when its .PATH reaches the file;
  3. a file listed nowhere gets no placement text;
  4. function excerpts and register uses carry the placement.

Run: `python3 test_build_placement.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import shutil
import sys
import tempfile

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


def write(top, rel, text):
    path = os.path.join(top, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


top = tempfile.mkdtemp(prefix="placement-")
saved = mod.SRC_ROOT
try:
    write(top, "sys/conf/files.arm", "arm/arm/gic.c\t\toptional\tgic\n")
    write(top, "sys/conf/files.arm64", "arm/arm/gic.c\t\t\tstandard\n")
    write(top, "sys/conf/files",
          "dev/foo/foo.c\t\toptional foo \\\n\tcompile-with \"${NORMAL_C}\"\n")
    write(top, "sys/modules/foo/Makefile",
          ".PATH: ${SRCTOP}/sys/dev/foo\nKMOD=\tfoo\nSRCS=\tfoo.c\n")
    write(top, "sys/arm/arm/gic.c",
          "static int\narm_gic_intr(void *arg)\n{\n"
          "\tirq = gic_c_read_4(sc, GICC_IAR);\n\treturn (0);\n}\n")
    write(top, "sys/dev/foo/foo.c", "void\nfoo_attach(void)\n{\n}\n")
    write(top, "sys/dev/bar/bar.c", "void\nbar_attach(void)\n{\n}\n")
    mod._CONF_PLACEMENT_CACHE.clear()
    mod._FBT_BUILD_CACHE.clear()
    mod.SRC_ROOT = top

    print("1-3) placement")
    gic = mod._build_placement("sys/arm/arm/gic.c", top)
    check("per-architecture status",
          gic == "optional gic on arm; standard on arm64", gic)
    foo = mod._build_placement("sys/dev/foo/foo.c", top)
    check("generic files, continuation line, module",
          foo == "optional foo on every architecture; module foo", foo)
    check("listed nowhere: empty",
          mod._build_placement("sys/dev/bar/bar.c", top) == "")

    print("4) carried into excerpts and uses")
    ex = mod._function_excerpts(["arm_gic_intr", "bar_attach"], top)
    check("excerpt header has placement",
          "sys/arm/arm/gic.c:1: (built: optional gic on arm; standard on "
          "arm64)" in ex, ex[:200])
    check("unlisted file: plain header", "sys/dev/bar/bar.c:1:\n" in ex,
          ex[-200:])
    uses = mod._macro_uses(["GICC_IAR"], "draft", top)
    check("register uses have a placement line",
          "sys/arm/arm/gic.c is built: optional gic on arm; standard on "
          "arm64" in uses, uses)
finally:
    mod.SRC_ROOT = saved
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
