#!/usr/bin/env python3
"""The writer's source-reading tools must not hide what they cut.

Audited 2026-12:

  1. read_freebsd_source returned the first 4000 chars and nothing else.
     `struct proc` starts at byte 27099 of sys/sys/proc.h, so the writer
     could never read it, and the marker gave no way to continue.
  2. Its "similar files" fallback globbed `full.replace("*", "*")` (a
     no-op), so suggestions appeared only for wildcard requests, and it
     took relpath against the unresolved SRC_ROOT, leaking
     `../../usr/home/...` paths when the root sits behind a symlink.
  3. directory_map sliced its output at 6000 chars AFTER appending the
     "+N more"/"skipped" notes, cutting them off: sys/vm showed 33 of 52
     files under a header promising up to 60.
  4. explore_tree cut at 80 entries with no marker.
  5. gather_source_context fed DaemonDocs' own generated READMEs back
     to the writer as "existing documentation".

Run: `python3 test_source_tools.py`. Exits non-zero on any failure.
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
    if detail:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


tmp = tempfile.mkdtemp(prefix="srctools-test-")
real_root = os.path.join(tmp, "real")
# A symlinked root reproduces the /home -> /usr/home layout of this host.
link_root = os.path.join(tmp, "link")
os.makedirs(real_root)
os.symlink(real_root, link_root)

big = "".join(f"/* line {i:05d} padding padding padding */\n"
              for i in range(1, 2001))
write(real_root, "sys/sys/big.h", big)
write(real_root, "sys/kern/kern_proc.c", "int x;\n")
write(real_root, "sys/kern/kern_procctl.c", "int y;\n")
for i in range(70):
    funcs = "".join(f"void\nlong_function_name_{i}_{j}(void)\n{{\n}}\n"
                    for j in range(8))
    write(real_root, f"sys/many/file{i:03d}.c",
          f"/*\n * Purpose comment for file {i}, long enough to matter "
          f"in the directory map output budget.\n */\n" + funcs)
write(real_root, "sys/many/a_huge.c", "x" * (300 * 1024))
for i in range(90):
    write(real_root, f"sys/wide/e{i:03d}.txt", "")

_saved = mod.SRC_ROOT
mod.SRC_ROOT = link_root
try:
    rfs = mod.ReadFreeBSDSource()

    print("1) read_freebsd_source can read past the first window")
    check("tool declares an optional start_line input",
          "start_line" in rfs.inputs
          and rfs.inputs["start_line"].get("nullable") is True)
    out = rfs.forward(path="sys/sys/big.h")
    check("first window is capped", len(out) < 4300, f"{len(out)} chars")
    check("marker says how much remains", "more lines" in out
          and "chars remain" in out, out[-200:])
    check("marker names the start_line to continue with",
          "start_line=" in out)
    if "start_line=" not in out or "start_line" not in rfs.inputs:
        # One named failure instead of a crash on the pre-fix tool.
        check("continuation reads are possible", False,
              "no start_line input / marker")
    else:
        nxt = int(out.rsplit("start_line=", 1)[1].split(")")[0])
        out2 = rfs.forward(path="sys/sys/big.h", start_line=nxt)
        check("continuation starts exactly at the named line",
              out2.split("\n", 1)[1].startswith(f"/* line {nxt:05d}"),
              out2[:120])
        out3 = rfs.forward(path="sys/sys/big.h", start_line=1990)
        check("tail read has no truncation marker",
              "truncated" not in out3 and "line 02000" in out3)
        check("start_line past EOF is an explicit error",
              "past the end" in rfs.forward(path="sys/sys/big.h",
                                            start_line=99999))
    check("windows end on whole lines",
          out.split("\n... (truncated")[0].endswith("*/"))
    small = rfs.forward(path="sys/kern/kern_proc.c")
    check("small file output unchanged",
          small == "--- sys/kern/kern_proc.c ---\nint x;\n", repr(small))

    print("\n2) not-found suggestions")
    out = rfs.forward(path="sys/kern/kern_proc")
    check("suggests near misses without a wildcard",
          "sys/kern/kern_proc.c" in out, out)
    check("suggestions are relative to the resolved root (no ../)",
          "../" not in out, out)
    out = rfs.forward(path="sys/kern/kern_pro*.c")
    check("wildcard request still works", "sys/kern/kern_procctl.c" in out
          and "../" not in out, out)

    print("\n3) directory_map keeps its notes and counts what it drops")
    out = mod.DirectoryMap().forward(path="sys/many")
    check("output within the cap", len(out) <= mod._DIRMAP_OUTPUT_CAP + 20,
          f"{len(out)} chars")
    check("no blind mid-entry truncation", "… (truncated)" not in out,
          out[-120:])
    check("size-skip note survives", "skipped: too large" in out)
    shown = out.count(" bytes)")
    check("every unlisted file is accounted for in a +N note",
          f"+{71 - 1 - shown} more file(s) not shown" in out,
          f"shown={shown}; tail={out[-160:]!r}")
    check("header reports the real number shown",
          f"showing {shown}" in out)

    print("\n4) explore_tree marks its cut")
    out = mod.ExploreTree().forward(path="sys/wide")
    check("+N more marker after 80 entries", "+10 more" in out, out[-80:])

    print("\n5) gather_source_context skips our own output")
    fixture = os.path.join(HERE, "fixtures", "vm_README.snapshot.md")
    os.makedirs(os.path.join(real_root, "sys", "vm"), exist_ok=True)
    shutil.copy(fixture, os.path.join(real_root, "sys", "vm", "README.md"))
    shutil.copy(fixture, os.path.join(real_root, "sys", "README.md"))
    ctx = mod.gather_source_context({"output_file": "sys/vm/README_bcache.md"})
    check("generated target-dir README is not fed back", ctx == "",
          ctx[:120])
    write(real_root, "sys/vm/README.md", "Upstream notes about VM.\n")
    write(real_root, "sys/README.md", "FreeBSD Kernel Source:\n")
    ctx = mod.gather_source_context({"output_file": "sys/vm/README_bcache.md"})
    check("hand-written READMEs are still used",
          "Upstream notes about VM." in ctx
          and "FreeBSD Kernel Source:" in ctx, ctx[:120])
finally:
    mod.SRC_ROOT = _saved
    shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILURE(S): " + "; ".join(failures))
    sys.exit(1)
print("all checks passed")
