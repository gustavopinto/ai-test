#!/usr/bin/env python3
"""author_weakening.py — Cross-reference test-weakening commits with AI authorship.

Reports, per repo, how many test-touching commits carrying a skip/delete/weaken/
relax signal were co-authored by an AI (Co-Authored-By trailer) vs human-only.
Causal evidence for RQ3: does the *agent* weaken tests?

Usage: python3 scripts/author_weakening.py <repo-path> [...]
"""
import subprocess, re, sys

WEAKEN = re.compile(r'skip|xfail|pending|flaky|@ignore|@disabled|mark\.skip', re.I)
DELETE = re.compile(r'remove.*test|delete.*test|drop.*test', re.I)
RELAX = re.compile(r'weaken|relax|loosen', re.I)
FIX = re.compile(r'fix.*test|adjust.*test|update.*test|corrig.*test', re.I)
TESTPATH = re.compile(r'(^|/)(test|tests|spec|__tests__|src/test|src/intTests|test_)/|_test\.|\.test\.|_spec\.|\.spec\.')

def run(repo):
    out = subprocess.run(
        ['git', '-C', repo, 'log', '--all', '-z', '--format=%H%x01%s%x01%B'],
        capture_output=True, text=True, errors='replace').stdout
    entries = out.split('\x00')  # commits separated by NUL
    n_coauth = n_weaken = n_weaken_coauth = n_fix = n_fix_coauth = 0
    for e in entries:
        if not e.strip():
            continue
        parts = e.split('\x01')
        if len(parts) < 3:
            continue
        h, subj, body = parts[0], parts[1], parts[2]
        files = subprocess.run(
            ['git', '-C', repo, 'diff-tree', '--no-commit-id', '--name-only', '-r', h],
            capture_output=True, text=True).stdout
        if not TESTPATH.search(files):
            continue
        coauth = 'co-authored-by' in body.lower()
        if coauth:
            n_coauth += 1
        if WEAKEN.search(subj) or DELETE.search(subj) or RELAX.search(subj):
            n_weaken += 1
            if coauth:
                n_weaken_coauth += 1
        if FIX.search(subj):
            n_fix += 1
            if coauth:
                n_fix_coauth += 1
    name = repo.rstrip('/').split('/')[-1]
    print(f"{name}: coauth={n_coauth} | weaken={n_weaken} (coauth={n_weaken_coauth}) | fix_test={n_fix} (coauth={n_fix_coauth})")

for r in sys.argv[1:]:
    run(r)
