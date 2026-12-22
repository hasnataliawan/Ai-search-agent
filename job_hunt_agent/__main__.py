"""Command line entry point: python -m job_hunt_agent --help"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

import yaml

from . import notify, pipeline
from .models import Job
from .scorer import ClaudeScorer, KeywordScorer
from .sources import fetch_all
from .store import SeenStore

SAMPLE = Path(__file__).parent / "sample_jobs.json"


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="job_hunt_agent", description=__doc__)
    p.add_argument("--profile", default="config/profile.yaml", type=Path)
    p.add_argument("--sources", default="config/sources.yaml", type=Path)
    p.add_argument("--out", default="digests", type=Path, help="folder for the Markdown digest")
    p.add_argument("--db", default="data/seen.db", type=Path, help="remembers listings already reported")
    p.add_argument("--no-llm", action="store_true", help="free offline keyword scoring instead of Claude")
    p.add_argument("--sample", action="store_true", help="use bundled sample listings instead of the web")
    p.add_argument("--all", action="store_true", help="include listings already reported before")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--min-score", type=int, default=50)
    p.add_argument("--notify", action="store_true", help="send top matches to Telegram if configured")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")

    profile = load_yaml(args.profile)
    if args.sample:
        jobs = [Job(**j) for j in json.loads(SAMPLE.read_text(encoding="utf-8"))]
        errors: list[str] = []
    else:
        jobs, errors = fetch_all(load_yaml(args.sources).get("sources", []))

    if args.no_llm:
        scorer, name = KeywordScorer(), "keyword match"
    else:
        scorer = ClaudeScorer()
        name = scorer.model

    store = None if (args.all or args.sample) else SeenStore(args.db)
    today = date.today()
    try:
        result = pipeline.run(
            jobs, errors, profile, scorer, store,
            today=today, top=args.top, min_score=args.min_score, scorer_name=name,
        )
    finally:
        if store:
            store.close()

    args.out.mkdir(parents=True, exist_ok=True)
    out_file = args.out / f"digest-{today.isoformat()}{'-sample' if args.sample else ''}.md"
    out_file.write_text(result.markdown, encoding="utf-8")
    print(result.markdown)
    print(f"\nSaved to {out_file}", file=sys.stderr)

    if args.notify:
        best = sorted(
            [j for j in result.kept if (j.score or 0) >= args.min_score], key=lambda j: -(j.score or 0)
        )
        if best and notify.telegram(best):
            print("Sent top matches to Telegram", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
