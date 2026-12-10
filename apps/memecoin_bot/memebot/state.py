"""Per-token live state built from feed events, and the features the scorer reads."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import curve
from .feed import NewToken, Trade


@dataclass
class TokenState:
    mint: str
    creator: str
    name: str
    symbol: str
    uri: str
    created_at: float
    dev_tokens: float
    dev_sol: float
    v_sol: float | None
    v_tokens: float | None
    mcap_sol: float | None
    initial_mcap_sol: float | None
    last_trade_at: float
    holders: dict[str, float] = field(default_factory=dict)
    buyers: set[str] = field(default_factory=set)
    n_buys: int = 0
    n_sells: int = 0
    buy_sol: float = 0.0
    sell_sol: float = 0.0
    bundle_tokens: float = 0.0
    dev_sold: bool = False
    migrated: bool = False
    peak_mcap_sol: float = 0.0
    # enrichment results (None = not arrived yet)
    metadata: dict | None = None
    onchain: dict | None = None
    creator_info: dict | None = None
    social: dict | None = None
    social_requested: bool = False
    # decision bookkeeping
    status: str = "new"  # new | watching | awaiting_social | rejected | bought | expired
    reason: str = ""
    score: float | None = None
    components: dict = field(default_factory=dict)
    next_checkpoint: int = 0
    decision_eval_id: int | None = None
    outcome_ref_mcap: float | None = None
    outcome_ref_at: float | None = None
    outcome_max: float = 0.0
    outcome_min: float = float("inf")
    outcome_tp_at: float | None = None
    outcome_sl_at: float | None = None
    outcome_final: float = 1.0
    social_deadline: float = 0.0
    seen_sigs: set[str] = field(default_factory=set)

    @classmethod
    def from_event(cls, ev: NewToken, now: float) -> "TokenState":
        mcap = ev.mcap_sol
        if mcap is None and ev.v_sol and ev.v_tokens:
            mcap = curve.mcap_sol(ev.v_sol, ev.v_tokens)
        st = cls(
            mint=ev.mint,
            creator=ev.creator,
            name=ev.name,
            symbol=ev.symbol,
            uri=ev.uri,
            created_at=now,
            dev_tokens=ev.dev_tokens,
            dev_sol=ev.dev_sol,
            v_sol=ev.v_sol,
            v_tokens=ev.v_tokens,
            mcap_sol=mcap,
            initial_mcap_sol=mcap,
            last_trade_at=now,
        )
        if ev.creator and ev.dev_tokens > 0:
            st.holders[ev.creator] = ev.dev_tokens
        st.peak_mcap_sol = mcap or 0.0
        return st

    def apply_trade(self, tr: Trade, now: float, bundle_window_s: float) -> None:
        self.last_trade_at = now
        if tr.v_sol is not None:
            self.v_sol = tr.v_sol
        if tr.v_tokens is not None:
            self.v_tokens = tr.v_tokens
        if tr.mcap_sol is not None:
            self.mcap_sol = tr.mcap_sol
        elif self.v_sol and self.v_tokens:
            self.mcap_sol = curve.mcap_sol(self.v_sol, self.v_tokens)
        if self.mcap_sol:
            self.peak_mcap_sol = max(self.peak_mcap_sol, self.mcap_sol)
        is_dev = bool(self.creator) and tr.trader == self.creator
        if tr.side == "buy":
            self.n_buys += 1
            self.buy_sol += tr.sol
            if not is_dev:
                self.buyers.add(tr.trader)
                if now - self.created_at <= bundle_window_s:
                    self.bundle_tokens += tr.tokens
        else:
            self.n_sells += 1
            self.sell_sol += tr.sol
            if is_dev:
                self.dev_sold = True
        if tr.new_balance is not None:
            bal = tr.new_balance
        else:
            prev = self.holders.get(tr.trader, 0.0)
            bal = prev + tr.tokens if tr.side == "buy" else max(prev - tr.tokens, 0.0)
        if bal > 0:
            self.holders[tr.trader] = bal
        else:
            self.holders.pop(tr.trader, None)

    def price(self) -> float | None:
        if self.mcap_sol:
            return self.mcap_sol / curve.TOTAL_SUPPLY
        if self.v_sol and self.v_tokens:
            return curve.price_sol(self.v_sol, self.v_tokens)
        return None

    def features(self, now: float, sol_usd: float) -> dict:
        supply = curve.TOTAL_SUPPLY
        others = sorted((b for w, b in self.holders.items() if w != self.creator), reverse=True)
        top1 = others[0] if others else 0.0
        top5 = sum(others[:5])
        mcap = self.mcap_sol or 0.0
        init = self.initial_mcap_sol or mcap or 1.0
        return {
            "age_s": round(now - self.created_at, 2),
            "mcap_sol": round(mcap, 4),
            "mcap_usd": round(mcap * sol_usd, 2),
            "mcap_change_pct": round((mcap / init - 1) * 100, 2) if init else 0.0,
            "n_buys": self.n_buys,
            "n_sells": self.n_sells,
            "unique_buyers": len(self.buyers),
            "buy_sol": round(self.buy_sol, 4),
            "sell_sol": round(self.sell_sol, 4),
            "net_sol": round(self.buy_sol - self.sell_sol, 4),
            "buy_sell_ratio": round(self.n_buys / max(self.n_sells, 1), 3),
            "dev_buy_pct": round(self.dev_tokens / supply * 100, 3),
            "dev_holding_pct": round(self.holders.get(self.creator, 0.0) / supply * 100, 3),
            "bundle_pct": round(self.bundle_tokens / supply * 100, 3),
            "top_holder_pct": round(top1 / supply * 100, 3),
            "top5_holders_pct": round(top5 / supply * 100, 3),
            "dev_sold": self.dev_sold,
            "migrated": self.migrated,
        }
