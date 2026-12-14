"""Remove personal data from ticket text before it is sent to the model or stored.

This is a simple, rule-based filter. It catches the common cases (email addresses,
phone numbers, Finnish personal identity codes, IBANs and pasted passwords). It is not
a guarantee: say so when you present the project.
"""

from __future__ import annotations

import re

from .models import TicketIn

# Order matters: the more specific patterns run before the phone-number pattern.
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # "password: hunter2", "salasana = abc", "salasanaa: Kesa2024!"
    (re.compile(r"(?i)\b(password|passwd|pwd|salasana)\w*(\s*[:=]\s*)\S+"), r"\1\2[PASSWORD]"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[EMAIL]"),
    # Finnish personal identity code (henkilötunnus), e.g. 010190-123A
    (re.compile(r"\b\d{6}[-+A-FU-Y]\d{3}[0-9A-FHJ-NPR-Y]\b"), "[PERSONAL_ID]"),
    # IBAN, e.g. FI21 1234 5600 0007 85
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"), "[IBAN]"),
    # Phone numbers: +358 40 123 4567, 040-1234567
    (re.compile(r"(?<![\w+])\+?\d[\d \-]{7,}\d\b"), "[PHONE]"),
]


def redact_text(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_ticket(ticket: TicketIn) -> TicketIn:
    """Return a copy with the subject and body redacted. The requester field is kept for routing."""
    return ticket.model_copy(
        update={"subject": redact_text(ticket.subject), "body": redact_text(ticket.body)}
    )
