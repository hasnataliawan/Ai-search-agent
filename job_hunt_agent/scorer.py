"""Scores each job against your profile.

Two scorers share one interface:
- ClaudeScorer asks Claude for a 0-100 fit score with a one-line reason.
- KeywordScorer is free and offline; it is used with --no-llm and in tests.
"""
from __future__ import annotations

import logging
import os
import re

from pydantic import BaseModel

from .filters import ENTRY_RE
from .models import Job

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-6"


class FitScore(BaseModel):
    score: int
    reason: str
    matched_skills: list[str]
    missing_skills: list[str]
    english_ok: bool


SYSTEM_PROMPT = """You screen job listings for one candidate and score how well each fits.

Score 0-100:
- 80-100: entry-level (intern, trainee, junior) role the candidate could realistically get, \
in their target field, workable in English.
- 50-79: relevant, but a stretch (e.g. asks for a degree they don't have, or more experience).
- 0-49: wrong field, wrong level, or needs a language they don't speak.

Be honest and specific. The reason is one sentence a busy person can scan, naming the \
deciding factor (for example "needs university enrolment" or "asks for Python and n8n, both on your CV").
matched_skills: skills from the candidate's profile that the listing asks for.
missing_skills: important requirements the candidate lacks (max 3).
english_ok: false if the listing needs Finnish or another language the candidate lacks."""


def _job_prompt(job: Job, max_chars: int = 6000) -> str:
    # Listings can be long; the first part (role and requirements) carries the signal.
    desc = job.description[:max_chars]
    return (
        f"Title: {job.title}\nCompany: {job.company}\nLocation: {job.location}\n"
        f"Posted: {job.posted or 'unknown'}\n\nDescription:\n{desc}"
    )


def _profile_text(profile: dict) -> str:
    lines = [f"Candidate summary: {profile.get('summary', '').strip()}"]
    if profile.get("skills"):
        lines.append("Skills: " + ", ".join(profile["skills"]))
    if profile.get("languages"):
        lines.append("Languages: " + ", ".join(profile["languages"]))
    if profile.get("wants"):
        lines.append("Looking for: " + profile["wants"].strip())
    return "\n".join(lines)


class KeywordScorer:
    """Offline scorer: share of profile skills the listing mentions, plus an entry-level bonus."""

    def score(self, job: Job, profile: dict) -> None:
        text = f"{job.title} {job.description}".lower()
        skills = profile.get("skills", [])
        matched = [s for s in skills if re.search(rf"(?<![a-z]){re.escape(s.lower())}(?![a-z])", text)]
        base = min(70, 15 * len(matched))
        bonus = 30 if ENTRY_RE.search(job.title) else 0
        job.score = min(100, base + bonus)
        job.matched_skills = matched
        level = "entry-level" if bonus else "level not stated as entry"
        job.reason = f"Keyword match: {len(matched)} of your skills, {level}."


class ClaudeScorer:
    """Scores with Claude using structured output, so every answer parses into FitScore."""

    def __init__(self, model: str | None = None, client=None):
        import anthropic

        self.model = model or os.environ.get("JOB_AGENT_MODEL", DEFAULT_MODEL)
        self.client = client or anthropic.Anthropic()
        self._anthropic = anthropic

    def score(self, job: Job, profile: dict) -> None:
        anthropic = self._anthropic
        try:
            response = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=2000,
                # Short classification: low effort keeps it fast and cheap.
                output_config={"effort": "low"},
                # If a request is ever declined, the API retries it on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                # The profile is the same for every job, so it is cached across calls.
                system=[
                    {"type": "text", "text": SYSTEM_PROMPT},
                    {
                        "type": "text",
                        "text": _profile_text(profile),
                        "cache_control": {"type": "ephemeral"},
                    },
                ],
                messages=[{"role": "user", "content": _job_prompt(job)}],
                output_format=FitScore,
            )
        except anthropic.RateLimitError as exc:
            self._fail(job, f"rate limited: {exc}")
            return
        except anthropic.APIStatusError as exc:
            self._fail(job, f"API error {exc.status_code}")
            return
        except anthropic.APIConnectionError:
            self._fail(job, "could not reach the Claude API")
            return
        except ValueError as exc:  # pydantic validation of a cut-off reply
            self._fail(job, f"unreadable answer: {exc}")
            return

        if response.stop_reason != "end_turn" or response.parsed_output is None:
            self._fail(job, f"no score ({response.stop_reason})")
            return

        fit: FitScore = response.parsed_output
        job.score = max(0, min(100, fit.score))
        if not fit.english_ok:
            job.score = min(job.score, 30)
        job.reason = fit.reason
        job.matched_skills = fit.matched_skills
        job.missing_skills = fit.missing_skills[:3]

    @staticmethod
    def _fail(job: Job, why: str) -> None:
        log.warning("Could not score %s: %s", job.title, why)
        job.score = None
        job.reason = f"Not scored: {why}"
