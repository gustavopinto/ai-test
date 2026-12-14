#!/usr/bin/env python3
"""classify_tests.py — Classify test functions by verification strength (AST-based).

Uses Python's `ast` module to parse each test file and inspect the *actual*
abstract syntax of each test function, instead of grepping the raw source. This
removes the fragility of regex on indentation/decorators/strings.

For each test function (name starts with `test_`, or is a method of a class
whose name starts with `Test`), we walk its AST body and look for assertion
expressions. A test is classified by its *strongest* assertion:

  strong     — asserts a specific value/comparison/exception (assert x==v,
               assertIn, pytest.raises, .should(), .expect())
  weak       — asserts only truthiness / is-None / len>0 / bare assert x
  mock_only  — asserts only that a mock was called (x.assert_called_* /
               x.assert_any_call), never a real return value
  trivial    — a tautology that always passes (assert True / assert 1==1)
  assertless — no assertion at all

Order: strong > weak > mock_only > trivial > assertless (first match wins, so a
test with both a real assert and a mock assert counts as strong).

Usage:
  python3 scripts/classify_tests.py <test-dir> [test-dir ...]
"""
import ast, sys, os

# --- helper predicates on AST nodes ---

def _is_none_or_bool(node):
    return (isinstance(node, ast.Constant) and node.value in (None, True, False))

def _node_name(node):
    """Return a canonical string for a Name/Constant/Attribute, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if isinstance(node, ast.Attribute):
        base = _node_name(node.value)
        return (base + '.' + node.attr) if base is not None else node.attr
    return None


def _is_len_zero(node):
    """len(x) == 0 / len(x) > 0 style weak presence checks."""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == 'len')


def _is_empty_constant(node):
    """A constant that denotes 'empty/present' rather than a specific value:
    None, [], {}, '', 0, True, False."""
    if isinstance(node, ast.Constant):
        return node.value in (None, [], {}, '', 0, True, False)
    if isinstance(node, (ast.List, ast.Dict, ast.Tuple)) and len(getattr(node, 'elts', []) or getattr(node, 'keys', [])) == 0:
        return True
    return False


def _assert_specific(node):
    """Strong assertion: a real value/comparison/membership/exception check,
    EXCLUDING weak (is-None) and trivial (x==x) comparisons."""
    if isinstance(node, ast.Assert):
        t = node.test
        if isinstance(t, ast.Compare):
            ops = [type(o) for o in t.ops]
            # is / is not -> weak (presence check), not strong
            if any(o in (ast.Is, ast.IsNot) for o in ops):
                return False
            # len(x) == 0 / len(x) > 0 -> weak presence
            if _is_len_zero(t.left) or any(_is_len_zero(c) for c in t.comparators):
                return False
            # x == x (same name both sides) -> trivial
            if len(ops) == 1 and ops[0] is ast.Eq:
                ln, rn = _node_name(t.left), _node_name(t.comparators[0])
                if ln is not None and ln == rn:
                    return False
            # x == None / x == [] / x == "" / x == 0 / x == True -> weak (empty/present)
            if len(ops) == 1 and ops[0] is ast.Eq:
                if _is_empty_constant(t.left) or _is_empty_constant(t.comparators[0]):
                    return False
            return True  # real comparison: == != < > <= >= in not-in
        if isinstance(t, ast.Call):
            return True  # pytest.raises / isinstance / self.assertX
        if isinstance(t, (ast.BoolOp, ast.UnaryOp)):
            return True
        return False
    if isinstance(node, ast.Expr):
        v = node.value
        if isinstance(v, ast.Call):
            f = v.func
            if isinstance(f, ast.Attribute):
                name = f.attr
                if name.startswith('assert') or name in ('should', 'expect'):
                    return True
            if isinstance(f, ast.Name) and f.id == 'verify':
                return True
    if isinstance(node, ast.With):
        for item in node.items:
            ce = item.context_expr
            if isinstance(ce, ast.Call):
                return True
        for b in node.body:
            if _assert_specific(b):
                return True
    return False

def _assert_weak(node):
    """Weak assertion: truthiness / is-None / len>0 / bare assert x."""
    if isinstance(node, ast.Assert):
        t = node.test
        if isinstance(t, ast.Constant):
            return False  # assert True/False -> trivial, handled elsewhere
        if isinstance(t, ast.Name):
            return True  # bare `assert x`
        if isinstance(t, ast.Compare):
            ops = [type(o) for o in t.ops]
            # assert x is None / x is not None -> weak (presence, not value)
            if any(o in (ast.Is, ast.IsNot) for o in ops):
                return True
            # assert len(x) == 0 / len(x) > 0 -> weak (empty/presence)
            if _is_len_zero(t.left) or any(_is_len_zero(c) for c in t.comparators):
                return True
            # assert x == None / [] / "" / 0 / True -> weak (empty/present)
            if (len(ops) == 1 and ops[0] is ast.Eq
                    and (_is_empty_constant(t.left) or _is_empty_constant(t.comparators[0]))):
                return True
            return False
        if isinstance(t, ast.Call):
            # a bare call like assert foo() returns truthiness -> weak
            return True
        if isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not):
            return True  # assert not x
        return False
    if isinstance(node, ast.Expr):
        v = node.value
        if isinstance(v, ast.Call):
            f = v.func
            if isinstance(f, ast.Attribute) and f.attr in ('assertIsNone', 'assertIsNotNone', 'assertTrue', 'assertFalse'):
                return True
    return False

def _assert_mock(node):
    """Mock-only: assertion on a mock's call record (assert_called_*, assert_any_call)."""
    if isinstance(node, ast.Expr):
        v = node.value
        if isinstance(v, ast.Call):
            f = v.func
            if isinstance(f, ast.Attribute):
                name = f.attr
                if name.startswith('assert_called') or name.startswith('assert_not_called') or name == 'assert_any_call':
                    return True
    return False

def _assert_trivial(node):
    """Tautology: assert True / assert x == x (same name)."""
    if isinstance(node, ast.Assert):
        t = node.test
        if isinstance(t, ast.Constant) and t.value is True:
            return True
        if isinstance(t, ast.Compare):
            if (len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq)
                    and _node_name(t.left) is not None
                    and _node_name(t.left) == _node_name(t.comparators[0])):
                return True  # assert x == x
    return False


def classify_func(node):
    """Classify a function/method node by walking its body."""
    rank = 0  # 0 = assertless
    for stmt in ast.walk(node):
        if isinstance(stmt, ast.FunctionDef) and stmt is not node:
            continue  # don't descend into nested functions (helper defs)
        if _assert_specific(stmt):
            rank = max(rank, 5)
        elif _assert_weak(stmt):
            rank = max(rank, 3)
        elif _assert_mock(stmt):
            rank = max(rank, 4)
        elif _assert_trivial(stmt):
            rank = max(rank, 2)
    # re-map ranks (mock-only=4 should be below weak? keep order)
    # Order: strong(5) > weak(4) > mock_only(3) > trivial(2) > assertless(0)
    # The above uses mock=4/weak=3; normalize to the intended ordering.
    # We recompute cleanly below.
    return _classify_rank(node)


def _classify_rank(node):
    # walk statements (not nested funcs) and collect categories
    cats = set()
    for stmt in ast.walk(node):
        if isinstance(stmt, ast.FunctionDef) and stmt is not node:
            continue
        if _assert_specific(stmt):
            cats.add('strong')
        if _assert_weak(stmt):
            cats.add('weak')
        if _assert_mock(stmt):
            cats.add('mock_only')
        if _assert_trivial(stmt):
            cats.add('trivial')
    if 'strong' in cats:
        return 'strong'
    if 'weak' in cats:
        return 'weak'
    if 'mock_only' in cats:
        return 'mock_only'
    if 'trivial' in cats:
        return 'trivial'
    return 'assertless'


def is_test_function(node):
    if isinstance(node, ast.FunctionDef) and node.name.startswith('test_'):
        return True
    return False


def iter_tests(tree):
    """Yield test FunctionDef nodes: module-level test_* functions, and
    test_* methods inside classes whose name starts with 'Test'."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name.startswith('Test'):
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and sub.name.startswith('test_'):
                    yield sub
        elif isinstance(node, ast.FunctionDef) and node.name.startswith('test_'):
            yield node


def main(root):
    from collections import Counter
    counts = Counter()
    total = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.venv', 'node_modules', '.git')]
        for fn in files:
            if not (fn.startswith('test_') and fn.endswith('.py')):
                continue
            path = os.path.join(dirpath, fn)
            try:
                with open(path) as f:
                    src = f.read()
                tree = ast.parse(src)
            except (SyntaxError, UnicodeDecodeError, OSError):
                continue
            for fn_node in iter_tests(tree):
                total += 1
                counts[_classify_rank(fn_node)] += 1
    name = os.path.basename(root.rstrip('/'))
    print(f"{name}: total={total}")
    for cat in ['strong', 'weak', 'mock_only', 'trivial', 'assertless']:
        n = counts.get(cat, 0)
        print(f"  {cat:10s}: {n:5d}  ({n/total*100:.1f}%)" if total else f"  {cat}: 0")
    if total:
        print(f"  => strong (real behavior) ratio: {counts.get('strong',0)/total*100:.1f}%")


if __name__ == '__main__':
    for r in sys.argv[1:]:
        main(r)
