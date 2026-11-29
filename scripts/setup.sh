#!/usr/bin/env bash
# One-time local setup (macOS / Linux / WSL). Windows PowerShell users: follow docs/guide/IMPLEMENTATION_GUIDE.md.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "==> Python virtual environment"
python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt
echo "==> Environment file"
[ -f .env ] || cp .env.example .env
echo "==> Frontend dependencies"
(cd frontend && npm install --no-audit --no-fund)
cat <<'MSG'

Setup complete. Next steps:
  1. Start PostgreSQL + Redis:   docker compose -f infrastructure/docker-compose.yml up -d db redis
  2. Seed the database:          source .venv/bin/activate && python scripts/seed_database.py --demo
  3. Start the API:              cd backend && uvicorn app.main:app --reload
  4. Start the UI (new terminal): cd frontend && npm run dev   -> http://localhost:5173
MSG
