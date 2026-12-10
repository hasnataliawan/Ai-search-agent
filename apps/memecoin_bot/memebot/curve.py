"""Pump.fun bonding-curve math (constant product on virtual reserves).

All amounts are in UI units: SOL (not lamports) and whole tokens (not base units).
Launch parameters (30 virtual SOL, 1.073B virtual tokens, 1B supply) match pump.fun
as publicly documented at the time of writing; the platform has changed fees and
accounts before, so treat these as defaults, not guarantees.
"""

from __future__ import annotations

TOTAL_SUPPLY = 1_000_000_000.0
INITIAL_V_SOL = 30.0
INITIAL_V_TOKENS = 1_073_000_000.0


def price_sol(v_sol: float, v_tokens: float) -> float:
    """Spot price in SOL per token."""
    if v_tokens <= 0:
        raise ValueError("virtual token reserves must be positive")
    return v_sol / v_tokens


def mcap_sol(v_sol: float, v_tokens: float, supply: float = TOTAL_SUPPLY) -> float:
    return price_sol(v_sol, v_tokens) * supply


def tokens_out(v_sol: float, v_tokens: float, sol_in: float) -> float:
    """Tokens received for `sol_in` SOL (after fees have been taken off `sol_in`)."""
    if sol_in <= 0:
        return 0.0
    k = v_sol * v_tokens
    return v_tokens - k / (v_sol + sol_in)


def sol_out(v_sol: float, v_tokens: float, tokens_in: float) -> float:
    """SOL received for selling `tokens_in` tokens (before fees)."""
    if tokens_in <= 0:
        return 0.0
    k = v_sol * v_tokens
    return v_sol - k / (v_tokens + tokens_in)
