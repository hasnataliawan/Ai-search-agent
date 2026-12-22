from types import SimpleNamespace

from job_hunt_agent.models import Job
from job_hunt_agent.scorer import ClaudeScorer, FitScore


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def fake_client(response):
    msgs = FakeMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


def make_job():
    return Job(source="t", title="AI Trainee", company="A", location="Helsinki", url="u", description="Python")


def test_claude_scorer_reads_structured_output():
    fit = FitScore(score=88, reason="Entry-level AI role in English.", matched_skills=["Python"],
                   missing_skills=["a", "b", "c", "d"], english_ok=True)
    client, msgs = fake_client(SimpleNamespace(stop_reason="end_turn", parsed_output=fit))
    j = make_job()
    ClaudeScorer(model="claude-opus-5-6", client=client).score(j, {"summary": "student", "skills": ["Python"]})
    assert j.score == 88
    assert j.missing_skills == ["a", "b", "c"]
    assert msgs.kwargs["output_format"] is FitScore
    assert msgs.kwargs["model"] == "claude-opus-5-6"


def test_claude_scorer_caps_score_when_language_does_not_fit():
    fit = FitScore(score=90, reason="Needs Swedish.", matched_skills=[], missing_skills=[], english_ok=False)
    client, _ = fake_client(SimpleNamespace(stop_reason="end_turn", parsed_output=fit))
    j = make_job()
    ClaudeScorer(client=client).score(j, {})
    assert j.score == 30


def test_claude_scorer_marks_refusal_as_unscored():
    client, _ = fake_client(SimpleNamespace(stop_reason="refusal", parsed_output=None))
    j = make_job()
    ClaudeScorer(client=client).score(j, {})
    assert j.score is None and j.reason.startswith("Not scored")
