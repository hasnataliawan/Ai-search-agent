"""Business rules that stay in code, not in the prompt.

The model reports facts (impact, urgency, category). Code turns those facts into a
priority and a team. That keeps the decisions predictable, easy to explain to a
customer and easy to change without touching the prompt.
"""

from __future__ import annotations

from .models import LLMTriage, Priority, TriageResult

# ITIL-style impact x urgency matrix -> priority.
PRIORITY_MATRIX: dict[tuple[str, str], Priority] = {
    ("high", "high"): "P1",
    ("high", "medium"): "P2",
    ("medium", "high"): "P2",
    ("high", "low"): "P3",
    ("medium", "medium"): "P3",
    ("low", "high"): "P3",
    ("medium", "low"): "P4",
    ("low", "medium"): "P4",
    ("low", "low"): "P4",
}

# Which resolver group gets each category. Edit to match your organisation.
TEAM_BY_CATEGORY: dict[str, str] = {
    "access": "Identity & Access",
    "hardware": "Field Support",
    "software": "Application Support",
    "network": "Network Team",
    "email_collaboration": "Microsoft 365 Team",
    "security": "Security Team",
    "other": "Service Desk (manual triage)",
}

_PRIORITY_ORDER = ["P1", "P2", "P3", "P4"]


def compute_priority(impact: str, urgency: str) -> Priority:
    return PRIORITY_MATRIX[(impact, urgency)]


def finalize(llm: LLMTriage, classifier: str) -> TriageResult:
    """Apply the business rules to the model's answer."""
    priority = compute_priority(llm.impact, llm.urgency)

    # Rule: a security incident is never handled below P2.
    if llm.category == "security" and llm.ticket_type == "incident":
        priority = min(priority, "P2", key=_PRIORITY_ORDER.index)

    # Rule: a person checks anything the model is unsure about or could not categorise.
    needs_human = llm.confidence == "low" or llm.category == "other"

    return TriageResult(
        **llm.model_dump(),
        priority=priority,
        team=TEAM_BY_CATEGORY[llm.category],
        needs_human=needs_human,
        classifier=classifier,
    )
