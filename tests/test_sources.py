import json
from pathlib import Path

import httpx

from job_hunt_agent.sources import duunitori, fetch_all, greenhouse, lever

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_duunitori_parse():
    jobs = duunitori.parse(load("duunitori.json"))
    assert len(jobs) == 2
    j = jobs[0]
    assert j.title == "AI Trainee"
    assert j.company == "Acme Oy"
    assert j.url == "https://duunitori.fi/tyopaikat/tyo/ai-trainee-123"
    assert j.posted == "2026-12-20"
    assert "<" not in j.description and "Python" in j.description


def test_greenhouse_parse_unescapes_html():
    jobs = greenhouse.parse(load("greenhouse.json"), "Acme")
    assert jobs[0].description == "Build automation tools in Python."
    assert jobs[0].location == "Helsinki, Finland"


def test_lever_parse_converts_timestamp():
    jobs = lever.parse(load("lever.json"), "Acme")
    assert jobs[0].posted == "2025-12-17"
    assert jobs[0].location == "Espoo"


def test_fetch_all_keeps_going_when_one_source_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        if "greenhouse" in request.url.host:
            return httpx.Response(404)
        return httpx.Response(200, json=load("lever.json"))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    jobs, errors = fetch_all(
        [{"type": "greenhouse", "board": "nope"}, {"type": "lever", "company": "acme"}, {"type": "x"}],
        client,
    )
    assert [j.title for j in jobs] == ["Data Intern"]
    assert len(errors) == 2
