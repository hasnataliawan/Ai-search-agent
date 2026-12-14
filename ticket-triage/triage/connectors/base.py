"""Shared pieces for the connectors."""

from __future__ import annotations

import uuid
from typing import Protocol

from ..models import ExternalTicket, TicketIn, TriageResult


class ConnectorError(Exception):
    """A call to an outside system (Jira, ServiceNow, Teams, Slack) failed."""


class TicketSystem(Protocol):
    name: str

    def create(self, ticket: TicketIn, triage: TriageResult) -> ExternalTicket: ...


class DryRunTicketSystem:
    """Pretends to create a ticket. Used when TICKET_SYSTEM=none."""

    name = "none"

    def create(self, ticket: TicketIn, triage: TriageResult) -> ExternalTicket:
        return ExternalTicket(system="dry-run", key=f"DRY-{uuid.uuid4().hex[:6].upper()}")


def check_response(response, what: str) -> None:
    if response.status_code >= 400:
        raise ConnectorError(f"{what} failed with HTTP {response.status_code}: {response.text[:300]}")


def plain_description(ticket: TicketIn, triage: TriageResult) -> str:
    """A text version of the triage, used by ServiceNow and in chat messages."""
    return (
        f"AI triage ({triage.classifier}, confidence {triage.confidence})\n"
        f"Type: {triage.ticket_type} | Category: {triage.category} | Team: {triage.team}\n"
        f"Impact: {triage.impact} | Urgency: {triage.urgency} | Priority: {triage.priority}\n"
        f"Needs human review: {'yes' if triage.needs_human else 'no'}\n"
        f"Summary: {triage.summary}\n"
        f"Why: {triage.reasoning}\n"
        f"Suggested reply: {triage.suggested_reply}\n\n"
        f"--- Original request (personal data redacted) ---\n"
        f"From: {ticket.requester or 'unknown'} via {ticket.source}\n"
        f"Subject: {ticket.subject}\n\n{ticket.body}"
    )
