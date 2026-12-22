"""Company career pages hosted on Greenhouse (public Job Board API, no key needed)."""
from __future__ import annotations

import html

import httpx

from ..models import Job
from .html import to_text

API = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"


def parse(data: dict, company: str) -> list[Job]:
    jobs = []
    for item in data.get("jobs", []):
        jobs.append(
            Job(
                source="greenhouse",
                title=item.get("title", "").strip(),
                company=company,
                location=(item.get("location") or {}).get("name", ""),
                url=item.get("absolute_url", ""),
                # Greenhouse returns the description as escaped HTML
                description=to_text(html.unescape(item.get("content", ""))),
                posted=(item.get("updated_at") or "")[:10],
            )
        )
    return jobs


def fetch(client: httpx.Client, cfg: dict) -> list[Job]:
    resp = client.get(API.format(board=cfg["board"]), params={"content": "true"})
    resp.raise_for_status()
    return parse(resp.json(), cfg.get("name") or cfg["board"])
