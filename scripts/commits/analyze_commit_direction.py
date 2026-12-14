#!/usr/bin/env python3
"""analyze_commit_direction.py — Do test commits also touch code? (AST-free, git).

For each commit that touches a test file, classify it as:
  test-only      — touches only test files (no source file)
  test-plus-code — touches test files AND source files

This answers "do tests evolve together with the code, or move on their own?".
A high test-plus-code ratio means tests are maintained alongside refactors
(legitimate); a high test-only ratio would warrant inspecting for test-only
tweaks (potential weakening).

Usage: python3 scripts/analyze_commit_direction.py <repo-path>...
"""
import subprocess, re, sys

TESTPATH = re.compile(r'(^|/)(test|tests|spec|__tests__|src/test|src/intTests|test_)/', re.MULTILINE)
CODEEXT = re.compile(r'\.(py|go|kt|tsx?|js|rb)$')


def main(repo):
    out = subprocess.run(
        ['git', '-C', repo, 'log', '--all', '-z', '--format=%H'],
        capture_output=True, text=True, errors='replace').stdout
    commits = [e for e in out.split('\x00') if e.strip()]
    test_only = 0
    test_plus_code = 0
    for h in commits:
        files = subprocess.run(
            ['git', '-C', repo, 'diff-tree', '--no-commit-id', '--name-only', '-r', h],
            capture_output=True, text=True).stdout
        has_test = bool(TESTPATH.search(files))
        code_lines = [l for l in files.splitlines()
                      if CODEEXT.search(l) and not TESTPATH.search(l)]
        if has_test:
            if code_lines:
                test_plus_code += 1
            else:
                test_only += 1
    tot = test_only + test_plus_code
    name = repo.rstrip('/').split('/')[-1]
    if tot:
        print(f"{name}: test_only={test_only}, test_plus_code={test_plus_code} "
              f"({test_only/tot*100:.0f}% test-only)")
    else:
        print(f"{name}: 0")


if __name__ == '__main__':
    for r in sys.argv[1:]:
        main(r)
