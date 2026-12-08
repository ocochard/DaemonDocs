#!/usr/bin/env python3
"""Statement-style field macros contribute their fields to a struct.

ch39 (Sound, full regen 2026-12-08) shipped with `struct feeder_class->name`
reported bogus. struct feeder_class starts with `KOBJ_CLASS_FIELDS;`, which
sys/sys/kobj.h expands to name, methods, size, baseclasses, refs, ops, ...;
the body parser saw one opaque declaration.

What is pinned here:
  1. a multi-line, backslash-continued `#define` is read whole;
  2. a body macro defined in the same text expands to its fields;
  3. a macro taking arguments is not treated as a field macro;
  4. the real struct feeder_class has `name` and `methods` (skipped
     without a tree), and struct thread's count is unchanged.

Run: `python3 test_struct_field_macros.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import sys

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


CONTENT = ("#define FOO_FIELDS\t\t\\\n\tconst char *name;\t\\\n"
           "\tsize_t size;\t\t\\\n\tint refs\n"
           "#define BAR(x)\tint x\n"
           "struct foo {\n\tFOO_FIELDS;\n\tint type;\n};\n")
repl = mod._macro_replacement("FOO_FIELDS", CONTENT)
check("1. continued #define read whole", repl is not None
      and "name" in repl and "refs" in repl, repr(repl))
got = set(mod._expand_field_macros("\tFOO_FIELDS;\n\tint type;\n", CONTENT,
                                   "/nonexistent"))
check("2. body macro expands to its fields", {"name", "size", "refs"} <= got,
      str(got))
check("3. macro with arguments is not a field macro",
      mod._macro_replacement("BAR", CONTENT) is None)

src = mod.SRC_ROOT
if os.path.isfile(os.path.join(src, "sys/sys/kobj.h")):
    real = mod._real_struct_fields("feeder_class", src)
    check("4. real feeder_class has name and methods",
          {"name", "methods"} <= set(real), str(sorted(real)))
    check("4. struct thread unchanged",
          len(mod._real_struct_fields("thread", src)) == 133)
else:
    print("  (no FreeBSD tree; real-struct checks skipped)")

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
