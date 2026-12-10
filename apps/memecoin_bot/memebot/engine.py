"""The decision core. Deterministic and clock-free: every method takes `now`.

Live mode and replay mode drive the same Engine; only the adapters differ:
  feed messages -> on_feed_message(raw, now)
  enrichment    -> on_enrichment(mint, kind, data, now)   (or drained from the enricher in tick)
  timers/fills  -> tick(now)
"""

from __future__ import annotations

import logging
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import scoring
from .config import resolve
from .db import DB
from .execution import Fill, Order, PaperExecutor, estimate_sell
from .feed import Migration, NewToken, Trade, parse_message
from .risk import Risk
from .state import TokenState

log = logging.getLogger("memebot.engine")


class NullFeedCtl:
    def subscribe_tokens(self, mints): ...
    def unsubscribe_tokens(self, mints): ...
    def subscribe_accounts(self, accounts): ...
    def unsubscribe_accounts(self, accounts): ...


class NullEnricher:
    def request_basic(self, st): ...
    def request_social(self, st): ...
    def drain(self):
        return []


@dataclass
class Position:
    mint: str
    symbol: str
    opened_at: float
    cost_sol: float
    tokens: float
    entry_price: float
    score: float
    proceeds_sol: float = 0.0
    tp_done: bool = False
    closing: bool = False
    closing_reason: str = ""
    closing_fraction: float = 1.0
    peak_mult: float = 0.0
    last_mult: float = 0.0
    sell_failures: int = 0
    next_retry_at: float = 0.0


class Engine:
    def __init__(self, cfg: dict, db: DB, executor=None, feed_ctl=None, enricher=None, recorder=None,
                 sol_usd: Callable[[], float] | None = None, wallet_sol: Callable[[], float | None] | None = None):
        self.cfg = cfg
        self.db = db
        self.mode = cfg["mode"]
        self.tokens: dict[str, TokenState] = {}
        self.positions: dict[str, Position] = {}
        self.pending_buys: dict[int, tuple[str, float]] = {}
        self.executor = executor or PaperExecutor(cfg["costs"], self.tokens.get)
        self.feed_ctl = feed_ctl or NullFeedCtl()
        self.enricher = enricher or NullEnricher()
        self.recorder = recorder
        self._sol_usd = sol_usd or (lambda: float(cfg["sol_price"]["fallback_usd"]))
        self._wallet_sol = wallet_sol
        bankroll_file = None
        if cfg.get("_base_dir") and cfg.get("db_path", ":memory:") != ":memory:":
            db_file = Path(resolve(cfg, cfg["db_path"]))
            bankroll_file = db_file.with_name(f"{db_file.stem}_bankroll_{self.mode}.json")  # one per database
        self.risk = Risk(cfg, db, self.mode, bankroll_file)
        self.stats: Counter = Counter()
        self.decisions: deque[dict] = deque(maxlen=300)
        self.social_calls: deque[float] = deque()
        self.started_at: float | None = None
        self.feed_status: Callable[[], dict] = lambda: {}

    # ------------------------------------------------------------------ helpers
    def sol_usd(self) -> float:
        try:
            return float(self._sol_usd())
        except Exception:
            return float(self.cfg["sol_price"]["fallback_usd"])

    def _event(self, level: str, msg: str, now: float) -> None:
        getattr(log, "warning" if level == "warn" else level, log.info)(msg)
        self.db.log_event(level, msg, now)

    def _cost_factor(self) -> float:
        c = self.cfg["costs"]
        return 1 + 2 * (c["platform_fee_pct"] + c["api_fee_pct"] + c["paper_extra_slippage_pct"]) / 100

    # ------------------------------------------------------------------ inputs
    def on_feed_message(self, raw: dict, now: float) -> None:
        if self.started_at is None:
            self.started_at = now
        if self.recorder:
            self.recorder.write(now, "feed", raw)
        ev = parse_message(raw)
        if isinstance(ev, NewToken):
            self._on_new_token(ev, now)
        elif isinstance(ev, Trade):
            self._on_trade(ev, now)
        elif isinstance(ev, Migration):
            st = self.tokens.get(ev.mint)
            if st:
                st.migrated = True
                self.stats["migrated"] += 1

    def on_enrichment(self, mint: str, kind: str, data: dict, now: float) -> None:
        if self.recorder:
            self.recorder.write(now, "enrich", {"mint": mint, "kind": kind, "data": data})
        st = self.tokens.get(mint)
        if st is None:
            return
        if kind == "metadata":
            st.metadata = data
            handle = data.get("twitter_handle")
            self.db.update_token(mint, metadata=data, twitter_handle=handle)
        elif kind == "onchain":
            st.onchain = data
            self.db.update_token(mint, onchain=data)
        elif kind == "creator":
            st.creator_info = data
            self.db.update_token(mint, creator_info=data)
        elif kind == "social":
            handle = (st.metadata or {}).get("twitter_handle")
            if handle and not data.get("error"):
                data = {**data, "handle_reused": self.db.handle_count(handle, mint) > 0}
            st.social = data
            self.db.update_token(mint, social=data)
            if st.status == "awaiting_social":
                st.status = "new"
                self._evaluate(st, now)

    def tick(self, now: float) -> None:
        if self.started_at is None:
            self.started_at = now
        self.risk.ensure_start(self.sol_usd())
        for mint, kind, data, at in self.enricher.drain():
            self.on_enrichment(mint, kind, data, at)
        for fill in self.executor.tick(now):
            self.on_fill(fill, now)
        cps = self.cfg["evaluation"]["checkpoints_s"]
        window = max(self.cfg["evaluation"]["outcome_window_s"], self.cfg["exits"]["max_hold_s"])
        for st in list(self.tokens.values()):
            if st.status in ("new", "watching") and st.next_checkpoint < len(cps) \
                    and now - st.created_at >= cps[st.next_checkpoint]:
                self._evaluate(st, now)
            elif st.status == "awaiting_social" and now >= st.social_deadline:
                st.social = {"error": "timeout"}
                st.status = "new"
                self._evaluate(st, now)
            if st.outcome_ref_at is not None and now - st.outcome_ref_at >= window:
                self._resolve_outcome(st, now)
        for pos in list(self.positions.values()):
            st = self.tokens.get(pos.mint)
            if st:
                self._check_exit(pos, st, now)

    # ------------------------------------------------------------------ feed events
    def _on_new_token(self, ev: NewToken, now: float) -> None:
        if ev.mint in self.tokens:
            return
        self.stats["seen"] += 1
        if len(self.tokens) >= self.cfg["feed"]["max_tracked_tokens"] and not self._make_room():
            self.stats["capacity_skips"] += 1
            return
        st = TokenState.from_event(ev, now)
        self.tokens[ev.mint] = st
        self.db.add_token(st)
        self.feed_ctl.subscribe_tokens([ev.mint])
        if ev.creator:
            self.feed_ctl.subscribe_accounts([ev.creator])
        self.enricher.request_basic(st)

    def _make_room(self) -> bool:
        decided = [s for s in self.tokens.values()
                   if s.outcome_ref_at is not None and s.mint not in self.positions
                   and s.mint not in {m for m, _ in self.pending_buys.values()}]
        if not decided:
            return False
        victim = min(decided, key=lambda s: s.outcome_ref_at)
        self.stats["dropped_early"] += 1
        self._drop(victim)
        return True

    def _on_trade(self, tr: Trade, now: float) -> None:
        st = self.tokens.get(tr.mint)
        if st is None:
            return
        if tr.signature:
            if tr.signature in st.seen_sigs:
                return
            if len(st.seen_sigs) > 2000:
                st.seen_sigs.clear()
            st.seen_sigs.add(tr.signature)
        st.apply_trade(tr, now, self.cfg["filters"]["bundle_window_s"])
        self._track_outcome(st, now)
        pos = self.positions.get(tr.mint)
        if pos:
            self._check_exit(pos, st, now)

    # ------------------------------------------------------------------ decisions
    def _ctx(self, st: TokenState, now: float) -> dict:
        return {
            "onchain": st.onchain,
            "metadata": st.metadata,
            "creator_info": st.creator_info,
            "social": st.social,
            "creator_launches_24h": self.db.creator_launches(st.creator, now - 86400, st.mint) if st.creator else 0,
            "copycats_6h": self.db.symbol_count(st.symbol, now - 6 * 3600, st.mint) if st.symbol else 0,
        }

    def _social_budget_ok(self, now: float) -> bool:
        while self.social_calls and now - self.social_calls[0] > 3600:
            self.social_calls.popleft()
        return len(self.social_calls) < self.cfg["social"]["max_calls_per_hour"]

    def _evaluate(self, st: TokenState, now: float) -> None:
        cps = self.cfg["evaluation"]["checkpoints_s"]
        last = st.next_checkpoint >= len(cps) - 1
        feats = st.features(now, self.sol_usd())
        res = scoring.evaluate(feats, self._ctx(st, now), self.cfg)
        st.components = res.components
        st.score = res.score
        if res.hard_fail:
            self._decide(st, now, feats, res, "reject", res.hard_fail[0])
            return
        if res.wait:
            if last:
                self._decide(st, now, feats, res, "reject", "not ready: " + res.wait[0])
            else:
                st.status, st.reason = "watching", res.wait[0]
                st.next_checkpoint += 1
            return
        soc = self.cfg["social"]
        if (soc["provider"] != "none" and not st.social_requested and st.social is None
                and (res.prescore or 0) >= soc["min_prescore"]
                and (st.metadata or {}).get("twitter_kind") in ("profile", "community", "status")
                and self._social_budget_ok(now)):
            st.social_requested = True
            st.status, st.reason = "awaiting_social", "checking X"
            st.social_deadline = now + self.cfg["evaluation"]["social_timeout_s"]
            self.social_calls.append(now)
            self.enricher.request_social(st)
            return
        thr = float(self.cfg["buy_threshold"])
        score = res.score or 0.0
        if score >= thr:
            cost_sol = self.cfg["budget"]["trade_usd"] / self.sol_usd()
            wallet = self._wallet_sol() if self._wallet_sol else None
            ok, why = self.risk.can_buy(st.mint, cost_sol, now, wallet)
            if ok:
                self._decide(st, now, feats, res, "buy", f"score {score:.0f} >= {thr:.0f}")
                self._buy(st, cost_sol, score, now)
            else:
                self._decide(st, now, feats, res, "skip", f"score {score:.0f} but {why}")
            return
        if last:
            self._decide(st, now, feats, res, "reject", f"score {score:.0f} < {thr:.0f}")
        else:
            st.status, st.reason = "watching", f"score {score:.0f} < {thr:.0f}"
            st.next_checkpoint += 1

    def _decide(self, st: TokenState, now: float, feats: dict, res, decision: str, reason: str) -> None:
        st.status = {"reject": "rejected", "buy": "bought", "skip": "skipped"}[decision]
        st.reason = reason
        st.decision_eval_id = self.db.add_evaluation(
            st.mint, now, feats["age_s"], self.mode, feats, res.components, res.prescore, res.score, res.hard_fail,
            decision, reason, st.mcap_sol, self.cfg["weights"])
        st.outcome_ref_mcap = st.mcap_sol
        st.outcome_ref_at = now
        st.outcome_max = st.outcome_min = st.outcome_final = 1.0
        self.stats[decision] += 1
        self.decisions.appendleft({
            "at": now, "mint": st.mint, "symbol": st.symbol, "name": st.name, "decision": decision,
            "reason": reason, "score": res.score, "prescore": res.prescore, "age_s": feats["age_s"],
            "mcap_usd": feats["mcap_usd"],
            "components": {k: v["value"] for k, v in res.components.items()},
            "details": {k: v["detail"] for k, v in res.components.items()},
        })

    # ------------------------------------------------------------------ trading
    def _buy(self, st: TokenState, cost_sol: float, score: float, now: float) -> None:
        order = Order(st.mint, "buy", "entry", now, sol=cost_sol, first_buy=True)
        self.pending_buys[order.id] = (st.mint, score)
        self.risk.on_buy_submitted(st.mint, cost_sol, now)
        self._event("info", f"BUY {st.symbol} {cost_sol:.4f} SOL (score {score:.0f}) {st.mint}", now)
        self.executor.submit(order, now)

    def _sell(self, pos: Position, st: TokenState, fraction: float, reason: str, now: float) -> None:
        tokens = pos.tokens if fraction >= 0.999 else pos.tokens * fraction
        order = Order(pos.mint, "sell", reason, now, tokens=tokens, close_account=fraction >= 0.999,
                      attempt=pos.sell_failures)
        pos.closing, pos.closing_reason, pos.closing_fraction = True, reason, fraction
        self.executor.submit(order, now)

    def _check_exit(self, pos: Position, st: TokenState, now: float) -> None:
        if pos.closing or now < pos.next_retry_at:
            return
        ex = self.cfg["exits"]
        if st.price() is None:  # no price yet (e.g. restored after a restart): only time-based exits
            if self.risk.killed:
                self._sell(pos, st, 1.0, "kill switch", now)
            elif now - pos.opened_at >= ex["max_hold_s"]:
                self._sell(pos, st, 1.0, "time stop (no price)", now)
            return
        # Net multiple on what we paid: proceeds already banked + what selling the rest would bring now.
        net, _, _ = estimate_sell(st, pos.tokens, self.cfg["costs"], True)
        mult = (pos.proceeds_sol + net) / pos.cost_sol if pos.cost_sol else 0.0
        pos.last_mult = mult
        pos.peak_mult = max(pos.peak_mult, mult)
        if self.risk.killed:
            self._sell(pos, st, 1.0, "kill switch", now)
        elif st.dev_sold and ex["exit_on_dev_sell"]:
            self._sell(pos, st, 1.0, "dev sold", now)
        elif not pos.tp_done and mult >= ex["take_profit_x"]:
            self._sell(pos, st, ex["take_profit_sell_fraction"], f"take profit {mult:.2f}x", now)
        elif mult <= 1 + ex["stop_loss_pct"] / 100:
            self._sell(pos, st, 1.0, f"stop loss {mult:.2f}x", now)
        elif now - pos.opened_at >= ex["max_hold_s"]:
            self._sell(pos, st, 1.0, f"time stop {mult:.2f}x", now)
        elif now - st.last_trade_at >= ex["stale_no_trades_s"]:
            self._sell(pos, st, 1.0, f"stale {mult:.2f}x", now)

    def on_fill(self, fill: Fill, now: float) -> None:
        if fill.side == "buy":
            mint, score = self.pending_buys.pop(fill.order_id, (fill.mint, 0.0))
            st = self.tokens.get(mint)
            symbol = st.symbol if st else ""
            self.db.add_trade(mint, symbol, "buy", fill.at, self.mode, fill.sol, fill.tokens, fill.price, fill.fees_sol,
                              fill.tx, "filled" if fill.ok else "failed", fill.note)
            if not fill.ok or fill.tokens <= 0:
                self.risk.on_buy_failed(mint)
                self._event("warn", f"buy failed {symbol}: {fill.note}", now)
                return
            pos = Position(mint, symbol, fill.at, fill.sol, fill.tokens, fill.sol / fill.tokens, score)
            self.positions[mint] = pos
            self.risk.on_buy_filled(mint, fill.sol)
            self.db.open_position(mint, symbol, self.mode, fill.at, fill.sol, fill.tokens, pos.entry_price, score)
            return
        pos = self.positions.get(fill.mint)
        if pos is None:
            return
        self.db.add_trade(fill.mint, pos.symbol, "sell", fill.at, self.mode, fill.sol, fill.tokens, fill.price,
                          fill.fees_sol, fill.tx, "filled" if fill.ok else "failed",
                          pos.closing_reason + (f" | {fill.note}" if fill.note else ""))
        reason = pos.closing_reason
        pos.closing = False
        if not fill.ok:
            pos.sell_failures += 1
            pos.next_retry_at = now + min(5 * pos.sell_failures, 30)
            self._event("error", f"SELL FAILED {pos.symbol} ({reason}) try {pos.sell_failures}: {fill.note}", now)
            return
        pos.tokens = max(pos.tokens - fill.tokens, 0.0)
        pos.proceeds_sol += fill.sol
        if pos.tokens <= 1e-9 or pos.closing_fraction >= 0.999:
            pnl = pos.proceeds_sol - pos.cost_sol
            pnl_usd = pnl * self.sol_usd()
            self.db.update_position(pos.mint, self.mode, closed_at=fill.at, proceeds_sol=pos.proceeds_sol, pnl_sol=pnl,
                                    pnl_usd=pnl_usd, exit_reason=reason, status="closed", tokens=0.0,
                                    peak_mult=pos.peak_mult)
            self.risk.on_position_closed(pos.mint, pnl, now)
            del self.positions[pos.mint]
            st = self.tokens.get(pos.mint)
            if st is not None and st.outcome_ref_at is None:  # outcome already resolved (or restored token)
                self._drop(st)
            self.stats["closed"] += 1
            self.stats["wins" if pnl > 0 else "losses"] += 1
            self._event("info", f"SELL {pos.symbol} {reason}: pnl {pnl:+.4f} SOL (${pnl_usd:+.2f})", now)
        else:
            pos.tp_done = True
            self.risk.on_partial_sell(pos.mint, pos.cost_sol, pos.proceeds_sol)
            self.db.update_position(pos.mint, self.mode, tokens=pos.tokens, proceeds_sol=pos.proceeds_sol, peak_mult=pos.peak_mult)
            self._event("info", f"PARTIAL SELL {pos.symbol} {reason}: got {fill.sol:.4f} SOL", now)

    # ------------------------------------------------------------------ outcomes (for learning)
    def _track_outcome(self, st: TokenState, now: float) -> None:
        if st.outcome_ref_at is None or not st.outcome_ref_mcap or not st.mcap_sol:
            return
        mult = st.mcap_sol / st.outcome_ref_mcap
        st.outcome_max = max(st.outcome_max, mult)
        st.outcome_min = min(st.outcome_min, mult)
        ex = self.cfg["exits"]
        if now - st.outcome_ref_at <= ex["max_hold_s"]:
            st.outcome_final = mult
            if st.outcome_tp_at is None and st.outcome_sl_at is None:
                cf = self._cost_factor()
                if mult >= ex["take_profit_x"] * cf:
                    st.outcome_tp_at = now
                elif mult <= (1 + ex["stop_loss_pct"] / 100) * cf:
                    st.outcome_sl_at = now

    def _resolve_outcome(self, st: TokenState, now: float) -> None:
        if st.decision_eval_id is not None and st.outcome_ref_mcap:
            ex = self.cfg["exits"]
            if st.outcome_tp_at is not None:
                sim = ex["take_profit_x"]
            elif st.outcome_sl_at is not None:
                sim = 1 + ex["stop_loss_pct"] / 100
            else:
                sim = st.outcome_final / self._cost_factor()
            self.db.add_outcome(
                st.decision_eval_id, st.mint, st.outcome_ref_mcap, st.outcome_ref_at, st.outcome_max,
                st.outcome_min, st.outcome_final, st.outcome_tp_at is not None,
                (st.outcome_tp_at - st.outcome_ref_at) if st.outcome_tp_at else None, now, sim)
            self.stats["outcomes"] += 1
        st.outcome_ref_at = None
        if st.mint not in self.positions:
            self._drop(st)

    def _drop(self, st: TokenState) -> None:
        self.tokens.pop(st.mint, None)
        self.feed_ctl.unsubscribe_tokens([st.mint])
        if st.creator and not any(t.creator == st.creator for t in self.tokens.values()):
            self.feed_ctl.unsubscribe_accounts([st.creator])

    # ------------------------------------------------------------------ restart safety
    def restore_positions(self, now: float) -> int:
        """Re-adopt positions left open by a previous run so they keep being managed."""
        restored = 0
        for row in self.db.open_positions():
            if row["mode"] != self.mode or row["mint"] in self.positions:
                continue
            st = TokenState(mint=row["mint"], creator="", name=row["symbol"] or "", symbol=row["symbol"] or "",
                            uri="", created_at=row["opened_at"], dev_tokens=0.0, dev_sol=0.0, v_sol=None,
                            v_tokens=None, mcap_sol=None, initial_mcap_sol=None, last_trade_at=now,
                            status="bought", reason="restored after restart")
            self.tokens[st.mint] = st
            pos = Position(row["mint"], row["symbol"] or "", row["opened_at"], row["cost_sol"], row["tokens"],
                           row["entry_price"] or 0.0, row["score"] or 0.0, proceeds_sol=row["proceeds_sol"] or 0.0)
            self.positions[st.mint] = pos
            self.risk.on_buy_filled(st.mint, pos.cost_sol - pos.proceeds_sol)
            self.feed_ctl.subscribe_tokens([st.mint])
            restored += 1
        if restored:
            self._event("warn", f"restored {restored} open position(s) from the last run", now)
        return restored

    # ------------------------------------------------------------------ controls
    def pause(self, reason: str, now: float) -> None:
        self.risk.paused, self.risk.pause_reason = True, reason
        self._event("warn", f"paused: {reason}", now)

    def resume(self, now: float) -> None:
        self.risk.paused, self.risk.pause_reason = False, ""
        self._event("info", "resumed", now)

    def kill(self, now: float) -> None:
        self.risk.killed = True
        self._event("error", "KILL SWITCH: no new buys, closing every position", now)
        for pos in list(self.positions.values()):
            st = self.tokens.get(pos.mint)
            if st and not pos.closing:
                self._sell(pos, st, 1.0, "kill switch", now)

    # ------------------------------------------------------------------ dashboard
    def snapshot(self, now: float) -> dict:
        sol_usd = self.sol_usd()
        positions = []
        for pos in self.positions.values():
            st = self.tokens.get(pos.mint)
            positions.append({
                "mint": pos.mint, "symbol": pos.symbol, "age_s": round(now - pos.opened_at),
                "cost_sol": pos.cost_sol, "mult": round(pos.last_mult, 3), "peak_mult": round(pos.peak_mult, 3),
                "pnl_usd": round((pos.last_mult - 1) * pos.cost_sol * sol_usd, 2), "score": pos.score,
                "closing": pos.closing_reason if pos.closing else "", "tp_done": pos.tp_done,
                "mcap_usd": round((st.mcap_sol or 0) * sol_usd) if st else None,
            })
        closed = self.db.closed_positions(self.mode)[:25]
        realized = sum(p["pnl_usd"] or 0 for p in self.db.closed_positions(self.mode))
        wins = sum(1 for p in self.db.closed_positions(self.mode) if (p["pnl_sol"] or 0) > 0)
        n_closed = self.db.count_closed(self.mode)
        watching = sorted(
            ({"mint": s.mint, "symbol": s.symbol, "status": s.status, "reason": s.reason, "score": s.score,
              "age_s": round(now - s.created_at), "mcap_usd": round((s.mcap_sol or 0) * sol_usd),
              "buyers": len(s.buyers)}
             for s in self.tokens.values() if s.status in ("new", "watching", "awaiting_social")),
            key=lambda d: -(d["score"] or 0))[:30]
        learner = self.db.recent("learner_runs", 1)
        return {
            "mode": self.mode,
            "now": now,
            "uptime_s": round(now - self.started_at) if self.started_at else 0,
            "sol_usd": round(sol_usd, 2),
            "feed": self.feed_status(),
            "paused": self.risk.paused, "pause_reason": self.risk.pause_reason, "killed": self.risk.killed,
            "cooldown_s": max(0, round(self.risk.cooldown_until - now)),
            "start_usd": self.cfg["budget"]["start_usd"],
            "bankroll_usd": round(self.risk.bankroll_sol() * sol_usd, 2),
            "realized_pnl_usd": round(realized, 2),
            "daily_pnl_usd": round(self.risk.daily_pnl_usd(now), 2),
            "closed_trades": n_closed, "win_rate": round(wins / n_closed * 100, 1) if n_closed else None,
            "tracked": len(self.tokens),
            "counts": dict(self.stats),
            "positions": positions,
            "closed": closed,
            "watching": watching,
            "decisions": list(self.decisions)[:80],
            "gate_stats": self.db.gate_stats(now - 86400),
            "weights": self.cfg["weights"], "buy_threshold": self.cfg["buy_threshold"],
            "social_provider": self.cfg["social"]["provider"],
            "learner": learner[0] if learner else None,
            "events": self.db.recent("events", 25),
        }
