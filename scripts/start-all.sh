#!/bin/bash
# Start n8n Productivity App (Backend + n8n + Frontend)

cd "$(dirname "$0")/.."
PROJECT_DIR="$(pwd)"

echo "🚀 Starting n8n Productivity App..."

# 1. Start Backend
echo "📦 Starting Backend API (port 8000)..."
if [ ! -d "$PROJECT_DIR/backend/.venv" ]; then
    echo "   Creating Python venv..."
    python3 -m venv "$PROJECT_DIR/backend/.venv"
fi

source "$PROJECT_DIR/backend/.venv/bin/activate"
pip install -q -r "$PROJECT_DIR/backend/requirements.txt"

# Kill existing backend if running
pkill -f "uvicorn app.main:app.*--port 8000" 2>/dev/null || true
sleep 1

nohup python -m uvicorn app.main:app \
    --app-dir "$PROJECT_DIR/backend" \
    --host 0.0.0.0 \
    --port 8000 \
    > "$PROJECT_DIR/backend/backend.log" 2>&1 &
echo $! > "$PROJECT_DIR/backend/backend.pid"
echo "   Backend started (PID: $(cat $PROJECT_DIR/backend/backend.pid))"

# 2. Start n8n
echo "⚡ Starting n8n (port 5678)..."
docker rm -f n8n-productivity 2>/dev/null || true

docker run -d \
    --name n8n-productivity \
    --restart unless-stopped \
    -p 5678:5678 \
    -v "$PROJECT_DIR/data/n8n:/home/node/.n8n" \
    -v "$PROJECT_DIR/workflows:/files/workflows:ro" \
    -v "$PROJECT_DIR/reports:/files/reports" \
    --add-host=host.docker.internal:host-gateway \
    -e N8N_HOST=0.0.0.0 \
    -e N8N_PORT=5678 \
    -e N8N_PROTOCOL=http \
    -e WEBHOOK_URL=http://localhost:5678/ \
    -e N8N_EDITOR_BASE_URL=http://localhost:5678/ \
    n8nio/n8n:latest > /dev/null

echo "   n8n started"

# 3. Start Frontend (simple Python HTTP server)
echo "🌐 Starting Frontend (port 3000)..."
pkill -f "python3 -m http.server 3000" 2>/dev/null || true
sleep 1

cd "$PROJECT_DIR/frontend"
nohup python3 -m http.server 3000 > "$PROJECT_DIR/frontend/frontend.log" 2>&1 &
echo $! > "$PROJECT_DIR/frontend/frontend.pid"
echo "   Frontend started (PID: $(cat $PROJECT_DIR/frontend/frontend.pid))"

cd "$PROJECT_DIR"

echo ""
echo "✅ All services started!"
echo ""
echo "📍 URLs:"
echo "   Frontend:  http://localhost:3000"
echo "   Backend:   http://localhost:8000"
echo "   n8n:       http://localhost:5678"
echo ""
echo "📝 Logs:"
echo "   Backend:   $PROJECT_DIR/backend/backend.log"
echo "   n8n:       docker logs -f n8n-productivity"
echo "   Frontend:  $PROJECT_DIR/frontend/frontend.log"




