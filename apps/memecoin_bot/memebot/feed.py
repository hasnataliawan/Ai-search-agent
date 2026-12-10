"""PumpPortal websocket feed.

UNVERIFIED FIELD MAPPING: the field names below follow PumpPortal's data API as I know it
(subscribeNewToken / subscribeTokenTrade / subscribeAccountTrade / subscribeMigration, and
messages carrying txType, mint, traderPublicKey, solAmount, tokenAmount, initialBuy,
vSolInBondingCurve, vTokensInBondingCurve, marketCapSol, name, symbol, uri). I could not
check them against the live API from the build environment. If PumpPortal names a field
differently, fix it in `parse_message` only; nothing else reads raw messages.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

log = logging.getLogger("memebot.feed")


@dataclass
class NewToken:
    mint: str
    creator: str
    name: str
    symbol: str
    uri: str
    dev_tokens: float
    dev_sol: float
    v_sol: float | None
    v_tokens: float | None
    mcap_sol: float | None
    signature: str = ""
    pool: str = "pump"


@dataclass
class Trade:
    mint: str
    trader: str
    side: str  # buy | sell
    sol: float
    tokens: float
    v_sol: float | None
    v_tokens: float | None
    mcap_sol: float | None
    new_balance: float | None = None
    signature: str = ""
    pool: str = ""


@dataclass
class Migration:
    mint: str
    pool: str = ""
    signature: str = ""


def _f(msg: dict, *keys: str) -> float | None:
    for key in keys:
        val = msg.get(key)
        if val is None:
            continue
        try:
            return float(val)
        except (TypeError, ValueError):
            continue
    return None


def parse_message(msg: Any) -> NewToken | Trade | Migration | None:
    """Turn one raw feed message into a typed event, or None for acks/unknown messages."""
    if not isinstance(msg, dict):
        return None
    tx_type = str(msg.get("txType", "")).lower()
    mint = msg.get("mint")
    if not mint:
        return None
    if tx_type == "create":
        return NewToken(
            mint=mint,
            creator=str(msg.get("traderPublicKey", "")),
            name=str(msg.get("name", ""))[:64],
            symbol=str(msg.get("symbol", ""))[:24],
            uri=str(msg.get("uri", "")),
            dev_tokens=_f(msg, "initialBuy", "tokenAmount") or 0.0,
            dev_sol=_f(msg, "solAmount") or 0.0,
            v_sol=_f(msg, "vSolInBondingCurve"),
            v_tokens=_f(msg, "vTokensInBondingCurve"),
            mcap_sol=_f(msg, "marketCapSol"),
            signature=str(msg.get("signature", "")),
            pool=str(msg.get("pool", "pump")),
        )
    if tx_type in ("buy", "sell"):
        return Trade(
            mint=mint,
            trader=str(msg.get("traderPublicKey", "")),
            side=tx_type,
            sol=_f(msg, "solAmount") or 0.0,
            tokens=_f(msg, "tokenAmount") or 0.0,
            v_sol=_f(msg, "vSolInBondingCurve"),
            v_tokens=_f(msg, "vTokensInBondingCurve"),
            mcap_sol=_f(msg, "marketCapSol"),
            new_balance=_f(msg, "newTokenBalance"),
            signature=str(msg.get("signature", "")),
            pool=str(msg.get("pool", "")),
        )
    if tx_type in ("migrate", "migration") or msg.get("method") == "migration":
        return Migration(mint=mint, pool=str(msg.get("pool", "")), signature=str(msg.get("signature", "")))
    return None


Handler = Callable[[dict, float], Awaitable[None] | None]


@dataclass
class PumpPortalFeed:
    """One websocket connection; resubscribes everything after a reconnect."""

    url: str
    on_message: Handler
    batch_ms: int = 250
    token_keys: set[str] = field(default_factory=set)
    account_keys: set[str] = field(default_factory=set)
    connected: bool = False
    last_message_at: float = 0.0
    messages: int = 0
    _pending: list[dict] = field(default_factory=list)
    _ws: Any = None

    def subscribe_tokens(self, mints: list[str]) -> None:
        new = [m for m in mints if m not in self.token_keys]
        if new:
            self.token_keys.update(new)
            self._pending.append({"method": "subscribeTokenTrade", "keys": new})

    def unsubscribe_tokens(self, mints: list[str]) -> None:
        gone = [m for m in mints if m in self.token_keys]
        if gone:
            self.token_keys.difference_update(gone)
            self._pending.append({"method": "unsubscribeTokenTrade", "keys": gone})

    def subscribe_accounts(self, accounts: list[str]) -> None:
        new = [a for a in accounts if a and a not in self.account_keys]
        if new:
            self.account_keys.update(new)
            self._pending.append({"method": "subscribeAccountTrade", "keys": new})

    def unsubscribe_accounts(self, accounts: list[str]) -> None:
        gone = [a for a in accounts if a in self.account_keys]
        if gone:
            self.account_keys.difference_update(gone)
            self._pending.append({"method": "unsubscribeAccountTrade", "keys": gone})

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(self.batch_ms / 1000)
            if self._ws is None or not self._pending:
                continue
            batch, self._pending = self._pending, []
            for payload in _coalesce(batch):
                try:
                    await self._ws.send(json.dumps(payload))
                except Exception as exc:  # connection dropped; resubscribe handles it
                    log.warning("subscribe send failed: %s", exc)
                    break

    async def run(self) -> None:
        import websockets  # imported here so tests and replay don't need it

        flusher = asyncio.create_task(self._flush_loop())
        backoff = 1.0
        try:
            while True:
                try:
                    async with websockets.connect(self.url, ping_interval=20, max_size=2**22) as ws:
                        self._ws = ws
                        self.connected = True
                        backoff = 1.0
                        await ws.send(json.dumps({"method": "subscribeNewToken"}))
                        await ws.send(json.dumps({"method": "subscribeMigration"}))
                        if self.token_keys:
                            await ws.send(json.dumps({"method": "subscribeTokenTrade", "keys": sorted(self.token_keys)}))
                        if self.account_keys:
                            await ws.send(json.dumps({"method": "subscribeAccountTrade", "keys": sorted(self.account_keys)}))
                        self._pending.clear()
                        log.info("feed connected: %s", self.url)
                        async for raw in ws:
                            now = time.time()
                            self.last_message_at = now
                            self.messages += 1
                            try:
                                msg = json.loads(raw)
                            except ValueError:
                                continue
                            res = self.on_message(msg, now)
                            if asyncio.iscoroutine(res):
                                await res
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.warning("feed disconnected (%s); retrying in %.0fs", exc, backoff)
                finally:
                    self._ws = None
                    self.connected = False
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
        finally:
            flusher.cancel()


def _coalesce(batch: list[dict]) -> list[dict]:
    """Merge many small subscribe/unsubscribe calls into one call per method."""
    merged: dict[str, list[str]] = {}
    order: list[str] = []
    for payload in batch:
        method = payload["method"]
        if method not in merged:
            merged[method] = []
            order.append(method)
        merged[method].extend(payload.get("keys", []))
    return [{"method": m, "keys": list(dict.fromkeys(merged[m]))} for m in order]
