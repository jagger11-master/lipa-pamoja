#!/usr/bin/env bash
# Start One Trust: one process serves both the API and the dashboard.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/uvicorn ]; then
  echo "Setting up Python environment..."
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
[ -f .env ] || { echo "Missing .env - copy .env.example to .env and add your credentials."; exit 1; }

.venv/bin/alembic upgrade head

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"
echo ""
echo "  One Trust is starting"
echo "  Dashboard : http://localhost:${PORT}/"
echo "  API docs  : http://localhost:${PORT}/docs"
echo ""
exec .venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT" --reload
