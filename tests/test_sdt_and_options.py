#!/usr/bin/env python3
"""DTrace-probe and kernel-option verifiers: real names must verify.

Both verifiers match draft claims against a cached grep corpus, and both
built a corpus that could not contain correct answers:

DTrace (`_verify_dtrace_probes`):
  a. D spells `-` where C spells `__`: `proc:::exec-success` is
     `SDT_PROBE_DEFINE1(proc, , , exec__success, ...)`. Every hyphenated
     probe -- most of the well-known ones -- was reported hallucinated.
  b. The corpus grep was `SDT_PROBE_DEFINE[0-9]?\\b`, which misses every
     `SDT_PROBE_DEFINEn_XLATE` (`tcp:::send`, `ip:::send`,
     `udp:::receive`, `tcp:::state-change`).
  c. `fbt`, `syscall`, `profile`, `pid<N>` (and `kinst`) are not SDT
     providers at all; their probes were always reported hallucinated.
  d. The probe name was matched anywhere inside the macro's parens, so
     `vfs:::namei` passed on the MODULE field of
     `SDT_PROBE_DEFINE4(vfs, namei, lookup, entry, ...)`.

Kernel options (`_verify_kernel_options`): the corpus line filter kept
only lines with a >= 4-char uppercase token, so the 3-letter options
DDB, GDB, ALQ, XDR (and KTR) in sys/conf/options were never in it.

Run: `python3 test_sdt_and_options.py`. Exits non-zero on failure.
Source-dependent groups auto-skip when ~/freebsd-src is absent.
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

SRC = os.path.expanduser("~/freebsd-src")
HAVE_SRC = os.path.isdir(os.path.join(SRC, "sys"))
failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


def dtrace(probes):
    mod._GREP_CORPUS_CACHE.clear()
    return set(mod._verify_dtrace_probes(list(probes), SRC))


# ---------------------------------------------------------------- 1
print("1) non-SDT providers are not checked against the SDT corpus")
# No tree needed: these return before any grep.
NON_SDT = [("fbt", "entry"), ("syscall", "return"), ("profile", "tick-1s"),
           ("pid", "entry"), ("pid4242", "return"), ("kinst", "0x1f")]
check("fbt/syscall/profile/pid/kinst are exempt",
      mod._verify_dtrace_probes(NON_SDT, "/nonexistent") == [])

if HAVE_SRC:
    # ------------------------------------------------------------ 2
    print()
    print("2) hyphenated and _XLATE probes verify")
    REAL = [("proc", "exec-success"), ("sched", "on-cpu"),
            ("tcp", "state-change"), ("tcp", "send"), ("ip", "send"),
            ("udp", "receive"), ("proc", "create"), ("vfs", "entry")]
    bad = dtrace(REAL)
    check("real SDT probes all verify", not bad, f"flagged {sorted(bad)}")

    # ------------------------------------------------------------ 3
    print()
    print("3) fabrications and field-position mistakes are still caught")
    FAKE = [("vfs", "namei"),          # module field, not the probe name
            ("vm", "page-fault"), ("sysinit", "entry"),
            ("tcp", "state-chang"), ("proc", "exec-sucess")]
    got = dtrace(FAKE)
    want = {f"{p}:::{n}" for p, n in FAKE}
    check("every fabricated probe flagged", got == want,
          f"flagged {sorted(got)}; expected {sorted(want)}")

    # ------------------------------------------------------------ 4
    print()
    print("4) 3-letter kernel options verify; fabrications do not")
    mod._GREP_CORPUS_CACHE.clear()
    miss = mod._verify_kernel_options(
        ["DDB", "GDB", "ALQ", "XDR", "INVARIANTS", "WITNESS"], SRC)
    check("DDB/GDB/ALQ/XDR found in sys/conf/options", miss == [],
          f"reported missing: {miss}")
    mod._GREP_CORPUS_CACHE.clear()
    fake = ["VERBOSE_FAILURE", "QQZ", "DEBUG_NOPE_XYZ"]
    miss = mod._verify_kernel_options(fake, SRC)
    check("fabricated options still flagged",
          sorted(miss) == sorted(fake), f"reported missing: {miss}")
else:
    print(f"  [SKIP] {SRC}/sys not present")

print()
if failures:
    print(f"FAILED: {len(failures)} check(s)")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("All checks passed.")
