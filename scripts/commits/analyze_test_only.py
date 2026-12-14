#!/usr/bin/env python3
"""analyze_test_only.py — Classify test-only commits by net line change.

For each commit that touches test files but no source files, classify its
nature from the net change in test lines (added - removed):

  additive  — net positive (grows the test suite)
  reductive — net negative (shrinks the test suite; a candidate for weakening)
  corrective— net zero and an edit keyword (fix/adjust/update/refactor/revert)
  other     — net zero with no edit keyword

Usage: python3 scripts/analyze_test_only.py <repo-path>...
"""
import subprocess, re, sys

TESTPATH = re.compile(r'(^|/)(test|tests|spec|__tests__|src/test|src/intTests|test_)/|_test\.|\.test\.|_spec\.', re.MULTILINE)
CODEEXT = re.compile(r'\.(py|go|kt|tsx?|js|rb)$')
CORRECT = re.compile(r'\b(fix|adjust|correct|update|refactor|improve|revert)\w*', re.I)

def is_test_file(f):
    return bool(TESTPATH.search(f))

def classify(added, removed, subject):
    if added > removed:
        return 'additive'
    if removed > added:
        return 'reductive'
    if CORRECT.search(subject):
        return 'corrective'
    return 'other'

def main(repo):
    out = subprocess.run(['git','-C',repo,'log','--all','-z','--format=%H%x01%s'],
                         capture_output=True, text=True, errors='replace').stdout
    entries = [e for e in out.split('\x00') if e.strip()]
    name = repo.rstrip('/').split('/')[-1]
    counts = {'additive':0,'corrective':0,'reductive':0,'other':0}
    examples = {'additive':[],'corrective':[],'reductive':[],'other':[]}
    for e in entries:
        parts = e.split('\x01')
        if len(parts) < 2:
            continue
        h, subj = parts[0], parts[1]
        st = subprocess.run(['git','-C',repo,'show','--numstat','--format=',h],
                            capture_output=True, text=True).stdout
        added = removed = 0
        has_test = has_code = False
        for line in st.splitlines():
            m = line.split('\t')
            if len(m) < 3:
                continue
            a, r, f = m[0], m[1], m[2]
            if a == '-': a = 0
            if r == '-': r = 0
            a, r = int(a), int(r)
            if is_test_file(f):
                has_test = True
                added += a; removed += r
            elif CODEEXT.search(f):
                has_code = True
        if not has_test or has_code:
            continue  # not test-only
        c = classify(added, removed, subj)
        counts[c] += 1
        if len(examples[c]) < 4:
            examples[c].append(f"{subj[:60]} (+{added}/-{removed})")
    tot = sum(counts.values())
    print(f"=== {name}: {tot} test-only commits ===")
    for c in ('additive','corrective','reductive','other'):
        pct = 100*counts[c]/tot if tot else 0
        print(f"  {c:10s}: {counts[c]:3d}  ({pct:.0f}%)")
    for c in ('additive','corrective','reductive'):
        for x in examples[c]:
            print(f"    [{c}] {x}")

if __name__ == '__main__':
    for r in sys.argv[1:]:
        if r.startswith('-'):
            continue
        main(r)
