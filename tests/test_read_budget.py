#!/usr/bin/env python3
"""read_freebsd_source must not let the writer page through whole files.

The 2026-12-06 canary (first run on the Qwen4-35B-A3B MoE, first run with
the new `start_line` input) found the writer following the truncation
marker's "Continue with start_line=N" literally: ch11 spent all 80 draft
steps on 91 reads (baseline 22) and ch36 overflowed the 131k context.

What is pinned here:
  1. reads at line 1 are never limited, on any number of files;
  2. continuation reads stop after _READ_CONT_PER_FILE per file, with a
     refusal that names resolve_c_definition and returns no file text;
  3. the per-stage total stops at _READ_CONT_PER_STAGE across files;
  4. reset_run_state() restores the budget (called per stage);
  5. _run_agent calls reset_run_state on every tool that has it;
  6. the truncation marker steers to resolve_c_definition, and still
     names the next start_line last so a legitimate read-on works.

Run: `python3 test_read_budget.py`. Exits non-zero on failure.
"""
import contextlib
import importlib.util
import io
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


PER_FILE = mod._READ_CONT_PER_FILE
PER_STAGE = mod._READ_CONT_PER_STAGE

root = tempfile.mkdtemp(prefix="read-budget-")
saved = mod.SRC_ROOT
mod.SRC_ROOT = root
try:
    os.makedirs(os.path.join(root, "sys/sys"))
    body = "".join(f"/* line {i:05d} padding padding padding */\n"
                   for i in range(1, 3001))
    names = [f"sys/sys/big{i}.h" for i in range(PER_STAGE // PER_FILE + 2)]
    for n in names:
        with open(os.path.join(root, n), "w") as f:
            f.write(body)

    rfs = mod.ReadFreeBSDSource()

    # 1. Line-1 reads are free.
    firsts = [rfs.forward(path=n) for n in names]
    check("1. line-1 reads are never refused",
          all("Read budget reached" not in o for o in firsts))

    # 6. Marker wording.
    m = firsts[0]
    check("6. marker steers to resolve_c_definition",
          "resolve_c_definition" in m, m[-300:])
    check("6. marker no longer says 'Continue with'",
          "Continue with" not in m, m[-300:])
    nxt = int(m.rsplit("start_line=", 1)[1].split(")")[0])
    out = rfs.forward(path=names[0], start_line=nxt)
    check("6. read-on starts at the named line",
          out.split("\n", 1)[1].startswith(f"/* line {nxt:05d}"), out[:100])

    # 2. Per-file cap (one continuation already used above).
    for k in range(PER_FILE - 1):
        rfs.forward(path=names[0], start_line=500 + 100 * k)
    refused = rfs.forward(path=names[0], start_line=900)
    check("2. continuation past the per-file cap is refused",
          refused.startswith("Read budget reached"), refused[:120])
    check("2. refusal names resolve_c_definition",
          "resolve_c_definition" in refused)
    check("2. refusal returns no file text", "/* line" not in refused)

    # 3. Per-stage cap across files.
    rfs.reset_run_state()
    got = 0
    for n in names:
        for k in range(PER_FILE):
            o = rfs.forward(path=n, start_line=200 + 100 * k)
            if not o.startswith("Read budget reached"):
                got += 1
    check(f"3. stage total stops at {PER_STAGE}", got == PER_STAGE,
          f"got {got}")

    # 7. Repeats: identical calls are not new windows, carry a hint, and a
    # repeated refusal says so (canary 3: one refused read retried x10).
    rfs.reset_run_state()
    a1 = rfs.forward(path=names[0], start_line=300)
    a2 = rfs.forward(path=names[0], start_line=300)
    check("7. repeated identical read carries the reuse hint",
          a2.startswith("(Same call as earlier") and a2.endswith(a1[-200:]),
          a2[:120])
    check("7. a repeat does not consume budget",
          rfs._cont_by_file.get(names[0]) == 1, str(rfs._cont_by_file))
    for k in range(PER_FILE):
        rfs.forward(path=names[0], start_line=1000 + 100 * k)
    r1 = rfs.forward(path=names[0], start_line=2500)
    r2 = rfs.forward(path=names[0], start_line=2500)
    check("7. second identical refusal says it will keep refusing",
          "refused 2 times" in r2 and "refused" not in r1.split(".")[-1],
          r2[-160:])

    # 4. Reset restores it.
    rfs.reset_run_state()
    o = rfs.forward(path=names[0], start_line=200)
    check("4. reset_run_state restores the budget",
          not o.startswith("Read budget reached"), o[:120])

    # 5. _run_agent resets every tool that has the hook.
    calls = []

    class _Tool:
        def reset_run_state(self):
            calls.append(1)

    class _Agent:
        tools = {"a": _Tool(), "b": _Tool(), "final_answer": object()}
        max_steps = 1

        def run(self, prompt):
            return "x"

    try:
        mod._run_agent(_Agent(), "test", "prompt")
    except Exception:
        pass  # only the reset side effect matters here
    check("5. _run_agent resets each tool's budget", len(calls) == 2,
          f"calls={len(calls)}")
    # 8. resolve_c_definition: a repeat is served from the stage memo (no
    # second 16-45s tree walk) with the reuse hint; reset clears it; a
    # truncated (budget-hit) result is never memoized.
    rcd = mod.ResolveCDefinition()
    walks = []

    def fake_resolve(symbol, start_file=""):
        walks.append(symbol)
        return (f"def of {symbol}", symbol == "partial")

    rcd._resolve = fake_resolve
    rcd.reset_run_state()
    o1 = rcd.forward(symbol="struct mbuf")
    o2 = rcd.forward(symbol="struct mbuf")
    check("8. repeated resolve does not walk the tree again",
          walks == ["struct mbuf"], str(walks))
    check("8. repeated resolve returns the result with the hint",
          o2.startswith("(Same call as earlier") and o2.endswith(o1), o2[:100])
    rcd.reset_run_state()
    rcd.forward(symbol="struct mbuf")
    check("8. reset_run_state clears the memo", walks.count("struct mbuf") == 2)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rcd.forward(symbol="partial")
        rcd.forward(symbol="partial")
    check("8. a budget-truncated result is not memoized",
          walks.count("partial") == 2, str(walks))

    # 9. The writer prompt tells it to keep tool results in variables.
    src = open(os.path.join(REPO, "generate-doc.py")).read()
    check("9. writer prompt advises assigning tool results to variables",
          "Assign results" in src and "Python variables are not" in src)
finally:
    mod.SRC_ROOT = saved
    shutil.rmtree(root, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
