import pytest

from triage.models import TicketIn
from triage.redact import redact_text, redact_ticket
from triage.rules import PRIORITY_MATRIX, compute_priority, finalize


@pytest.mark.parametrize(
    "impact,urgency,expected",
    [("high", "high", "P1"), ("medium", "high", "P2"), ("low", "high", "P3"), ("low", "low", "P4")],
)
def test_priority_matrix(impact, urgency, expected):
    assert compute_priority(impact, urgency) == expected


def test_matrix_covers_every_combination():
    levels = ["high", "medium", "low"]
    assert {(i, u) for i in levels for u in levels} == set(PRIORITY_MATRIX)


def test_finalize_sets_team_and_priority(llm_answer):
    result = finalize(llm_answer, "claude")
    assert result.priority == "P1"
    assert result.team == "Network Team"
    assert result.needs_human is False


def test_security_incident_is_at_least_p2(llm_answer):
    answer = llm_answer.model_copy(update={"category": "security", "impact": "low", "urgency": "low"})
    assert finalize(answer, "claude").priority == "P2"


def test_security_question_keeps_matrix_priority(llm_answer):
    answer = llm_answer.model_copy(
        update={"category": "security", "ticket_type": "question", "impact": "low", "urgency": "low"}
    )
    assert finalize(answer, "claude").priority == "P4"


def test_low_confidence_or_other_needs_human(llm_answer):
    assert finalize(llm_answer.model_copy(update={"confidence": "low"}), "claude").needs_human
    assert finalize(llm_answer.model_copy(update={"category": "other"}), "claude").needs_human


@pytest.mark.parametrize(
    "text,hidden,marker",
    [
        ("mail me at aino.korhonen@example.com", "aino.korhonen@example.com", "[EMAIL]"),
        ("call +358 40 123 4567 today", "123 4567", "[PHONE]"),
        ("number 040-1234567", "1234567", "[PHONE]"),
        ("hetu 010190-123A", "010190-123A", "[PERSONAL_ID]"),
        ("pay to FI21 1234 5600 0007 85", "5600", "[IBAN]"),
        ("Kokeilin salasanaa: Kesa2024! mutta", "Kesa2024!", "[PASSWORD]"),
        ("my password = hunter2", "hunter2", "[PASSWORD]"),
    ],
)
def test_redaction(text, hidden, marker):
    out = redact_text(text)
    assert hidden not in out
    assert marker in out


def test_redaction_keeps_normal_text():
    text = "Run-time error 1004 in Python 3.12 since 10:15 on floor 2, 25 people affected"
    assert redact_text(text) == text


def test_redact_ticket_keeps_requester():
    t = redact_ticket(TicketIn(requester="a@example.com", subject="x", body="b@example.com"))
    assert t.requester == "a@example.com"
    assert t.body == "[EMAIL]"
