#!/usr/bin/env python3
"""run_chapter control-flow tests with stub writer/reviewer agents.

Every prompt builder, the fact-checker and the provenance footer are
replaced with stubs, so these exercise only run_chapter's own decisions:
which draft ships, when the UNVERIFIED banner goes up, and how the file
lands on disk. No LLM, no source tree.

Defects pinned (each verified to fail on the pre-fix code):

  1. The last revision was never reviewed. After max_revisions the final
     rewrite shipped ungraded and beat the best reviewed draft; the
     rollback compared `last_fails` of the draft BEFORE it.
  2. A revision whose review then crashed shipped ungraded too.
  3. `fact_check_draft` had no try/except: an exception escaped
     run_chapter and lost a chapter the reviewer had approved.
  4. Fact-fix output was never re-checked, and a fragment that cleared
     `_looks_like_stub` replaced the whole chapter.
  5. `"\\n\\n# Title"` failed the bare startswith() and got a second H1
     (and the banner landed above the title).
  6. The previous output was renamed to `.bak` before the write, so the
     path held no file for a window; `_atomic_write`'s os.replace makes
     that rename pointless.

Run: `python3 test_run_chapter_flow.py`. Exits non-zero on failure.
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
    if not ok:
        if detail:
            print(f"         {detail}")
        failures.append(label)


TITLE = "Stub Chapter"


def draft(tag, lines=80, lead=""):
    return (f"{lead}# {TITLE}\n\n## Overview\n\nMARK:{tag}\n\n"
            + "".join(f"Prose line {i} about the subsystem.\n"
                      for i in range(lines)))


def verdict(n_fail):
    crit = {}
    for i, k in enumerate(mod._REVIEW_CRITERIA):
        crit[k] = "FAIL: stub" if i < n_fail else "PASS: stub"
    return json.dumps({"grade": "PASS" if not n_fail else "NEEDS_REVISION",
                       "criteria": crit, "issues": [], "praise": []})


def facts(n):
    return {"total_issues": n,
            "file_paths_not_found": [f"bad/path{i}.c" for i in range(n)],
            "file_paths_corrected": [], "structs_not_found": [],
            "funcs_not_found": []}


class StubAgent:
    def __init__(self, fn):
        self.fn = fn
        self.prompts = []
        self.max_steps = 5

    def run(self, prompt):
        self.prompts.append(prompt)
        return self.fn(prompt, len(self.prompts))


def tag_of(prompt):
    i = prompt.find("MARK:")
    return prompt[i + 5:prompt.find("\n", i)] if i >= 0 else None


TMP = tempfile.mkdtemp(prefix="daemondocs-flow-")
mod.SRC_ROOT = TMP
mod.build_chapter_prompt = lambda ch: "PROMPT"
mod.build_review_prompt = lambda ch, d: "REVIEW\n" + d
mod.build_revision_prompt = lambda ch, d, r: "REVISE\n" + d
mod._build_fact_check_prompt = lambda ch, d, f: "FIX\n" + d
mod._provenance_footer = lambda: "\n"
OUT = "README_stub.md"
OUT_PATH = os.path.join(TMP, OUT)


def go(writer, reviewer, max_revisions, fact_seq=None, fact_exc=None):
    """Run one chapter. fact_seq: successive fact_check_draft results."""
    seq = list(fact_seq or [facts(0)])
    calls = []

    def fake_fact_check(d, root, extra_search_dirs=None, **_kw):
        calls.append(tag_of(d))
        if fact_exc is not None:
            raise fact_exc
        return seq.pop(0) if len(seq) > 1 else seq[0]

    mod.fact_check_draft = fake_fact_check
    if os.path.exists(OUT_PATH):
        os.remove(OUT_PATH)
    buf = io.StringIO()
    exc = None
    with contextlib.redirect_stdout(buf):
        try:
            rv = mod.run_chapter({"title": TITLE, "output_file": OUT},
                                 writer, reviewer, max_revisions)
        except Exception as e:  # noqa: BLE001
            rv, exc = None, e
    text = open(OUT_PATH, encoding="utf-8").read() \
        if os.path.exists(OUT_PATH) else ""
    return rv, text, buf.getvalue(), calls, exc


def shipped(text):
    i = text.find("MARK:")
    return text[i + 5:text.find("\n", i)] if i >= 0 else None


try:
    print("1) the final revision is reviewed before it can ship")
    # draft0 -> 2 fails; revision 1 regresses to 4 fails.
    scores = {"d0": 2, "d1": 4}
    w = StubAgent(lambda p, n: draft("d0") if p == "PROMPT" else draft("d1"))
    r = StubAgent(lambda p, n: verdict(scores[tag_of(p)]))
    rv, text, log, _, exc = go(w, r, max_revisions=1)
    check("no exception", exc is None, repr(exc))
    check("the revised draft was reviewed",
          [tag_of(p) for p in r.prompts] == ["d0", "d1"],
          f"reviewed: {[tag_of(p) for p in r.prompts]}")
    check("the regressed revision does not ship", shipped(text) == "d0",
          f"shipped {shipped(text)!r}")
    check("rollback is logged", "[rollback]" in log)
    check("exactly max_revisions rewrites",
          sum(p.startswith("REVISE") for p in w.prompts) == 1)

    # An improving final revision that the grading round approves.
    scores = {"d0": 2, "d1": 0}
    w = StubAgent(lambda p, n: draft("d0") if p == "PROMPT" else draft("d1"))
    r = StubAgent(lambda p, n: verdict(scores[tag_of(p)]))
    rv, text, log, _, exc = go(w, r, max_revisions=1)
    check("a passing final revision is approved and ships",
          shipped(text) == "d1" and "UNVERIFIED" not in text,
          f"shipped {shipped(text)!r}, banner={'UNVERIFIED' in text}")
    check("'after N revision(s)' counts rewrites, not reviews",
          "after 1 revision(s)" in log, log[-300:])

    print("\n2) a revision whose review crashed does not ship")

    def crash_on_d1(p, n):
        if tag_of(p) == "d1":
            raise RuntimeError("endpoint went away")
        return verdict(2)

    w = StubAgent(lambda p, n: draft("d0") if p == "PROMPT" else draft("d1"))
    rv, text, log, _, exc = go(w, StubAgent(crash_on_d1), max_revisions=2)
    check("best reviewed draft ships instead", shipped(text) == "d0",
          f"shipped {shipped(text)!r}")
    check("banner says why", "never reviewed" in text, text[:400])

    print("\n3) a fact-check crash cannot lose the chapter")
    w = StubAgent(lambda p, n: draft("d0"))
    r = StubAgent(lambda p, n: verdict(0))
    rv, text, log, _, exc = go(w, r, max_revisions=1,
                               fact_exc=ValueError("grep exploded"))
    check("run_chapter does not raise", exc is None, repr(exc))
    check("returns True and writes the file", rv is True and bool(text))
    check("approved draft ships under the UNVERIFIED banner",
          shipped(text) == "d0" and "UNVERIFIED" in text
          and "fact-check crashed" in text, text[:400])

    print("\n4) fact-fix output is re-checked")

    def writer_fix(tag, lines=80):
        return StubAgent(lambda p, n: draft("d0") if p == "PROMPT"
                         else draft(tag, lines=lines))

    rv, text, log, calls, exc = go(writer_fix("fixed"), StubAgent(
        lambda p, n: verdict(0)), 1, fact_seq=[facts(2), facts(1)])
    check("fixed draft is fact-checked again", calls == ["d0", "fixed"],
          f"calls={calls}")
    check("remaining issues raise the banner",
          shipped(text) == "fixed" and "still reports 1 issue" in text,
          text[:400])

    rv, text, log, calls, exc = go(writer_fix("fixed"), StubAgent(
        lambda p, n: verdict(0)), 1, fact_seq=[facts(2), facts(0)])
    check("a clean re-check ships without a banner",
          shipped(text) == "fixed" and "UNVERIFIED" not in text, text[:400])

    # A fragment: long enough to clear _looks_like_stub, ~25% of the chapter.
    frag = draft("frag", lines=20)
    check("premise: the fragment is not a stub",
          not mod._looks_like_stub(frag))
    rv, text, log, calls, exc = go(writer_fix("frag", lines=20), StubAgent(
        lambda p, n: verdict(0)), 1, fact_seq=[facts(2), facts(0)])
    check("a fragment does not replace the chapter", shipped(text) == "d0",
          f"shipped {shipped(text)!r}")
    check("and the banner names it", "fragment" in text, text[:400])

    print("\n5) leading blank lines do not produce a second H1")
    w = StubAgent(lambda p, n: draft("d0", lead="\n\n"))
    rv, text, log, _, exc = go(w, StubAgent(lambda p, n: verdict(0)), 1)
    check("exactly one H1", text.count(f"# {TITLE}\n") == 1,
          f"count={text.count(f'# {TITLE}')}")
    check("file starts with the H1", text.startswith(f"# {TITLE}\n"))
    w = StubAgent(lambda p, n: draft("d0", lead="\n\n"))
    rv, text, log, _, exc = go(w, StubAgent(lambda p, n: verdict(3)), 1)
    check("banner goes under the H1, not above it",
          text.startswith(f"# {TITLE}\n") and "UNVERIFIED" in text
          and text.index("UNVERIFIED") > text.index(f"# {TITLE}"),
          text[:200])

    print("\n6) the previous output is never moved aside")
    seen = {}
    real_write = mod._atomic_write

    def spy_write(path, content, encoding="utf-8"):
        seen["existed"] = os.path.exists(path)
        seen["old"] = open(path).read() if os.path.exists(path) else None
        real_write(path, content, encoding)

    mod._atomic_write = spy_write
    try:
        w = StubAgent(lambda p, n: draft("d0"))
        r = StubAgent(lambda p, n: verdict(0))
        mod.fact_check_draft = lambda d, root, extra_search_dirs=None, **_kw: facts(0)
        with open(OUT_PATH, "w") as f:
            f.write("PREVIOUS CHAPTER\n")
        with contextlib.redirect_stdout(io.StringIO()):
            rv = mod.run_chapter({"title": TITLE, "output_file": OUT},
                                 w, r, 1)
    finally:
        mod._atomic_write = real_write
    check("previous file still in place when the write starts",
          seen.get("existed") is True and seen.get("old") == "PREVIOUS CHAPTER\n",
          f"seen={seen}")
    check("no .bak sibling left behind",
          not [n for n in os.listdir(TMP) if n.endswith(".bak")],
          f"{os.listdir(TMP)}")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("all run_chapter flow checks passed")
