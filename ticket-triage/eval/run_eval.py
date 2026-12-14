"""Measure how well a classifier matches the hand-made labels in data/sample_tickets.jsonl.

    python eval/run_eval.py --classifier baseline
    python eval/run_eval.py --classifier claude
    python eval/run_eval.py --classifier claude --effort low

Nothing is created or sent: only redaction, classification and the priority rules run.
A Markdown report is written to eval/results/.
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from triage.__main__ import load_samples  # noqa: E402
from triage.classifier import BaselineClassifier, ClaudeClassifier, TriageError  # noqa: E402
from triage.models import TicketIn  # noqa: E402
from triage.redact import redact_ticket  # noqa: E402
from triage.rules import finalize  # noqa: E402

FIELDS = ["category", "ticket_type", "priority"]
LEVELS = ["P1", "P2", "P3", "P4"]


def run_one(classifier, sample: dict) -> dict:
    ticket = redact_ticket(TicketIn(subject=sample["subject"], body=sample["body"], source="eval"))
    try:
        result = finalize(classifier.classify(ticket), classifier.name)
        got = {f: getattr(result, f) for f in FIELDS}
        error = ""
    except TriageError as exc:
        got = {f: "ERROR" for f in FIELDS}
        error = str(exc)
    return {"id": sample["id"], "subject": sample["subject"], "expected": sample["expected"], "got": got, "error": error}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--classifier", choices=["baseline", "claude"], default="baseline")
    parser.add_argument("--model", default="claude-opus-5-5")
    parser.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    if args.classifier == "claude":
        classifier = ClaudeClassifier(model=args.model, effort=args.effort)
        label = f"claude-{args.model}-{args.effort}"
    else:
        classifier = BaselineClassifier()
        label = "baseline"

    samples = load_samples()
    start = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda s: run_one(classifier, s), samples))
    seconds = time.time() - start

    n = len(results)
    lines = [f"# Eval: {label}", "", f"{n} tickets, {seconds:.0f} s", "", "| Field | Correct | Accuracy |",
             "|---|---|---|"]
    print(f"\n{label}: {n} tickets in {seconds:.0f} s")
    for f in FIELDS:
        correct = sum(r["got"][f] == r["expected"][f] for r in results)
        lines.append(f"| {f} | {correct}/{n} | {correct / n:.0%} |")
        print(f"  {f:<12} {correct}/{n}  ({correct / n:.0%})")
    near = sum(
        r["got"]["priority"] in LEVELS
        and abs(LEVELS.index(r["got"]["priority"]) - LEVELS.index(r["expected"]["priority"])) <= 1
        for r in results
    )
    lines.append(f"| priority within one level | {near}/{n} | {near / n:.0%} |")
    print(f"  {'priority ±1':<12} {near}/{n}  ({near / n:.0%})")

    lines += ["", "## Mistakes", "", "| Ticket | Subject | Field | Expected | Got |", "|---|---|---|---|---|"]
    for r in results:
        for f in FIELDS:
            if r["got"][f] != r["expected"][f]:
                lines.append(f"| {r['id']} | {r['subject']} | {f} | {r['expected'][f]} | {r['got'][f]} |")
        if r["error"]:
            lines.append(f"| {r['id']} | {r['subject']} | error | - | {r['error']} |")

    out_dir = ROOT / "eval" / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{label}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nreport: {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
