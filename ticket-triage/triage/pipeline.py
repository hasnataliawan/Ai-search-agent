"""The whole flow for one request: redact -> classify -> rules -> create ticket -> notify -> log."""

from __future__ import annotations

import logging

from .classifier import BaselineClassifier, Classifier, ClaudeClassifier, TriageError
from .config import Settings
from .connectors import build_notifier, build_ticket_system
from .connectors.base import ConnectorError, TicketSystem
from .models import ProcessedTicket, TicketIn
from .redact import redact_ticket
from .rules import finalize
from .store import TicketStore

log = logging.getLogger("triage")


class Pipeline:
    def __init__(
        self,
        settings: Settings,
        classifier: Classifier | None = None,
        ticket_system: TicketSystem | None = None,
        notifier=None,
        store: TicketStore | None = None,
    ) -> None:
        self.settings = settings
        if classifier is None:
            if settings.resolved_classifier() == "claude":
                classifier = ClaudeClassifier(model=settings.model, effort=settings.effort)
            else:
                classifier = BaselineClassifier()
        self.classifier = classifier
        self.fallback = BaselineClassifier()
        self.ticket_system = ticket_system or build_ticket_system(settings)
        self.notifier = notifier or build_notifier(settings)
        self.store = store or TicketStore(settings.db_path)

    def process(self, ticket: TicketIn) -> ProcessedTicket:
        errors: list[str] = []
        clean = redact_ticket(ticket) if self.settings.redact_pii else ticket

        # 1. Classify. If Claude fails, fall back to the baseline and flag for a human.
        try:
            llm = self.classifier.classify(clean)
            triage = finalize(llm, self.classifier.name)
        except TriageError as exc:
            log.warning("classifier failed, using baseline: %s", exc)
            errors.append(f"classifier: {exc}")
            triage = finalize(self.fallback.classify(clean), self.fallback.name)
            triage.needs_human = True

        # 2. Create the ticket in the ticket system.
        external = None
        try:
            external = self.ticket_system.create(clean, triage)
        except (ConnectorError, OSError, KeyError, ValueError) as exc:
            log.error("ticket creation failed: %s", exc)
            errors.append(f"ticket system: {exc}")

        # 3. Tell the team in Teams or Slack.
        notified = False
        try:
            notified = self.notifier.notify(clean, triage, external)
        except (ConnectorError, OSError, ValueError) as exc:
            log.error("notification failed: %s", exc)
            errors.append(f"notify: {exc}")

        # 4. Log it (redacted) for reporting.
        item = ProcessedTicket(ticket=clean, triage=triage, external=external, notified=notified, errors=errors)
        item.id = self.store.save(item)
        return item
