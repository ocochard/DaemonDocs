#!/usr/bin/env python3
"""Improve mode: start from the chapter on disk instead of drafting.

Of the first 25 full-regen chapters (2026-12-07) only 5 were approved, and
most of the rest stopped one criterion short. Re-running them from scratch
repeats the most expensive stage (the draft, up to 80 steps) to fix a
polishing problem. Improve mode loads the shipped chapter as the draft.

What is pinned here:
  1. _load_existing_draft removes the nav block, the UNVERIFIED banner and
     the provenance footer, and keeps the chapter body;
  2. _improve_plan: missing file or not ours -> generate; ours without a
     banner -> skip; ours with a banner -> improve, with the loaded draft;
  3. run_chapter(initial_draft=...) never runs the draft stage, reviews
     the loaded draft first, and writes the result;
  4. without initial_draft the draft stage still runs (no behaviour change);
  5. main() wires --improve and DAEMONDOCS_IMPROVE to _improve_plan.

Run: `python3 test_improve_mode.py`. Exits non-zero on failure.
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


BODY = ("## Quick Summary\n\nThe subsystem does real work.\n\n"
        + "Body paragraph about the code.\n" * 80)
NAV = (mod._AUTO_GEN_BANNER + "\n\n---\n**Navigation:**\n"
       "  **Related:** [Other](../x.md)\n---\n\n")
BANNER = ("> ⚠ **UNVERIFIED DRAFT** — reviewer did not explicitly approve "
          "this draft. Treat claims as suspect until manually reviewed.\n\n")
FOOTER = ("\n\n---\n\n> " + mod._GENERATED_FOOTER_MARK
          + "https://github.com/ocochard/DaemonDocs) on 2026-12-07 using "
          "model `m`. AI-generated content.\n")
SHIPPED = "# Test Chapter\n" + NAV + "\n" + BANNER + BODY + FOOTER

print("1) loader")
d = mod._load_existing_draft(SHIPPED)
check("starts with the H1", d.startswith("# Test Chapter"), d[:80])
check("nav block removed", "**Navigation:**" not in d)
check("banner removed", "UNVERIFIED DRAFT" not in d)
check("footer removed", mod._GENERATED_FOOTER_MARK not in d)
check("body kept", BODY.strip() in d)

NOTE = ("> **Review note (2026-12-09).** The reviewer never approved this "
        "chapter.\n> Corrected by hand against the source.\n\n")
QUOTE = "> A quoted comment from the source stays.\n\n"
noted = "# Test Chapter\n" + NAV + "\n" + NOTE + QUOTE + BODY + FOOTER
dn = mod._load_existing_draft(noted)
check("hand-written review note removed (ch24, 2026-12-09)",
      "Review note" not in dn and "Corrected by hand" not in dn, dn[:200])
check("an ordinary blockquote is kept", QUOTE.strip() in dn, dn[:200])
check("body kept after the note", BODY.strip() in dn)

print("1b) linker links are undone")
LINKED = ("# T\n\n## Quick Summary\n\nA [slab](#glossary) holds items; see "
          "[vnode](../../sys/fs/README.md#glossary). Call "
          "[`malloc(9)`](../../share/man/man9/malloc.9) or "
          "[free(9)](../../share/man/man9/free.9).\n\n## See Also\n\n"
          "- [`sys/vm/uma_core.c`](../vm/uma_core.c)\n"
          "- [Real site](https://www.freebsd.org/)\n"
          "- [`other label`](../vm/uma_core.c)\n")
u = mod._load_existing_draft(LINKED)
check("glossary links become plain terms",
      "A slab holds" in u and "see vnode." in u, u)
check("man-page links keep their backticks or plain form",
      "Call `malloc(9)` or free(9)." in u, u)
check("source links become backticked paths", "- `sys/vm/uma_core.c`" in u, u)
check("ordinary links are left alone",
      "[Real site](https://www.freebsd.org/)" in u
      and "[`other label`](../vm/uma_core.c)" in u, u)

print("2) plan")
TMP = tempfile.mkdtemp(prefix="daemondocs-improve-")
saved_root = mod.SRC_ROOT
mod.SRC_ROOT = TMP
try:
    def plan_for(content):
        path = os.path.join(TMP, "c.md")
        if content is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "w") as f:
                f.write(content)
        return mod._improve_plan({"title": "T", "output_file": "c.md"})

    check("missing file -> generate", plan_for(None)[0] == "generate")
    check("not ours -> generate",
          plan_for("# Upstream\n\n" + BODY)[0] == "generate")
    check("ours, clean -> skip",
          plan_for(SHIPPED.replace(BANNER, ""))[0] == "skip")
    action, draft = plan_for(SHIPPED)
    check("ours, banner -> improve with the loaded draft",
          action == "improve" and draft == mod._load_existing_draft(SHIPPED))

    print("3-4) run_chapter")
    mod.build_chapter_prompt = lambda ch: "PROMPT"
    mod.build_review_prompt = lambda ch, d: "REVIEW\n" + d
    mod._provenance_footer = lambda: "\n"
    mod.fact_check_draft = lambda d, root, extra_search_dirs=None, **kw: {
        "total_issues": 0, "jargon_unglossed": [], "acronyms_unexpanded": []}
    passing = json.dumps({"grade": "PASS", "criteria": {
        k: "PASS" for k in mod._REVIEW_CRITERIA}, "issues": []})
    labels = []
    seen_review = []

    def fake_run(agent, label, prompt, stats=None, variables=None,
                 max_steps=None):
        labels.append(label)
        if label.startswith("review"):
            seen_review.append(prompt)
            return passing
        if label.startswith("gloss"):
            return variables["draft"]
        return "# Test Chapter\n\nFRESH DRAFT\n\n" + BODY

    real_run = mod._run_agent
    mod._run_agent = fake_run
    try:
        out = "out.md"
        with contextlib.redirect_stdout(io.StringIO()):
            ok = mod.run_chapter({"title": "Test Chapter",
                                  "output_file": out}, None, None, 2,
                                 initial_draft=d)
        written = open(os.path.join(TMP, out)).read()
        check("improve: draft stage never runs",
              not any(x.startswith("draft") for x in labels), str(labels))
        check("improve: the loaded draft is reviewed first",
              seen_review and BODY.strip() in seen_review[0])
        check("improve: result is written", ok and BODY.strip() in written)
        labels.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            mod.run_chapter({"title": "Test Chapter", "output_file": out},
                            None, None, 2)
        check("default: draft stage still runs", labels[:1] == ["draft"],
              str(labels))
    finally:
        mod._run_agent = real_run
finally:
    mod.SRC_ROOT = saved_root
    shutil.rmtree(TMP, ignore_errors=True)

print("5) main wiring")
src = open(os.path.join(REPO, "generate-doc.py")).read()
main = src[src.index("\ndef main():"):]
check("--improve flag exists", '"--improve"' in src)
check("env form exists", 'os.environ.get("DAEMONDOCS_IMPROVE") == "1"' in src)
check("main consults _improve_plan", "_improve_plan(ch)" in main)
check("main passes initial_draft",
      "initial_draft=initial_drafts.get(" in main)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
