"""Duunitori.fi, Finland's largest job board, through its public JSON listing API."""
from __future__ import annotations

import httpx

from ..models import Job
from .html import to_text

API = "https://duunitori.fi/api/v1/jobentries"
JOB_URL = "https://duunitori.fi/tyopaikat/tyo/{slug}"


def parse(data: dict) -> list[Job]:
    jobs = []
    for item in data.get("results", []):
        slug = item.get("slug", "")
        jobs.append(
            Job(
                source="duunitori",
                title=item.get("heading", "").strip(),
                company=(item.get("company_name") or "").strip(),
                location=(item.get("municipality_name") or "").strip(),
                url=JOB_URL.format(slug=slug) if slug else "",
                description=to_text(item.get("descr", "")),
                posted=(item.get("date_posted") or "")[:10],
            )
        )
    return jobs


def fetch(client: httpx.Client, cfg: dict) -> list[Job]:
    params = {"search": cfg["search"], "search_also_descr": 1, "format": "json"}
    if cfg.get("area"):
        params["area"] = cfg["area"]
    jobs: list[Job] = []
    url: str | None = API
    pages = 0
    while url and pages < cfg.get("max_pages", 2):
        resp = client.get(url, params=params if pages == 0 else None)
        resp.raise_for_status()
        data = resp.json()
        jobs.extend(parse(data))
        url = data.get("next")
        pages += 1
    return jobs
