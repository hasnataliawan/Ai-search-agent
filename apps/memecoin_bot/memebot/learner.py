"""Self-improvement with guard rails.

Every scored token is tracked after the decision, bought or not, so the bot learns from the
coins it skipped as well as the ones it bought. The learner:
  1. fits a logistic regression: score parts -> "would a 2x have hit before the stop?"
  2. turns the coefficients into new part weights
  3. picks the buy threshold with the best simulated PnL on the most RECENT 30% of data
     (data the fit never saw), and only proposes the change if it beats the current settings there
  4. auto-applies in paper mode; in live mode it only proposes unless you allow it in config

It cannot create an edge that isn't in the data. Small samples and changing market moods
can still fool it, which is why it waits for min_samples and validates out-of-sample.
"""

from __future__ import annotations

import json
import time

import numpy as np

from .config import resolve
from .db import reason_key
from .scoring import COMPONENTS


def fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 0.5, iters: int = 3000, lr: float = 0.5):
    n, d = X.shape
    w = np.zeros(d)
    b = 0.0
    for _ in range(iters):
        z = X @ w + b
        p = 1 / (1 + np.exp(-np.clip(z, -30, 30)))
        g = p - y
        w -= lr * (X.T @ g / n + l2 * w / n)
        b -= lr * g.mean()
    return w, b


def score_row(components: dict, weights: dict) -> float | None:
    tw = acc = 0.0
    for name in COMPONENTS:
        comp = components.get(name)
        w = float(weights.get(name, 0))
        if comp is None or w <= 0:
            continue
        tw += w
        acc += w * comp["value"]
    return acc / tw * 100 if tw else None


def simulate(rows: list[dict], weights: dict, threshold: float) -> tuple[int, float, float]:
    """(trades, total net PnL in units of stake, win rate) if we had bought every row scoring >= threshold."""
    picked = [r for r in rows if (score_row(r["components"], weights) or 0) >= threshold]
    if not picked:
        return 0, 0.0, 0.0
    pnl = sum((r["sim_net_mult"] or 0) - 1 for r in picked)
    wins = sum(1 for r in picked if r["hit_tp_first"])
    return len(picked), pnl, wins / len(picked)


def run(cfg: dict, db, now: float | None = None) -> dict:
    now = now or time.time()
    L = cfg["learning"]
    rows = db.labeled_evaluations()
    report: dict = {"at": now, "samples": len(rows), "accepted": False}
    if not rows:
        report["reason"] = "no labeled data yet"
        return report
    hits_all = sum(r["hit_tp_first"] for r in rows)
    report["base_rate"] = round(hits_all / len(rows), 4)

    # Gate report: which rejection reasons threw away winners?
    passed = [r for r in rows if not r["hard_fail"]]
    passed_rate = (sum(r["hit_tp_first"] for r in passed) / len(passed)) if passed else 0.0
    gates: dict[str, list[int]] = {}
    for r in rows:
        if r["hard_fail"]:
            key = reason_key(r["hard_fail"][0])
            gates.setdefault(key, []).append(r["hit_tp_first"])
    report["gate_report"] = sorted(
        ({"gate": k, "rejected": len(v), "would_have_hit_2x": sum(v), "hit_rate": round(sum(v) / len(v), 3)}
         for k, v in gates.items()), key=lambda g: -g["rejected"])[:15]
    report["passed_gates"] = len(passed)
    report["passed_hit_rate"] = round(passed_rate, 4)

    positives = sum(r["hit_tp_first"] for r in passed)
    report["positives"] = positives
    if len(passed) < L["min_samples"] or positives < L["min_positives"]:
        report["reason"] = (f"waiting for data: {len(passed)}/{L['min_samples']} gate-passing samples, "
                            f"{positives}/{L['min_positives']} 2x hits")
        return report

    # Use parts present in at least 80% of rows; the rest keep their current weight.
    present = [c for c in COMPONENTS if sum(1 for r in passed if c in r["components"]) >= 0.8 * len(passed)]
    split = int(len(passed) * 0.7)
    train, val = passed[:split], passed[split:]
    X = np.array([[r["components"].get(c, {"value": 0.5})["value"] for c in present] for r in train])
    y = np.array([r["hit_tp_first"] for r in train], dtype=float)
    w, _ = fit_logistic(X, y)
    report["coefficients"] = {c: round(float(v), 4) for c, v in zip(present, w)}

    current_w = dict(cfg["weights"])
    budget = sum(current_w[c] for c in present)
    floor = 0.05 * max(max(w), 1e-9)
    raw = {c: max(float(v), floor) for c, v in zip(present, w)}
    scale = budget / sum(raw.values())
    proposed_w = {**current_w, **{c: round(v * scale, 2) for c, v in raw.items()}}

    min_trades = max(10, int(0.05 * len(val)))
    cur_n, cur_pnl, cur_wr = simulate(val, current_w, cfg["buy_threshold"])
    best = None
    for thr in range(40, 91):
        n, pnl, wr = simulate(val, proposed_w, thr)
        if n >= min_trades and (best is None or pnl > best[1] or (pnl == best[1] and thr > best[3])):
            best = (n, pnl, wr, thr)
    report["current"] = {"weights": current_w, "threshold": cfg["buy_threshold"], "val_trades": cur_n,
                         "val_pnl_units": round(cur_pnl, 3), "val_win_rate": round(cur_wr, 3)}
    if best is None:
        report["reason"] = "no threshold produced enough validation trades"
        return report
    n, pnl, wr, thr = best
    report["proposed"] = {"weights": proposed_w, "threshold": float(thr), "val_trades": n,
                          "val_pnl_units": round(pnl, 3), "val_win_rate": round(wr, 3)}
    if pnl - cur_pnl <= L["min_improvement_units"] or pnl <= 0:
        report["reason"] = (f"proposal not better out-of-sample (proposed {pnl:+.2f} vs current {cur_pnl:+.2f} "
                            "units); keeping current settings")
        return report
    report["accepted"] = True
    report["reason"] = f"better out-of-sample: {pnl:+.2f} vs {cur_pnl:+.2f} units over {n} simulated trades"
    return report


def apply_if_allowed(cfg: dict, db, report: dict) -> bool:
    L = cfg["learning"]
    allowed = L["auto_apply_in_live"] if cfg["mode"] == "live" else L["auto_apply_in_paper"]
    applied = bool(report.get("accepted") and allowed)
    if applied:
        prop = report["proposed"]
        cfg["weights"].update(prop["weights"])
        cfg["buy_threshold"] = prop["threshold"]
        path = resolve(cfg, L["learned_path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"weights": prop["weights"], "buy_threshold": prop["threshold"],
                                    "at": report["at"], "validation": prop}, indent=2))
    report["applied"] = applied
    db.add_learner_run(report["at"], report, applied)
    return applied
