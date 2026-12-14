#!/usr/bin/env python3
"""analyze_edge_flakiness.py — Edge-case coverage and flakiness potential (AST).

Two orthogonal test-quality dimensions, following Jhanglani et al. (2026)
"Beyond Test Presence": they evaluate agent-generated tests on (a) assertion
strength, (b) edge-case coverage, and (c) flakiness potential. We already
measure (a) in classify_tests.py; this script measures (b) and (c).

Edge-case coverage (b): a test that exercises a *boundary/empty/null/negative*
input, or asserts against such a value, is exercising an edge case. We detect
the literals None, [], {}, '', 0, -1, "", and boundary ranges (range(0), len==0,
== 0, empty collection constructors). Tests with none of these are
happy-path-only.

Flakiness potential (c): a test is flaky-prone if it depends on wall-clock time
(sleep, time.time, datetime.now), randomness (random.*, uuid, hash), or
non-deterministic I/O (network clients, file system races). Following the
paper's finding that agent tests flake mostly via file I/O and non-determinism.

Usage: python3 scripts/analyze_edge_flakiness.py <test-dir>...
"""
import ast, sys, os, re

EDGE_PATTERNS = [
    'None', '[]', '{}', "''", '""', 'empty', '0', '-1', 'False', 'True',
    'is None', 'is not None', 'len(', '== 0', '== None', '== []', '== {}',
]

FLAKY_PATTERNS = [
    'sleep(', 'time.time', 'time.sleep', 'datetime.now', 'datetime.utcnow',
    'random.', 'uuid4', 'uuid.', 'hash(', 'threading', 'asyncio.sleep',
    'monotonic', 'requests.', 'httpx.', 'aiohttp', 'socket', 'subprocess',
    'file.tell', 'os.path.exists', 'open(', 'tmpfile', 'tempfile',
]

def is_test_func(node):
    return (isinstance(node, ast.FunctionDef) and node.name.startswith('test_'))

def iter_tests(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name.startswith('Test'):
            for sub in node.body:
                if is_test_func(sub):
                    yield sub
        elif is_test_func(node):
            yield node

def analyze(root):
    total = 0; edge = 0; flaky = 0
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.venv', 'node_modules', '.git')]
        for fn in files:
            if not (fn.startswith('test_') and fn.endswith('.py')):
                continue
            try:
                src = open(os.path.join(dp, fn)).read()
                tree = ast.parse(src)
            except Exception:
                continue
            for fn_node in iter_tests(tree):
                seg = ast.get_source_segment(src, fn_node) or ''
                total += 1
                if any(p in seg for p in EDGE_PATTERNS):
                    edge += 1
                if any(p in seg for p in FLAKY_PATTERNS):
                    flaky += 1
    name = os.path.basename(root.rstrip('/'))
    print(f"{name}: total={total}")
    print(f"  edge-case: {edge} ({edge/total*100:.1f}%)" if total else "  edge-case: 0")
    print(f"  flaky-prone: {flaky} ({flaky/total*100:.1f}%)" if total else "  flaky-prone: 0")

if __name__ == '__main__':
    for r in sys.argv[1:]:
        analyze(r)
