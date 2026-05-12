# 🤖 AI Agent trong n8n Productivity App

> **Hướng dẫn chi tiết về cách hoạt động của AI Agent trong hệ thống quản lý dự án**

---

## 📌 Tổng quan

AI Agent trong dự án này được thiết kế để hỗ trợ quản lý dự án thông minh. Mỗi project có một **AI Agent riêng** với kiến thức chuyên biệt về project đó.

### Đặc điểm chính:
- 🧠 **Context-aware**: AI hiểu rõ project, tasks, members hiện tại
- 👥 **Role-based**: Hành vi AI khác nhau theo quyền của user
- ⚡ **Action-capable**: AI có thể đề xuất và thực thi các thay đổi (cho Leader)
- 📝 **Lịch sử chat**: Lưu trữ hội thoại theo từng project

---

## 🔧 Cấu hình AI (Admin)

### Providers được hỗ trợ:

| Provider | Model mặc định | Yêu cầu API Key | Ghi chú |
|----------|---------------|-----------------|---------|
| **Ollama** (Local) | qwen2.5:3b | ❌ Không cần | Chạy local, miễn phí |
| **Google Gemini** | gemini-1.5-flash | ✅ Cần | Miễn phí giới hạn |
| **OpenAI** | gpt-3.5-turbo | ✅ Cần | Trả phí |
| **Anthropic** | claude-3-haiku | ✅ Cần | Trả phí |

### Cách cấu hình:

```
1. Vào Admin Portal: http://localhost:8080/admin.html
2. Chọn menu "⚙️ Cấu hình AI"
3. Chọn Provider và nhập API Key (nếu cần)
4. Chọn Model
5. Bật "Enabled" và Lưu
```

### API Endpoints cấu hình:

```bash
# Xem cấu hình hiện tại (Admin only)
GET /ai/settings

# Lưu cấu hình mới (Admin only)
POST /ai/settings
{
  "provider": "ollama",
  "api_key": "",
  "model": "qwen2.5:3b",
  "enabled": true
}
```

---

## 👥 Hành vi AI theo Role

### 🎯 Với Project Owner (Leader tạo project)

AI hoạt động như một **Assistant có quyền hạn đầy đủ**:

| Khả năng | Mô tả |
|----------|-------|
| ✅ Tạo task mới | Đề xuất và tạo tasks theo yêu cầu |
| ✅ Gán task | Phân công task cho members |
| ✅ Đổi deadline | Cập nhật thời hạn task |
| ✅ Đổi priority | Thay đổi mức độ ưu tiên |
| ✅ Đổi status | Cập nhật trạng thái task |
| ✅ Tư vấn chiến lược | Lập kế hoạch sprint, phân bổ công việc |

**Quy trình xác nhận:**
```
User: "Tạo task kiểm tra giao diện"
   ↓
AI: "Tôi sẽ tạo task 'Kiểm tra giao diện'. Bạn đồng ý?"
   ↓
[Accept] / [Cancel] buttons xuất hiện
   ↓
User click [Accept] → Task được tạo
```

### 👤 Với Member (Thành viên dự án)

AI hoạt động ở **chế độ giới hạn**, chỉ hỗ trợ tư vấn:

| Khả năng | Mô tả |
|----------|-------|
| ✅ Gợi ý thứ tự ưu tiên | Tư vấn nên làm task nào trước |
| ✅ Ước lượng thời gian | Đánh giá thời gian cần thiết |
| ✅ Hướng dẫn chi tiết | Giải thích cách thực hiện task |
| ✅ Giải đáp thắc mắc | Trả lời câu hỏi về công việc |
| ❌ Tạo/sửa/xóa task | **KHÔNG được phép** |
| ❌ Thay đổi dữ liệu | **KHÔNG được phép** |

**Khi member yêu cầu tạo task:**
```
Member: "Tạo task mới cho tôi"
   ↓
AI: "Bạn cần liên hệ Leader để thực hiện việc này. 
     Tôi chỉ có thể hỗ trợ gợi ý và hướng dẫn cách làm."
```

---

## 🔄 Luồng hoạt động chi tiết

### 1. Chat với AI

```
┌─────────────────────────────────────────────────────────────┐
│                    User gửi message                          │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│              Lưu message vào database                        │
│           (ai_chats: user_id, project_id, content)          │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│                   Xây dựng CONTEXT                           │
│  • Thông tin user (name, role)                              │
│  • Thông tin project (name, description)                    │
│  • Danh sách tất cả tasks                                   │
│  • Tasks được giao cho user (nếu là member)                 │
│  • Danh sách members (nếu là leader)                        │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│               Chọn SYSTEM PROMPT theo role                   │
│                                                              │
│  if (project_owner):                                         │
│    → Prompt cho phép đề xuất actions                        │
│  else:                                                       │
│    → Prompt chỉ tư vấn, không thay đổi data                 │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│                   Gọi AI Provider                            │
│                                                              │
│  call_ai_provider(provider, model, api_key,                  │
│                   system_prompt, user_message, context)      │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│              Xử lý response từ AI                            │
│                                                              │
│  if (user_is_owner && response chứa JSON action):           │
│    → Parse action                                            │
│    → Set need_confirm = true                                 │
│    → Hiển thị nút Accept/Cancel                             │
│  else:                                                       │
│    → Chỉ hiển thị text response                             │
└─────────────────────────────────────────────────────────────┘
```

### 2. Execute AI Action

```
┌─────────────────────────────────────────────────────────────┐
│               User click [Accept]                            │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│         POST /ai/execute-action                              │
│         with action JSON                                     │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│              Verify user is project owner                    │
│              (is_project_owner check)                        │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│              Execute action in database                      │
│                                                              │
│  switch (action.type):                                       │
│    case "create_task" → INSERT INTO tasks                   │
│    case "create_tasks" → INSERT multiple tasks              │
│    case "assign_task" → UPDATE tasks SET assignee_id        │
│    case "update_deadline" → UPDATE tasks SET deadline       │
│    case "update_status" → UPDATE tasks SET status           │
│    case "update_priority" → UPDATE tasks SET priority       │
└─────────────────────────────────────────────────────────────┘
```

---

## 📋 AI Actions có thể thực thi

### 1. Tạo một task

```json
{
  "action": "create_task",
  "data": {
    "project_id": 1,
    "title": "Thiết kế UI trang chủ",
    "description": "Tạo mockup cho trang chủ website",
    "priority": "high"
  },
  "confirm_message": "Tạo task 'Thiết kế UI trang chủ'?"
}
```

### 2. Tạo nhiều tasks cùng lúc

```json
{
  "action": "create_tasks",
  "data": {
    "project_id": 1,
    "tasks": [
      {"title": "Task 1", "priority": "high"},
      {"title": "Task 2", "priority": "medium"},
      {"title": "Task 3", "priority": "low"}
    ]
  },
  "confirm_message": "Tạo 3 tasks này?"
}
```

### 3. Gán task cho member

```json
{
  "action": "assign_task",
  "data": {
    "task_id": 5,
    "assignee_name": "Nguyễn Văn A"
  },
  "confirm_message": "Gán task cho Nguyễn Văn A?"
}
```

### 4. Đổi deadline

```json
{
  "action": "update_deadline",
  "data": {
    "task_id": 5,
    "deadline": "2024-12-31 17:00"
  },
  "confirm_message": "Đặt deadline ngày 31/12?"
}
```

### 5. Đổi status

```json
{
  "action": "update_status",
  "data": {
    "task_id": 5,
    "status": "doing"
  },
  "confirm_message": "Chuyển sang Doing?"
}
```

### 6. Đổi priority

```json
{
  "action": "update_priority",
  "data": {
    "task_id": 5,
    "priority": "critical"
  },
  "confirm_message": "Đặt priority Critical?"
}
```

---

## 🔌 API Endpoints

### Chat với AI

```bash
POST /ai/chat
Authorization: Bearer {token}

{
  "message": "Tạo task kiểm tra API",
  "project_id": 1,
  "file_content": null  # Optional: nội dung file đính kèm
}
```

**Response:**
```json
{
  "response": "Tôi sẽ tạo task 'Kiểm tra API'...",
  "actions": [{
    "action": "create_task",
    "data": {"project_id": 1, "title": "Kiểm tra API", "priority": "medium"}
  }],
  "need_confirm": true,
  "confirm_message": "Tạo task 'Kiểm tra API'?"
}
```

### Lấy lịch sử chat

```bash
GET /ai/history?project_id=1
Authorization: Bearer {token}
```

**Response:**
```json
[
  {"role": "user", "content": "Xin chào", "created_at": "2024-12-27 10:00:00"},
  {"role": "assistant", "content": "Chào bạn!", "created_at": "2024-12-27 10:00:05"}
]
```

### Thực thi action

```bash
POST /ai/execute-action
Authorization: Bearer {token}

{
  "action": "create_task",
  "data": {
    "project_id": 1,
    "title": "Task mới",
    "priority": "high"
  }
}
```

**Response:**
```json
{
  "ok": true,
  "task_id": 15
}
```

### Tạo project từ mô tả (AI Generate)

```bash
POST /ai/generate-project
Authorization: Bearer {token}

{
  "description": "Xây dựng website bán hàng online",
  "file_content": null
}
```

**Response:**
```json
{
  "name": "E-Commerce Website",
  "description": "Website bán hàng trực tuyến với đầy đủ tính năng",
  "tasks": [
    {"title": "Thiết kế database", "priority": "high", "estimate_points": 3},
    {"title": "Xây dựng API", "priority": "high", "estimate_points": 5},
    {"title": "Phát triển frontend", "priority": "medium", "estimate_points": 8}
  ]
}
```

---

## 💡 Ví dụ sử dụng thực tế

### Ví dụ 1: Leader tạo tasks

```
Leader: "Tạo 3 tasks cho sprint này: thiết kế UI, code backend, và test"

AI: "Tôi sẽ tạo 3 tasks cho sprint:
     1. 🎨 Thiết kế UI (Priority: High)
     2. ⚙️ Code Backend (Priority: High)  
     3. 🧪 Testing (Priority: Medium)
     
     Bạn có muốn tôi tạo không?"

[Accept] [Cancel]

----> Leader click Accept
----> 3 tasks được tạo trong project
```

### Ví dụ 2: Leader gán task

```
Leader: "Gán task 'Thiết kế UI' cho Minh"

AI: "Tôi sẽ gán task 'Thiết kế UI' cho Minh. Xác nhận?"

[Accept] [Cancel]

----> Leader click Accept
----> Task được gán cho Minh
----> Minh nhận notification
```

### Ví dụ 3: Member hỏi về tasks

```
Member: "Tôi nên làm task nào trước?"

AI: "📊 Dựa trên tasks được giao cho bạn:

     1. ⚡ 'Fix bug login' (Priority: Critical, Deadline: Hôm nay)
        → Nên làm NGAY vì deadline hôm nay
        
     2. 🔴 'Code API users' (Priority: High, Deadline: 3 ngày)
        → Làm sau khi hoàn thành bug fix
        
     3. 🟡 'Viết docs' (Priority: Medium, Deadline: 1 tuần)
        → Có thể làm cuối sprint
        
     💡 Gợi ý: Tập trung vào bug fix trước!"
```

### Ví dụ 4: Member hỏi cách làm

```
Member: "Hướng dẫn tôi làm task 'Thiết kế database'"

AI: "📝 Hướng dẫn chi tiết task 'Thiết kế database':

     1. **Phân tích requirements**
        - Xác định các entities (User, Product, Order...)
        - Vẽ ERD diagram
        
     2. **Thiết kế tables**
        - Tạo schema cho từng table
        - Xác định primary keys, foreign keys
        - Đặt indexes cho các trường hay query
        
     3. **Normalize data**
        - Áp dụng 3NF để tránh redundancy
        
     4. **Document**
        - Viết docs mô tả từng table
        
     ⏱️ Ước lượng: 4-6 giờ
     
     Bạn cần hỏi thêm gì không?"
```

---

## 🔐 Bảo mật

| Tính năng | Mô tả |
|-----------|-------|
| **JWT Authentication** | Mọi request đều cần token hợp lệ |
| **Role-based Access** | AI actions chỉ cho project owner |
| **Project Ownership Check** | Verify user là owner trước khi execute |
| **API Key masking** | API keys được mask trong response |
| **Action Confirmation** | User phải confirm trước khi thực thi |

---

## 🚀 Cài đặt Ollama (AI Local)

### Cài đặt Ollama

```bash
# Linux
curl -fsSL https://ollama.com/install.sh | sh

# Hoặc download từ https://ollama.com
```

### Khởi động và pull model

```bash
# Khởi động Ollama server
ollama serve &

# Pull model qwen2.5:3b (tiếng Việt tốt)
ollama pull qwen2.5:3b

# Test
curl http://localhost:11434/api/tags
```

### Các model khuyên dùng

| Model | RAM cần | Tiếng Việt | Use case |
|-------|---------|------------|----------|
| qwen2.5:3b | 4GB | ⭐⭐⭐⭐ | Tốt nhất cho tiếng Việt |
| qwen2.5:7b | 8GB | ⭐⭐⭐⭐⭐ | Chính xác hơn |
| llama3.1:8b | 8GB | ⭐⭐ | Tiếng Anh tốt |
| mistral:7b | 8GB | ⭐⭐⭐ | Balanced |

---

## 📊 Database Schema liên quan

```sql
-- Lưu cấu hình AI
CREATE TABLE ai_settings (
    id INTEGER PRIMARY KEY,
    provider TEXT DEFAULT 'ollama',   -- ollama, gemini, openai, anthropic
    api_key TEXT,
    model TEXT DEFAULT 'qwen2.5:3b',
    enabled INTEGER DEFAULT 0
);

-- Lưu lịch sử chat
CREATE TABLE ai_chats (
    id INTEGER PRIMARY KEY,
    user_id INTEGER,       -- User chat
    project_id INTEGER,    -- Project context (NULL = general)
    role TEXT,             -- 'user' hoặc 'assistant'
    content TEXT,          -- Nội dung message
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

---

## ❓ FAQ

### Q: AI có thể tự động thực hiện action không cần confirm?
**A:** Không. Mọi action đều cần user click [Accept] để đảm bảo kiểm soát.

### Q: Member có thể dùng AI tạo task được không?
**A:** Không. Member chỉ có thể dùng AI để tư vấn, hỏi đáp. Cần liên hệ Leader để tạo task.

### Q: Lịch sử chat có được lưu không?
**A:** Có. Mỗi cuộc trò chuyện được lưu theo user_id và project_id.

### Q: AI có nhớ context trước đó không?
**A:** AI nhận được context về project hiện tại (tasks, members) nhưng không nhớ chat trước đó trong cùng session.

### Q: Làm sao để AI hoạt động offline?
**A:** Sử dụng Ollama với model local. Không cần internet.

---

*Cập nhật: 27/12/2024 - v7.0*
