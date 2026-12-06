#!/usr/bin/env python3
"""resolve_c_definition must return the symbol that was asked for.

Audited 2026-12 against the real tree:

  * `struct proc` returned 15 entries and none of them was `struct proc`:
    the struct branch kept any summary string *containing* the name, and
    the summary included the file path, so every struct in
    amd64/include/proc.h and the linux `*_sigprocmask_args` matched.
  * the struct body regex `[^}]+` stopped at the first nested `}` and the
    field list was "last word of each line": `struct vm_page` came back
    with fields `{, */, {, */`.
  * function lookups used a substring test too (`malloc` answered with
    malloc_message, contigmalloc, dtmalloc_*) and were cut at 15 entries
    with no marker.
  * `typedef vm_offset_t` never found a definition, although the tool's
    description promises type aliases.
  * a kernel file's #include chain pulled in userland include/ and lib/
    headers.

Groups 1-6 run against a synthetic tree (fast, deterministic); group 7
re-checks the audited cases against ~/freebsd-src when present.

Run: `python3 test_resolve_struct_lookup.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location(
    "gendoc", os.path.join(REPO, "generate-doc.py"))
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


FILES = {
    "sys/sys/proc.h": (
        "#include <sys/queue.h>\n"
        "#include <stdio.h>\n"
        "struct proc_ldt {\n\tint ldt_refcnt;\n};\n"
        "/* a comment with a brace { in it */\n"
        "struct proc {\n"
        "\tunion {\n\t\tint\tpu_a;\n\t\tlong\tpu_b;\n\t} p_u;\t/* nested } */\n"
        "\tpid_t\t\tp_pid;\t\t/* (b) Process identifier. */\n"
        "\tchar\t\tp_comm[20];\n"
        "};\n"
        "typedef\t__vm_offset_t\tvm_offset_t;\n"
        "typedef void (*proc_hook_t)(struct proc *);\n"
        "typedef struct {\n\tint a;\n} anon_t;\n"
    ),
    "sys/sys/queue.h": "#define LIST_ENTRY(t) struct { struct t *le_next; }\n",
    "sys/amd64/include/proc.h": (
        "struct mdproc {\n\tstruct proc_ldt *md_ldt;\n};\n"
        "void\tcpu_thing(struct proc *p);\n"
    ),
    "sys/compat/linux/linux_proc.h": "struct proc {\n\tint fake_field;\n};\n",
    "sys/other/types.h": "typedef vm_offset_t not_the_alias_t;\n",
    "sys/sys/malloc.h": "void\t*malloc(unsigned long size, int flags);\n",
    "sys/kern/kern_malloc.c": (
        "void *\nmalloc(unsigned long size, int flags)\n{\n\treturn 0;\n}\n"
        "void\nmalloc_message(void)\n{\n}\n"
        "void\ncontigmalloc(void)\n{\n}\n"
    ),
    "include/stdio.h": "struct userland_only { int x; };\n",
}
for i in range(20):
    FILES[f"sys/dup/dup{i:02d}.h"] = f"#define DUP_SYM {i}\n"

tmp = tempfile.mkdtemp(prefix="resolve-test-")
for rel, text in FILES.items():
    p = os.path.join(tmp, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)

_saved_root = mod.SRC_ROOT
_saved_budget = mod._RESOLVE_WALK_BUDGET_SEC
mod.SRC_ROOT = tmp
mod._RESOLVE_WALK_BUDGET_SEC = 0.0


def resolve(sym, start_file=""):
    return mod.ResolveCDefinition().forward(symbol=sym, start_file=start_file)


try:
    print("1) struct lookup returns exactly the struct asked for")
    out = resolve("struct proc")
    check("finds the sys/sys/proc.h definition with path:line",
          "sys/sys/proc.h:7:" in out, out[:200])
    check("does not return prefix homonyms (proc_ldt)",
          "struct proc_ldt" not in out)
    check("does not return structs from a file whose PATH contains the name",
          "mdproc" not in out)
    check("canonical sys/sys definition listed before the compat homonym",
          out.find("sys/sys/proc.h") < out.find("sys/compat/linux"),
          "compat homonym should rank after sys/sys")

    print("\n2) the body is brace-balanced real source")
    check("nested union body survives (old regex stopped at first `}`)",
          "\t\tlong\tpu_b;" in out and "p_pid;" in out)
    check("field after the nested union is quoted verbatim",
          "\tpid_t\t\tp_pid;\t\t/* (b) Process identifier. */" in out)
    check("no last-word field summary like `fields: {`",
          "fields:" not in out)

    print("\n3) function lookups compare names exactly")
    out = resolve("malloc")
    names = [ln.split(" ", 1)[0] for ln in out.splitlines()[1:]]
    check("malloc_message is not returned for `malloc`",
          "malloc_message" not in out, out[:300])
    check("contigmalloc is not returned for `malloc`",
          "contigmalloc" not in out)
    defs = [ln for ln in out.splitlines() if ln.startswith("malloc ")]
    check("definition listed before the declaration",
          len(defs) == 2 and "declaration" not in defs[0]
          and "declaration" in defs[1], str(defs))

    print("\n4) more than 15 hits says so")
    out = resolve("DUP_SYM")
    check("+N more marker present", "+5 more" in out, out[-160:])
    check("still lists 15 entries",
          sum(ln.startswith("#define DUP_SYM") for ln in out.splitlines())
          == 15)

    print("\n5) typedef lookups find the alias definition")
    for query in ("typedef vm_offset_t", "vm_offset_t",
                  "typedef __vm_offset_t vm_offset_t"):
        out = resolve(query)
        check(f"{query!r} -> typedef line with path:line",
              "sys/sys/proc.h:" in out
              and "typedef\t__vm_offset_t\tvm_offset_t;" in out, out[:200])
        check(f"{query!r} does not mistake a use as the base type",
              "not_the_alias_t" not in out)
    out = resolve("typedef proc_hook_t")
    check("function-pointer typedef", "(*proc_hook_t)" in out, out[:200])
    out = resolve("typedef anon_t")
    check("typedef struct { ... } NAME;", "} anon_t;" in out
          and "int a;" in out, out[:200])

    print("\n6) kernel #include chains stay inside sys/")
    check("<stdio.h> from a sys/ file does not resolve to include/",
          mod._resolve_include_path("sys/sys/proc.h", "stdio.h", tmp) is None)
    check("<sys/queue.h> from a sys/ file still resolves",
          mod._resolve_include_path("sys/kern/kern_malloc.c",
                                    "sys/queue.h", tmp) == "sys/sys/queue.h")
    check("userland files may still use include/",
          mod._resolve_include_path("bin/ls/ls.c", "stdio.h", tmp)
          == "include/stdio.h")
finally:
    mod.SRC_ROOT = _saved_root
    mod._RESOLVE_WALK_BUDGET_SEC = _saved_budget

print("\n7) audited cases on the real tree")
if not HAVE_SRC:
    print("  [SKIP] no ~/freebsd-src")
else:
    mod.SRC_ROOT = SRC
    mod._RESOLVE_WALK_BUDGET_SEC = 0.0
    try:
        out = resolve("struct proc")
        check("struct proc -> sys/sys/proc.h:<line>",
              "sys/sys/proc.h:" in out and "struct proc {" in out,
              out.split("\n")[1][:80] if "\n" in out else out[:80])
        check("struct proc carries no prefix homonyms",
              "proc_ldt" not in out and "sigprocmask" not in out)
        check("long body ends with a read_freebsd_source continuation",
              "start_line=" in out)
        out = resolve("struct vm_page")
        check("struct vm_page quotes its nested plinks union",
              "} plinks;" in out and "dirty;" in out)
        out = resolve("typedef vm_offset_t")
        check("typedef vm_offset_t -> sys/sys/types.h",
              "sys/sys/types.h:" in out and "vm_offset_t;" in out,
              out[:120])
    finally:
        mod.SRC_ROOT = _saved_root
        mod._RESOLVE_WALK_BUDGET_SEC = _saved_budget

print()
if failures:
    print(f"{len(failures)} FAILURE(S): " + "; ".join(failures))
    sys.exit(1)
print("all checks passed")
