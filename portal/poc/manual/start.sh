#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -f manual/.venv/.a61-ready ]]; then
  python3.13 -m venv manual/.venv
  manual/.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
  manual/.venv/bin/python -m pip check
  npm install --ignore-scripts --no-audit --no-fund --package-lock=false
  touch manual/.venv/.a61-ready
fi
exec manual/.venv/bin/python -m manual.server "$@"
