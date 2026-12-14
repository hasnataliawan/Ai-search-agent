from fastapi.testclient import TestClient

from triage.app import create_app
from triage.classifier import BaselineClassifier, TriageError
from triage.config import Settings
from triage.connectors import ConnectorError, DryRunTicketSystem, NullNotifier
from triage.models import TicketIn
from triage.pipeline import Pipeline
from triage.store import TicketStore


class FailingClassifier:
    name = "claude"

    def classify(self, ticket):
        raise TriageError("API unavailable")


class FailingTicketSystem:
    name = "jira"

    def create(self, ticket, triage):
        raise ConnectorError("Jira is down")


def make_pipeline(tmp_path, **overrides):
    parts = {
        "classifier": BaselineClassifier(),
        "ticket_system": DryRunTicketSystem(),
        "notifier": NullNotifier(),
        "store": TicketStore(tmp_path / "t.db"),
    }
    parts.update(overrides)
    return Pipeline(Settings(), **parts)


def test_pipeline_happy_path(tmp_path):
    p = make_pipeline(tmp_path)
    item = p.process(TicketIn(requester="x", subject="VPN down", body="Nobody in the office can use VPN. Call +358 40 123 4567"))
    assert item.id == 1
    assert item.triage.category == "network"
    assert item.external.key.startswith("DRY-")
    assert item.errors == []
    row = p.store.recent()[0]
    assert "[PHONE]" in row["body"]  # only redacted text is stored


def test_pipeline_falls_back_when_classifier_fails(tmp_path):
    item = make_pipeline(tmp_path, classifier=FailingClassifier()).process(TicketIn(body="printer broken"))
    assert item.triage.classifier == "baseline"
    assert item.triage.needs_human is True
    assert "API unavailable" in item.errors[0]


def test_pipeline_logs_even_if_ticket_system_fails(tmp_path):
    p = make_pipeline(tmp_path, ticket_system=FailingTicketSystem())
    item = p.process(TicketIn(body="printer broken"))
    assert item.external is None
    assert p.store.total() == 1
    assert "Jira is down" in item.errors[0]


def test_store_counts_and_csv(tmp_path):
    p = make_pipeline(tmp_path)
    p.process(TicketIn(body="VPN down for everyone"))
    p.process(TicketIn(body="How do I share my Outlook calendar?"))
    assert sum(p.store.counts("priority").values()) == 2
    out = tmp_path / "t.csv"
    assert p.store.export_csv(out) == 2
    assert out.read_text(encoding="utf-8").startswith("id,created_at")


def test_app_endpoints(tmp_path):
    client = TestClient(create_app(make_pipeline(tmp_path)))
    assert client.get("/health").json()["classifier"] == "baseline"

    res = client.post("/api/tickets", json={"subject": "Teams down", "body": "Teams is down for the whole company"})
    assert res.status_code == 200
    assert res.json()["triage"]["category"] == "email_collaboration"

    assert client.post("/api/tickets", json={"subject": "no body"}).status_code == 422
    assert "Teams down" in client.get("/dashboard").text
    assert "IT help request" in client.get("/").text
    assert len(client.get("/api/tickets").json()) == 1
