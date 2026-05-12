#!/bin/bash

echo "🚀 Đang khởi động N8N Productivity App..."
echo ""

# Tạo thư mục logs nếu chưa có
mkdir -p ~/n8n-productivity-app/logs

# 1. Khởi động Backend
echo "📦 [1/3] Khởi động Backend API..."
pkill -f "uvicorn app.main" 2>/dev/null
sleep 1
cd ~/n8n-productivity-app/backend
source venv/bin/activate
nohup uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload > ../logs/backend.log 2>&1 &
sleep 3

# Kiểm tra backend
if curl -s http://localhost:8000/health > /dev/null 2>&1; then
    echo "   ✅ Backend đang chạy tại http://localhost:8000"
else
    echo "   ❌ Backend chưa sẵn sàng, kiểm tra logs: ~/n8n-productivity-app/logs/backend.log"
fi

# 2. Khởi động Frontend
echo "🌐 [2/3] Khởi động Frontend Web..."
pkill -f "http.server 8080" 2>/dev/null
sleep 1
cd ~/n8n-productivity-app/frontend
nohup python3 -m http.server 8080 > ../logs/frontend.log 2>&1 &
sleep 2

# Kiểm tra frontend
if curl -s http://localhost:8080 > /dev/null 2>&1; then
    echo "   ✅ Frontend đang chạy tại http://localhost:8080"
else
    echo "   ❌ Frontend chưa sẵn sàng"
fi

# 3. Kiểm tra Ollama (không tự động khởi động)
echo "🤖 [3/3] Kiểm tra Ollama AI..."
if curl -s http://localhost:11434/api/tags > /dev/null 2>&1; then
    echo "   ✅ Ollama đang chạy"
else
    echo "   ⚠️  Ollama chưa chạy. Để dùng AI, hãy chạy:"
    echo "      ollama serve &"
    echo "      ollama run qwen2.5:3b"
fi

echo ""
echo "════════════════════════════════════════════════════"
echo "🎉 Khởi động hoàn tất!"
echo ""
echo "📌 Truy cập:"
echo "   • Giao diện: http://localhost:8080"
echo "   • Admin:     http://localhost:8080/admin.html"
echo "   • API:       http://localhost:8000/docs"
echo ""
echo "👤 Tài khoản test:"
echo "   • Admin:  admin@example.com / admin123"
echo "   • Leader: leader@example.com / leader123"
echo "   • Member: member@example.com / member123"
echo "════════════════════════════════════════════════════"


