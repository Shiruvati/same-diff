#!/usr/bin/env bash
# Start both Same Diff backend (FastAPI on 127.0.0.1:8000) and frontend (Next.js on 127.0.0.1:3000)
# Usage: ./scripts/start-local.sh [--prod]
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
PROD_MODE=0
if [[ "${1:-}" == "--prod" ]]; then
  PROD_MODE=1
fi

echo "Starting Same Diff FastAPI backend on http://127.0.0.1:8000 ..."
(
  cd "$BACKEND_DIR"
  uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
) &
BACKEND_PID=$!

cleanup() {
  echo "Stopping FastAPI backend (PID $BACKEND_PID)..."
  kill "$BACKEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

export BACKEND_URL="http://127.0.0.1:8000"
cd "$ROOT_DIR"
if [[ "$PROD_MODE" -eq 1 ]]; then
  echo "Starting Same Diff Next.js production server on http://127.0.0.1:3000 ..."
  npm run start
else
  echo "Starting Same Diff Next.js dev server on http://127.0.0.1:3000 ..."
  npm run dev
fi
