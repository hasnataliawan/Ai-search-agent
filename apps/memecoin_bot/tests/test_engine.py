import pytest

from memebot import curve
from memebot.db import DB
from memebot.engine import Engine

from .helpers import GOOD_CREATOR, CurveSim, good_enrichment, make_cfg, run_timeline


def make_engine(tmp_path, **overrides):
    cfg = make_cfg(tmp_path, **overrides)
    return Engine(cfg, DB(":memory:"))


def strong_launch(sim: CurveSim, n_buyers: int = 30, start: float = 3.0) -> list:
    events = [(0.0, "feed", sim.create(dev_sol=0.5))] + good_enrichment(sim.mint)
    for i in range(n_buyers):
        events.append((start + i * 0.2, "feed", sim.buy(f"buyer{i}", 0.3)))
    return events


def test_curve_math_matches_pump_numbers():
    assert curve.mcap_sol(30, 1_073_000_000) == pytest.approx(27.96, abs=0.01)
    k = 30 * 1_073_000_000
    assert curve.mcap_sol(115, k / 115) == pytest.approx(410.8, abs=0.2)  # graduation
    assert curve.tokens_out(30, 1_073_000_000, 1.0) == pytest.approx(34.61e6, rel=1e-3)
    # selling back what you bought returns what you paid (no fees)
    toks = curve.tokens_out(30, 1_073_000_000, 2.0)
    assert curve.sol_out(32, k / 32, toks) == pytest.approx(2.0, rel=1e-9)


def test_strong_launch_buys_then_takes_profit(tmp_path):
    eng = make_engine(tmp_path)
    sim = CurveSim()
    events = strong_launch(sim)
    # second wave pushes market cap far past 2x the entry
    for i in range(70):
        events.append((14.0 + i * 0.2, "feed", sim.buy(f"wave{i}", 0.4)))
    run_timeline(eng, events, until=40)
    decisions = [d["decision"] for d in eng.decisions]
    assert decisions == ["buy"], eng.decisions[0]["reason"] if eng.decisions else "no decision"
    closed = eng.db.closed_positions("paper")
    assert len(closed) == 1
    assert closed[0]["exit_reason"].startswith("take profit")
    assert closed[0]["pnl_sol"] > 0
    # the profit is real net of fees: proceeds at least ~2x cost
    assert closed[0]["proceeds_sol"] >= 1.9 * closed[0]["cost_sol"]


def test_stop_loss_on_dump(tmp_path):
    eng = make_engine(tmp_path)
    sim = CurveSim()
    events = strong_launch(sim)
    # every early buyer (each holds ~9M tokens) dumps 8M after the bot buys
    t = 14.0
    for i in range(30):
        events.append((t, "feed", sim.sell(f"buyer{i}", 8_000_000)))
        t += 0.2
    run_timeline(eng, events, until=30)
    closed = eng.db.closed_positions("paper")
    assert len(closed) == 1
    assert closed[0]["exit_reason"].startswith("stop loss")
    assert closed[0]["pnl_sol"] < 0


def test_dev_sell_rejects_before_buy(tmp_path):
    eng = make_engine(tmp_path)
    sim = CurveSim()
    events = [(0.0, "feed", sim.create(dev_sol=0.5))] + good_enrichment(sim.mint)
    events += [(2.0 + i * 0.2, "feed", sim.buy(f"b{i}", 0.3)) for i in range(20)]
    events.append((8.0, "feed", sim.sell("DEV", 1_000_000)))
    run_timeline(eng, events, until=15)
    assert eng.decisions[0]["decision"] == "reject"
    assert eng.decisions[0]["reason"] == "dev sold"


def test_bundle_and_big_dev_buy_rejected(tmp_path):
    eng = make_engine(tmp_path)
    sim = CurveSim()
    events = [(0.0, "feed", sim.create(dev_sol=0.5))] + good_enrichment(sim.mint)
    events += [(0.3 + i * 0.1, "feed", sim.buy(f"bundle{i}", 1.0)) for i in range(8)]  # same-block style buys
    run_timeline(eng, events, until=12)
    assert eng.decisions[0]["decision"] == "reject"
    assert eng.decisions[0]["reason"].startswith("bundle")

    eng2 = make_engine(tmp_path)
    sim2 = CurveSim(mint="M2pump", creator="DEV2")
    events2 = [(0.0, "feed", sim2.create(dev_sol=5.0))] + good_enrichment(sim2.mint)
    run_timeline(eng2, events2, until=12)
    assert eng2.decisions[0]["reason"].startswith("dev bought")


def test_serial_launcher_and_onchain_gates(tmp_path):
    eng = make_engine(tmp_path)
    a, b, c = CurveSim("A1pump", "SERIAL", "AAA"), CurveSim("B1pump", "SERIAL", "BBB"), CurveSim("C1pump", "SERIAL", "CCC")
    events = [(0.0, "feed", a.create()), (1.0, "feed", b.create()), (2.0, "feed", c.create())]
    events += good_enrichment(a.mint) + good_enrichment(b.mint) + good_enrichment(c.mint)
    run_timeline(eng, events, until=15)
    reasons = {d["mint"]: d["reason"] for d in eng.decisions}
    assert reasons["A1pump"].startswith("serial launcher")

    eng2 = make_engine(tmp_path)
    sim = CurveSim("F1pump", "D")
    bad = {"program": "spl-token", "mint_authority": None, "freeze_authority": "SOMEONE", "extensions": []}
    events2 = [(0.0, "feed", sim.create()), (0.5, "enrich", (sim.mint, "onchain", bad)),
               (0.5, "enrich", (sim.mint, "metadata", good_enrichment(sim.mint)[1][2][2])),
               (0.5, "enrich", (sim.mint, "creator", GOOD_CREATOR))]
    run_timeline(eng2, events2, until=12)
    assert eng2.decisions[0]["reason"] == "freeze authority active"


def test_waits_for_onchain_check_then_rejects_if_never_arrives(tmp_path):
    eng = make_engine(tmp_path)
    sim = CurveSim()
    events = [(0.0, "feed", sim.create())]
    events += [(2.0 + i * 0.2, "feed", sim.buy(f"b{i}", 0.3)) for i in range(30)]
    run_timeline(eng, events, until=65)
    assert eng.decisions[0]["decision"] == "reject"
    assert eng.decisions[0]["reason"].startswith("not ready")


def test_outcome_recorded_for_learning(tmp_path):
    eng = make_engine(tmp_path, evaluation__outcome_window_s=30, exits__max_hold_s=30)
    sim = CurveSim()
    events = [(0.0, "feed", sim.create(dev_sol=5.0))] + good_enrichment(sim.mint)  # rejected: dev bought too much
    events += [(12.0 + i * 0.2, "feed", sim.buy(f"w{i}", 1.0)) for i in range(60)]  # but it pumps anyway
    run_timeline(eng, events, until=50)
    rows = eng.db.labeled_evaluations()
    assert len(rows) == 1
    assert rows[0]["decision"] == "reject"
    assert rows[0]["hit_tp_first"] == 1  # a missed winner: the learner can see it
    assert sim.mint not in eng.tokens  # dropped from memory after resolution


def test_risk_limits_block_second_buy(tmp_path):
    eng = make_engine(tmp_path, budget__max_open=1)
    s1, s2 = CurveSim("X1pump", "D1", "XXA"), CurveSim("X2pump", "D2", "XXB")
    events = strong_launch(s1) + strong_launch(s2, start=3.1)
    run_timeline(eng, events, until=12)
    decisions = sorted(d["decision"] for d in eng.decisions)
    assert decisions == ["buy", "skip"]
    skip = next(d for d in eng.decisions if d["decision"] == "skip")
    assert "max open positions" in skip["reason"]


def test_kill_switch_closes_positions(tmp_path):
    eng = make_engine(tmp_path)
    sim = CurveSim()
    run_timeline(eng, strong_launch(sim), until=12)
    assert len(eng.positions) == 1
    eng.kill(12.5)
    for t in (13.0, 13.5, 14.0, 14.5):
        eng.tick(t)
    assert not eng.positions
    assert eng.db.closed_positions("paper")[0]["exit_reason"] == "kill switch"
