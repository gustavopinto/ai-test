#!/usr/bin/env python3
"""classify_tests_kotlin.py — AST-based classification of Kotlin tests (tree-sitter).

Uses the tree-sitter-kotlin grammar (a real parser, not regex) to walk each
*.kt test file, find test functions (`@Test fun ...`, `fun test...`, or
backtick-named funs), and inspect their assertion calls. A test is:

  strong — assertEquals/assertThat/shouldBe/shouldEqual/shouldThrow/verify(...)/
           shouldContain/shouldMatch/etc.  (asserts a specific value)
  weak   — assertTrue/assertFalse/assertNotNull/assertNull/shouldBeNull/... (presence)
  assertless — a @Test fun with no assertion call at all

Usage:
  scripts/.venv-ts/bin/python scripts/classify_tests_kotlin.py <dir>...
"""
import sys, os
from tree_sitter import Language, Parser
import tree_sitter_kotlin as tsk

KOTLIN = Language(tsk.language())
parser = Parser(KOTLIN)

STRONG_FNS = {
    'assertEquals', 'assertNotEquals', 'assertThat', 'assertIterableEquals',
    'assertArrayEquals', 'assertAll', 'assertThrows', 'assertDoesNotThrow',
    'assertContentEquals', 'assertLinesMatch',
    'shouldBe', 'shouldBeEqualTo', 'shouldNotBe', 'shouldEqual', 'shouldNotEqual',
    'shouldThrow', 'shouldContain', 'shouldNotContain', 'shouldHaveSize',
    'shouldMatch', 'shouldStartWith', 'shouldEndWith', 'shouldBeGreaterThan',
    'shouldBeLessThan', 'verify', 'coVerify',
}
WEAK_FNS = {
    'assertTrue', 'assertFalse', 'assertNotNull', 'assertNull',
    'shouldBeNull', 'shouldNotBeNull', 'shouldBeEmpty', 'shouldNotBeEmpty',
    'shouldBeTrue', 'shouldBeFalse', 'assertSame', 'assertNotSame',
}

def node_text(src, node):
    return src[node.start_byte:node.end_byte]

def iter_test_functions(tree, src):
    """Yield each test as (body_text, name). Handles both JUnit (a
    function_declaration carrying @Test) and kotest (a call_expression `it(...)`
    / `test(...)` whose lambda literal is the test body)."""
    root = tree.root_node

    def walk(node):
        # JUnit style: @Test fun ... / fun test... / backtick fun
        if node.type == 'function_declaration':
            name = ''
            for ch in node.children:
                if ch.type == 'simple_identifier':
                    name = node_text(src, ch)
                    break
            has_test_anno = '@Test' in node_text(src, node)
            is_test_like = name.startswith('test') or has_test_anno or name.startswith('`test') or 'Test' in name
            if is_test_like:
                yield node_text(src, node), name

        # kotest style: it("...") { ... } or test("...") { ... }
        # Shape: call_expression -> [ inner call_expression -> [identifier, value_arguments], annotated_lambda ]
        if node.type == 'call_expression':
            inner = None
            for ch in node.children:
                if ch.type == 'call_expression':
                    inner = ch
                    break
            if inner is not None:
                for ch in inner.children:
                    if ch.type == 'identifier':
                        fname = ch.text.decode()
                        if fname in ('it', 'test', 'xit', 'xtest'):
                            yield node_text(src, node), fname
                        break

        for ch in node.children:
            yield from walk(ch)

    yield from walk(root)


def classify_body(body_text):
    has_strong = any(fn in body_text for fn in STRONG_FNS)
    has_weak = any(fn in body_text for fn in WEAK_FNS)
    has_assert = has_strong or has_weak or ('assert' in body_text)
    if has_strong:
        return 'strong'
    if has_weak:
        return 'weak'
    if 'assert' in body_text or 'should' in body_text:
        return 'strong'  # some assertion-ish call we didn't enumerate -> strong
    return 'assertless'


def main(root):
    from collections import Counter
    counts = Counter(); total = 0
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
            for body, _name in iter_test_functions(tree, src):
                total += 1
                counts[classify_body(body)] += 1
    name = os.path.basename(root.rstrip('/'))
    print(f"Kotlin ({name}): total_test_funs={total}")
    for c in ['strong', 'weak', 'assertless']:
        n = counts.get(c, 0)
        print(f"  {c:10s}: {n:5d}  ({n/total*100:.1f}%)" if total else f"  {c}: 0")


if __name__ == '__main__':
    for r in sys.argv[1:]:
        main(r)
