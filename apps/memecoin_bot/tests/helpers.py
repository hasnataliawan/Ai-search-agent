"""Synthetic pump.fun launches with internally consistent bonding-curve reserves."""

from __future__ import annotations

import copy
import itertools

from memebot import curve
from memebot.config import DEFAULTS

_sig = itertools.count(1)

GOOD_ONCHAIN = {"program": "spl-token", "mint_authority": None, "freeze_authority": None, "extensions": []}
GOOD_META = {
    "name": "Test", "symbol": "TST", "description": "a perfectly normal test coin for tests",
    "image": "https://example.invalid/i.png", "twitter": "https://x.com/testcoin", "twitter_kind": "profile",
    "twitter_handle": "testcoin", "telegram": "https://t.me/testcoin", "website": "https://testcoin.invalid",
}
GOOD_CREATOR = {"tx_count": 60, "wallet_age_s": 10 * 86400, "balance_sol": 2.0}


def make_cfg(tmp_path, **overrides) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    cfg["_base_dir"] = str(tmp_path)
    cfg["db_path"] = ":memory:"
    for dotted, value in overrides.items():
        node = cfg
        keys = dotted.split("__")
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = value
    return cfg


class CurveSim:
    def __init__(self, mint: str = "MINTpump", creator: str = "DEV", symbol: str = "TST"):
        self.mint, self.creator, self.symbol = mint, creator, symbol
        self.v_sol, self.v_tok = curve.INITIAL_V_SOL, curve.INITIAL_V_TOKENS

    def _state(self) -> dict:
        return {"vSolInBondingCurve": self.v_sol, "vTokensInBondingCurve": self.v_tok,
                "marketCapSol": curve.mcap_sol(self.v_sol, self.v_tok)}

    def create(self, dev_sol: float = 0.5) -> dict:
        toks = curve.tokens_out(self.v_sol, self.v_tok, dev_sol)
        self.v_sol += dev_sol
        self.v_tok -= toks
        return {"txType": "create", "mint": self.mint, "traderPublicKey": self.creator, "initialBuy": toks,
                "solAmount": dev_sol, "name": "Test " + self.symbol, "symbol": self.symbol,
                "uri": "https://example.invalid/meta.json", "signature": f"sig{next(_sig)}", "pool": "pump",
                **self._state()}

    def buy(self, trader: str, sol: float) -> dict:
        toks = curve.tokens_out(self.v_sol, self.v_tok, sol)
        self.v_sol += sol
        self.v_tok -= toks
        return {"txType": "buy", "mint": self.mint, "traderPublicKey": trader, "solAmount": sol,
                "tokenAmount": toks, "signature": f"sig{next(_sig)}", **self._state()}

    def sell(self, trader: str, tokens: float) -> dict:
        sol = curve.sol_out(self.v_sol, self.v_tok, tokens)
        self.v_sol -= sol
        self.v_tok += tokens
        return {"txType": "sell", "mint": self.mint, "traderPublicKey": trader, "solAmount": sol,
                "tokenAmount": tokens, "signature": f"sig{next(_sig)}", **self._state()}


def run_timeline(engine, events: list[tuple[float, str, object]], until: float, step: float = 0.25) -> None:
    """events: (t, 'feed', raw) or (t, 'enrich', (mint, kind, data)); ticks every `step` seconds."""
    events = sorted(events, key=lambda e: e[0])
    i = 0
    t = 0.0
    while t <= until:
        while i < len(events) and events[i][0] <= t:
            et, kind, payload = events[i]
            if kind == "feed":
                engine.on_feed_message(payload, et)
            else:
                mint, what, data = payload
                engine.on_enrichment(mint, what, data, et)
            i += 1
        engine.tick(t)
        t = round(t + step, 6)


def good_enrichment(mint: str, at: float = 0.5) -> list:
    return [(at, "enrich", (mint, "onchain", GOOD_ONCHAIN)), (at, "enrich", (mint, "metadata", GOOD_META)),
            (at, "enrich", (mint, "creator", GOOD_CREATOR))]
