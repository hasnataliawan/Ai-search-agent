"""Generate the n8n workflow and the Power Automate templates from the Python source.

The prompt, the JSON schema and the priority rules live in the Python package. This script
copies them into the n8n workflow and the Power Automate templates, so every version
behaves the same way. Run it after you change the prompt, the schema or the rules:

    python tools/build_exports.py
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anthropic.lib._parse._transform import to_json_output_format  # noqa: E402

from triage.models import LLMTriage  # noqa: E402
from triage.prompt import SYSTEM_PROMPT  # noqa: E402
from triage.rules import PRIORITY_MATRIX, TEAM_BY_CATEGORY  # noqa: E402

N8N_OUT = ROOT / "n8n" / "ticket-triage.workflow.json"
PA_DIR = ROOT / "power-automate"

SETTINGS_JS = """\
// ---- Edit these settings, then save. ----
// Credentials are not stored here: pick them in the "Claude: triage", "Jira: create issue"
// nodes (see docs/n8n.md). Disable a node you don't use (right-click > Deactivate).
const settings = {
  model: 'claude-opus-5-5',
  effort: 'medium',                         // low | medium | high
  anthropicUrl: 'https://api.anthropic.com/v1/messages',
  jiraBaseUrl: 'https://YOUR-SITE.atlassian.net',
  jiraProjectKey: 'IT',
  jiraIssueType: 'Task',
  chatType: 'teams',                        // teams | slack
  chatWebhookUrl: 'https://PASTE-YOUR-TEAMS-OR-SLACK-WEBHOOK-URL',
};
return [{ json: settings }];
"""

PREPARE_JS = """\
// Normalise the incoming request, remove personal data, build the Claude API request.
const settings = $('Settings').first().json;
const incoming = $('Ticket webhook').first().json;
const data = incoming.body ?? incoming;

const PATTERNS = [
  [/\\b(password|passwd|pwd|salasana)(\\w*)(\\s*[:=]\\s*)\\S+/gi, '$1$2$3[PASSWORD]'],
  [/[\\w.+-]+@[\\w-]+(?:\\.[\\w-]+)+/g, '[EMAIL]'],
  [/\\b\\d{6}[-+A-FU-Y]\\d{3}[0-9A-FHJ-NPR-Y]\\b/g, '[PERSONAL_ID]'],
  [/\\b[A-Z]{2}\\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\\b/g, '[IBAN]'],
  [/(?<![\\w+])\\+?\\d[\\d \\-]{7,}\\d\\b/g, '[PHONE]'],
];
const redact = (text) => PATTERNS.reduce((t, [re, sub]) => t.replace(re, sub), String(text ?? ''));

const ticket = {
  requester: String(data.requester ?? ''),
  subject: redact(data.subject),
  body: redact(data.body),
  source: String(data.source ?? 'n8n'),
};
if (!ticket.body.trim()) {
  throw new Error('The request needs a "body" field with the ticket text.');
}

const SYSTEM_PROMPT = __SYSTEM_PROMPT__;
const SCHEMA = __SCHEMA__;

const claudeRequest = {
  model: settings.model,
  max_tokens: 8000,
  system: SYSTEM_PROMPT,
  messages: [{
    role: 'user',
    content: `<ticket>\\n<subject>${ticket.subject}</subject>\\n<body>\\n${ticket.body}\\n</body>\\n</ticket>`,
  }],
  output_config: { effort: settings.effort, format: { type: 'json_schema', schema: SCHEMA } },
  // If the model declines on policy grounds, the API retries on a fallback model.
  fallbacks: 'default',
};
return [{ json: { ticket, claudeRequest } }];
"""

RULES_JS = """\
// Read Claude's answer, then apply the business rules (same as triage/rules.py).
const PRIORITY_MATRIX = __MATRIX__;
const TEAM_BY_CATEGORY = __TEAMS__;
const CATEGORIES = Object.keys(TEAM_BY_CATEGORY);
const LEVELS = ['high', 'medium', 'low'];

const settings = $('Settings').first().json;
const ticket = $('Prepare Claude request').first().json.ticket;
const response = $input.first().json;
const errors = [];
const short = (e) => String(typeof e === 'string' ? e : (e && e.message) || JSON.stringify(e)).slice(0, 300);
let t;
try {
  if (response.error) throw new Error(short(response.error));
  if (response.stop_reason === 'refusal') throw new Error('the model declined to triage this ticket');
  if (response.stop_reason === 'max_tokens') throw new Error('the answer was cut off (max_tokens)');
  const block = (response.content || []).find((b) => b.type === 'text');
  if (!block) throw new Error('no text block in the answer');
  t = JSON.parse(block.text);
  if (!CATEGORIES.includes(t.category) || !LEVELS.includes(t.impact) || !LEVELS.includes(t.urgency)) {
    throw new Error('the answer did not match the triage schema');
  }
} catch (e) {
  errors.push(`classifier: ${short(e)}`);
  t = {
    title: (ticket.subject || ticket.body).slice(0, 80),
    summary: ticket.body.slice(0, 280),
    ticket_type: 'incident', category: 'other', impact: 'low', urgency: 'medium',
    language: '', affected_system: '', suggested_reply: '', confidence: 'low',
    reasoning: 'AI triage failed, needs manual triage',
  };
}

let priority = PRIORITY_MATRIX[`${t.impact}/${t.urgency}`];
if (t.category === 'security' && t.ticket_type === 'incident' && priority > 'P2') priority = 'P2';
const triage = {
  ...t,
  priority,
  team: TEAM_BY_CATEGORY[t.category],
  needs_human: t.confidence === 'low' || t.category === 'other' || errors.length > 0,
  classifier: errors.length ? 'fallback' : 'claude',
};

// Jira issue in Atlassian Document Format
const text = (s, bold) => (bold ? { type: 'text', text: s, marks: [{ type: 'strong' }] } : { type: 'text', text: s });
const line = (label, value) => ({ type: 'paragraph', content: [text(`${label}: `, true), text(String(value || '-'))] });
const bodyParagraphs = ticket.body.split('\\n').filter((l) => l.trim()).map((l) => ({ type: 'paragraph', content: [text(l)] }));
const jiraRequest = {
  fields: {
    project: { key: settings.jiraProjectKey },
    issuetype: { name: settings.jiraIssueType },
    summary: `[${priority}] ${triage.title}`.slice(0, 250),
    labels: ['ai-triage', triage.category, priority.toLowerCase(), triage.ticket_type],
    description: {
      type: 'doc', version: 1,
      content: [
        { type: 'heading', attrs: { level: 3 }, content: [text('AI triage')] },
        line('Summary', triage.summary),
        line('Type / category', `${triage.ticket_type} / ${triage.category}`),
        line('Impact / urgency', `${triage.impact} / ${triage.urgency} -> ${priority}`),
        line('Team', triage.team),
        line('Needs human review', triage.needs_human ? 'yes' : 'no'),
        line('Why', triage.reasoning),
        line('Suggested reply', triage.suggested_reply),
        { type: 'heading', attrs: { level: 3 }, content: [text('Original request')] },
        line('From', `${ticket.requester || 'unknown'} via ${ticket.source}`),
        line('Subject', ticket.subject),
        ...bodyParagraphs,
      ],
    },
  },
};
return [{ json: { ticket, triage, jiraRequest, errors } }];
"""

CHAT_JS = """\
// Build the Teams or Slack message. Works whether the Jira node ran, failed or is deactivated.
const settings = $('Settings').first().json;
const { ticket, triage, errors } = $('Apply rules').first().json;
const jira = $input.first().json;
const allErrors = [...errors];
const short = (e) => String(typeof e === 'string' ? e : (e && e.message) || JSON.stringify(e)).slice(0, 300);
let external = null;
if (jira.key) {
  external = { system: 'jira', key: jira.key, url: `${settings.jiraBaseUrl}/browse/${jira.key}` };
} else if (jira.error) {
  allErrors.push(`ticket system: ${short(jira.error)}`);
}

const EMOJI = { P1: '🔴', P2: '🟠', P3: '🟡', P4: '🟢' };
const headline = `${EMOJI[triage.priority]} ${triage.priority} · ${triage.title}`;
let chatPayload;
if (settings.chatType === 'slack') {
  const link = external ? `<${external.url}|${external.key}>` : '-';
  const msg = [
    `*${headline}*`,
    `*Team:* ${triage.team}   *Category:* ${triage.category} (${triage.ticket_type})`,
    `*Impact / urgency:* ${triage.impact} / ${triage.urgency}   *Ticket:* ${link}`,
    `*Needs human:* ${triage.needs_human ? 'yes' : 'no'}`,
    triage.summary,
  ].join('\\n');
  chatPayload = { text: msg, blocks: [{ type: 'section', text: { type: 'mrkdwn', text: msg } }] };
} else {
  const card = {
    $schema: 'http://adaptivecards.io/schemas/adaptive-card.json',
    type: 'AdaptiveCard', version: '1.4',
    body: [
      { type: 'TextBlock', text: headline, weight: 'Bolder', size: 'Medium', wrap: true },
      { type: 'FactSet', facts: [
        { title: 'Team', value: triage.team },
        { title: 'Category', value: `${triage.category} (${triage.ticket_type})` },
        { title: 'Impact / urgency', value: `${triage.impact} / ${triage.urgency}` },
        { title: 'Ticket', value: external ? external.key : 'not created' },
        { title: 'Needs human', value: triage.needs_human ? 'yes' : 'no' },
      ] },
      { type: 'TextBlock', text: triage.summary, wrap: true },
    ],
  };
  if (external) card.actions = [{ type: 'Action.OpenUrl', title: `Open ${external.key}`, url: external.url }];
  chatPayload = { type: 'message', attachments: [{ contentType: 'application/vnd.microsoft.card.adaptive', contentUrl: null, content: card }] };
}
return [{ json: { ticket, triage, external, errors: allErrors, chatPayload } }];
"""

RESULT_JS = """\
// Collect the outcome. This is what the webhook answers and what gets logged.
const { ticket, triage, external, errors } = $('Build chat message').first().json;
const out = $input.first().json;
const allErrors = [...errors];
const short = (e) => String(typeof e === 'string' ? e : (e && e.message) || JSON.stringify(e)).slice(0, 300);
if (out.error) allErrors.push(`notify: ${short(out.error)}`);
// If the notify node is deactivated, its input passes through unchanged (it still has chatPayload).
const notified = !out.error && !out.chatPayload;
return [{ json: { ticket, triage, external, notified, errors: allErrors } }];
"""

LOG_SQL = (
    "INSERT INTO tickets (source, requester, subject, body, title, summary, ticket_type, category, "
    "impact, urgency, priority, team, language, affected_system, confidence, needs_human, classifier, "
    "external_system, external_key, external_url, notified, errors)\n"
    "SELECT r.ticket->>'source', r.ticket->>'requester', r.ticket->>'subject', r.ticket->>'body',\n"
    "  r.triage->>'title', r.triage->>'summary', r.triage->>'ticket_type', r.triage->>'category',\n"
    "  r.triage->>'impact', r.triage->>'urgency', r.triage->>'priority', r.triage->>'team',\n"
    "  r.triage->>'language', r.triage->>'affected_system', r.triage->>'confidence',\n"
    "  (r.triage->>'needs_human')::boolean, r.triage->>'classifier',\n"
    "  r.external->>'system', r.external->>'key', r.external->>'url', r.notified, array_to_string(r.errors, '; ')\n"
    "FROM jsonb_to_record($1::jsonb) AS r(ticket jsonb, triage jsonb, external jsonb, notified boolean, errors text[]);"
)


def js(template: str, **values: object) -> str:
    for key, value in values.items():
        template = template.replace(f"__{key}__", json.dumps(value, ensure_ascii=False, indent=2))
    return template


def node(name, type_, version, position, parameters, **extra):
    return {"parameters": parameters, "name": name, "type": type_, "typeVersion": version,
            "position": position, "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"ticket-triage/{name}")), **extra}


def code_node(name, position, code):
    return node(name, "n8n-nodes-base.code", 2, position, {"jsCode": code})


def build() -> dict:
    schema = to_json_output_format(LLMTriage)["schema"]
    matrix = {f"{i}/{u}": p for (i, u), p in PRIORITY_MATRIX.items()}

    nodes = [
        node("Ticket webhook", "n8n-nodes-base.webhook", 2, [0, 0],
             {"httpMethod": "POST", "path": "ticket-triage", "responseMode": "responseNode", "options": {}},
             webhookId=str(uuid.uuid5(uuid.NAMESPACE_URL, "ticket-triage/webhook"))),
        code_node("Settings", [220, 0], SETTINGS_JS),
        code_node("Prepare Claude request", [440, 0], js(PREPARE_JS, SYSTEM_PROMPT=SYSTEM_PROMPT, SCHEMA=schema)),
        node("Claude: triage", "n8n-nodes-base.httpRequest", 4.2, [660, 0], {
            "method": "POST",
            "url": "={{ $('Settings').first().json.anthropicUrl }}",
            "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "sendHeaders": True,
            "headerParameters": {"parameters": [
                {"name": "anthropic-version", "value": "2026-10-21"},
                {"name": "anthropic-beta", "value": "server-side-fallback-2026-07-01"},
            ]},
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify($json.claudeRequest) }}",
            "options": {"timeout": 120000},
        }, onError="continueRegularOutput", retryOnFail=True, maxTries=2),
        code_node("Apply rules", [880, 0],
                  js(RULES_JS, MATRIX=matrix, TEAMS=TEAM_BY_CATEGORY)),
        node("Jira: create issue", "n8n-nodes-base.httpRequest", 4.2, [1100, 0], {
            "method": "POST",
            "url": "={{ $('Settings').first().json.jiraBaseUrl }}/rest/api/3/issue",
            "authentication": "genericCredentialType",
            "genericAuthType": "httpBasicAuth",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify($json.jiraRequest) }}",
            "options": {},
        }, onError="continueRegularOutput"),
        code_node("Build chat message", [1320, 0], CHAT_JS),
        node("Teams / Slack: notify", "n8n-nodes-base.httpRequest", 4.2, [1540, 0], {
            "method": "POST",
            "url": "={{ $('Settings').first().json.chatWebhookUrl }}",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify($json.chatPayload) }}",
            "options": {},
        }, onError="continueRegularOutput"),
        code_node("Build result", [1760, 0], RESULT_JS),
        node("Log to Postgres", "n8n-nodes-base.postgres", 2.5, [1980, 0], {
            "operation": "executeQuery",
            "query": LOG_SQL,
            "options": {"queryReplacement": "={{ [JSON.stringify($json)] }}"},
        }, disabled=True, onError="continueRegularOutput"),
        node("Respond to webhook", "n8n-nodes-base.respondToWebhook", 1.1, [2200, 0], {
            "respondWith": "json",
            "responseBody": "={{ $('Build result').first().json }}",
            "options": {},
        }),
    ]
    order = [n["name"] for n in nodes]
    connections = {
        a: {"main": [[{"node": b, "type": "main", "index": 0}]]} for a, b in zip(order, order[1:])
    }
    return {
        "name": "AI ticket triage",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
    }


# --- Power Automate templates ----------------------------------------------------------
# "@{...}" is Power Automate's expression syntax. Paste each template into a Compose action;
# the action names in the expressions must match the names used in docs/power-automate.md.
P = "body('Parse_triage')"


def power_automate_templates() -> dict[str, object]:
    schema = to_json_output_format(LLMTriage)["schema"]
    request = {
        "model": "claude-opus-5-5",
        "max_tokens": 8000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": "@{outputs('Ticket_text')}"}],
        "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        "fallbacks": "default",
    }
    rules = {
        "matrix": {f"{i}/{u}": p for (i, u), p in PRIORITY_MATRIX.items()},
        "teams": TEAM_BY_CATEGORY,
    }
    jira_issue = {
        "fields": {
            "project": {"key": "IT"},
            "issuetype": {"name": "Task"},
            "summary": f"[@{{outputs('Priority')}}] @{{{P}?['title']}}",
            "labels": ["ai-triage", f"@{{{P}?['category']}}", "@{toLower(outputs('Priority'))}"],
            "description": {
                "type": "doc",
                "version": 1,
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": f"Summary: @{{{P}?['summary']}}"}]},
                    {"type": "paragraph", "content": [{"type": "text", "text":
                        f"Team: @{{outputs('Team')}} | Type: @{{{P}?['ticket_type']}} | "
                        f"Impact / urgency: @{{{P}?['impact']}} / @{{{P}?['urgency']}}"}]},
                    {"type": "paragraph", "content": [{"type": "text", "text":
                        f"Needs human review: @{{outputs('Needs_human')}} | Why: @{{{P}?['reasoning']}}"}]},
                    {"type": "paragraph", "content": [{"type": "text", "text":
                        f"Suggested reply: @{{{P}?['suggested_reply']}}"}]},
                    {"type": "paragraph", "content": [{"type": "text", "text": "Original request: @{outputs('Ticket_text')}"}]},
                ],
            },
        }
    }
    teams_card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {"type": "TextBlock", "text": f"@{{outputs('Priority')}} · @{{{P}?['title']}}",
             "weight": "Bolder", "size": "Medium", "wrap": True},
            {"type": "FactSet", "facts": [
                {"title": "Team", "value": "@{outputs('Team')}"},
                {"title": "Category", "value": f"@{{{P}?['category']}} (@{{{P}?['ticket_type']}})"},
                {"title": "Impact / urgency", "value": f"@{{{P}?['impact']}} / @{{{P}?['urgency']}}"},
                {"title": "Ticket", "value": "@{body('Create_Jira_issue')?['key']}"},
                {"title": "Needs human", "value": "@{outputs('Needs_human')}"},
            ]},
            {"type": "TextBlock", "text": f"@{{{P}?['summary']}}", "wrap": True},
        ],
    }
    return {
        "1-claude-request.json": request,
        "2-triage-schema.json": schema,
        "3-rules.json": rules,
        "4-jira-issue.json": jira_issue,
        "5-teams-card.json": teams_card,
    }


if __name__ == "__main__":
    N8N_OUT.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {N8N_OUT.relative_to(ROOT)}")
    PA_DIR.mkdir(exist_ok=True)
    for name, content in power_automate_templates().items():
        path = PA_DIR / name
        path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")
