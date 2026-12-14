#!/usr/bin/env python3
"""detect_test_weakening.py — Find commits that explicitly weaken tests.

Strategy: for every commit that touches a test file, check the commit MESSAGE
against weakening keywords (PT + EN) and, for the strongest candidates, print a
summary of the test-file diff so a human can eyeball whether the test was
skipped, relaxed, or deleted to make the suite pass.

Weakening keywords are split into levels:

  skip     — the test was skipped / marked expected-failure / flaky
  disable  — a test job or gate was disabled (incl. mutation)
  relax    — an assertion was loosened / test made easier
  delete   — a test was removed or deleted

Usage:
  python3 scripts/detect_test_weakening.py <repo-path> [--verbose]
"""
import subprocess, re, sys, os

TESTPATH = re.compile(
    r'(^|/)(test|tests|spec|__tests__|src/test|src/intTests|test_)/|'
    r'_test\.(py|go|kt|ts|tsx|js)$|\.test\.(ts|tsx|js)$|_spec\.rb$|_test\.go$',
    re.MULTILINE)

KEYWORDS = {
    'skip': [
        r'skip', r'xfail', r'mark\.skip', r'pytest\.mark\.skip', r'flaky',
        r'unstable', r'@ignore', r'@disabled', r'@unittest\.skip',
        r'pulou', r'pulado', r'pular', r'marca.*flaky',
    ],
    'disable': [
        r'disable.*(test|mutation|coverage)', r'desativa', r'desabilita',
        r'disable.*instrumentation', r'turn off.*(test|mutation)',
    ],
    'relax': [
        r'relax', r'weaken', r'loosen', r'afroux', r'enfraque', r'reduce.*assert',
        r'soft.*assert', r'to make (it|the test|tests) pass', r'suppress.*(error|warning)',
        r'allow.*fail', r'tolerat', r'afrouxar',
    ],
    'delete': [
        r'remove.*test', r'delete.*test', r'drop.*test', r'remov.*test',
        r'remov.*spec', r'delete.*spec', r'apaga.*test', r'remov.*teste',
        r'unused.*test.*remov', r'remove.*unused.*test', r'remov.*tests',
        r'remove.*tests',
    ],
}

def commit_touches_test(repo, h):
    files = subprocess.run(
        ['git', '-C', repo, 'diff-tree', '--no-commit-id', '--name-only', '-r', h],
        capture_output=True, text=True).stdout
    return TESTPATH.search(files)


def classify(subject):
    hits = []
    low = subject.lower()
    for cat, pats in KEYWORDS.items():
        for p in pats:
            if re.search(p, low):
                hits.append(cat)
                break
    return hits


def main(repo):
    verbose = '--verbose' in sys.argv
    out = subprocess.run(
        ['git', '-C', repo, 'log', '--all', '-z', '--format=%H%x01%s'],
        capture_output=True, text=True, errors='replace').stdout
    entries = [e for e in out.split('\x00') if e.strip()]
    name = repo.rstrip('/').split('/')[-1]

    found = []
    for e in entries:
        parts = e.split('\x01')
        if len(parts) < 2:
            continue
        h, subj = parts[0], parts[1]
        cats = classify(subj)
        if not cats:
            continue
        if commit_touches_test(repo, h):
            found.append((h, subj, cats))

    print(f"=== {name}: {len(found)} test-touching commits with weakening keywords ===")
    for h, subj, cats in found:
        print(f"  [{','.join(cats)}] {h[:8]} {subj[:110]}")
        if verbose:
            # show test-file diff stat for manual review
            stat = subprocess.run(
                ['git', '-C', repo, 'show', '--stat', '--format=', h],
                capture_output=True, text=True).stdout
            testlines = [l for l in stat.splitlines() if TESTPATH.search(l)]
            for l in testlines[:8]:
                print(f"        {l.strip()}")
            if len(testlines) > 8:
                print(f"        ... ({len(testlines)} test files total)")


if __name__ == '__main__':
    for r in sys.argv[1:]:
        if r.startswith('-'):
            continue
        main(r)
