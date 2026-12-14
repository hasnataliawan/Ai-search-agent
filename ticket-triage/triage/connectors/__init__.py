"""Connectors to outside systems, chosen from the settings."""

from __future__ import annotations

from ..config import Settings
from .base import ConnectorError, DryRunTicketSystem, TicketSystem
from .chat import NullNotifier, WebhookNotifier
from .jira import JiraTicketSystem
from .servicenow import ServiceNowTicketSystem


def build_ticket_system(settings: Settings) -> TicketSystem:
    if settings.ticket_system == "jira":
        return JiraTicketSystem(
            base_url=settings.jira_base_url,
            email=settings.jira_email,
            api_token=settings.jira_api_token,
            project_key=settings.jira_project_key,
            issue_type=settings.jira_issue_type,
            set_priority=settings.jira_set_priority,
        )
    if settings.ticket_system == "servicenow":
        return ServiceNowTicketSystem(
            instance_url=settings.servicenow_instance,
            user=settings.servicenow_user,
            password=settings.servicenow_password,
        )
    if settings.ticket_system in {"", "none"}:
        return DryRunTicketSystem()
    raise ConnectorError(f"TICKET_SYSTEM must be none, jira or servicenow, not {settings.ticket_system!r}")


def build_notifier(settings: Settings) -> WebhookNotifier | NullNotifier:
    if settings.chat_webhook_url:
        return WebhookNotifier(settings.chat_webhook_url, settings.chat_type)
    return NullNotifier()


__all__ = [
    "ConnectorError",
    "DryRunTicketSystem",
    "JiraTicketSystem",
    "NullNotifier",
    "ServiceNowTicketSystem",
    "WebhookNotifier",
    "build_notifier",
    "build_ticket_system",
]
