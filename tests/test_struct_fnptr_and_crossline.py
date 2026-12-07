#!/usr/bin/env python3
"""Function-pointer members are fields; `struct` + next-line word is not a tag.

ch36 (mbuf, full regen 2026-12-07) kept two false fact-check issues:
`struct m_tag->m_tag_free` reported bogus, although m_tag declares
`void (*m_tag_free)(struct m_tag *);`, and a missing struct `The`, read
across a heading that ends "... in one struct" and a paragraph starting
"The header ...".

What is pinned here:
  1. function-pointer members (also with an array shape) are fields;
  2. ordinary members around them still parse;
  3. `struct` at line end followed by a capitalised word on the next line
     is not a struct claim, and a capitalised plain word in prose is not;
  4. `struct mbuf` on one line, in prose or code, still is;
  5. the real struct m_tag has m_tag_free (skipped without a tree).

Run: `python3 test_struct_fnptr_and_crossline.py`. Exits non-zero on failure.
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


f = mod._parse_struct_fields(
    "\tSLIST_ENTRY(m_tag) m_tag_link;\n\tuint16_t m_tag_id;\n"
    "\tvoid (*m_tag_free)(struct m_tag *);\n\tint (*handlers[4])(void);\n")
check("1. function-pointer members", {"m_tag_free", "handlers"} <= set(f), str(f))
check("2. ordinary members still parse",
      {"m_tag_link", "m_tag_id"} <= set(f), str(f))

text = ("### Two linked lists in one struct\n\nThe header holds them. "
        "A Struct Overview follows.")
got = set(mod._extract_struct_names(text))
check("3. no cross-line or capitalised prose tag",
      not got & {"The", "Overview"}, str(got))

got = set(mod._extract_struct_names(
    "Each `struct mbuf` heads a chain.\n```c\nstruct mbuf *m;\n```\n"))
check("4. one-line struct mbuf still claimed", "mbuf" in got, str(got))

src = mod.SRC_ROOT
if os.path.isfile(os.path.join(src, "sys/sys/mbuf.h")):
    real = mod._real_struct_fields("m_tag", src)
    check("5. real struct m_tag has m_tag_free", "m_tag_free" in real,
          str(sorted(real)))
else:
    print("  (no FreeBSD tree; real m_tag check skipped)")

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
