#!/usr/bin/env python3
"""Rendered prompts must not carry the builders' source indentation.

All three prompt builders called `textwrap.dedent(f'''...''')`. The
f-string is evaluated first, so dedent sees the interpolated text, and any
interpolated line at column 0 (a step list, the symbol catalog, the
draft) makes the common indent zero: dedent was a no-op. Measured
2026-12 over every chapter in chapters.yaml, the writer prompt had ~108
lines indented 8+ spaces, the reviewer ~150, the revision prompt 38 --
every heading reached the model as `        ## Instructions`, which
Markdown reads as an indented code block.

Also pinned: the writer's "reading levels" requirement follows the
chapter's `sections:` instead of always demanding Quick Summary, Deep
Dive and Advanced Notes (ch1 opts out of Deep Dive and was told to write
one anyway).

Run: `python3 test_prompt_indent.py`. Exits non-zero on any failure.
"""
import importlib.util
import os
import sys

import yaml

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


def deep_lines(text):
    """Lines indented >= 8 spaces."""
    out = []
    for ln in text.split("\n"):
        if ln.strip() and len(ln) - len(ln.lstrip(" ")) >= 8:
            out.append(ln)
    return out


with open(os.path.join(REPO, "chapters.yaml")) as f:
    data = yaml.safe_load(f)
chapters = data["chapters"] if isinstance(data, dict) else data
# Chapters without a class diagram: their writer prompt has no legitimate
# deep indentation at all (the class hint nests bullets 8 deep on purpose).
plain = [c for c in chapters if c.get("mermaid", "flowchart") != "class"]
DRAFT = ("# T\n\n## Quick Summary\n\nProse.\n\n```c\nstruct x {\n"
         "        int deep_in_a_fence;\n};\n```\n")

print("1) no stray indentation in rendered prompts")
for label, build in (
        ("writer", lambda c: mod.build_chapter_prompt(c)),
        ("reviewer", lambda c: mod.build_review_prompt(c, DRAFT)),
        ("revision", lambda c: mod.build_revision_prompt(c, DRAFT, "r"))):
    bad = {}
    for ch in plain[:6]:
        deep = [ln for ln in deep_lines(build(ch))
                if "deep_in_a_fence" not in ln]
        if deep:
            bad[ch["title"]] = deep
    first = next(iter(bad.items()), None)
    check(f"{label}: no line indented 8+ spaces", not bad,
          f"{first[0]!r}: {len(first[1])} lines, e.g. {first[1][0]!r}"
          if first else "")

print("\n2) headings land at column 0")
ch = plain[0]
w = mod.build_chapter_prompt(ch)
r = mod.build_review_prompt(ch, DRAFT)
v = mod.build_revision_prompt(ch, DRAFT, "r")
for text, heading in ((w, "## Instructions"), (w, "## Mandatory Output Template"),
                      (r, "## Review Rubric"), (r, "## Your Output"),
                      (v, "## Your Task — PATCH MODE, NOT REWRITE MODE")):
    check(f"`{heading}` at column 0", f"\n{heading}\n" in text)
check("draft content is passed through untouched",
      "        int deep_in_a_fence;" in r and "        int deep_in_a_fence;" in v)
check("JSON braces render single, not doubled", '"criteria": {' in r
      and "{{" not in r.split("## Your Output")[1])

print("\n3) both rationale arms keep their relative indentation")
saved = mod.RATIONALE_ENUM
try:
    mod.RATIONALE_ENUM = True
    on = mod.build_review_prompt(ch, DRAFT)
finally:
    mod.RATIONALE_ENUM = saved
check("enum arm: no line indented 8+ spaces",
      not [ln for ln in deep_lines(on) if "deep_in_a_fence" not in ln])
check("enum arm: JSON key nested one level",
      '\n  "rationale_missing": [\n' in on and '\n  "issues": [\n' in on)
check("criteria entries nested two levels",
      '\n    "mermaid_diagram":' in on and '\n    "accessibility":' in on)

print("\n4) reading levels follow the chapter's sections")
default = dict(plain[0])
default.pop("sections", None)
w = mod.build_chapter_prompt(default)
check("default chapter: three reading levels",
      "with three reading levels:" in w and "**Deep Dive** —" in w)
no_deep = dict(default, sections=["Quick Summary", "Architecture",
                                  "Advanced Notes", "See Also"])
w = mod.build_chapter_prompt(no_deep)
req = w.split("Write a README.md")[1].split("Addresses these key questions")[0]
check("opted-out Deep Dive is not required", "**Deep Dive**" not in req, req)
check("remaining levels still required",
      "**Quick Summary**" in req and "**Advanced Notes**" in req)
check("count matches", "two reading levels" in req, req.split("\n")[0])

print()
if failures:
    print(f"{len(failures)} FAILURE(S): " + "; ".join(failures))
    sys.exit(1)
print("all checks passed")
