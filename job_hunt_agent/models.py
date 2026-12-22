from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class Job:
    """One job listing, normalised across sources."""

    source: str
    title: str
    company: str
    location: str
    url: str
    description: str = ""
    posted: str = ""  # ISO date (YYYY-MM-DD) when the source gives one

    # Filled in later by the pipeline
    skip_reason: str | None = None
    score: int | None = None
    reason: str = ""
    matched_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        """Stable id so the same listing is only reported once."""
        key = self.url or f"{self.source}|{self.company}|{self.title}"
        return hashlib.sha1(key.encode()).hexdigest()[:16]
