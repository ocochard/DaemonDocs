#!/usr/bin/env python3
"""The module field of an `fbt` probe must name where the function is built.

ch12 (GEOM, 2026-12-08) printed `fbt:geom:g_io_request:entry` one-liners.
geom_io.c is `standard` in sys/conf/files, so the probe is
`fbt:kernel:g_io_request:entry` and the scripts match nothing. Neither the
reviewer nor the SDT check could see it. ch41 had the same with `fbt:pci:`.

What is pinned here, on a synthetic tree:
  1. a module name for kernel-only code is flagged, with `kernel`;
  2. `kernel` is accepted for code in sys/conf/files;
  3. `kernel` is flagged for module-only code, with the module name;
  4. an `optional` source also built as a module accepts both names;
  5. a module whose own `pci.c` lives elsewhere does not count for
     dev/pci/pci.c (`.PATH` decides, not the basename);
  6. a `.PATH` built from a variable the Makefile sets is resolved;
  7. a `.PATH` that cannot be resolved accepts the basename (no finding);
  8. an unknown function and an empty module field yield no finding;
  9. fact_check_draft counts the finding and names it in the fix prompt.

Run: `python3 test_fbt_module_verifier.py`. Exits non-zero on failure.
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


def func(name):
    return f"void\n{name}(void)\n{{\n}}\n"


top = tempfile.mkdtemp(prefix="fbt-module-")
try:
    write(top, "sys/conf/files",
          "geom/geom_io.c\t\t\tstandard\n"
          "dev/foo/foo.c\t\t\toptional foo\n"
          "dev/pci/pci.c\t\t\toptional pci\n")
    write(top, "sys/geom/geom_io.c", func("g_io_request"))
    write(top, "sys/dev/foo/foo.c", func("foo_attach"))
    write(top, "sys/dev/pci/pci.c", func("pci_add_children"))
    write(top, "sys/dev/only/only.c", func("only_attach"))
    write(top, "sys/contrib/bar/pci.c", func("bar_pci_probe"))
    write(top, "sys/modules/foo/Makefile",
          ".PATH: ${SRCTOP}/sys/dev/foo\nKMOD=\tfoo\nSRCS=\tfoo.c\n")
    write(top, "sys/modules/only/Makefile",
          ".PATH: $S/dev/only\nKMOD=\tonly\nSRCS=\tonly.c\n")
    write(top, "sys/modules/bar/Makefile",
          "BARDIR=\t${SRCTOP}/sys/contrib/bar\n.PATH: ${BARDIR}\n"
          "KMOD=\tif_bar\nSRCS=\tpci.c\n")
    write(top, "sys/modules/unk/Makefile",
          ".PATH: ${NOT_SET_HERE}\nKMOD=\tunk\nSRCS=\tgeom_io.c\n")
    mod._FBT_BUILD_CACHE.clear()

    def wrong(module, fn):
        return mod._verify_fbt_modules([(module, fn)], top)

    # `unk` lists geom_io.c behind an unresolvable .PATH (check 7), so it
    # is offered too.
    check("1. module name for kernel code flagged",
          wrong("geom", "g_io_request")
          == ["`fbt:geom:g_io_request` → module is one of `kernel`, `unk`"],
          str(wrong("geom", "g_io_request")))
    check("2. kernel accepted for conf/files code",
          wrong("kernel", "g_io_request") == [])
    check("3. kernel flagged for module-only code",
          wrong("kernel", "only_attach")
          == ["`fbt:kernel:only_attach` → module is `only`"],
          str(wrong("kernel", "only_attach")))
    check("4. optional + module: both names accepted",
          wrong("kernel", "foo_attach") == [] and wrong("foo", "foo_attach")
          == [])
    check("5. another module's pci.c does not count",
          wrong("if_bar", "pci_add_children")
          == ["`fbt:if_bar:pci_add_children` → module is `kernel`"],
          str(wrong("if_bar", "pci_add_children")))
    check("6. .PATH through a Makefile variable resolved",
          wrong("if_bar", "bar_pci_probe") == []
          and wrong("kernel", "bar_pci_probe")
          == ["`fbt:kernel:bar_pci_probe` → module is `if_bar`"],
          str(wrong("kernel", "bar_pci_probe")))
    check("7. unresolvable .PATH accepts the basename",
          wrong("unk", "g_io_request") == [])
    check("8a. unknown function: no finding",
          wrong("geom", "dd_no_such_function") == [])
    check("8b. empty or wildcard module is not extracted",
          mod._extract_fbt_probes(
              "`fbt::g_io_request:entry` fbt:*:x:entry "
              "fbt:kernel:*:entry") == [])

    draft = ("# GEOM\n\n```sh\n# dtrace -n "
             "'fbt:geom:g_io_request:entry { @ = count(); }'\n```\n")
    facts = mod.fact_check_draft(draft, top)
    check("9a. fact_check_draft reports it",
          facts.get("fbt_modules_wrong")
          and "g_io_request" in facts["fbt_modules_wrong"][0], str(facts))
    check("9b. counted in total_issues", facts.get("total_issues", 0) >= 1)
    prompt = mod._build_fact_check_prompt(
        {"title": "T", "output_file": "t.md"}, draft, facts)
    check("9c. fix prompt names the right module",
          "fbt:geom:g_io_request" in prompt and "`kernel`" in prompt)
finally:
    shutil.rmtree(top, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
