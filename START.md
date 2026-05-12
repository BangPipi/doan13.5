# 🚀 Hướng dẫn Khởi động Dự án

## Cách 1: Khởi động nhanh (1 lệnh)

```bash
cd ~/n8n-productivity-app && ./start.sh
```

## Cách 2: Khởi động thủ công từng bước

### Bước 1: Khởi động Backend (API Server)
```bash
cd ~/n8n-productivity-app/backend
source venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
```

### Bước 2: Khởi động Frontend (Web Server)
```bash
cd ~/n8n-productivity-app/frontend
python3 -m http.server 8080 &
```

### Bước 3: Khởi động Ollama AI (nếu cần dùng AI)
```bash
ollama serve &
# Đợi vài giây rồi chạy model
ollama run qwen2.5:3b
```

### Bước 4: Khởi động n8n (Workflow Automation)
```bash
cd ~/n8n-productivity-app
docker-compose up -d
```

## 🌐 Đường dẫn truy cập

| Trang | URL |
|-------|-----|
| **Giao diện người dùng** | http://localhost:8080 |
| **Trang Admin** | http://localhost:8080/admin.html |
| **Backend API** | http://localhost:8000 |
| **API Docs** | http://localhost:8000/docs |
| **n8n Workflows** | http://localhost:5678 |

## 👤 Tài khoản mặc định

| Vai trò | Email | Mật khẩu |
|---------|-------|----------|
| Admin | admin@example.com | admin123 |
| Leader | leader@example.com | leader123 |
| Member | member@example.com | member123 |

## 🔄 n8n Workflows (v6.0)

Dự án có 1 workflow tổng hợp tự động hóa (Timezone: **UTC+7 Vietnam**):

| Chức năng | Mô tả | Lịch chạy |
|----------|-------|-----------|
| **📊 Daily Report** | Tạo báo cáo & gửi email hàng ngày | 8h sáng mỗi ngày |
| **⏰ Deadline Soon** | Nhắc nhở task sắp đến hạn (4-8h) | Mỗi 4 giờ |
| **🚨 Overdue Alert** | Cảnh báo task quá hạn | Mỗi 4 giờ |

### Import Workflow vào n8n:

1. Mở n8n: http://localhost:5678
2. Vào **Workflows** → **+Add Workflow** → **Import from file**
3. Import file: `~/n8n-productivity-app/workflows/productivity_automation.json`
4. Nhấn **Save** → **Active** (bật toggle ở góc phải)

## 📧 Cấu hình Email (Gmail)

Để nhận thông báo qua email:

1. Vào Admin → **📧 Cấu hình Email**
2. Nhập Gmail và App Password
3. Bật các tùy chọn:
   - ✅ Gửi báo cáo hàng ngày (8h sáng)
   - ✅ Gửi nhắc nhở deadline (4h & 8h trước hạn)
4. Click **📤 Gửi email test** để kiểm tra

### Tạo App Password Gmail:
1. Bật 2FA: https://myaccount.google.com/security
2. Tạo App Password: https://myaccount.google.com/apppasswords
3. Chọn "Mail" + "Other (n8n)" → Copy mật khẩu 16 ký tự

### n8n API Endpoints (được gọi bởi n8n):

| Endpoint | Mô tả |
|----------|-------|
| `GET /n8n/tasks/upcoming?days=3` | Tasks sắp đến hạn trong N ngày |
| `GET /n8n/tasks/deadline-soon` | Tasks deadline trong 4-8 giờ tới |
| `GET /n8n/tasks/overdue` | Tasks đã quá hạn |
| `GET /n8n/reports/daily` | Dữ liệu báo cáo hàng ngày |
| `GET /n8n/users/with-tasks` | Users và số lượng tasks |
| `POST /notifications/send` | Gửi thông báo đến user |
| `POST /email/send-report` | Gửi email báo cáo (nếu đã cấu hình SMTP) |

## 🛑 Dừng tất cả services

```bash
cd ~/n8n-productivity-app && ./stop.sh
docker-compose down  # Dừng n8n
```

## ❓ Kiểm tra trạng thái

```bash
# Kiểm tra Backend
curl http://localhost:8000/health

# Kiểm tra Frontend
curl -s http://localhost:8080 | head -5

# Kiểm tra Ollama
curl http://localhost:11434/api/tags

# Kiểm tra n8n
curl http://localhost:5678/healthz
```

## 🔧 Khắc phục sự cố

### Backend không chạy?
```bash
# Kiểm tra log
tail -50 ~/n8n-productivity-app/logs/backend.log

# Khởi động lại
pkill -f "uvicorn app.main"
cd ~/n8n-productivity-app/backend && source venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
```

### Frontend không chạy?
```bash
# Tắt server cũ và khởi động lại
pkill -f "http.server 8080"
cd ~/n8n-productivity-app/frontend && python3 -m http.server 8080 &
```

### AI không phản hồi?
```bash
# Khởi động lại Ollama
pkill ollama
ollama serve &
sleep 3
ollama run qwen2.5:3b
```

### n8n không chạy?
```bash
cd ~/n8n-productivity-app
docker-compose down
docker-compose up -d
docker-compose logs -f n8n  # Xem logs
```

## 📊 Kiến trúc Hệ thống

```
┌─────────────────────────────────────────────────────┐
│                    FRONTEND                          │
│         http://localhost:8080                        │
│    (index.html, admin.html, app.js)                 │
└──────────────────────┬──────────────────────────────┘
                       │ HTTP API calls
                       ▼
┌─────────────────────────────────────────────────────┐
│              BACKEND (FastAPI)                       │
│         http://localhost:8000                        │
│  /tasks, /projects, /users, /ai, /n8n/*            │
└───────────┬────────────────────────┬────────────────┘
            │ SQLite                 │ HTTP
            ▼                        ▼
┌───────────────────────┐    ┌────────────────────────┐
│   DATABASE (SQLite)   │    │   n8n Workflows        │
│  ~/backend/data.db    │    │   http://localhost:5678│
└───────────────────────┘    │                        │
                             │  • Daily Report        │
┌───────────────────────┐    │  • Deadline Reminder   │
│   Ollama AI (Local)   │    │  • Overdue Alert       │
│  http://localhost:11434    └────────────────────────┘
│  Model: qwen2.5:3b    │
└───────────────────────┘
```

## 🔑 Luồng hoạt động n8n

```
n8n (Scheduled)
    │
    ▼
GET /n8n/tasks/overdue  ────→  Backend API
    │                              │
    │                              ▼
    │                         Query Database
    │                              │
    │                              ▼
    ◀──────── JSON Response ◀──────┘
    │
    ▼
Process Data (Code Node)
    │
    ▼
POST /n8n/webhook/notify  ────→  Log to Activity
    │
    ▼
(Optional) Send Email via SMTP
```
