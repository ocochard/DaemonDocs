#!/usr/bin/env python3
"""Tests for the function-signature regexes: linear time, right arity.

`_FENCED_FUNC_DEF_RE` was fixed after the 6.8 h ch3 hang (2026-08-22),
but the same construct -- `(?:[A-Za-z_]\\w*\\s*\\**\\s+)+` -- survived in
two siblings:

  * `_FUNC_SIG_RE`, used by `_extract_function_signatures` on every
    fenced block of a draft AND by `_real_function_signature` on whole
    source files. A 3-row space-aligned ```text table took ~14 s, 4 rows
    >180 s; `sys/dev/cxgb/common/cxgb_regs.h` took >9 min, because the
    lazy `[^{;]*?` arg list also scanned to end-of-file from every
    `name(` in a file with no `;` or `{`.
  * the stage-3 pattern in `_verify_functions`.

The lazy arg list was also WRONG, not just slow: it matched across
parens, so `TORT (INCLUDING ...)` in a license comment became a
"definition" whose arg list swallowed the real one after it. Real
arities came back wrong (`vm_page_alloc` -> 1, from garbage in
uipc_mbuf.c; `bhnd_bus_get_children` -> 1 instead of 4), which is
exactly the input that makes `_verify_function_signatures` flag a
correct draft as an arity mismatch.

Adversarial inputs run in a CHILD process with a timeout, so a
regression fails this test instead of hanging the suite.

Run: `python3 test_func_sig_hang.py`. Exits non-zero on failure.
Source-dependent groups auto-skip when ~/freebsd-src is absent.
"""
import importlib.util
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GENDOC = os.path.join(REPO, "generate-doc.py")
spec = importlib.util.spec_from_file_location("gendoc", GENDOC)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

SRC = os.path.expanduser("~/freebsd-src")
HAVE_SRC = os.path.isdir(os.path.join(SRC, "sys"))
failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


CHILD_PRELUDE = f"""
import importlib.util, sys, time, re
spec = importlib.util.spec_from_file_location("gendoc", {GENDOC!r})
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
data = sys.stdin.read()
t = time.monotonic()
"""


def timed_child(body, data, timeout):
    """Run `body` (with `mod`, `data` in scope) in a child; return secs.

    Returns None on timeout. The module import happens before the clock
    starts, so only the regex work is measured.
    """
    code = CHILD_PRELUDE + body + "\nprint(time.monotonic() - t)\n"
    try:
        r = subprocess.run([sys.executable, "-c", code], input=data,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    if r.returncode != 0:
        return f"child error: {r.stderr.strip()[-300:]}"
    return float(r.stdout.strip().splitlines()[-1])


def assert_fast(label, body, data, bound, timeout=60):
    dt = timed_child(body, data, timeout)
    if dt is None:
        check(label, False, f"did not finish within {timeout}s")
    elif isinstance(dt, str):
        check(label, False, dt)
    else:
        check(label, dt < bound, f"{dt:.3f}s (bound {bound}s)")


# ---------------------------------------------------------------- 1
print("1) adversarial drafts: _extract_function_signatures stays linear")
ROWS = [
    ("Field", "Type", "Meaning", "Notes"),
    ("p_pid", "pid_t", "process id", "set at fork"),
    ("p_state", "enum", "run state", "locked by proc"),
    ("p_flag", "int", "flags word", "see proc.h"),
    ("p_ucred", "struct", "credentials", "refcounted"),
    ("p_vmspace", "struct", "address space", "shared on vfork"),
]
table = "\n".join("".join(c.ljust(16) for c in row) for row in ROWS)
draft_table = "Layout:\n\n```text\n" + table + "\n```\n"
assert_fast("6-row space-aligned ```text table < 2s",
            "mod._extract_function_signatures(data)", draft_table, 2.0)

run = "```c\n" + "word  " * 60 + "x\n```\n"
assert_fast("60 double-spaced tokens with no `(` < 2s",
            "mod._extract_function_signatures(data)", run, 2.0)

stars = "```c\n" + "unsigned  *  long  " * 30 + "f(a\n```\n"
assert_fast("star-separated token run with an unclosed `(` < 2s",
            "mod._extract_function_signatures(data)", stars, 2.0)

attrs = "```c\nint f(void) " + "__a" * 40 + " x\n```\n"
assert_fast("`__a__a__a...` attribute run < 2s",
            "mod._extract_function_signatures(data)", attrs, 2.0)

# ---------------------------------------------------------------- 2
print()
print("2) adversarial headers: _FUNC_SIG_RE over a whole file is linear")
# Shape of cxgb_regs.h / qlnx reg_addr.h: thousands of function-like and
# column-aligned macros, no `;` and no `{` anywhere. Without the
# balanced arg list this is quadratic; without a self-unambiguous token
# a long alignment run costs O(k^3) per token.
macros = []
for i in range(1500):
    macros.append(f"#define S_FIELD{i}    {i % 32}")
    macros.append(f"#define V_FIELD{i}(x) ((x) << S_FIELD{i})")
    macros.append(f"#define F_FIELD{i}    V_FIELD{i}(1U)")
    macros.append(f"  #define REG_FIELD{i}_E5" + " " * 90 + "(0x1<<3) // c")
header = "\n".join(macros) + "\n"
assert_fast(f"synthetic register header ({len(header) // 1024} KB) < 3s",
            "sum(1 for _ in mod._FUNC_SIG_RE.finditer(data))", header, 3.0)

if HAVE_SRC:
    cx = os.path.join(SRC, "sys/dev/cxgb/common/cxgb_regs.h")
    if os.path.isfile(cx):
        with open(cx, encoding="utf-8", errors="replace") as f:
            body = f.read()
        assert_fast("sys/dev/cxgb/common/cxgb_regs.h < 3s (was >9 min)",
                    "sum(1 for _ in mod._FUNC_SIG_RE.finditer(data))",
                    body, 3.0)
    else:
        print("  [SKIP] cxgb_regs.h not present")
else:
    print(f"  [SKIP] {SRC}/sys not present")

# ---------------------------------------------------------------- 3
print()
print("3) adversarial grep output: _verify_functions stage 3 is linear")
# Capture the real stage-3 template without running any grep.
captured = {}
_real = mod._verify_with_cache


def _spy(kind, symbols, src_root, pattern_template, shape_grep, **kw):
    captured["pattern"] = pattern_template
    return []


mod._verify_with_cache = _spy
try:
    mod._verify_functions(["target_fn"], "/nonexistent")
finally:
    mod._verify_with_cache = _real
pat = captured.get("pattern", "")
check("captured the stage-3 template", "{alt}" in pat, f"got {pat!r}")
lines = []
for i in range(400):
    lines.append("\t" + "struct  foo  *  " * 8 + f"bar{i}  target_fn_x")
    lines.append(" * " + "word   " * 30 + "target_fn")
grep_out = "\n".join(lines) + "\n"
assert_fast("stage-3 pattern over 800 adversarial lines < 2s",
            f"p = {pat!r}.format(alt=re.escape('target_fn'))\n"
            "re.search(p, data, re.MULTILINE)",
            grep_out, 2.0)

# ---------------------------------------------------------------- 4
print()
print("4) real definition shapes still parse, with the right arity")
SIGS = [
    ("plain", "int foo(int a, int b)\n{\n}", ("foo", 2)),
    ("K&R newline", "static int\nbar(void)\n{\n}", ("bar", 0)),
    ("space before paren", "static int\nbaz (struct proc *p)\n{\n}",
     ("baz", 1)),
    ("pointer return", "static struct proc *\nqux(int a, char **b)\n{\n}",
     ("qux", 2)),
    ("function-pointer arg",
     "void\nwalk(void *arg, int (*cb)(void *, int))\n{\n}", ("walk", 2)),
    ("simple attribute", "static void dead(void) __dead2\n{\n}",
     ("dead", 0)),
    ("nested attribute",
     "int\nlogit(const char *fmt, ...) "
     "__attribute__((format(printf, 1, 2)))\n{\n}", ("logit", 2)),
    ("long qualifier chain",
     "static const volatile unsigned long int *deep(int x)\n{\n}",
     ("deep", 1)),
]
for label, src, want in SIGS:
    got = [(n, a) for n, a, _ in
           mod._extract_function_signatures("```c\n" + src + "\n```\n")]
    check(label, got == [want], f"got={got} want={[want]}")

# The lazy arg list matched across parens out of a license comment and
# swallowed the definition that followed it.
lic = ("```c\n/*\n * CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,\n"
       " * PROCUREMENT) ... OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)\n"
       " */\nint\nreal_fn(int a, int b)\n{\n}\n```\n")
got = [(n, a) for n, a, _ in mod._extract_function_signatures(lic)]
check("a license comment does not swallow the next definition",
      ("real_fn", 2) in got and not any(n == "TORT" for n, _ in got),
      f"got={got}")

check("prototype is not a definition",
      mod._extract_function_signatures("```c\nint proto(int a);\n```\n")
      == [])
check("macro call is not a definition",
      mod._extract_function_signatures(
          "```c\n#define V_X(x) ((x) << S_X)\n```\n") == [])

# ---------------------------------------------------------------- 5
print()
print("5) _count_c_args: only a bare `void` means zero arguments")
for arglist, want in [("void", 0), ("", 0), ("const void", 0),
                      ("void *", 1), ("void*", 1), ("void *arg", 1),
                      ("void **pp, int n", 2)]:
    got = mod._count_c_args(arglist)
    check(f"_count_c_args({arglist!r}) == {want}", got == want, f"got {got}")

# ---------------------------------------------------------------- 6
print()
print("6) real arities from the tree (old regex got these wrong)")
if HAVE_SRC:
    REAL = {
        "vm_page_alloc": 3,          # old: 1, garbage match in uipc_mbuf.c
        "bhnd_bus_get_children": 4,  # old: 1, swallowed by a comment
        "acpi_map_table": 2,         # old: 1
        "crypto_mac_init_prov": 5,   # old: 4
        "tcp_newtcpcb": 2,
        "ttyoutq_read": 3,
    }
    t = time.monotonic()
    for name, want in REAL.items():
        mod._FUNC_SIG_CACHE.clear()
        got = mod._real_function_signature(name, SRC)
        check(f"{name} has arity {want}",
              got is not None and got[0] == want, f"got {got}")
    print(f"         ({time.monotonic() - t:.1f}s)")
else:
    print(f"  [SKIP] {SRC}/sys not present")

print()
if failures:
    print(f"FAILED: {len(failures)} check(s)")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("All checks passed.")
