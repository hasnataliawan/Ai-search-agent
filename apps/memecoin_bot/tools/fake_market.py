"""A fake pump.fun market for demos and end-to-end tests. NOT real data.

Serves, on localhost:
  ws://127.0.0.1:8765          PumpPortal-style feed (subscribeNewToken / subscribeTokenTrade / subscribeAccountTrade)
  http://127.0.0.1:8766/rpc    Solana JSON-RPC subset (getAccountInfo, getSignaturesForAddress, getBalance, getSlot)
  http://127.0.0.1:8766/meta/<mint>.json   token metadata
  http://127.0.0.1:8766/price  Coinbase-style SOL price

Launch profiles: pump (real momentum), rug (dev dumps), bundle (same-block buys), dead, freeze (trap).
Run:  python tools/fake_market.py     then   python -m memebot --config config.demo.yaml run
"""

from __future__ import annotations

import asyncio
import json
import random
import string
import sys
from pathlib import Path

import uvicorn
import websockets
from fastapi import FastAPI, Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from memebot import curve  # noqa: E402

HTTP = "http://127.0.0.1:8766"
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
PROFILES = ["pump", "pump", "rug", "bundle", "dead", "dead", "freeze"]

clients: dict = {}  # ws -> {"new": bool, "tokens": set, "accounts": set}
tokens: dict = {}  # mint -> info
rng = random.Random(42)


def addr(suffix: str = "") -> str:
    base = "".join(rng.choice(B58) for _ in range(44 - len(suffix)))
    return base + suffix


async def broadcast(msg: dict, mint: str, trader: str, is_create: bool = False) -> None:
    data = json.dumps(msg)
    for ws, sub in list(clients.items()):
        if (is_create and sub["new"]) or mint in sub["tokens"] or trader in sub["accounts"]:
            try:
                await ws.send(data)
            except Exception:
                clients.pop(ws, None)


class Token:
    def __init__(self, profile: str):
        self.profile = profile
        self.mint = addr("pump")
        self.creator = addr()
        self.symbol = "".join(rng.choice(string.ascii_uppercase) for _ in range(rng.randint(3, 5)))
        self.v_sol, self.v_tok = curve.INITIAL_V_SOL, curve.INITIAL_V_TOKENS
        self.holders: dict[str, float] = {}

    def state(self) -> dict:
        return {"vSolInBondingCurve": self.v_sol, "vTokensInBondingCurve": self.v_tok,
                "marketCapSol": curve.mcap_sol(self.v_sol, self.v_tok), "bondingCurveKey": "BC" + self.mint[:10],
                "pool": "pump"}

    async def buy(self, trader: str, sol: float) -> None:
        toks = curve.tokens_out(self.v_sol, self.v_tok, sol)
        self.v_sol += sol
        self.v_tok -= toks
        self.holders[trader] = self.holders.get(trader, 0) + toks
        await broadcast({"signature": addr(), "mint": self.mint, "traderPublicKey": trader, "txType": "buy",
                         "tokenAmount": toks, "solAmount": sol, "newTokenBalance": self.holders[trader],
                         **self.state()}, self.mint, trader)

    async def sell(self, trader: str, frac: float = 1.0) -> None:
        toks = self.holders.get(trader, 0) * frac
        if toks <= 0:
            return
        sol = curve.sol_out(self.v_sol, self.v_tok, toks)
        self.v_sol -= sol
        self.v_tok += toks
        self.holders[trader] -= toks
        await broadcast({"signature": addr(), "mint": self.mint, "traderPublicKey": trader, "txType": "sell",
                         "tokenAmount": toks, "solAmount": sol, "newTokenBalance": self.holders[trader],
                         **self.state()}, self.mint, trader)

    async def life(self) -> None:
        dev_sol = 6.0 if self.profile == "bundle" and rng.random() < 0.3 else rng.uniform(0.2, 1.0)
        toks = curve.tokens_out(self.v_sol, self.v_tok, dev_sol)
        self.v_sol += dev_sol
        self.v_tok -= toks
        self.holders[self.creator] = toks
        tokens[self.mint] = self
        await broadcast({"signature": addr(), "mint": self.mint, "traderPublicKey": self.creator, "txType": "create",
                         "initialBuy": toks, "solAmount": dev_sol, "name": f"{self.symbol} coin",
                         "symbol": self.symbol, "uri": f"{HTTP}/meta/{self.mint}.json", **self.state()},
                         self.mint, self.creator, is_create=True)
        buyers = [addr() for _ in range(80)]
        if self.profile == "bundle":
            for b in buyers[:8]:
                await self.buy(b, rng.uniform(0.8, 1.5))
        await asyncio.sleep(2.5)
        if self.profile == "dead":
            for b in buyers[:rng.randint(1, 5)]:
                await self.buy(b, rng.uniform(0.05, 0.3))
                await asyncio.sleep(rng.uniform(2, 8))
            return
        # early momentum for everyone else
        for b in buyers[8:38]:
            await self.buy(b, rng.uniform(0.15, 0.45))
            await asyncio.sleep(rng.uniform(0.15, 0.45))
        if self.profile == "rug":
            await asyncio.sleep(rng.uniform(5, 25))
            await self.sell(self.creator, 1.0)
            for b in buyers[8:38]:
                if rng.random() < 0.7:
                    await self.sell(b, 1.0)
                    await asyncio.sleep(0.2)
            return
        if self.profile == "pump":
            moon = rng.random() < 0.5
            for b in buyers[38:80] if moon else buyers[38:50]:
                await self.buy(b, rng.uniform(0.3, 0.9) if moon else rng.uniform(0.05, 0.2))
                await asyncio.sleep(rng.uniform(0.3, 1.2))
            await asyncio.sleep(rng.uniform(10, 40))
            for b in buyers[8:80]:
                if rng.random() < 0.6:
                    await self.sell(b, rng.uniform(0.5, 1.0))
                    await asyncio.sleep(rng.uniform(0.2, 1.0))


async def launcher() -> None:
    while True:
        asyncio.create_task(Token(rng.choice(PROFILES)).life())
        await asyncio.sleep(rng.uniform(1.0, 3.0))


async def ws_handler(ws) -> None:
    clients[ws] = {"new": False, "tokens": set(), "accounts": set()}
    try:
        async for raw in ws:
            msg = json.loads(raw)
            sub = clients[ws]
            m = msg.get("method", "")
            keys = msg.get("keys", [])
            if m == "subscribeNewToken":
                sub["new"] = True
            elif m == "subscribeTokenTrade":
                sub["tokens"].update(keys)
            elif m == "unsubscribeTokenTrade":
                sub["tokens"].difference_update(keys)
            elif m == "subscribeAccountTrade":
                sub["accounts"].update(keys)
            elif m == "unsubscribeAccountTrade":
                sub["accounts"].difference_update(keys)
            await ws.send(json.dumps({"message": f"Successfully handled {m}"}))
    finally:
        clients.pop(ws, None)


app = FastAPI()


@app.get("/price")
def price():
    return {"data": {"amount": f"{150 + rng.uniform(-1, 1):.2f}", "base": "SOL", "currency": "USD"}}


@app.get("/meta/{name}")
def meta(name: str):
    mint = name.removesuffix(".json")
    t = tokens.get(mint)
    sym = t.symbol if t else "UNK"
    socials = {} if (t and t.profile == "dead" and rng.random() < 0.5) else {
        "twitter": f"https://x.com/{sym.lower()}coin", "telegram": f"https://t.me/{sym.lower()}", "website": f"https://{sym.lower()}.example"}
    return {"name": f"{sym} coin", "symbol": sym, "description": f"The {sym} community coin. Not a real coin: demo data.",
            "image": f"{HTTP}/img/{mint}.png", **socials}


@app.post("/rpc")
async def rpc(request: Request):
    body = await request.json()
    method, params = body["method"], body.get("params", [])
    t = tokens.get(params[0]) if params and isinstance(params[0], str) else None
    if method == "getSlot":
        result = 300_000_000
    elif method == "getAccountInfo":
        freeze = "FrzAuth111111111111111111111111111111111111" if (t and t.profile == "freeze") else None
        result = {"value": {"owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "data": {"program": "spl-token",
                  "parsed": {"type": "mint", "info": {"mintAuthority": None, "freezeAuthority": freeze, "decimals": 6,
                                                      "supply": "1000000000000000"}}}}} if t else {"value": None}
        if t is None:
            result = {"value": {"data": {"program": "spl-token", "parsed": {"type": "mint", "info": {
                "mintAuthority": None, "freezeAuthority": None, "decimals": 6, "supply": "1"}}}}}
    elif method == "getSignaturesForAddress":
        import time as _t
        n = rng.randint(3, 100)
        result = [{"signature": addr(), "blockTime": int(_t.time()) - rng.randint(60, 40 * 86400)} for _ in range(n)]
    elif method == "getBalance":
        result = {"value": int(rng.uniform(0.1, 5) * 1e9)}
    else:
        return {"jsonrpc": "2.0", "id": body.get("id"), "error": {"code": -32601, "message": "not in fake market"}}
    return {"jsonrpc": "2.0", "id": body.get("id"), "result": result}


async def main() -> None:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8766, log_level="warning"))
    async with websockets.serve(ws_handler, "127.0.0.1", 8765):
        asyncio.create_task(launcher())
        print("fake market: ws://127.0.0.1:8765  http://127.0.0.1:8766  (demo data, not real)")
        await server.serve()


if __name__ == "__main__":
    asyncio.run(main())
