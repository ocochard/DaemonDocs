#!/usr/bin/env python3
"""Pre-review gloss pass: fix detector-found jargon before the reviewer.

Full regen 2026-12-07: accessibility was the last failing criterion in 11
of the first 15 unapproved chapters. The reviewer is told to FAIL on the
deterministic "Undefined Terms Detected" list; the writer fixed a few terms
per round and chapters ran out of rounds at 7/8.

What is pinned here (real smolagents CodeAgent, scripted model):
  1. no detected terms: the draft is returned unchanged and the writer is
     never called;
  2. a writer that glosses the term in place is accepted, and the detector
     count drops;
  3. a stub, a shrunken chapter, or no progress keeps the original draft;
  4. the stage runs with the short step cap and the draft preloaded;
  5. run_chapter calls the pass before every build_review_prompt;
  6. the prompt lists the terms and carries the edit-in-place rules.

Run: `python3 test_gloss_pass.py`. Exits non-zero on failure.
"""
import contextlib
import importlib.util
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location(
    "gendoc", os.path.join(REPO, "generate-doc.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

from smolagents import CodeAgent  # noqa: E402
from smolagents.models import ChatMessage, MessageRole, Model  # noqa: E402
from smolagents.monitoring import LogLevel, TokenUsage  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail and not ok:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


def code(src):
    return f"Thought: step.\n<code>\n{src}\n</code>"


class ScriptedModel(Model):
    def __init__(self, replies):
        super().__init__(model_id="stub")
        self.replies = list(replies)
        self.calls = 0

    def generate(self, messages, stop_sequences=None, response_format=None,
                 tools_to_call_from=None, **kwargs):
        r = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return ChatMessage(role=MessageRole.ASSISTANT, content=r,
                           token_usage=TokenUsage(input_tokens=5,
                                                  output_tokens=5))


def writer(replies, max_steps=80):
    return CodeAgent(tools=[], model=ScriptedModel(replies),
                     max_steps=max_steps, verbosity_level=LogLevel.OFF)


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


CH = {"title": "Test Chapter"}
PAD = "Plain explanatory text about the subsystem. " * 60
CLEAN = "# Test Chapter\n\n## Quick Summary\n\n" + PAD + "\n"
DIRTY = ("# Test Chapter\n\n## Quick Summary\n\nThe kernel maps KVM early, "
         "and later KVM grows as the kernel loads modules.\n\n" + PAD + "\n")

ung, unx = mod._undefined_terms(DIRTY)
if not (ung or unx):
    print("SKIP: the detector does not flag the fixture term on this tree")
    sys.exit(0)
before = len(ung) + len(unx)

print("1) nothing detected: no writer call")
w = writer([code('final_answer("SHOULD NOT RUN")')])
out = quiet(mod._gloss_pass, w, CH, CLEAN, "1")
check("draft unchanged", out == CLEAN)
check("writer not called", w.model.calls == 0, str(w.model.calls))

print("2) an in-place gloss is accepted")
fix = code('old = "maps KVM early"\nassert old in draft\n'
           'draft = draft.replace(old, "maps KVM (the kernel\'s virtual '
           'address space) early")\nfinal_answer(draft)')
w = writer([fix])
out = quiet(mod._gloss_pass, w, CH, DIRTY, "1")
after = sum(len(x) for x in mod._undefined_terms(out))
check("glossed draft is returned", "(the kernel's virtual address space)"
      in out, out[:200])
check("detector count drops", after < before, f"{before} -> {after}")

print("3) bad outputs keep the original")
for name, reply in (
        ("stub", code('final_answer("done")')),
        ("shrunk", code('final_answer(draft[:len(draft)//2])')),
        ("no progress", code('final_answer(draft)'))):
    w = writer([reply])
    out = quiet(mod._gloss_pass, w, CH, DIRTY, "1")
    check(f"{name}: original kept", out == DIRTY)

print("4) short step cap, draft preloaded")
seen = {}
real_run = mod._run_agent


def spy(agent, label, prompt, stats=None, variables=None, max_steps=None):
    seen.update(label=label, variables=variables, max_steps=max_steps,
                prompt=prompt)
    return variables["draft"]


mod._run_agent = spy
try:
    quiet(mod._gloss_pass, None, CH, DIRTY, "2")
finally:
    mod._run_agent = real_run
check("runs with _GLOSS_PASS_MAX_STEPS",
      seen.get("max_steps") == mod._GLOSS_PASS_MAX_STEPS, str(seen.get("max_steps")))
check("draft is preloaded", (seen.get("variables") or {}).get("draft") == DIRTY)

print("5-6) wiring and prompt")
p = seen.get("prompt", "")
check("prompt lists the detected term", "`KVM`" in p or any(
    f"`{t}`" in p for t in ung + unx), p[:300])
check("prompt carries the edit-in-place rules",
      "## How to apply your edits" in p.splitlines()
      and "final_answer(draft)" in p)
src = open(os.path.join(REPO, "generate-doc.py")).read()
loop = src[src.index("while max_revisions > 0 and revision <= max_revisions"):]
check("gloss pass runs before each review",
      loop.index("_gloss_pass(") < loop.index("build_review_prompt(chapter, draft)"))

print("7) first-use snippets")
snip = mod._first_prose_snippet(DIRTY, "KVM")
check("snippet is verbatim and unique", snip is not None
      and DIRTY.count(snip) == 1 and "KVM" in snip, repr(snip))
HEAD_FIRST = ("# Test Chapter\n\n## KVM layout\n\nLater the kernel maps "
              "KVM once.\n\n" + PAD)
snip = mod._first_prose_snippet(HEAD_FIRST, "KVM")
check("a heading use is skipped", snip is not None
      and "## KVM" not in snip and "maps" in snip, repr(snip))
NAV = (mod._AUTO_GEN_BANNER + "\n\n---\n**Navigation:**\n  **Related:** "
       "[KVM things](x.md)\n---\n\n")
WITH_NAV = DIRTY.replace("# Test Chapter\n", "# Test Chapter\n" + NAV, 1)
snip = mod._first_prose_snippet(WITH_NAV, "KVM")
check("the nav block is ignored", snip is not None
      and "Navigation" not in snip and "KVM things" not in snip, repr(snip))
p2 = mod.build_gloss_prompt(CH, DIRTY, ["KVM"], [])
check("prompt carries the exact snippet",
      repr(mod._first_prose_snippet(DIRTY, "KVM")) in p2)
check("prompt says not to search the draft", "Do NOT write code to search" in p2)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
