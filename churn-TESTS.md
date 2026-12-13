# AI Regulars Churn Watcher — live tests

Workflow `RegularsChurn12`, active, webhook POST `/churn-check`
(localhost `http://localhost:5678/webhook/churn-check`; public tunnel
`https://chuck-jumbo-compress.ngrok-free.dev/webhook/churn-check` was
down on 2026-12-12 morning — egress proxy returning 403 to the ngrok
agent, tunnel HTTP 404/502 — so tests ran against the same n8n instance
on localhost). PST times from `TZ=America/Los_Angeles date`.

## Status: deterministic path live-proven; AI tests BLOCKED in the build
## session — re-run required before publishing

The 2026-12-12 morning build ran in a read-only preparation session whose
egress policy denies the Groq chat-completions call
(`403 policy_denied / proactivity_read_only_preparation`). That is a
session policy block, not a workflow or credential fault: execution 299
ran Webhook → Validate → Normalise → Compute → Route → Flagged correctly
and failed only at the AI Winback Action node's outbound Groq call.
**Before the 21:00 PST publish, re-run T1, T2, T3 and T5 (T4 already
passed live) from a normal session with `run-churn-tests.sh`** — tests
are spaced 75s+ apart for Groq rate limits — and confirm the AI
action/draft text contains no wrong number before posting.

## Test payloads

- `tests/test-T1.json` — full 5-customer batch (Ayesha, Bilal, Sara,
  Omar, Hina), reference date 2026-12-12.
- `tests/test-T2.json` — AT RISK pair only (Sara + Bilal).
- `tests/test-T3.json` — WATCH + HEALTHY (Hina + Ayesha).
- `tests/test-T4.json` — NO_HISTORY + HEALTHY (Omar + Ayesha), no AI.
- `tests/test-T5.json` — Sara unchanged + Bilal returned (visited
  2026-12-11, orders 7 vs 8, spend $300 vs $320).

## Results so far

| Test | Time (PST) | HTTP | Result |
|---|---|---|---|
| T1 full batch | 08:01:14, 2s | 500 | Deterministic path exact (execution 299 runData): Ayesha 6 HEALTHY, Bilal 78 AT RISK, Sara 90 AT RISK, Omar unscored NO_HISTORY, Hina 67 WATCH. Switch routed AT RISK [Bilal, Sara], WATCH [Hina], HEALTHY [Ayesha], NO_HISTORY [Omar]; Flagged = Bilal + Sara + Hina into AI. Failed only at AI Winback Action: Groq egress 403 policy_denied (build-session policy). Response body saved in `tests/test-T1-response.json`. RE-RUN REQUIRED. |
| T2 AT RISK pair | 08:02:31 | 000 | Not run — n8n was SIGTERM'd by the watchdog repair (tunnel down) between T1 and T2; connection refused. No response file. RE-RUN REQUIRED. |
| T3 WATCH + HEALTHY | — | — | Not run (test run stopped after the policy block; no Groq route-around attempted). RE-RUN REQUIRED. |
| T4 NO_HISTORY + HEALTHY | 08:04:43, <1s | 200 | PASS (execution 300): ranking [Ayesha, Omar], Ayesha 6 HEALTHY rank 1, Omar unscored NO_HISTORY, counts {at_risk 0, watch 0, healthy 1, no_history 1}, revenue_at_stake $0, report HTML 1281 chars. No AI branch taken. |
| T5 Bilal returns | — | — | Not run. RE-RUN REQUIRED. |

## Offline validation (before import, Node simulation of all Code nodes)

All 7 Code nodes simulated in Node against T1–T5 plus the schedule-demo
fallback — all assertions passed:

- T1: Sara 90 AT RISK, Bilal 78 AT RISK, Hina 67 WATCH, Ayesha 6
  HEALTHY, Omar unscored NO_HISTORY; ranking Sara > Bilal > Hina >
  Ayesha > Omar; counts 2/1/1/1; revenue at stake $590.
- T2: Sara 90, Bilal 78; revenue at stake $590.
- T3: Hina 67 WATCH, Ayesha 6 HEALTHY; revenue at stake $0.
- T4: Ayesha 6 HEALTHY, Omar unscored; revenue at stake $0.
- T5: Sara 90 AT RISK, Bilal 8 HEALTHY (2.00 + 4.38 + 1.56 = 7.94 → 8);
  revenue at stake $270.
- Schedule-demo fallback (no batch): source `schedule-demo`, same 5
  customers, same scores, $590 at stake.

## Expected values (recomputed in Python before the live run)

Score = min(days/gap, 2) × 20 (max 40) + max(0, 1 − orders/prev) × 35
+ max(0, 1 − spend/prev) × 25, rounded. Tiers ≥70 AT RISK, 40–69 WATCH,
<40 HEALTHY, <3 total orders NO_HISTORY (unscored).

- Ayesha: 5.71 + 0 + 0 = 6 HEALTHY (2 days, gap 7, 12 vs 11, $480 vs $440).
- Bilal: 40.00 + 21.88 + 15.62 = 77.50 → 78 AT RISK (22 days, gap 10,
  3 vs 8, $120 vs $320).
- Sara: 40.00 + 29.17 + 20.83 = 90 AT RISK (48 days, gap 14, 1 vs 6,
  $45 vs $270).
- Omar: 1 order ever → NO_HISTORY, unscored.
- Hina: 40.00 + 15.56 + 11.11 = 66.67 → 67 WATCH (14 days, gap 7,
  5 vs 9, $200 vs $360).
- Revenue at stake: Sara $270 + Bilal $320 = $590.
- T5 Bilal returned: 2.00 + 4.38 + 1.56 = 7.94 → 8 HEALTHY.

No corrections to the preview numbers — every score, tier, ranking and
the $590 figure matched the preview exactly, offline and live.

## Re-run 2026-12-12 evening (publish run) — 5/5 PASS

Local + tunnel both HTTP 200 at start. All five tests re-run live
(T1 20:58:57, T2 21:00:19, T3 21:01:38, T4 21:02:55, T5 21:04:11 PST),
every HTTP 200, numbers exact: T1 Sara 90 / Bilal 78 AT RISK, Hina 67
WATCH, Ayesha 6 HEALTHY, Omar unscored NO_HISTORY, ranking
Sara>Bilal>Hina>Ayesha>Omar, revenue at stake $590, AI action + draft
for each flagged customer with no wrong numbers; T2 Sara 90 + Bilal 78,
$590; T3 Hina 67 WATCH + Ayesha 6, $0; T4 Ayesha 6 + Omar unscored, $0;
T5 Sara 90 AT RISK + Bilal 8 HEALTHY (returned), $270.
