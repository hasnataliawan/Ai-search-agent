"""Post a ticket summary to a Microsoft Teams or Slack channel through an incoming webhook.

Teams: create the webhook with the Workflows app, template "Post to a channel when a
webhook request is received". It expects an Adaptive Card wrapped in "attachments".
Slack: create an Incoming Webhook in a Slack app.
"""

from __future__ import annotations

import requests

from ..models import ExternalTicket, TicketIn, TriageResult
from .base import ConnectorError, check_response

PRIORITY_EMOJI = {"P1": "🔴", "P2": "🟠", "P3": "🟡", "P4": "🟢"}


def _headline(triage: TriageResult) -> str:
    return f"{PRIORITY_EMOJI[triage.priority]} {triage.priority} · {triage.title}"


def teams_payload(ticket: TicketIn, triage: TriageResult, external: ExternalTicket | None) -> dict:
    facts = [
        {"title": "Team", "value": triage.team},
        {"title": "Category", "value": f"{triage.category} ({triage.ticket_type})"},
        {"title": "Impact / urgency", "value": f"{triage.impact} / {triage.urgency}"},
        {"title": "Ticket", "value": external.key if external else "not created"},
        {"title": "Needs human", "value": "yes" if triage.needs_human else "no"},
    ]
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {"type": "TextBlock", "text": _headline(triage), "weight": "Bolder", "size": "Medium", "wrap": True},
            {"type": "FactSet", "facts": facts},
            {"type": "TextBlock", "text": triage.summary, "wrap": True},
        ],
    }
    if external and external.url:
        card["actions"] = [{"type": "Action.OpenUrl", "title": f"Open {external.key}", "url": external.url}]
    return {
        "type": "message",
        "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}
        ],
    }


def slack_payload(ticket: TicketIn, triage: TriageResult, external: ExternalTicket | None) -> dict:
    link = f"<{external.url}|{external.key}>" if external and external.url else (external.key if external else "-")
    lines = [
        f"*{_headline(triage)}*",
        f"*Team:* {triage.team}   *Category:* {triage.category} ({triage.ticket_type})",
        f"*Impact / urgency:* {triage.impact} / {triage.urgency}   *Ticket:* {link}",
        f"*Needs human:* {'yes' if triage.needs_human else 'no'}",
        triage.summary,
    ]
    text = "\n".join(lines)
    return {"text": text, "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]}


class WebhookNotifier:
    def __init__(self, url: str, kind: str = "teams", session: requests.Session | None = None) -> None:
        if kind not in {"teams", "slack"}:
            raise ConnectorError(f"CHAT_TYPE must be teams or slack, not {kind!r}")
        self.url = url
        self.kind = kind
        self.session = session or requests.Session()

    def notify(self, ticket: TicketIn, triage: TriageResult, external: ExternalTicket | None) -> bool:
        build = teams_payload if self.kind == "teams" else slack_payload
        response = self.session.post(self.url, json=build(ticket, triage, external), timeout=15)
        check_response(response, f"{self.kind} webhook")
        return True


class NullNotifier:
    """Used when no CHAT_WEBHOOK_URL is set."""

    def notify(self, ticket: TicketIn, triage: TriageResult, external: ExternalTicket | None) -> bool:
        return False
