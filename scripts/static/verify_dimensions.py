#!/usr/bin/env python3
"""verify_dimensions.py — Five static verification dimensions, AST-based.

Complements classify_tests.py. That script buckets each test *function* by its
strongest assertion (strong/weak/mock-only/trivial/assertless). This script
measures five *additional* dimensions that refine "does this test verify
behavior", each chosen because it pairs a cheap static signal with a dynamic
mutation result already measured in the paper:

  D1  state_field    — does the assertion inspect a *field/attribute of the
                        result*, or only the object's truthiness/presence?
                        (Molina et al. "state field coverage": oracle-about-state.)
                        Pairs with mutation score.
  D2  boundary       — does the test exercise a boundary value (len()-1, n-1,
                        n+1, 0, empty, max)? Pairs with boundary-mutant survival
                        (74% in P4).
  D3  negative       — does the test exercise an error/failure path
                        (pytest.raises, assertRaises, expect error)? Pairs with
                        boolean-mutant survival (41% in P4).
  D4  property_based — does the test use property-based generation (hypothesis,
                        @given, st.*, fast-check)? Pairs with "example-only"
                        (H4 in rq.txt).
  D5  assert_target  — does the assertion compare the *return value* of the SUT,
                        or only a side effect (a call happened / was stored)?
                        Pairs with mock-scope.

Each test function is scored 1/0 per dimension; the CSV reports the fraction of
test functions in each repo that *hit* the dimension, plus the raw counts.

Usage:
  python3 scripts/verify_dimensions.py <test-dir> [test-dir ...]
"""

import ast
import csv
import os
import re
import sys
from collections import Counter


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _node_name(node):
    """Canonical dotted name for a Name/Constant/Attribute, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if isinstance(node, ast.Attribute):
        base = _node_name(node.value)
        return (base + '.' + node.attr) if base is not None else node.attr
    return None


def _is_int(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, int)


def _is_empty_literal(node):
    if isinstance(node, ast.Constant):
        return node.value in (None, '', 0, True, False)
    if isinstance(node, (ast.List, ast.Dict, ast.Tuple)):
        return len(getattr(node, 'elts', []) or getattr(node, 'keys', [])) == 0
    return False


def _contains_call_named(node, names):
    """True if the subtree contains a call to a function/attribute in `names`."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            fn = sub.func
            name = _node_name(fn) if isinstance(fn, (ast.Name, ast.Attribute)) else None
            if name is not None:
                for n in names:
                    if name == n or name.endswith('.' + n):
                        return True
    return False


# --------------------------------------------------------------------------
# D1 — state-field coverage
# --------------------------------------------------------------------------

def _has_state_field_assert(node):
    """True if some assertion compares an *attribute access* of a result object
    (r.x, r.x.y) against a non-empty value — i.e. it inspects object state,
    not just the object's truthiness."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Assert):
            t = sub.test
            # assert r.field == value  (compare with attribute on left OR right)
            if isinstance(t, ast.Compare):
                parts = [t.left] + list(t.comparators)
                has_attr = any(
                    isinstance(p, ast.Attribute) for p in parts
                )
                has_specific = any(
                    not _is_empty_literal(p) for p in parts
                    if isinstance(p, (ast.Constant, ast.List, ast.Dict, ast.Tuple))
                )
                if has_attr and has_specific:
                    return True
        elif isinstance(sub, ast.Expr):
            v = sub.value
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute):
                # self.assertEqual(result.field, value) etc.
                if v.func.attr in ('assertEqual', 'assertEquals', 'assertNotEqual'):
                    args = v.args
                    if len(args) >= 2:
                        if any(isinstance(a, ast.Attribute) for a in args[:2]):
                            return True
    return False


# --------------------------------------------------------------------------
# D2 — boundary value
# --------------------------------------------------------------------------

def _has_boundary(node):
    """True if the test uses a boundary idiom: len(x) - 1 / -1, literal n-1/n+1
    relative to a computed length, zero, empty containers, or max sentinels."""
    for sub in ast.walk(node):
        # len(x) - 1  /  len(x) + 1  /  -1 indexing
        if isinstance(sub, ast.BinOp) and isinstance(sub.op, (ast.Add, ast.Sub)):
            side = None
            if isinstance(sub.left, ast.Call) and _node_name(sub.left.func) == 'len':
                side = sub.right
            elif isinstance(sub.right, ast.Call) and _node_name(sub.right.func) == 'len':
                side = sub.left
            if side is not None and _is_int(side) and abs(side.value) <= 1:
                return True
        # negative literal index [-1]
        if isinstance(sub, ast.Subscript):
            sl = sub.slice
            if isinstance(sl, ast.UnaryOp) and isinstance(sl.op, ast.USub):
                return True
            if isinstance(sl, ast.Constant) and isinstance(sl.value, int):
                return True
        # literal boundary constants in comparisons: 0, 1, empty, len(x)
        if isinstance(sub, ast.Compare):
            for p in [sub.left] + list(sub.comparators):
                if _is_empty_literal(p):
                    return True
                if _is_int(p) and abs(p.value) <= 1:
                    return True
                if isinstance(p, ast.Call) and _node_name(p.func) == 'len':
                    return True
    return False


# --------------------------------------------------------------------------
# D3 — negative / error path
# --------------------------------------------------------------------------

def _has_negative(node):
    """True if the test expects a failure: pytest.raises, self.assertRaises,
    or a with pytest.raises block."""
    names = ('raises', 'assertRaises', 'assertRaisesRegex',
             'assert_raises', 'expect_exception', 'toThrow', 'to_throw')
    for sub in ast.walk(node):
        if isinstance(sub, ast.With):
            for item in sub.items:
                ce = item.context_expr
                if isinstance(ce, ast.Call):
                    fn = ce.func
                    name = _node_name(fn) if isinstance(fn, (ast.Name, ast.Attribute)) else None
                    if name is not None and any(name == n or name.endswith('.' + n) for n in names):
                        return True
        elif isinstance(sub, ast.Expr):
            v = sub.value
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute):
                if any(v.func.attr == n or v.func.attr.startswith(n) for n in
                       ('raises', 'assertRaises', 'assert_raises')):
                    return True
    return False


# --------------------------------------------------------------------------
# D4 — property-based
# --------------------------------------------------------------------------

def _has_property_based(node):
    """True if the test imports/uses a property-based generator: hypothesis,
    @given, st.*, jsverify, fast-check."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            fn = sub.func
            name = _node_name(fn) if isinstance(fn, (ast.Name, ast.Attribute)) else None
            if name is not None:
                if name.startswith('st.') or name in ('given', 'assume', 'find', 'example'):
                    return True
        if isinstance(sub, ast.Name) and sub.id in ('given', 'hypothesis'):
            return True
    return False


# --------------------------------------------------------------------------
# D5 — assert target (output vs side-effect)
# --------------------------------------------------------------------------

def _has_output_assert(node):
    """True if the test asserts on the *return value* of a call (the SUT), as
    opposed to only asserting that a mock was called / something was stored."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Assert):
            t = sub.test
            if isinstance(t, ast.Compare):
                # left operand is the result of a call -> asserting output
                if isinstance(t.left, ast.Call):
                    return True
                # membership/compare against a call result
                if any(isinstance(c, ast.Call) for c in t.comparators):
                    return True
        elif isinstance(sub, ast.Expr):
            v = sub.value
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute):
                if v.func.attr in ('assertEqual', 'assertEquals'):
                    args = v.args
                    if args and isinstance(args[0], ast.Call):
                        return True
    return False


# --------------------------------------------------------------------------
# Test discovery (same convention as classify_tests.py)
# --------------------------------------------------------------------------

def iter_tests(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name.startswith('Test'):
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and sub.name.startswith('test_'):
                    yield sub
        elif isinstance(node, ast.FunctionDef) and node.name.startswith('test_'):
            yield node


DIMENSIONS = [
    ('state_field', _has_state_field_assert),
    ('boundary', _has_boundary),
    ('negative', _has_negative),
    ('property_based', _has_property_based),
    ('output_assert', _has_output_assert),
]


def analyze(root):
    counts = Counter()
    total = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.venv',
                                                'node_modules', '.git')]
        for fn in files:
            if not (fn.startswith('test_') and fn.endswith('.py')):
                continue
            path = os.path.join(dirpath, fn)
            try:
                with open(path) as f:
                    tree = ast.parse(f.read())
            except (SyntaxError, UnicodeDecodeError, OSError):
                continue
            for fn_node in iter_tests(tree):
                total += 1
                for dim, pred in DIMENSIONS:
                    if pred(fn_node):
                        counts[dim] += 1
    return total, counts


# Repositories are expected at <workspace>/P1 ... <workspace>/P8 (see README);
# the anonymized label is taken from that path component.
_PROJECT_RE = re.compile(r'(?:^|/)(P[1-9])(?:/|$)')


def _label(root):
    m = _PROJECT_RE.search(root)
    if m:
        return m.group(1)
    return os.path.basename(root.rstrip('/'))


def main(paths):
    rows = []
    for root in paths:
        name = _label(root)
        total, counts = analyze(root)
        row = {'project': name, 'total_tests': total}
        for dim, _ in DIMENSIONS:
            n = counts.get(dim, 0)
            pct = (n / total * 100.0) if total else 0.0
            row[dim + '_pct'] = round(pct, 1)
            row[dim + '_n'] = n
        rows.append(row)
        print(f"{name}: total={total}")
        for dim, _ in DIMENSIONS:
            print(f"  {dim:15s}: {counts.get(dim,0):5d}  "
                  f"({row[dim+'_pct']:.1f}%)")
        print()

    # CSV output to stdout (redirect to data/verify_dimensions.csv)
    fields = ['project', 'total_tests'] + \
             [d + '_n' for d, _ in DIMENSIONS] + \
             [d + '_pct' for d, _ in DIMENSIONS]
    w = csv.DictWriter(sys.stdout, fieldnames=fields)
    w.writeheader()
    for r in rows:
        w.writerow(r)


if __name__ == '__main__':
    main(sys.argv[1:])
