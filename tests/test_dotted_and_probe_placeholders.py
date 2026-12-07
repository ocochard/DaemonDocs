#!/usr/bin/env python3
"""Dotted parameter names and probe templates are not fact-check claims.

ch29 (Jails, full regen 2026-12-07) shipped with two false issues:
`struct cpuset->id` from the jail parameter `cpuset.id`, and a missing
DTrace probe `provider:::name`, the generic probe syntax.

What is pinned here:
  1. prose `NAME.FIELD` (jail parameter shape) is not a field claim;
  2. prose `NAME->FIELD` still is (the ch2 `bootinfo->bi_efi_memmap` case);
  3. `var.field` inside a C block with `struct NAME *var` still is;
  4. `provider:::name` and `foo:::bar` are not probe claims;
  5. a real-looking probe (`proc:::exec-success`) still is.

Run: `python3 test_dotted_and_probe_placeholders.py`. Exits non-zero on failure.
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


claims = mod._extract_struct_field_claims(
    "`cpuset.id` binds the jail to a set and `children.max` caps it.",
    known_structs=["cpuset", "children"])
check("1. prose dotted parameter is not a claim", claims == [], str(claims))

claims = mod._extract_struct_field_claims(
    "The loader fills `bootinfo->bi_efi_memmap` early.",
    known_structs=["bootinfo"])
check("2. prose arrow form still claims",
      ("bootinfo", "bi_efi_memmap") in claims, str(claims))

claims = mod._extract_struct_field_claims(
    "```c\nstruct cpuset *set;\nx = set.cs_id;\n```\n",
    known_structs=["cpuset"])
check("3. dot form inside C code still claims",
      ("cpuset", "cs_id") in claims, str(claims))

probes = mod._extract_dtrace_probes(
    "Probes are named `provider:::name`, as in `foo:::bar`.")
check("4. probe templates are not claims", probes == [], str(probes))

probes = mod._extract_dtrace_probes("Trace `proc:::exec-success` here.")
check("5. real probe still claimed", ("proc", "exec-success") in probes,
      str(probes))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
