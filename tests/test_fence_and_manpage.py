#!/usr/bin/env python3
"""Tests for fence masking and man-page target selection in the phase-4
rewriters.

Three defects:

  1. `_FENCED_BLOCK_RE` was bound twice. The man-ref linker's
     `` ```.*?``` `` was silently replaced at import by the struct
     verifier's newline-requiring pattern, so a single-line ``` block was
     not masked and its `name(N)` got rewritten into a link inside code.
     The linker now uses its own `_CODE_FENCE_SPAN_RE`.
  2. `_sanitize_chapter_links` / `_sanitize_doc_urls` collapsed `\\n{3,}`
     across the WHOLE document after dropping a list item, squeezing
     blank lines inside code samples. `_collapse_blank_runs` skips fences.
  3. `_build_manpage_index` only preferred `share/man/manN/`; every other
     collision went to whichever copy `os.walk` met first, which linked
     diff(1) to contrib/libdiff and login(1) to heimdal while FreeBSD's
     own page sat in usr.bin/. Ranking is now share/man > native >
     secure/ > contrib|crypto, then path order — walk order no longer
     matters.

Run: `python3 test_fence_and_manpage.py`. Exits non-zero on failure.
"""
import importlib.util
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
    if not ok:
        if detail:
            print(f"         {detail}")
        failures.append(label)


PAGES = [
    "share/man/man5/ar.5", "contrib/elftoolchain/ar/ar.5",
    "usr.bin/diff/diff.1", "contrib/libdiff/man/diff.1",
    "usr.bin/login/login.1", "crypto/heimdal/appl/login/login.1",
    "usr.sbin/config/config.5", "secure/lib/libcrypto/man/man5/config.5",
    "secure/lib/libcrypto/man/man3/EVP_md5.3",
    "crypto/heimdal/doc/doxyout/hcrypto/man/man3/EVP_md5.3",
    "contrib/telnet/telnet/telnet.1",
    "crypto/heimdal/appl/telnet/telnet/telnet.1",
    "usr.bin/ssh-copy-id/ssh-copy-id.1",
    "crypto/openssh/contrib/ssh-copy-id.1",
    "share/man/man9/mbuf.9",
]
EXPECT = {
    "ar(5)": "share/man/man5/ar.5",
    "diff(1)": "usr.bin/diff/diff.1",
    "login(1)": "usr.bin/login/login.1",
    "config(5)": "usr.sbin/config/config.5",
    "EVP_md5(3)": "secure/lib/libcrypto/man/man3/EVP_md5.3",
    "telnet(1)": "contrib/telnet/telnet/telnet.1",
    "ssh-copy-id(1)": "usr.bin/ssh-copy-id/ssh-copy-id.1",
    "mbuf(9)": "share/man/man9/mbuf.9",
}

TMP = tempfile.mkdtemp(prefix="daemondocs-man-")
try:
    for rel in PAGES:
        full = os.path.join(TMP, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, "w").close()

    print("1) collision ranking, independent of walk order")
    real_walk = os.walk

    def walk_reversed(top, *a, **kw):
        out = list(real_walk(top, *a, **kw))
        for dirpath, dirs, files in reversed(out):
            yield dirpath, dirs, list(reversed(files))

    results = []
    for label, walker in (("forward", real_walk), ("reversed", walk_reversed)):
        mod._MANPAGE_INDEX_CACHE.clear()
        mod.os.walk = walker
        try:
            idx = mod._build_manpage_index(TMP)
        finally:
            mod.os.walk = real_walk
        results.append(idx)
        for key, want in EXPECT.items():
            check(f"{label}: {key} -> {want}", idx.get(key) == want,
                  f"got {idx.get(key)}")
    check("both walk orders give the same index", results[0] == results[1])

    print("\n2) man-ref linker masks single-line fences")
    mod._MANPAGE_INDEX_CACHE.clear()
    mod.SRC_ROOT = TMP
    body = ("Prose cites mbuf(9) here.\n\n"
            "```mbuf(9) inside a one-line fence```\n\n"
            "```c\n/* mbuf(9) in a normal block */\n```\n")
    out, n = mod._link_manpage_refs(body, "sys/kern/README.md")
    check("prose ref is linked", "[mbuf(9)](" in out.split("\n")[0], out)
    check("one-line fence is untouched",
          "```mbuf(9) inside a one-line fence```" in out, out)
    check("multi-line fence is untouched",
          "/* mbuf(9) in a normal block */" in out, out)
    check("exactly one link made", n == 1, f"n={n}")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\n3) blank-line collapsing skips code blocks")
code = "```sh\ncat <<EOF\na\n\n\n\nb\nEOF\n```"
doc = "Intro.\n\n\n\nMore.\n\n" + code + "\n\n\n\nTail.\n"
got = mod._collapse_blank_runs(doc)
check("prose runs collapse", "Intro.\n\nMore." in got
      and "```\n\nTail." in got, repr(got))
check("code block blank lines survive", code in got, repr(got))

mod._KNOWN_DOC_SLUGS_CACHE = {"books/handbook": {"geom"}, "articles": set()}
page = ("## See Also\n\n"
        "- [GEOM](https://docs.freebsd.org/en/books/handbook/geom/)\n\n\n"
        "- [Bogus](https://docs.freebsd.org/en/books/handbook/nope/)\n\n\n"
        "## Example\n\n" + code + "\n")
new, dropped = mod._sanitize_doc_urls(page, "sys/README.md")
check("doc-url sanitizer dropped the bogus item", dropped == 1, f"{dropped}")
check("and left the code block intact", code in new, repr(new))
check("and still collapsed the prose gap", "geom/)\n\n## Example" in new,
      repr(new))

chap = ("## See Also\n\n- [Gone](README_nowhere.md)\n\n\n"
        "## Example\n\n" + code + "\n")
new, rw, dropped = mod._sanitize_chapter_links(
    chap, "sys/kern/README_x.md", {"sys/kern/README_x.md"})
check("chapter-link sanitizer dropped the broken item", dropped == 1,
      f"{dropped}")
check("and left the code block intact", code in new, repr(new))

print("\n4) one fence regex per user")
check("the man-ref fence regex has its own name",
      hasattr(mod, "_CODE_FENCE_SPAN_RE")
      and mod._CODE_FENCE_SPAN_RE.pattern == r"```.*?```")

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("all fence/man-page checks passed")
