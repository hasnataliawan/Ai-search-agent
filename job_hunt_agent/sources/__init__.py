from __future__ import annotations

from collections.abc import Callable

import httpx

from ..models import Job
from . import duunitori, greenhouse, lever

Fetcher = Callable[[httpx.Client, dict], list[Job]]

FETCHERS: dict[str, Fetcher] = {
    "duunitori": duunitori.fetch,
    "greenhouse": greenhouse.fetch,
    "lever": lever.fetch,
}


def fetch_all(sources: list[dict], client: httpx.Client | None = None) -> tuple[list[Job], list[str]]:
    """Run every configured source. Returns the jobs and a list of errors.

    One broken source never stops the others: its error is reported in the digest.
    """
    own_client = client is None
    client = client or httpx.Client(
        timeout=20,
        follow_redirects=True,
        headers={"User-Agent": "job-hunt-agent/0.1 (personal job search)"},
    )
    jobs: list[Job] = []
    errors: list[str] = []
    try:
        for src in sources:
            kind = src.get("type")
            fetcher = FETCHERS.get(kind)
            if fetcher is None:
                errors.append(f"Unknown source type: {kind!r}")
                continue
            try:
                jobs.extend(fetcher(client, src))
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                errors.append(f"{kind} {src.get('name') or src.get('board') or src.get('search', '')}: {exc}")
    finally:
        if own_client:
            client.close()
    return jobs, errors
