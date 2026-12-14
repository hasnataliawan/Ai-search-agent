# The n8n version

`n8n/ticket-triage.workflow.json` does the same job as the Python app, as an n8n workflow you can open
and change visually. It was tested on n8n 2.50 (with mock Claude, Jira and Teams servers and a real Postgres).

```
Ticket webhook → Settings → Prepare Claude request → Claude: triage → Apply rules
  → Jira: create issue → Build chat message → Teams / Slack: notify → Build result
  → Log to Postgres (off by default) → Respond to webhook
```

| Node | What it does |
|---|---|
| Ticket webhook | Receives `POST /webhook/ticket-triage` with `{"requester", "subject", "body"}` |
| Settings | The values you edit: model, Jira site and project, Teams/Slack webhook URL |
| Prepare Claude request | Removes personal data and builds the API request (prompt and JSON schema) |
| Claude: triage | Calls the Claude Messages API with structured output. Retries once on failure |
| Apply rules | Reads the answer, computes priority and team, and builds the Jira issue. If Claude failed, it creates a "manual triage" ticket instead of stopping |
| Jira: create issue | Calls the Jira REST API. A failure is recorded but doesn't stop the flow |
| Build chat message | Builds a Teams Adaptive Card or a Slack message |
| Teams / Slack: notify | Posts the message to the channel |
| Build result | Collects the outcome and any errors |
| Log to Postgres | Inserts a row in the `tickets` table (enable it once Postgres is set up) |
| Respond to webhook | Returns the result as JSON |

The prompt, the JSON schema and the priority rules come from the Python code. If you change them in
Python, run `python tools/build_exports.py` to regenerate the workflow file, so both versions stay the same.

## 1. Run n8n

Option A, Docker (includes Postgres for the log):

```bash
docker compose up -d
```

Then open http://localhost:5678 and create the owner account.

Option B, without Docker: `npx n8n` (needs a recent Node.js; n8n 2.x needs Node 24 or newer). Option C: an
n8n Cloud trial.

## 2. Import the workflow

In n8n, open *Workflows*, choose *Import from file*, and select `n8n/ticket-triage.workflow.json`.

## 3. Create the credentials

| Node | Credential type | Values |
|---|---|---|
| Claude: triage | **Header Auth** | Name: `x-api-key`, Value: your Claude API key |
| Jira: create issue | **Basic Auth** | User: your Atlassian email, Password: your Jira API token |
| Log to Postgres | **Postgres** | Host `postgres` (Docker) or `localhost`, database `triage`, user `triage`, password from `docker-compose.yml` |

Open each node, choose *Create new credential*, and fill in the values. n8n stores them encrypted. Don't put keys
in the Settings node.

## 4. Edit the Settings node

Set `jiraBaseUrl`, `jiraProjectKey`, `jiraIssueType`, `chatType` and `chatWebhookUrl`.
If you don't use Jira or Teams yet, deactivate that node (right-click → *Deactivate*). The flow still works.

## 5. Test it

Click *Execute workflow* (this listens on the test URL), then send a ticket:

```bash
curl -X POST http://localhost:5678/webhook-test/ticket-triage \
  -H "Content-Type: application/json" \
  -d '{"requester":"aino@example.com","subject":"VPN down","body":"Nobody in the Joensuu office can connect to the VPN since 9:00."}'
```

When it works, *Publish* the workflow and use the production URL `/webhook/ticket-triage`.
To send all 33 sample tickets:

```bash
python -c "import json,urllib.request as u
for l in open('data/sample_tickets.jsonl'):
    t=json.loads(l); r=u.Request('http://localhost:5678/webhook/ticket-triage', json.dumps(t).encode(), {'Content-Type':'application/json'})
    print(t['id'], json.load(u.urlopen(r))['triage']['priority'])"
```

## 6. Turn on the Postgres log

With Docker, the `tickets` table is created automatically from `sql/schema.sql`. Otherwise run that file once.
Then activate the *Log to Postgres* node and pick its credential. Power BI can read the table directly
(see `power-bi.md`).

## Ideas to extend it (good n8n portfolio material)

- Replace the webhook with an **Email Trigger (IMAP)** or a **Microsoft Outlook trigger**, so emails to a support inbox
  become tickets.
- Add an **IF** node: when `needs_human` is true, also send a direct message to the on-call person.
- Send `suggested_reply` back to the requester as a **draft** email, so a person approves it before it goes out.
- Publish the workflow as a template on the n8n community site and link it on your CV.
