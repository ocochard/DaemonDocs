#!/usr/bin/env python3
"""Reviewer wording is a proposal, and macro uses ground register claims.

ch24 canary (2026-12-09) shipped 8/8 with a false claim the reviewer
prescribed: "the EOI ... a read of GICC_IAR on arm64". The writer adopted
the suggested wording verbatim, and the only name the issue gave was the
register. Where GICC_IAR is used settles it: a read in the dispatch loop,
never in a hook.

What is pinned here, on a synthetic tree:
  1. the revision task says suggested wording must be checked against
     the source first;
  2. UPPER_CASE names come from Accuracy issues only;
  3. uses are listed with their enclosing function, `#define` lines are
     not uses, and a use outside any function is "at file scope";
  4. uses in files the draft names rank first, and the list is capped;
  5. the section reaches build_revision_prompt.

Run: `python3 test_revision_suggestion_and_macros.py`. Exits non-zero on
failure.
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


top = tempfile.mkdtemp(prefix="rev-macros-")
saved = mod.SRC_ROOT
try:
    write(top, "sys/arm/arm/gic.c",
          "#define\tGICC_IAR\t0x000C\n\n"
          "static int\narm_gic_intr(void *arg)\n{\n"
          "\tirq = gic_c_read_4(sc, GICC_IAR);\n\treturn (0);\n}\n\n"
          "static uint32_t regs[] = { GICC_IAR };\n")
    other = "".join(f"static void\nf{i}(void)\n{{\n\tx = GICC_IAR;\n}}\n\n"
                    for i in range(10))
    write(top, "sys/zz/other.c", other)
    mod.SRC_ROOT = top
    draft = "# Interrupts\n\nOn arm64 `gic.c` reads `GICC_IAR` in a hook.\n"

    print("1) suggestion rule")
    p = mod.build_revision_prompt({"title": "T"}, draft, "r")
    check("task says suggested wording is a proposal",
          "is a proposal, not a checked fact" in p
          and "source, not the suggestion" in p, p[-1500:])

    check("task forbids citing the working notes in the chapter "
          "(canary 3 leaked 'The register-usage data in this tree')",
          "working notes for you, not part of the chapter" in p
          and '"the register-usage data"' in p, p[-1500:])

    print("2) names")
    issues = ["Accuracy (blocking): EOI is a read of GICC_IAR; see "
              "`PIC_EOI`.", "Clarity: explain MSI_INTEL_ADDR_BASE."]
    names = mod._issue_macro_names(issues)
    check("Accuracy issue names only",
          names == ["GICC_IAR", "PIC_EOI"], str(names))

    print("3-4) uses")
    u = mod._macro_uses(["GICC_IAR"], draft, top)
    check("use with enclosing function",
          "sys/arm/arm/gic.c:6 in `arm_gic_intr()`" in u, u)
    check("#define line is not a use", "0x000C" not in u, u)
    check("use outside a function is at file scope",
          "gic.c:10 at file scope" in u, u)
    first = u.splitlines()[1] if len(u.splitlines()) > 1 else ""
    check("draft-named file first", "sys/arm/arm/gic.c" in first, u)
    check("list capped", "... and" in u and u.count("  - sys/") == 6, u)

    print("5) prompt")
    review = json.dumps({"criteria": {}, "issues": issues})
    p = mod.build_revision_prompt({"title": "T"}, draft, review)
    check("section in the revision prompt",
          "## Where Registers and Macros in Accuracy Issues Are Used" in p
          and "in `arm_gic_intr()`" in p)
finally:
    mod.SRC_ROOT = saved
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
