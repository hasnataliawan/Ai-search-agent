"""Create issues in Jira Cloud / Jira Service Management through the REST API (v3)."""

from __future__ import annotations

import requests

from ..models import ExternalTicket, TicketIn, TriageResult
from .base import ConnectorError, check_response

PRIORITY_NAMES = {"P1": "Highest", "P2": "High", "P3": "Medium", "P4": "Low"}


def _text(text: str, bold: bool = False) -> dict:
    node: dict = {"type": "text", "text": text}
    if bold:
        node["marks"] = [{"type": "strong"}]
    return node


def _line(label: str, value: str) -> dict:
    return {"type": "paragraph", "content": [_text(f"{label}: ", bold=True), _text(value or "-")]}


def build_description(ticket: TicketIn, triage: TriageResult) -> dict:
    """Jira API v3 needs the description in Atlassian Document Format (ADF)."""
    body_paragraphs = [
        {"type": "paragraph", "content": [_text(line)]} for line in ticket.body.splitlines() if line.strip()
    ]
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "heading", "attrs": {"level": 3}, "content": [_text("AI triage")]},
            _line("Summary", triage.summary),
            _line("Type / category", f"{triage.ticket_type} / {triage.category}"),
            _line("Impact / urgency", f"{triage.impact} / {triage.urgency} -> {triage.priority}"),
            _line("Team", triage.team),
            _line("Needs human review", "yes" if triage.needs_human else "no"),
            _line("Why", triage.reasoning),
            _line("Suggested reply", triage.suggested_reply),
            {"type": "heading", "attrs": {"level": 3}, "content": [_text("Original request")]},
            _line("From", f"{ticket.requester or 'unknown'} via {ticket.source}"),
            _line("Subject", ticket.subject),
            *body_paragraphs,
        ],
    }


class JiraTicketSystem:
    name = "jira"

    def __init__(
        self,
        base_url: str,
        email: str,
        api_token: str,
        project_key: str,
        issue_type: str = "Task",
        set_priority: bool = False,
        session: requests.Session | None = None,
    ) -> None:
        if not (base_url and email and api_token and project_key):
            raise ConnectorError("Jira needs JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN and JIRA_PROJECT_KEY")
        self.base_url = base_url
        self.auth = (email, api_token)
        self.project_key = project_key
        self.issue_type = issue_type
        self.set_priority = set_priority
        self.session = session or requests.Session()

    def build_fields(self, ticket: TicketIn, triage: TriageResult) -> dict:
        fields = {
            "project": {"key": self.project_key},
            "issuetype": {"name": self.issue_type},
            "summary": f"[{triage.priority}] {triage.title}"[:250],
            "description": build_description(ticket, triage),
            "labels": ["ai-triage", triage.category, triage.priority.lower(), triage.ticket_type],
        }
        # Some Jira Service Management projects hide the priority field on create.
        if self.set_priority:
            fields["priority"] = {"name": PRIORITY_NAMES[triage.priority]}
        return fields

    def create(self, ticket: TicketIn, triage: TriageResult) -> ExternalTicket:
        response = self.session.post(
            f"{self.base_url}/rest/api/3/issue",
            auth=self.auth,
            json={"fields": self.build_fields(ticket, triage)},
            headers={"Accept": "application/json"},
            timeout=20,
        )
        check_response(response, "Jira create issue")
        key = response.json()["key"]
        return ExternalTicket(system="jira", key=key, url=f"{self.base_url}/browse/{key}")
