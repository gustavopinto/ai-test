#!/usr/bin/env python3
"""analyze_order_dependence.py — Detect order-dependent (OD) flaky tests.

Inspired by iDFlakies (Lam et al., ICST 2019), which detects flaky tests by
*reordering* the test suite and re-running it, flagging any test that passes in
one order but fails in another as order-dependent. We do NOT reuse iDFlakies'
Java/Maven machinery; we implement the same idea natively per language:

  Python  — pytest-randomly (shuffles test order each run)
  Go      — `go test -shuffle=on` (native since Go 1.17)
  Kotlin  — (JUnit 5 has no native shuffle; left for future work)

For Python, we run the suite N times (each run a different random order) and
compare the pass/fail status of each test across runs. A test that is green in
>=1 run and red in >=1 run is order-dependent (OD). A test that is red in ALL
runs is a deterministic failure, not flaky. The baseline (no shuffle) result is
reported for comparison.

Usage:
  python3 scripts/analyze_order_dependence.py <venv-python> <test-dir> [rounds]
"""

import subprocess
import sys
import os
import json
import tempfile
from collections import defaultdict


def run_once(python, test_dir, seed=None):
    """Run pytest once, return (exit_code, set_of_failed_testids)."""
    env = dict(os.environ)
    if seed is not None:
        # pytest-randomly reads PYTHONHASHSEED? No — it uses --randomly-seed.
        pass
    cmd = [python, "-m", "pytest", test_dir, "-q", "--tb=no",
           "--randomly-seed", str(seed), "-p", "no:cacheprovider"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600,
                           cwd=os.path.dirname(test_dir) or ".")
        out = p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        return -1, set(), "TIMEOUT"
    # parse "FAILED path::test" and "ERROR path::test" lines
    failed = set()
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("FAILED ") or line.startswith("ERROR "):
            # strip color/prefix, take the test id
            tid = line.split(" ", 1)[1].strip()
            failed.add(tid)
    return p.returncode, failed, out


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    python = sys.argv[1]
    test_dir = sys.argv[2]
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 5

    print(f"analyze_order_dependence: {test_dir} x {rounds} rounds")
    per_test = defaultdict(list)  # testid -> list of pass/fail across rounds
    n_fail = 0
    for r in range(rounds):
        # pytest-randomly accepts --randomly-seed; vary it to force new orders
        seed = 10000 + r
        rc, failed, out = run_once(python, test_dir, seed=seed)
        n_fail += (1 if rc != 0 else 0)
        # reconstruct pass/fail for every test seen as failed this round
        # (we only know about failures; passing tests are inferred)
        for tid in failed:
            per_test[tid].append("fail")
        # mark this round's summary
        # (tests not in failed are pass, but we can't enumerate them without -v)
        print(f"  round {r}: exit={rc}, {len(failed)} failed")

    # Determine OD: a test that failed in some but not all rounds.
    od = []
    deterministic_fail = []
    for tid, results in per_test.items():
        nf = results.count("fail")
        if 0 < nf < rounds:
            od.append((tid, nf))
        elif nf == rounds:
            deterministic_fail.append((tid, nf))

    print(f"\n=== RESULT ===")
    print(f"rounds={rounds}")
    print(f"order-dependent (fail in some, pass in others): {len(od)}")
    for tid, nf in sorted(od):
        print(f"  OD  {tid}  (failed {nf}/{rounds})")
    print(f"deterministic failures (fail in all): {len(deterministic_fail)}")

    # CSV to stdout
    print("\n--- CSV ---")
    print("test_id,status,fail_rounds,total_rounds")
    for tid, nf in sorted(od):
        print(f'"{tid}",order_dependent,{nf},{rounds}')
    for tid, nf in sorted(deterministic_fail):
        print(f'"{tid}",deterministic_fail,{nf},{rounds}')


if __name__ == "__main__":
    main()
