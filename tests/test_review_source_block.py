#!/usr/bin/env python3
"""The reviewer gets source for the names the draft relies on.

ch24 canaries (2026-12-09) were approved 8/8 while saying the GIC hooks
read GICC_IAR to perform the EOI. Revision grounding only reacts to what a
review flags, and in one canary no review flagged it. The reviewer now
gets source keyed on the draft itself.

What is pinned here, on a synthetic tree:
  1. functions written as calls in two or more prose sections get an
     excerpt; a function named in one section does not; names inside
     code fences do not count;
  2. a register next to "read"/"write" is listed with its uses even when
     it is mentioned once; "read-only" is not an access claim, and
     sysctl declaration macros are skipped;
  3. a hook implementation is quoted only when the draft names it;
  4. build_review_prompt carries the block and the Accuracy and No-hedges
     text name it; a draft with nothing to ground adds no block.

Run: `python3 test_review_source_block.py`. Exits non-zero on failure.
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


def fn(name, stmt):
    return f"static void\n{name}(void *arg)\n{{\n\t{stmt};\n}}\n\n"


DRAFT = """# Interrupts

## Quick Summary

Drivers call `intr_setup_irq()` once. A call is quoted below.
`one_section_fn()` is named here only.

```c
intr_setup_irq(); fence_only_fn(); fence_only_fn();
```

## Step 6

`intr_setup_irq()` is called again. Acknowledging the interrupt is a read
of the CPU Interface's register (`GICC_IAR`). The table is read-only
(`CTLFLAG_RD_ONLY`). `gic_v3_post_filter()` handles `post_filter`.

## Step 7

`fence_only_fn` is mentioned in prose here, and `post_filter` again.
"""

top = tempfile.mkdtemp(prefix="rev-src-")
saved = mod.SRC_ROOT
try:
    write(top, "sys/kern/subr_intr.c",
          fn("intr_setup_irq", "x = 1") + fn("one_section_fn", "y = 2")
          + fn("fence_only_fn", "z = 3"))
    write(top, "sys/arm/arm/gic.c",
          fn("arm_gic_intr", "irq = gic_c_read_4(sc, GICC_IAR)"))
    write(top, "sys/arm64/arm64/gic_v3.c",
          fn("gic_v3_post_filter", "gic_icc_write(EOIR1, 1)")
          + "static device_method_t m[] = {\n"
          "\tDEVMETHOD(pic_post_filter,\tgic_v3_post_filter),\n};\n")
    write(top, "sys/dev/other/other.c",
          fn("other_post_filter", "nothing()")
          + "static device_method_t m[] = {\n"
          "\tDEVMETHOD(pic_post_filter,\tother_post_filter),\n};\n")
    write(top, "sys/kern/kern_sysctl.c",
          fn("sysctl_x", "flags = CTLFLAG_RD_ONLY"))
    mod.SRC_ROOT = top

    print("1) functions")
    funcs, other, upper = mod._review_grounding_names(DRAFT)
    check("two-section call form selected", "intr_setup_irq" in funcs,
          str(funcs))
    check("one-section function not selected",
          "one_section_fn" not in funcs, str(funcs))
    check("fence mentions do not count",
          "fence_only_fn" not in funcs, str(funcs))
    block = mod._review_source_block({"title": "T"}, DRAFT)
    check("excerpt quoted", "sys/kern/subr_intr.c:1:" in block
          and "intr_setup_irq(void *arg)" in block, block[:400])

    print("2) registers")
    check("access-claim register selected though mentioned once",
          upper[:1] == ["GICC_IAR"], str(upper))
    check("read-only and sysctl macros skipped",
          "CTLFLAG_RD_ONLY" not in upper, str(upper))
    check("uses listed with their function",
          "sys/arm/arm/gic.c:4 in `arm_gic_intr()`" in block, block)

    print("3) hooks")
    check("draft-named implementation quoted",
          "`gic_v3_post_filter()` implements `pic_post_filter`:" in block,
          block)
    check("implementation the draft does not name is left out",
          "other_post_filter" not in block, block)

    print("4) prompt")
    p = mod.build_review_prompt({"title": "Interrupts"}, DRAFT)
    check("block in the review prompt",
          "## Source for Names This Draft Relies On" in p)
    check("Accuracy criterion names it",
          "contradicts the code quoted in" in p)
    check("No-hedges rule allows the new issue shape",
          "(c) a draft sentence" in p)
    plain = mod.build_review_prompt({"title": "Interrupts"},
                                    "# T\n\n## Quick Summary\n\nPlain.\n")
    check("nothing to ground: no block",
          "## Source for Names This Draft Relies On" not in plain)
finally:
    mod.SRC_ROOT = saved
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
