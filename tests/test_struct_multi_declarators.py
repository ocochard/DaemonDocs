#!/usr/bin/env python3
"""Every declarator in a struct member declaration is a real field.

Full regen 2026-12-07: `struct mbuf->m_flags` was reported as a bogus
field in ch26 (busdma) and would have hit every networking chapter.
struct mbuf declares it as the second declarator of a bitfield pair,

    uint32_t   m_type:8,
               m_flags:24;

and the parser kept only the first piece before `:`. Plain `int a, b;`
lost `a` the same way.

What is pinned here:
  1. both declarators of a split bitfield pair are fields;
  2. `int a, b;` and `char *p, buf[8];` yield every name;
  3. single declarators, macros and anonymous unions still parse as before;
  4. the real struct mbuf on ~/freebsd-src has m_flags (skipped if absent).

Run: `python3 test_struct_multi_declarators.py`. Exits non-zero on failure.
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
    "\tuint32_t\t m_type:8,\t/* type */\n\t\t\t m_flags:24;\t/* flags */\n")
check("1. both bitfield declarators", {"m_type", "m_flags"} <= set(f), str(f))

f = mod._parse_struct_fields("int a, b;\nchar *p, buf[8];\n")
check("2. every plain declarator", {"a", "b", "p", "buf"} <= set(f), str(f))

f = mod._parse_struct_fields(
    "int x;\nTAILQ_ENTRY(proc) p_list;\nunion {\n int u1;\n long u2;\n};\n"
    "unsigned flag:1;\n")
check("3. existing shapes unchanged",
      {"x", "p_list", "u1", "u2", "flag"} <= set(f), str(f))

src = mod.SRC_ROOT
if os.path.isfile(os.path.join(src, "sys/sys/mbuf.h")):
    real = mod._real_struct_fields("mbuf", src)
    check("4. real struct mbuf has m_flags and m_type",
          {"m_flags", "m_type"} <= set(real), str(sorted(real))[:200])
else:
    print("  (no FreeBSD tree; real-mbuf check skipped)")

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
