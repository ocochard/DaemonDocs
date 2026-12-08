#!/usr/bin/env python3
"""Tests for the review gate and the reviewer-JSON extractor.

Two defects, both on the path from the reviewer's reply to "approved":

`_review_passes` / `_criteria_fail_count` iterated only the criteria the
reviewer happened to emit, and detected a FAIL with a case-sensitive
`startswith("FAIL")`. So `{"criteria": {"accuracy": "PASS"}}` approved a
chapter graded on one criterion of eight, and `"fail: ..."` or
`"**FAIL**: ..."` approved a chapter the reviewer had failed. Both
contradict the gate's own docstring ("a missing/typo'd criterion doesn't
sneak through and a real FAIL always blocks").

`_extract_json` could return a non-dict (a JSON list — what `_run_agent`
serialises when smolagents' forced `provide_final_answer` returns one),
which crashed `run_chapter` at `review_json.get(...)`. And its brace
counter latched onto the FIRST `{`, so a stray brace in prose before the
verdict made a perfectly good JSON object unextractable.

What is pinned here:
  1. every criterion in _REVIEW_CRITERIA is required; missing = FAIL;
  2. FAIL detection is case/whitespace/markdown-insensitive;
  3. "PASS: not required" (the conditional mermaid line) still passes;
  4. an invented extra key holding a FAIL still blocks;
  5. the fail count is capped at _N_CRITERIA (display + best_fails math);
  6. top-level rationale_missing is still ignored by the gate;
  7. _extract_json returns only dicts, prefers the one with "criteria",
     and survives a stray brace before the JSON.

Run: `python3 test_review_gate.py`. Exits non-zero on failure.
"""
import importlib.util
import json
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
    if not ok:
        if detail:
            print(f"         {detail}")
        failures.append(label)


def full(**over):
    crit = {k: "PASS: fine" for k in mod._REVIEW_CRITERIA}
    crit.update(over)
    return {"grade": "PASS", "criteria": crit, "issues": [], "praise": []}


print("1) every rubric criterion is required")
check("all eight PASS approves", mod._review_passes(full()) is True)
check("a single PASS criterion does NOT approve",
      mod._review_passes({"criteria": {"accuracy": "PASS"}}) is False)
check("and counts the seven missing ones as fails",
      mod._criteria_fail_count({"accuracy": "PASS"}) == mod._N_CRITERIA - 1,
      f"got {mod._criteria_fail_count({'accuracy': 'PASS'})}")
partial = full()
del partial["criteria"]["rationale"]
check("dropping one criterion blocks approval",
      mod._review_passes(partial) is False)
check("empty-string verdict is a fail",
      mod._review_passes(full(accuracy="   ")) is False)
check("null verdict is a fail",
      mod._review_passes(full(accuracy=None)) is False)

print("\n2) FAIL detection is not case/whitespace/markup sensitive")
for v in ("fail: wrong struct", "  FAIL: x", "Fail - x", "**FAIL**: x",
          "FAILED: x", "- FAIL: x"):
    check(f"{v!r} blocks", mod._review_passes(full(accuracy=v)) is False)
    check(f"{v!r} counts as one fail",
          mod._criteria_fail_count(full(accuracy=v)["criteria"]) == 1)
check("'PASS: no failures found' still passes",
      mod._review_passes(full(accuracy="PASS: no failures found")) is True)

print("\n3) conditionally-graded criterion")
check("mermaid 'PASS: not required' passes",
      mod._review_passes(full(mermaid_diagram="PASS: not required")) is True)

print("\n4) extra keys")
check("an extra PASS key is harmless",
      mod._review_passes(full(acuracy="PASS")) is True)
check("an extra FAIL key (typo'd name) blocks",
      mod._review_passes(full(acuracy="FAIL: bogus struct")) is False)

print("\n5) fail count stays within the display range")
everything_bad = {k: "FAIL" for k in mod._REVIEW_CRITERIA}
everything_bad.update({"x1": "FAIL", "x2": "FAIL"})
check("capped at _N_CRITERIA",
      mod._criteria_fail_count(everything_bad) == mod._N_CRITERIA,
      f"got {mod._criteria_fail_count(everything_bad)}")
check("non-dict criteria = worst case",
      mod._criteria_fail_count(None) == mod._N_CRITERIA)

print("\n6) top-level rationale_missing does not reach the gate")
check("populated list still approves",
      mod._review_passes(full() | {"rationale_missing": ["BIO_UNMAPPED"]})
      is True)

print("\n7) _extract_json")
verdict = full()
check("plain JSON object", mod._extract_json(json.dumps(verdict)) == verdict)
check("a JSON list is not returned",
      mod._extract_json(json.dumps([verdict])) == verdict,
      "a list wrapping the verdict should yield the verdict dict, not a list")
check("a list of strings yields None",
      mod._extract_json(json.dumps(["a", "b"])) is None)
check("a bare number yields None", mod._extract_json("42") is None)
check("non-str input yields None", mod._extract_json(None) is None)
prose = ("The `{` in the sample is unbalanced, see struct foo { int x;\n\n"
         + json.dumps(verdict) + "\n\nDone.")
got = mod._extract_json(prose)
check("stray brace in prose before the JSON is skipped",
      got == verdict, f"got {got!r}"[:200])
two = json.dumps({"note": "preamble"}) + "\n" + json.dumps(verdict)
check("the dict holding 'criteria' wins over an earlier dict",
      mod._extract_json(two) == verdict)
check("falls back to the first dict when none has criteria",
      mod._extract_json('x {"a": 1} y {"b": 2}') == {"a": 1})
broken = ('{"grade": "PASS", "criteria": {"completeness": '
          '"PASS: discussion of "background processing" here"}}')
check("unescaped inner quotes are repaired, text kept",
      mod._extract_json(broken) == {"grade": "PASS", "criteria": {
          "completeness": 'PASS: discussion of "background processing" here'}},
      f"got {mod._extract_json(broken)!r}")

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("all review-gate checks passed")
