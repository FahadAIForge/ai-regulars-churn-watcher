# AI Regulars Churn Watcher

A neighbourhood cafe's regulars drift away quietly — no complaint, no
goodbye, just fewer visits until they never come back. This n8n workflow
watches the customer order history every week and flags who is drifting
**before** they are gone, with a ranked risk report and one recommended
winback action per flagged regular.

## The demo batch (reference date 2026-12-12)

| Customer | Last visit | Orders 90d vs prev | Spend 90d vs prev | Score | Tier |
|---|---|---|---|---|---|
| Sara | 48 days ago (usual gap 14d) | 1 vs 6 | $45 vs $270 | **90/100** | AT RISK |
| Bilal | 22 days ago (usual gap 10d) | 3 vs 8 | $120 vs $320 | **78/100** | AT RISK |
| Hina | 14 days ago (usual gap 7d) | 5 vs 9 | $200 vs $360 | **67/100** | WATCH |
| Ayesha | 2 days ago (usual gap 7d) | 12 vs 11 | $480 vs $440 | **6/100** | HEALTHY |
| Omar | 7 days ago, 1 order ever | 1 vs 0 | $18 vs $0 | not scored | NO_HISTORY |

Ranking: Sara > Bilal > Hina > Ayesha, Omar unscored last. The two AT RISK
regulars spent **$590** in the previous 90 days — that is the revenue
quietly walking out the door.

## How it works

1. **Weekly Schedule (Sat 08:00)** — Schedule Trigger runs the check every
   Saturday morning (demo batch until a real order-history source is
   connected). **Churn Check Webhook** — Webhook POST `/churn-check`
   accepts a manual/test batch:
   `{cafe, reference_date, customers: [{name, last_visit_date,
   usual_gap_days, orders_last_90d, orders_prev_90d, spend_last_90d,
   spend_prev_90d, total_orders}]}`.
2. **Validate Batch** — Code checks the batch shape (schedule runs fall
   back to the demo batch).
3. **Normalise Customers** — Code computes days since last visit against
   the reference date and coerces the numbers.
4. **Compute Risk Scores** — Code, deterministic, max 100: overdue points
   (days since last visit vs the customer's **own** usual gap, capped at
   2×, max 40) + frequency-drop points (orders vs previous 90 days,
   max 35) + spend-drop points (spend vs previous 90 days, max 25).
   Tiers: ≥70 AT RISK, 40–69 WATCH, <40 HEALTHY. Fewer than 3 total orders
   = NO_HISTORY, never scored — a new customer is not "churning".
5. **Route by Tier** — Switch sends AT RISK + WATCH to the AI branch;
   HEALTHY and NO_HISTORY bypass the AI entirely.
6. **AI Winback Action** — AI Agent (Groq `openai/gpt-oss-120b`) writes
   ONE recommended action + a short draft message per flagged customer.
   It never changes a score and never invents a reason for the absence.
7. **Parse Winback Action** — Code re-attaches the action/draft to the
   scored customer (matched by name; scores always come from step 4).
8. **Merge Actions → Rank Customers** — Code merges all branches, ranks
   by score descending (unscored last), counts the tiers and totals the
   revenue at stake (previous-90-days spend of AT RISK regulars).
9. **Build Risk Report → Respond — Risk Report** — ranked HTML report
   plus the full structured result as JSON.
10. **Log Run Summary** — Code records the run summary (counts, revenue
    at stake, top risk).

## Rules

- The score is pure maths. AI never changes a score, never invents a
  reason, and never invents a discount.
- Fewer than 3 orders ever = NO_HISTORY. No false alarms for new
  customers.
- Nobody is messaged automatically — staff review the report and send.
- No Gmail/Sheets nodes.

## Why retention

Bain & Company research, cited by Harvard Business Review (Amy Gallo,
"The Value of Keeping the Right Customers", 29 Oct 2014), found that
increasing customer retention rates by 5% increases profits by 25% to
95% — HBR frames the range as depending on the study and the industry.
Source: https://hbr.org/2014/10/the-value-of-keeping-the-right-customers

## Live tests

Local webhook (`http://localhost:5678/webhook/churn-check`), Sat 12 Dec
2026 (PST) — the public ngrok tunnel was down that morning (egress proxy
returning 403 to the ngrok agent), so tests ran against the same n8n
instance on localhost. Full record in `churn-TESTS.md`.

The morning build session's egress policy denied the Groq call
(`403 policy_denied`), so the AI-branch tests must be re-run from a
normal session before publishing (`run-churn-tests.sh`, 75s spacing).
Already proven live that morning:

- T1 full 5-customer batch (execution 299): scores/tiers/routing exact
  — Sara 90 AT RISK, Bilal 78 AT RISK, Hina 67 WATCH, Ayesha 6 HEALTHY,
  Omar unscored NO_HISTORY; flagged Bilal + Sara + Hina reached the AI
  node, where the session policy blocked the Groq call.
- T4 NO_HISTORY + HEALTHY (execution 300): HTTP 200, Ayesha 6 HEALTHY,
  Omar unscored, revenue at stake $0, no AI branch taken.
- Offline Node simulation of all Code nodes: T1–T5 all exact, including
  ranking Sara > Bilal > Hina > Ayesha > Omar and revenue at stake $590
  (T5: Bilal returns → 8 HEALTHY, at stake $270).

## Files

- `churn.json` — the n8n workflow (import with
  `n8n import:workflow --input churn.json`).
- `build-churn.py` — generates `churn.json`.
- `churn-TESTS.md` — live test record.
- `run-churn-tests.sh` — re-runs the 5 live tests (localhost by default;
  set `CHURN_URL` for the public tunnel).
- `post-text-churn.txt` — the LinkedIn post text.
- `tests/` — the 5 test payloads and their live responses.

Evening re-run 12 Dec 2026 (20:58–21:04 PST): all 5 tests live,
HTTP 200, scores/tiers/ranking/$590 exact, AI winback action + draft
per flagged regular. See `churn-TESTS.md`.
