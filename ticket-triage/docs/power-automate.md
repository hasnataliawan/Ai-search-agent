# The Power Automate version (build it yourself: good PL-900 practice)

A Power Automate flow can't be exported from this repository in a form that imports cleanly into
every environment. Build it by hand with this guide instead. It takes 1–2 hours, and building it yourself is the point:
it is exactly the work the Power Platform job ads describe. The JSON templates in `power-automate/` save you the typing.

## What you need

- A **work or school** Microsoft account (Outlook, Teams, OneDrive). A personal outlook.com account won't work.
- **Premium connectors** for the *HTTP* action: either the free **Power Apps Developer Plan** (a developer
  environment for learning and testing) or a Power Automate Premium trial.
- A Claude API key, and optionally a Jira site and API token (see `connectors.md`).

## The flow

```
Trigger (manual for testing → email later)
Ticket text (Compose)
Scope "Try"
  Claude request (Compose) → Call Claude (HTTP) → Filter text block (Filter array) → Parse triage (Parse JSON)
  Rules (Compose) → Matrix priority → Priority → Team → Needs human (Compose)
  Create Jira issue (HTTP) → Teams card (Compose) → Post card in a chat or channel (Teams)
  Add a row into a table (Excel)
Scope "Catch" (runs only if Try failed) → Post message in a chat or channel: "triage manually"
```

**Use these action names exactly** (rename each action after adding it). Power Automate refers to an action by
its name with spaces turned into underscores, and the templates use those names: *Ticket text* becomes
`outputs('Ticket_text')`.

## Steps

### 1. Trigger
Start with **Manually trigger a flow** and add two text inputs: `Subject` and `Body`. This lets you test with the
sample tickets in `data/sample_tickets.jsonl` without sending emails. Later, replace it with
**When a new email arrives (V3)** (Office 365 Outlook) on a folder such as *IT support*, followed by
**Html to text** (Content Conversion) for the email body.

### 2. Ticket text (Compose)
Type this, inserting the trigger's dynamic content where shown:

```
<ticket>
<subject>[Subject]</subject>
<body>
[Body]
</body>
</ticket>
```

> Power Automate expressions don't support regular expressions, so this version does **not** remove personal
> data. Test it with fake data, or put the Python service in front of it. Say this in interviews: it shows you
> know where the risk is.

### 3. Scope "Try"
Add a **Scope** named `Try` and put steps 4–9 inside it.

### 4. Call Claude
- **Claude request** (Compose): paste the contents of `power-automate/1-claude-request.json`.
- **Call Claude** (HTTP):
  - Method `POST`, URI `https://api.anthropic.com/v1/messages`
  - Headers: `x-api-key` = your key, `anthropic-version` = `2026-10-21`,
    `anthropic-beta` = `server-side-fallback-2026-07-01`, `content-type` = `application/json`
  - Body: `outputs('Claude_request')` (Expression tab)
  - In the action's **Settings**, turn on **Secure inputs** and **Secure outputs**, so the key and the ticket text
    don't appear in the run history. (In a real company the key goes in Azure Key Vault or an environment variable.)
- **Filter text block** (Filter array): From `body('Call_Claude')?['content']`; condition `item()?['type']` is equal
  to `text`.
- **Parse triage** (Parse JSON): Content `json(first(body('Filter_text_block'))?['text'])`; Schema: paste
  `power-automate/2-triage-schema.json`.

### 5. Business rules (Compose actions)
| Action | Input (Expression tab) |
|---|---|
| Rules | paste `power-automate/3-rules.json` |
| Matrix priority | `outputs('Rules')?['matrix']?[concat(body('Parse_triage')?['impact'], '/', body('Parse_triage')?['urgency'])]` |
| Priority | `if(and(equals(body('Parse_triage')?['category'], 'security'), equals(body('Parse_triage')?['ticket_type'], 'incident'), contains(createArray('P3', 'P4'), outputs('Matrix_priority'))), 'P2', outputs('Matrix_priority'))` |
| Team | `outputs('Rules')?['teams']?[body('Parse_triage')?['category']]` |
| Needs human | `or(equals(body('Parse_triage')?['confidence'], 'low'), equals(body('Parse_triage')?['category'], 'other'))` |

These are the same rules as `triage/rules.py`: the model reports impact and urgency, and the flow decides the priority.

### 6. Create Jira issue (HTTP)
- Method `POST`, URI `https://YOUR-SITE.atlassian.net/rest/api/3/issue`
- Authentication: **Basic**, Username = your Atlassian email, Password = your Jira API token
- Body: paste `power-automate/4-jira-issue.json` and change `IT` / `Task` to your project key and issue type.

(Alternative: the built-in **Jira** connector's *Create a new issue* action. It's easier to click together, but you
learn less about REST APIs.)

### 7. Teams card
- **Teams card** (Compose): paste `power-automate/5-teams-card.json`.
- **Post card in a chat or channel** (Microsoft Teams): Post as *Flow bot*, Post in *Channel*, pick the team and
  channel, Adaptive Card = `outputs('Teams_card')`.

### 8. Log the ticket (Excel)
Create `tickets.xlsx` in OneDrive with a table named `Tickets` and these columns:
`Created, Subject, Title, Category, Type, Impact, Urgency, Priority, Team, NeedsHuman, JiraKey, Language`.
Add **Add a row into a table** (Excel Online (Business)) and map each column: `utcNow()`, the trigger subject,
`body('Parse_triage')?['title']`, `outputs('Priority')`, `body('Create_Jira_issue')?['key']`, and so on.
Power BI reads this table (see `power-bi.md`).

### 9. Catch: never lose a ticket
Add a second **Scope** named `Catch` *after* `Try`. In its menu, choose **Configure run after** and tick
**has failed** and **has timed out** (untick *is successful*). Inside, add **Post message in a chat or channel**:

```
AI triage failed. Please triage this request manually:
[Subject]
Run: @{concat('https://make.powerautomate.com/environments/', workflow()?['tags']?['environmentName'], '/flows/', workflow()?['name'], '/runs/', workflow()?['run']?['name'])}
```

This Try/Catch pattern with Scopes is a standard Power Automate practice, and a good interview answer to
"how do you handle errors in flows?".

### 10. Optional: a reply approved by a person
After Parse triage, add **Start and wait for an approval** (Approve/Reject – First to respond) with the
`suggested_reply` in Details. Then add a **Condition** on Outcome = `Approve` → **Reply to email (V3)**
with the suggested reply. The AI drafts the reply, and a person approves it before it goes out.

## Test it
Run the flow manually with 5–10 sample tickets from `data/sample_tickets.jsonl` and compare the priority
with the `expected` labels. Then switch to the email trigger and send real test emails.

## What to show in your portfolio
- A screenshot of the whole flow (collapsed scopes) and of a successful run.
- The Teams card in the channel and the Jira issue it created.
- One sentence on licensing: HTTP is a premium connector, so the flow needs a Premium licence in production.
