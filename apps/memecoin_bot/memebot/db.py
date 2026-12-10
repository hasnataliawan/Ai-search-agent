"""SQLite storage. Every number the dashboard or learner shows comes from here."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    mint TEXT PRIMARY KEY, created_at REAL, name TEXT, symbol TEXT, creator TEXT, uri TEXT,
    dev_buy_pct REAL, initial_mcap_sol REAL, twitter_handle TEXT,
    metadata_json TEXT, onchain_json TEXT, creator_json TEXT, social_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_tokens_creator ON tokens(creator, created_at);
CREATE INDEX IF NOT EXISTS idx_tokens_symbol ON tokens(symbol, created_at);
CREATE INDEX IF NOT EXISTS idx_tokens_handle ON tokens(twitter_handle);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, mint TEXT, at REAL, age_s REAL, mode TEXT,
    features_json TEXT, components_json TEXT, prescore REAL, score REAL,
    hard_fail TEXT, decision TEXT, reason TEXT, mcap_sol REAL, weights_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_eval_mint ON evaluations(mint);
CREATE TABLE IF NOT EXISTS outcomes (
    eval_id INTEGER PRIMARY KEY, mint TEXT, ref_mcap_sol REAL, ref_at REAL,
    max_mult REAL, min_mult REAL, final_mult REAL, hit_tp_first INTEGER,
    seconds_to_tp REAL, resolved_at REAL, sim_net_mult REAL
);
CREATE TABLE IF NOT EXISTS positions (
    mint TEXT, symbol TEXT, mode TEXT, opened_at REAL, closed_at REAL,
    cost_sol REAL, tokens REAL, entry_price REAL, proceeds_sol REAL, pnl_sol REAL, pnl_usd REAL,
    exit_reason TEXT, status TEXT, score REAL, peak_mult REAL,
    PRIMARY KEY (mint, mode)
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, mint TEXT, symbol TEXT, side TEXT, at REAL, mode TEXT,
    sol REAL, tokens REAL, price REAL, fees_sol REAL, tx TEXT, status TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, level TEXT, msg TEXT
);
CREATE TABLE IF NOT EXISTS learner_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, report_json TEXT, applied INTEGER
);
"""


_NUM = re.compile(r"\d[\d,]*(\.\d+)?")


def reason_key(reason: str) -> str:
    """'dev bought 12.3% > 8%' -> 'dev bought #% > #%': groups reasons that differ only in numbers."""
    return _NUM.sub("#", reason).strip() or "unknown"


def _j(obj) -> str | None:
    return None if obj is None else json.dumps(obj, separators=(",", ":"), default=str)


class DB:
    def __init__(self, path: str | Path):
        path = str(path)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---- tokens -------------------------------------------------------
    def add_token(self, st) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO tokens(mint, created_at, name, symbol, creator, uri, dev_buy_pct, initial_mcap_sol)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (st.mint, st.created_at, st.name, st.symbol, st.creator, st.uri, st.dev_tokens / 1e7, st.initial_mcap_sol),
        )
        self.conn.commit()

    def update_token(self, mint: str, **fields) -> None:
        cols = {
            "metadata": "metadata_json", "onchain": "onchain_json", "creator_info": "creator_json",
            "social": "social_json", "twitter_handle": "twitter_handle",
        }
        sets, vals = [], []
        for key, val in fields.items():
            col = cols[key]
            sets.append(f"{col}=?")
            vals.append(val if col == "twitter_handle" else _j(val))
        if sets:
            self.conn.execute(f"UPDATE tokens SET {', '.join(sets)} WHERE mint=?", (*vals, mint))
            self.conn.commit()

    def creator_launches(self, creator: str, since: float, exclude_mint: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM tokens WHERE creator=? AND created_at>=? AND mint<>?", (creator, since, exclude_mint)
        ).fetchone()
        return int(row[0])

    def symbol_count(self, symbol: str, since: float, exclude_mint: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM tokens WHERE symbol=? COLLATE NOCASE AND created_at>=? AND mint<>?",
            (symbol, since, exclude_mint),
        ).fetchone()
        return int(row[0])

    def handle_count(self, handle: str, exclude_mint: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM tokens WHERE twitter_handle=? COLLATE NOCASE AND mint<>?", (handle, exclude_mint)
        ).fetchone()
        return int(row[0])

    # ---- evaluations / outcomes ------------------------------------------
    def add_evaluation(self, mint, at, age_s, mode, features, components, prescore, score, hard_fail, decision,
                       reason, mcap_sol, weights) -> int:
        cur = self.conn.execute(
            "INSERT INTO evaluations(mint, at, age_s, mode, features_json, components_json, prescore, score, hard_fail,"
            " decision, reason, mcap_sol, weights_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mint, at, age_s, mode, _j(features), _j(components), prescore, score, _j(hard_fail), decision, reason,
             mcap_sol, _j(weights)),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def add_outcome(self, eval_id, mint, ref_mcap, ref_at, max_mult, min_mult, final_mult, hit_tp_first,
                    seconds_to_tp, resolved_at, sim_net_mult) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO outcomes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (eval_id, mint, ref_mcap, ref_at, max_mult, min_mult, final_mult, int(hit_tp_first), seconds_to_tp,
             resolved_at, sim_net_mult),
        )
        self.conn.commit()

    def labeled_evaluations(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT e.id, e.mint, e.at, e.components_json, e.prescore, e.score, e.hard_fail, e.decision,"
            " o.max_mult, o.min_mult, o.final_mult, o.hit_tp_first, o.sim_net_mult"
            " FROM evaluations e JOIN outcomes o ON o.eval_id=e.id ORDER BY e.at"
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["components"] = json.loads(d.pop("components_json") or "{}")
            d["hard_fail"] = json.loads(d["hard_fail"] or "[]")
            out.append(d)
        return out

    # ---- positions / trades ----------------------------------------------
    def open_position(self, mint, symbol, mode, opened_at, cost_sol, tokens, entry_price, score) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO positions(mint, symbol, mode, opened_at, cost_sol, tokens, entry_price, status, score,"
            " peak_mult) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (mint, symbol, mode, opened_at, cost_sol, tokens, entry_price, "open", score, 1.0),
        )
        self.conn.commit()

    def update_position(self, mint, mode, **fields) -> None:
        sets = ", ".join(f"{k}=?" for k in fields)
        self.conn.execute(f"UPDATE positions SET {sets} WHERE mint=? AND mode=?", (*fields.values(), mint, mode))
        self.conn.commit()

    def add_trade(self, mint, symbol, side, at, mode, sol, tokens, price, fees_sol, tx, status, note="") -> None:
        self.conn.execute(
            "INSERT INTO trades(mint, symbol, side, at, mode, sol, tokens, price, fees_sol, tx, status, note)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (mint, symbol, side, at, mode, sol, tokens, price, fees_sol, tx, status, note),
        )
        self.conn.commit()

    def closed_positions(self, mode: str | None = None, since: float = 0.0) -> list[dict]:
        q = "SELECT * FROM positions WHERE status='closed' AND closed_at>=?"
        args: list = [since]
        if mode:
            q += " AND mode=?"
            args.append(mode)
        return [dict(r) for r in self.conn.execute(q + " ORDER BY closed_at DESC", args).fetchall()]

    def count_closed(self, mode: str) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM positions WHERE status='closed' AND mode=?", (mode,)).fetchone()[0])

    def open_positions(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM positions WHERE status IN ('open','closing')").fetchall()]

    # ---- events / learner -----------------------------------------------
    def log_event(self, level: str, msg: str, at: float | None = None) -> None:
        self.conn.execute("INSERT INTO events(at, level, msg) VALUES (?,?,?)", (at or time.time(), level, msg))
        self.conn.commit()

    def recent(self, table: str, limit: int = 50, order: str = "id DESC") -> list[dict]:
        allowed = {"events", "trades", "evaluations", "learner_runs"}
        if table not in allowed:
            raise ValueError(table)
        return [dict(r) for r in self.conn.execute(f"SELECT * FROM {table} ORDER BY {order} LIMIT ?", (limit,)).fetchall()]

    def add_learner_run(self, at: float, report: dict, applied: bool) -> None:
        self.conn.execute("INSERT INTO learner_runs(at, report_json, applied) VALUES (?,?,?)", (at, _j(report), int(applied)))
        self.conn.commit()

    def gate_stats(self, since: float) -> list[tuple[str, int]]:
        rows = self.conn.execute(
            "SELECT reason FROM evaluations WHERE at>=? AND decision='reject'", (since,)
        ).fetchall()
        counts: dict[str, int] = {}
        for (reason,) in rows:
            key = reason_key(reason or "")
            counts[key] = counts.get(key, 0) + 1
        return sorted(counts.items(), key=lambda kv: -kv[1])[:12]

    def decision_counts(self, since: float) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT decision, COUNT(*) FROM evaluations WHERE at>=? GROUP BY decision", (since,)
        ).fetchall()
        return {r[0]: int(r[1]) for r in rows}
