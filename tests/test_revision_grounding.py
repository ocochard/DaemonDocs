#!/usr/bin/env python3
"""The revision prompt lists every mention of a flagged name and quotes
the source of functions named in Accuracy issues.

ch24 (interrupts, 2026-12-09) failed Accuracy four rounds running: "who
sends the EOI" was stated in three sections, each revision patched the
flagged one, and the next review found a leftover. It also shipped "the
hooks read GICC_IAR" while gic_v3_post_filter() writes EOIR1, which the
reviewer, having no source, could not see.

What is pinned here, on a synthetic tree:
  1. names come from backticks and bare snake_case, call forms first;
  2. the mention list gives section and text for each line, skips a name
     mentioned once, and does not read `#define` in a fence as a heading;
  3. excerpts quote a definition with its K&R return type, skip a
     prototype-only name and a field name, and use Accuracy issues only;
  4. a body over the line cap is cut with a read_freebsd_source marker;
  5. build_revision_prompt carries both sections, and a review that is
     not JSON adds neither.

Run: `python3 test_revision_grounding.py`. Exits non-zero on failure.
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


DRAFT = """# Interrupts

## Quick Summary

The filter calls `gic_post_filter()` to send the EOI.

## Step 6

```c
#define GIC_FAKE 1
```

Here `gic_post_filter()` only acknowledges, and `ie_post_filter` runs.
`gic_set_cfg` appears once.
"""

top = tempfile.mkdtemp(prefix="rev-ground-")
saved = mod.SRC_ROOT
try:
    long_body = "\n".join(f"\tx{i} = {i};" for i in range(60))
    write(top, "sys/arm64/arm64/gic.c",
          "static void\ngic_post_filter(device_t dev, struct intr_irqsrc *i)\n"
          "{\n\tgic_icc_write(EOIR1, 1);\n}\n\n"
          f"void\ngic_long(void)\n{{\n{long_body}\n}}\n")
    write(top, "sys/arm64/include/gic.h",
          "void gic_proto_only(device_t);\n")
    write(top, "sys/arm64/arm64/other.c",
          "static void\ncaller(void)\n{\n\tgic_proto_only(NULL);\n}\n")
    mod.SRC_ROOT = top

    print("1) names")
    issues = [
        "Accuracy (blocking): `gic_post_filter()` is said to send the EOI "
        "and also to only acknowledge; ie_post_filter's job differs.",
        "Clarity: `gic_set_cfg` and `struct intr_irqsrc` need a gloss.",
    ]
    names = mod._review_issue_names(issues)
    check("call forms first, bare snake_case kept",
          names[0] == "gic_post_filter" and "ie_post_filter" in names
          and "intr_irqsrc" in names, str(names))
    acc = mod._review_issue_names(issues, accuracy_only=True)
    check("accuracy_only drops the Clarity issue",
          "gic_set_cfg" not in acc and "gic_post_filter" in acc, str(acc))

    print("2) mention list")
    ml = mod._draft_mentions(DRAFT, names)
    check("both sections listed for a name said twice",
          "Quick Summary" in ml and "Step 6" in ml, ml)
    check("a name mentioned once is skipped", "gic_set_cfg" not in ml, ml)
    check("#define in a fence is not a heading",
          "define GIC_FAKE" not in ml, ml)

    print("3-4) excerpts")
    ex = mod._function_excerpts(
        ["gic_post_filter", "gic_proto_only", "ie_post_filter", "gic_long"],
        top)
    check("definition quoted with its return type",
          "sys/arm64/arm64/gic.c:1:" in ex and "static void\ngic_post_filter("
          in ex and "EOIR1" in ex, ex[:300])
    check("prototype-only and field names give no excerpt",
          "gic_proto_only" not in ex and "ie_post_filter" not in ex, ex[:300])
    check("long body cut with a read marker",
          "more lines: read_freebsd_source(path='sys/arm64/arm64/gic.c'"
          in ex and "x59 = 59" not in ex, ex[-300:])

    print("5) prompt")
    review = json.dumps({"grade": "NEEDS_REVISION", "criteria": {},
                         "issues": issues})
    p = mod.build_revision_prompt({"title": "Interrupts"}, DRAFT, review)
    check("mention list in the prompt",
          "## Every Place the Flagged Names Appear" in p)
    check("source excerpts in the prompt",
          "## Source of Functions Named in Accuracy Issues" in p
          and "gic_icc_write(EOIR1, 1);" in p)
    check("sections come before the draft",
          p.index("## Every Place") < p.index("## Current Draft"))
    plain = mod.build_revision_prompt({"title": "Interrupts"}, DRAFT, "r")
    check("non-JSON review adds neither",
          "## Every Place" not in plain and "## Source of" not in plain)
finally:
    mod.SRC_ROOT = saved
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
