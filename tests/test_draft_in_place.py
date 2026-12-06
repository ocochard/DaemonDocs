#!/usr/bin/env python3
"""Revision and fact-fix edit a preloaded `draft` instead of retyping it.

Canary 5 (2026-12-06, Qwen4-35B-A3B): revision and fact-fix required the
writer to re-emit the whole chapter in one final_answer. Long chapters
(1000+ lines) did not fit in one step's 16384-token cap: ch41's revision
emitted a `chapter = "placeholder"` stub, ch11's revision 2 was a stub, and
ch36 hit the cap five times in three revisions.

What is pinned here:
  1. _run_agent(variables=...) preloads the interpreter, and a writer that
     edits `draft` in place returns the edited chapter (real CodeAgent);
  2. the variables do not leak into the next stage;
  3. both prompts carry the edit-in-place rules as a real heading, ask for
     final_answer(draft), and no longer demand the full chapter retyped;
  4. run_chapter passes `draft` to revision, fact-fix and fact-fix-retry;
  5. variables are not passed through run(additional_args=...), which
     would paste the chapter into the prompt a second time.

Run: `python3 test_draft_in_place.py`. Exits non-zero on failure.
"""
import contextlib
import importlib.util
import io
import os
import re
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
        self.n = 0
        self.prompts = []

    def generate(self, messages, stop_sequences=None, response_format=None,
                 tools_to_call_from=None, **kwargs):
        self.prompts.append(str([getattr(m, "content", m) for m in messages]))
        r = self.replies[min(self.n, len(self.replies) - 1)]
        self.n += 1
        return ChatMessage(role=MessageRole.ASSISTANT, content=r,
                           token_usage=TokenUsage(input_tokens=5,
                                                  output_tokens=5))


def run(agent, prompt, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return mod._run_agent(agent, "revision 1", prompt, **kw)


CHAPTER = ("# Buffer Cache\n\n## Quick Summary\n\n"
           "The allocator is `buf_reallocate()`.\n\n" + "filler line\n" * 400)

print("1-2) preloaded draft is edited in place and does not leak")
m = ScriptedModel([code(
    'old = "`buf_reallocate()`"\nassert old in draft\n'
    'draft = draft.replace(old, "`allocbuf()`")\nfinal_answer(draft)')])
a = CodeAgent(tools=[], model=m, max_steps=4, verbosity_level=LogLevel.OFF)
out = run(a, "revise", variables={"draft": CHAPTER})
check("edited chapter is returned whole",
      out == CHAPTER.replace("`buf_reallocate()`", "`allocbuf()`"),
      repr(out[:120]))
check("the chapter text was not pasted into the prompt",
      "filler line\\nfiller line" not in m.prompts[0])
m2 = ScriptedModel([code(
    'try:\n    draft\n    seen = "True"\nexcept Exception:\n    seen = "False"\n'
    'final_answer(seen)')])
a.model = m2
out2 = run(a, "next stage")
check("`draft` does not leak into the next stage", out2 == "False", out2)

print("3) prompts")
import yaml  # noqa: E402
chapter = yaml.safe_load(open(os.path.join(REPO, "chapters.yaml")))[
    "chapters"][10]
rev = mod.build_revision_prompt(chapter, CHAPTER, '{"criteria": {}}')
facts = {k: [] for k in ("file_paths_not_found", "structs_not_found",
                         "funcs_not_found")}
try:
    ff = mod._build_fact_check_prompt(
        chapter, CHAPTER, mod.fact_check_draft(CHAPTER, mod.SRC_ROOT))
except Exception as exc:  # no source tree: still check the revision one
    ff = None
    print(f"  (fact-fix prompt skipped: {exc})")
for name, text in (("revision", rev), ("fact-fix", ff)):
    if text is None:
        continue
    lines = text.splitlines()
    check(f"{name}: edit rules arrive as a real heading",
          "## How to apply your edits" in lines)
    check(f"{name}: asks for final_answer(draft)", "final_answer(draft)" in text)
    check(f"{name}: no longer demands the whole chapter retyped",
          not re.search(r"(emit|Emit) the FULL", text))

print("4-5) run_chapter wiring")
src = open(os.path.join(REPO, "generate-doc.py")).read()
for label in ('f"revision {revision}"', '"fact-fix"', '"fact-fix-retry"'):
    i = src.find(f"_run_agent(writer, {label}")
    check(f"{label} stage passes the draft",
          i >= 0 and 'variables={"draft": draft}' in src[i:i + 300])
body = src[src.index("def _run_agent("):src.index("def create_writer_agent")]
check("variables are not sent through additional_args",
      not re.search(r"^[^#\n]*\badditional_args\s*=", body, re.M))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
