#!/usr/bin/env python3
"""Reviewer verdicts with unescaped inner quotes must still parse.

ch42 (ACPI, improve pass 2026-12-08): review 3 was an all-PASS verdict, but
it quoted code with unescaped quotes (`AcpiWalkResources(..., "_CRS", ...)`),
so it did not parse. _extract_json then fell back to a fragment dict with
no "criteria", the loop graded it 0/8, and the approval was lost.

What is pinned here:
  1. the real ch42 verdict (fixture) parses to 8 PASS criteria and passes
     the gate;
  2. a synthetic verdict with inner quotes keeps the quoted text;
  3. valid JSON, including escaped quotes, parses unchanged;
  4. a raw newline inside a string value is tolerated;
  5. a dict without "criteria" is not accepted as a review: run_chapter
     retries the parse instead of grading it 0/8.

Run: `python3 test_review_json_repair.py`. Exits non-zero on failure.
"""
import contextlib
import importlib.util
import io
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


print("1) the real ch42 verdict")
real = open(os.path.join(HERE, "fixtures", "review_unescaped_quotes.txt")).read()
r = mod._extract_json(real)
crit = (r or {}).get("criteria", {})
check("parses with all criteria", len(crit) == 8, str(r)[:200])
check("passes the gate", bool(r) and mod._review_passes(r))

print("2-4) synthetic shapes")
bad = ('{"grade": "NEEDS_REVISION", "criteria": {"accuracy": "FAIL: calls '
       'f(x, "a", y) wrongly"}}')
r = mod._extract_json(bad)
check("inner quotes repaired, text kept",
      r and '"a"' in r["criteria"]["accuracy"], str(r))
good = {"grade": "PASS", "criteria": {"accuracy": 'PASS: uses "x" right'}}
check("valid JSON unchanged", mod._extract_json(json.dumps(good)) == good)
nl = '{"grade": "PASS", "criteria": {"accuracy": "PASS: line one\nline two"}}'
r = mod._extract_json(nl)
check("raw newline tolerated", r and "line two" in r["criteria"]["accuracy"],
      str(r))

print("5) a fragment is retried, not graded")
TMP = tempfile.mkdtemp(prefix="review-json-")
saved = mod.SRC_ROOT
mod.SRC_ROOT = TMP
try:
    mod.build_chapter_prompt = lambda ch: "PROMPT"
    mod.build_review_prompt = lambda ch, d: "REVIEW\n" + d
    mod._provenance_footer = lambda: "\n"
    mod.fact_check_draft = lambda d, root, extra_search_dirs=None, **kw: {
        "total_issues": 0, "jargon_unglossed": [], "acronyms_unexpanded": []}
    passing = json.dumps({"grade": "PASS", "criteria": {
        k: "PASS" for k in mod._REVIEW_CRITERIA}})
    replies = iter(['{"note": "no criteria here"}', passing])
    body = "# T\n\n## Quick Summary\n\n" + "Body text.\n" * 80

    def fake_run(agent, label, prompt, stats=None, variables=None,
                 max_steps=None):
        if label.startswith("review"):
            return next(replies)
        return variables["draft"] if variables else body

    mod._run_agent = fake_run
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok = mod.run_chapter({"title": "T", "output_file": "t.md"},
                             None, None, 2, initial_draft=body)
    log = buf.getvalue()
    check("parse retry used instead of a 0/8 grade",
          "could not parse JSON, retrying once" in log
          and "(0/8 criteria pass)" not in log, log[-400:])
    check("retried verdict approves the chapter",
          ok and "UNVERIFIED" not in open(os.path.join(TMP, "t.md")).read())
finally:
    mod.SRC_ROOT = saved
    shutil.rmtree(TMP, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
