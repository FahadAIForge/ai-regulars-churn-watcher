#!/bin/bash
# Live tests T1-T5 against the AI Regulars Churn Watcher webhook.
# Groq-calling tests spaced 75s+ apart (T1: 3 flagged, T2: 2, T3: 1,
# T4: none - no AI branch, T5: 1). URL defaults to localhost because the
# public ngrok tunnel was down (egress proxy 403) on 2026-12-12 morning;
# override with CHURN_URL=https://chuck-jumbo-compress.ngrok-free.dev/webhook/churn-check
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
URL="${CHURN_URL:-http://localhost:5678/webhook/churn-check}"
run_one() {
  local key="$1"; local payload="$DIR/tests/test-${key}.json"; local out="$DIR/tests/test-${key}-response.json"
  echo "=== TEST $key $(TZ=America/Los_Angeles date '+%H:%M:%S PST') ==="
  local code start end elapsed
  start=$(date +%s)
  code=$(curl -s -o "$out" -w "%{http_code}" --max-time 240 -X POST "$URL" -H "Content-Type: application/json" --data @"$payload")
  end=$(date +%s); elapsed=$((end - start))
  echo "HTTP $code in ${elapsed}s"
  if [ "$code" = "200" ]; then python3 - "$out" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1]))
print("ranking:", d.get("ranking"), "counts:", d.get("counts"), "revenue_at_stake:", d.get("revenue_at_stake"))
for c in d.get("customers", []):
    print(" ", c["name"], c.get("score"), c.get("tier"), "rank", c.get("rank"),
          "| action:", (c.get("recommended_action") or "-")[:120],
          "| draft:", (c.get("draft_message") or "-")[:160])
PYEOF
  else echo "FAILED - see $out"; head -c 500 "$out"; echo; fi
}
run_one T1
sleep 75
run_one T2
sleep 75
run_one T3
sleep 75
run_one T4
sleep 75
run_one T5
