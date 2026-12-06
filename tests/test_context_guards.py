#!/usr/bin/env python3
"""Context-overflow guards: memory pruning and overflow recovery.

On 2026-12-06 the first MoE canary lost ch36 and ch41 to "request
exceeds the available context size (131072 tokens)": smolagents re-sends
every earlier step's code and tool output on every step, and nothing ever
drops. These tests drive a REAL smolagents CodeAgent with a scripted
model (same pattern as test_agent_runtime.py).

What is pinned here:
  1. with the pruning callback, only the last _PRUNE_KEEP_STEPS steps keep
     their bulky observations; older ones are stubbed with a note saying
     how to get the content back, and short observations are untouched;
  2. the prompt the model receives stays bounded as steps accumulate
     (without pruning it grows with every step);
  3. pruning keeps interpreter variables: a value built in an early step
     is still returned by final_answer after its step was stubbed;
  4. an overflow during a stage salvages a chapter-shaped variable
     (`content` first) instead of raising;
  5. with nothing to salvage, it retries once on stubbed memory, and the
     retry's final_answer is returned;
  6. a non-overflow exception still propagates unchanged;
  7. _is_context_overflow recognises llama-server's message, also when
     wrapped, and nothing else.

Run: `python3 test_context_guards.py`. Exits non-zero on failure.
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
# Pin the window: these checks are about the mechanism, not the default.
mod._PRUNE_KEEP_STEPS = 6


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        if detail:
            print(f"         {detail}")
        failures.append(label)


OVERFLOW = ("Error code: 400 - {'error': {'code': 400, 'message': "
            "'request (135075 tokens) exceeds the available context size "
            "(131072 tokens), try increasing it', 'type': "
            "'exceed_context_size_error'}}")


def code(src):
    return f"Thought: step.\n<code>\n{src}\n</code>"


class ScriptedModel(Model):
    """Replies in order (last repeats); records prompt sizes; can overflow."""

    def __init__(self, replies, overflow_at=None, **kwargs):
        super().__init__(model_id="stub", **kwargs)
        self.replies = list(replies)
        self.calls = 0
        self.prompt_chars = []
        self.overflow_at = set(overflow_at or ())

    def generate(self, messages, stop_sequences=None, response_format=None,
                 tools_to_call_from=None, **kwargs):
        size = 0
        for m in messages:
            c = m.content if hasattr(m, "content") else m.get("content")
            if isinstance(c, list):
                size += sum(len(p.get("text", "")) for p in c
                            if isinstance(p, dict))
            elif isinstance(c, str):
                size += len(c)
        self.prompt_chars.append(size)
        i = min(self.calls, len(self.replies) - 1)
        self.calls += 1
        if self.calls in self.overflow_at:
            raise RuntimeError(OVERFLOW)
        return ChatMessage(role=MessageRole.ASSISTANT, content=self.replies[i],
                           token_usage=TokenUsage(input_tokens=5,
                                                  output_tokens=5))


def make(replies, callbacks=True, max_steps=20, **kw):
    return CodeAgent(tools=[], model=ScriptedModel(replies, **kw),
                     max_steps=max_steps, verbosity_level=LogLevel.OFF,
                     step_callbacks=[mod._prune_old_steps] if callbacks
                     else None)


def run(a, label="t", prompt="go"):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = mod._run_agent(a, label, prompt)
    return out, buf.getvalue()


BIG = "x" * 5000
# 12 steps each printing 5000 chars, then a final answer.
steps = [code(f'print("{i}" + "{BIG}")') for i in range(12)]
steps.append(code('final_answer("done")'))

print("1-2) pruning stubs old observations and bounds the prompt")
a = make(steps)
out, _ = run(a)
acts = [s for s in a.memory.steps if hasattr(s, "observations")
        and hasattr(s, "model_output")]
keep = mod._PRUNE_KEEP_STEPS
stubbed = [s for s in acts if s.observations and "elided" in s.observations]
check("run completes", out == "done", repr(out))
check("old bulky observations are stubbed",
      len(stubbed) >= len(acts) - keep - 1, f"{len(stubbed)}/{len(acts)}")
check("the most recent steps stay verbatim",
      all("elided" not in (s.observations or "") for s in acts[-(keep - 1):]))
check("stub says how to get it back",
      stubbed and "call the tool again" in stubbed[0].observations)

b = make(steps, callbacks=False)
run(b)
grow_on = b.model.prompt_chars[-1] - b.model.prompt_chars[keep]
grow_pruned = a.model.prompt_chars[-1] - a.model.prompt_chars[keep]
check("prompt grows without pruning", grow_on > 30000, str(grow_on))
check("prompt stays bounded with pruning",
      grow_pruned < grow_on / 3, f"{grow_pruned} vs {grow_on}")

check("stub points at variables before re-calling",
      stubbed and "If you stored the result in a variable"
      in stubbed[0].observations)

print("3) interpreter variables survive pruning")
early = [code(f'early = "KEEP-ME-" + "{BIG}"\nprint(len(early))')]
fill = [code(f'print("{BIG}")') for _ in range(keep + 3)]
fin = [code('final_answer(early[:8])')]
c = make(early + fill + fin)
out, _ = run(c)
check("value from a stubbed step is still returned", out == "KEEP-ME-",
      repr(out))

print("4) overflow salvages a chapter-shaped variable")
chapter = "# Title\\n\\n## Quick Summary\\n\\n" + "word " * 600
d = make([code(f'content = "{chapter}"\nprint(len(content))'),
          code('print("more")')], overflow_at={2})
out, log = run(d, "draft")
check("salvaged instead of raising", out.startswith("# Title"),
      repr(out[:40]))
check("salvage is logged", "salvaged" in log and "`content`" in log, log)

print("5) nothing to salvage: one retry on stubbed memory")
e = make([code(f'print("{BIG}")'), code('print("x")'),
          code('final_answer("{\\"criteria\\": {}}")')], overflow_at={2})
out, log = run(e, "review")
check("retry's final_answer is returned", out == '{"criteria": {}}',
      repr(out))
check("retry is logged", "retrying once" in log, log)

print("6) other exceptions propagate")


class Boom(Model):
    def __init__(self):
        super().__init__(model_id="stub")

    def generate(self, *a, **k):
        raise RuntimeError("connection refused")


f = CodeAgent(tools=[], model=Boom(), max_steps=2,
              verbosity_level=LogLevel.OFF,
              step_callbacks=[mod._prune_old_steps])
try:
    run(f)
    check("non-overflow error propagates", False, "no exception")
except Exception as exc:
    check("non-overflow error propagates", "connection refused" in str(exc),
          str(exc)[:120])

print("7) overflow detection")
check("recognises llama-server's message",
      mod._is_context_overflow(RuntimeError(OVERFLOW)))
try:
    try:
        raise RuntimeError(OVERFLOW)
    except RuntimeError as inner:
        raise ValueError("Error in generating model output") from inner
except ValueError as wrapped:
    check("recognises it when wrapped", mod._is_context_overflow(wrapped))
check("ignores other errors",
      not mod._is_context_overflow(RuntimeError("timeout")))

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
