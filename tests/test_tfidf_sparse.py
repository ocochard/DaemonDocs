#!/usr/bin/env python3
"""Tests for the TF-IDF index storage and chunking.

  1. The matrix is stored as CSR (indptr/indices/data, plain numpy). The
     dense float32 .npy it replaces was 746 MB on disk for a matrix that
     is >99% zeros. Search scores must equal a dense reference built the
     way the old code built it.
  2. The on-disk format carries a version. A v1 index (dense .npy, meta
     without "version") must make load() return False so the caller
     rebuilds, never crash; a save() removes the stale v1 .npy.
  3. Corrupt CSR arrays are rejected by load(), not searched.
  4. _merge_paragraphs splits a paragraph longer than CHUNK_SIZE; it used
     to pass it through whole (median chunk ~2.3 KB vs a 1200 target).
  5. _split_by_git_commits splits on the "  <hash>: subject" entries
     _extract_git_log actually writes; the old pattern never matched.

Run: `python3 test_tfidf_sparse.py`. Exits non-zero on any failure.
"""
import importlib.util
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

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


# A small corpus with distinct vocabularies per source so queries rank.
words = ["vnode", "mount", "buffer", "socket", "mbuf", "thread", "mutex",
         "pmap", "vm_page", "uma_zone", "callout", "interrupt", "devclass",
         "sysctl", "jail", "ucred", "kqueue", "taskqueue", "epoch", "bus"]
rng = np.random.default_rng(7)
parts = []
for s in range(12):
    paras = []
    for p in range(10):
        # Each source draws from its own 5-word window so most terms stay
        # under the 50%-of-chunks document-frequency cap.
        window = [words[(s + k) % len(words)] for k in range(5)]
        pick = rng.choice(window, size=40)
        paras.append(f"Paragraph {s}-{p} about " + " ".join(pick) + ".")
    parts.append(f"\n\n### SOURCE: book{s}.pdf ###\n\n" + "\n\n".join(paras))
tmp = tempfile.mkdtemp(prefix="daemondocs-tfidf-")
corpus = os.path.join(tmp, "corpus.txt")
Path(corpus).write_text("".join(parts))

idx = mod.TfidfIndex()
idx.build(corpus)

print("1) CSR search equals a dense reference")
n = len(idx.chunks)
check("no dense matrix attribute is kept",
      getattr(idx, "tf_idf_matrix", None) is None)
dense = np.zeros((n, len(idx.vocab)), dtype=np.float32)
for r in range(n):
    a, b = idx.indptr[r], idx.indptr[r + 1]
    dense[r, idx.indices[a:b]] = idx.data[a:b]
# Reference: the pre-CSR algorithm, verbatim in spirit.
doc_freq = {}
for _, chunk in idx.chunks:
    for t in set(idx._tokenize(chunk)):
        doc_freq[t] = doc_freq.get(t, 0) + 1
ref = np.zeros_like(dense)
for r, (_, chunk) in enumerate(idx.chunks):
    tf = {}
    for t in idx._tokenize(chunk):
        if t in idx.vocab:
            tf[t] = tf.get(t, 0) + 1
    for t, c in tf.items():
        ref[r, idx.vocab[t]] = c * (math.log(n / (1 + doc_freq[t])) + 1)
norms = np.linalg.norm(ref, axis=1, keepdims=True)
norms[norms == 0] = 1
ref = ref / norms
check("CSR densifies to the reference matrix",
      dense.shape == ref.shape and dense.size > 0
      and np.allclose(dense, ref, atol=1e-6), f"shape {dense.shape}")

for q in ("vnode mount", "socket mbuf thread", "pmap vm_page", "jail ucred"):
    got = idx.search(q, top_k=4)
    qv = np.zeros(len(idx.vocab), dtype=np.float32)
    for t in idx._tokenize(q):
        if t in idx.vocab:
            qv[idx.vocab[t]] += 1
    qv /= np.linalg.norm(qv)
    scores = ref @ qv
    want_scores = sorted(scores, reverse=True)[:4]
    got_scores = [float(scores[[c for _, c in idx.chunks].index(chunk)])
                  for _, chunk in got]
    check(f"query {q!r}: same top-4 scores as dense",
          np.allclose(got_scores, want_scores, atol=1e-5),
          f"got {got_scores} want {want_scores}")

print()
print("2) format versioning")
base = os.path.join(tmp, "tfidf_index")
idx.save(base)
check("saved as .npz", os.path.exists(base + "_matrix.npz"))
meta = json.loads(Path(base + "_meta.json").read_text())
check("meta records the format version",
      meta.get("version") == mod.TfidfIndex.FORMAT_VERSION, f"meta keys {list(meta)}")
again = mod.TfidfIndex()
check("round-trip load succeeds", again.load(base))
check("round-trip search identical",
      again.search("vnode mount") == idx.search("vnode mount"))

# A v1 index: meta without "version" (and the old dense .npy beside it).
del meta["version"]
Path(base + "_meta.json").write_text(json.dumps(meta))
np.save(base + "_matrix.npy", ref)
old = mod.TfidfIndex()
try:
    ok = old.load(base)
    check("v1 meta makes load() return False (rebuild)", ok is False)
except Exception as e:
    check("v1 meta makes load() return False (rebuild)", False, repr(e))
idx.save(base)
check("save() removes the stale v1 dense .npy",
      not os.path.exists(base + "_matrix.npy"))

# get_or_build_index looks at the .npz, so a dir holding only a v1 index
# rebuilds rather than loading or crashing.
mod.INDEX_DIR = Path(tmp) / "idxdir"
mod.INDEX_DIR.mkdir()
v1 = str(mod.INDEX_DIR / "tfidf_index")
np.save(v1 + "_matrix.npy", ref)
Path(v1 + "_meta.json").write_text(json.dumps(meta))
os.utime(corpus, (0, 0))  # corpus older than the index
built = mod.get_or_build_index(corpus)
check("get_or_build_index rebuilds over a v1 index",
      os.path.exists(v1 + "_matrix.npz") and len(built.chunks) == n)

print()
print("3) corrupt CSR is rejected")
idx.save(base)
with np.load(base + "_matrix.npz") as z:
    arrs = {k: z[k] for k in z.files}
bad = dict(arrs)
bad["indices"] = arrs["indices"].copy()
bad["indices"][0] = len(idx.vocab) + 5
with open(base + "_matrix.npz", "wb") as f:
    np.savez(f, **bad)
check("out-of-range column index -> load() False",
      mod.TfidfIndex().load(base) is False)
bad = dict(arrs)
bad["indptr"] = arrs["indptr"][:-1]
with open(base + "_matrix.npz", "wb") as f:
    np.savez(f, **bad)
check("short indptr -> load() False", mod.TfidfIndex().load(base) is False)

print()
print("4) oversized paragraphs are split")
long_para = " ".join(["word%d" % i for i in range(1500)])  # ~10 KB, no blank line
pieces = mod.TfidfIndex._merge_paragraphs([long_para], 1200)
check("a 10 KB paragraph becomes several chunks", len(pieces) > 5,
      f"{len(pieces)} pieces")
check("no piece exceeds CHUNK_SIZE + 100",
      max(len(p) for p in pieces) <= 1300, f"max {max(len(p) for p in pieces)}")
check("no text lost (whitespace aside)",
      "".join(pieces).replace(" ", "") == long_para.replace(" ", ""))
check("cuts fall on whitespace", all(not p.startswith(" ") and
                                     not p.endswith(" ") for p in pieces))
nospace = "x" * 3000
pieces = mod.TfidfIndex._merge_paragraphs([nospace], 1200)
check("no whitespace: hard cut at CHUNK_SIZE",
      [len(p) for p in pieces] == [1200, 1200, 600], f"{[len(p) for p in pieces]}")
small = ["short para one " * 3, "short para two " * 3]
check("short paragraphs still merge",
      len(mod.TfidfIndex._merge_paragraphs(small, 1200)) == 1)

print()
print("5) git logs split per commit")
log = "\n\n".join(
    f"  {h}: subject line number {i} for this commit\n  body text {i} " * 1
    for i, h in enumerate(["1a2b3c4d5e", "aaaaaaa1", "0123456789ab"]))
got = mod.TfidfIndex._split_by_git_commits(log)
check("three entries -> three parts", len(got) == 3, f"{len(got)}: {got}")

shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILURE(S): {', '.join(failures)}")
    sys.exit(1)
print("all tfidf-sparse tests passed")
