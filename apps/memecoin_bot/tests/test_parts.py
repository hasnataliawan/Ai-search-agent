import json
import os
import stat

import numpy as np
import pytest

from memebot import learner
from memebot.app import LiveNotAllowed, live_gate
from memebot.config import LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE, load_config
from memebot.db import DB, reason_key
from memebot.engine import Engine
from memebot.enrich import classify_twitter, metadata_urls, parse_metadata, parse_mint_account
from memebot.feed import NewToken, Trade, _coalesce, parse_message
from memebot.live import balance_deltas, create_wallet, load_wallet
from memebot.replay import Recorder, replay

from .helpers import CurveSim, good_enrichment, make_cfg, run_timeline


# ---------------------------------------------------------------- feed
def test_parse_messages():
    sim = CurveSim()
    ev = parse_message(sim.create(0.5))
    assert isinstance(ev, NewToken) and ev.creator == "DEV" and ev.dev_tokens > 0 and ev.mcap_sol > 27
    tr = parse_message(sim.buy("x", 1.0))
    assert isinstance(tr, Trade) and tr.side == "buy" and tr.tokens > 0
    assert parse_message({"message": "Successfully subscribed to keys."}) is None
    assert parse_message("garbage") is None
    assert parse_message({"txType": "create"}) is None  # no mint


def test_coalesce_subscriptions():
    out = _coalesce([{"method": "subscribeTokenTrade", "keys": ["a"]}, {"method": "subscribeAccountTrade", "keys": ["d"]},
                     {"method": "subscribeTokenTrade", "keys": ["b", "a"]}])
    assert out == [{"method": "subscribeTokenTrade", "keys": ["a", "b"]}, {"method": "subscribeAccountTrade", "keys": ["d"]}]


# ---------------------------------------------------------------- enrichment parsing
@pytest.mark.parametrize("url,expected", [
    ("https://x.com/coolcoin", ("profile", "coolcoin")),
    ("twitter.com/CoolCoin/", ("profile", "CoolCoin")),
    ("@cool_coin", ("profile", "cool_coin")),
    ("https://x.com/elonmusk/status/123456", ("status", "elonmusk")),
    ("https://x.com/i/communities/1890", ("community", None)),
    ("https://x.com/search?q=%24COOL", ("search", None)),
    ("https://x.com/home", ("other", None)),
    ("https://example.com/coolcoin", ("other", None)),
    ("", (None, None)),
])
def test_classify_twitter(url, expected):
    assert classify_twitter(url) == expected


def test_parse_metadata_rejects_fake_website():
    m = parse_metadata({"name": "Cool", "symbol": "COOL", "description": "d", "image": "https://i/x.png",
                        "twitter": "https://x.com/coolcoin", "website": "https://x.com/coolcoin", "telegram": "https://t.me/c"})
    assert m["twitter_kind"] == "profile" and m["twitter_handle"] == "coolcoin"
    assert m["website"] is None  # a social link is not a website
    s = parse_metadata({"twitter": "https://x.com/elonmusk/status/1"})
    assert s["twitter_handle"] is None and s["twitter_author"] == "elonmusk"


def test_metadata_urls_try_gateways():
    urls = metadata_urls("https://slow.example/ipfs/QmABC", ["https://ipfs.io/ipfs/", "https://dweb.link/ipfs/"])
    assert urls == ["https://slow.example/ipfs/QmABC", "https://ipfs.io/ipfs/QmABC", "https://dweb.link/ipfs/QmABC"]
    assert metadata_urls("ipfs://QmXYZ", ["https://ipfs.io/ipfs/"]) == ["https://ipfs.io/ipfs/QmXYZ"]


def test_parse_mint_account_token2022():
    value = {"owner": "TokenzQd", "data": {"program": "spl-token-2022", "parsed": {"type": "mint", "info": {
        "mintAuthority": None, "freezeAuthority": None, "decimals": 6, "supply": "1000000000000000",
        "extensions": [{"extension": "metadataPointer", "state": {}},
                       {"extension": "transferFeeConfig", "state": {"newerTransferFee": {"transferFeeBasisPoints": 300}}},
                       {"extension": "permanentDelegate", "state": {"delegate": "X"}}]}}}}
    out = parse_mint_account(value)
    assert out["program"] == "spl-token-2022"
    names = {e["name"]: e for e in out["extensions"]}
    assert names["transferFeeConfig"]["fee_bps"] == 300 and "permanentDelegate" in names
    assert parse_mint_account(None) == {"error": "mint account not found"}


def test_token2022_traps_rejected(tmp_path):
    eng = Engine(make_cfg(tmp_path), DB(":memory:"))
    sim = CurveSim()
    trap = {"program": "spl-token-2022", "mint_authority": None, "freeze_authority": None,
            "extensions": [{"name": "metadataPointer"}, {"name": "permanentDelegate"}]}
    events = [(0, "feed", sim.create())] + good_enrichment(sim.mint)
    events[1] = (0.5, "enrich", (sim.mint, "onchain", trap))
    run_timeline(eng, events, until=12)
    assert eng.decisions[0]["reason"] == "token-2022 permanentDelegate"


def test_reason_key_groups_numbers():
    assert reason_key("dev bought 12.3% > 8.0%") == reason_key("dev bought 9.1% > 8.0%")
    assert reason_key("late: mcap $45,000 > $40,000") == "late: mcap $# > $#"


# ---------------------------------------------------------------- learner
def _seed_learning_rows(db: DB, n: int = 400, seed: int = 7) -> None:
    rng = np.random.default_rng(seed)
    for i in range(n):
        mom, dist = rng.random(), rng.random()
        # truth: momentum predicts 2x hits, distribution is noise
        hit = rng.random() < (0.05 + 0.6 * mom ** 2)
        comps = {"momentum": {"value": mom, "detail": ""}, "distribution": {"value": dist, "detail": ""},
                 "metadata": {"value": 0.7, "detail": ""}}
        eid = db.add_evaluation(f"m{i}", float(i), 10, "paper", {}, comps, 0, 0, [], "reject", "r", 30.0, {})
        db.add_outcome(eid, f"m{i}", 30.0, float(i), 3.0 if hit else 0.8, 0.5, 1.0, hit, 5 if hit else None,
                       float(i) + 900, 2.0 if hit else 0.65)


def test_learner_finds_the_real_signal(tmp_path):
    cfg = make_cfg(tmp_path)
    db = DB(":memory:")
    _seed_learning_rows(db)
    report = learner.run(cfg, db, now=1.0)
    assert report["coefficients"]["momentum"] > report["coefficients"]["distribution"]
    assert report["accepted"], report["reason"]
    assert report["proposed"]["weights"]["momentum"] > report["proposed"]["weights"]["distribution"]
    assert learner.apply_if_allowed(cfg, db, report) is True
    learned = json.loads((tmp_path / "state" / "learned.json").read_text())
    assert learned["buy_threshold"] == cfg["buy_threshold"]
    assert db.recent("learner_runs", 1)[0]["applied"] == 1


def test_learner_waits_for_enough_data(tmp_path):
    db = DB(":memory:")
    _seed_learning_rows(db, n=50)
    report = learner.run(make_cfg(tmp_path), db, now=1.0)
    assert not report["accepted"] and report["reason"].startswith("waiting for data")


def test_learner_never_auto_applies_live_by_default(tmp_path):
    cfg = make_cfg(tmp_path, mode="live")
    db = DB(":memory:")
    _seed_learning_rows(db)
    report = learner.run(cfg, db, now=1.0)
    assert report["accepted"]
    assert learner.apply_if_allowed(cfg, db, report) is False


def test_learned_overlay_loaded(tmp_path):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "learned.json").write_text(json.dumps({"weights": {"momentum": 50}, "buy_threshold": 71}))
    (tmp_path / "config.yaml").write_text("budget:\n  trade_usd: 2\n")
    cfg = load_config(tmp_path / "config.yaml")
    assert cfg["weights"]["momentum"] == 50 and cfg["buy_threshold"] == 71 and cfg["budget"]["trade_usd"] == 2


# ---------------------------------------------------------------- replay
def test_record_then_replay_reproduces_the_trade(tmp_path):
    cfg = make_cfg(tmp_path)
    rec = Recorder(tmp_path / "data")
    eng = Engine(cfg, DB(":memory:"), recorder=rec)
    sim = CurveSim()
    events = [(0.0, "feed", sim.create(0.5))] + good_enrichment(sim.mint)
    events += [(3.0 + i * 0.2, "feed", sim.buy(f"b{i}", 0.3)) for i in range(30)]
    events += [(14.0 + i * 0.2, "feed", sim.buy(f"w{i}", 0.4)) for i in range(70)]
    run_timeline(eng, events, until=40)
    rec.close()
    live_pnl = eng.db.closed_positions("paper")[0]["pnl_sol"]
    files = list((tmp_path / "data").glob("feed-*.jsonl"))
    assert len(files) == 1
    out = replay(cfg, files[0], tmp_path / "replay.db")
    assert out["trades"] == 1 and out["wins"] == 1
    assert out["pnl_sol"] == pytest.approx(live_pnl, rel=0.05)


# ---------------------------------------------------------------- dashboard
def test_dashboard_state_and_controls(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from memebot.dashboard import create_app

    eng = Engine(make_cfg(tmp_path), DB(":memory:"))
    sim = CurveSim()
    run_timeline(eng, [(0.0, "feed", sim.create())] + good_enrichment(sim.mint)
                 + [(3.0 + i * 0.2, "feed", sim.buy(f"b{i}", 0.3)) for i in range(30)], until=12)
    monkeypatch.setenv("MEMEBOT_DASHBOARD_TOKEN", "s3cret")
    client = TestClient(create_app(eng, now=lambda: 12.0))
    assert client.get("/api/state").status_code == 401
    st = client.get("/api/state?token=s3cret").json()
    assert st["mode"] == "paper" and st["counts"]["buy"] == 1 and len(st["positions"]) == 1
    assert st["decisions"][0]["decision"] == "buy"
    assert client.get("/").status_code == 200
    assert client.post("/api/pause", headers={"x-token": "s3cret"}).json() == {"ok": True}
    assert eng.risk.paused
    client.post("/api/kill", headers={"x-token": "s3cret"})
    assert eng.risk.killed
    assert client.post("/api/resume", headers={"x-token": "s3cret"}).status_code == 409


# ---------------------------------------------------------------- live safety
def test_live_gate_refuses_without_paper_history_and_confirmation(tmp_path, monkeypatch):
    cfg = make_cfg(tmp_path, mode="live")
    db = DB(":memory:")
    monkeypatch.delenv(LIVE_CONFIRM_ENV, raising=False)
    with pytest.raises(LiveNotAllowed) as exc:
        live_gate(cfg, db)
    assert LIVE_CONFIRM_ENV in str(exc.value) and "paper trades" in str(exc.value)
    monkeypatch.setenv(LIVE_CONFIRM_ENV, LIVE_CONFIRM_VALUE)
    for i in range(cfg["live"]["required_paper_closed_trades"]):
        db.open_position(f"m{i}", "S", "paper", 0, 0.01, 1, 0.01, 70)
        db.update_position(f"m{i}", "paper", status="closed", closed_at=1, pnl_sol=0, pnl_usd=0)
    live_gate(cfg, db)  # now allowed
    cfg["budget"]["start_usd"] = 500
    with pytest.raises(LiveNotAllowed):
        live_gate(cfg, db)


def test_wallet_file_is_private_and_never_overwritten(tmp_path, monkeypatch):
    monkeypatch.delenv("MEMEBOT_PRIVATE_KEY", raising=False)
    path = tmp_path / "state" / "wallet.json"
    pub = create_wallet(path)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert str(load_wallet(path).pubkey()) == pub
    with pytest.raises(FileExistsError):
        create_wallet(path)


def test_balance_deltas_from_parsed_tx():
    owner, mint = "OWNER", "MINT"
    tx = {"meta": {"fee": 5000, "preBalances": [2_000_000_000, 5], "postBalances": [1_900_000_000, 5],
                   "preTokenBalances": [],
                   "postTokenBalances": [{"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": "1234.5"}},
                                         {"owner": "POOL", "mint": mint, "uiTokenAmount": {"uiAmountString": "9"}}]},
          "transaction": {"message": {"accountKeys": [{"pubkey": owner}, {"pubkey": "OTHER"}]}}}
    sol, tok, fee = balance_deltas(tx, owner, mint)
    assert sol == pytest.approx(-0.1) and tok == pytest.approx(1234.5) and fee == pytest.approx(0.000005)
