#!/bin/sh
set -eu

cd /app
python -m alembic upgrade head

cd /app/backend
if [ "${SEED_DEMO:-false}" = "true" ] && [ ! -f /app/backend/data/.demo_seeded ]; then
  echo "[entrypoint] seeding demo catalog..."
  python scripts/seed_demo.py
  touch /app/backend/data/.demo_seeded
fi

exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
