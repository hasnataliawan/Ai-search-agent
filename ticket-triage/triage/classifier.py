"""Two ways to triage a ticket: Claude (the real one) and a keyword baseline.

The baseline needs no API key. Use it for an offline demo, and in the eval as the
number Claude has to beat.
"""

from __future__ import annotations

import re
from typing import Protocol

import anthropic

from .models import LLMTriage, TicketIn
from .prompt import SYSTEM_PROMPT, render_ticket


class TriageError(Exception):
    """The classifier could not produce a usable answer."""


class Classifier(Protocol):
    name: str

    def classify(self, ticket: TicketIn) -> LLMTriage: ...


class ClaudeClassifier:
    name = "claude"

    def __init__(
        self,
        model: str = "claude-opus-5-5",
        effort: str = "medium",
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        # The zero-argument client reads ANTHROPIC_API_KEY or an `ant auth login` profile.
        self.client = client or anthropic.Anthropic()

    def classify(self, ticket: TicketIn) -> LLMTriage:
        try:
            response = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=8000,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": render_ticket(ticket)}],
                output_format=LLMTriage,
                output_config={"effort": self.effort},
                # If the model declines on policy grounds, the API retries on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIConnectionError as exc:
            raise TriageError(f"could not reach the Claude API: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise TriageError(f"Claude API error {exc.status_code}: {exc.message}") from exc

        if response.stop_reason == "refusal":
            raise TriageError("the model declined to triage this ticket")
        if response.stop_reason == "max_tokens":
            raise TriageError("the answer was cut off (max_tokens)")
        if response.parsed_output is None:
            raise TriageError("the answer did not match the triage schema")
        return response.parsed_output


# --- Keyword baseline ---------------------------------------------------------------

_CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "security": [
        "phishing", "suspicious", "malware", "virus", "ransomware", "encrypted", "bitcoin",
        "stolen", "hacked", "gift card", "data leak", "policy", "allowed to", "huijaus", "varastettu",
    ],
    "access": [
        "password", "log in", "login", "sign in", "sign-in", "mfa", "authenticator", "locked",
        "access denied", "permission", "access to", "account", "salasana", "kirjaudu", "tunnus",
    ],
    "network": ["vpn", "wi-fi", "wifi", "internet", "network", "connection", "verkko", "yhteys"],
    "email_collaboration": [
        "outlook", "teams", "calendar", "mailbox", "sharepoint site", "onedrive", "kalenteri",
        "sähköposti",
    ],
    "hardware": [
        "laptop", "monitor", "printer", "mouse", "keyboard", "phone", "screen", "cable",
        "tulostin", "kone", "näyttö",
    ],
    "software": [
        "install", "licence", "license", "sap", "erp", "crm", "excel", "macro", "website",
        "power bi", "python", "adobe", "lisenssi", "ohjelma",
    ],
}
_QUESTION_WORDS = ["how do i", "how can i", "am i allowed", "what is our", "can i", "miten", "voinko"]
_REQUEST_WORDS = [
    "please", "request", "need", "new", "install", "order", "create", "licence", "license",
    "starts", "tarvitsisin", "tarvitsen", "pyydän",
]
_HIGH_IMPACT = [
    "everyone", "nobody", "whole", "entire", "all users", "customers", "company", "department",
    "office", "koko", "kaikki",
]
_MEDIUM_IMPACT = ["team", "colleagues", "floor", "several", "people", "kerros", "tiimi"]
_HIGH_URGENCY = [
    "asap", "urgent", "today", "right now", "can't work", "cannot work", "can't log", "down",
    "losing", "deadline", "kiire", "tänään", "heti", "pääse",
]
_LOW_URGENCY = ["no hurry", "workaround", "next week", "meanwhile", "ei kiire", "when you have time"]
_FINNISH_HINTS = ["hei", "en", "ei", "enkä", "pääse", "koko", "tarvitsisin", "kiitos", "ja", "on", "voitteko"]


def _contains_any(text: str, words: list[str], whole_word: bool = False) -> list[str]:
    """Keywords found in the text. A keyword must start at a word boundary ("sap" is not in "asap").

    Matching is by prefix, so Finnish word stems work ("salasana" finds "salasanani").
    """
    end = r"(?!\w)" if whole_word else ""
    return [w for w in words if re.search(rf"(?<!\w){re.escape(w.strip())}{end}", text)]


class BaselineClassifier:
    """A deliberately simple keyword classifier."""

    name = "baseline"

    def classify(self, ticket: TicketIn) -> LLMTriage:
        # Drop redaction placeholders first: "[PHONE]" must not count as the keyword "phone".
        raw = re.sub(r"\[[A-Z_]+\]", " ", f" {ticket.subject} {ticket.body} ")
        text = raw.lower()

        scores = {cat: len(_contains_any(text, words)) for cat, words in _CATEGORY_KEYWORDS.items()}
        best = max(scores, key=scores.get)  # ties go to the earlier category in the dict
        category = best if scores[best] > 0 else "other"

        if _contains_any(text, _QUESTION_WORDS):
            ticket_type = "question"
        elif _contains_any(text, _REQUEST_WORDS):
            ticket_type = "service_request"
        else:
            ticket_type = "incident"

        many_people = re.search(r"\b([1-9]\d+)\s+(people|colleagues|users|staff|henkilö)", text)
        if _contains_any(text, _HIGH_IMPACT) or many_people:
            impact = "high"
        elif _contains_any(text, _MEDIUM_IMPACT):
            impact = "medium"
        else:
            impact = "low"

        if _contains_any(text, _LOW_URGENCY):
            urgency = "low"
        elif _contains_any(text, _HIGH_URGENCY):
            urgency = "high"
        else:
            urgency = "medium"

        finnish = len(_contains_any(text, _FINNISH_HINTS, whole_word=True)) >= 2 or any(c in text for c in "äö")
        language = "fi" if finnish else "en"
        reply = (
            "Kiitos viestistäsi. Pyyntösi on kirjattu ja tukitiimi ottaa sen käsittelyyn."
            if finnish
            else "Thanks for your message. Your request has been logged and the support team will pick it up."
        )
        words = (ticket.subject or ticket.body).split()

        return LLMTriage(
            title=" ".join(words[:10]),
            summary=ticket.body[:280],
            ticket_type=ticket_type,
            category=category,
            impact=impact,
            urgency=urgency,
            language=language,
            affected_system="",
            suggested_reply=reply,
            confidence="medium" if category != "other" else "low",
            reasoning=f"keyword baseline, category scores: {scores}",
        )
