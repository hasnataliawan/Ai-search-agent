"""Record the live feed to JSONL and replay it later through the same engine (backtesting)."""

from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .db import DB
from .engine import Engine


class Recorder:
    def __init__(self, directory: Path):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self._day = ""
        self._fh = None

    def write(self, t: float, kind: str, data) -> None:
        day = datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d")
        if day != self._day:
            if self._fh:
                self._fh.close()
            self._fh = open(self.dir / f"feed-{day}.jsonl", "a", encoding="utf-8")
            self._day = day
        self._fh.write(json.dumps({"t": round(t, 3), "kind": kind, "data": data}, separators=(",", ":")) + "\n")
        self._fh.flush()

    def close(self) -> None:
        if self._fh:
            self._fh.close()


def replay(cfg: dict, path: str | Path, db_path: str | Path) -> dict:
    cfg = copy.deepcopy(cfg)
    cfg["mode"] = "paper"
    db_path = Path(db_path)
    if db_path.exists():
        db_path.unlink()
    for suffix in ("-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    db = DB(db_path)
    price = {"v": float(cfg["sol_price"]["fallback_usd"])}
    engine = Engine(cfg, db, sol_usd=lambda: price["v"])
    engine.risk.bankroll_file = None
    engine.risk.start_sol = None
    started = time.time()
    last_t = None
    lines = 0
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            t = float(rec["t"])
            if last_t is not None and 0 < t - last_t <= 30:
                step = last_t + 0.5
                while step < t:
                    engine.tick(step)
                    step += 0.5
            engine.tick(t)
            kind, data = rec.get("kind"), rec.get("data")
            if kind == "feed":
                engine.on_feed_message(data, t)
            elif kind == "enrich":
                engine.on_enrichment(data["mint"], data["kind"], data["data"], t)
            elif kind == "sol_usd":
                price["v"] = float(data)
            last_t = t
            lines += 1
    if last_t is not None:
        end = last_t + max(cfg["evaluation"]["outcome_window_s"], cfg["exits"]["max_hold_s"]) + 5
        t = last_t
        while t <= end:
            t += 1.0
            engine.tick(t)
    closed = db.closed_positions("paper")
    pnl_sol = sum(p["pnl_sol"] or 0 for p in closed)
    wins = sum(1 for p in closed if (p["pnl_sol"] or 0) > 0)
    return {
        "lines": lines,
        "seconds": round(time.time() - started, 1),
        "tokens_seen": engine.stats["seen"],
        "decisions": dict((k, engine.stats[k]) for k in ("buy", "skip", "reject")),
        "trades": len(closed),
        "wins": wins,
        "win_rate": round(wins / len(closed) * 100, 1) if closed else None,
        "pnl_sol": round(pnl_sol, 5),
        "pnl_usd": round(pnl_sol * price["v"], 2),
        "outcomes_labeled": engine.stats["outcomes"],
        "db": str(db_path),
    }
