#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  python3 -m venv venv || exit 1
  ./venv/bin/pip install --upgrade pip
  ./venv/bin/pip install -r requirements.txt || exit 1
fi
exec ./venv/bin/python skywave.py "$@"
