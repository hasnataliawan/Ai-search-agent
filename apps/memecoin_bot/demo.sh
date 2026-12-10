#!/usr/bin/env bash
# Demo against a FAKE market on your computer (made-up data). Dashboard: http://127.0.0.1:8787
cd "$(dirname "$0")"
. .venv/bin/activate
python tools/fake_market.py &
FAKE=$!
trap 'kill $FAKE 2>/dev/null' EXIT
sleep 3
python -m memebot --config config.demo.yaml run
