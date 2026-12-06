#!/usr/bin/env python3
"""Wildcard path claims are verified as globs, never "corrected".

`_extract_file_paths` passes wildcard claims through (`sys/dev/*/if_*.c`
is how a chapter says "every NIC driver's main file"), but
`_verify_file_paths` tested them with `os.path.exists`, which takes the
`*` literally. So a correct claim fell through to the glob-correction
fallback, which then expanded the wildcard tree-wide:

    sys/amd64/amd64/*.c  ->  sys/cddl/dev/kinst/amd64/kinst_isa.c

A wrong correction is worse than none -- the writer trusts it (see the
"Glob corrections" note in CODE_MAP.md). Now a wildcard claim passes
when its glob is non-empty (under the same exemptions as a plain
path), and the correction fallback escapes every claimed component.

Run: `python3 test_path_wildcards.py`. Exits non-zero on failure.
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


print("1) the extractor passes wildcard claims through")
got = mod._extract_file_paths(
    "See `sys/amd64/amd64/*.c` and `sys/dev/*/if_*.c`.")
check("both wildcard paths extracted",
      {"sys/amd64/amd64/*.c", "sys/dev/*/if_*.c"} <= set(got), f"got {got}")

print()
print("2) wildcard claims verify against the tree")
if HAVE_SRC:
    REAL = ["sys/amd64/amd64/*.c", "sys/dev/*/if_*.c", "kern/*.c",
            "sys/kern/kern_fork.c"]
    out = mod._verify_file_paths(REAL, SRC)
    check("matching wildcards and plain paths pass", out == [],
          f"flagged {out}")

    print()
    print("3) empty wildcards are flagged, with no invented correction")
    # `sys/nope/amd64/*.c` is the shape the old fallback "corrected":
    # parent dir `amd64` exists elsewhere, so `sys/**/*.c` found kinst.
    FAKE = ["sys/nonexist/*.c", "sys/amd64/amd64/*.zzz",
            "sys/nope/amd64/*.c"]
    out = mod._verify_file_paths(FAKE, SRC)
    check("empty wildcards flagged verbatim", sorted(out) == sorted(FAKE),
          f"got {out}")
    check("no `→` correction offered for a wildcard",
          not any("→" in o for o in out), f"got {out}")

    out = mod._verify_file_paths(["sys/kern/kern_frok.c"], SRC)
    check("plain missing path still flagged", out == ["sys/kern/kern_frok.c"],
          f"got {out}")
else:
    print(f"  [SKIP] {SRC}/sys not present")

print()
if failures:
    print(f"FAILED: {len(failures)} check(s)")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("All checks passed.")
