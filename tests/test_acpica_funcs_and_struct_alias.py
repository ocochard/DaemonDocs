#!/usr/bin/env python3
"""Two verifier false positives from the 2026-12-08 improve pass.

ch42 (ACPI): `missing functions: AcpiWalkResources, AcpiWalkResourceBuffer`.
ACPICA writes a blank before the parenthesis (`AcpiWalkResources (`), and
the function shape grep only accepted `^NAME(` at column 0, so every
ACPICA function a chapter cited was reported missing.

ch43 (LinuxKPI): `missing structs: wait_queue_entry`. wait.h renames the
tag with `#define wait_queue_entry wait_queue` over `struct wait_queue {`.

What is pinned here, on a synthetic tree:
  1. a column-0 `NAME (` definition verifies;
  2. an indented call `NAME (x);` alone still does not;
  3. a `#define` alias onto a real struct verifies;
  4. a `#define` alias onto a struct that does not exist is still reported;
  5. a `#define` onto a longer expansion is not taken as an alias;
  6. an invented tag is still reported.

Run: `python3 test_acpica_funcs_and_struct_alias.py`. Exits non-zero on
failure.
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


SRC = """\
ACPI_STATUS
AcpiWalkResources (
    ACPI_HANDLE                 Device,
    char                        *Name)
{
    return (AE_OK);
}

static void
caller(void)
{
\tAcpiNotDefinedAnywhere (Device);
}

#define\twait_queue_entry wait_queue
struct wait_queue {
\tint\tflags;
};
#define dd_fake_alias dd_no_such_struct
#define dd_macro_alias dd_no_such_struct(x)
"""

top = tempfile.mkdtemp(prefix="acpica-alias-")
try:
    os.makedirs(os.path.join(top, "sys", "dev"))
    with open(os.path.join(top, "sys", "dev", "x.c"), "w") as f:
        f.write(SRC)

    missing = mod._verify_functions(
        ["AcpiWalkResources", "AcpiNotDefinedAnywhere"], top)
    check("1. column-0 `NAME (` definition verifies",
          "AcpiWalkResources" not in missing, str(missing))
    check("2. indented call alone still reported",
          "AcpiNotDefinedAnywhere" in missing, str(missing))

    missing = mod._verify_structs(
        ["wait_queue_entry", "dd_fake_alias", "dd_macro_alias",
         "dd_invented_tag"], top)
    check("3. alias onto a real struct verifies",
          "wait_queue_entry" not in missing, str(missing))
    check("4. alias onto a missing struct still reported",
          "dd_fake_alias" in missing, str(missing))
    check("5. macro expansion is not an alias",
          "dd_macro_alias" in missing, str(missing))
    check("6. invented tag still reported",
          "dd_invented_tag" in missing, str(missing))
finally:
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
