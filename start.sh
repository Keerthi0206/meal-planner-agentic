#!/bin/sh
# Mac and Linux: sh start.sh
set -e
cd "$(dirname "$0")"
if [ ! -f .venv/ready ]; then
  echo "First start: installing what the app needs. This takes a few minutes."
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Please install Python 3.11 or newer from https://www.python.org/downloads/"; exit 1; }
  python3 -m venv .venv
  .venv/bin/python -m pip install --quiet -r requirements.txt
  touch .venv/ready
fi
exec .venv/bin/python run.py
