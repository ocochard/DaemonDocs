#!/usr/bin/env python3
"""Tests for the man-page and AsciiDoc cleaners that feed the book corpus.

`_clean_troff` (man9 pages) and `_clean_asciidoc` (freebsd-doc) turn
markup into the text the TF-IDF index tokenizes. Both used to delete the
API names the writer searches for:

  1. _clean_troff dropped every macro line, and in mdoc the macro
     arguments ARE the names (`.Fn malloc`, `.Dv M_WAITOK`, `.Xr numa 4`):
     the real malloc.9 kept 2 whole-word "malloc" of 22.
  2. _clean_troff stripped every backslash before its named-escape
     replacements ran, so `\\(em` survived as "(em".
  3. _clean_asciidoc's emphasis pattern matched the underscores inside
     identifiers: vm_page_alloc -> vmpagealloc.
  4. _clean_asciidoc's role-marker pattern `\\[^.*?\\]` could never match,
     so `[.filename]#/etc/rc.conf#` leaked markup.

Run: `python3 test_doc_cleaners.py`. Exits non-zero on any failure.
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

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


MAN = r""".\" Copyright line that must not reach the corpus
.Dd May 12, 2026
.Dt FOO 9
.Os
.Sh NAME
.Nm foo_alloc ,
.Nm foo_free
.Nd allocate foos
.Sh SYNOPSIS
.In sys/foo.h
.Ft void *
.Fn foo_alloc "size_t size" "int flags"
.Sh DESCRIPTION
The
.Nm
function allocates a foo.
.Pp
Pass
.Dv M_WAITOK
or
.Dv M_NOWAIT
in
.Fa flags ;
see
.Xr malloc 9 .
.Bl -tag -width indent
.It Dv FOO_ZERO
Zero the foo\(emalways.
.It Fl v
Be verbose.
.El
"""

print("1) _clean_troff keeps macro arguments")
out = mod._clean_troff(MAN)
for name in ("foo_alloc", "foo_free", "M_WAITOK", "M_NOWAIT", "FOO_ZERO",
             "flags", "sys/foo.h", "size_t size"):
    check(f"`{name}` survives", name in out)
check("`.Xr malloc 9` renders as malloc(9)", "malloc(9)" in out, out[-400:])
check("bare `.Nm` renders as the page name",
      re.search(r"The\nfoo_alloc\nfunction", out) is not None, out)
check("`.Fl v` renders as -v", "\n-v\n" in out)
check("trailing punctuation attaches", "flags;" in out and "malloc(9)." in out)
check("NAME heading kept", "NAME\n====" in out)
check("comment lines dropped", "Copyright" not in out)
check("layout macros dropped", "-tag" not in out and "May 12" not in out)
check("a bare `.It`-style empty line adds no blank", "\n\n\n" not in out)

print()
print("2) named escapes run before the catch-all")
check("\\(em becomes a dash, not '(em'",
      "(em" not in out and "foo--always" in out, out[-120:])
check("\\& and \\- handled",
      mod._clean_troff("a\\&b c\\-d") == "ab c-d",
      repr(mod._clean_troff("a\\&b c\\-d")))

real = os.path.join(os.path.expandvars(os.environ.get(
    "FREEBSD_SRC", "${HOME}/freebsd-src")), "share/man/man9/malloc.9")
if os.path.isfile(real):
    raw = Path(real).read_text(errors="ignore")
    n_raw = len(re.findall(r"\bmalloc\b", raw))
    n_out = len(re.findall(r"\bmalloc\b", mod._clean_troff(raw)))
    # The raw count includes one in the license header (dropped).
    check("real malloc.9 keeps nearly every `malloc`", n_out >= n_raw - 2,
          f"raw={n_raw} cleaned={n_out}")
else:
    check("real malloc.9 check skipped (no FreeBSD tree)", True)

print()
print("3) _clean_asciidoc keeps underscores inside identifiers")
cases = [
    ("Call vm_page_alloc() first.", "Call vm_page_alloc() first."),
    ("The `vm_page_alloc` function.", "The vm_page_alloc function."),
    ("Use *vm_map_entry* here.", "Use vm_map_entry here."),
    ("Both mtx_init and sched_lock exist.", "Both mtx_init and sched_lock exist."),
    ("This is _italic_ and *bold* and **strong**.",
     "This is italic and bold and strong."),
]
for src, want in cases:
    got = mod._clean_asciidoc(src)
    check(f"{src!r}", got == want, f"got {got!r}")

print()
print("4) role markers and anchor lines")
got = mod._clean_asciidoc("Edit [.filename]#/etc/rc.conf# now.")
check("[.filename]#path# unwraps to the path", got == "Edit /etc/rc.conf now.",
      f"got {got!r}")
got = mod._clean_asciidoc("[.programlisting]\nkldload foo")
check("bare [.role] line removed", got == "kldload foo", f"got {got!r}")
got = mod._clean_asciidoc("[#my-anchor]\nText.")
check("[#anchor] line skipped", got == "Text.", f"got {got!r}")
got = mod._clean_asciidoc("Array a[i] stays.")
check("ordinary brackets untouched", got == "Array a[i] stays.", f"got {got!r}")

print()
if failures:
    print(f"{len(failures)} FAILURE(S): {', '.join(failures)}")
    sys.exit(1)
print("all doc-cleaner tests passed")
