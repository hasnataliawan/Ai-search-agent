"""Command line:  python -m triage <command>

  classify    triage one request and print the result (no ticket, no message, nothing saved)
  process     run the full pipeline for one request
  demo        run every sample ticket through the full pipeline (fills the dashboard)
  export-csv  write all logged tickets to a CSV file for Power BI or Excel
  serve       start the web form, webhook and dashboard
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import Settings
from .models import TicketIn

SAMPLES = Path(__file__).resolve().parent.parent / "data" / "sample_tickets.jsonl"


def load_samples(path: Path = SAMPLES) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _ticket_from_args(args: argparse.Namespace) -> TicketIn:
    body = args.body if args.body is not None else sys.stdin.read()
    return TicketIn(requester=args.requester, subject=args.subject, body=body, source="cli")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m triage", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--classifier", choices=["auto", "claude", "baseline"],
                        help="override TRIAGE_CLASSIFIER")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("classify", "process"):
        p = sub.add_parser(name)
        p.add_argument("--subject", default="")
        p.add_argument("--body", help="request text (read from stdin if left out)")
        p.add_argument("--requester", default="")

    p = sub.add_parser("demo")
    p.add_argument("--limit", type=int, default=0, help="only the first N sample tickets")

    p = sub.add_parser("export-csv")
    p.add_argument("path", nargs="?", default="tickets.csv")

    p = sub.add_parser("serve")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = Settings.from_env()
    if args.classifier:
        settings.classifier = args.classifier

    if args.command == "serve":
        import os

        import uvicorn

        if args.classifier:
            os.environ["TRIAGE_CLASSIFIER"] = args.classifier
        uvicorn.run("triage.app:app", host=args.host, port=args.port)
        return 0

    if args.command == "export-csv":
        from .store import TicketStore

        n = TicketStore(settings.db_path).export_csv(args.path)
        print(f"wrote {n} tickets to {args.path}")
        return 0

    from .pipeline import Pipeline

    pipeline = Pipeline(settings)
    print(f"classifier: {pipeline.classifier.name}, ticket system: {pipeline.ticket_system.name}", file=sys.stderr)

    if args.command == "classify":
        from .redact import redact_ticket
        from .rules import finalize

        ticket = _ticket_from_args(args)
        clean = redact_ticket(ticket) if settings.redact_pii else ticket
        result = finalize(pipeline.classifier.classify(clean), pipeline.classifier.name)
        print(result.model_dump_json(indent=2))
        return 0

    if args.command == "process":
        item = pipeline.process(_ticket_from_args(args))
        print(item.model_dump_json(indent=2))
        return 1 if item.errors else 0

    if args.command == "demo":
        samples = load_samples()
        if args.limit:
            samples = samples[: args.limit]
        for s in samples:
            item = pipeline.process(TicketIn(requester=s["requester"], subject=s["subject"],
                                             body=s["body"], source="demo"))
            r = item.triage
            flag = " [human]" if r.needs_human else ""
            key = item.external.key if item.external else "-"
            print(f"{s['id']}: {r.priority} {r.category:<20} {r.team:<28} {key}{flag}")
        print(f"\nlogged {len(samples)} tickets to {settings.db_path}. Run `python -m triage serve` "
              "and open http://127.0.0.1:8000/dashboard")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
