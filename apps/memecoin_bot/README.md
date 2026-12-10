# memebot: pump.fun launch scanner, rug filter, scorer and 2x trader

It watches every new pump.fun launch in real time, throws out likely rugs, scores the rest
0–100, buys only the best, and sells at 2x (or at the stop loss or the time limit). A live
dashboard shows every decision. It also learns from what happened to every coin it scored,
including the ones it skipped.

> **Read this first.** Most new memecoins go to zero, and most bots lose money after fees.
> This bot is built to *measure* whether there is an edge before you risk money, and to keep
> losses small if there isn't. It starts in **paper mode** (fake money, real data). Live mode
> stays locked until you finish 20 paper trades and set a confirmation variable. Only fund the
> bot wallet with money you can lose completely.

## How it works

```
pump.fun launch (PumpPortal websocket, pushed the moment it happens)
   │
   ├─ enrichment (async):  metadata JSON (socials, image) · on-chain mint check · creator wallet history
   │
   ├─ checkpoints at 10s, 30s, 60s after launch:
   │     RUG GATES (any fail = reject)        SCORE 0-100 (weighted parts)
   │     - mint/freeze authority active       - momentum: buyers, net SOL in, buy/sell ratio, growth
   │     - Token-2022 traps (delegate, hook)  - distribution: dev %, bundle %, top holders
   │     - dev sold / dev bought > 8%         - dev: wallet age, tx count, other launches
   │     - bundle (same-moment buys) > 15%    - metadata: X, Telegram, website, description, image
   │     - top holder > 6%, top 5 > 25%       - social (optional X API): followers, account age,
   │     - serial launcher, copycat ticker      how many people posted the contract address
   │     - no socials / no image, already ran
   │
   ├─ score >= 65 and risk limits OK  →  BUY  (fixed $ size)
   │
   ├─ exits, checked on every trade:  2x take profit · -35% stop · dev sells · 10 min time stop · no trades
   │
   └─ every scored coin is tracked for 15 min → "would a 2x have hit?" → learner (hourly)
```

Risk rules that always apply: max open positions, max trades per hour, daily loss limit,
cooldown after 4 losses in a row, cash reserve for fees, never buy the same coin twice, and a
kill switch (dashboard button, or create the file `state/STOP`).

## Setup

Quick way: read `START_HERE.txt` and use the one-click scripts (`setup.bat` / `check.bat` / `paper.bat` / `demo.bat` on Windows, the `.sh` versions on Mac/Linux).
Manual way:

```bash
cd apps/memecoin_bot
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pytest            # 35 tests, all offline
```

### 1. Check every API from your machine (do this first)

```bash
python -m memebot check
```

It connects to the PumpPortal feed, waits for one real launch, prints its raw field names,
then fetches that token's metadata, mint account and creator history. **Some parts of this bot
could not be checked against the live APIs when it was built** (see "Unverified parts").
If any line says FAIL, or the raw field names differ from what `memebot/feed.py` expects, fix
that before anything else.

### 2. Paper trade (fake money, real launches)

```bash
python -m memebot run --record
```

Open http://127.0.0.1:8787 for the dashboard. `--record` saves everything the bot saw to
`data/feed-YYYYMMDD.jsonl` so you can replay it later with different settings. Let it run for
days, not minutes: you need hundreds of scored coins before the numbers mean anything.

### 3. Replay and learn

```bash
python -m memebot replay data/feed-20261210.jsonl      # same engine, new settings, seconds instead of hours
python -m memebot learn                                 # learner report on the main database
python -m memebot learn --db state/replay.db --apply    # learn from a replay and save the result
```

### 4. X/Twitter checks (optional, paid)

The X API is paid; check X's current pricing and rate limits. With a bearer token:

```bash
export X_BEARER_TOKEN=...      # never commit this
```

and set `social.provider: x_api` in `config.yaml`. The bot only spends calls on coins that
already pass the gates and score at least `social.min_prescore`, and never more than
`max_calls_per_hour`. Without a key the social part is skipped and the dashboard says so.
X community links (x.com/i/communities/...) count as "has a community", but their member
count can't be read through the API this bot uses.

### 5. Live mode (real money)

Only after paper results you're happy with:

```bash
python -m memebot wallet new          # new keypair saved to state/wallet.json (owner-only file); prints the address
# send a small amount, e.g. $10 of SOL, to that address
export MEMEBOT_LIVE_CONFIRM=I_ACCEPT_I_CAN_LOSE_IT_ALL
# set mode: live in config.yaml
python -m memebot check               # confirms the wallet and its balance
python -m memebot run
```

Live mode refuses to start unless there are 20 closed paper trades, the confirmation variable
is set, and `budget.start_usd` is $100 or less. The bot never uses more than `start_usd` of
SOL even if the wallet holds more. The private key stays on your machine: PumpPortal builds
each transaction, the bot signs it locally, and sends it through your RPC.
**Watch the first live trade on a block explorer before leaving the bot alone.**

### Demo with a fake market

```bash
python tools/fake_market.py &                       # fake launches on localhost: pumps, rugs, bundles, dead coins
python -m memebot --config config.demo.yaml run     # dashboard at http://127.0.0.1:8787
```

Everything in the demo is made up. It exists to see the system work end to end.

![Dashboard running against the fake market](docs-dashboard-demo.png)

## What $10 really buys

Per round trip (buy + sell) on a $3 trade, using the default cost settings:

| Cost | Amount |
|---|---|
| pump.fun fee, ~1.25% each way | ~$0.08 |
| PumpPortal fee, ~0.5% each way (check their fee page) | ~$0.03 |
| Priority fees, 2 × 0.0002 SOL (at $150/SOL) | ~$0.06 |
| Slippage, paper mode assumes 1% each way | ~$0.06 |
| Token account rent, 0.002 SOL | refunded when the bot closes the account after selling |
| **Total** | **~$0.23, about 8% of the trade** |

So every trade starts about 8% down: the price has to rise roughly 2.2x for a net 2x, and a
stop loss usually fills worse than -35% because the price keeps moving while the sell lands.
That's why paper results include all of these costs, and why the learner judges settings by
net PnL.

## Unverified parts

The build environment couldn't reach PumpPortal, Solana RPC or X, so these follow the APIs as
documented when I last saw them and are covered by `python -m memebot check`:

- PumpPortal websocket message fields (`memebot/feed.py`, `parse_message`: the only place raw messages are read)
- PumpPortal `trade-local` request fields and raw-bytes response (`memebot/live.py`)
- pump.fun and PumpPortal fee levels (`costs` in `memebot/config.py`)
- Whether trades after a coin migrates to PumpSwap still arrive on the same feed subscription.
  If they don't, the "no trades" exit closes the position after 2 minutes.

The fomo app isn't used: it has no public API for bots. The bot trades pump.fun coins directly
on-chain, which is what those apps do underneath.

## Self-improvement: what it does and doesn't do

Every hour, once there are at least 200 gate-passing coins with known outcomes, the learner:

1. fits a logistic regression from the score parts to "did a 2x hit before the stop?"
2. turns that into new part weights
3. picks the buy threshold with the best simulated net PnL on the **most recent 30%** of data,
   which the fit never saw
4. applies the change only if it beats the current settings on that held-out data
   (automatically in paper mode; in live mode it only proposes unless you allow it)

It also reports, for each rug gate, how many rejected coins would have hit 2x anyway, so you
can see if a filter is too strict. It cannot create an edge that isn't in the data, and the
market's mood changes. Treat its output as evidence, not a promise.

## Files

```
memebot/feed.py        PumpPortal websocket + message parsing
memebot/enrich.py      metadata, on-chain checks, creator history, X API, SOL price
memebot/state.py       per-token live state and features
memebot/scoring.py     rug gates and the 0-100 score (pure functions)
memebot/engine.py      the decision core (clock-free, so live and replay share it)
memebot/execution.py   orders, fills, cost model, paper executor
memebot/live.py        wallet, PumpPortal trade-local, signing, confirmation, account closing
memebot/risk.py        hard risk rules
memebot/learner.py     self-improvement
memebot/replay.py      recorder + replay (backtesting)
memebot/db.py          SQLite: every number shown comes from here
memebot/dashboard/     FastAPI + one-page dashboard
tools/fake_market.py   fake market for demos and end-to-end tests
```
