#!/usr/bin/env python3
"""verify_dimensions_kotlin.py — Five static verification dimensions for Kotlin.

Structural (tree-sitter-kotlin) implementation, mirroring the *same rules* as
verify_dimensions.py (Python ast) and verify_dimensions_go.go (go/ast). No regex
over source: every signal is read from the parse tree.

The five dimensions share one spec (see the paper, pseudo-code):

  state_field    — the assertion's *subject* is a field access (x.field), i.e.
                   the test inspects object state, not just presence.
  boundary       — the assertion involves an empty/zero/off-by-one literal:
                   x.size == 0, n ± 1, x[0]/x[1], isEmpty/isZero, null.
  negative       — the test expects a failure (assertThrows/shouldThrow/...).
  property_based — property-based generation (kotest forAll/checkAll/...).
  output_assert  — the assertion compares the *return value of a call* (a
                   call_expression argument), not just a side-effect.

tree-sitter-kotlin node types used:
  navigation_expression  x.size      (field access)
  call_expression         f(x)        (assertion, or a value being asserted)
  infix_expression        a shouldBe b
  binary_expression       x == 0 / n - 1  (children: left, op, right)
  index_expression        x[0]
  number_literal          0, 1, 42
  null_literal            null
  boolean_literal         true/false

Usage:
  scripts/.venv-ts/bin/python scripts/verify_dimensions_kotlin.py <dir>...
"""
import sys, os
from tree_sitter import Language, Parser
import tree_sitter_kotlin as tsk

KOTLIN = Language(tsk.language())
parser = Parser(KOTLIN)

# Assertion methods that carry a value/subject argument (JUnit5 + kotest).
ASSERT_CALLS = {
    'assertEquals', 'assertNotEquals', 'assertThat', 'assertTrue', 'assertFalse',
    'assertNull', 'assertNotNull', 'assertSame', 'assertNotSame',
    'assertInstanceOf', 'assertIterableEquals', 'assertArrayEquals', 'assertAll',
    'assertContentEquals', 'assertLinesMatch',
    'assertThrows', 'assertFailsWith', 'shouldThrow', 'shouldThrowExactly',
    'expectThrows', 'shouldBe', 'shouldBeEqualTo', 'shouldNotBe', 'shouldEqual',
    'shouldContain', 'shouldNotContain', 'shouldHaveSize', 'shouldMatch',
    'shouldStartWith', 'shouldEndWith',
}
# Calls that specifically expect a failure (negative dimension).
NEGATIVE_CALLS = {
    'assertThrows', 'assertFailsWith', 'shouldThrow', 'shouldThrowExactly',
    'expectThrows', 'shouldThrowAny',
}
# Calls that assert emptiness/zero (boundary dimension).
EMPTY_CALLS = {
    'isEmpty', 'isBlank', 'isZero', 'shouldBeEmpty', 'shouldNotBeEmpty',
    'shouldBeZero', 'assertNull', 'assertNotNull',
}
# Property-based (kotest property testing).
PROPERTY_CALLS = {
    'forAll', 'checkAll', 'checkCoverage', 'withPropTest', 'PropTestConfig',
}


def node_text(src, node):
    """Return the source text of a node as str (src is a str; node.text is bytes)."""
    return src[node.start_byte:node.end_byte]


def child_by_type(node, typ):
    for ch in node.children:
        if ch.type == typ:
            return ch
    return None


def callee_name(call):
    """Return the identifier name of a call_expression's callee, else None."""
    fn = call.child_by_field_name('function')
    if fn is None and call.children:
        fn = call.children[0]
    if fn is None:
        return None
    if fn.type == 'identifier':
        return fn.text.decode()
    return None


def is_number_literal(node, val=None):
    if node is None:
        return False
    if node.type != 'number_literal':
        return False
    if val is None:
        return True
    try:
        return int(node.text.strip()) == val
    except ValueError:
        return False


def is_null(node):
    return node is not None and node.type == 'null_literal'


def is_empty_call(node):
    return node is not None and node.type == 'call_expression' and callee_name(node) in EMPTY_CALLS


def is_call(node):
    return node is not None and node.type == 'call_expression'


def is_field_access(node):
    """True if node is a navigation_expression (x.field)."""
    return node is not None and node.type == 'navigation_expression'


def iter_test_functions(tree, src):
    """Yield each test node: JUnit function_declaration (@Test fun ...) or a
    kotest `it(...)` / `test(...)` call_expression (its lambda is the test body)."""
    def walk(node):
        # JUnit style
        if node.type == 'function_declaration':
            name = ''
            for ch in node.children:
                if ch.type == 'identifier':
                    name = node_text(src, ch)
                    break
            has_test_anno = '@Test' in node_text(src, node)
            if name.startswith('test') or has_test_anno or name.startswith('`test') or 'Test' in name:
                yield node

        # kotest style: it("...") { ... } / test("...") { ... }
        # Shape: call_expression -> [ inner call_expression -> [identifier, value_arguments], annotated_lambda ]
        if node.type == 'call_expression':
            inner = next((c for c in node.children if c.type == 'call_expression'), None)
            if inner is not None:
                idn = next((c for c in inner.children if c.type == 'identifier'), None)
                if idn is not None and idn.text.decode() in ('it', 'test', 'xit', 'xtest'):
                    yield node

        for ch in node.children:
            yield from walk(ch)
    yield from walk(tree.root_node)


def analyze_func(node, src):
    """Compute the five dimension booleans for one test function, structurally."""
    d = {'state_field': False, 'boundary': False, 'negative': False,
         'property_based': False, 'output_assert': False}

    def walk(n):
        if n.type == 'call_expression':
            name = callee_name(n)
            # negative: expects a failure
            if name in NEGATIVE_CALLS:
                d['negative'] = True
            # property-based
            if name in PROPERTY_CALLS:
                d['property_based'] = True
            # boundary: isEmpty/isZero/assertNull
            if name in EMPTY_CALLS:
                d['boundary'] = True
            # inspect the *subject* argument of assertion calls.
            # assertEquals(expected, actual) → actual (2nd) is the subject;
            # assertTrue(x)/assertNotNull(x)/assertThat(x) → 1st arg is subject.
            if name in ASSERT_CALLS:
                args = child_by_type(n, 'value_arguments')
                if args:
                    vas = [c for c in args.children if c.type == 'value_argument']
                    if name in ('assertEquals', 'assertNotEquals', 'assertSame',
                                'assertNotSame', 'assertIterableEquals',
                                'assertArrayEquals', 'assertContentEquals',
                                'assertLinesMatch'):
                        # subject = last argument (the "actual"); but the
                        # *expected* (first) argument can carry the boundary
                        # literal, since assertEquals(0, x.size) is a boundary
                        # check split across two args (unlike Python's single
                        # `assert x.size == 0` Compare node).
                        if len(vas) >= 2:
                            expected = vas[0].children[-1]
                            actual = vas[-1].children[-1]
                            _inspect_subject(actual, d, name)     # state/output
                            _inspect_boundary_literal(expected, d)  # boundary in expected
                            # size/count/length on the actual also signals boundary
                            _inspect_boundary_literal(actual, d)
                    else:
                        # subject = first argument
                        if vas:
                            _inspect_subject(vas[0].children[-1], d, name)

        elif n.type == 'infix_expression':
            # result.error shouldBe null  → left is the subject
            # compute() shouldBe x        → left is a call (output)
            left = n.children[0] if n.children else None
            _inspect_subject(left, d, 'infix')

        # Kotlin parses assertThrows<T> { ... } as a binary_expression
        # (identifier < type > lambda); detect that shape as a negative call.
        elif n.type == 'binary_expression':
            for ch in n.children:
                if ch.type == 'binary_expression' and ch.children:
                    inner = ch.children[0]
                    if inner.type == 'identifier' and inner.text.decode() in NEGATIVE_CALLS:
                        d['negative'] = True

        for ch in n.children:
            walk(ch)

    def _inspect_subject(arg, d, call_name):
        # state-field: the subject/argument is a field access
        if is_field_access(arg):
            d['state_field'] = True
        # output: the subject/argument is a call result
        if is_call(arg):
            d['output_assert'] = True
        # boundary inside a binary comparison: x.size == 0, n - 1
        if arg.type == 'binary_expression':
            _inspect_binary(arg, d)
        if arg.type == 'index_expression':
            d['boundary'] = True
        if is_null(arg):
            d['boundary'] = True
        # recurse into comparisons to catch result.size > 0 (navigation inside)
        for ch in arg.children:
            if is_field_access(ch):
                d['state_field'] = True
            if ch.type == 'binary_expression':
                _inspect_binary(ch, d)

    def _inspect_boundary_literal(node, d):
        """Flag boundary literals: 0/1, null, size/count/length access, and
        size()-1 style expressions — the split-arg analogue of a Python Compare."""
        if node is None:
            return
        if is_number_literal(node, 0) or is_number_literal(node, 1):
            d['boundary'] = True
        if is_null(node):
            d['boundary'] = True
        if node.type == 'binary_expression':
            _inspect_binary(node, d)
        if node.type == 'index_expression':
            d['boundary'] = True
        # x.size / x.count / x.lastIndex / x.length
        if node.type == 'navigation_expression' and node.children:
            prop = node.children[-1]
            if prop.type == 'identifier' and prop.text.decode() in ('size', 'count', 'lastIndex', 'length', 'first', 'last'):
                d['boundary'] = True

    def _inspect_binary(b, d):
        # children: [left, operator, right]
        op = None
        for ch in b.children:
            if ch.type in ('==', '!=', '<', '>', '<=', '>=', '+', '-', '%', '*', '/'):
                op = ch.type
            elif ch.type == 'number_literal':
                v = int(ch.text.strip())
                if op in ('==', '!=') and v in (0, 1):
                    d['boundary'] = True
                if op in ('+', '-') and v in (0, 1):
                    d['boundary'] = True
            elif ch.type == 'null_literal':
                d['boundary'] = True
            elif ch.type == 'navigation_expression':
                d['state_field'] = True
            elif ch.type == 'call_expression' and callee_name(ch) in ('size', 'count', 'lastIndex', 'length'):
                d['boundary'] = True

    walk(node)
    return d


def analyze(root):
    counts = {k: 0 for k in ('state_field', 'boundary', 'negative', 'property_based', 'output_assert')}
    total = 0
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('build', '.gradle', '.git', '__pycache__')]
        for fn in files:
            if not fn.endswith('.kt'):
                continue
            path = os.path.join(dp, fn)
            try:
                src = open(path).read()
            except Exception:
                continue
            tree = parser.parse(src.encode())
            for fn_node in iter_test_functions(tree, src):
                total += 1
                d = analyze_func(fn_node, src)
                for k in counts:
                    if d[k]:
                        counts[k] += 1
    return total, counts


def main(paths):
    for root in paths:
        total, counts = analyze(root)
        print(f"Kotlin ({os.path.basename(root.rstrip('/'))}): total={total}")
        for k in ('state_field', 'boundary', 'negative', 'property_based', 'output_assert'):
            n = counts[k]
            pct = (n / total * 100.0) if total else 0.0
            print(f"  {k:15s}: {n:5d}  ({pct:.1f}%)")
        print()


if __name__ == '__main__':
    for r in sys.argv[1:]:
        main([r])
