"""LIVE trading: a dedicated bot wallet, PumpPortal's local-transaction API, and a Solana RPC.

The private key is generated and kept on your machine. Transactions are built by PumpPortal,
signed here, and sent through your RPC. The key is never sent anywhere and never logged.

UNVERIFIED: the trade-local request fields (publicKey, action, mint, amount, denominatedInSol,
slippage, priorityFee, pool) and the raw-bytes response follow PumpPortal's docs as I know them;
they could not be checked from the build environment. Paper-test first, then try one tiny live
trade and confirm it on a block explorer before letting the bot run.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import stat
import time
from collections import deque
from pathlib import Path

import base58
import httpx
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0
from solders.pubkey import Pubkey
from solders.transaction import VersionedTransaction

from .enrich import Rpc
from .execution import Fill, Order

log = logging.getLogger("memebot.live")
CLOSE_ACCOUNT_IX = 9  # same index in SPL Token and Token-2022


# ------------------------------------------------------------------ wallet
def create_wallet(path: Path) -> str:
    if path.exists():
        raise FileExistsError(f"{path} already exists; refusing to overwrite a wallet")
    path.parent.mkdir(parents=True, exist_ok=True)
    kp = Keypair()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        json.dump(list(bytes(kp)), fh)  # solana-cli keypair format
    return str(kp.pubkey())


def load_wallet(path: Path) -> Keypair:
    env = os.environ.get("MEMEBOT_PRIVATE_KEY")
    if env:
        return Keypair.from_base58_string(env.strip())
    if not path.exists():
        raise FileNotFoundError(f"no wallet at {path}; run `python -m memebot wallet new`")
    return Keypair.from_bytes(bytes(json.loads(path.read_text())))


# ------------------------------------------------------------------ helpers
def balance_deltas(tx: dict, owner: str, mint: str) -> tuple[float, float, float]:
    """(sol_delta, token_delta, network_fee_sol) for `owner` from a jsonParsed transaction."""
    meta = tx["meta"]
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in tx["transaction"]["message"]["accountKeys"]]
    idx = keys.index(owner)
    sol_delta = (meta["postBalances"][idx] - meta["preBalances"][idx]) / 1e9

    def tokens(balances):
        total = 0.0
        for b in balances or []:
            if b.get("owner") == owner and b.get("mint") == mint:
                ui = b.get("uiTokenAmount", {})
                total += float(ui.get("uiAmountString") or ui.get("uiAmount") or 0)
        return total

    return sol_delta, tokens(meta.get("postTokenBalances")) - tokens(meta.get("preTokenBalances")), meta["fee"] / 1e9


class LiveExecutor:
    mode = "live"

    def __init__(self, cfg: dict, http: httpx.AsyncClient, rpc: Rpc, keypair: Keypair):
        self.cfg = cfg
        self.live = cfg["live"]
        self.costs = cfg["costs"]
        self.http = http
        self.rpc = rpc
        self.kp = keypair
        self.pub = str(keypair.pubkey())
        self.done: deque[Fill] = deque()
        self.wallet_sol: float | None = None

    def get_wallet_sol(self) -> float | None:
        return self.wallet_sol

    async def refresh_balance_loop(self) -> None:
        while True:
            try:
                res = await self.rpc.call("getBalance", [self.pub, {"commitment": "confirmed"}])
                self.wallet_sol = (res or {}).get("value", 0) / 1e9
            except Exception as exc:
                log.warning("balance refresh failed: %s", exc)
            await asyncio.sleep(15)

    def submit(self, order: Order, now: float) -> None:
        asyncio.get_running_loop().create_task(self._run(order))

    def tick(self, now: float) -> list[Fill]:
        out = list(self.done)
        self.done.clear()
        return out

    async def _run(self, order: Order) -> None:
        try:
            fill = await (self._buy(order) if order.side == "buy" else self._sell(order))
        except Exception as exc:
            fill = Fill(order.id, order.mint, order.side, False, time.time(), note=f"{type(exc).__name__}: {exc}"[:200])
        self.done.append(fill)

    async def _trade_tx(self, payload: dict) -> bytes:
        r = await self.http.post(self.live["trade_api_url"], data=payload, timeout=10)
        if r.status_code != 200:
            raise RuntimeError(f"trade API HTTP {r.status_code}: {r.text[:150]}")
        tx = VersionedTransaction.from_bytes(r.content)
        return bytes(VersionedTransaction(tx.message, [self.kp]))

    async def _send_and_confirm(self, raw: bytes) -> str:
        sig = await self.rpc.call("sendTransaction", [base64.b64encode(raw).decode(), {
            "encoding": "base64", "skipPreflight": True, "maxRetries": 3}], retries=1)
        deadline = time.time() + self.live["confirm_timeout_s"]
        while time.time() < deadline:
            await asyncio.sleep(1.0)
            res = await self.rpc.call("getSignatureStatuses", [[sig]])
            st = (res or {}).get("value", [None])[0]
            if st:
                if st.get("err"):
                    raise RuntimeError(f"transaction failed on-chain: {st['err']} ({sig})")
                if st.get("confirmationStatus") in ("confirmed", "finalized"):
                    return sig
        raise TimeoutError(f"not confirmed in {self.live['confirm_timeout_s']}s ({sig})")

    async def _tx_details(self, sig: str) -> dict:
        for _ in range(5):
            tx = await self.rpc.call("getTransaction", [sig, {"encoding": "jsonParsed", "commitment": "confirmed",
                                                              "maxSupportedTransactionVersion": 0}])
            if tx:
                return tx
            await asyncio.sleep(1.0)
        raise RuntimeError(f"transaction details unavailable ({sig})")

    async def _buy(self, order: Order) -> Fill:
        fee_frac = (self.costs["platform_fee_pct"] + self.costs["api_fee_pct"]) / 100
        fixed = self.costs["priority_fee_sol"] + self.costs["ata_rent_sol"] + 0.00001
        spend = (order.sol - fixed) / (1 + fee_frac)  # keep the total inside the order budget
        if spend <= 0:
            return Fill(order.id, order.mint, "buy", False, time.time(), note="budget below fixed costs")
        raw = await self._trade_tx({
            "publicKey": self.pub, "action": "buy", "mint": order.mint, "amount": round(spend, 6),
            "denominatedInSol": "true", "slippage": self.live["slippage_pct"],
            "priorityFee": self.costs["priority_fee_sol"], "pool": self.live["pool"],
        })
        try:
            sig = await self._send_and_confirm(raw)
        except TimeoutError as exc:
            # The buy may still land after our timeout: never leave tokens the bot doesn't know about.
            await asyncio.sleep(10)
            held = await self._token_balance(order.mint)
            if held > 0:
                return Fill(order.id, order.mint, "buy", True, time.time(), sol=order.sol, tokens=held,
                            price=order.sol / held, tx=str(exc), note="confirmed late; cost estimated from budget")
            raise
        sol_delta, tok_delta, net_fee = balance_deltas(await self._tx_details(sig), self.pub, order.mint)
        spent = -sol_delta
        return Fill(order.id, order.mint, "buy", tok_delta > 0, time.time(), sol=spent, tokens=tok_delta,
                    price=spent / tok_delta if tok_delta else 0.0, fees_sol=net_fee, tx=sig,
                    note="" if tok_delta > 0 else "no tokens received")

    async def _sell(self, order: Order) -> Fill:
        slip = min(self.live["slippage_pct"] * (1 + order.attempt), 50)
        prio = self.costs["priority_fee_sol"] * (1 + order.attempt)
        amount = "100%" if order.close_account else f"{order.tokens:.6f}"
        raw = await self._trade_tx({
            "publicKey": self.pub, "action": "sell", "mint": order.mint, "amount": amount,
            "denominatedInSol": "false", "slippage": slip, "priorityFee": prio, "pool": self.live["pool"],
        })
        sig = await self._send_and_confirm(raw)
        sol_delta, tok_delta, net_fee = balance_deltas(await self._tx_details(sig), self.pub, order.mint)
        sold = -tok_delta
        received = sol_delta
        note = ""
        if order.close_account and self.costs["close_token_account"]:
            try:
                received += await self._close_empty_accounts(order.mint)
            except Exception as exc:  # rent stays recoverable later; never blocks the sell result
                note = f"close account failed: {exc}"[:120]
        return Fill(order.id, order.mint, "sell", sold > 0, time.time(), sol=received, tokens=sold,
                    price=sol_delta / sold if sold else 0.0, fees_sol=net_fee, tx=sig,
                    note=note if sold > 0 else "no tokens sold")

    async def _token_balance(self, mint: str) -> float:
        res = await self.rpc.call("getTokenAccountsByOwner", [self.pub, {"mint": mint}, {"encoding": "jsonParsed"}])
        return sum(float(a["account"]["data"]["parsed"]["info"]["tokenAmount"].get("uiAmountString") or 0)
                   for a in (res or {}).get("value", []))

    async def _close_empty_accounts(self, mint: str) -> float:
        res = await self.rpc.call("getTokenAccountsByOwner", [self.pub, {"mint": mint}, {"encoding": "jsonParsed"}])
        refunded = 0.0
        for acc in (res or {}).get("value", []):
            info = acc["account"]["data"]["parsed"]["info"]
            if float(info["tokenAmount"].get("uiAmountString") or 0) > 0:
                continue
            program = Pubkey.from_string(acc["account"]["owner"])
            account = Pubkey.from_string(acc["pubkey"])
            owner = self.kp.pubkey()
            ix = Instruction(program, bytes([CLOSE_ACCOUNT_IX]), [
                AccountMeta(account, False, True), AccountMeta(owner, False, True), AccountMeta(owner, True, False)])
            bh = await self.rpc.call("getLatestBlockhash", [{"commitment": "confirmed"}])
            msg = MessageV0.try_compile(owner, [ix], [], Hash.from_string(bh["value"]["blockhash"]))
            sig = await self._send_and_confirm(bytes(VersionedTransaction(msg, [self.kp])))
            sol_delta, _, _ = balance_deltas(await self._tx_details(sig), self.pub, mint)
            refunded += sol_delta
        return refunded


def pubkey_of(kp: Keypair) -> str:
    return str(kp.pubkey())


def is_valid_pubkey(value: str) -> bool:
    try:
        return len(base58.b58decode(value)) == 32
    except ValueError:
        return False
