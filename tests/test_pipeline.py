import json
from datetime import date
from pathlib import Path

import yaml

from job_hunt_agent import filters, pipeline
from job_hunt_agent.models import Job
from job_hunt_agent.scorer import KeywordScorer
from job_hunt_agent.store import SeenStore

ROOT = Path(__file__).parent.parent
PROFILE = yaml.safe_load((ROOT / "config" / "profile.yaml").read_text(encoding="utf-8"))
SAMPLE = json.loads((ROOT / "job_hunt_agent" / "sample_jobs.json").read_text(encoding="utf-8"))


def job(**kw):
    base = dict(source="t", title="AI Trainee", company="A", location="Helsinki", url="", description="")
    base.update(kw)
    return Job(**base)


def test_filters_drop_finnish_senior_and_wrong_place():
    assert filters.skip_reason(job(description="Fluent Finnish is required."), PROFILE) == "needs Finnish"
    assert filters.skip_reason(job(title="Senior AI Engineer"), PROFILE) == "senior role"
    assert filters.skip_reason(job(title="Senior Summer Trainee"), PROFILE) is None
    assert filters.skip_reason(job(location="Berlin"), PROFILE) == "location: Berlin"
    assert filters.skip_reason(job(title="Barista", description="Make coffee"), PROFILE) == "no matching keywords"
    assert filters.skip_reason(job(), PROFILE) is None


def test_keyword_match_is_whole_word():
    assert filters.skip_reason(job(title="Maintenance worker", description="maintain machines"), PROFILE) == (
        "no matching keywords"
    )


def test_listing_written_in_finnish_is_skipped():
    finnish = next(j for j in SAMPLE if j["company"] == "Esimerkki Oy")
    assert filters.skip_reason(Job(**finnish), PROFILE) == "listing is in Finnish"


def test_dedupe_same_role_on_two_boards():
    a = job(url="https://a/1")
    b = job(url="https://b/2")  # same company and title
    assert filters.dedupe([a, b]) == [a]


def test_sample_run_ranks_and_filters(tmp_path):
    jobs = [Job(**j) for j in SAMPLE]
    res = pipeline.run(jobs, [], PROFILE, KeywordScorer(), today=date(2026, 12, 22))
    kept = {j.company for j in res.kept}
    assert {"UPM", "Framery", "SEB", "Metsä Group"} <= kept
    assert {j.skip_reason for j in res.skipped} == {"needs Finnish", "senior role", "listing is in Finnish"}
    assert "# Job digest, 2026-12-22" in res.markdown
    assert "## Best matches" in res.markdown


def test_store_reports_each_job_once(tmp_path):
    store = SeenStore(tmp_path / "seen.db")
    first = pipeline.run([job(url="u1")], [], PROFILE, KeywordScorer(), store)
    second = pipeline.run([job(url="u1"), job(title="Data Intern", url="u2")], [], PROFILE, KeywordScorer(), store)
    assert len(first.kept) == 1
    assert [j.title for j in second.kept] == ["Data Intern"]


def test_unscored_jobs_are_retried_next_run(tmp_path):
    class Failing:
        def score(self, j, profile):
            j.score, j.reason = None, "Not scored: API error 500"

    store = SeenStore(tmp_path / "seen.db")
    pipeline.run([job(url="u1")], [], PROFILE, Failing(), store)
    again = pipeline.run([job(url="u1")], [], PROFILE, KeywordScorer(), store)
    assert len(again.kept) == 1


def test_finnish_optional_is_not_skipped():
    for text in ["No Finnish required.", "Finnish is a plus.", "Finnish language skills are not required"]:
        assert filters.skip_reason(job(description=text), PROFILE) is None, text
