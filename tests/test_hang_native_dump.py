#!/usr/bin/env python3
"""Tests for the hang detector's native (GIL-free) dump path.

CPython's `_sre` holds the GIL for the whole of a match, so during a
catastrophic-backtracking regex -- the 6.8-hour hang the detector was
built for -- the Python watchdog thread never runs and cannot dump. The
fix arms `faulthandler.dump_traceback_later()`, whose timer thread needs
no GIL, from every watchdog tick (`_arm_native_dump`).

  1. Timer arithmetic: fires _HANG_NATIVE_MARGIN_SEC past the Python
     dump's deadline, measured from the last beat; never negative.
  2. The margin covers one watchdog tick plus the endpoint probe, so a
     watchdog that is merely busy probing re-arms before the timer fires.
  3. End to end, in a subprocess: the main thread is stuck in a C-level
     regex, the watchdog thread is starved, and the stack still lands on
     the detector's stream (stdout), naming the stuck frame.
  4. Same subprocess setup with the Python watchdog's own dump only
     (native timer NOT armed): nothing is printed during the regex. This
     is the starvation the native path exists for; if it ever starts
     passing, CPython changed and the native path may be redundant.

Run: `python3 test_hang_native_dump.py`. Exits non-zero on any failure.
"""
import importlib.util
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GEN = os.path.join(REPO, "generate-doc.py")
spec = importlib.util.spec_from_file_location("gendoc", GEN)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

failures = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if detail and not ok:
        print(f"         {detail}")
    if not ok:
        failures.append(label)


print("1) timer arithmetic")
armed = []


class FakeFH:
    @staticmethod
    def dump_traceback_later(timeout, repeat=False, file=None, exit=False):
        armed.append((timeout, repeat, file))

    @staticmethod
    def cancel_dump_traceback_later():
        armed.append("cancel")


real_fh = mod.faulthandler
mod.faulthandler = FakeFH
mod._HANG_DUMP_AFTER_SEC = 1800.0
mod._arm_native_dump(0.0)
mod._arm_native_dump(1000.0)
mod._arm_native_dump(5000.0)
mod.faulthandler = real_fh
m = mod._HANG_NATIVE_MARGIN_SEC
check("fresh beat: threshold + margin", armed[0][0] == 1800.0 + m, f"{armed}")
check("1000s quiet: remaining + margin", armed[1][0] == 800.0 + m, f"{armed}")
check("past threshold: margin only, never negative",
      armed[2][0] == m, f"{armed}")
check("one-shot, written to the detector's stream (stdout)",
      all(a[1] is False and a[2] is sys.stdout for a in armed), f"{armed}")

print()
print("2) margin covers a tick plus the endpoint probe")
probe_worst = mod._DECODE_PROBE_GAP_SEC + 2 * 5  # two 5s urlopen timeouts
check("margin > 15s tick + worst-case probe",
      m > 15 + probe_worst, f"margin={m}, needed>{15 + probe_worst}")

# The child: load the module, shrink the timings, start the stuck regex.
CHILD = r'''
import importlib.util, re, sys, threading, time
spec = importlib.util.spec_from_file_location("gendoc", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod._HANG_DUMP_AFTER_SEC = 0.5
mod._HANG_NATIVE_MARGIN_SEC = 0.5
if sys.argv[2] == "native":
    mod._arm_native_dump(0.0)
else:
    # Python-only: a thread that would print as soon as it gets the GIL.
    def py_watch():
        time.sleep(1.0)
        print(f"PYTHON-WATCHDOG-RAN {time.monotonic():.3f}", flush=True)
    threading.Thread(target=py_watch, daemon=True).start()

def stuck_in_regex():
    # Exponential backtracking: several seconds inside _sre, GIL held.
    re.match(r"(a+)+$", "a" * 26 + "b")

t0 = time.monotonic()
stuck_in_regex()
t1 = time.monotonic()
print(f"REGEX-DONE {t1 - t0:.1f}s {t1:.3f}", flush=True)
'''


def run_child(arg):
    return subprocess.run([sys.executable, "-c", CHILD, GEN, arg],
                          capture_output=True, text=True, timeout=300)


print()
print("3) native timer dumps while the GIL is held by a regex")
p = run_child("native")
out = p.stdout
dur = out.split("REGEX-DONE ")[-1].split()[0] if "REGEX-DONE" in out else "?"
check("child finished the regex", "REGEX-DONE" in out, p.stderr[-500:])
check("the regex ran long enough to matter (>2s)",
      dur != "?" and float(dur.rstrip("s")) > 2.0, f"regex took {dur}")
dump_at = out.find("stuck_in_regex")
check("stack dump on stdout names the stuck frame", dump_at != -1,
      f"stdout={out[-800:]!r}")
check("dump printed BEFORE the regex finished",
      dump_at != -1 and dump_at < out.find("REGEX-DONE"))

print()
print("4) without it, a Python thread is starved for the whole match")
p = run_child("python")
out = p.stdout
# Compare clocks, not line order: the starved thread grabs the GIL the
# instant the match returns, so it can print before REGEX-DONE does.
try:
    ran = float(out.split("PYTHON-WATCHDOG-RAN ")[1].split()[0])
    done = float(out.split("REGEX-DONE ")[1].split()[1])
    ok = ran >= done - 0.05
except (IndexError, ValueError):
    ok = False
check("Python watchdog thread only ran once the regex had finished", ok,
      f"stdout={out!r}")

print()
if failures:
    print(f"{len(failures)} FAILURE(S): {', '.join(failures)}")
    sys.exit(1)
print("all native-dump tests passed")
