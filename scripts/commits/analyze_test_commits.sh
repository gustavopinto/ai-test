#!/usr/bin/env bash
# analyze_test_commits.sh — Detect test-weakening / test-fixing commits in git history.
#
# Why: to study whether an AI agent "weakens tests to make them pass" (RQ5),
# we need to find commits that (a) touch test files, and (b) add skip/xfail,
# relax/remove assertions, delete tests, or fix tests. This script reports
# counts and examples, reproducible across projects.
#
# Usage:
#   ./scripts/analyze_test_commits.sh <repo-path> [since]
#   ./scripts/analyze_test_commits.sh ~/workspace/P5
#
# Output: per-project summary + a CSV (data/test_commit_analysis_<name>.csv)
# with one row per test-touching commit. To keep the published data anonymous,
# the CSV omits commit hash, author, subject, and file paths: it keeps the date,
# the five signal flags, and the number of test files touched.

set -uo pipefail

REPO="${1:?usage: analyze_test_commits.sh <repo-path> [since]}"
SINCE="${2:-}"
NAME="$(basename "$REPO")"
# Absolute output path, resolved against this script's project root, so the
# CSV lands in <artifact-root>/data/ regardless of the current working directory
# (this script lives in <artifact-root>/scripts/commits/).
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
OUT="$ROOT_DIR/data/test_commit_analysis_${NAME}.csv"

cd "$REPO" || exit 1

# ---------------------------------------------------------------------------
# Signal categories (regex matched against the commit message, case-insensitive)
# ---------------------------------------------------------------------------
# "skip/xfail/pending": tests being skipped or marked expected-failure
SKIP_RE='skip|xfail|xpass|pending|flaky|@ignore|@disabled|mark\.skip'
# "loosen/remove assert": assertions relaxed, removed, or commented out
ASSERT_RE='assert|expectation|assertion'
# "delete/remove test": tests deleted or moved out of the suite
DELETE_RE='remove.*test|delete.*test|drop.*test|apaga.*test|remov.*test'
# "fix test": test itself was corrected (vs. code fixed)
FIX_TEST_RE='fix.*test|corrig.*test|adjust.*test|update.*test|test.*fix'
# "weaken/relax": explicit weakening signals
WEAKEN_RE='weaken|relax|loosen|afroux|enfraquec'

# ---------------------------------------------------------------------------
# Collect the set of commits that touch test files (heuristic by path)
# ---------------------------------------------------------------------------
# We scan ALL commits touching files under test dirs. The set of "test paths"
# is detected from common conventions, fallback to the whole log if empty.
TEST_PATH_PATTERN='(^|/)(test|tests|spec|__tests__|src/test|src/intTests|test_)/|_test\.|\.test\.|_spec\.|\.spec\.'

echo "date,skip,assert,delete,fix_test,weaken,n_test_files_touched" > "$OUT"

# Iterate over commits that touched any test-looking file. Use --name-only to
# list touched files; we then grep the commit message for signals.
git log --all --date=short --pretty=format:'%H%x1f%ad%x1f%an%x1f%s' ${SINCE:+--since="$SINCE"} \
  | while IFS=$'\x1f' read -r hash date author subj; do
      nfiles="$(git diff-tree --no-commit-id --name-only -r "$hash" 2>/dev/null | grep -ciE "$TEST_PATH_PATTERN" || true)"
      [ "${nfiles:-0}" -eq 0 ] && continue

      # Normalize subject for signal matching
      lower="$(printf '%s' "$subj" | tr 'A-Z' 'a-z')"
      s=0; a=0; d=0; f=0; w=0
      printf '%s' "$lower" | grep -qE "$SKIP_RE"    && s=1
      printf '%s' "$lower" | grep -qE "$ASSERT_RE"  && a=1
      printf '%s' "$lower" | grep -qE "$DELETE_RE"  && d=1
      printf '%s' "$lower" | grep -qE "$FIX_TEST_RE" && f=1
      printf '%s' "$lower" | grep -qE "$WEAKEN_RE"  && w=1

      echo "${date},${s},${a},${d},${f},${w},${nfiles}" >> "$OUT"
    done

echo "=== Summary for $NAME ==="
echo "CSV written to: $OUT"
echo "Total test-touching commits: $(($(wc -l < "$OUT") - 1))"
echo ""
echo "Signal counts (a commit may match several):"
python3 - "$OUT" <<'PY'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
cols = {'skip':'skip/xfail','assert':'assert-related','delete':'delete-test','fix_test':'fix-test','weaken':'weaken/relax'}
print(f"  total rows: {len(rows)}")
for c,label in cols.items():
    n = sum(1 for r in rows if r[c]=='1')
    print(f"  {label:16s}: {n}")
PY
