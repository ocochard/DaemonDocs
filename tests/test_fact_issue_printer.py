#!/usr/bin/env python3
"""Every fact-check category counted in total_issues is printed.

ch15 and ch26 (2026-12-07) logged "found 1 issue(s):" with nothing under
it: the printer listed 7 of the 12 counted categories by hand, and the
issue was a bogus struct-field reference.

What is pinned here:
  1. every key whose length feeds `total_issues` in fact_check_draft has a
     label in _FACT_ISSUE_LABELS (read from the source, so adding a new
     counted category without a label fails this test);
  2. with every category non-empty, _print_fact_issues prints each label
     and each item, and path corrections keep their `old → new` form.

Run: `python3 test_fact_issue_printer.py`. Exits non-zero on failure.
"""
import contextlib
import importlib.util
import io
import os
import re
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


src = open(os.path.join(REPO, "generate-doc.py")).read()
body = src[src.index("def fact_check_draft("):]
body = body[:body.index("\ndef ", 10)]
var_to_key = {v: k for k, v in re.findall(r"'([a-z_]+)': ([a-z_]+),", body)}
total = body[body.index("'total_issues':"):]
total = total[:total.index("}")]
counted = {var_to_key[v] for v in re.findall(r"len\(([a-z_]+)\)", total)
           if v in var_to_key}
labelled = {k for k, _ in mod._FACT_ISSUE_LABELS}
check("1. every counted category has a printer label",
      counted and counted <= labelled, f"unlabelled: {sorted(counted - labelled)}")

facts = {k: [f"item-{k}"] for k in labelled}
facts["file_paths_corrected"] = ["sys/a.c → sys/b.c"]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mod._print_fact_issues(facts)
out = buf.getvalue()
missing = [lab for k, lab in mod._FACT_ISSUE_LABELS
           if lab not in out]
check("2. every label is printed", not missing, str(missing))
check("2. items are printed", "item-struct_field_refs_bogus" in out, out)
check("2. path correction keeps old → new",
      "`sys/a.c` → `sys/b.c`" in out, out)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
