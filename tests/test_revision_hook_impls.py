#!/usr/bin/env python3
"""Hooks named in Accuracy issues bring the functions bound to them.

ch24 canary (2026-12-09): the reviewer named hook methods (`post_filter`,
`pic_eoi_source`), never the function bound to one. The excerpt section
quoted the x86 side and missed gic_v3_post_filter(), bound only by
`DEVMETHOD(pic_post_filter, gic_v3_post_filter)`, and the writer
"resolved" the EOI contradiction the wrong way.

What is pinned here, on a synthetic tree:
  1. `DEVMETHOD(method, fn)` and `.field = fn` bindings are found, with a
     method matching by exact name or `_<name>` suffix;
  2. NULL bindings and unrelated methods are ignored;
  3. implementations the draft names rank first;
  4. the prompt gets a separate labelled section with the bound body;
  5. a hook named only in a non-Accuracy issue brings nothing.

Run: `python3 test_revision_hook_impls.py`. Exits non-zero on failure.
"""
import importlib.util
import json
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


def body(name, stmt):
    return f"static void\n{name}(device_t dev)\n{{\n\t{stmt};\n}}\n\n"


top = tempfile.mkdtemp(prefix="rev-hooks-")
saved = mod.SRC_ROOT
try:
    write(top, "sys/arm64/arm64/gic_v3.c",
          body("gic_v3_post_filter", "gic_icc_write(EOIR1, 1)")
          + "static device_method_t m[] = {\n"
          "\tDEVMETHOD(pic_post_filter,\tgic_v3_post_filter),\n"
          "\tDEVMETHOD(pic_pre_ithread,\tgic_v3_pre_ithread),\n"
          "\tDEVMETHOD(pic_post_ithread,\tNULL),\n};\n")
    write(top, "sys/riscv/riscv/plic.c",
          body("plic_post_filter", "plic_complete()")
          + "static device_method_t m[] = {\n"
          "\tDEVMETHOD(pic_post_filter,\tplic_post_filter),\n};\n")
    write(top, "sys/x86/x86/msi.c",
          body("msi_eoi_source", "lapic_eoi()")
          + "struct pic msi_pic = {\n\t.pic_eoi_source = msi_eoi_source,\n};\n")
    mod.SRC_ROOT = top
    draft = ("# Interrupts\n\n## Step 6\n\nOn arm64, `gic_v3.c` sends the EOI "
             "from `post_filter`. Later `post_filter` is said to only "
             "acknowledge.\n")

    print("1-3) bindings")
    b = mod._hook_implementations(["post_filter", "pic_eoi_source"],
                                  draft, top)
    check("DEVMETHOD suffix match found both post_filter impls",
          ("pic_post_filter", "gic_v3_post_filter") in b
          and ("pic_post_filter", "plic_post_filter") in b, str(b))
    check("designated initializer found",
          ("pic_eoi_source", "msi_eoi_source") in b, str(b))
    check("NULL and unrelated methods ignored",
          not any(fn == "NULL" or m == "pic_pre_ithread" for m, fn in b),
          str(b))
    check("draft-named file ranks first",
          b and b[0] == ("pic_post_filter", "gic_v3_post_filter"), str(b))

    print("4-5) prompt")
    acc = json.dumps({"criteria": {}, "issues": [
        "Accuracy (blocking): Step 6 says `post_filter` only acknowledges."]})
    p = mod.build_revision_prompt({"title": "Interrupts"}, draft, acc)
    check("labelled hook section with the bound body",
          "## Implementations of Hooks Named in Accuracy Issues" in p
          and "`gic_v3_post_filter()` implements `pic_post_filter`:" in p
          and "gic_icc_write(EOIR1, 1);" in p, p[-900:])
    other = json.dumps({"criteria": {}, "issues": [
        "Clarity: Step 6 says `post_filter` only acknowledges."]})
    p2 = mod.build_revision_prompt({"title": "Interrupts"}, draft, other)
    check("non-Accuracy issue brings no hook section",
          "## Implementations of Hooks" not in p2)
finally:
    mod.SRC_ROOT = saved
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
