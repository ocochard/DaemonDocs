#!/usr/bin/env python3
"""Transient verifier failures must stay transient, and visible.

1. Output-cap detection counted the wrong unit. Both grep readers
   (`_cached_grep_corpus`, `_batched_grep_present`) end their pipeline
   with `head -c <cap>`, which counts BYTES, then compared the cap
   against `len()` of the text-decoded output, which counts CHARACTERS
   (and folds `\\r\\n` to one). Output cut exactly at the cap but holding
   any multibyte UTF-8 or CRLF read as "under the cap", so a truncated
   corpus was cached and every symbol past the cut reported missing for
   the rest of the run -- the ch34 failure mode the cap check exists to
   prevent. Both now capture bytes, compare, then decode.

2. The sysctl graph verifier cached a FAILED lookup (None) as True for
   the whole run, silently. One transient backend error therefore
   passed that OID unchecked in every later round, with nothing in the
   log. The grep verifiers never cache a timeout or cap hit; the graph
   verifier now follows the same rule and logs the first failure.

Run: `python3 test_verifier_transients.py`. Exits non-zero on failure.
Needs no source tree and no graph backend.
"""
import contextlib
import importlib.util
import io
import os
import shlex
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
    if detail:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


def emit_cmd(payload: bytes, cap: int) -> str:
    """Shell command writing `payload`, cut by `head -c cap` like the real ones."""
    script = f"import sys; sys.stdout.buffer.write({payload!r})"
    return (f"{shlex.quote(sys.executable)} -c {shlex.quote(script)} | "
            f"head -c {cap}")


# ---------------------------------------------------------------- 1
print("1) _cached_grep_corpus: the cap is compared in bytes")
CASES = [
    ("multibyte UTF-8", "OPTION_É ÉÉÉ\n".encode() * 50),
    ("CRLF line ends", b"OPTION_A\r\n" * 50),
    ("Latin-1 byte", b"OPTION_\xe9\n" * 50),
]
for label, payload in CASES:
    cap = len(payload) - 3      # guaranteed cut
    mod._GREP_CORPUS_CACHE.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        out = mod._cached_grep_corpus(f"t::{label}", emit_cmd(payload, cap),
                                      output_cap=cap)
    check(f"{label}: truncated output returns None", out is None,
          f"got {type(out).__name__} of len {len(out) if out else 0}")
    check(f"{label}: truncated output not cached",
          f"t::{label}" not in mod._GREP_CORPUS_CACHE)

payload = "OPTION_É\r\n".encode() * 10
mod._GREP_CORPUS_CACHE.clear()
out = mod._cached_grep_corpus("t::fits", emit_cmd(payload, 4096),
                              output_cap=4096)
check("output under the cap is decoded and cached",
      out == "OPTION_É\n" * 10 and "t::fits" in mod._GREP_CORPUS_CACHE,
      f"got {out!r}")

# ---------------------------------------------------------------- 2
print()
print("2) _batched_grep_present: the cap is compared in bytes")
with tempfile.TemporaryDirectory() as root:
    line = "int my_symbol(void); /* ÉÉÉÉÉÉÉÉÉÉÉÉÉÉÉÉ */\n"
    with open(os.path.join(root, "x.c"), "w", encoding="utf-8") as f:
        f.write(line * 40)
    total = len(line.encode()) * 40
    pat = r"(?:^[A-Za-z_]\w*\s+({alt})\s*\()"
    shape = "my_symbol"
    saved = mod._GREP_OUTPUT_CAP_BYTES
    try:
        mod._GREP_OUTPUT_CAP_BYTES = total - 3
        with contextlib.redirect_stdout(io.StringIO()):
            res = mod._batched_grep_present(["my_symbol"], pat, root, shape)
        check("multibyte output cut at the cap returns None", res is None,
              f"got {res!r} (cap {total - 3} B; output {total} B, "
              f"{len(line) * 40} chars)")
        mod._GREP_OUTPUT_CAP_BYTES = total + 4096
        res = mod._batched_grep_present(["my_symbol"], pat, root, shape)
        check("same output under the cap still verifies",
              res == {"my_symbol"}, f"got {res!r}")
    finally:
        mod._GREP_OUTPUT_CAP_BYTES = saved

# ---------------------------------------------------------------- 3
print()
print("3) sysctl graph: a failed lookup is not cached, and is logged once")
answers = {}
calls = []


def fake_lookup(oid):
    calls.append(oid)
    return answers.get(oid)


saved_avail = mod._sysctl_graph_available
saved_lookup = mod._sysctl_exists_in_graph
try:
    mod._sysctl_graph_available = lambda: True
    mod._sysctl_exists_in_graph = fake_lookup
    mod._SYSCTL_GRAPH_CACHE.clear()
    mod._SYSCTL_GRAPH_LOOKUP_WARNED = False

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r1 = mod._verify_sysctls_via_graph(["kern.fake_a", "kern.fake_b"])
    log = buf.getvalue()
    check("failed lookups are not flagged (fail open)", r1 == [], f"got {r1}")
    check("failed lookups are not cached",
          not mod._SYSCTL_GRAPH_CACHE, f"cache={mod._SYSCTL_GRAPH_CACHE}")
    check("the failure is logged exactly once",
          log.count("sysctl graph lookup failed") == 1, f"log={log!r}")

    # Backend recovers: the same OIDs now get real verdicts.
    answers.update({"kern.fake_a": False, "kern.fake_b": True})
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r2 = mod._verify_sysctls_via_graph(["kern.fake_a", "kern.fake_b"])
    check("after recovery the absent OID is reported", r2 == ["kern.fake_a"],
          f"got {r2}")
    check("real verdicts are cached",
          mod._SYSCTL_GRAPH_CACHE == {"kern.fake_a": False,
                                      "kern.fake_b": True},
          f"cache={mod._SYSCTL_GRAPH_CACHE}")
    n = len(calls)
    mod._verify_sysctls_via_graph(["kern.fake_a"])
    check("cached verdict is not re-queried", len(calls) == n)
finally:
    mod._sysctl_graph_available = saved_avail
    mod._sysctl_exists_in_graph = saved_lookup
    mod._SYSCTL_GRAPH_CACHE.clear()

print()
if failures:
    print(f"FAILED: {len(failures)} check(s)")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("All checks passed.")
