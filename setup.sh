#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
python3.10 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py selftest
printf '%s\n' 'Run: .venv/bin/python main.py benchmark'
