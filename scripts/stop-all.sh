#!/bin/bash
# Stop n8n Productivity App

cd "$(dirname "$0")/.."
PROJECT_DIR="$(pwd)"

echo "🛑 Stopping n8n Productivity App..."

# Stop Backend
if [ -f "$PROJECT_DIR/backend/backend.pid" ]; then
    kill $(cat "$PROJECT_DIR/backend/backend.pid") 2>/dev/null || true
    rm -f "$PROJECT_DIR/backend/backend.pid"
    echo "   Backend stopped"
fi
pkill -f "uvicorn app.main:app.*--port 8000" 2>/dev/null || true

# Stop n8n
docker rm -f n8n-productivity 2>/dev/null && echo "   n8n stopped" || true

# Stop Frontend
if [ -f "$PROJECT_DIR/frontend/frontend.pid" ]; then
    kill $(cat "$PROJECT_DIR/frontend/frontend.pid") 2>/dev/null || true
    rm -f "$PROJECT_DIR/frontend/frontend.pid"
    echo "   Frontend stopped"
fi
pkill -f "python3 -m http.server 3000" 2>/dev/null || true

echo "✅ All services stopped"




