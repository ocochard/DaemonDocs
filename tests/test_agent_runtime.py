#!/usr/bin/env python3
"""Tests for `_run_agent`'s interaction with smolagents 1.26 internals.

These drive a REAL `CodeAgent` with a scripted stub model, so they pin
behaviour against the installed smolagents, not against a mock of it.

Three defects:

  1. Executor state leaked across stages. `agent.run(reset=True)` resets
     `agent.memory` only; `LocalPythonExecutor.state` keeps every variable
     from the previous run. One writer instance serves draft, revision and
     fact-fix, and every prompt says "build the chapter in `content`" — so
     a failed assignment followed by `final_answer(content)` returned the
     PREVIOUS stage's chapter, which passes every stub check.
  2. The max-steps warning was off by one. `memory.steps` also holds the
     TaskStep, so `len(steps) >= max_steps` fired on a clean run that used
     max_steps - 1 steps (a 4-step review "hit max_steps=5").
  3. The token-cap warning never fired. Both agents stream, and smolagents'
     `agglomerate_stream_deltas` builds the step message with `raw=None`
     and no finish_reason, so `_finish_reason(step)` was always None.
     Streamed steps DO carry `token_usage`, which is the usable signal.

What is pinned here:
  1. a later run cannot see an earlier run's variables or def'd
     functions, and tools still work after the reset;
  2. `_hit_max_steps` is False for an answer on the last allowed step and
     for max_steps - 1 steps, True for real exhaustion; the warning text
     follows it;
  3. a streamed step whose output_tokens reaches the model's max_tokens
     triggers the truncation warning; a short one does not; an uncapped
     model never reports a cap.

Run: `python3 test_agent_runtime.py`. Exits non-zero on failure.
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

from smolagents import CodeAgent, Tool  # noqa: E402
from smolagents.models import (  # noqa: E402
    ChatMessage, ChatMessageStreamDelta, MessageRole, Model,
)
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


class ScriptedModel(Model):
    """Returns the scripted replies in order; the last one repeats."""

    def __init__(self, replies, out_tokens=10, **kwargs):
        super().__init__(model_id="stub", **kwargs)
        self.replies = list(replies)
        self.out_tokens = out_tokens
        self.calls = 0

    def _next(self):
        i = min(self.calls, len(self.replies) - 1)
        self.calls += 1
        return self.replies[i]

    def generate(self, messages, stop_sequences=None, response_format=None,
                 tools_to_call_from=None, **kwargs):
        return ChatMessage(role=MessageRole.ASSISTANT, content=self._next(),
                           token_usage=TokenUsage(input_tokens=5,
                                                  output_tokens=self.out_tokens))

    def generate_stream(self, messages, stop_sequences=None,
                        response_format=None, tools_to_call_from=None,
                        **kwargs):
        # Shape of OpenAIModel.generate_stream: a usage-only delta, then
        # content deltas. No finish_reason survives this path.
        yield ChatMessageStreamDelta(
            content="", token_usage=TokenUsage(input_tokens=5,
                                               output_tokens=self.out_tokens))
        yield ChatMessageStreamDelta(content=self._next())


class EchoTool(Tool):
    name = "echo"
    description = "Return the text unchanged."
    inputs = {"text": {"type": "string", "description": "text to echo"}}
    output_type = "string"

    def forward(self, text: str) -> str:
        return f"echo:{text}"


def agent(replies, max_steps=10, stream=False, **model_kwargs):
    return CodeAgent(tools=[EchoTool()],
                     model=ScriptedModel(replies, **model_kwargs),
                     max_steps=max_steps, stream_outputs=stream,
                     verbosity_level=LogLevel.OFF)


def run(a, label="t", prompt="go"):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = mod._run_agent(a, label, prompt)
    return out, buf.getvalue()


print("1) executor state does not leak between runs")
a = agent([code('content = "STAGE ONE CHAPTER"\n'
                'def helper():\n    return "stale helper"\n'
                'final_answer(content)')])
out1, _ = run(a, "draft")
check("first run returns its own content", out1 == "STAGE ONE CHAPTER",
      f"got {out1!r}")
# Second stage: the assignment fails, then the model returns `content`
# anyway -- exactly the drift that shipped a stale chapter.
a.model.replies = [
    code("content = missing_tool()"),
    code("final_answer(content)"),
    code("final_answer(helper())"),
    code('final_answer(echo(text="fresh"))'),
]
a.model.calls = 0
out2, _ = run(a, "revision 1")
check("stale `content` is not returned by the next stage",
      out2 != "STAGE ONE CHAPTER", f"got {out2!r}")
check("stale def'd function is gone too", out2 != "stale helper",
      f"got {out2!r}")
check("tools still work after the reset", out2 == "echo:fresh",
      f"got {out2!r}")
check("__name__ survives the reset",
      a.python_executor.state.get("__name__") == "__main__")

print("\n2) max_steps detection")
a = agent([code('final_answer("done")')], max_steps=1)
_, log = run(a)
check("answer on the only allowed step is NOT exhaustion",
      mod._hit_max_steps(a) is False)
check("and logs no max_steps warning", "hit max_steps" not in log, log)

a = agent([code("x = 1"), code("y = 2"), code("z = 3"),
           code('final_answer("review json")')], max_steps=5)
_, log = run(a)
check("4 steps of 5 is NOT exhaustion (was the off-by-one)",
      mod._hit_max_steps(a) is False and "hit max_steps" not in log, log)

a = agent([code("x = 1")], max_steps=2)
out, log = run(a)
check("looping past the cap IS exhaustion", mod._hit_max_steps(a) is True)
check("and logs the warning with the cap",
      "hit max_steps=2" in log, log)

print("\n3) token-cap detection on streamed steps")
a = agent([code('final_answer("x" * 700)')], stream=True,
          out_tokens=mod.WRITER_MAX_TOKENS or 64,
          max_tokens=mod.WRITER_MAX_TOKENS or 64)
_, log = run(a, "draft")
steps = [s for s in a.memory.steps if type(s).__name__ == "ActionStep"]
check("premise: streamed step carries no finish_reason",
      steps and mod._finish_reason(steps[0]) is None)
if mod.WRITER_MAX_TOKENS > 0:
    check("output_tokens at the cap triggers the warning",
          "generation cap" in log, log)
else:
    print("  [SKIP] WRITER_MAX_TOKENS=0 disables the warning")

a = agent([code('final_answer("short")')], stream=True, out_tokens=200,
          max_tokens=mod.WRITER_MAX_TOKENS or 64)
_, log = run(a, "draft")
check("a short streamed step does not warn", "generation cap" not in log,
      log)

a = agent([code('final_answer("uncapped")')], stream=True,
          out_tokens=10 ** 6)
_, log = run(a, "review 1")
check("an uncapped model (reviewer) never reports the cap",
      "generation cap" not in log, log)

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("all agent-runtime checks passed")
