#!/usr/bin/env bash
# run_gremlins_p3.sh — Aggregate go-gremlins mutation testing over the P3
# (Go) packages that are free of private-module imports.
#
# go-gremlins does not accept recursive `...` globs, so we run it per-package
# and aggregate. Each package that imports a private Go module (matched by
# PRIVATE_MODULE_RE, e.g. 'code\.example\.com|go\.example\.com') is skipped:
# its mutation run would fail to build without credentials.
#
# Usage: ./scripts/run_gremlins_p3.sh <repo-path> [gremlins-bin] [timeout-coeff]

set -euo pipefail
REPO="${1:-$HOME/workspace/P3}"
PRIVATE_MODULE_RE="${PRIVATE_MODULE_RE:-code\.example\.com|go\.example\.com}"
GREMLINS="${2:-gremlins}"
TCOEFF="${3:-20}"
OUTDIR="$(mktemp -d)"

echo "repo=$REPO gremlins=$GREMLINS timeout-coeff=$TCOEFF"

cd "$REPO"

# collect packages that have _test.go AND are free of private imports
PKGS=""
while read -r d; do
  if grep -RlE "$PRIVATE_MODULE_RE" "$d" --include='*.go' >/dev/null 2>&1; then
    continue
  fi
  PKGS="$PKGS $d"
done < <(find internal -name '*_test.go' -print0 | xargs -0 -n1 dirname | sort -u)

TOTAL_KILLED=0; TOTAL_LIVED=0; TOTAL_TIMEDOUT=0; TOTAL_NC=0

for p in $PKGS; do
  imp="./$p"
  json="$OUTDIR/$(echo "$p" | tr '/' '_').json"
  if ! "$GREMLINS" unleash --workers=4 --timeout-coefficient="$TCOEFF" --output "$json" "$imp" >/dev/null 2>&1; then
    # still parse the JSON (gremlins may exit non-zero on threshold)
    :
  fi
  if [ -f "$json" ]; then
    k=$(python3 -c "import json,sys; d=json.load(open('$json')); print(d.get('mutants_killed',0))" 2>/dev/null || echo 0)
    l=$(python3 -c "import json,sys; d=json.load(open('$json')); print(d.get('mutants_lived',0))" 2>/dev/null || echo 0)
    t=$(python3 -c "import json,sys; d=json.load(open('$json')); print(d.get('mutants_timed_out',d.get('mutants_timedout',0)))" 2>/dev/null || echo 0)
    nc=$(python3 -c "import json,sys; d=json.load(open('$json')); print(d.get('mutants_not_covered',0))" 2>/dev/null || echo 0)
    TOTAL_KILLED=$((TOTAL_KILLED+k)); TOTAL_LIVED=$((TOTAL_LIVED+l))
    TOTAL_TIMEDOUT=$((TOTAL_TIMEDOUT+t)); TOTAL_NC=$((TOTAL_NC+nc))
    RESULTS+=("$p  killed=$k lived=$l timedout=$t notcovered=$nc")
  else
    RESULTS+=("$p  (no output)")
  fi
done

echo ""
echo "=== P3 mutation aggregate (free-of-private packages) ==="
for r in "${RESULTS[@]}"; do echo "  $r"; done
echo ""
echo "TOTAL killed=$TOTAL_KILLED lived=$TOTAL_LIVED timedout=$TOTAL_TIMEDOUT notcovered=$TOTAL_NC"
if [ $((TOTAL_KILLED+TOTAL_LIVED)) -gt 0 ]; then
  python3 -c "print('Efficacy (killed/(killed+lived)): %.1f%%' % (100*$TOTAL_KILLED/($TOTAL_KILLED+$TOTAL_LIVED)))"
fi
