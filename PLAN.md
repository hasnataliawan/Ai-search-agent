# Master Plan: AI Agent Portfolio

This plan covers 8 ideas: what each one is, how to build it, what to change about it, and how to test it before it goes live.

**The process for every project: Plan → Build → Demo (30 days, shadow/paper mode) → Go-live gate → Live.**

---

## 0. Main recommendation: build one platform, not 8 separate bots

Most of the 8 ideas need the same parts. If each one is built from scratch, the same plumbing gets written 8 times. Instead, build a shared **core** once and make each idea a small "app" on top of it.

### Consolidation (8 ideas → 5 products)

| # | Your idea | Recommendation | Product |
|---|-----------|----------------|---------|
| 1 | AI agency that finds clients 24/7 | Keep. This is the main revenue engine | **A. Agency OS** |
| 2 | Product design agent | Merge into #1 as a service the agency sells | **A. Agency OS** (module) |
| 3 | Job-hunting agent | Keep, but always with a human approval step | **B. Career Agent** |
| 4 | AI/tech news → social videos | Merge with #5: one engine, many niches | **C. Media Engine** |
| 5 | Crypto news → social videos | Same engine as #4 with a different niche config | **C. Media Engine** |
| 6 | Crypto trading bot (multi-agent) | Keep. It shares the data layer with #7 and #8 | **D. Trading Engine** |
| 7 | Meme-coin bot | A strategy plugin of #6, rebuilt around risk (see §D) | **D. Trading Engine** (strategy) |
| 8 | Polymarket bot | Its own product that reuses the D data layer | **E. Prediction-Market Bot** |

### Shared core (`core/`)

| Module | Purpose | Suggested tech |
|--------|---------|----------------|
| `llm` | One wrapper for all model calls: retries, cost tracking, prompt caching | Anthropic API / Claude Agent SDK. Haiku for cheap classification, Sonnet for workers, Opus for final verdicts and reviews |
| `agents` | Base agent class, tool registry, multi-agent handoff | Claude Agent SDK (Python) |
| `scheduler` | Runs jobs 24/7 with retries and crash recovery | Start with APScheduler or Celery + Redis. Move to Temporal when workflows get long |
| `ingest` | RSS, web scraping, social feeds, exchange data | `feedparser`, Playwright, Apify actors, `ccxt` |
| `memory` | Structured data plus vector search ("have we seen this lead/news before?") | Postgres + pgvector |
| `approvals` | Human-in-the-loop: the agent proposes, you approve from your phone | Telegram bot with Approve/Reject buttons |
| `observability` | Logs, LLM cost per product, alerts | Structured logs, Grafana or a simple admin dashboard, Telegram alerts |
| `secrets` | API keys and wallet keys, never in git | `.env` locally, a secret manager in production. Trading keys **without withdrawal permission** |

**Infrastructure:** one VPS (Hetzner or DigitalOcean, about $20–40/month) running Docker Compose: Postgres, Redis, workers and an admin dashboard (Next.js or a simple FastAPI page). Scale up only once something makes money.

### Repo layout

```
core/            shared modules (above)
apps/agency/     A. Agency OS (incl. design module)
apps/career/     B. Career Agent
apps/media/      C. Media Engine (niches/ai_tech.yaml, niches/crypto.yaml)
apps/trading/    D. Trading Engine (strategies/majors.py, strategies/memecoin.py)
apps/polymarket/ E. Prediction-Market Bot
dashboard/       admin UI for all apps
infra/           docker-compose, deploy scripts
```

---

## A. Agency OS (ideas #1 + #2)

**Goal:** a pipeline that finds businesses that need help, contacts them, closes deals with your involvement, and delivers services that are mostly productized.

### Change: sell productized packages, not "anything AI"
An agency that offers everything converts badly. Start with **3 fixed-price packages** that agents can deliver mostly on their own:
1. **AI receptionist:** a website chatbot plus an appointment-booking agent (clinics, salons, dentists, real estate)
2. **Email/WhatsApp auto-reply agent** for small businesses
3. **Website rebuild + AI chat:** for businesses whose site is outdated or not mobile-friendly

Add these later: inventory and profit dashboards, sales lead-gen-as-a-service, custom automations, and product design (#2).

### Agents
| Agent | Job |
|-------|-----|
| **Prospector** | Searches Google Maps, directories and job posts like "need website" or "hiring receptionist" for businesses in your target niche and city |
| **Auditor** | Visits each prospect's site and scores it on speed, mobile, SSL, chatbot or not, booking or not, and reviews. Writes a 1-page "what you're missing" audit, which becomes the hook |
| **Outreach** | Writes a personalized email or LinkedIn note that cites the audit. Sends through a warmed-up domain with low daily volume |
| **Inbox/SDR** | Classifies replies (interested / not now / unsubscribe), answers FAQs and books a call on your calendar |
| **Proposal** | Builds a proposal and quote from the package templates |
| **Delivery** | Builds the deliverable from templates: chatbot config, booking flow, site from a template. **You review before the client sees it** |
| **Designer (#2)** | Turns a client brief into moodboards, product concepts, mockups and spec sheets using image models and design templates. Iterates on client feedback |
| **Account manager** | Monthly report to the client, upsell suggestions |

### Important rules
- **Cold email law:** CAN-SPAM (US), GDPR/PECR (EU/UK) and CASL (Canada). Include your real business identity and a working unsubscribe link, and honor opt-outs. Start with B2B in the US, where the rules are lighter.
- **Deliverability:** use a separate sending domain, warm it up for 2–3 weeks, and send at most about 30–50 emails per inbox per day. Mass blasting gets the domain blacklisted.
- **LinkedIn:** automation is against its ToS and accounts get banned. Use it only for manual or approval-gated actions at low volume.

### Demo month KPIs
Leads found per day, audit quality (you rate 20 by hand), reply rate (target >3%), meetings booked, and **first paying client**.

---

## B. Career Agent (idea #3)

### Agents
| Agent | Job |
|-------|-----|
| **Job Scout** | Polls job sources every few hours: LinkedIn job pages (read-only), Indeed, Wellfound, RemoteOK, WeWorkRemotely, YC Work at a Startup, Greenhouse/Lever/Ashby public job boards (these have open JSON APIs) |
| **Matcher** | Scores each job against your profile (skills, salary, remote, visa) and drops anything below the threshold |
| **CV Tailor** | Builds an ATS-friendly CV and cover letter **from your real master CV only**. It reorders and rephrases, and never invents experience |
| **Applier** | Fills Greenhouse/Lever/Ashby forms automatically, which works reliably. LinkedIn Easy Apply only with approval |
| **Networker** | Finds the hiring manager or recruiter and drafts a short connection note. **You click send** |
| **Content agent** | Drafts 2–3 LinkedIn posts per week and GitHub README updates based on what you're actually building (these 5 products are great content). You approve them |
| **Tracker** | A table of applied / response / interview / rejected, plus follow-up reminders |

### Changes
- **Quality over volume.** 10 tailored applications a day beat 200 spam applications. Mass auto-apply gets accounts flagged and wastes your reputation with recruiters.
- **Human approval for anything posted publicly or sent from your LinkedIn.** Bans on your personal account are the biggest risk here.
- **This is the fastest win.** It can be useful within 1–2 weeks of building.

---

## C. Media Engine (ideas #4 + #5)

One pipeline, configured per niche (`ai_tech`, `crypto`, more later).

### Pipeline
1. **News Scout:** RSS (TechCrunch, The Verge, HN, arXiv, company blogs; for crypto: CoinDesk, The Block, Decrypt, CryptoPanic, project announcements, SEC/CFTC releases), plus X lists and Reddit
2. **Ranker:** dedupes (vector similarity), scores for virality and relevance, and keeps the top N per day
3. **Fact-checker:** confirms each story with at least 2 sources. Low confidence → dropped. *This protects the brand.*
4. **Scriptwriter:** a 30–60s vertical script with hook, 3 points and CTA, plus captions and hashtags per platform
5. **Producer:** TTS voiceover (e.g. ElevenLabs), b-roll and AI images, animated captions, rendered with **Remotion** or **ffmpeg** templates
6. **Publisher:** posts through official APIs: Instagram Graph API (Business account), Facebook Pages API, YouTube Shorts API, X API (paid tier), TikTok Content Posting API (needs app audit). Alternatively a scheduler service such as Ayrshare, Buffer or Metricool, which removes most API pain
7. **Analyst:** pulls views and engagement daily and feeds the Ranker and Scriptwriter (what hooks work)

### Changes and rules
- Run it **semi-automatic for the first month**: you approve each video in Telegram with one tap. Then auto-approve categories with a good track record.
- **Label AI-generated content** where platforms require it (TikTok, Meta and YouTube all have disclosure rules).
- Crypto niche: **no "buy this coin" calls.** Present it as news and education, with a disclaimer. That avoids financial-advice trouble and platform strikes.
- Use only licensed or AI-generated visuals. Don't re-upload other people's clips.
- **Monetization:** creator funds, sponsorships, affiliate links, and later funnelling viewers to your agency (A) and newsletter.

---

## D. Trading Engine (ideas #6 + #7)

### Honest framing
- No bot reliably prints money. Most retail bots lose money after fees and slippage. The plan below is built to **prove an edge on paper before risking money**, and to cap losses if the edge is fake.
- **Order spoofing detection:** you can see order-book snapshots, add/cancel patterns and walls disappearing near price through exchange websockets. You cannot see *who* placed orders. Treat it as one weak signal, not a verdict.

### Agents (#6, majors and mid-caps)
| Agent | Input | Output |
|-------|-------|--------|
| **News/Sentiment** (24/7) | Crypto news, macro calendar (CPI, FOMC), geopolitics, X | Per-coin and market sentiment score plus event flags |
| **Market Regime** | BTC dominance, funding rates, open interest, volatility | trending / ranging / risk-off |
| **Screener** | All pairs on the exchange via `ccxt` | Shortlist by volume, volatility, relative strength |
| **Chart/TA** | OHLCV for the shortlist | Setups (breakout, pullback, range) with entry, stop and target, **computed in code, not by an LLM eyeballing charts** |
| **Order-flow** | Order book plus trades websocket | Imbalance, absorption, spoof-like activity, liquidation clusters |
| **Risk Manager** (hard-coded rules, *not* an LLM) | Account state | Position size (e.g. ≤1% risk per trade), max daily loss, max open trades, kill switch |
| **Judge** | All of the above | Final verdict: pair, direction, entry, stop, target and confidence, with written reasoning that is logged |

**Key design principle:** LLMs summarize news and explain reasoning. **Numbers, indicators and risk come from deterministic code.** Every decision is logged, so backtests and post-mortems are possible.

### #7 Meme-coin strategy, with changes
Your idea: find trending meme coins, filter out rugs, target exactly +100%.

Problems and fixes:
- **Most new meme coins go to zero.** A large share of pump.fun-style launches are rugs or dead within days. The rug filter is the whole product.
- **A fixed +100% target with no stop means many trades never hit the target and ride to zero.** Use a **ladder** instead: sell 50% at +100% (initial capital back, so the rest is a "free" position), use a trailing stop on the rest, **and always a hard stop** (e.g. -30 to -40%) or a time stop (exit if nothing happens in X hours).
- **Tiny position sizes:** e.g. 0.5–1% of the bankroll per coin, with many small bets.

Rug-pull and quality filter (all must pass):
- Mint and freeze authority revoked (Solana), LP burned or locked, no honeypot (sell is simulated)
- Top-10 holder concentration below a threshold, dev wallet not dumping, no bundled or sniper-heavy launch
- Real liquidity (e.g. >$30–50k), a sane market-cap / liquidity ratio, organic volume (not wash trading)
- Social: real engagement growth on X/Telegram, not bot accounts. Big-account mentions are a signal, but check whether they are paid promos
- Data sources: DexScreener, GeckoTerminal, Birdeye, Helius (Solana RPC), RugCheck, GoPlus security API

Execution: Jupiter (Solana) or 1inch/Uniswap (EVM), with slippage limits and MEV protection (e.g. Jito bundles on Solana). Use a **dedicated hot wallet holding only the trading bankroll.**

### Testing protocol (required)
1. **Backtest** on historical data (majors: 1–2 years of candles; meme coins: recorded snapshots of past launches)
2. **Paper trade for 30 days** live: same code path, fake fills with realistic fees and slippage
3. **Go-live gate:** positive expectancy after fees, max drawdown within limits, ≥50–100 trades sample
4. **Live with small capital** (money you can afford to lose entirely) for another 30 days, then scale slowly

---

## E. Prediction-Market Bot (idea #8)

### Recommended niche: **daily weather (temperature) markets**
Why it fits "easy to automate, runs often":
- **New markets every day** (e.g. "highest temperature in NYC/London tomorrow")
- **The edge comes from public data:** professional forecast models (NOAA/NWS, ECMWF, GFS ensembles via Open-Meteo) are often better calibrated than the crowd
- Resolution is objective (official weather station readings), with no insider risk
- Simple loop: fetch forecast ensemble → compute probability per temperature bucket → compare with the market price → buy where `model_prob − price > threshold` → size with fractional Kelly

**Second niche (later):** short-duration crypto up/down markets, reusing signals from the Trading Engine (D). It's more competitive (many bots), so do it only once D shows an edge.

### Components
Market discovery (Polymarket Gamma API) → probability model → edge calculator → order placement (CLOB API, official `py-clob-client`) → position tracker → resolution P&L logger.

### Important
- **Check whether Polymarket is legally accessible in your country** and follow its terms. Some jurisdictions are restricted, and using a VPN to bypass that violates the ToS and can lead to frozen funds.
- Same testing protocol as D: paper → small live → scale.

---

## Timeline (suggested)

Order: **money and fast wins first, risky things last.** Trading stays in paper mode while the revenue products run.

| Month | Build | Demo / run |
|-------|-------|-----------|
| **1** | `core/` (LLM wrapper, scheduler, Postgres, Telegram approvals) · **B. Career Agent** · Trading **data collection starts** (record order books, news, meme launches; needed for backtests) | Career Agent live (approval mode) |
| **2** | **A. Agency OS**: Prospector, Auditor, Outreach, Inbox · first package (AI receptionist) template | Agency demo: outreach at low volume, with manual review |
| **3** | **C. Media Engine** (AI/tech niche first) · Agency delivery templates | Agency live · Media demo (approval mode) |
| **4** | **D. Trading Engine** (#6) plus backtesting · **E. Polymarket weather bot** | Media live + crypto niche added · D and E paper trading |
| **5** | **D. Meme-coin strategy** (#7) · Agency design module (#2) | D, E and meme strategy paper trading continues |
| **6** | Hardening, dashboards, cost optimization | Go-live decision for D/E/meme **only if the gates pass**; tiny capital |

## Go-live checklist (every product)
- [ ] 30 days demo or paper run completed with logged metrics
- [ ] Error rate and crash recovery tested (kill the worker and confirm it resumes)
- [ ] Cost per day known and within budget
- [ ] Kill switch works (one Telegram command stops everything)
- [ ] Legal and ToS review done (email law, platform rules, trading jurisdiction)
- [ ] For money-handling bots: positive expectancy after fees, drawdown within limits, keys without withdrawal rights

## Rough monthly running costs (early stage)
| Item | Est. |
|------|------|
| VPS + DB | $20–60 |
| LLM API (with Haiku for bulk, caching) | $50–300 depending on volume |
| Data/scraping (Apify, X API, crypto data APIs) | $0–200 (start with free tiers) |
| Email sending domains/inboxes | $20–50 |
| TTS + video tools | $20–100 |
| Social scheduler (optional) | $0–50 |

## Decisions needed from you before building
1. **Your location and target markets** (affects email law, Polymarket access, which clients to target)
2. **Agency niche and city/country** for the first prospecting run (e.g. dental clinics in the US/UK)
3. **Your master CV and job preferences** (roles, remote/on-site, salary, countries)
4. **Exchange(s)** for D (Binance, Bybit, OKX...) and chain for meme coins (Solana recommended)
5. **Budget** for APIs per month, and risk capital for later live trading
6. **Which to build first.** Recommended: `core` + Career Agent, then Agency OS
