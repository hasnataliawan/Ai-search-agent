"""Orders, fills, the cost model, and the paper executor.

Paper fills are deliberately pessimistic: they happen `paper_latency_s` after the decision
at whatever the price is then, walk the bonding curve for our size, and pay the platform
fee, the API fee, extra slippage, the priority fee and token-account rent.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Callable

from . import curve
from .state import TokenState

_ids = itertools.count(1)


@dataclass
class Order:
    mint: str
    side: str  # buy | sell
    reason: str
    created_at: float
    sol: float = 0.0  # buy: total SOL budget, all costs included
    tokens: float = 0.0  # sell: tokens to sell
    first_buy: bool = True  # buy: pays token-account rent
    close_account: bool = False  # sell: closes the token account (refunds rent)
    attempt: int = 0  # sell retries: live mode raises slippage and priority fee per attempt
    id: int = field(default_factory=lambda: next(_ids))


@dataclass
class Fill:
    order_id: int
    mint: str
    side: str
    ok: bool
    at: float
    sol: float = 0.0  # buy: total SOL spent incl. costs; sell: net SOL received incl. rent refund
    tokens: float = 0.0
    price: float = 0.0  # average curve price per token, before fees
    fees_sol: float = 0.0
    tx: str = "paper"
    note: str = ""


def _fee_frac(costs: dict) -> float:
    return (costs["platform_fee_pct"] + costs["api_fee_pct"]) / 100


def estimate_buy(st: TokenState, budget_sol: float, costs: dict, first_buy: bool = True,
                 extra_slippage: bool = True) -> tuple[float, float, float]:
    """(tokens, avg_price, fees_sol) for spending `budget_sol` in total."""
    fixed = costs["priority_fee_sol"] + (costs["ata_rent_sol"] if first_buy else 0.0)
    spend = budget_sol - fixed
    if spend <= 0:
        return 0.0, 0.0, 0.0
    to_curve = spend / (1 + _fee_frac(costs))
    if st.v_sol and st.v_tokens and not st.migrated:
        toks = curve.tokens_out(st.v_sol, st.v_tokens, to_curve)
    else:
        price = st.price() or 0.0
        toks = to_curve / price if price else 0.0
    if extra_slippage:
        toks *= 1 - costs["paper_extra_slippage_pct"] / 100
    avg = to_curve / toks if toks else 0.0
    rent = costs["ata_rent_sol"] if first_buy else 0.0
    fees = budget_sol - to_curve - rent
    return toks, avg, fees


def estimate_sell(st: TokenState, tokens: float, costs: dict, close_account: bool = True,
                  extra_slippage: bool = True) -> tuple[float, float, float]:
    """(net_sol, avg_price, fees_sol) for selling `tokens` now."""
    if tokens <= 0:
        return 0.0, 0.0, 0.0
    if st.v_sol and st.v_tokens and not st.migrated:
        gross = curve.sol_out(st.v_sol, st.v_tokens, tokens)
    else:
        gross = tokens * (st.price() or 0.0)
    if extra_slippage:
        gross *= 1 - costs["paper_extra_slippage_pct"] / 100
    fees = gross * _fee_frac(costs) + costs["priority_fee_sol"]
    refund = costs["ata_rent_sol"] if (close_account and costs["close_token_account"]) else 0.0
    net = gross - fees + refund
    return net, gross / tokens, fees


class PaperExecutor:
    mode = "paper"

    def __init__(self, costs: dict, get_state: Callable[[str], TokenState | None]):
        self.costs = costs
        self.get_state = get_state
        self.pending: list[tuple[float, Order]] = []

    def submit(self, order: Order, now: float) -> None:
        self.pending.append((now + self.costs["paper_latency_s"], order))

    def tick(self, now: float) -> list[Fill]:
        due = [(t, o) for t, o in self.pending if t <= now]
        if not due:
            return []
        self.pending = [(t, o) for t, o in self.pending if t > now]
        fills = []
        for t, order in due:
            st = self.get_state(order.mint)
            if st is None or not st.price():
                fills.append(Fill(order.id, order.mint, order.side, False, t, note="no price"))
                continue
            if order.side == "buy":
                toks, avg, fees = estimate_buy(st, order.sol, self.costs, order.first_buy)
                ok = toks > 0
                fills.append(Fill(order.id, order.mint, "buy", ok, t, sol=order.sol if ok else 0.0, tokens=toks,
                                  price=avg, fees_sol=fees, note="" if ok else "budget below fixed costs"))
            else:
                net, avg, fees = estimate_sell(st, order.tokens, self.costs, order.close_account)
                fills.append(Fill(order.id, order.mint, "sell", True, t, sol=net, tokens=order.tokens, price=avg,
                                  fees_sol=fees))
        return fills
