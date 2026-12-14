"""Data shapes shared by every part of the pipeline."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "access",
    "hardware",
    "software",
    "network",
    "email_collaboration",
    "security",
    "other",
]
TicketType = Literal["incident", "service_request", "question"]
Level = Literal["high", "medium", "low"]
Priority = Literal["P1", "P2", "P3", "P4"]


class TicketIn(BaseModel):
    """A support request as it arrives (from a form, webhook, email or the CLI)."""

    requester: str = Field(default="", description="Name or email of the person asking for help")
    subject: str = ""
    body: str
    source: str = "webhook"


class LLMTriage(BaseModel):
    """What the model returns. Facts only: business rules (priority, team) are decided in code."""

    title: str = Field(description="Short ticket title in English, max 10 words")
    summary: str = Field(description="2-3 sentence summary in English for the support agent")
    ticket_type: TicketType = Field(
        description="incident = something is broken; service_request = asking for something new; "
        "question = asking how/whether to do something"
    )
    category: Category
    impact: Level = Field(
        description="How many people or how much of the business is affected: "
        "high = whole site, department, customers or a security/data breach; "
        "medium = a team, floor or several people; low = one person"
    )
    urgency: Level = Field(
        description="How time-critical it is: high = work is blocked now or a deadline is today; "
        "medium = degraded or needed within days; low = a workaround exists or no hurry"
    )
    language: str = Field(description="ISO 639-1 code of the language the requester wrote in, e.g. en, fi, sv")
    affected_system: str = Field(description="The system, app or device involved, or an empty string if unknown")
    suggested_reply: str = Field(
        description="A short, friendly first reply to the requester in their own language. "
        "Never ask for passwords. Do not promise a fix time."
    )
    confidence: Level = Field(description="How sure you are about category and priority")
    reasoning: str = Field(description="One sentence explaining the category, impact and urgency choice")


class TriageResult(LLMTriage):
    """The model's answer plus the fields decided by business rules."""

    priority: Priority
    team: str
    needs_human: bool
    classifier: Literal["claude", "baseline"]


class ExternalTicket(BaseModel):
    """A ticket created in Jira, ServiceNow or the dry-run system."""

    system: str
    key: str
    url: str = ""


class ProcessedTicket(BaseModel):
    """Everything the pipeline produced for one request."""

    id: int | None = None
    ticket: TicketIn
    triage: TriageResult
    external: ExternalTicket | None = None
    notified: bool = False
    errors: list[str] = Field(default_factory=list)
