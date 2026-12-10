#!/usr/bin/env bash
# One-time setup on Mac/Linux: creates .venv, installs packages, runs the offline tests.
set -e
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3.10 or newer is required: https://www.python.org/downloads/"; exit 1
fi
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pytest -q
echo
echo "Setup done. Next: ./check.sh, then ./paper.sh"
