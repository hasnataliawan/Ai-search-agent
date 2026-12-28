<p align="center"><img src="docs/banner.webp" alt="Job Hunt Agent: what it does, its tech and a screenshot" width="100%"></p>

# Job Hunt Agent

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white) ![Claude API](https://img.shields.io/badge/Claude_API-D97757?logo=anthropic&logoColor=white) ![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white) ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-2088FF?logo=githubactions&logoColor=white) ![pytest](https://img.shields.io/badge/pytest-0A9EDC?logo=pytest&logoColor=white) ![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

An AI agent that finds English-friendly AI and automation internships in Finland, throws out the ones that don't fit, and scores the rest against my profile with Claude. Every Monday it writes a short digest of the best new matches and can send them to my phone.

I built it because checking Duunitori, company career pages and LinkedIn by hand every day took me hours, and most listings needed fluent Finnish or five years of experience.

> **Result line:** first live run (22 Dec 2026) checked 48 Duunitori listings and filtered out 36 automatically (17 senior, 14 needing Finnish, 4 wrong location, 1 written in Finnish), leaving 12 to score.

<!-- Add a demo GIF here: record `python -m job_hunt_agent --sample --no-llm` in a terminal. -->

## What it does

```mermaid
flowchart LR
    A[Duunitori searches<br/>Greenhouse / Lever career pages] --> B[Normalise and de-duplicate]
    B --> C{Seen before?}
    C -- yes --> X[Skip]
    C -- no --> D{Rule filters<br/>Finnish required? senior? location? keywords?}
    D -- fails --> F[Filtered out, counted in digest]
    D -- passes --> E[Claude scores fit 0-100<br/>structured JSON: score, reason, skills]
    E --> G[Markdown digest<br/>digests/digest-YYYY-MM-DD.md]
    G --> H[Optional Telegram message]
```

1. **Fetch** listings from every source in `config/sources.yaml`. A broken source is reported in the digest and never stops the run.
2. **De-duplicate** the same role posted on two boards, and skip anything reported in an earlier week (`data/seen.db`).
3. **Filter with rules first.** Listings that ask for fluent Finnish, are written in Finnish, are senior roles, are in the wrong place, or don't mention the target field are dropped before any LLM call. This keeps cost and noise down.
4. **Score with Claude.** Each remaining listing gets a 0-100 fit score, a one-sentence reason, matched skills and up to three missing skills. Structured outputs guarantee the answer parses; the profile part of the prompt is cached across calls.
5. **Report** a ranked Markdown digest, and optionally message the top five to Telegram.

## Sample output

From `python -m job_hunt_agent --sample --no-llm` (bundled sample listings, free keyword scoring):

| Score | Role | Company | Where | Why |
| --- | --- | --- | --- | --- |
| 60 | Summer Trainee, AI Specialist (UPM AI Program) | UPM | Helsinki | Keyword match: 2 of your skills, entry-level. |
| 60 | Tech Trainee 2027-28: AI Engineer (AIOps) | SEB | Stockholm | Keyword match: 2 of your skills, entry-level. |

Filtered out: 1 needs Finnish, 1 senior role, 1 listing is in Finnish.

With Claude scoring, the "Why" column reads like _"Entry-level AI role in English that asks for Python and RAG; a student fits."_

## Built with

- **Python 3.10+**: language
- **Claude API (structured outputs, prompt caching)**: AI
- **httpx, BeautifulSoup**: scraping
- **Pydantic, PyYAML**: data and config
- **SQLite**: seen-list
- **GitHub Actions**: weekly schedule
- **pytest**: tests

## Run it

Needs Python 3.10+.

```bash
pip install -r requirements.txt

# Free, offline demo with bundled sample listings
python -m job_hunt_agent --sample --no-llm

# Real run with Claude scoring
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python -m job_hunt_agent
```

Useful flags: `--no-llm` (keyword scoring, no API cost), `--all` (include listings seen before), `--top 10`, `--min-score 50`, `--notify` (Telegram), `-v`.

The model defaults to `claude-opus-5-6` and can be changed with the `JOB_AGENT_MODEL` environment variable. Scoring uses low effort and a cached profile prompt; expect roughly one cent per scored listing (estimate, check your own usage).

### Make it yours

- `config/profile.yaml`: your summary, skills, languages, target places and keywords. The scorer compares every listing to this.
- `config/sources.yaml`: Duunitori searches, plus any company whose careers page runs on Greenhouse or Lever.

### Weekly run on GitHub Actions

`.github/workflows/weekly-digest.yml` runs every Monday at 08:00 Finnish time and commits the new digest to `digests/`. Add these repository secrets (Settings → Secrets and variables → Actions):

| Secret | Needed? | What for |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | Optional | Claude scoring. Without it the run uses free keyword scoring. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Optional | Top matches sent to your phone. |

The repo is public, so the digests are too. Keep that in mind, or change the workflow to upload the digest as an artifact instead of committing it.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

Tests cover the source parsers (with recorded JSON), the filters (including "No Finnish required" not being mistaken for "Finnish required"), de-duplication, the seen-list, and the Claude scorer with a fake client. No test calls the network or the API.

## Project layout

```
job_hunt_agent/
  sources/      duunitori.py, greenhouse.py, lever.py  (one module per job board)
  filters.py    rule-based filters that run before the LLM
  scorer.py     ClaudeScorer (structured output) and KeywordScorer (offline)
  pipeline.py   fetch → dedupe → filter → score → digest
  digest.py     Markdown report
  store.py      SQLite list of listings already reported
  notify.py     optional Telegram message
config/         profile.yaml, sources.yaml
tests/
```

## What I learned / next steps

- Cheap rules before the LLM cut most of the noise and most of the cost.
- Duunitori's API returns only the start of each description, so a few Finnish-only roles slip through the filter. Next: fetch the full listing page for the jobs that pass.
- Next: a cover-letter draft for each top match (from my real CV only, approved by me before sending), and more sources.

The wider plan this project started from is in [PLAN.md](PLAN.md).

## Contributing

This is a portfolio project, but issues and suggestions are welcome. To propose a change, open an issue first, then a pull request from a branch with a short description and passing tests.

## License

[MIT](LICENSE).
