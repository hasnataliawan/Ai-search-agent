"""Configuration: defaults here, overridden by config.yaml, then by state/learned.json."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "mode": "paper",  # paper | live
    "db_path": "state/memebot.db",
    "record_feed": False,  # write every feed message + enrichment to data/feed-YYYYMMDD.jsonl
    "feed": {
        # PumpPortal data websocket. Message field names are mapped in memebot/feed.py.
        "url": "wss://pumpportal.fun/api/data",
        "subscribe_batch_ms": 250,
        "max_tracked_tokens": 300,
    },
    "rpc": {
        "url": "https://api.mainnet-beta.solana.com",
        "timeout_s": 6,
    },
    "sol_price": {
        "url": "https://api.coinbase.com/v2/prices/SOL-USD/spot",
        "fallback_usd": 150.0,
        "refresh_s": 60,
    },
    "metadata": {
        "timeout_s": 4,
        "ipfs_gateways": ["https://ipfs.io/ipfs/", "https://dweb.link/ipfs/"],
    },
    "evaluation": {
        "checkpoints_s": [10, 30, 60],  # seconds after launch at which a token is scored
        "social_timeout_s": 4,
        "outcome_window_s": 900,  # how long every scored token is tracked for learning
    },
    "filters": {
        "max_dev_buy_pct": 8.0,  # dev's own buy, % of supply
        "bundle_window_s": 2.0,
        "max_bundle_pct": 15.0,  # % of supply bought by other wallets in the first bundle_window_s
        "max_top_holder_pct": 6.0,  # largest non-dev holder from on-feed trades
        "max_top5_holders_pct": 25.0,
        "max_creator_launches_24h": 1,  # launches by the same creator already seen in 24h
        "reject_if_dev_sold": True,
        "require_socials": True,
        "require_image": True,
        "max_copycats_6h": 3,
        "min_entry_mcap_usd": 4000.0,
        "max_entry_mcap_usd": 40000.0,
        "require_onchain_check": True,
        "trusted_mint_authorities": [
            # pump.fun's mint-authority PDA; tokens it controls are minted only by program rules
            "TSLvdd1pWpHVjahSpsvCXUbgwsL3JAcvokwaKt1eokM",
        ],
        "blocked_token2022_extensions": [
            "permanentDelegate",
            "transferHook",
            "defaultAccountState",
            "nonTransferable",
            "pausableConfig",
        ],
    },
    "weights": {  # score parts; the learner may propose new values
        "momentum": 30.0,
        "distribution": 25.0,
        "dev": 15.0,
        "metadata": 10.0,
        "social": 20.0,
    },
    "buy_threshold": 65.0,
    "social": {
        "provider": "none",  # none | x_api
        "min_prescore": 55.0,  # only spend X API calls on tokens scoring at least this
        "max_calls_per_hour": 60,
        "mention_window_min": 30,
    },
    "budget": {
        "start_usd": 10.0,  # paper bankroll, and the hard cap on what live mode may use
        "trade_usd": 3.0,
        "max_open": 2,
        "max_daily_loss_usd": 5.0,
        "max_trades_per_hour": 10,
        "loss_streak_cooldown": 4,
        "cooldown_min": 15,
        "sol_reserve": 0.01,  # SOL always kept for fees and token-account rent
    },
    "exits": {
        "take_profit_x": 2.0,  # net multiple on cost, after estimated fees
        "take_profit_sell_fraction": 1.0,  # 1.0 = sell everything at the target
        "stop_loss_pct": -35.0,
        "max_hold_s": 600,
        "stale_no_trades_s": 120,
        "exit_on_dev_sell": True,
    },
    "costs": {  # used by paper fills and by exit estimates in both modes
        "platform_fee_pct": 1.25,
        "api_fee_pct": 0.5,  # PumpPortal's own trade fee; check their current fee page
        "priority_fee_sol": 0.0002,
        "ata_rent_sol": 0.00203928,
        "close_token_account": True,  # refunds the rent after a full sell
        "paper_latency_s": 1.5,
        "paper_extra_slippage_pct": 1.0,
    },
    "live": {
        "trade_api_url": "https://pumpportal.fun/api/trade-local",
        "slippage_pct": 15,
        "pool": "auto",
        "confirm_timeout_s": 45,
        "sell_retries": 3,
        "required_paper_closed_trades": 20,
        "wallet_path": "state/wallet.json",
    },
    "learning": {
        "enabled": True,
        "interval_min": 60,
        "min_samples": 200,
        "min_positives": 20,
        "min_improvement_units": 0.0,
        "auto_apply_in_paper": True,
        "auto_apply_in_live": False,
        "learned_path": "state/learned.json",
    },
    "dashboard": {
        "host": "127.0.0.1",
        "port": 8787,
    },
}

LIVE_CONFIRM_ENV = "MEMEBOT_LIVE_CONFIRM"
LIVE_CONFIRM_VALUE = "I_ACCEPT_I_CAN_LOSE_IT_ALL"


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_config(path: str | os.PathLike | None = None, base_dir: str | os.PathLike | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if path and Path(path).exists():
        with open(path, encoding="utf-8") as fh:
            cfg = deep_merge(cfg, yaml.safe_load(fh) or {})
    base = Path(base_dir) if base_dir else (Path(path).resolve().parent if path else Path.cwd())
    cfg["_base_dir"] = str(base)
    learned = resolve(cfg, cfg["learning"]["learned_path"])
    if learned.exists():
        try:
            cfg = apply_learned(cfg, json.loads(learned.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            pass
    return cfg


def apply_learned(cfg: dict, learned: dict) -> dict:
    out = copy.deepcopy(cfg)
    if isinstance(learned.get("weights"), dict):
        for k, v in learned["weights"].items():
            if k in out["weights"]:
                out["weights"][k] = float(v)
    if "buy_threshold" in learned:
        out["buy_threshold"] = float(learned["buy_threshold"])
    return out


def resolve(cfg: dict, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else Path(cfg.get("_base_dir", ".")) / p
