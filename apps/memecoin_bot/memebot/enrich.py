"""Async enrichment: token metadata (IPFS JSON), on-chain mint checks, creator history, X/Twitter.

Every result is posted to a queue that the engine drains on its next tick. A failed check
posts {"error": ...}; the engine's gates decide what an error means (default: reject).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

log = logging.getLogger("memebot.enrich")

RESERVED_X_PATHS = {"i", "home", "search", "intent", "share", "hashtag", "explore", "settings", "messages",
                    "notifications", "compose", "login", "signup", "tos", "privacy"}
HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
IPFS_RE = re.compile(r"/ipfs/([A-Za-z0-9]+)(/.*)?$")


# ------------------------------------------------------------------ pure helpers (tested)
def classify_twitter(value: str | None) -> tuple[str | None, str | None]:
    """Return (kind, handle). kind: profile | status | community | search | other | None."""
    if not value or not isinstance(value, str):
        return None, None
    v = value.strip()
    if v.startswith("@") and HANDLE_RE.match(v[1:]):
        return "profile", v[1:]
    if "://" not in v:
        v = "https://" + v
    try:
        u = urlparse(v)
    except ValueError:
        return "other", None
    host = (u.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("mobile."):
        host = host[7:]
    if host not in ("x.com", "twitter.com"):
        return "other", None
    parts = [p for p in u.path.split("/") if p]
    if not parts:
        return "other", None
    if parts[0] == "i" and len(parts) >= 3 and parts[1] == "communities":
        return "community", None
    if parts[0].lower() == "search":
        return "search", None
    handle = parts[0]
    if handle.lower() in RESERVED_X_PATHS or not HANDLE_RE.match(handle):
        return "other", None
    if len(parts) >= 3 and parts[1] == "status":
        return "status", handle
    return "profile", handle


def _clean_url(value) -> str | None:
    if not value or not isinstance(value, str):
        return None
    v = value.strip()
    return v[:300] if len(v) >= 4 else None


def parse_metadata(js: dict) -> dict:
    ext = js.get("extensions") if isinstance(js.get("extensions"), dict) else {}
    twitter = _clean_url(js.get("twitter") or ext.get("twitter"))
    telegram = _clean_url(js.get("telegram") or ext.get("telegram"))
    website = _clean_url(js.get("website") or ext.get("website"))
    if website:
        host = (urlparse(website if "://" in website else "https://" + website).hostname or "").lower()
        if host.endswith(("x.com", "twitter.com", "t.me", "pump.fun")):
            website = None  # a social link pasted as "website" is not a website
    kind, handle = classify_twitter(twitter)
    return {
        "name": str(js.get("name", ""))[:64],
        "symbol": str(js.get("symbol", ""))[:24],
        "description": str(js.get("description", ""))[:500],
        "image": _clean_url(js.get("image")),
        "twitter": twitter,
        "twitter_kind": kind,
        "twitter_handle": handle if kind == "profile" else None,
        "twitter_author": handle if kind == "status" else None,
        "telegram": telegram,
        "website": website,
    }


def metadata_urls(uri: str, gateways: list[str]) -> list[str]:
    urls = [uri] if uri.startswith("http") else []
    m = IPFS_RE.search(uri) if uri else None
    if uri.startswith("ipfs://"):
        cid_path = uri[len("ipfs://"):]
        urls += [g + cid_path for g in gateways]
    elif m:
        urls += [g + m.group(1) + (m.group(2) or "") for g in gateways]
    return list(dict.fromkeys(urls))


def parse_mint_account(value: dict | None) -> dict:
    if not value:
        return {"error": "mint account not found"}
    data = value.get("data")
    if not isinstance(data, dict) or "parsed" not in data:
        return {"error": "mint account not parsable"}
    parsed = data["parsed"]
    info = parsed.get("info", {})
    if parsed.get("type") != "mint":
        return {"error": f"not a mint ({parsed.get('type')})"}
    exts = []
    for ext in info.get("extensions", []) or []:
        name = ext.get("extension", "")
        item = {"name": name}
        if name == "transferFeeConfig":
            state = ext.get("state", {}) or {}
            bps = max((state.get("newerTransferFee") or {}).get("transferFeeBasisPoints", 0) or 0,
                      (state.get("olderTransferFee") or {}).get("transferFeeBasisPoints", 0) or 0)
            item["fee_bps"] = bps
        exts.append(item)
    return {
        "program": data.get("program", ""),
        "mint_authority": info.get("mintAuthority"),
        "freeze_authority": info.get("freezeAuthority"),
        "decimals": info.get("decimals"),
        "supply": info.get("supply"),
        "extensions": exts,
    }


# ------------------------------------------------------------------ RPC client
class RpcError(Exception):
    pass


class Rpc:
    def __init__(self, url: str, http: httpx.AsyncClient, timeout_s: float = 6, concurrency: int = 6):
        self.url = url
        self.http = http
        self.timeout = timeout_s
        self.sem = asyncio.Semaphore(concurrency)
        self._id = 0

    async def call(self, method: str, params: list, retries: int = 3):
        delay = 0.5
        for attempt in range(retries):
            self._id += 1
            async with self.sem:
                try:
                    r = await self.http.post(self.url, json={"jsonrpc": "2.0", "id": self._id, "method": method,
                                                             "params": params}, timeout=self.timeout)
                except httpx.HTTPError as exc:
                    err = f"{type(exc).__name__}"
                else:
                    if r.status_code == 200:
                        body = r.json()
                        if "error" in body:
                            raise RpcError(f"{method}: {body['error'].get('message', body['error'])}")
                        return body.get("result")
                    err = f"HTTP {r.status_code}"
            if attempt < retries - 1:
                await asyncio.sleep(delay)
                delay *= 2
        raise RpcError(f"{method}: {err}")


# ------------------------------------------------------------------ social provider
class XApiProvider:
    """X API v2 with a bearer token. Paid API: check current pricing and rate limits."""

    BASE = "https://api.x.com/2"

    def __init__(self, bearer: str, http: httpx.AsyncClient, mention_window_min: int = 30):
        self.headers = {"Authorization": f"Bearer {bearer}"}
        self.http = http
        self.window = mention_window_min
        self.user_cache: dict[str, tuple[float, dict]] = {}

    async def _get(self, path: str, params: dict) -> dict:
        r = await self.http.get(self.BASE + path, params=params, headers=self.headers, timeout=6)
        if r.status_code == 429:
            raise RuntimeError("X rate limited")
        if r.status_code in (401, 403):
            raise RuntimeError(f"X auth/plan error HTTP {r.status_code}")
        r.raise_for_status()
        return r.json()

    async def check(self, meta: dict, mint: str) -> dict:
        out: dict = {"kind": meta.get("twitter_kind")}
        handle = meta.get("twitter_handle")
        if meta.get("twitter_kind") == "profile" and handle:
            cached = self.user_cache.get(handle.lower())
            if cached and time.time() - cached[0] < 3600:
                user = cached[1]
            else:
                js = await self._get(f"/users/by/username/{handle}",
                                     {"user.fields": "created_at,public_metrics,verified"})
                user = js.get("data") or {}
                self.user_cache[handle.lower()] = (time.time(), user)
            if not user:
                out.update(followers=0, account_age_days=0.0, exists=False)
            else:
                pm = user.get("public_metrics", {})
                out["followers"] = int(pm.get("followers_count", 0))
                out["tweets"] = int(pm.get("tweet_count", 0))
                created = user.get("created_at")
                if created:
                    dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    out["account_age_days"] = round((datetime.now(timezone.utc) - dt).total_seconds() / 86400, 2)
                out["exists"] = True
        start = datetime.fromtimestamp(time.time() - self.window * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        js = await self._get("/tweets/search/recent", {
            "query": f'"{mint}" -is:retweet', "max_results": 100, "start_time": start,
            "tweet.fields": "public_metrics,author_id,created_at",
        })
        tweets = js.get("data") or []
        out["mentions"] = len(tweets)
        out["mention_authors"] = len({t.get("author_id") for t in tweets})
        out["mention_engagement"] = sum(
            (t.get("public_metrics", {}).get("like_count", 0) + t.get("public_metrics", {}).get("retweet_count", 0))
            for t in tweets)
        return out


# ------------------------------------------------------------------ enricher
class Enricher:
    def __init__(self, cfg: dict, http: httpx.AsyncClient, rpc: Rpc, social: XApiProvider | None = None):
        self.cfg = cfg
        self.http = http
        self.rpc = rpc
        self.social = social
        self.results: deque[tuple[str, str, dict, float]] = deque()
        self.errors = 0

    def drain(self) -> list[tuple[str, str, dict, float]]:
        out = list(self.results)
        self.results.clear()
        return out

    def _post(self, mint: str, kind: str, data: dict) -> None:
        if data.get("error"):
            self.errors += 1
        self.results.append((mint, kind, data, time.time()))

    def request_basic(self, st) -> None:
        loop = asyncio.get_running_loop()
        loop.create_task(self._guard(st.mint, "metadata", self._metadata(st.uri)))
        loop.create_task(self._guard(st.mint, "onchain", self._onchain(st.mint)))
        if st.creator:
            loop.create_task(self._guard(st.mint, "creator", self._creator(st.creator)))

    def request_social(self, st) -> None:
        if self.social is None:
            self._post(st.mint, "social", {"skipped": "no provider"})
            return
        asyncio.get_running_loop().create_task(
            self._guard(st.mint, "social", self.social.check(st.metadata or {}, st.mint)))

    async def _guard(self, mint: str, kind: str, coro) -> None:
        try:
            data = await coro
        except Exception as exc:  # every failure is visible, never silently "ok"
            data = {"error": f"{type(exc).__name__}: {exc}"[:200]}
        self._post(mint, kind, data)

    async def _metadata(self, uri: str) -> dict:
        if not uri:
            return {"error": "no uri"}
        last = "no url"
        for url in metadata_urls(uri, self.cfg["metadata"]["ipfs_gateways"]):
            try:
                r = await self.http.get(url, timeout=self.cfg["metadata"]["timeout_s"], follow_redirects=True)
                if r.status_code == 200:
                    js = r.json()
                    if isinstance(js, dict):
                        return parse_metadata(js)
                    last = "metadata is not an object"
                else:
                    last = f"HTTP {r.status_code}"
            except (httpx.HTTPError, ValueError) as exc:
                last = type(exc).__name__
        return {"error": last}

    async def _onchain(self, mint: str) -> dict:
        for delay in (0.0, 0.7, 1.5):  # brand-new accounts can lag behind on some RPC nodes
            if delay:
                await asyncio.sleep(delay)
            res = await self.rpc.call("getAccountInfo", [mint, {"encoding": "jsonParsed", "commitment": "confirmed"}])
            value = (res or {}).get("value")
            if value:
                return parse_mint_account(value)
        return {"error": "mint account not found"}

    async def _creator(self, creator: str) -> dict:
        sigs = await self.rpc.call("getSignaturesForAddress", [creator, {"limit": 100}]) or []
        times = [s["blockTime"] for s in sigs if s.get("blockTime")]
        bal = await self.rpc.call("getBalance", [creator, {"commitment": "confirmed"}])
        lamports = (bal or {}).get("value", 0) if isinstance(bal, dict) else (bal or 0)
        return {
            "tx_count": len(sigs),
            "tx_count_capped": len(sigs) >= 100,
            "wallet_age_s": (time.time() - min(times)) if times else 0.0,
            "balance_sol": lamports / 1e9,
        }


class SolPrice:
    def __init__(self, cfg: dict, http: httpx.AsyncClient):
        self.url = cfg["sol_price"]["url"]
        self.refresh = cfg["sol_price"]["refresh_s"]
        self.value = float(cfg["sol_price"]["fallback_usd"])
        self.live = False
        self.http = http

    def get(self) -> float:
        return self.value

    async def run(self) -> None:
        while True:
            try:
                r = await self.http.get(self.url, timeout=5)
                r.raise_for_status()
                amount = float(r.json()["data"]["amount"])
                if amount > 0:
                    self.value, self.live = amount, True
            except Exception as exc:
                log.warning("SOL price fetch failed (%s); using %.2f", exc, self.value)
                self.live = False
            await asyncio.sleep(self.refresh)
