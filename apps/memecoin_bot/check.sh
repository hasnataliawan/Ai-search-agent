#!/usr/bin/env bash
# Tests every API (feed, RPC, metadata, prices, X if configured) and prints the raw evidence.
cd "$(dirname "$0")"
. .venv/bin/activate
python -m memebot check
