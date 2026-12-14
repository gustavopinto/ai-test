#!/usr/bin/env bash
# count_tests.sh — Count test files and test cases (functions/methods) per repo.
#
# Reusable across projects. Language is passed explicitly (no fragile
# auto-detection), so results are stable.
#
# Usage:
#   ./scripts/count_tests.sh <repo-path> <python|go|kotlin|ruby>
#
# Output: one line per repo:  files=<n>  cases=<m>  lang=<lang>
# where "cases" is an estimate of test functions/methods.
#
# Counting rules:
#   python : test files test_*.py / *_test.py (any depth); cases = "def test_*"
#            lines (module- or method-level, incl. async def).
#   go     : *_test.go files; cases = top-level "func TestXxx(".
#   kotlin : *Test.kt / *Tests.kt / *IT.kt files; cases = "fun ...(" declared
#            inside those files (incl. backtick names).
#   ruby   : *_spec.rb files; cases = it / specify / scenario blocks.

set -uo pipefail
REPO="${1:?usage: count_tests.sh <repo-path> <lang>}"
LANG="${2:?usage: count_tests.sh <repo-path> <lang>}"

# exclude dirs that are dependencies/build artifacts (avoid hook warnings too)
EXCL=(-not -path '*/.git/*' -not -path '*/node_modules/*' -not -path '*/.venv/*'
      -not -path '*/__pycache__/*' -not -path '*/build/*' -not -path '*/.gradle/*'
      -not -path '*/dist/*' -not -path '*/vendor/*')

name="$(basename "$REPO")"

case "$LANG" in
  python)
    files=$(find "$REPO" "${EXCL[@]}" -type f \( -name 'test_*.py' -o -name '*_test.py' \) 2>/dev/null | wc -l | tr -d ' ')
    cases=$(grep -rhoE '^\s*(async\s+)?def\s+test_[a-zA-Z0-9_]+' "$REPO" --include='test_*.py' --include='*_test.py' 2>/dev/null | wc -l | tr -d ' ')
    ;;
  go)
    files=$(find "$REPO" "${EXCL[@]}" -type f -name '*_test.go' 2>/dev/null | wc -l | tr -d ' ')
    # Cases are either table/standard `func TestXxx` OR Ginkgo `It("...")` blocks.
    # Count Ginkgo It/Describe/Context/Entry separately and add to plain funcs.
    cases_plain=$(grep -rhoE '^func Test[A-Za-z0-9_]+' "$REPO" --include='*_test.go' 2>/dev/null | wc -l | tr -d ' ')
    cases_ginkgo=$(grep -rhoE '^\s*(It|Specify|Entry)\(' "$REPO" --include='*_test.go' 2>/dev/null | wc -l | tr -d ' ')
    cases=$((cases_plain + cases_ginkgo))
    ;;
  kotlin)
    files=$(find "$REPO" "${EXCL[@]}" -type f \( -name '*Test.kt' -o -name '*Tests.kt' -o -name '*IT.kt' \) 2>/dev/null | wc -l | tr -d ' ')
    # JUnit style: @Test fun ... / fun test... ; kotest style: it("...") blocks.
    cases_junit=$(grep -rhoE '^\s*fun [a-zA-Z_`][a-zA-Z0-9_` ]*\(' "$REPO" --include='*Test.kt' --include='*Tests.kt' --include='*IT.kt' 2>/dev/null | wc -l | tr -d ' ')
    cases_kotest=$(grep -rhoE '^\s*it\s*\(\s*"' "$REPO" --include='*Test.kt' --include='*Tests.kt' --include='*IT.kt' 2>/dev/null | wc -l | tr -d ' ')
    cases=$((cases_junit + cases_kotest))
    ;;
  ruby)
    files=$(find "$REPO" "${EXCL[@]}" -type f -name '*_spec.rb' 2>/dev/null | wc -l | tr -d ' ')
    cases=$(grep -rhoE '^\s*(it|specify|scenario)\s+["'"'"']' "$REPO" --include='*_spec.rb' 2>/dev/null | wc -l | tr -d ' ')
    ;;
  *) echo "unknown lang: $LANG" >&2; exit 1;;
esac

echo "$name  files=$files  cases=$cases  lang=$LANG"
