#!/usr/bin/env bash
set -e

echo "[entrypoint] Waiting for PostgreSQL at ${PG_HOST:-db}:${PG_PORT:-5432}..."
until pg_isready -h "${PG_HOST:-db}" -p "${PG_PORT:-5432}" -U "${PG_USER:-postgres}" >/dev/null 2>&1; do
  sleep 2
done
echo "[entrypoint] PostgreSQL is ready."

echo "[entrypoint] Applying docs/schema.sql ..."
PGPASSWORD="${PG_PASSWORD:-postgres}" psql \
  -h "${PG_HOST:-db}" \
  -p "${PG_PORT:-5432}" \
  -U "${PG_USER:-postgres}" \
  -d "${PG_DB:-ai_chat_demo}" \
  -f /app/docs/schema.sql
echo "[entrypoint] Schema applied."

echo "[entrypoint] Starting AI Chat Demo backend on :8000 ..."
exec uv run ai-chat-demo