#!/usr/bin/env python3
"""Tests for the two corpus writers (build_book_corpus, extract_freebsd_docs).

Both rewrite `.index/books_corpus.txt` by stripping some `### SOURCE: X ###`
segments and re-appending fresh ones. CODE_MAP "Corpus/index invariants"
records how easy that is to get silently wrong; these pin the fixes from
the 2026-12 audit:

  1. build_book_corpus's drop path re-emits the header of every RETAINED
     book. It used to re-append bare labels, so one changed book turned
     every other book into unindexed text.
  2. build -> extract -> build -> extract on unchanged inputs leaves the
     corpus byte-identical (mtime-based index staleness depends on it).
  3. A book whose extraction yields no text gets no hash recorded, so the
     next run retries it instead of skipping it forever.
  4. A book whose hash is recorded but whose label is missing from the
     corpus is re-extracted.
  5. The book hash covers the whole file, not its first 8 KB.
  6. Files in SRC_ROOT that DaemonDocs itself generated are not ingested
     as FreeBSD documentation (sys/README.md is a chapter output path).
  7. extract_freebsd_docs writes through _atomic_write.

Run: `python3 test_corpus_writers.py`. Exits non-zero on any failure.
"""
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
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
    if detail:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


def labels(path):
    text = Path(path).read_text(encoding="utf-8")
    return re.findall(r"### SOURCE: (.+?) ###", text)


# Fake extractor: a "PDF" here is a text file whose pages are separated by
# form feeds; the literal content "ENCRYPTED" yields no pages, like an
# encrypted PDF does under PyPDF2.
calls = []


def fake_pdf(path):
    calls.append(os.path.basename(path))
    text = Path(path).read_text()
    if text.startswith("ENCRYPTED"):
        return []
    return [p for p in text.split("\f") if p.strip()]


mod._extract_pdf = fake_pdf

tmp = tempfile.mkdtemp(prefix="daemondocs-corpus-")
books = os.path.join(tmp, "books")
src = os.path.join(tmp, "src")
os.makedirs(books)
os.makedirs(os.path.join(src, "sys"))
mod.INDEX_DIR = Path(tmp) / "index"
mod.FREEBSD_DOC = os.path.join(tmp, "no-such-doc-dir")


def write_book(name, text):
    Path(books, name).write_text(text)


def run_both():
    calls.clear()
    corpus = mod.build_book_corpus(books)
    mod.extract_freebsd_docs(src, corpus)
    return corpus


write_book("alpha.pdf", "alpha page one\falpha page two\n")
write_book("beta.pdf", "beta page one\fbeta page two\n")
Path(src, "sys", "README.md").write_text(
    "FreeBSD Kernel Source roadmap, upstream text. " * 5)

print("1) drop path keeps the headers of retained books")
corpus = run_both()
before = labels(corpus)
check("first run: both books labeled",
      before.count("alpha.pdf") == 2 and before.count("beta.pdf") == 2,
      f"labels={before}")
write_book("beta.pdf", "beta page one, revised\fbeta page two\n")
corpus = mod.build_book_corpus(books)
after = labels(corpus)
check("re-extracting beta keeps alpha's two headers",
      after.count("alpha.pdf") == 2, f"labels={after}")
check("beta re-appended once per page, old copy dropped",
      after.count("beta.pdf") == 2, f"labels={after}")
check("beta's revised text present, old text gone",
      "revised" in Path(corpus).read_text()
      and Path(corpus).read_text().count("beta page one") == 1)
check("FreeBSD entries survive the book drop",
      "FreeBSD sys/README.md" in after, f"labels={after}")
mod.extract_freebsd_docs(src, corpus)

print()
print("2) unchanged inputs leave the corpus byte-identical")
snap = Path(corpus).read_bytes()
mtime = os.path.getmtime(corpus)
corpus = run_both()
check("no extraction on an unchanged run", calls == [], f"calls={calls}")
check("bytes identical after build+extract",
      Path(corpus).read_bytes() == snap)
check("file not rewritten (mtime unchanged)",
      os.path.getmtime(corpus) == mtime)

print()
print("3) a failed extraction is not recorded as done")
write_book("gamma.pdf", "ENCRYPTED")
corpus = run_both()
hashes = json.loads((mod.INDEX_DIR / "book_hashes.json").read_text())
check("gamma extracted once", calls.count("gamma.pdf") == 1, f"calls={calls}")
check("no hash recorded for the 0-page book",
      not any(k.endswith("gamma.pdf") for k in hashes), f"keys={list(hashes)}")
corpus = run_both()
check("next run retries it", calls == ["gamma.pdf"], f"calls={calls}")
check("alpha/beta still labeled after gamma's retry",
      labels(corpus).count("alpha.pdf") == 2)

print()
print("4) a hashed book missing from the corpus is re-extracted")
text = Path(corpus).read_text()
pre, pairs = mod._split_corpus(text)
Path(corpus).write_text(pre + "".join(
    mod._corpus_segment(l, b) for l, b in pairs if l != "alpha.pdf"))
corpus = run_both()
check("alpha re-extracted", "alpha.pdf" in calls, f"calls={calls}")
check("alpha back in the corpus", labels(corpus).count("alpha.pdf") == 2,
      f"labels={labels(corpus)}")

print()
print("5) the hash covers the whole file")
big = "x" * 9000 + "\fdelta tail page original\n"
write_book("delta.pdf", big)
run_both()
write_book("delta.pdf", big.replace("original", "changed!"))  # same length
corpus = run_both()
check("a change past byte 8192 triggers re-extraction",
      "delta.pdf" in calls, f"calls={calls}")
check("new tail text in the corpus", "changed!" in Path(corpus).read_text())

print()
print("6) DaemonDocs-generated files in SRC_ROOT are skipped")
chapter = ("# Kernel internals\n\nSome generated prose about the kernel. " * 5
           + mod._AUTO_GEN_BANNER + "\n")
Path(src, "sys", "README.md").write_text(chapter)
corpus = run_both()
check("sys/README.md with the nav banner is not ingested",
      "FreeBSD sys/README.md" not in labels(corpus), f"labels={labels(corpus)}")
footer_only = ("# Kernel internals\n\nSome generated prose. " * 5
               + "\n> " + mod._GENERATED_FOOTER_MARK
               + "https://github.com/ocochard/DaemonDocs) on ...\n")
Path(src, "sys", "README.md").write_text(footer_only)
corpus = run_both()
check("sys/README.md with only the provenance footer is not ingested",
      "FreeBSD sys/README.md" not in labels(corpus), f"labels={labels(corpus)}")
mod.RESOLVED_PROVENANCE = {"model_name": "m", "build_info": ""}
check("the footer the writer emits carries the mark",
      mod._GENERATED_FOOTER_MARK in mod._provenance_footer())
os.makedirs(os.path.join(src, "share", "man", "man9"))
Path(src, "share", "man", "man9", "gen.9").write_text(
    ".Dd x\n.Sh NAME\n" + "generated text line\n" * 30
    + mod._AUTO_GEN_BANNER + "\n")
Path(src, "share", "man", "man9", "real.9").write_text(
    ".Dd x\n.Sh NAME\n" + "real man page text\n" * 30)
corpus = run_both()
got = labels(corpus)
check("generated man9 page skipped, real one kept",
      "FreeBSD man9: gen.9" not in got and "FreeBSD man9: real.9" in got,
      f"labels={got}")

print()
print("7) extract_freebsd_docs writes atomically")
writes = []
real_atomic = mod._atomic_write


def spy(path, content, *a, **kw):
    writes.append(path)
    return real_atomic(path, content, *a, **kw)


mod._atomic_write = spy
Path(src, "sys", "README.md").write_text(
    "FreeBSD Kernel Source roadmap, upstream text again. " * 5)
mod.extract_freebsd_docs(src, corpus)
mod._atomic_write = real_atomic
check("corpus write went through _atomic_write",
      str(corpus) in writes, f"writes={writes}")

shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILURE(S): {', '.join(failures)}")
    sys.exit(1)
print("all corpus-writer tests passed")
