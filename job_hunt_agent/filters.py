"""Cheap rule-based filters that run before any LLM call.

They drop listings that clearly don't fit (fluent Finnish required, senior roles,
wrong country, unrelated field) so the LLM only scores the plausible ones.
"""
from __future__ import annotations

import re

from .models import Job

FINNISH_REQUIRED = [
    r"fluent finnish",
    r"finnish (language )?(skills )?(is |are )?(required|mandatory|a must)",
    r"(excellent|native|good|strong) (command of )?finnish",
    r"(proficiency|fluency) in finnish",
    r"finnish and english",
    r"sujuva suom",
    r"suomen kielen taito",
    r"erinomai\w* suom",
    r"hyvä suom",
]
_FINNISH_RE = re.compile("|".join(FINNISH_REQUIRED), re.IGNORECASE)
# Phrases that mention Finnish but say it is NOT needed. Removed before matching.
_FINNISH_OPTIONAL_RE = re.compile(
    r"no finnish (language )?(skills )?(is |are )?required"
    r"|finnish (language )?(skills )?(is |are )?not (required|needed|necessary)"
    r"|finnish (language )?(skills )?(is |are )?(a plus|an advantage|a bonus|nice to have)"
    r"|without finnish",
    re.IGNORECASE,
)

# Very common Finnish words. A description full of them is written in Finnish,
# which almost always means Finnish is needed for the job.
_FI_WORDS = {
    "ja", "on", "että", "sekä", "tai", "olet", "meillä", "työ", "työssä", "haemme",
    "tehtävä", "kanssa", "myös", "joka", "sinulla", "voit", "meidän", "tarjoamme",
}
_EN_WORDS = {"and", "the", "you", "with", "for", "our", "we", "will", "are", "to", "of", "in"}

SENIOR_RE = re.compile(
    r"\b(senior|sr\.?|lead|principal|staff|head of|director|manager|architect|vp)\b", re.IGNORECASE
)
ENTRY_RE = re.compile(r"\b(intern|internship|trainee|junior|harjoittelija|graduate|entry|summer)\b", re.IGNORECASE)


def _has_word(text: str, word: str) -> bool:
    """Whole-word match, so "ai" matches "AI engineer" but not "maintain"."""
    return re.search(rf"(?<![a-zåäö]){re.escape(word)}(?![a-zåäö])", text) is not None


def written_in_finnish(text: str) -> bool:
    words = re.findall(r"[a-zåäö]+", text.lower())
    if len(words) < 20:
        return False
    fi = sum(w in _FI_WORDS for w in words)
    en = sum(w in _EN_WORDS for w in words)
    return fi > en


def skip_reason(job: Job, profile: dict) -> str | None:
    """Return why a job should be skipped, or None to keep it."""
    text = f"{job.title} {job.description}"
    lowered = text.lower()

    if _FINNISH_RE.search(_FINNISH_OPTIONAL_RE.sub(" ", text)):
        return "needs Finnish"
    if written_in_finnish(job.description):
        return "listing is in Finnish"

    if not profile.get("allow_senior", False) and SENIOR_RE.search(job.title) and not ENTRY_RE.search(job.title):
        return "senior role"

    locations = [loc.lower() for loc in profile.get("locations", [])]
    if locations and job.location:
        if not any(loc in job.location.lower() for loc in locations):
            return f"location: {job.location}"

    keywords = profile.get("keywords", [])
    if keywords and not any(_has_word(lowered, k.lower()) for k in keywords):
        return "no matching keywords"

    return None


def dedupe(jobs: list[Job]) -> list[Job]:
    """Drop repeats: the same URL, or the same title at the same company from two boards."""
    seen: set[str] = set()
    out = []
    for job in jobs:
        keys = {job.id, f"{job.company.lower().strip()}|{job.title.lower().strip()}"}
        if keys & seen:
            continue
        seen |= keys
        out.append(job)
    return out
