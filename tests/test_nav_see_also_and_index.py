#!/usr/bin/env python3
"""See Also injection, CHAPTER_INDEX.md links, and the runner locks.

Bugs pinned here (all found by a 2026-12-06 audit):

  1. `_add_see_also_links` stripped ANY `- [x](chapter.md)` line, so a
     writer-authored link to another chapter with a description was
     deleted on the next nav run. Only the bare `- [Title](path)` it emits
     itself may be stripped; legacy wrong-depth copies still are.
  2. Links were inserted at a fixed offset after "## See Also", which
     split `## See Also and Further Reading` in two. And the blank line
     between links and the writer's content must not grow per run: a
     nav rebuild run twice is byte-identical.
  3. CHAPTER_INDEX.md is written to the repo but linked chapters by their
     SRC_ROOT-relative path, so every link was dead. Its glossary indexed
     English ("struct and", "struct is") instead of Glossary entries.
  4. Two runners share SRC_ROOT: build_navigation must not write back a
     README that another runner rewrote after it was read.
  5. `_shared_lock` is exclusive across processes.
  6. `--nav-only` / `--index` run without BOOKS_DIR and without touching
     the corpus phases (they used to run Phase 1/1b/2 first).

Run: `python3 test_nav_see_also_and_index.py`. Exits non-zero on failure.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time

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


TITLE_MAP = {
    "Kernel Core": "sys/README.md",
    "Locking": "sys/kern/README_locking.md",
    "VM": "sys/vm/README.md",
}
RELS = {"Locking": ["Kernel Core", "VM"]}
CUR = "sys/kern/README_locking.md"


def see_also(text):
    return mod._add_see_also_links(text, "Locking", TITLE_MAP, CUR, RELS)


# ---- 1. writer lines with descriptions survive -------------------------
print("1. only bare auto-generated lines are stripped")
doc = (
    "# Locking\n\n"
    "## See Also\n"
    "- [Kernel Core](../README.md) — explains the boot handoff\n"
    "- [VM](../../../sys/vm/README.md)\n"          # legacy wrong depth
    "- [Virtual memory](../vm/README.md)\n"        # writer's own title
    "- `sys/kern/kern_mutex.c`\n"
)
out = see_also(doc)
check("described writer link kept",
      "- [Kernel Core](../README.md) — explains the boot handoff" in out, out)
check("legacy wrong-depth bare link stripped",
      "../../../sys/vm/README.md" not in out, out)
check("bare link with a non-chapter title kept (writer's)",
      "- [Virtual memory](../vm/README.md)" in out, out)
check("fresh links inserted once each",
      out.count("- [Kernel Core](../README.md)\n") == 1
      and out.count("- [VM](../vm/README.md)\n") == 1, out)
check("second run identical", see_also(out) == out, see_also(out))

# ---- 2. heading with trailing words; idempotence ------------------------
print("2. heading split and blank-line accumulation")
doc = (
    "# Locking\n\n"
    "## See Also and Further Reading\n\n"
    "- `sys/kern/kern_mutex.c`\n\n"
    "## Glossary\n\n**Mutex** — a lock.\n"
)
out = see_also(doc)
check("heading kept intact",
      "\n## See Also and Further Reading\n- [Kernel Core]" in out, out)
check("one blank line between links and writer content",
      "- [VM](../vm/README.md)\n\n- `sys/kern/kern_mutex.c`\n\n## Glossary"
      in out, out)
again = out
for _ in range(3):
    again = see_also(again)
check("three more runs byte-identical", again == out, again)

doc = "# Locking\n\n## See Also\n\n## Next\n"
out = see_also(doc)
check("empty section: links then one blank before next heading",
      out.endswith("## See Also\n- [Kernel Core](../README.md)\n"
                   "- [VM](../vm/README.md)\n\n## Next\n"), repr(out))
check("empty section idempotent", see_also(out) == out, repr(see_also(out)))

doc = "# Locking\n\n## See Also\n- `x.c`\n"
out = see_also(doc)
check("EOF section idempotent", see_also(out) == out, repr(see_also(out)))
nothing = "# Locking\n\n## See Also\n\n- `x.c`\n"
check("no related, nothing stripped: untouched",
      mod._add_see_also_links(nothing, "Locking", TITLE_MAP, CUR, {})
      == nothing)

# Whole build_navigation twice, real temp tree.
CHAPTERS = [
    {"title": t, "output_file": f, "related": [x for x in TITLE_MAP if x != t]}
    for t, f in TITLE_MAP.items()
]
root = tempfile.mkdtemp(prefix="nav-idem-")
saved_root = mod.SRC_ROOT
mod.SRC_ROOT = root


def write(rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(rel):
    with open(os.path.join(root, rel)) as f:
        return f.read()


try:
    for t, f in TITLE_MAP.items():
        write(f, f"# {t}\n\n## Quick Summary\n\nAbout {t}.\n\n"
                 f"## Deep Dive\n\nDetails.\n\n"
                 f"## See Also and Further Reading\n\n- `sys/sys/proc.h`\n\n"
                 f"## Glossary\n\n**Term {t[0]}x** — defined here.\n")
    mod.build_navigation(CHAPTERS)
    first = {f: read(f) for f in TITLE_MAP.values()}
    mod.build_navigation(CHAPTERS)
    second = {f: read(f) for f in TITLE_MAP.values()}
    check("build_navigation twice is byte-identical", first == second,
          [f for f in first if first[f] != second[f]])

    # ---- 4. a README rewritten mid-rebuild is not reverted -------------
    print("4. concurrent chapter write is not overwritten")
    real_linker = mod._link_glossary_first_use
    fresh = "# VM\n\nFRESH BODY from the other runner.\n"

    def racing_linker(content, output_file, idx):
        if output_file == "sys/vm/README.md":
            time.sleep(0.01)
            mod._atomic_write(os.path.join(root, output_file), fresh)
        return real_linker(content, output_file, idx)

    mod._link_glossary_first_use = racing_linker
    try:
        updated = mod.build_navigation(CHAPTERS)
    finally:
        mod._link_glossary_first_use = real_linker
    check("racing README keeps the other runner's body",
          read("sys/vm/README.md") == fresh, read("sys/vm/README.md"))
    check("racing README dropped from the returned map",
          "sys/vm/README.md" not in updated)
    check("other READMEs still written",
          read("sys/README.md") == second["sys/README.md"])

    # ---- 3. CHAPTER_INDEX.md links resolve from where it is written -----
    print("3. CHAPTER_INDEX.md")
    write("sys/vm/README.md", first["sys/vm/README.md"])
    os.remove(os.path.join(root, "sys/kern/README_locking.md"))
    write("sys/README.md",
          "# Kernel Core\n\n## Quick Summary\n\nThe struct and the struct "
          "is a struct that matters.\n\n## Glossary\n\n"
          "- **Giant** — the old global lock.\n")
    outdir = tempfile.mkdtemp(prefix="idx-out-")
    try:
        path = mod.build_chapter_index(CHAPTERS, root, outdir)
        with open(path) as f:
            idx = f.read()
        import re
        targets = re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", idx)
        dead = [t for t in targets
                if not os.path.exists(os.path.join(outdir, t))]
        check("index has links", len(targets) >= 3, idx)
        check("every index link resolves from the index location",
              not dead, dead)
        check("missing chapter is not linked",
              "README_locking.md" not in idx, idx)
        gl = idx.split("## Glossary", 1)[1]
        check("glossary lists Glossary entries", "**Giant**" in gl, gl)
        check("glossary has no English words after 'struct'",
              not any(f"**{w}**" in gl for w in ("and", "is", "that")), gl)
        check("glossary links point at the Glossary anchor",
              "README.md#glossary)" in gl, gl)
    finally:
        shutil.rmtree(outdir, ignore_errors=True)
finally:
    mod.SRC_ROOT = saved_root
    shutil.rmtree(root, ignore_errors=True)

# ---- 5. _shared_lock excludes another process --------------------------
print("5. _shared_lock")
idxdir = tempfile.mkdtemp(prefix="lock-")
saved_index = mod.INDEX_DIR
mod.INDEX_DIR = mod.Path(idxdir)
try:
    lockpath = os.path.join(idxdir, "corpus.lock")
    probe = (
        "import fcntl,os,sys\n"
        "fd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\n"
        "try:\n fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
        "except BlockingIOError:\n sys.exit(3)\n"
    )
    with mod._shared_lock("corpus"):
        rc = subprocess.run([sys.executable, "-c", probe, lockpath]).returncode
        check("another process cannot take the lock while held", rc == 3,
              f"rc={rc}")
    rc = subprocess.run([sys.executable, "-c", probe, lockpath]).returncode
    check("lock released on exit", rc == 0, f"rc={rc}")

    # ---- 6. --nav-only / --index skip the corpus phases -----------------
    print("6. main() dispatches --nav-only and --index before Phase 1")
    calls = []
    saved = {n: getattr(mod, n) for n in (
        "install_hang_detector", "load_chapters", "build_navigation",
        "build_chapter_index", "build_book_corpus", "BOOKS_DIR", "SRC_ROOT")}
    saved_argv = sys.argv
    try:
        mod.install_hang_detector = lambda: None
        mod.load_chapters = lambda: []
        mod.build_navigation = lambda ch: calls.append("nav")
        mod.build_chapter_index = lambda *a: calls.append("index")
        mod.build_book_corpus = lambda *a, **k: calls.append("corpus")
        mod.BOOKS_DIR = os.path.join(idxdir, "no-such-books-dir")
        mod.SRC_ROOT = idxdir
        for flag, want in (("--nav-only", "nav"), ("--index", "index")):
            calls.clear()
            sys.argv = ["generate-doc.py", flag]
            try:
                mod.main()
                exited = None
            except SystemExit as e:
                exited = e.code
            check(f"{flag}: ran {want} without BOOKS_DIR or corpus",
                  calls == [want] and exited is None,
                  f"calls={calls} exit={exited}")
    finally:
        sys.argv = saved_argv
        for n, v in saved.items():
            setattr(mod, n, v)
finally:
    mod.INDEX_DIR = saved_index
    shutil.rmtree(idxdir, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1)
print("\nall passed")
