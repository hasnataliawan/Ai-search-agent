import pytest
from anthropic.lib._parse._transform import to_json_output_format

from triage.classifier import BaselineClassifier, ClaudeClassifier, TriageError
from triage.models import LLMTriage, TicketIn

from .conftest import FakeAnthropic


def test_schema_is_accepted_by_the_sdk():
    fmt = to_json_output_format(LLMTriage)
    assert fmt["type"] == "json_schema"
    assert set(fmt["schema"]["required"]) == set(LLMTriage.model_fields)


def test_claude_request_shape(llm_answer):
    fake = FakeAnthropic(parsed=llm_answer)
    result = ClaudeClassifier(client=fake).classify(TicketIn(subject="VPN", body="VPN is down"))
    assert result == llm_answer
    kw = fake.kwargs
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_format"] is LLMTriage
    assert kw["output_config"] == {"effort": "medium"}
    assert kw["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in kw["betas"]
    assert "<ticket>" in kw["messages"][0]["content"]


@pytest.mark.parametrize("stop_reason,parsed", [("refusal", None), ("max_tokens", None), ("end_turn", None)])
def test_claude_bad_answers_raise(stop_reason, parsed):
    fake = FakeAnthropic(parsed=parsed, stop_reason=stop_reason)
    with pytest.raises(TriageError):
        ClaudeClassifier(client=fake).classify(TicketIn(body="x"))


@pytest.mark.parametrize(
    "subject,body,category,ticket_type",
    [
        ("VPN down", "Nobody in the office can connect to the VPN", "network", "incident"),
        ("Suspicious email", "I got a phishing email with a link", "security", "incident"),
        ("Licence", "Please assign me a Power BI licence", "software", "service_request"),
        ("Calendar", "How do I share my Outlook calendar?", "email_collaboration", "question"),
        ("HELP", "nothing works!!!", "other", "incident"),
    ],
)
def test_baseline(subject, body, category, ticket_type):
    r = BaselineClassifier().classify(TicketIn(subject=subject, body=body))
    assert (r.category, r.ticket_type) == (category, ticket_type)


def test_baseline_detects_finnish():
    r = BaselineClassifier().classify(TicketIn(subject="Salasana", body="Hei, en pääse kirjautumaan koneelle"))
    assert r.language == "fi"
    assert r.category == "access"


def test_baseline_matches_whole_words_only():
    # "sap" (the ERP) must not be found inside "asap"
    r = BaselineClassifier().classify(TicketIn(subject="HELP", body="nothing works!!! fix it asap"))
    assert r.category == "other"


def test_baseline_ignores_redaction_placeholders():
    r = BaselineClassifier().classify(TicketIn(subject="Salasana", body="Hei, en pääse kirjautumaan. Soita [PHONE]"))
    assert r.category == "access"
