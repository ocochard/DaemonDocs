#!/usr/bin/env python3
"""D built-ins written as calls are not missing kernel functions.

ch12 (GEOM, 2026-12-09): a hand fix described reading a kernel string with
`stringof()`, and the fact-check reported `missing functions: stringof`.
D's subroutines, aggregations, actions and keyword operators live in
libdtrace, not sys/, and `name()` in backticks cannot tell D from C.

What is pinned here, on a synthetic tree:
  1. the D set is read from dt_open.c (FUNC/AGGFUNC/ACTFUNC) and
     dt_lex.l (DT_TOK_ operators only, not DT_KEY_ keywords);
  2. a D-only name written as a call is not reported missing;
  3. a name that is both D and kernel still verifies (not just dropped);
  4. an invented name is still reported;
  5. a tree without libdtrace leaves the function check unchanged.

Run: `python3 test_dtrace_d_builtins.py`. Exits non-zero on failure.
"""
import importlib.util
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


def write(top, rel, text):
    path = os.path.join(top, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


LIB = "cddl/contrib/opensolaris/lib/libdtrace/common/"
top = tempfile.mkdtemp(prefix="d-builtins-")
bare = tempfile.mkdtemp(prefix="d-builtins-bare-")
try:
    for t in (top, bare):
        write(t, "sys/kern/subr.c",
              "int\ncopyinstr(const void *u, void *k, size_t l, size_t *d)\n"
              "{\n\treturn (0);\n}\n")
    write(top, LIB + "dt_open.c",
          '{ "quantize", DT_IDENT_AGGFUNC, 0, DTRACEAGG_QUANTIZE,\n'
          '{ "printa", DT_IDENT_ACTFUNC, 0, DT_ACT_PRINTA,\n'
          '{ "copyinstr", DT_IDENT_FUNC, 0, DIF_SUBR_COPYINSTR,\n'
          '{ "curthread", DT_IDENT_SCALAR, 0, DIF_VAR_CURTHREAD,\n')
    write(top, LIB + "dt_lex.l",
          "<S0>if\t\treturn (DT_KEY_IF);\n"
          "<S0>stringof\treturn (DT_TOK_STRINGOF);\n")

    names = mod._dtrace_d_builtins(top)
    check("1. D set from dt_open.c and dt_lex.l",
          names == {"quantize", "printa", "copyinstr", "stringof"},
          str(sorted(names)))

    claims = ["stringof", "quantize", "printa", "copyinstr",
              "dd_invented_function"]
    missing = mod._verify_functions(claims, top)
    check("2. D-only names not reported",
          not {"stringof", "quantize", "printa"} & set(missing),
          str(missing))
    check("4. invented name still reported",
          missing == ["dd_invented_function"], str(missing))

    mod._FACT_CHECK_CACHE.clear()
    bare_missing = mod._verify_functions(claims, bare)
    check("3. D-and-kernel name verifies on its own",
          "copyinstr" not in bare_missing, str(bare_missing))
    check("5. no libdtrace: D names reported as before",
          set(bare_missing) == {"stringof", "quantize", "printa",
                                "dd_invented_function"},
          str(bare_missing))
finally:
    shutil.rmtree(top, ignore_errors=True)
    shutil.rmtree(bare, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
