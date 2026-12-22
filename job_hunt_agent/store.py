"""Remembers which listings were already reported, so each digest shows only new ones."""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from .models import Job


class SeenStore:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS seen ("
            " id TEXT PRIMARY KEY, title TEXT, company TEXT, url TEXT,"
            " score INTEGER, first_seen TEXT)"
        )

    def is_new(self, job: Job) -> bool:
        row = self.conn.execute("SELECT 1 FROM seen WHERE id = ?", (job.id,)).fetchone()
        return row is None

    def mark(self, jobs: list[Job], today: date | None = None) -> None:
        day = (today or date.today()).isoformat()
        self.conn.executemany(
            "INSERT OR IGNORE INTO seen VALUES (?, ?, ?, ?, ?, ?)",
            [(j.id, j.title, j.company, j.url, j.score, day) for j in jobs],
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
