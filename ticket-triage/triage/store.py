"""Log every processed ticket to SQLite, so it can be counted, charted and exported."""

from __future__ import annotations

import csv
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import ProcessedTicket

COLUMNS = [
    "id", "created_at", "source", "requester", "subject", "body",
    "title", "summary", "ticket_type", "category", "impact", "urgency", "priority", "team",
    "language", "affected_system", "confidence", "needs_human", "classifier",
    "external_system", "external_key", "external_url", "notified", "errors",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT, requester TEXT, subject TEXT, body TEXT,
    title TEXT, summary TEXT, ticket_type TEXT, category TEXT,
    impact TEXT, urgency TEXT, priority TEXT, team TEXT,
    language TEXT, affected_system TEXT, confidence TEXT,
    needs_human INTEGER, classifier TEXT,
    external_system TEXT, external_key TEXT, external_url TEXT,
    notified INTEGER, errors TEXT
)
"""


class TicketStore:
    def __init__(self, path: str | Path = "triage.db") -> None:
        self.path = str(path)
        with self._connect() as conn:
            conn.execute(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def save(self, item: ProcessedTicket) -> int:
        t, r, e = item.ticket, item.triage, item.external
        row = {
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": t.source, "requester": t.requester, "subject": t.subject, "body": t.body,
            "title": r.title, "summary": r.summary, "ticket_type": r.ticket_type, "category": r.category,
            "impact": r.impact, "urgency": r.urgency, "priority": r.priority, "team": r.team,
            "language": r.language, "affected_system": r.affected_system, "confidence": r.confidence,
            "needs_human": int(r.needs_human), "classifier": r.classifier,
            "external_system": e.system if e else None, "external_key": e.key if e else None,
            "external_url": e.url if e else None,
            "notified": int(item.notified), "errors": "; ".join(item.errors),
        }
        names = ", ".join(row)
        marks = ", ".join(f":{k}" for k in row)
        with self._connect() as conn:
            cursor = conn.execute(f"INSERT INTO tickets ({names}) VALUES ({marks})", row)
            return int(cursor.lastrowid)

    def recent(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def counts(self, column: str) -> dict[str, int]:
        if column not in {"priority", "category", "team", "ticket_type", "classifier", "language"}:
            raise ValueError(f"cannot group by {column}")
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {column} AS k, COUNT(*) AS n FROM tickets GROUP BY {column} ORDER BY {column}"
            ).fetchall()
        return {r["k"]: r["n"] for r in rows}

    def total(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])

    def export_csv(self, out_path: str | Path) -> int:
        """Write all tickets to a CSV file (for Power BI or Excel). Returns the row count."""
        with self._connect() as conn:
            rows = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM tickets ORDER BY id").fetchall()
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(COLUMNS)
            writer.writerows([tuple(r) for r in rows])
        return len(rows)
