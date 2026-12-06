#!/usr/bin/env python3
"""Struct-body extraction depth, and tab-defined struct field lookup.

1. `_STRUCT_DEF_RE` matched the body with a regex that allowed ONE
   level of nested braces. A fabricated body containing
   `union { struct { ... } in; } u;` (two levels) did not match at all,
   so the most elaborate inventions were never extracted, let alone
   checked. Extraction now finds `struct NAME {` and brace-balances.

2. `_real_struct_fields` built its candidate list with
   `grep -F "struct NAME"` -- a literal space. A struct written
   `struct<TAB>NAME {` whose file never spells it with a space
   (`ether_arp`, `ip_timestamp`, `ng_msghdr`) never got its defining
   file into the candidates and returned "verification unavailable",
   so every field claim about it passed unchecked. The definition-shape
   grep (`[[:space:]]`) already found the file; it is now unioned in.

Run: `python3 test_struct_nested_and_tab.py`. Exits non-zero on failure.
Source-dependent groups auto-skip when ~/freebsd-src is absent.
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

SRC = os.path.expanduser("~/freebsd-src")
HAVE_SRC = os.path.isdir(os.path.join(SRC, "sys"))
failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


# ---------------------------------------------------------------- 1
print("1) struct bodies with two nesting levels are extracted")
deep = """Here is the layout:

```c
struct fake_softc {
\tint\t\tsc_unit;
\tunion {
\t\tstruct {
\t\t\tuint32_t lo;
\t\t\tuint32_t hi;
\t\t} parts;
\t\tuint64_t whole;
\t} sc_counter;
\tvoid\t\t*sc_cookie;
};
```
"""
claims = mod._extract_struct_bodies(deep)
names = [c[0] for c in claims]
check("fake_softc extracted", names == ["fake_softc"], f"got {names}")
if claims:
    fields = claims[0][1]
    check("top-level fields parsed",
          {"sc_unit", "sc_counter", "sc_cookie"} <= set(fields),
          f"got {fields}")

three = ("```c\nstruct t3 { int a; union { struct { struct { int z; } y; } x; }"
         " u; int b; };\n```\n")
claims = mod._extract_struct_bodies(three)
check("three nesting levels extracted",
      [c[0] for c in claims] == ["t3"]
      and {"a", "u", "b"} <= set(claims[0][1]) if claims else False,
      f"got {claims}")

two = ("```c\nstruct one { int a; };\n\nstruct two {\n\tchar *b;\n"
       "\tstruct { int c; } d;\n};\n```\n")
names = [c[0] for c in mod._extract_struct_bodies(two)]
check("multiple structs in one block still split", names == ["one", "two"],
      f"got {names}")

cut = "```c\nstruct cutoff {\n\tint a;\n\tstruct {\n\t\tint b;\n```\n"
check("unbalanced (cut-off) body is skipped, not mis-parsed",
      mod._extract_struct_bodies(cut) == [])

# ---------------------------------------------------------------- 2
print()
print("2) tab-defined structs get real field sets")
if HAVE_SRC:
    WANT = {
        "ether_arp": {"ea_hdr", "arp_sha", "arp_spa", "arp_tha", "arp_tpa"},
        "ip_timestamp": {"ipt_code", "ipt_len", "ipt_ptr"},
        "ng_msghdr": {"version", "arglen", "cmd", "typecookie", "token"},
    }
    for name, want in WANT.items():
        mod._STRUCT_FIELDS_CACHE.clear()
        got = mod._real_struct_fields(name, SRC)
        check(f"struct {name} fields found", want <= set(got),
              f"got {sorted(got)}")
    mod._STRUCT_FIELDS_CACHE.clear()
    check("plain-space struct unaffected (proc)",
          "p_pid" in mod._real_struct_fields("proc", SRC))
else:
    print(f"  [SKIP] {SRC}/sys not present")

print()
if failures:
    print(f"FAILED: {len(failures)} check(s)")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("All checks passed.")
