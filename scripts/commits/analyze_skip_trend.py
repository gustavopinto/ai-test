#!/usr/bin/env python3
"""analyze_skip_trend.py — Historical trend of skip/xfail markers per project.

Answers the "does skip grow over time?" question (RQ5.3 in the original notes,
RQ3 in the paper). For a Python repository, we walk the git history from oldest
to newest, and at each commit that touches a test file we count the number of
skip/xfail markers currently present in the test tree. The output is a
time-ordered series: date, commit, skip+xfail count.

Rationale: a *growing* skip count over time is a weakening signal (the suite
accumulates disabled tests); a flat or falling count supports the paper's
negative result ("no progressive weakening").

Usage:
  python3 scripts/analyze_skip_trend.py <repo-path> <test-dir-relpath> [max-commits]

The test-dir is the repo-relative path to the test root (e.g. "tests",
"server/tests", "test/unit").
"""

import subprocess
import sys
import os
import re
from collections import OrderedDict

SKIP_RE = re.compile(
    r'@pytest\.mark\.(?:skipif|skip)\b'
    r'|@pytest\.mark\.xfail\b'
    r'|pytest\.mark\.(?:skipif|skip)\b'
    r'|pytest\.mark\.xfail\b'
    r'|pytest\.(?:skip|xfail)\s*\('
    r'|@unittest\.skip\b'
    r'|unittest\.skip\b'
)

def count_markers(repo, testdir, commit):
    """Count skip/xfail markers in test files at a given commit."""
    out = subprocess.run(
        ['git', 'ls-tree', '-r', '--name-only', commit, '--', testdir],
        cwd=repo, capture_output=True, text=True
    ).stdout
    total = 0
    for f in out.splitlines():
        if not f.endswith('.py'):
            continue
        try:
            blob = subprocess.run(
                ['git', 'show', f'{commit}:{f}'],
                cwd=repo, capture_output=True, text=True, timeout=5
            ).stdout
        except Exception:
            continue
        total += len(SKIP_RE.findall(blob))
    return total


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    repo = sys.argv[1]
    testdir = sys.argv[2]
    maxcommits = int(sys.argv[3]) if len(sys.argv) > 3 else 300

    # list commits touching testdir, oldest first
    log = subprocess.run(
        ['git', 'log', '--reverse', '--format=%H %ad', '--date=short', '--', testdir],
        cwd=repo, capture_output=True, text=True
    ).stdout.strip().splitlines()

    if maxcommits:
        log = log[-maxcommits:]

    name = os.path.basename(repo.rstrip('/'))
    print(f"project={name} testdir={testdir} commits={len(log)}")

    rows = []
    prev = None
    for line in log:
        parts = line.split(' ', 1)
        if len(parts) != 2:
            continue
        sha, date = parts
        cnt = count_markers(repo, testdir, sha)
        # sample: report only when count changes, to keep the series readable
        if cnt != prev:
            rows.append((date, sha[:7], cnt))
            prev = cnt

    print("date,commit,skip_xfail_markers")
    for date, sha, cnt in rows:
        print(f"{date},{sha},{cnt}")

    # simple trend summary
    if len(rows) >= 2:
        first = rows[0][2]
        last = rows[-1][2]
        print(f"\n# first={first} last={last} delta={last-first}")
        if last > first:
            print("# TREND: skip count GREW over time")
        elif last < first:
            print("# TREND: skip count FELL over time")
        else:
            print("# TREND: skip count FLAT")


if __name__ == '__main__':
    main()
