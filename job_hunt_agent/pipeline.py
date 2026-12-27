"""The agent's steps in order: fetch, dedupe, skip seen, filter, score, report."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from . import digest, filters
from .models import Job
from .store import SeenStore


@dataclass
class Result:
    kept: list[Job]
    skipped: list[Job]
    errors: list[str]
    markdown: str


def run(
    jobs: list[Job],
    errors: list[str],
    profile: dict,
    scorer,
    store: SeenStore | None = None,
    *,
    today: date | None = None,
    top: int = 10,
    min_score: int = 50,
    scorer_name: str = "",
) -> Result:
    jobs = filters.dedupe(jobs)
    if store is not None:
        jobs = [j for j in jobs if store.is_new(j)]

    kept, skipped = [], []
    for job in jobs:
        job.skip_reason = filters.skip_reason(job, profile)
        (skipped if job.skip_reason else kept).append(job)

    for job in kept:
        scorer.score(job, profile)

    if store is not None:
        # Unscored jobs are left out so the next run tries them again.
        store.mark([j for j in kept if j.score is not None] + skipped, today)

    md = digest.render(
        kept, skipped, errors, today=today, top=top, min_score=min_score, scorer_name=scorer_name
    )
    return Result(kept, skipped, errors, md)
