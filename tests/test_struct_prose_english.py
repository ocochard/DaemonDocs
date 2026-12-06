#!/usr/bin/env python3
"""Prose "struct <English word>" must not become a missing-struct claim.

The MoE canaries (2026-12-06) fed the reviewer `immediately`, `you`,
`explains`, `assignment` and `overlays` as missing structs, from prose like
"the struct assignment copies ...". The word list in _ENGLISH_AFTER_STRUCT
cannot keep up, so plain-prose claims now need an identifier-shaped name.

What is pinned here:
  1. the five canary words in plain prose are not extracted;
  2. backticked and fenced `struct NAME` still count, plain words included;
  3. a prose claim with an identifier-shaped name (`struct bi_module`,
     the ch2 fabrication) still counts.

Run: `python3 test_struct_prose_english.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import sys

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


prose = ("Once the struct immediately follows the header, you copy it. "
         "Unlike a struct you allocate, the struct explains its layout. "
         "A struct assignment copies every field; the struct overlays it.")
got = set(mod._extract_struct_names(prose))
check("1. canary English words are not extracted",
      not got & {"immediately", "you", "explains", "assignment", "overlays"},
      str(got))

code = ("Each `struct mbuf` heads a chain, and `struct thread` owns it.\n"
        "```c\nstruct proc *p;\n```\n")
got = set(mod._extract_struct_names(code))
check("2. backticked and fenced claims still count",
      {"mbuf", "thread", "proc"} <= got, str(got))

got = set(mod._extract_struct_names("The loader fills struct bi_module."))
check("3. identifier-shaped prose claim still counts", "bi_module" in got,
      str(got))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
