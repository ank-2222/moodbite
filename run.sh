#!/usr/bin/env bash
set -e

export $(grep -v '^#' .env | xargs)
export PYTHONUTF8=1

echo "Starting MoodBite..."

uv run --directory backend uvicorn main:app --host 0.0.0.0 --port 8000 --reload &
BACKEND_PID=$!

uv run streamlit run frontend/app.py --server.port 8501 &
FRONTEND_PID=$!

trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; exit 0" INT TERM

wait $BACKEND_PID $FRONTEND_PID
