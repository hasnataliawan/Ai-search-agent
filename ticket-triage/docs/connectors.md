# Setting up the outside services (all have free options)

You don't need any of these to try the project. With `TICKET_SYSTEM=none` and no chat webhook it runs
as a dry run, and with `TRIAGE_CLASSIFIER=baseline` it runs without an AI key. Add the services one at a time.

## Claude API

- **Python version:** sign in once with the Anthropic CLI: `ant auth login` (installation instructions are in the
  CLI quickstart at platform.claude.com/docs). The SDK picks the sign-in up automatically. The alternative is an
  API key in `ANTHROPIC_API_KEY`.
- **n8n and Power Automate:** these need a real API key. In the Claude Console (platform.claude.com) open
  *API keys*, create one called `ticket-triage`, and store it only in the tool's credential store.
- API usage is billed to your Console organisation, separately from a claude.ai subscription.
- Rough cost: about 1–3 cents per ticket with Claude Opus 5.5 at medium effort (an estimate; check the usage page in
  the Console after your first runs). Running the 33-ticket eval costs well under 1 USD.

## Jira (free plan)

1. Create a free Atlassian account and a Jira site (`https://your-site.atlassian.net`). Jira Service Management
   is free for up to 3 agents and is the closest to a real service desk; a normal Jira project also works.
2. Create a project, e.g. key `IT`.
3. Check the issue type names under *Project settings → Issue types* (for example `Task`, or `[System] Incident`
   in a service project) and put the one you want in `JIRA_ISSUE_TYPE`.
4. Create an API token at *Atlassian account → Security → API tokens*. The username is your Atlassian email.
5. In `.env`: `TICKET_SYSTEM=jira`, plus `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` and `JIRA_PROJECT_KEY`.
6. If issue creation fails with "Field 'priority' cannot be set", leave `JIRA_SET_PRIORITY=false`. The priority is still
   in the title (`[P1] ...`) and in the labels.

## ServiceNow (free Personal Developer Instance)

This is worth doing if you apply for ITSM or ServiceNow roles.

1. Sign up at developer.servicenow.com and request a Personal Developer Instance. You get a URL like
   `https://dev12345.service-now.com` and an admin password.
2. In `.env`: `TICKET_SYSTEM=servicenow`, plus `SERVICENOW_INSTANCE`, `SERVICENOW_USER` and `SERVICENOW_PASSWORD`.
3. Tickets are created in the Incident table. ServiceNow works out the priority itself from impact and urgency, the same
   idea as `triage/rules.py`. Comparing the two is a good interview talking point.
4. Developer instances go to sleep when they aren't used. Wake yours from the developer portal before a demo.

## Microsoft Teams

You need a work or school Microsoft 365 account; a personal one won't work.

1. In the Teams channel, open the channel's *Workflows* menu and pick the template
   **"Post to a channel when a webhook request is received"**.
2. Choose the team and channel, finish the wizard, and copy the webhook URL.
3. In `.env`: `CHAT_TYPE=teams` and `CHAT_WEBHOOK_URL=<the URL>`.

(The old "Incoming Webhook" connector in Teams has been retired; Workflows replaces it. The message is sent as an
Adaptive Card.)

## Slack (alternative to Teams)

1. At api.slack.com/apps, create an app, turn on *Incoming Webhooks*, and add a webhook to a channel.
2. In `.env`: `CHAT_TYPE=slack` and `CHAT_WEBHOOK_URL=<the URL>`.

## Keep secrets out of Git

`.env` is in `.gitignore`. Never paste keys or tokens into code, screenshots, demo videos or chat messages.
If one leaks, revoke it and create a new one.
