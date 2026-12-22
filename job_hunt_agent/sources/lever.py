"""Company career pages hosted on Lever (public Postings API, no key needed)."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx

from ..models import Job

API = "https://api.lever.co/v0/postings/{company}"


def parse(data: list, company: str) -> list[Job]:
    jobs = []
    for item in data:
        created = item.get("createdAt")
        posted = (
            datetime.fromtimestamp(created / 1000, tz=timezone.utc).date().isoformat() if created else ""
        )
        cats = item.get("categories") or {}
        jobs.append(
            Job(
                source="lever",
                title=item.get("text", "").strip(),
                company=company,
                location=cats.get("location", ""),
                url=item.get("hostedUrl", ""),
                description=" ".join((item.get("descriptionPlain") or "").split()),
                posted=posted,
            )
        )
    return jobs


def fetch(client: httpx.Client, cfg: dict) -> list[Job]:
    resp = client.get(API.format(company=cfg["company"]), params={"mode": "json"})
    resp.raise_for_status()
    return parse(resp.json(), cfg.get("name") or cfg["company"])
