#!/bin/bash

echo "🛑 Đang dừng N8N Productivity App..."
echo ""

# Dừng Backend
echo "📦 Dừng Backend..."
pkill -f "uvicorn app.main" 2>/dev/null && echo "   ✅ Backend đã dừng" || echo "   ⚪ Backend không chạy"

# Dừng Frontend
echo "🌐 Dừng Frontend..."
pkill -f "http.server 8080" 2>/dev/null && echo "   ✅ Frontend đã dừng" || echo "   ⚪ Frontend không chạy"

echo ""
echo "✅ Đã dừng tất cả services!"
echo ""
echo "💡 Để khởi động lại: ./start.sh"


