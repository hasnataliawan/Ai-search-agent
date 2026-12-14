# Demo video and interview guide

## 2-minute demo (record it with Loom, Teams or OBS)

| Time | Show | Say |
|---|---|---|
| 0:00 | The README diagram | "Service desks get requests by email in English and Finnish. Someone reads each one, picks a category and priority, and routes it. That's slow and inconsistent. I automated the first-line triage." |
| 0:15 | The form: send the Finnish printer ticket (t17) | "This request is in Finnish. Within seconds it has a priority, a team, an English summary for the agent and a reply in Finnish." |
| 0:40 | The Jira issue and the Teams card | "It creates the Jira ticket through the REST API and posts a card in Teams with a link." |
| 1:00 | The dashboard or Power BI | "Everything is logged, so the service desk sees volume by category and priority, and how often a person had to step in." |
| 1:15 | `triage/rules.py` and ticket t28 | "The AI reports facts like impact and urgency. The priority comes from an ITIL matrix in code, so it's predictable. Personal data is removed first. This ticket tries a prompt injection, and it's still handled as a normal mouse request." (Check that it is before you record.) |
| 1:40 | The eval report | "I measure it: on 33 labelled tickets Claude gets X% of categories right against Y% for a keyword baseline. If the API fails, the ticket is still created and flagged for a person." |
| 1:55 | The repository | "The same flow is also built in n8n and Power Automate." |

Use the real numbers from your own eval run. Never show keys, tokens or real people's data in the video.

## CV and LinkedIn bullet (fill in your numbers)

> Built an AI ticket-triage automation (Python, Claude API, n8n, Power Automate) that classifies IT requests in
> English and Finnish, sets ITIL priority, creates Jira/ServiceNow tickets and posts Teams alerts. It reached X% category
> accuracy on a labelled test set (keyword baseline: Y%), with PII redaction and a fallback that never loses a ticket.

## Talking points by role

| Role | What to point at |
|---|---|
| **Modirum, Junior Delivery & Support Engineer** | Troubleshooting flow, APIs and webhooks, using AI to make support faster, what happens when a dependency fails |
| **M-Files, AI Solutions Engineer** | Structured outputs, evals, prompt-injection test, PII redaction, webhooks, building automations for business teams |
| **UPM, ITSM & ServiceNow trainee** | ITIL impact × urgency → priority, ServiceNow Table API, the `affected_system` field as a start towards CMDB data quality |
| **UPM, Business Process Modelling / Greenstep** | Power Automate version with Try/Catch scopes and approvals, Power BI report, before/after BPMN diagrams |
| **n8n, Customer Success** | The n8n workflow, how you'd onboard a customer to it, how to explain the nodes to a non-technical user |

## Questions to be ready for

- **Why not let the AI decide the priority?** Rules in code are consistent, auditable and easy to change. The AI
  is good at reading messy text, and that's what it does here.
- **How do you know it works?** A labelled test set, accuracy per field, a list of every mistake, and a comparison
  with a simple baseline. In production you'd also track the needs-human rate and how often agents change the AI's
  category.
- **What about GDPR?** Personal data is removed before the API call, and only redacted text is stored. In a company
  you'd also check the provider's data processing terms and where the data is processed.
- **What if the API is down?** It retries once, then creates a "manual triage" ticket and logs the error. No
  request is lost.
- **What does it cost?** Around 1–3 cents per ticket at medium effort (measure it). The eval shows whether a lower
  effort setting keeps the same accuracy for less money.
- **What would you build next?** An email trigger, a draft reply approved by a person, using the agent's corrections as new
  eval data, and a knowledge-base search so the reply can include a fix for common problems.

## Draw the process (BPMN, 30 minutes, adds a lot)

Use bpmn.io (free) and save the diagrams as PNG in `docs/`:

- **Before:** email arrives → agent reads it → agent picks a category and priority → agent creates the Jira ticket → agent
  forwards it to the team → team starts work.
- **After:** email arrives → automated triage (redact → AI → rules) → ticket created and team notified → gateway
  "needs human?" → yes: agent reviews / no: team starts work.

Put both in your portfolio with one line: "removes N manual steps per ticket".
