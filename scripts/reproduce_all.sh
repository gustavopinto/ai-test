#!/usr/bin/env bash
# reproduce_all.sh — Regenerate every *static* dataset in data/ from the repos.
#
# Assumes:
#   1. Each studied repository is reachable as $WORKSPACE/P1 ... $WORKSPACE/P7
#      (e.g., symlinks to your checkouts; see README). The repositories are
#      proprietary and are NOT part of this artifact.
#   2. Toolchain: python3, git, cloc (for LOC), Go (for the Go classifier),
#      and a venv with tree-sitter-kotlin for the Kotlin classifier.
#   3. Static scripts use only stdlib (except the Kotlin tree-sitter one).
#
# NOT reproduced (requires running suites / external credentials); these are
# committed as CSVs from prior runs and documented in README:
#   - coverage.csv, branch_coverage.csv, determinism.csv  (run suites)
#   - mutants*.csv, coverage_vs_mutation_p4.csv  (mutation runs, ~35 min)
#   - mutation_jobs.csv  (GitLab CI durations)
#   - test_weakening_manual_review.csv  (human review of candidate commits)
#
# Usage: ./scripts/reproduce_all.sh

set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
WS="${WORKSPACE:-$HOME/workspace}"
DATA="$ROOT/data"
mkdir -p "$DATA"

PROJECTS=(
  P1
  P2
  P3
  P4
  P5
  P6
  P7
)
PYTESTS=(
  "$WS/P1/tests"
  "$WS/P2/server/tests"
  "$WS/P4/tests"
  "$WS/P5/test"
  "$WS/P7/tests"
)

echo "== [1/14] test counts (files + cases) =="
for p in "${PROJECTS[@]}"; do
  case "$p" in
    P3)              lang=go ;;
    P6|P8)           lang=kotlin ;;
    *)               lang=python ;;
  esac
  "$HERE/static/count_tests.sh" "$WS/$p" "$lang" | tee -a "$DATA/_raw_counts.txt"
done

echo "== [2/14] test classification — Python (AST) =="
python3 "$HERE/static/classify_tests.py" "${PYTESTS[@]}" | tee "$DATA/_raw_classification.txt"

echo "== [3/14] test classification — Go (go/ast) =="
go run "$HERE/static/classify_tests_go.go" "$WS/P3/internal" 2>/dev/null \
  | tee "$DATA/_raw_classification_go.txt" || echo "  (Go toolchain unavailable)"

echo "== [4/14] test classification — Kotlin (tree-sitter) =="
if [ -x "$HERE/.venv-ts/bin/python" ]; then
  "$HERE/.venv-ts/bin/python" "$HERE/static/classify_tests_kotlin.py" \
    "$WS/P6/src/test" \
    "$WS/P6/src/intTests" | tee "$DATA/_raw_classification_kt.txt"
else
  echo "  (tree-sitter venv not present; see README)"
fi

echo "== [5/14] structural verification dimensions — Python (AST) =="
python3 "$HERE/static/verify_dimensions.py" "${PYTESTS[@]}" | tee "$DATA/_raw_verifydims.txt"

echo "== [6/14] structural verification dimensions — Go (go/ast) =="
go run "$HERE/static/verify_dimensions_go.go" "$WS/P3/internal" 2>/dev/null \
  | tee "$DATA/_raw_verifydims_go.txt" || echo "  (Go toolchain unavailable)"

echo "== [7/14] structural verification dimensions — Kotlin (tree-sitter) =="
if [ -x "$HERE/.venv-ts/bin/python" ]; then
  "$HERE/.venv-ts/bin/python" "$HERE/static/verify_dimensions_kotlin.py" \
    "$WS/P6/src" | tee "$DATA/_raw_verifydims_kt.txt"
else
  echo "  (tree-sitter venv not present; see README)"
fi

echo "== [8/14] edge-case + flakiness (AST) =="
python3 "$HERE/static/analyze_edge_flakiness.py" "${PYTESTS[@]}" | tee "$DATA/_raw_edgeflaky.txt"

echo "== [9/14] mock scope (external/infra/logic) =="
python3 "$HERE/static/analyze_mock_scope.py" "${PYTESTS[@]}" | tee "$DATA/_raw_mockscope.txt"

echo "== [10/14] test-commit signals (skip/assert/delete/fix) =="
for p in "${PROJECTS[@]}"; do
  "$HERE/commits/analyze_test_commits.sh" "$WS/$p" >/dev/null
done

echo "== [11/14] commit direction (test-only vs test+code) =="
python3 "$HERE/commits/analyze_commit_direction.py" "${PROJECTS[@]/#/$WS/}" | tee "$DATA/_raw_direction.txt"

echo "== [12/14] repo metadata (commits/authors/trailers/agent) =="
python3 "$HERE/meta/collect_repo_meta.py" "${PROJECTS[@]/#/$WS/}" | tee "$DATA/_raw_meta.txt"

echo "== [13/14] commit-activity sparklines (figures) =="
python3 "$HERE/meta/gen_sparklines.py" "$WS" || echo "  (matplotlib unavailable; figures committed)"

echo "== [14/14] done =="

echo ""
echo "Done. Static datasets regenerated under $DATA."
echo "Committed-from-prior-runs (not reproduced here):"
echo "  coverage.csv, branch_coverage.csv, determinism.csv, mutants*.csv,"
echo "  coverage_vs_mutation_p4.csv, mutation_jobs.csv,"
echo "  test_weakening_manual_review.csv (human review)"
