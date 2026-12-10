#!/usr/bin/env python3
"""kobj method wrappers generated from `.m` files are real functions.

ch24 canary 3 (2026-12-10): review 2 failed Accuracy on
`PIC_ACTIVATE_INTR()` "on this review's missing-functions list".
makeobjops generates it at build time from `INTERFACE pic;` and
`METHOD int activate_intr {` in sys/kern/pic_if.m, and subr_intr.c calls
it, so no source line defines it and the verifier reported a true claim.

What is pinned here, on a synthetic tree:
  1. INTERFACE + METHOD (and STATICMETHOD) give the upper-case name;
  2. those names are not reported missing;
  3. a method under the wrong interface prefix, and an invented name,
     still are;
  4. a tree with no `.m` files leaves the check unchanged.

Run: `python3 test_kobj_generated_names.py`. Exits non-zero on failure.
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


top = tempfile.mkdtemp(prefix="kobj-")
bare = tempfile.mkdtemp(prefix="kobj-bare-")
try:
    write(top, "sys/kern/pic_if.m",
          "#include <sys/bus.h>\n\nINTERFACE pic;\n\n"
          "METHOD int activate_intr {\n\tdevice_t dev;\n};\n\n"
          "STATICMETHOD void pre_ithread {\n\tdevice_t dev;\n};\n")
    write(bare, "sys/kern/subr.c", "int\nreal_fn(void)\n{\n\treturn (0);\n}\n")
    write(top, "sys/kern/subr.c", "int\nreal_fn(void)\n{\n\treturn (0);\n}\n")

    names = mod._kobj_generated_names(top)
    check("1. METHOD and STATICMETHOD names generated",
          {"PIC_ACTIVATE_INTR", "PIC_PRE_ITHREAD"} <= names, str(names))

    claims = ["PIC_ACTIVATE_INTR", "PIC_PRE_ITHREAD", "BUS_ACTIVATE_INTR",
              "PIC_INVENTED_METHOD", "real_fn"]
    missing = mod._verify_functions(claims, top)
    check("2. generated names not reported",
          "PIC_ACTIVATE_INTR" not in missing
          and "PIC_PRE_ITHREAD" not in missing, str(missing))
    check("3. wrong prefix and invented name still reported",
          set(missing) == {"BUS_ACTIVATE_INTR", "PIC_INVENTED_METHOD"},
          str(missing))

    mod._FACT_CHECK_CACHE.clear()
    bare_missing = mod._verify_functions(claims, bare)
    check("4. no .m files: generated names reported as before",
          set(bare_missing) == {"PIC_ACTIVATE_INTR", "PIC_PRE_ITHREAD",
                                "BUS_ACTIVATE_INTR", "PIC_INVENTED_METHOD"},
          str(bare_missing))
finally:
    shutil.rmtree(top, ignore_errors=True)
    shutil.rmtree(bare, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
