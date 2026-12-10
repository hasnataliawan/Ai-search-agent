#!/usr/bin/env bash
# Paper trading on REAL launches with fake money. Dashboard: http://127.0.0.1:8787
cd "$(dirname "$0")"
. .venv/bin/activate
python -m memebot run --record
