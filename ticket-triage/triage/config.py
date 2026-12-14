"""Settings read from environment variables (or a .env file in the project folder)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _claude_credentials_present() -> bool:
    """True if an API key, auth token or `ant auth login` profile is available."""
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


@dataclass
class Settings:
    classifier: str = "auto"  # auto | claude | baseline
    model: str = "claude-opus-5-5"
    effort: str = "medium"
    redact_pii: bool = True
    db_path: str = "triage.db"

    ticket_system: str = "none"  # none | jira | servicenow
    jira_base_url: str = ""
    jira_email: str = ""
    jira_api_token: str = ""
    jira_project_key: str = ""
    jira_issue_type: str = "Task"
    jira_set_priority: bool = False
    servicenow_instance: str = ""
    servicenow_user: str = ""
    servicenow_password: str = ""

    chat_type: str = "teams"  # teams | slack
    chat_webhook_url: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        return cls(
            classifier=os.getenv("TRIAGE_CLASSIFIER", "auto"),
            model=os.getenv("TRIAGE_MODEL", "claude-opus-5-5"),
            effort=os.getenv("TRIAGE_EFFORT", "medium"),
            redact_pii=_flag("REDACT_PII", True),
            db_path=os.getenv("TRIAGE_DB", "triage.db"),
            ticket_system=os.getenv("TICKET_SYSTEM", "none"),
            jira_base_url=os.getenv("JIRA_BASE_URL", "").rstrip("/"),
            jira_email=os.getenv("JIRA_EMAIL", ""),
            jira_api_token=os.getenv("JIRA_API_TOKEN", ""),
            jira_project_key=os.getenv("JIRA_PROJECT_KEY", ""),
            jira_issue_type=os.getenv("JIRA_ISSUE_TYPE", "Task"),
            jira_set_priority=_flag("JIRA_SET_PRIORITY", False),
            servicenow_instance=os.getenv("SERVICENOW_INSTANCE", "").rstrip("/"),
            servicenow_user=os.getenv("SERVICENOW_USER", ""),
            servicenow_password=os.getenv("SERVICENOW_PASSWORD", ""),
            chat_type=os.getenv("CHAT_TYPE", "teams"),
            chat_webhook_url=os.getenv("CHAT_WEBHOOK_URL", ""),
        )

    def resolved_classifier(self) -> str:
        if self.classifier == "auto":
            return "claude" if _claude_credentials_present() else "baseline"
        return self.classifier
