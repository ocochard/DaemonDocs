#!/usr/bin/env python3
"""Pre-review banned-word pass: remove the reviewer's no_marketing words first.

Full regen 2026-12-07/08: no_marketing was a final failing criterion in
ch13, ch14, ch36 and ch37, each over a word from the fixed list the
reviewer is told to FAIL on.

What is pinned here (real smolagents CodeAgent, scripted model):
  1. the detector finds a banned word in prose, with a unique snippet;
  2. it ignores code blocks, inline code, headings, the nav block, and the
     allowed section title "Advanced Notes";
  3. a writer that rewrites the sentence in place is accepted;
  4. stub, shrunken and no-progress outputs keep the original draft;
  5. the pass runs before every review, after the gloss pass, and its
     prompt carries the exact snippet and the edit-in-place rules;
  6. the detector uses the same constant both prompts interpolate.

Run: `python3 test_banned_word_pass.py`. Exits non-zero on failure.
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


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


CH = {"title": "Test Chapter"}
PAD = "Plain explanatory text about the subsystem. " * 60
DIRTY = ("# Test Chapter\n\n## Quick Summary\n\nThe allocator simply returns "
         "the cached buffer to the caller.\n\n" + PAD + "\n")
CLEAN = ("# Test Chapter\n\n## Advanced Notes\n\nSee Advanced Notes below. "
         "Code: `simply()` and\n```c\nint powerful = 1;\n```\n\n" + PAD + "\n")

print("1-2) detector")
hits = mod._banned_word_hits(DIRTY)
check("finds the prose hit", [p for p, _ in hits] == ["simply"], str(hits))
check("snippet is verbatim and unique", hits and hits[0][1]
      and DIRTY.count(hits[0][1]) == 1 and "simply" in hits[0][1])
check("ignores code, headings and the allowed title",
      mod._banned_word_hits(CLEAN) == [], str(mod._banned_word_hits(CLEAN)))
NAMES = ("# T\n\n## Quick Summary\n\nACPI (Advanced Configuration and "
         "Power Interface) and the APIC (Advanced Programmable Interrupt "
         "Controller), per Modern Operating Systems.\n\n" + PAD)
check("ignores banned words inside proper names",
      mod._banned_word_hits(NAMES) == [], str(mod._banned_word_hits(NAMES)))
check("still flags a sentence-initial generic use",
      [p for p, _ in mod._banned_word_hits(
          "# T\n\nModern kernels do this.\n\n" + PAD)] == ["modern"])
NAV = (mod._AUTO_GEN_BANNER + "\n\n---\n**Navigation:**\n  **Related:** "
       "[A powerful chapter](x.md)\n---\n\n")
check("ignores the nav block",
      mod._banned_word_hits(CLEAN.replace("# Test Chapter\n",
                                          "# Test Chapter\n" + NAV, 1)) == [])

print("3-4) pass")
fix = code('old = "The allocator simply returns"\nassert old in draft\n'
           'draft = draft.replace(old, "The allocator returns")\n'
           'final_answer(draft)')
w = CodeAgent(tools=[], model=ScriptedModel([fix]), max_steps=6,
              verbosity_level=LogLevel.OFF)
out = quiet(mod._banned_word_pass, w, CH, DIRTY, "1")
check("in-place rewrite accepted", "simply" not in out
      and "The allocator returns" in out, out[:160])
for name, reply in (("stub", code('final_answer("done")')),
                    ("shrunk", code('final_answer(draft[:len(draft)//2])')),
                    ("no progress", code('final_answer(draft)'))):
    w = CodeAgent(tools=[], model=ScriptedModel([reply]), max_steps=6,
                  verbosity_level=LogLevel.OFF)
    check(f"{name}: original kept",
          quiet(mod._banned_word_pass, w, CH, DIRTY, "1") == DIRTY)

print("5-6) wiring")
p = mod.build_banned_word_prompt(CH, mod._banned_word_hits(DIRTY))
check("prompt carries the exact snippet",
      repr(mod._banned_word_hits(DIRTY)[0][1]) in p)
check("prompt carries the edit rules", "## How to apply your edits"
      in p.splitlines() and "final_answer(draft)" in p)
src = open(os.path.join(REPO, "generate-doc.py")).read()
loop = src[src.index("while max_revisions > 0 and revision <= max_revisions"):]
check("runs before each review, after the gloss pass",
      loop.index("_gloss_pass(") < loop.index("_banned_word_pass(")
      < loop.index("build_review_prompt(chapter, draft)"))
check("uses the shared constant",
      set(mod._banned_phrases()) == {w.strip() for w in
                                    mod._FORBIDDEN_MARKETING_WORDS.split(",")})

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
