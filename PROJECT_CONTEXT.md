# 🎯 PROJECT CONTEXT - n8n Productivity App

> **Tài liệu này dành cho AI Agents để hiểu nhanh dự án đang làm gì và tiến độ hiện tại.**

---

## 📌 Tên Đề Tài

**Ứng dụng Quản lý Dự án & Năng suất Nhóm tích hợp AI cục bộ và n8n Automation**

---

## 🎯 Mục Tiêu Dự Án

Xây dựng một ứng dụng web quản lý dự án (tương tự Jira/ClickUp đơn giản) với các tính năng:
- Quản lý Projects, Tasks (Kanban: TODO/DOING/DONE)
- Phân quyền: Admin / Leader (Owner) / Member
- AI Agent cục bộ hỗ trợ từng project
- Tự động hóa qua n8n (báo cáo, nhắc nhở deadline)
- Gửi thông báo và email tự động
- **Real-time updates qua WebSocket**

---

## 🏗️ Kiến Trúc Hệ Thống

```text
┌─────────────────────────────────────────────────────────────┐
│                      FRONTEND (HTML/CSS/JS)                 │
│                    http://localhost:8080                    │
│  ├── index.html      → Giao diện User (Leader/Member)       │
│  └── admin.html      → Giao diện Admin                      │
│                                                             │
│  Features: Auto-detect LAN IP, WebSocket real-time          │
└────────────────────────────┬────────────────────────────────┘
                             │ REST API + WebSocket
                             ▼
┌─────────────────────────────────────────────────────────────┐
│                   BACKEND (Python FastAPI)                  │
│                    http://localhost:8000                    │
│                                                             │
│  REST Endpoints:                                            │
│  ├── /auth/*         → Đăng nhập/đăng ký                    │
│  ├── /projects/*     → CRUD Projects                        │
│  ├── /tasks/*        → CRUD Tasks                           │
│  ├── /ai/*           → AI Chat & Settings                   │
│  ├── /n8n/*          → Endpoints cho n8n automation         │
│  ├── /notifications/*→ Thông báo in-app                     │
│  ├── /dm/*           → Chat riêng                           │
│  ├── /email/*        → Cấu hình & gửi email                 │
│  └── /reports/*      → Báo cáo AI                           │
│                                                             │
│  WebSocket:                                                 │
│  └── /ws/{user_id}   → Real-time updates                    │
└──────────┬─────────────────────────────┬────────────────────┘
           │                             │
           ▼                             ▼
┌─────────────────────┐      ┌────────────────────────────────┐
│  SQLite Database    │      │      Ollama AI (Local)         │
│  data/backend/app.db│      │   http://localhost:11434       │
│                     │      │   Model: qwen2.5:7b            │
│  Tables:            │      └────────────────────────────────┘
│  - users            │
│  - projects         │      ┌────────────────────────────────┐
│  - project_members  │      │     n8n Workflows (Docker)     │
│  - tasks            │      │    http://localhost:5678       │
│  - ai_chats         │      │                                │
│  - ai_settings      │      │  Automations (v3):             │
│  - email_settings   │      │  • Daily Report (8h sáng)      │
│  - notifications    │      │  • Deadline 4h (mỗi 1h)        │
│  - direct_messages  │      │  • Vừa hết hạn (mỗi 1h)        │
│  - user_status      │      │  • Quá hạn 12h+ (mỗi 2h)       │
│  - activity_logs    │      │                                │
│  - reports          │      │  → Gửi In-app Web + Email      │
└─────────────────────┘      └────────────────────────────────┘
```

---

## 📁 Cấu Trúc Thư Mục

```text
~/n8n-productivity-app/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI app + all endpoints (~2300+ dòng)
│   │   └── db.py            # Database schema & init
│   ├── requirements.txt     # Python dependencies
│   └── venv/                # Virtual environment
│
├── frontend/
│   ├── index.html           # User portal (Leader/Member) + WebSocket
│   └── admin.html           # Admin portal + WebSocket
│   ├── styles.css           # Vanilla CSS
│   └── app.js               # Logic điều khiển frontend
│
├── workflows/
│   └── productivity_automation.json  # n8n workflow v3
│
├── data/
│   ├── backend/app.db       # SQLite database
│   └── n8n/                 # n8n database (Docker volume)
│
├── docker-compose.yml       # n8n container config
├── start.sh                 # Script khởi động
├── stop.sh                  # Script dừng
├── START.md                 # Hướng dẫn sử dụng
├── README_AI.md             # Hướng dẫn chuyên sâu AI
└── PROJECT_CONTEXT.md       # File này (Ver 12.5)
```

---

## 👥 Phân Quyền Chi Tiết

| Role | Quyền hạn |
|------|-----------|
| **Admin** | Xem tất cả projects/tasks, quản lý users, cấu hình AI/Email, xem activity logs, báo cáo tổng hợp |
| **Leader (Owner)** | Tạo project → owner. Thêm/xóa members, CRUD tasks, assign tasks, hoàn thành/xóa project. Duyệt đề xuất AI. |
| **Leader (Member)** | Khi được thêm vào project của người khác → chỉ có quyền như Member |
| **Member** | Xem tasks assign, cập nhật trạng thái task, chat với AI (chỉ hỏi đáp, không thay đổi data). |

---

## 🤖 AI Agent

### Provider: Ollama (Local)
- **Model Hiện Tại**: `qwen2.5:7b` (Better Reasoning - cần khoảng 8GB RAM). 
*(Đã nâng cấp từ qwen2.5:3b để cho phép tư duy/lập kế hoạch tốt hơn)*
- **URL**: `http://localhost:11434`

### Hành vi theo Role:
**Leader/Owner:**
- AI có thể đề xuất tự động tạo task mới, gán assign members, đổi deadline, v.v.
- Giao diện có nút "Accept" / "Cancel" để Leader duyệt nhanh cấu trúc AI đề xuất.

**Member:**
- AI chỉ giải đáp, trợ lý giúp đỡ chuyên môn, gợi ý cách làm. Không có quyền sửa task/project.

---

## 🔄 n8n Automation (v3 - Deadline Alerts)

**Timezone**: Asia/Ho_Chi_Minh (UTC+7)

| Khung giờ check | Trigger / Hành động | Web App Noti | Email |
|-----------------|---------------------|:------------:|:-----:|
| **8h sáng hàng ngày** | 📊 Báo cáo tổng hợp tiến độ ngày | ❌ | ✅ (Members) |
| **Mỗi 1 giờ** | 🔔 Tasks sắp đến hạn (còn 4h) | ✅ | ✅ (Assignee) |
| **Mỗi 1 giờ** | ⚠️ Tasks vừa hết hạn | ✅ | ✅ (Assignee) |
| **Mỗi 2 giờ** | 🚨 Tasks quá hạn 12h+ (Gửi cho Admin) | ✅ | ✅ (Admin) |

**Workflow file**: `workflows/productivity_automation.json`

---

## 🔌 WebSocket Real-time

### Endpoint
- **URL**: `ws://localhost:8000/ws/{user_id}?token={jwt_token}`

### Events được broadcast:
- Thực chất khi có thay đổi DB (task, notification, tin nhắn), FastAPI backend sẽ gọi `manager.broadcast_to_users()` hoặc `broadcast_to_project()` để Client cập nhật UI ngay lập tức.
- Giữ connection Ping/Pong chống timeout.
- Real-time online status tracking.

---

## ✅ Tính Năng Đã Hoàn Thành (Phiên bản v12.5)

*(Những cập nhật mới nhất giúp hệ thống hoàn thiện và chạy ổn định)*

1. **Authentication Fix**: Non-admin user (Leader, Member) hiện đã có thể login chuẩn xác vào `index.html`.
2. **AI Command Execution**: Nâng cấp khả năng cho AI `qwen2.5:7b` để tự động hiểu task cần tạo và cho phép chủ project nhấn 'Accept' lưu 1 loạt dữ liệu tự động.
3. **Advanced n8n Notifications (v3)**:
   - Gửi cảnh báo web app báo trước 4h, hoặc nhắc nhở sau khi quá hạn 12h+. Gửi cả báo cáo email.
4. **Project Kanban Foundation**: CRUD đầy đủ, Drag/drop task status.
5. **Real-time updates**: Các client mở nhiều tab khác nhau đều tự reload data khi có user khác tương tác.

---

## 🔧 Cách Khởi Động Hệ Thống

*Tham khảo file `START.md` để xem trọn bộ chi tiết nếu có lỗi xảy ra.*

```bash
# 1. Start tất cả cùng lúc bằng script gốc:
cd ~/n8n-productivity-app && ./start.sh

# 2. Hoặc Start lẻ nếu muốn debug DB or JS:
# Backend
cd backend && source venv/bin/activate && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
# Frontend 
cd frontend && python3 -m http.server 8080 --bind 0.0.0.0 &
# Ollama
ollama serve &
# n8n Docker
docker-compose up -d
```

| Service | Truy cập | Tài khoản |
|---|---|---|
| User Web | `http://localhost:8080/index.html` | member / 123 (mặc định) |
| Admin Web | `http://localhost:8080/admin.html` | admin / 123 |
| Backend API Docs | `http://localhost:8000/docs` | -- |
| n8n | `http://localhost:5678` | -- |

---

## � Hướng Phát Triển Tiếp (Tương lai)

- [ ] Cho phép đính kèm file (File attachments) vào tasks.
- [ ] Lên timeline biểu đồ Gantt Chart.
- [ ] Giao diện Native App Mobile hoặc Mobile Responsive tốt hơn.
- [ ] Export báo cáo theo dạng biểu đồ PDF.
- [ ] Tích hợp Google Calendar Sync 2 chiều (bằng n8n webhook API hất ngược ra backend).

---

*Cập nhật lần cuối: 2026-05-12 - Phiên bản 12.5 (Nâng cấp AI Models & Workflow Alerts v3)*
