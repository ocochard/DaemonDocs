#!/usr/bin/env python3
"""A function name that exists only in a comment must not verify.

`_verify_functions` had two holes that combined into a rubber stamp:

  * stage 2 (BSD `grep -E`) was `ID *\\*? *ID\\(`, whose separators can
    all be empty, so it kept any line containing `name(` -- call sites
    and comment lines included;
  * stage 3's return-type alternative was unanchored and accepted ANY
    word before the name, so prose like `* trigger a KASSERT in
    relpbuf().` read as a definition with return type `in`.

`getpbuf` and `relpbuf` were removed from the tree; both survive only
in two comments in `sys/vm/swap_pager.c`, and both verified. A chapter
teaching them as the current pbuf API would have passed fact-check.

The fix anchors stage 2 and stage 3 at line start (so a line whose
first non-blank is `*`, `/*` or `//` cannot match) and stops the token
run at a newline. It must keep verifying K&R definitions (name at
column 0), `#define NAME(` macros, and function-pointer members, which
other tests already pin.

Run: `python3 test_func_verify_comments.py`. Exits non-zero on failure.
Source-dependent groups auto-skip when ~/freebsd-src is absent.
"""
import importlib.util
import os
import re
import subprocess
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


captured = {}
_real = mod._verify_with_cache


def _spy(kind, symbols, src_root, pattern_template, shape_grep, **kw):
    captured["pattern"] = pattern_template
    captured["shape"] = shape_grep
    return []


mod._verify_with_cache = _spy
try:
    mod._verify_functions(["x_probe"], "/nonexistent")
finally:
    mod._verify_with_cache = _real
PAT = captured["pattern"]
SHAPE = captured["shape"]


def stage2_keeps(line):
    """Run the REAL shape filter through BSD grep, as the pipeline does."""
    r = subprocess.run(["grep", "-E", SHAPE], input=line + "\n",
                       capture_output=True, text=True)
    return r.returncode == 0


def stage3_accepts(line, name):
    return re.search(PAT.format(alt=re.escape(name)), line + "\n",
                     re.MULTILINE) is not None


# ---------------------------------------------------------------- 1
print("1) comment lines are rejected by both stages")
COMMENTS = [
    ("\t * trigger a KASSERT in relpbuf().", "relpbuf"),
    ("\t\t * higher priority than getpbuf() to finish faster.", "getpbuf"),
    ("/* call getpbuf() first */", "getpbuf"),
    ("// see relpbuf(bp) below", "relpbuf"),
    (" *\tint getpbuf(int *pfreecnt)", "getpbuf"),
]
for line, name in COMMENTS:
    check(f"stage 3 rejects {line.strip()!r}",
          not stage3_accepts(line, name))
    check(f"stage 2 drops {line.strip()!r}", not stage2_keeps(line))

# ---------------------------------------------------------------- 2
print()
print("2) definition-shaped lines are kept by both stages")
DEFS = [
    ("static int\tfoo_bar(struct thread *td)", "foo_bar"),
    ("void *foo_bar(void);", "foo_bar"),
    ("struct inpcb *foo_bar(struct inpcbinfo *, int);", "foo_bar"),
    ("\tint\t\t foo_bar (int a);", "foo_bar"),
    ("foo_bar(struct mbuf *m, int off)", "foo_bar"),          # K&R
    ("#define\tFOO_BAR(p)\tmtx_lock(&(p)->p_mtx)", "FOO_BAR"),
    ("# define FOO_BAR(x) (x)", "FOO_BAR"),
]
for line, name in DEFS:
    check(f"stage 2 keeps {line.strip()!r}", stage2_keeps(line))
    check(f"stage 3 accepts {line.strip()!r}", stage3_accepts(line, name))
check("a parenthesised call site is not a definition",
      not stage3_accepts("\treturn (foo_bar(td));", "foo_bar"))

# Unrelated lines concatenated in grep output must not chain into one
# "definition" across the newline.
check("token run does not cross lines",
      not stage3_accepts("\tstatic\n * x getpbuf(", "getpbuf"))

# ---------------------------------------------------------------- 3
print()
print("3) the tree: comment-only names flagged, real ones verified")
if HAVE_SRC:
    mod._FACT_CHECK_CACHE.clear()
    gone = mod._verify_functions(["getpbuf", "relpbuf"], SRC)
    check("getpbuf / relpbuf (comment-only, removed) reported missing",
          sorted(gone) == ["getpbuf", "relpbuf"], f"missing={gone}")
    REAL = ["tcp_newtcpcb", "uma_zalloc", "malloc", "PROC_LOCK",
            "TAILQ_INSERT_TAIL", "DPCPU_GET", "VOP_LOCK", "mtx_lock",
            "sv_fetch_syscall_args", "pgo_getpages", "vm_page_alloc"]
    mod._FACT_CHECK_CACHE.clear()
    miss = mod._verify_functions(REAL, SRC)
    check("real functions, macros and fn-pointer members verify",
          miss == [], f"missing={miss}")
else:
    print(f"  [SKIP] {SRC}/sys not present")

print()
if failures:
    print(f"FAILED: {len(failures)} check(s)")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("All checks passed.")
