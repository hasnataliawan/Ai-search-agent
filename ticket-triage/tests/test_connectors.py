import pytest

from triage.connectors import ConnectorError, JiraTicketSystem, ServiceNowTicketSystem, WebhookNotifier
from triage.connectors.chat import slack_payload, teams_payload
from triage.models import ExternalTicket, TicketIn
from triage.rules import finalize

from .conftest import FakeResponse, FakeSession

TICKET = TicketIn(requester="a@example.com", subject="VPN down", body="Line one\n\nLine two", source="form")


def test_jira_create(llm_answer):
    session = FakeSession(FakeResponse(201, {"id": "1", "key": "IT-7"}))
    jira = JiraTicketSystem("https://x.atlassian.net", "me@example.com", "token", "IT", session=session)
    ext = jira.create(TICKET, finalize(llm_answer, "claude"))

    assert ext.key == "IT-7"
    assert ext.url == "https://x.atlassian.net/browse/IT-7"
    call = session.calls[0]
    assert call["url"] == "https://x.atlassian.net/rest/api/3/issue"
    fields = call["json"]["fields"]
    assert fields["project"] == {"key": "IT"}
    assert fields["summary"].startswith("[P1] ")
    assert "network" in fields["labels"]
    assert "priority" not in fields
    assert fields["description"]["type"] == "doc"
    # every text node in the ADF document must be non-empty
    texts = [n["text"] for block in fields["description"]["content"] for n in block.get("content", [])]
    assert all(texts)


def test_jira_sets_priority_when_asked(llm_answer):
    jira = JiraTicketSystem("https://x", "e", "t", "IT", set_priority=True, session=FakeSession())
    assert jira.build_fields(TICKET, finalize(llm_answer, "claude"))["priority"] == {"name": "Highest"}


def test_jira_error_raises(llm_answer):
    session = FakeSession(FakeResponse(400, text='{"errors":{"priority":"cannot be set"}}'))
    jira = JiraTicketSystem("https://x", "e", "t", "IT", session=session)
    with pytest.raises(ConnectorError, match="HTTP 400"):
        jira.create(TICKET, finalize(llm_answer, "claude"))


def test_jira_needs_settings():
    with pytest.raises(ConnectorError):
        JiraTicketSystem("", "", "", "")


def test_servicenow_create(llm_answer):
    session = FakeSession(FakeResponse(201, {"result": {"number": "INC0010001", "sys_id": "abc"}}))
    sn = ServiceNowTicketSystem("https://dev1.service-now.com", "admin", "pw", session=session)
    ext = sn.create(TICKET, finalize(llm_answer, "claude"))

    assert ext.key == "INC0010001"
    assert ext.url.endswith("sys_id=abc")
    payload = session.calls[0]["json"]
    assert (payload["impact"], payload["urgency"], payload["category"]) == ("1", "1", "network")


def test_teams_card(llm_answer):
    ext = ExternalTicket(system="jira", key="IT-7", url="https://x/browse/IT-7")
    payload = teams_payload(TICKET, finalize(llm_answer, "claude"), ext)
    card = payload["attachments"][0]["content"]
    assert payload["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert card["type"] == "AdaptiveCard"
    assert card["actions"][0]["url"] == "https://x/browse/IT-7"


def test_slack_message(llm_answer):
    payload = slack_payload(TICKET, finalize(llm_answer, "claude"), None)
    assert "P1" in payload["text"]


def test_webhook_notifier_posts(llm_answer):
    session = FakeSession()
    assert WebhookNotifier("https://hook", "slack", session=session).notify(TICKET, finalize(llm_answer, "claude"), None)
    assert session.calls[0]["url"] == "https://hook"
