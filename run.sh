#!/usr/bin/env sh
# Starts the API (which also serves the built frontend) on http://localhost:8000
cd "$(dirname "$0")/backend" && exec "${PYTHON:-python}" -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
