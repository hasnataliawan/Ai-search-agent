"""Hard-coded risk rules. The scorer suggests; this module says no."""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

DAY = 86400.0


class Risk:
    def __init__(self, cfg: dict, db, mode: str, bankroll_file: Path | None = None):
        self.cfg = cfg
        self.b = cfg["budget"]
        self.db = db
        self.mode = mode
        self.bankroll_file = bankroll_file
        self.start_sol: float | None = None
        self.open_cost: dict[str, float] = {}  # mint -> SOL committed (pending or open)
        self.buy_times: deque[float] = deque()
        self.loss_streak = 0
        self.cooldown_until = 0.0
        self.paused = False
        self.killed = False
        self.pause_reason = ""
        if bankroll_file and bankroll_file.exists():
            try:
                self.start_sol = float(json.loads(bankroll_file.read_text())["start_sol"])
            except (ValueError, KeyError, OSError):
                self.start_sol = None

    def ensure_start(self, sol_usd: float) -> None:
        if self.start_sol is None and sol_usd > 0:
            self.start_sol = self.b["start_usd"] / sol_usd
            if self.bankroll_file:
                self.bankroll_file.parent.mkdir(parents=True, exist_ok=True)
                self.bankroll_file.write_text(json.dumps({"start_sol": self.start_sol, "start_usd": self.b["start_usd"],
                                                          "sol_usd_at_start": sol_usd}))

    def realized_pnl_sol(self, since: float = 0.0) -> float:
        return sum(p["pnl_sol"] or 0.0 for p in self.db.closed_positions(self.mode, since))

    def bankroll_sol(self) -> float:
        """Cash the bot may still use: start + realized PnL - SOL tied up in open positions."""
        if self.start_sol is None:
            return 0.0
        return self.start_sol + self.realized_pnl_sol() - sum(self.open_cost.values())

    def daily_pnl_usd(self, now: float) -> float:
        return sum(p["pnl_usd"] or 0.0 for p in self.db.closed_positions(self.mode, now - DAY))

    def can_buy(self, mint: str, cost_sol: float, now: float, wallet_sol: float | None = None) -> tuple[bool, str]:
        if self.killed:
            return False, "kill switch"
        if self.paused:
            return False, f"paused ({self.pause_reason})" if self.pause_reason else "paused"
        if mint in self.open_cost:
            return False, "already holding"
        if now < self.cooldown_until:
            return False, f"cooldown {int(self.cooldown_until - now)}s"
        if len(self.open_cost) >= self.b["max_open"]:
            return False, "max open positions"
        while self.buy_times and now - self.buy_times[0] > 3600:
            self.buy_times.popleft()
        if len(self.buy_times) >= self.b["max_trades_per_hour"]:
            return False, "max trades per hour"
        daily = self.daily_pnl_usd(now)
        if daily <= -abs(self.b["max_daily_loss_usd"]):
            return False, f"daily loss limit (${daily:.2f})"
        if self.bankroll_sol() - cost_sol < self.b["sol_reserve"]:
            return False, "bankroll too small"
        if wallet_sol is not None and wallet_sol - cost_sol < self.b["sol_reserve"]:
            return False, "wallet balance too small"
        return True, ""

    def on_buy_submitted(self, mint: str, cost_sol: float, now: float) -> None:
        self.open_cost[mint] = cost_sol
        self.buy_times.append(now)

    def on_buy_failed(self, mint: str) -> None:
        self.open_cost.pop(mint, None)

    def on_buy_filled(self, mint: str, actual_cost_sol: float) -> None:
        self.open_cost[mint] = actual_cost_sol

    def on_partial_sell(self, mint: str, cost_sol: float, proceeds_so_far: float) -> None:
        # Can go negative once a take-profit has returned more than the cost: that cash is free again.
        self.open_cost[mint] = cost_sol - proceeds_so_far

    def on_position_closed(self, mint: str, pnl_sol: float, now: float) -> None:
        self.open_cost.pop(mint, None)
        if pnl_sol < 0:
            self.loss_streak += 1
            if self.loss_streak >= self.b["loss_streak_cooldown"]:
                self.cooldown_until = now + self.b["cooldown_min"] * 60
                self.loss_streak = 0
        else:
            self.loss_streak = 0
