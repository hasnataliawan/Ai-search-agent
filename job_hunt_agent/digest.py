"""Turns scored jobs into a Markdown digest you can read in a minute."""
from __future__ import annotations

from collections import Counter
from datetime import date

from .models import Job


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ").strip()


def render(
    kept: list[Job],
    skipped: list[Job],
    errors: list[str],
    *,
    today: date | None = None,
    top: int = 10,
    min_score: int = 50,
    scorer_name: str = "",
) -> str:
    day = (today or date.today()).isoformat()
    ranked = sorted(kept, key=lambda j: (j.score is None, -(j.score or 0)))
    best = [j for j in ranked if (j.score or 0) >= min_score][:top]
    rest = [j for j in ranked if j not in best]

    lines = [f"# Job digest, {day}", ""]
    lines.append(
        f"{len(kept) + len(skipped)} new listings checked, {len(skipped)} filtered out, "
        f"{len(kept)} scored{f' by {scorer_name}' if scorer_name else ''}. "
        f"{len(best)} scored {min_score} or more."
    )
    lines.append("")

    lines.append("## Best matches")
    lines.append("")
    if best:
        lines.append("| Score | Role | Company | Where | Why |")
        lines.append("| --- | --- | --- | --- | --- |")
        for j in best:
            role = f"[{_cell(j.title)}]({j.url})" if j.url else _cell(j.title)
            why = _cell(j.reason)
            if j.missing_skills:
                why += f" Missing: {_cell(', '.join(j.missing_skills))}."
            lines.append(f"| {j.score} | {role} | {_cell(j.company)} | {_cell(j.location)} | {why} |")
    else:
        lines.append("No strong matches this time.")
    lines.append("")

    if rest:
        lines.append("## Other new listings")
        lines.append("")
        for j in rest:
            score = "?" if j.score is None else j.score
            link = f"[{_cell(j.title)}]({j.url})" if j.url else _cell(j.title)
            lines.append(f"- {score}: {link}, {_cell(j.company)}. {_cell(j.reason)}")
        lines.append("")

    if skipped:
        counts = Counter((j.skip_reason or "other").split(":")[0] for j in skipped)
        summary = ", ".join(f"{n} {why}" for why, n in counts.most_common())
        lines.append("## Filtered out")
        lines.append("")
        lines.append(f"{summary}.")
        lines.append("")

    if errors:
        lines.append("## Source problems")
        lines.append("")
        lines.extend(f"- {e}" for e in errors)
        lines.append("")

    return "\n".join(lines)
