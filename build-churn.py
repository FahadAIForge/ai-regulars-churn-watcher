#!/usr/bin/env python3
"""Build the AI Regulars Churn Watcher n8n workflow JSON.

A neighbourhood cafe's regulars drift away quietly. This workflow watches
the customer order history every week (Schedule Trigger, Sat 08:00) and
also accepts a manual/test batch on Webhook POST /churn-check. Deterministic
Code scores every regular 0-100: overdue points (days since last visit vs
the customer's own usual gap, capped at 2x, max 40) + frequency-drop points
(orders vs previous 90 days, max 35) + spend-drop points (spend vs previous
90 days, max 25). Tiers: >=70 AT RISK, 40-69 WATCH, <40 HEALTHY, and fewer
than 3 total orders = NO_HISTORY (never scored - a new customer is not
"churning"). A Switch routes by tier; the AI Agent (Groq) runs ONLY for
AT RISK + WATCH customers and writes ONE recommended action + a short draft
message per customer. AI never changes a score and never invents a reason.
Output: a ranked risk report (score descending, unscored last) with the
revenue at stake. Nobody is messaged automatically. No Gmail/Sheets nodes.
Demo cafe: neighbourhood cafe, 5 customers. Reference date 2026-12-12.
"""
import json
import uuid

WORKFLOW_ID = "RegularsChurn12"
WORKFLOW_NAME = "AI Regulars Churn Watcher"
WEBHOOK_PATH = "churn-check"
GROQ_CREDENTIAL_ID = "7JX1ltl0qs1xrSEY"

# Keep the webhookId stable across rebuilds so a surgical DB fix does not
# change the webhook identity.
WEBHOOK_ID = "b7e2a91c-4d63-4f8a-9c15-2e6d8a3f5b70"


def nid():
    return str(uuid.uuid4())


VALIDATE_JS = """const body = $json.body || $json;
// Schedule Trigger runs carry no batch: fall back to the demo batch so the
// weekly run is runnable as-is. In a live cafe this is where the real order
// history would be loaded instead.
const DEMO_CUSTOMERS = [
  {name: 'Ayesha', last_visit_date: '2026-12-10', usual_gap_days: 7, orders_last_90d: 12, orders_prev_90d: 11, spend_last_90d: 480, spend_prev_90d: 440, total_orders: 58},
  {name: 'Bilal', last_visit_date: '2026-11-20', usual_gap_days: 10, orders_last_90d: 3, orders_prev_90d: 8, spend_last_90d: 120, spend_prev_90d: 320, total_orders: 34},
  {name: 'Sara', last_visit_date: '2026-10-25', usual_gap_days: 14, orders_last_90d: 1, orders_prev_90d: 6, spend_last_90d: 45, spend_prev_90d: 270, total_orders: 29},
  {name: 'Omar', last_visit_date: '2026-12-05', usual_gap_days: null, orders_last_90d: 1, orders_prev_90d: 0, spend_last_90d: 18, spend_prev_90d: 0, total_orders: 1},
  {name: 'Hina', last_visit_date: '2026-11-28', usual_gap_days: 7, orders_last_90d: 5, orders_prev_90d: 9, spend_last_90d: 200, spend_prev_90d: 360, total_orders: 41}
];
const cafe = (body.cafe || 'Neighbourhood Cafe').toString().trim();
const reference_date = (body.reference_date || '2026-12-12').toString().trim();
const source = Array.isArray(body.customers) ? 'webhook' : 'schedule-demo';
const customers = Array.isArray(body.customers) ? body.customers : DEMO_CUSTOMERS;
if (!customers.length) throw new Error('Invalid batch: customers must be a non-empty array');
customers.forEach(function(c, i) {
  if (!c || !c.name || typeof c.name !== 'string') throw new Error('Invalid batch: customer #' + (i + 1) + ' needs a name');
  if (!c.last_visit_date) throw new Error('Invalid batch: ' + c.name + ' needs last_visit_date');
  if (typeof c.total_orders !== 'number') throw new Error('Invalid batch: ' + c.name + ' needs total_orders as a number');
});
return [{json: {cafe, reference_date, source, customers}}];
"""

NORMALISE_JS = """const d = $json;
const ref = new Date(d.reference_date + 'T00:00:00Z').getTime();
if (isNaN(ref)) throw new Error('Invalid reference_date: ' + d.reference_date);
const num = function(v) { return (typeof v === 'number' && isFinite(v)) ? v : null; };
const customers = d.customers.map(function(c) {
  const last = new Date(c.last_visit_date + 'T00:00:00Z').getTime();
  if (isNaN(last)) throw new Error('Invalid last_visit_date for ' + c.name + ': ' + c.last_visit_date);
  return {
    name: c.name.toString().trim(),
    last_visit_date: c.last_visit_date,
    days_since_last_visit: Math.round((ref - last) / 86400000),
    usual_gap_days: num(c.usual_gap_days),
    orders_last_90d: num(c.orders_last_90d) || 0,
    orders_prev_90d: num(c.orders_prev_90d) || 0,
    spend_last_90d: num(c.spend_last_90d) || 0,
    spend_prev_90d: num(c.spend_prev_90d) || 0,
    total_orders: c.total_orders
  };
});
return [{json: Object.assign({}, d, {customers})}];
"""

COMPUTE_JS = """const d = $json;
function r2(n) { return Math.round(n * 100) / 100; }
// Deterministic score, max 100: overdue (max 40, days vs own usual gap,
// capped at 2x) + frequency drop vs previous 90 days (max 35) + spend drop
// vs previous 90 days (max 25). Fewer than 3 total orders = NO_HISTORY,
// never scored. One output item per customer so the Switch can route by tier.
return d.customers.map(function(c) {
  if (c.total_orders < 3) {
    return {json: Object.assign({}, c, {
      score: null, tier: 'NO_HISTORY',
      overdue_pts: null, frequency_pts: null, spend_pts: null,
      note: 'Too new to judge - fewer than 3 orders ever, not scored.',
      recommended_action: null, draft_message: null
    })};
  }
  const gap = (c.usual_gap_days && c.usual_gap_days > 0) ? c.usual_gap_days : 14;
  const overdue_pts = Math.min(c.days_since_last_visit / gap, 2) * 20;
  const frequency_pts = c.orders_prev_90d > 0 ? Math.max(0, 1 - c.orders_last_90d / c.orders_prev_90d) * 35 : 0;
  const spend_pts = c.spend_prev_90d > 0 ? Math.max(0, 1 - c.spend_last_90d / c.spend_prev_90d) * 25 : 0;
  const score = Math.round(overdue_pts + frequency_pts + spend_pts);
  const tier = score >= 70 ? 'AT RISK' : (score >= 40 ? 'WATCH' : 'HEALTHY');
  return {json: Object.assign({}, c, {
    score: score, tier: tier,
    overdue_pts: r2(overdue_pts), frequency_pts: r2(frequency_pts), spend_pts: r2(spend_pts),
    note: null, recommended_action: null, draft_message: null
  })};
});
"""

PARSE_ACTION_JS = """// AI Agent output {output: '<json>'} per flagged customer - recover the
// action + draft and re-attach them to the scored customer (matched by
// name, since the agent output carries no customer fields). The score and
// tier always come from Compute Risk Scores, never from the AI.
const scored = $('Compute Risk Scores').all().map(function(i) { return i.json; });
function textOf(raw) {
  if (typeof raw === 'string') return raw.trim();
  if (raw && typeof raw === 'object') return (raw.output || raw.text || raw.message || '').toString().trim();
  return '';
}
let raw = textOf($json.output);
raw = raw.replace(/```json/gi, '').replace(/```/g, '').trim();
let parsed = null;
try { parsed = JSON.parse(raw); } catch (e) {
  const m = raw.match(/\\{[\\s\\S]*\\}/);
  if (m) { try { parsed = JSON.parse(m[0]); } catch (e2) { parsed = null; } }
}
const name = parsed && parsed.name ? parsed.name.toString().trim() : null;
const base = scored.find(function(c) { return c.name === name; });
if (!base) throw new Error('Winback action parse failed: AI output did not name a scored customer: ' + raw.slice(0, 200));
const action = parsed.action ? parsed.action.toString().trim() : '';
const draft = parsed.draft_message ? parsed.draft_message.toString().trim() : '';
return {json: Object.assign({}, base, {
  recommended_action: action || ('Send a personal we-miss-you message to ' + base.name + ' this week.'),
  draft_message: draft || ('Hi ' + base.name + ', we have missed you at the cafe - hope you are well. Your usual table is waiting whenever you are next nearby.')
})};
"""

RANK_JS = """const meta = $('Validate Batch').first().json;
// Merge Actions appends the flagged (with AI actions), HEALTHY and
// NO_HISTORY branches. Dedupe by name defensively, then rank: scored
// customers by score descending, unscored (NO_HISTORY) last.
const seen = {};
const customers = [];
$input.all().forEach(function(i) {
  const c = i.json;
  if (c && c.name && !seen[c.name]) { seen[c.name] = true; customers.push(c); }
});
if (!customers.length) throw new Error('Rank failed: no customers reached the report');
customers.sort(function(a, b) {
  if (a.score === null && b.score === null) return a.name.localeCompare(b.name);
  if (a.score === null) return 1;
  if (b.score === null) return -1;
  return b.score - a.score;
});
customers.forEach(function(c, i) { c.rank = c.score === null ? null : i + 1; });
const at_risk = customers.filter(function(c) { return c.tier === 'AT RISK'; });
const revenue_at_stake = at_risk.reduce(function(sum, c) { return sum + c.spend_prev_90d; }, 0);
return [{json: {
  cafe: meta.cafe,
  reference_date: meta.reference_date,
  source: meta.source,
  customers: customers,
  ranking: customers.map(function(c) { return c.name; }),
  counts: {
    at_risk: at_risk.length,
    watch: customers.filter(function(c) { return c.tier === 'WATCH'; }).length,
    healthy: customers.filter(function(c) { return c.tier === 'HEALTHY'; }).length,
    no_history: customers.filter(function(c) { return c.tier === 'NO_HISTORY'; }).length
  },
  revenue_at_stake: revenue_at_stake
}}];
"""

BUILD_REPORT_JS = """const d = $json;
const rows = d.customers.map(function(c) {
  const score = c.score === null ? 'not scored' : c.score + '/100';
  const action = c.recommended_action || (c.tier === 'HEALTHY' ? 'No action - still visiting as usual.' : 'No action - too new to judge.');
  const draft = c.draft_message ? '<br><em>Draft: ' + c.draft_message + '</em>' : '';
  return '<tr><td>' + (c.rank === null ? '-' : c.rank) + '</td><td>' + c.name + '</td><td>' + score + '</td><td>' + c.tier + '</td><td>' + c.days_since_last_visit + ' days</td><td>' + c.orders_last_90d + ' vs ' + c.orders_prev_90d + '</td><td>$' + c.spend_last_90d + ' vs $' + c.spend_prev_90d + '</td><td>' + action + draft + '</td></tr>';
}).join('');
const html = '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Regulars Churn Risk Report - ' + d.reference_date + '</title></head><body>'
  + '<h1>Regulars Churn Risk Report</h1>'
  + '<p>' + d.cafe + ' - ' + d.reference_date + ' | AT RISK: ' + d.counts.at_risk + ' | WATCH: ' + d.counts.watch + ' | HEALTHY: ' + d.counts.healthy + ' | NO_HISTORY: ' + d.counts.no_history + '</p>'
  + '<p><strong>Revenue at stake: $' + d.revenue_at_stake + '</strong> (previous-90-days spend of the AT RISK regulars)</p>'
  + '<table border="1" cellpadding="6"><tr><th>Rank</th><th>Customer</th><th>Score</th><th>Tier</th><th>Last visit</th><th>Orders (90d vs prev)</th><th>Spend (90d vs prev)</th><th>Recommended action</th></tr>' + rows + '</table>'
  + '<p><small>Scores are deterministic maths: overdue vs the customer\\'s own usual gap (max 40) + order drop vs previous 90 days (max 35) + spend drop vs previous 90 days (max 25). Fewer than 3 orders ever = NO_HISTORY, never scored. AI only writes the recommended action and draft for AT RISK + WATCH customers; it never changes a score. Nobody is messaged automatically - staff review and send.</small></p>'
  + '</body></html>';
return [{json: Object.assign({}, d, {report_html: html})}];
"""

LOG_JS = """const d = $json;
return [{json: {
  logged: true,
  cafe: d.cafe,
  reference_date: d.reference_date,
  source: d.source,
  counts: d.counts,
  revenue_at_stake: d.revenue_at_stake,
  top_risk: d.customers.length && d.customers[0].score !== null ? (d.customers[0].name + ' ' + d.customers[0].score + ' ' + d.customers[0].tier) : 'none scored',
  summary: 'Churn check ' + d.reference_date + ': ' + d.counts.at_risk + ' AT RISK, ' + d.counts.watch + ' WATCH, ' + d.counts.healthy + ' HEALTHY, ' + d.counts.no_history + ' NO_HISTORY. Revenue at stake $' + d.revenue_at_stake + '.'
}}];
"""

ACTION_PROMPT = (
    "={{ '<context>You help a neighbourhood cafe win back regulars who are drifting away. The churn score and tier were decided by deterministic code - you did NOT decide them and must never change or restate them differently. Your only job is the next step for this one customer.</context>'"
    " + '<task>Return ONLY one JSON object, no markdown, no fences, no commentary, with flat keys: name, action, draft_message.</task>'"
    " + '<input>Customer: ' + $json.name + ' | Tier: ' + $json.tier + ' | Score: ' + $json.score + '/100 | Days since last visit: ' + $json.days_since_last_visit + ' (usual gap ' + $json.usual_gap_days + ' days) | Orders last 90 days: ' + $json.orders_last_90d + ' vs previous 90 days: ' + $json.orders_prev_90d + ' | Spend last 90 days: $' + $json.spend_last_90d + ' vs previous: $' + $json.spend_prev_90d + '</input>'"
    " + '<rules>name must be exactly the customer name given. action: ONE recommended next step for staff, under 25 words (a personal message, a we-miss-you offer, or a call). draft_message: a short warm message staff could send, under 45 words, addressed to the customer by name. Never invent a reason for their absence. Never invent a discount amount or percentage. Never mention scores, tiers, tracking or monitoring to the customer. Never invent a number.</rules>' }}"
)

STICKY = """## AI Regulars Churn Watcher (demo - neighbourhood cafe)
Regulars drift away quietly - no complaint, no goodbye. Every week (Schedule Trigger, Sat 08:00) or on a manual batch (Webhook POST /churn-check: {cafe, reference_date, customers:[{name, last_visit_date, usual_gap_days, orders_last_90d, orders_prev_90d, spend_last_90d, spend_prev_90d, total_orders}]}), deterministic Code scores each regular 0-100: overdue vs their OWN usual gap (capped 2x, max 40) + order drop vs previous 90 days (max 35) + spend drop vs previous 90 days (max 25). Tiers: >=70 AT RISK, 40-69 WATCH, <40 HEALTHY. Fewer than 3 orders ever = NO_HISTORY, never scored (a new customer is not churning). Switch routes by tier; AI (Groq) runs ONLY for AT RISK + WATCH and writes ONE action + short draft per customer - AI never changes a score, never invents a reason. Output: ranked risk report + revenue at stake. Nobody messaged automatically - staff review and send. Schedule runs use the demo batch until a real order-history source is connected."""


def switch_rule(tier):
    return {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "",
                        "typeValidation": "loose", "version": 2},
            "conditions": [{
                "id": str(uuid.uuid4()),
                "leftValue": "={{ $json.tier }}",
                "rightValue": tier,
                "operator": {"type": "string", "operation": "equals"},
            }],
            "combinator": "and",
        },
        "renameOutput": True,
        "outputKey": tier,
    }


def node(name, ntype, version, x, y, params, extra=None):
    n = {
        "id": nid(),
        "name": name,
        "type": ntype,
        "typeVersion": version,
        "position": [x, y],
        "parameters": params,
    }
    if extra:
        n.update(extra)
    return n


def build():
    nodes = [
        node("README Note", "n8n-nodes-base.stickyNote", 1, 0, 0,
             {"color": 4, "content": STICKY, "height": 360, "width": 640}),
        node("Weekly Schedule (Sat 08:00)", "n8n-nodes-base.scheduleTrigger", 1.2, 0, 300,
             {"rule": {"interval": [{"field": "cronExpression",
                                     "expression": "0 8 * * 6"}]}},
             {"notes": "Weekly churn check, Saturday 08:00. Runs the demo batch until a real order-history source is connected."}),
        node("Churn Check Webhook", "n8n-nodes-base.webhook", 2, 0, 520,
             {"httpMethod": "POST", "options": {}, "path": WEBHOOK_PATH,
              "responseMode": "responseNode"},
             {"notes": "POST a customer batch here (JSON): {cafe: 'Neighbourhood Cafe', reference_date: '2026-12-12', customers: [{name: 'Sara', last_visit_date: '2026-10-25', usual_gap_days: 14, orders_last_90d: 1, orders_prev_90d: 6, spend_last_90d: 45, spend_prev_90d: 270, total_orders: 29}, ...]}.",
              "webhookId": WEBHOOK_ID}),
        node("Validate Batch", "n8n-nodes-base.code", 2, 240, 420,
             {"jsCode": VALIDATE_JS}),
        node("Normalise Customers", "n8n-nodes-base.code", 2, 480, 420,
             {"jsCode": NORMALISE_JS}),
        node("Compute Risk Scores", "n8n-nodes-base.code", 2, 720, 420,
             {"jsCode": COMPUTE_JS}),
        node("Route by Tier", "n8n-nodes-base.switch", 3.2, 960, 420,
             {"mode": "rules",
              "rules": {"values": [switch_rule("AT RISK"), switch_rule("WATCH"),
                                   switch_rule("HEALTHY"), switch_rule("NO_HISTORY")]},
              "options": {"fallbackOutput": "extra",
                          "renameFallbackOutput": True,
                          "fallbackOutputKey": "NO_HISTORY"}}),
        node("Flagged Customers", "n8n-nodes-base.merge", 3, 1200, 180,
             {"mode": "append", "numberInputs": 2, "options": {}}),
        node("AI Winback Action", "@n8n/n8n-nodes-langchain.agent", 3.1, 1440, 180,
             {"promptType": "define", "text": ACTION_PROMPT,
              "options": {"systemMessage": "You write one winback action and a short draft message per flagged cafe regular. Return ONLY the JSON object - no markdown, no fences, no extra commentary."}}),
        node("Parse Winback Action", "n8n-nodes-base.code", 2, 1680, 180,
             {"jsCode": PARSE_ACTION_JS, "mode": "runOnceForEachItem"}),
        node("Merge Actions", "n8n-nodes-base.merge", 3, 1920, 420,
             {"mode": "append", "numberInputs": 3, "options": {}}),
        node("Rank Customers", "n8n-nodes-base.code", 2, 2160, 420,
             {"jsCode": RANK_JS}),
        node("Build Risk Report", "n8n-nodes-base.code", 2, 2400, 420,
             {"jsCode": BUILD_REPORT_JS}),
        node("Respond — Risk Report", "n8n-nodes-base.respondToWebhook", 1.1, 2640, 420,
             {"respondWith": "text",
              "responseBody": "={{ JSON.stringify($json) }}",
              "options": {"responseHeaders": {"entries": [
                  {"name": "Content-Type", "value": "application/json; charset=utf-8"}]}}}),
        node("Log Run Summary", "n8n-nodes-base.code", 2, 2880, 420,
             {"jsCode": LOG_JS}),
        node("Groq Chat Model", "@n8n/n8n-nodes-langchain.lmChatGroq", 1, 1440, 0,
             {"model": "openai/gpt-oss-120b",
              "options": {"temperature": 0.3, "maxTokensToSample": 8000}},
             {"credentials": {"groqApi": {"id": GROQ_CREDENTIAL_ID, "name": "Groq account"}}}),
    ]

    connections = {}
    for src, dst, out, inp in [
        ("Weekly Schedule (Sat 08:00)", "Validate Batch", 0, 0),
        ("Churn Check Webhook", "Validate Batch", 0, 0),
        ("Validate Batch", "Normalise Customers", 0, 0),
        ("Normalise Customers", "Compute Risk Scores", 0, 0),
        ("Compute Risk Scores", "Route by Tier", 0, 0),
        ("Flagged Customers", "AI Winback Action", 0, 0),
        ("AI Winback Action", "Parse Winback Action", 0, 0),
        ("Parse Winback Action", "Merge Actions", 0, 0),
        ("Merge Actions", "Rank Customers", 0, 0),
        ("Rank Customers", "Build Risk Report", 0, 0),
        ("Build Risk Report", "Respond — Risk Report", 0, 0),
        ("Respond — Risk Report", "Log Run Summary", 0, 0),
    ]:
        connections.setdefault(src, {"main": [[]]})
        connections[src]["main"][0].append({"index": inp, "node": dst, "type": "main"})
    # Switch: AT RISK + WATCH go to the AI branch (via Flagged Customers
    # merge); HEALTHY and NO_HISTORY bypass the AI straight to Merge Actions.
    # The fallback output (index 4) also lands in NO_HISTORY - never scored
    # by accident, never sent to the AI.
    connections["Route by Tier"] = {"main": [
        [{"index": 0, "node": "Flagged Customers", "type": "main"}],
        [{"index": 1, "node": "Flagged Customers", "type": "main"}],
        [{"index": 1, "node": "Merge Actions", "type": "main"}],
        [{"index": 2, "node": "Merge Actions", "type": "main"}],
        [{"index": 2, "node": "Merge Actions", "type": "main"}],
    ]}
    connections["Groq Chat Model"] = {"ai_languageModel": [
        [{"index": 0, "node": "AI Winback Action", "type": "ai_languageModel"}],
    ]}

    wf = {
        "id": WORKFLOW_ID,
        "active": False,
        "connections": connections,
        "name": WORKFLOW_NAME,
        "nodes": nodes,
        "pinData": {},
        "settings": {"executionOrder": "v1"},
    }
    return wf


if __name__ == "__main__":
    wf = build()
    out = "/home/hatch/workspace/projects/ai-regulars-churn-watcher/churn.json"
    with open(out, "w") as f:
        json.dump(wf, f, indent=1, ensure_ascii=False)
    print("wrote", out, "nodes:", len(wf["nodes"]), "id:", wf["id"])
    print("webhookId:", WEBHOOK_ID)
