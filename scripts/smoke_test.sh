#!/usr/bin/env bash
# Checks the live system through the load balancer.
# Usage: scripts/smoke_test.sh <BASE_URL> [EXPECTED_VERSION]
# The front-end is at /, the weather API is at /forecast (ALB path rule).
set -euo pipefail

BASE="${1:?base URL, e.g. http://crb-alb-123.eu-west-2.elb.amazonaws.com}"
EXPECTED_VERSION="${2:-}"
DATE=$(date -u -d "+7 days" +%Y-%m-%d 2>/dev/null || date -u -v+7d +%Y-%m-%d)

# new tasks can take a little while to pass health checks, so retry
retry() {
  for _ in $(seq 1 20); do
    if out=$(curl -fsS --max-time 10 "$1"); then echo "$out"; return 0; fi
    sleep 6
  done
  echo "FAILED: $1" >&2; return 1
}

echo "1) Front-end health"
health=$(retry "$BASE/health"); echo "   $health"
if [ -n "$EXPECTED_VERSION" ]; then
  for _ in $(seq 1 20); do
    echo "$health" | grep -q "\"version\": *\"$EXPECTED_VERSION\"" && break
    sleep 6; health=$(retry "$BASE/health")
  done
  echo "$health" | grep -q "\"version\": *\"$EXPECTED_VERSION\"" \
    || { echo "Front-end is not running version $EXPECTED_VERSION yet"; exit 1; }
  echo "   running version $EXPECTED_VERSION"
fi

echo "2) Weather API stores the temperature after the first call"
first=$(retry "$BASE/forecast?location=London&date=$DATE")
second=$(retry "$BASE/forecast?location=London&date=$DATE")
echo "   $first"
t1=$(echo "$first" | python3 -c "import sys,json;print(json.load(sys.stdin)['temp'])")
t2=$(echo "$second" | python3 -c "import sys,json;print(json.load(sys.stdin)['temp'])")
[ "$t1" = "$t2" ] || { echo "Temperatures differ: $t1 vs $t2"; exit 1; }

echo "3) Past date is rejected"
code=$(curl -s -o /dev/null -w "%{http_code}" "$BASE/forecast?location=London&date=2000-01-01")
[ "$code" = "400" ] || { echo "Expected 400, got $code"; exit 1; }

echo "4) Home page and room search render"
retry "$BASE/" | grep -q "Book a conference room"
retry "$BASE/?location=london&date=$DATE" | grep -q "Final price"

echo "Smoke test passed."
