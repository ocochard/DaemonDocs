#!/usr/bin/env python3
"""Step-aware pacing and the forced-final-answer token cap.

Four canaries on the Qwen4-35B-A3B MoE (2026-12-06): the writer kept
researching until max_steps forced it to stop, then tried to write the
whole chapter in the one forced step and hit the 16384-token cap. Three of
three drafts came out truncated or as stubs.

What is pinned here (real smolagents CodeAgent, scripted model):
  1. thresholds: 80 steps nudges at 48 and 68; 5 steps at 3 and 4;
  2. the writer nudge reaches the model's next prompt at the soft and the
     hard step, and not before the soft one;
  3. the reviewer is asked for its verdict at step max_steps - 1;
  4. the forced final-answer call runs with WRITER_FINAL_MAX_TOKENS and
     ordinary steps keep the normal cap, restored afterwards;
  5. create_writer_agent / create_reviewer_agent wire all of this in.

Run: `python3 test_pacing.py`. Exits non-zero on failure.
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
    if not ok:
        if detail:
            print(f"         {detail}")
        failures.append(label)


def code(src):
    return f"Thought: step.\n<code>\n{src}\n</code>"


def text_of(messages):
    out = []
    for m in messages:
        c = m.content if hasattr(m, "content") else m.get("content")
        if isinstance(c, list):
            out += [p.get("text", "") for p in c if isinstance(p, dict)]
        elif isinstance(c, str):
            out.append(c)
    return "\n".join(out)


class ScriptedModel(Model):
    def __init__(self, replies, **kwargs):
        super().__init__(model_id="stub", **kwargs)
        self.replies = list(replies)
        self.prompts = []
        self.caps = []

    def generate(self, messages, stop_sequences=None, response_format=None,
                 tools_to_call_from=None, **kwargs):
        self.prompts.append(text_of(messages))
        self.caps.append(self.kwargs.get("max_tokens"))
        i = min(len(self.prompts) - 1, len(self.replies) - 1)
        return ChatMessage(role=MessageRole.ASSISTANT, content=self.replies[i],
                           token_usage=TokenUsage(input_tokens=5,
                                                  output_tokens=5))


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


print("1) thresholds")
check("80 steps -> 48 and 68", mod._pace_steps(80) == (48, 68),
      str(mod._pace_steps(80)))
check("5 steps -> 3 and 4", mod._pace_steps(5) == (3, 4),
      str(mod._pace_steps(5)))

print("2) writer nudge reaches the next prompt")
m = ScriptedModel([code('print("researching")')] * 9
                  + [code('final_answer("done")')])
a = CodeAgent(tools=[], model=m, max_steps=10, verbosity_level=LogLevel.OFF,
              step_callbacks=[mod._pace_writer])
quiet(a.run, "go")
soft, hard = mod._pace_steps(10)
check("no nudge before the soft step",
      all("[pacing]" not in p for p in m.prompts[:soft]))
check("soft nudge in the prompt after the soft step",
      "Stop researching now and write" in m.prompts[soft], m.prompts[soft][-300:])
check("hard nudge in the prompt after the hard step",
      "with the chapter as it stands" in m.prompts[hard], m.prompts[hard][-300:])

print("3) reviewer nudge")
r = ScriptedModel([code('print("thinking")')] * 4
                  + [code('final_answer("{}")')])
b = CodeAgent(tools=[], model=r, max_steps=5, verbosity_level=LogLevel.OFF,
              step_callbacks=[mod._pace_reviewer])
quiet(b.run, "review")
check("verdict request at step max_steps - 1",
      "JSON verdict in your next step" in r.prompts[4]
      and all("[pacing]" not in p for p in r.prompts[:4]))

print("4) forced final answer gets the larger cap")
f = ScriptedModel([code('print("never answers")')], max_tokens=16384)
c = CodeAgent(tools=[], model=f, max_steps=3, verbosity_level=LogLevel.OFF)
mod._raise_final_answer_cap(c, 40960)
quiet(c.run, "go")
check("ordinary steps use the normal cap", f.caps[:3] == [16384] * 3,
      str(f.caps))
check("forced final-answer call uses the larger cap", f.caps[-1] == 40960,
      str(f.caps))
check("normal cap restored afterwards", f.kwargs["max_tokens"] == 16384)

print("5) wiring")
w = mod.create_writer_agent(None)
rv = mod.create_reviewer_agent(None)
check("writer's provide_final_answer is wrapped",
      not hasattr(w.provide_final_answer, "__self__"))
check("writer registers the pacing callback",
      "_pace_writer" in repr(vars(w.step_callbacks)),
      repr(vars(w.step_callbacks))[:200])
check("reviewer registers its pacing callback",
      "_pace_reviewer" in repr(vars(rv.step_callbacks)),
      repr(vars(rv.step_callbacks))[:200])
check("final cap default is larger than the step cap",
      mod.WRITER_FINAL_MAX_TOKENS > mod.WRITER_MAX_TOKENS)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
