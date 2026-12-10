"""python -m memebot {run,check,replay,learn,wallet}"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from .config import load_config, resolve


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="memebot", description="pump.fun launch scanner, scorer and trader")
    p.add_argument("--config", default="config.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="scan, score, trade (paper unless config says live) and serve the dashboard")
    r.add_argument("--record", action="store_true", help="record feed + enrichment to data/ for replay")
    sub.add_parser("check", help="test every API once and print raw evidence")
    rp = sub.add_parser("replay", help="run a recorded feed file through the engine in paper mode")
    rp.add_argument("file")
    rp.add_argument("--db", default="state/replay.db")
    lp = sub.add_parser("learn", help="run the learner once and print its report")
    lp.add_argument("--db", default=None, help="database to learn from (default: the main one)")
    lp.add_argument("--apply", action="store_true", help="save the proposal if it passes validation")
    wp = sub.add_parser("wallet", help="create or show the dedicated bot wallet")
    wp.add_argument("action", choices=["new", "show"])
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = load_config(args.config)

    if args.cmd == "run":
        if args.record:
            cfg["record_feed"] = True
        from .app import LiveNotAllowed, run

        try:
            asyncio.run(run(cfg))
        except LiveNotAllowed as exc:
            print(exc, file=sys.stderr)
            return 2
        except KeyboardInterrupt:
            pass
        return 0
    if args.cmd == "check":
        from .app import check

        return asyncio.run(check(cfg))
    if args.cmd == "replay":
        from .replay import replay

        print(json.dumps(replay(cfg, args.file, resolve(cfg, args.db)), indent=2))
        return 0
    if args.cmd == "learn":
        from . import learner
        from .db import DB

        db = DB(resolve(cfg, args.db) if args.db else resolve(cfg, cfg["db_path"]))
        report = learner.run(cfg, db)
        if args.apply:
            cfg["learning"]["auto_apply_in_paper"] = cfg["learning"]["auto_apply_in_live"] = True
            learner.apply_if_allowed(cfg, db, report)
        print(json.dumps(report, indent=2, default=str))
        return 0
    if args.cmd == "wallet":
        from .live import create_wallet, load_wallet

        path = resolve(cfg, cfg["live"]["wallet_path"])
        if args.action == "new":
            pub = create_wallet(path)
            print(f"New bot wallet: {pub}\nKey saved to {path} (owner-only permissions). Never share that file.\n"
                  f"Send only what you can lose, e.g. $10 of SOL, to the address above.")
        else:
            print(load_wallet(path).pubkey())
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
