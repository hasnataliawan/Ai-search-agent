"""Wires the engine to the real world: feed, enrichment, prices, executor, learner, dashboard."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time

import httpx

from . import learner
from .config import LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE, resolve
from .db import DB
from .engine import Engine
from .enrich import Enricher, Rpc, SolPrice, XApiProvider
from .feed import NewToken, PumpPortalFeed, parse_message
from .replay import Recorder

log = logging.getLogger("memebot")
UA = {"User-Agent": "memebot/0.1"}


class LiveNotAllowed(RuntimeError):
    pass


def live_gate(cfg: dict, db: DB) -> None:
    """Every condition must hold before a single real trade."""
    problems = []
    if os.environ.get(LIVE_CONFIRM_ENV) != LIVE_CONFIRM_VALUE:
        problems.append(f"set {LIVE_CONFIRM_ENV}={LIVE_CONFIRM_VALUE}")
    need = cfg["live"]["required_paper_closed_trades"]
    have = db.count_closed("paper")
    if have < need:
        problems.append(f"finish at least {need} paper trades first (have {have})")
    if cfg["budget"]["start_usd"] > 100:
        problems.append("budget.start_usd above $100: lower it, this bot is for small tests")
    if problems:
        raise LiveNotAllowed("LIVE mode refused:\n  - " + "\n  - ".join(problems))


def make_social(cfg: dict, http: httpx.AsyncClient) -> XApiProvider | None:
    if cfg["social"]["provider"] != "x_api":
        return None
    bearer = os.environ.get("X_BEARER_TOKEN", "")
    if not bearer:
        log.warning("social.provider is x_api but X_BEARER_TOKEN is not set: X checks disabled")
        cfg["social"]["provider"] = "none"
        return None
    return XApiProvider(bearer, http, cfg["social"]["mention_window_min"])


async def run(cfg: dict) -> None:
    import uvicorn

    from .dashboard import create_app

    db = DB(resolve(cfg, cfg["db_path"]))
    http = httpx.AsyncClient(headers=UA, timeout=10)
    rpc = Rpc(cfg["rpc"]["url"], http, cfg["rpc"]["timeout_s"])
    price = SolPrice(cfg, http)
    social = make_social(cfg, http)
    enricher = Enricher(cfg, http, rpc, social)
    recorder = Recorder(resolve(cfg, "data")) if cfg.get("record_feed") else None

    executor = None
    wallet_sol = None
    extra_tasks = []
    if cfg["mode"] == "live":
        live_gate(cfg, db)
        from .live import LiveExecutor, load_wallet

        kp = load_wallet(resolve(cfg, cfg["live"]["wallet_path"]))
        executor = LiveExecutor(cfg, http, rpc, kp)
        wallet_sol = executor.get_wallet_sol
        extra_tasks.append(executor.refresh_balance_loop())
        log.warning("LIVE MODE: trading real money from wallet %s, cap $%s", kp.pubkey(), cfg["budget"]["start_usd"])

    engine_ref: dict = {}
    feed = PumpPortalFeed(cfg["feed"]["url"], on_message=lambda raw, now: engine_ref["e"].on_feed_message(raw, now),
                          batch_ms=cfg["feed"]["subscribe_batch_ms"])
    engine = Engine(cfg, db, executor=executor, feed_ctl=feed, enricher=enricher, recorder=recorder,
                    sol_usd=price.get, wallet_sol=wallet_sol)
    engine_ref["e"] = engine
    engine.restore_positions(time.time())
    engine.feed_status = lambda: {
        "connected": feed.connected, "messages": feed.messages, "subscribed_tokens": len(feed.token_keys),
        "last_message_s": round(time.time() - feed.last_message_at, 1) if feed.last_message_at else None,
        "enrich_errors": enricher.errors, "sol_price_live": price.live,
    }
    db.log_event("info", f"started in {cfg['mode'].upper()} mode, budget ${cfg['budget']['start_usd']}")

    stop_file = resolve(cfg, "state/STOP")

    async def ticker():
        last_price = None
        while True:
            now = time.time()
            try:
                if stop_file.exists() and not engine.risk.killed:
                    engine.kill(now)
                if recorder and price.value != last_price:
                    recorder.write(now, "sol_usd", price.value)
                    last_price = price.value
                engine.tick(now)
            except Exception:
                log.exception("tick failed")
            await asyncio.sleep(0.2)

    async def learn_loop():
        if not cfg["learning"]["enabled"]:
            return
        while True:
            await asyncio.sleep(cfg["learning"]["interval_min"] * 60)
            try:
                report = learner.run(cfg, db)
                if learner.apply_if_allowed(cfg, db, report):
                    db.log_event("info", f"learner applied new weights; threshold {cfg['buy_threshold']}")
            except Exception:
                log.exception("learner failed")

    tasks = [asyncio.create_task(c) for c in (feed.run(), ticker(), price.run(), learn_loop(), *extra_tasks)]
    app = create_app(engine)
    server = uvicorn.Server(uvicorn.Config(app, host=cfg["dashboard"]["host"], port=cfg["dashboard"]["port"],
                                           log_level="warning"))
    log.info("dashboard: http://%s:%s", cfg["dashboard"]["host"], cfg["dashboard"]["port"])
    try:
        await server.serve()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if engine.positions:
            log.warning("stopped with %d open position(s); they are NOT being managed until you restart",
                        len(engine.positions))
        await http.aclose()
        if recorder:
            recorder.close()


async def check(cfg: dict) -> int:
    """Hit every external dependency once and show raw evidence. Run this first on your machine."""
    import websockets

    failures = 0
    http = httpx.AsyncClient(headers=UA, timeout=10)

    def report(name: str, ok: bool, detail: str) -> None:
        nonlocal failures
        failures += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    try:
        r = await http.get(cfg["sol_price"]["url"])
        report("SOL price", r.status_code == 200, r.text[:120])
    except Exception as exc:
        report("SOL price", False, repr(exc))

    rpc = Rpc(cfg["rpc"]["url"], http, cfg["rpc"]["timeout_s"])
    try:
        slot = await rpc.call("getSlot", [])
        report("Solana RPC", isinstance(slot, int), f"slot {slot}")
    except Exception as exc:
        report("Solana RPC", False, repr(exc))

    token = None
    try:
        async with websockets.connect(cfg["feed"]["url"], ping_interval=20) as ws:
            await ws.send(json.dumps({"method": "subscribeNewToken"}))
            deadline = time.time() + 45
            while time.time() < deadline:
                raw = json.loads(await asyncio.wait_for(ws.recv(), timeout=max(1, deadline - time.time())))
                ev = parse_message(raw)
                if isinstance(ev, NewToken):
                    token = ev
                    report("Feed new token", True, f"{ev.symbol} {ev.mint} creator={ev.creator} "
                           f"dev_tokens={ev.dev_tokens:.0f} mcap_sol={ev.mcap_sol}")
                    print("        raw fields:", sorted(raw.keys()))
                    break
                print("        (non-token message)", json.dumps(raw)[:160])
            else:
                report("Feed new token", False, "no create message in 45s")
    except Exception as exc:
        report("Feed websocket", False, repr(exc))

    if token:
        enricher = Enricher(cfg, http, rpc, make_social(cfg, http))
        meta = await enricher._metadata(token.uri)
        report("Metadata (IPFS)", not meta.get("error"), json.dumps(meta)[:200])
        try:
            onchain = await enricher._onchain(token.mint)
            report("On-chain mint check", not onchain.get("error"), json.dumps(onchain)[:200])
        except Exception as exc:
            report("On-chain mint check", False, repr(exc))
        try:
            creator = await enricher._creator(token.creator)
            report("Creator history", True, json.dumps(creator))
        except Exception as exc:
            report("Creator history", False, repr(exc))
        if enricher.social and not meta.get("error"):
            try:
                soc = await enricher.social.check(meta, token.mint)
                report("X API", True, json.dumps(soc))
            except Exception as exc:
                report("X API", False, repr(exc))
        else:
            print("[SKIP] X API: provider off or no metadata")

    wallet = resolve(cfg, cfg["live"]["wallet_path"])
    if wallet.exists() or os.environ.get("MEMEBOT_PRIVATE_KEY"):
        from .live import load_wallet

        kp = load_wallet(wallet)
        try:
            bal = await rpc.call("getBalance", [str(kp.pubkey())])
            report("Bot wallet", True, f"{kp.pubkey()} balance {(bal or {}).get('value', 0) / 1e9:.4f} SOL")
        except Exception as exc:
            report("Bot wallet", False, repr(exc))
    await http.aclose()
    print(f"\n{failures} check(s) failed." if failures else "\nAll checks passed.")
    return 1 if failures else 0
