"""FastAPI backend for n8n Productivity App with Auth & AI."""
from fastapi import FastAPI, HTTPException, Query, Header, Depends, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from typing import Optional, List, Dict
from datetime import datetime, date, timedelta
from pathlib import Path
import json
import secrets
import httpx
import re
import asyncio

from .db import get_conn, DB_PATH, hash_password


# ============ WEBSOCKET CONNECTION MANAGER ============
class ConnectionManager:
    """Manages WebSocket connections for real-time updates."""
    
    def __init__(self):
        # user_id -> list of WebSocket connections (multiple tabs/devices)
        self.active_connections: Dict[int, List[WebSocket]] = {}
        # project_id -> list of user_ids subscribed to this project
        self.project_subscriptions: Dict[int, set] = {}
    
    async def connect(self, websocket: WebSocket, user_id: int):
        """Accept a new WebSocket connection."""
        await websocket.accept()
        if user_id not in self.active_connections:
            self.active_connections[user_id] = []
        self.active_connections[user_id].append(websocket)
        # Broadcast online status
        await self.broadcast_user_status(user_id, True)
    
    def disconnect(self, websocket: WebSocket, user_id: int):
        """Remove a WebSocket connection."""
        if user_id in self.active_connections:
            if websocket in self.active_connections[user_id]:
                self.active_connections[user_id].remove(websocket)
            if not self.active_connections[user_id]:
                del self.active_connections[user_id]
                # Unsubscribe from all projects
                for project_id in list(self.project_subscriptions.keys()):
                    self.project_subscriptions[project_id].discard(user_id)
    
    def subscribe_to_project(self, user_id: int, project_id: int):
        """Subscribe user to project updates."""
        if project_id not in self.project_subscriptions:
            self.project_subscriptions[project_id] = set()
        self.project_subscriptions[project_id].add(user_id)
    
    def unsubscribe_from_project(self, user_id: int, project_id: int):
        """Unsubscribe user from project updates."""
        if project_id in self.project_subscriptions:
            self.project_subscriptions[project_id].discard(user_id)
    
    async def send_personal_message(self, message: dict, user_id: int):
        """Send message to a specific user (all their connections)."""
        if user_id in self.active_connections:
            dead_connections = []
            for connection in self.active_connections[user_id]:
                try:
                    await connection.send_json(message)
                except Exception:
                    dead_connections.append(connection)
            # Clean up dead connections
            for conn in dead_connections:
                self.active_connections[user_id].remove(conn)
    
    async def broadcast_to_project(self, message: dict, project_id: int, exclude_user_id: int = None):
        """Broadcast message to all users subscribed to a project."""
        if project_id in self.project_subscriptions:
            for user_id in self.project_subscriptions[project_id]:
                if user_id != exclude_user_id:
                    await self.send_personal_message(message, user_id)
    
    async def broadcast_to_users(self, message: dict, user_ids: List[int], exclude_user_id: int = None):
        """Broadcast message to specific users."""
        for user_id in user_ids:
            if user_id != exclude_user_id:
                await self.send_personal_message(message, user_id)
    
    async def broadcast_all(self, message: dict, exclude_user_id: int = None):
        """Broadcast message to all connected users."""
        for user_id in list(self.active_connections.keys()):
            if user_id != exclude_user_id:
                await self.send_personal_message(message, user_id)
    
    async def broadcast_user_status(self, user_id: int, is_online: bool):
        """Broadcast user online/offline status to all users."""
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT name FROM users WHERE id=?", (user_id,))
        user = cur.fetchone()
        conn.close()
        
        if user:
            await self.broadcast_all({
                "type": "user_status",
                "user_id": user_id,
                "user_name": user["name"],
                "is_online": is_online
            }, exclude_user_id=user_id)
    
    def get_online_user_ids(self) -> List[int]:
        """Get list of currently online user IDs."""
        return list(self.active_connections.keys())
    
    def is_user_online(self, user_id: int) -> bool:
        """Check if a user is currently online."""
        return user_id in self.active_connections


# Global connection manager instance
manager = ConnectionManager()

app = FastAPI(title="n8n Productivity App", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

REPORTS_DIR = Path(__file__).parent.parent.parent / "reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

# Simple token store (in production, use Redis or DB)
tokens = {}  # token -> user_id

# ============ ACTIVITY LOG HELPER ============
def log_activity(user_id: int, user_name: str, action: str, entity_type: str, 
                 entity_id: int = None, entity_name: str = None,
                 project_id: int = None, project_name: str = None, details: str = None):
    """Log an activity to the activity_logs table."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO activity_logs (user_id, user_name, project_id, project_name, action, entity_type, entity_id, entity_name, details)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (user_id, user_name, project_id, project_name, action, entity_type, entity_id, entity_name, details))
    conn.commit()
    conn.close()

# ============ SCHEMAS ============

class LoginRequest(BaseModel):
    email: str
    password: str

class UserCreate(BaseModel):
    name: str
    email: str
    password: str
    role: Optional[str] = "member"

class ProjectCreate(BaseModel):
    name: str
    description: Optional[str] = None

class ProjectMemberAdd(BaseModel):
    user_id: int

class TaskCreate(BaseModel):
    project_id: int
    title: str
    description: Optional[str] = None
    status: Optional[str] = "todo"
    priority: Optional[str] = "medium"
    assignee_id: Optional[int] = None
    estimate_points: Optional[float] = None
    deadline: Optional[str] = None  # Format: YYYY-MM-DD or YYYY-MM-DD HH:MM

class TaskStatusUpdate(BaseModel):
    status: str

class TimeEntryCreate(BaseModel):
    task_id: int
    minutes: int
    note: Optional[str] = None

class MessageCreate(BaseModel):
    project_id: int
    receiver_id: Optional[int] = None
    content: str

class AISettingsUpdate(BaseModel):
    provider: str = "gemini"
    api_key: str
    model: str = "gemini-2.0-flash"
    enabled: bool = True

class AIChatRequest(BaseModel):
    message: str
    project_id: Optional[int] = None
    file_content: Optional[str] = None

class AIProjectGenerateRequest(BaseModel):
    description: str
    file_content: Optional[str] = None

class AIValidationRequest(BaseModel):
    provider: str
    api_key: Optional[str] = None
    model: Optional[str] = None
    file_content: Optional[str] = None  # New field for file context



# ============ AUTH HELPERS ============

def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    token = authorization.replace("Bearer ", "")
    user_id = tokens.get(token)
    if not user_id:
        raise HTTPException(401, "Invalid token")
    
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE id=?", (user_id,))
    user = cur.fetchone()
    conn.close()
    if not user:
        raise HTTPException(401, "User not found")
    return dict(user)

def require_role(*roles):
    def checker(user = Depends(get_current_user)):
        if user["role"] not in roles:
            raise HTTPException(403, f"Requires role: {roles}")
        return user
    return checker

def is_project_owner(user_id: int, project_id: int) -> bool:
    """Check if user is the owner (creator) of the project."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT leader_id FROM projects WHERE id=?", (project_id,))
    row = cur.fetchone()
    conn.close()
    return row and row["leader_id"] == user_id

def require_project_owner(project_id: int, user: dict):
    """Raise 403 if user is not the project owner. Admin always allowed."""
    if user["role"] == "admin":
        return True
    if not is_project_owner(user["id"], project_id):
        raise HTTPException(403, "Chỉ người tạo project mới có quyền thực hiện")
    return True

# ============ AUTH ENDPOINTS ============

@app.post("/auth/login")
def login(data: LoginRequest):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE email=? AND password_hash=?", 
                (data.email, hash_password(data.password)))
    user = cur.fetchone()
    conn.close()
    
    if not user:
        raise HTTPException(401, "Invalid credentials")
    
    token = secrets.token_hex(32)
    tokens[token] = user["id"]
    
    return {
        "token": token,
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "role": user["role"]
        }
    }

@app.post("/auth/logout")
def logout(authorization: Optional[str] = Header(None)):
    if authorization and authorization.startswith("Bearer "):
        token = authorization.replace("Bearer ", "")
        tokens.pop(token, None)
    return {"ok": True}

@app.get("/auth/me")
def get_me(user = Depends(get_current_user)):
    return {"id": user["id"], "name": user["name"], "email": user["email"], "role": user["role"]}

# ============ HEALTH ============

@app.get("/health")
def health():
    return {"ok": True}

# ============ N8N API ENDPOINTS ============
# These endpoints are designed for n8n workflows to call

@app.get("/n8n/tasks/upcoming")
def get_upcoming_tasks(days: int = 3):
    """Get tasks with deadlines in the next N days (for n8n reminder workflow)."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT t.*, p.name as project_name, u.name as assignee_name, u.email as assignee_email
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        LEFT JOIN users u ON t.assignee_id = u.id
        WHERE t.deadline IS NOT NULL 
        AND t.status != 'done'
        AND date(t.deadline) BETWEEN date('now') AND date('now', '+' || ? || ' days')
        ORDER BY t.deadline ASC
    """, (days,))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/n8n/tasks/overdue")
def get_overdue_tasks():
    """Get overdue tasks (deadline passed but not done)."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT t.*, p.name as project_name, u.name as assignee_name, u.email as assignee_email,
               julianday('now', 'localtime') - julianday(t.deadline) as days_overdue
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        LEFT JOIN users u ON t.assignee_id = u.id
        WHERE t.deadline IS NOT NULL 
        AND t.status != 'done'
        AND datetime(t.deadline) < datetime('now', 'localtime')
        ORDER BY t.deadline ASC
    """)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/n8n/tasks/overdue-critical")
def get_critical_overdue_tasks():
    """Get tasks overdue by more than 12 hours (for escalation to admin)."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT t.*, p.name as project_name, u.name as assignee_name, u.email as assignee_email,
               l.name as leader_name, l.email as leader_email,
               (julianday('now', 'localtime') - julianday(t.deadline)) * 24 as hours_overdue
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        LEFT JOIN users u ON t.assignee_id = u.id
        LEFT JOIN users l ON p.leader_id = l.id
        WHERE t.deadline IS NOT NULL 
        AND t.status != 'done'
        AND (julianday('now', 'localtime') - julianday(t.deadline)) * 24 >= 12
        ORDER BY hours_overdue DESC
    """)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/n8n/tasks/just-expired") 
def get_just_expired_tasks():
    """Get tasks that just expired (0-4 hours overdue) for immediate email alert."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT t.*, p.name as project_name, u.name as assignee_name, u.email as assignee_email,
               l.name as leader_name, l.email as leader_email,
               (julianday('now', 'localtime') - julianday(t.deadline)) * 24 as hours_overdue
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        LEFT JOIN users u ON t.assignee_id = u.id
        LEFT JOIN users l ON p.leader_id = l.id
        WHERE t.deadline IS NOT NULL 
        AND t.status != 'done'
        AND (julianday('now', 'localtime') - julianday(t.deadline)) * 24 BETWEEN 0 AND 4
        ORDER BY t.deadline ASC
    """)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/n8n/tasks/deadline-soon")
def get_tasks_deadline_soon():
    """Get tasks with deadline in next 4-8 hours (UTC+7)."""
    conn = get_conn()
    cur = conn.cursor()
    # Get tasks with deadline between now+4h and now+8h
    cur.execute("""
        SELECT t.*, p.name as project_name, u.name as assignee_name, u.email as assignee_email,
               (julianday(t.deadline) - julianday('now', 'localtime')) * 24 as hours_left
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        LEFT JOIN users u ON t.assignee_id = u.id
        WHERE t.deadline IS NOT NULL 
        AND t.status != 'done'
        AND (julianday(t.deadline) - julianday('now', 'localtime')) * 24 BETWEEN 0 AND 8
        ORDER BY t.deadline ASC
    """)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/n8n/reports/daily")
def get_daily_report():
    """Get daily report data for all active projects (for n8n daily report workflow)."""
    conn = get_conn()
    cur = conn.cursor()
    
    # Get all active projects with their stats
    cur.execute("""
        SELECT p.id, p.name, p.leader_id, u.name as leader_name, u.email as leader_email,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status = 'todo') as todo_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status = 'doing') as doing_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status = 'done') as done_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status != 'done' AND deadline IS NOT NULL AND date(deadline) < date('now')) as overdue_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status != 'done' AND deadline IS NOT NULL AND date(deadline) BETWEEN date('now') AND date('now', '+3 days')) as upcoming_count
        FROM projects p
        LEFT JOIN users u ON p.leader_id = u.id
        WHERE p.status = 'active' OR p.status IS NULL
    """)
    projects = [dict(r) for r in cur.fetchall()]
    
    # Get tasks completed today
    cur.execute("""
        SELECT t.*, p.name as project_name
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        WHERE date(t.done_at) = date('now')
    """)
    completed_today = [dict(r) for r in cur.fetchall()]
    
    # Get tasks created today
    cur.execute("""
        SELECT t.*, p.name as project_name, u.name as assignee_name
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        LEFT JOIN users u ON t.assignee_id = u.id
        WHERE date(t.created_at) = date('now')
    """)
    created_today = [dict(r) for r in cur.fetchall()]
    
    conn.close()
    
    return {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "projects": projects,
        "completed_today": completed_today,
        "created_today": created_today,
        "summary": {
            "total_projects": len(projects),
            "total_completed_today": len(completed_today),
            "total_created_today": len(created_today)
        }
    }

@app.get("/n8n/users/with-tasks")
def get_users_with_tasks():
    """Get all users with their pending task counts (for n8n to send personalized emails)."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT u.id, u.name, u.email, u.role,
               (SELECT COUNT(*) FROM tasks WHERE assignee_id = u.id AND status = 'todo') as todo_count,
               (SELECT COUNT(*) FROM tasks WHERE assignee_id = u.id AND status = 'doing') as doing_count,
               (SELECT COUNT(*) FROM tasks WHERE assignee_id = u.id AND status != 'done' AND deadline IS NOT NULL AND date(deadline) < date('now')) as overdue_count
        FROM users u
        WHERE u.role != 'admin'
    """)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/n8n/webhook/notify")
def n8n_webhook_notify(data: dict):
    """Webhook endpoint for n8n to call back (e.g., log notifications sent)."""
    # Log the notification
    log_activity(
        user_id=1, 
        user_name="n8n System",
        action="notification_sent",
        entity_type="system",
        entity_id=0,
        entity_name="n8n",
        details=json.dumps(data, ensure_ascii=False) if data else None
    )
    return {"ok": True, "message": "Notification logged"}

# ============ USERS (Admin only) ============

@app.post("/users")
def create_user(data: UserCreate, admin = Depends(require_role("admin"))):
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                    (data.name, data.email, hash_password(data.password), data.role))
        conn.commit()
        user_id = cur.lastrowid
    except Exception as e:
        conn.close()
        raise HTTPException(400, str(e))
    cur.execute("SELECT id, name, email, role, created_at FROM users WHERE id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    
    # Log activity
    log_activity(admin["id"], admin["name"], "create", "user", user_id, data.name, 
                 details=f"Tạo user mới: {data.name} ({data.email}) - Role: {data.role}")
    
    return dict(row)

@app.get("/users")
def list_users(user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, name, email, role, created_at FROM users ORDER BY name")
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.delete("/users/{user_id}")
def delete_user(user_id: int, admin = Depends(require_role("admin"))):
    conn = get_conn()
    cur = conn.cursor()
    # Get user name before delete
    cur.execute("SELECT name, email FROM users WHERE id=?", (user_id,))
    user_row = cur.fetchone()
    user_name = user_row["name"] if user_row else "Unknown"
    
    cur.execute("DELETE FROM users WHERE id=? AND role != 'admin'", (user_id,))
    conn.commit()
    conn.close()
    
    # Log activity
    log_activity(admin["id"], admin["name"], "delete", "user", user_id, user_name,
                 details=f"Xóa user: {user_name}")
    
    return {"ok": True}

# ============ PROJECTS ============

@app.post("/projects")
def create_project(data: ProjectCreate, user = Depends(require_role("admin", "leader"))):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO projects (name, description, leader_id) VALUES (?, ?, ?)",
                (data.name, data.description, user["id"]))
    conn.commit()
    pid = cur.lastrowid
    # Auto add creator as LEADER member (cannot be removed)
    cur.execute("INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, 'leader')",
                (pid, user["id"]))
    conn.commit()
    cur.execute("SELECT * FROM projects WHERE id=?", (pid,))
    row = cur.fetchone()
    conn.close()
    
    # Log activity
    log_activity(user["id"], user["name"], "create", "project", pid, data.name,
                 project_id=pid, project_name=data.name,
                 details=f"Tạo project mới: {data.name}")
    
    return dict(row)

@app.get("/projects")
def list_projects(status: str = "active", search: Optional[str] = None, user = Depends(get_current_user)):
    """Lấy danh sách projects, filter theo status và search text."""
    conn = get_conn()
    cur = conn.cursor()
    
    query = "SELECT p.* FROM projects p"
    params = []
    
    # Base filter based on user role
    if user["role"] != "admin":
        query += " JOIN project_members pm ON pm.project_id = p.id WHERE pm.user_id = ?"
        params.append(user["id"])
    else:
        query += " WHERE 1=1"
        
    # Status filter
    if status == "active":
        query += " AND (p.status IS NULL OR p.status = 'active')"
    elif status == "completed":
        query += " AND p.status = 'completed'"
        
    # Search filter
    if search:
        query += " AND (p.name LIKE ? OR p.description LIKE ?)"
        search_term = f"%{search}%"
        params.extend([search_term, search_term])
        
    query += " ORDER BY p.created_at DESC"
    
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()
    
    # Add is_owner flag to each project
    projects = []
    for r in rows:
        p = dict(r)
        p["is_owner"] = (user["role"] == "admin" or p["leader_id"] == user["id"])
        projects.append(p)
    
    return projects

@app.get("/projects/{project_id}")
def get_project(project_id: int, user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM projects WHERE id=?", (project_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Project not found")
    project = dict(row)
    
    # Check if current user is the project owner
    project["is_owner"] = (user["role"] == "admin" or project["leader_id"] == user["id"])
    
    # Get members
    cur.execute("""
        SELECT u.id, u.name, u.email, u.role, pm.role as project_role FROM users u
        JOIN project_members pm ON pm.user_id = u.id
        WHERE pm.project_id = ?
    """, (project_id,))
    project["members"] = [dict(r) for r in cur.fetchall()]
    
    # Get task stats
    cur.execute("SELECT status, COUNT(*) as cnt FROM tasks WHERE project_id=? GROUP BY status", (project_id,))
    project["task_stats"] = {r["status"]: r["cnt"] for r in cur.fetchall()}
    
    conn.close()
    return project

@app.post("/projects/{project_id}/members")
def add_project_member(project_id: int, data: ProjectMemberAdd, user = Depends(get_current_user)):
    # Only project owner or admin can add members
    require_project_owner(project_id, user)
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get project name and member name for logging
    cur.execute("SELECT name FROM projects WHERE id=?", (project_id,))
    proj = cur.fetchone()
    project_name = proj["name"] if proj else "Unknown"
    
    cur.execute("SELECT name FROM users WHERE id=?", (data.user_id,))
    member = cur.fetchone()
    member_name = member["name"] if member else "Unknown"
    
    try:
        cur.execute("INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, 'member')",
                    (project_id, data.user_id))
        conn.commit()
    except Exception as e:
        conn.close()
        raise HTTPException(400, str(e))
    conn.close()
    
    # Log activity
    log_activity(user["id"], user["name"], "add_member", "project", project_id, project_name,
                 project_id=project_id, project_name=project_name,
                 details=f"Thêm thành viên '{member_name}' vào project '{project_name}'")
    
    return {"ok": True}

@app.delete("/projects/{project_id}/members/{member_id}")
def remove_project_member(project_id: int, member_id: int, user = Depends(get_current_user)):
    """Remove a member from project. Only project owner can do this."""
    # Only project owner or admin can remove members
    require_project_owner(project_id, user)
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get project info
    cur.execute("SELECT name, leader_id FROM projects WHERE id=?", (project_id,))
    proj = cur.fetchone()
    if not proj:
        conn.close()
        raise HTTPException(404, "Project not found")
    
    # Cannot remove the project owner
    if proj["leader_id"] == member_id:
        conn.close()
        raise HTTPException(400, "Không thể xóa người tạo project")
    
    # Get member name for logging
    cur.execute("SELECT name FROM users WHERE id=?", (member_id,))
    member = cur.fetchone()
    member_name = member["name"] if member else "Unknown"
    
    cur.execute("DELETE FROM project_members WHERE project_id=? AND user_id=?", (project_id, member_id))
    conn.commit()
    conn.close()
    
    # Log activity
    log_activity(user["id"], user["name"], "remove_member", "project", project_id, proj["name"],
                 project_id=project_id, project_name=proj["name"],
                 details=f"Xóa thành viên '{member_name}' khỏi project '{proj['name']}'")
    
    return {"ok": True}

@app.get("/projects/{project_id}/members")
def get_project_members(project_id: int, user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT u.id, u.name, u.email, u.role FROM users u
        JOIN project_members pm ON pm.user_id = u.id
        WHERE pm.project_id = ?
    """, (project_id,))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.patch("/projects/{project_id}/complete")
def complete_project(project_id: int, user = Depends(get_current_user)):
    """Đánh dấu project hoàn thành (archive). Only owner can do this."""
    # Only project owner or admin
    require_project_owner(project_id, user)
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get project name for logging
    cur.execute("SELECT name FROM projects WHERE id=?", (project_id,))
    proj = cur.fetchone()
    project_name = proj["name"] if proj else "Unknown"
    
    cur.execute("UPDATE projects SET status='completed', completed_at=datetime('now','localtime') WHERE id=?", (project_id,))
    conn.commit()
    cur.execute("SELECT * FROM projects WHERE id=?", (project_id,))
    row = cur.fetchone()
    conn.close()
    
    # Log activity
    log_activity(user["id"], user["name"], "complete", "project", project_id, project_name,
                 project_id=project_id, project_name=project_name,
                 details=f"Đánh dấu project '{project_name}' là hoàn thành")
    
    return dict(row) if row else {"ok": True}

@app.patch("/projects/{project_id}/reopen")
def reopen_project(project_id: int, user = Depends(get_current_user)):
    """Mở lại project đã hoàn thành. Only owner can do this."""
    # Only project owner or admin
    require_project_owner(project_id, user)
    
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE projects SET status='active', completed_at=NULL WHERE id=?", (project_id,))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.delete("/projects/{project_id}")
def delete_project(project_id: int, user = Depends(get_current_user)):
    """Xóa project và tất cả dữ liệu liên quan. Only owner can do this."""
    # Only project owner or admin
    require_project_owner(project_id, user)
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get project name for logging
    cur.execute("SELECT name FROM projects WHERE id=?", (project_id,))
    proj = cur.fetchone()
    project_name = proj["name"] if proj else "Unknown"
    
    # Delete related data
    cur.execute("DELETE FROM time_entries WHERE task_id IN (SELECT id FROM tasks WHERE project_id=?)", (project_id,))
    cur.execute("DELETE FROM tasks WHERE project_id=?", (project_id,))
    cur.execute("DELETE FROM messages WHERE project_id=?", (project_id,))
    cur.execute("DELETE FROM project_members WHERE project_id=?", (project_id,))
    cur.execute("DELETE FROM snapshots WHERE project_id=?", (project_id,))
    cur.execute("DELETE FROM ai_chats WHERE project_id=?", (project_id,))
    cur.execute("DELETE FROM projects WHERE id=?", (project_id,))
    conn.commit()
    conn.close()
    
    # Log activity (project_id will be null since project is deleted)
    log_activity(user["id"], user["name"], "delete", "project", project_id, project_name,
                 details=f"Xóa project '{project_name}' và tất cả dữ liệu liên quan")
    
    return {"ok": True, "deleted": project_id}

@app.get("/projects/history/completed")
def get_completed_projects(user = Depends(get_current_user)):
    """Lấy danh sách projects đã hoàn thành"""
    conn = get_conn()
    cur = conn.cursor()
    if user["role"] == "admin":
        cur.execute("SELECT * FROM projects WHERE status='completed' ORDER BY completed_at DESC")
    else:
        cur.execute("""
            SELECT p.* FROM projects p
            JOIN project_members pm ON pm.project_id = p.id
            WHERE pm.user_id = ? AND p.status='completed'
            ORDER BY p.completed_at DESC
        """, (user["id"],))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ============ TASKS ============

@app.post("/tasks")
async def create_task(data: TaskCreate, user = Depends(get_current_user)):
    # Only project owner or admin can create tasks
    require_project_owner(data.project_id, user)
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get project name for logging
    cur.execute("SELECT name FROM projects WHERE id=?", (data.project_id,))
    proj = cur.fetchone()
    project_name = proj["name"] if proj else "Unknown"
    
    # Validate assignee is project member if provided
    assignee_name = None
    if data.assignee_id:
        cur.execute("SELECT id FROM project_members WHERE project_id=? AND user_id=?", 
                    (data.project_id, data.assignee_id))
        if not cur.fetchone():
            conn.close()
            raise HTTPException(400, "Assignee must be a project member")
        cur.execute("SELECT name FROM users WHERE id=?", (data.assignee_id,))
        assignee = cur.fetchone()
        assignee_name = assignee["name"] if assignee else None
    
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if data.status == "doing" else None
    done_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if data.status == "done" else None
    
    cur.execute("""
        INSERT INTO tasks (project_id, assignee_id, title, description, status, priority, estimate_points, deadline, started_at, done_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (data.project_id, data.assignee_id, data.title, data.description, data.status, data.priority, data.estimate_points, data.deadline, started_at, done_at))
    conn.commit()
    tid = cur.lastrowid
    cur.execute("SELECT * FROM tasks WHERE id=?", (tid,))
    row = cur.fetchone()
    conn.close()
    
    task_dict = dict(row)
    task_dict["assignee_name"] = assignee_name
    task_dict["project_name"] = project_name
    
    # Log activity
    details = f"Tạo task mới: {data.title}"
    if assignee_name:
        details += f" - Gán cho: {assignee_name}"
    log_activity(user["id"], user["name"], "create", "task", tid, data.title,
                 project_id=data.project_id, project_name=project_name, details=details)
    
    # Broadcast task created event via WebSocket
    await broadcast_task_event("created", task_dict, data.project_id, user["id"])
    
    # Send notification to assignee if assigned
    if data.assignee_id and data.assignee_id != user["id"]:
        await broadcast_notification(data.assignee_id, {
            "type": "task_assigned",
            "title": f"📋 Task mới được gán cho bạn",
            "message": f"{user['name']} đã gán task '{data.title}' cho bạn",
            "task_id": tid,
            "project_id": data.project_id
        })
    
    return task_dict

@app.get("/tasks")
def list_tasks(project_id: Optional[int] = None, active_only: bool = True, 
               my_tasks_only: bool = False, search: Optional[str] = None, 
               user = Depends(get_current_user)):
    """
    Get tasks list.
    - project_id: filter by project
    - active_only: only show tasks from active projects (default True)
    - my_tasks_only: only show tasks assigned to current user (for dashboard)
    - search: filter by title or description
    """
    conn = get_conn()
    cur = conn.cursor()
    
    query = """
        SELECT t.*, p.name as project_name, u.name as assignee_name 
        FROM tasks t
        JOIN projects p ON t.project_id = p.id
        LEFT JOIN users u ON t.assignee_id = u.id
        WHERE 1=1
    """
    params = []
    
    # Filter for active projects only (unless specific project_id given)
    if active_only and not project_id:
        query += " AND (p.status IS NULL OR p.status = 'active')"

    # Project filter
    if project_id:
        query += " AND t.project_id = ?"
        params.append(project_id)
        
    # User Assignment filter
    if my_tasks_only:
        query += " AND t.assignee_id = ?"
        params.append(user["id"])
        
    # User permission check (if not admin)
    if user["role"] != "admin":
        if project_id:
             # Check if member of this project
            cur.execute("SELECT 1 FROM project_members WHERE project_id=? AND user_id=?", (project_id, user["id"]))
            if not cur.fetchone():
                conn.close()
                raise HTTPException(403, "Bạn không phải thành viên của project này")
        else:
            # Can only see tasks in projects they are members of
            query += """ AND t.project_id IN (
                SELECT project_id FROM project_members WHERE user_id = ?
            )"""
            params.append(user["id"])

    # Search filter
    if search:
        query += " AND (t.title LIKE ? OR t.description LIKE ?)"
        search_term = f"%{search}%"
        params.extend([search_term, search_term])
        
    query += " ORDER BY t.priority DESC, t.deadline ASC"
    
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()
    
    # Process rows to add extra fields if needed
    tasks = [dict(r) for r in rows]
    return tasks

@app.put("/tasks/{task_id}")
async def update_task(task_id: int, data: dict, user = Depends(get_current_user)):
    """Only project owner can update tasks (assign, priority, etc.)."""
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT t.*, p.name as project_name, p.leader_id FROM tasks t JOIN projects p ON t.project_id = p.id WHERE t.id=?", (task_id,))
    task = cur.fetchone()
    if not task:
        conn.close()
        raise HTTPException(404, "Task not found")
    
    # Only project owner or admin can update tasks
    if user["role"] != "admin" and task["leader_id"] != user["id"]:
        conn.close()
        raise HTTPException(403, "Chỉ người tạo project mới có quyền cập nhật task")
    
    task_dict = dict(task)
    old_assignee_id = task_dict["assignee_id"]
    changes = []
    new_assignee_id = None
    new_assignee_name = None
    
    # Build update query
    updates = []
    params = []
    
    if "title" in data and data["title"] != task_dict["title"]:
        updates.append("title=?")
        params.append(data["title"])
        changes.append(f"Đổi tiêu đề: '{task_dict['title']}' → '{data['title']}'")
    if "description" in data:
        updates.append("description=?")
        params.append(data["description"])
    if "assignee_id" in data and data["assignee_id"] != task_dict["assignee_id"]:
        updates.append("assignee_id=?")
        params.append(data["assignee_id"])
        new_assignee_id = data["assignee_id"]
        # Get assignee name
        if data["assignee_id"]:
            cur.execute("SELECT name FROM users WHERE id=?", (data["assignee_id"],))
            a = cur.fetchone()
            new_assignee_name = a['name'] if a else 'Unknown'
            changes.append(f"Gán cho: {new_assignee_name}")
        else:
            changes.append("Bỏ gán người làm")
    if "priority" in data and data["priority"] != task_dict["priority"]:
        updates.append("priority=?")
        params.append(data["priority"])
        changes.append(f"Đổi priority: {task_dict['priority']} → {data['priority']}")
    if "status" in data and data["status"] != task_dict["status"]:
        updates.append("status=?")
        params.append(data["status"])
        changes.append(f"Đổi status: {task_dict['status']} → {data['status']}")
    if "estimate_points" in data:
        updates.append("estimate_points=?")
        params.append(data["estimate_points"])
    if "deadline" in data:
        updates.append("deadline=?")
        params.append(data["deadline"] if data["deadline"] else None)
        old_deadline = task_dict.get("deadline")
        new_deadline = data["deadline"]
        if old_deadline != new_deadline:
            changes.append(f"Đổi deadline: {old_deadline or 'None'} → {new_deadline or 'None'}")
    
    if updates:
        params.append(task_id)
        cur.execute(f"UPDATE tasks SET {', '.join(updates)} WHERE id=?", params)
        conn.commit()
    
    cur.execute("SELECT t.*, u.name as assignee_name FROM tasks t LEFT JOIN users u ON t.assignee_id = u.id WHERE t.id=?", (task_id,))
    row = cur.fetchone()
    conn.close()
    
    updated_task = dict(row)
    updated_task["project_name"] = task_dict["project_name"]
    
    # Log activity
    if changes:
        log_activity(user["id"], user["name"], "update", "task", task_id, task_dict["title"],
                     project_id=task_dict["project_id"], project_name=task_dict["project_name"],
                     details=f"Cập nhật task '{task_dict['title']}': " + "; ".join(changes))
    
    # Broadcast task updated event via WebSocket
    await broadcast_task_event("updated", updated_task, task_dict["project_id"], user["id"])
    
    # Send notification to new assignee if changed
    if new_assignee_id and new_assignee_id != old_assignee_id and new_assignee_id != user["id"]:
        await broadcast_notification(new_assignee_id, {
            "type": "task_assigned",
            "title": f"📋 Task được gán cho bạn",
            "message": f"{user['name']} đã gán task '{task_dict['title']}' cho bạn",
            "task_id": task_id,
            "project_id": task_dict["project_id"]
        })
    
    return updated_task

@app.patch("/tasks/{task_id}/status")
async def update_task_status(task_id: int, data: TaskStatusUpdate, user = Depends(get_current_user)):
    """Members can only update status of their assigned tasks."""
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT t.*, p.name as project_name FROM tasks t JOIN projects p ON t.project_id = p.id WHERE t.id=?", (task_id,))
    task = cur.fetchone()
    if not task:
        conn.close()
        raise HTTPException(404, "Task not found")
    
    task_dict = dict(task)
    old_status = task_dict["status"]
    
    # Members can only update their own tasks
    if user["role"] == "member" and task["assignee_id"] != user["id"]:
        conn.close()
        raise HTTPException(403, "Can only update your own tasks")
    
    updates = ["status=?"]
    params = [data.status]
    
    if data.status == "doing" and not task["started_at"]:
        updates.append("started_at=?")
        params.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    if data.status == "done" and not task["done_at"]:
        updates.append("done_at=?")
        params.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    
    params.append(task_id)
    cur.execute(f"UPDATE tasks SET {', '.join(updates)} WHERE id=?", params)
    conn.commit()
    
    cur.execute("SELECT t.*, u.name as assignee_name FROM tasks t LEFT JOIN users u ON t.assignee_id = u.id WHERE t.id=?", (task_id,))
    row = cur.fetchone()
    conn.close()
    
    updated_task = dict(row)
    updated_task["project_name"] = task_dict["project_name"]
    
    # Log activity
    if old_status != data.status:
        log_activity(user["id"], user["name"], "update_status", "task", task_id, task_dict["title"],
                     project_id=task_dict["project_id"], project_name=task_dict["project_name"],
                     details=f"Cập nhật trạng thái task '{task_dict['title']}': {old_status} → {data.status}")
    
    # Broadcast task status changed event via WebSocket
    await broadcast_task_event("status_changed", updated_task, task_dict["project_id"], user["id"])
    
    return updated_task

@app.delete("/tasks/{task_id}")
async def delete_task(task_id: int, user = Depends(get_current_user)):
    """Delete a task. Only project owner or admin can delete."""
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT t.*, p.name as project_name, p.leader_id FROM tasks t JOIN projects p ON t.project_id = p.id WHERE t.id=?", (task_id,))
    task = cur.fetchone()
    if not task:
        conn.close()
        raise HTTPException(404, "Task not found")
    
    task_dict = dict(task)
    
    # Only project owner or admin can delete
    if user["role"] != "admin" and task["leader_id"] != user["id"]:
        conn.close()
        raise HTTPException(403, "Chỉ người tạo project mới có quyền xóa task")
    
    # Delete related data
    cur.execute("DELETE FROM time_entries WHERE task_id=?", (task_id,))
    cur.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    conn.commit()
    conn.close()
    
    # Log activity
    log_activity(user["id"], user["name"], "delete_task", "task", task_id, task_dict["title"],
                 project_id=task_dict["project_id"], project_name=task_dict["project_name"],
                 details=f"Xóa task '{task_dict['title']}' khỏi project '{task_dict['project_name']}'")
    
    # Broadcast task deleted event via WebSocket
    await broadcast_task_event("deleted", {"id": task_id, "title": task_dict["title"]}, task_dict["project_id"], user["id"])
    
    return {"ok": True}

# ============ MESSAGES ============

@app.post("/messages")
async def send_message(data: MessageCreate, user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO messages (project_id, sender_id, receiver_id, content) VALUES (?, ?, ?, ?)",
                (data.project_id, user["id"], data.receiver_id, data.content))
    conn.commit()
    mid = cur.lastrowid
    cur.execute("SELECT m.*, u.name as sender_name FROM messages m JOIN users u ON m.sender_id = u.id WHERE m.id=?", (mid,))
    row = cur.fetchone()
    conn.close()
    
    message_dict = dict(row)
    
    # Broadcast project message via WebSocket
    await broadcast_project_message(data.project_id, message_dict, user["id"])
    
    return message_dict

@app.get("/messages")
def get_messages(project_id: int, user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT m.*, s.name as sender_name, r.name as receiver_name
        FROM messages m
        LEFT JOIN users s ON m.sender_id = s.id
        LEFT JOIN users r ON m.receiver_id = r.id
        WHERE m.project_id = ? AND (m.sender_id = ? OR m.receiver_id = ? OR m.receiver_id IS NULL)
        ORDER BY m.created_at DESC
    """, (project_id, user["id"], user["id"]))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ============ NOTIFICATIONS ============

@app.get("/notifications")
def get_notifications(user = Depends(get_current_user)):
    """Get user's notifications."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT * FROM notifications 
        WHERE user_id = ? 
        ORDER BY created_at DESC 
        LIMIT 50
    """, (user["id"],))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/notifications/unread-count")
def get_unread_count(user = Depends(get_current_user)):
    """Get count of unread notifications."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) as cnt FROM notifications WHERE user_id = ? AND is_read = 0", (user["id"],))
    count = cur.fetchone()["cnt"]
    conn.close()
    return {"count": count}

@app.patch("/notifications/{notif_id}/read")
def mark_notification_read(notif_id: int, user = Depends(get_current_user)):
    """Mark a notification as read."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (notif_id, user["id"]))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.patch("/notifications/read-all")
def mark_all_read(user = Depends(get_current_user)):
    """Mark all notifications as read."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user["id"],))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.post("/notifications/send")
async def send_notification_endpoint(data: dict, authorization: str = Header(None)):
    """Send a notification to a user (for leaders or n8n to notify members)."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO notifications (user_id, type, title, message, related_id)
        VALUES (?, ?, ?, ?, ?)
    """, (data["user_id"], data.get("type", "reminder"), data["title"], data.get("message"), data.get("related_id")))
    conn.commit()
    notif_id = cur.lastrowid
    cur.execute("SELECT * FROM notifications WHERE id=?", (notif_id,))
    notif = cur.fetchone()
    conn.close()
    
    # Broadcast notification via WebSocket
    await broadcast_notification(data["user_id"], dict(notif))
    
    return {"ok": True}

# ============ DIRECT MESSAGES ============

@app.get("/dm/conversations")
def get_conversations(user = Depends(get_current_user)):
    """Get list of users with conversations."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT 
            CASE WHEN sender_id = ? THEN receiver_id ELSE sender_id END as other_user_id
        FROM direct_messages 
        WHERE sender_id = ? OR receiver_id = ?
    """, (user["id"], user["id"], user["id"]))
    user_ids = [r["other_user_id"] for r in cur.fetchall()]
    
    if not user_ids:
        conn.close()
        return []
    
    # Get user info and last message
    conversations = []
    for uid in user_ids:
        cur.execute("SELECT id, name, email, role FROM users WHERE id = ?", (uid,))
        u = cur.fetchone()
        if u:
            cur.execute("""
                SELECT content, created_at, sender_id FROM direct_messages 
                WHERE (sender_id = ? AND receiver_id = ?) OR (sender_id = ? AND receiver_id = ?)
                ORDER BY created_at DESC LIMIT 1
            """, (user["id"], uid, uid, user["id"]))
            last_msg = cur.fetchone()
            
            cur.execute("""
                SELECT COUNT(*) as cnt FROM direct_messages 
                WHERE sender_id = ? AND receiver_id = ? AND is_read = 0
            """, (uid, user["id"]))
            unread = cur.fetchone()["cnt"]
            
            # Check online status
            cur.execute("SELECT is_online, last_seen FROM user_status WHERE user_id = ?", (uid,))
            status = cur.fetchone()
            
            conversations.append({
                "user": dict(u),
                "last_message": dict(last_msg) if last_msg else None,
                "unread_count": unread,
                "is_online": status["is_online"] if status else 0,
                "last_seen": status["last_seen"] if status else None
            })
    
    conn.close()
    return sorted(conversations, key=lambda x: x["last_message"]["created_at"] if x["last_message"] else "", reverse=True)

@app.get("/dm/{other_user_id}")
def get_dm_messages(other_user_id: int, user = Depends(get_current_user)):
    """Get direct messages with a specific user."""
    conn = get_conn()
    cur = conn.cursor()
    
    # Mark messages as read
    cur.execute("""
        UPDATE direct_messages SET is_read = 1 
        WHERE sender_id = ? AND receiver_id = ?
    """, (other_user_id, user["id"]))
    conn.commit()
    
    # Get messages
    cur.execute("""
        SELECT dm.*, u.name as sender_name FROM direct_messages dm
        JOIN users u ON dm.sender_id = u.id
        WHERE (dm.sender_id = ? AND dm.receiver_id = ?) OR (dm.sender_id = ? AND dm.receiver_id = ?)
        ORDER BY dm.created_at ASC
        LIMIT 100
    """, (user["id"], other_user_id, other_user_id, user["id"]))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/dm/{other_user_id}")
async def send_dm(other_user_id: int, data: dict, user = Depends(get_current_user)):
    """Send a direct message."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO direct_messages (sender_id, receiver_id, content)
        VALUES (?, ?, ?)
    """, (user["id"], other_user_id, data["content"]))
    conn.commit()
    msg_id = cur.lastrowid
    cur.execute("SELECT dm.*, u.name as sender_name FROM direct_messages dm JOIN users u ON dm.sender_id = u.id WHERE dm.id = ?", (msg_id,))
    row = cur.fetchone()
    conn.close()
    
    message_dict = dict(row)
    
    # Broadcast DM via WebSocket
    await broadcast_dm(user["id"], other_user_id, message_dict)
    
    return message_dict

@app.get("/dm/unread-count")
def get_dm_unread_count(user = Depends(get_current_user)):
    """Get total unread DM count."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) as cnt FROM direct_messages WHERE receiver_id = ? AND is_read = 0", (user["id"],))
    count = cur.fetchone()["cnt"]
    conn.close()
    return {"count": count}

# ============ USER STATUS ============

@app.post("/status/online")
def set_online(user = Depends(get_current_user)):
    """Set user as online."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT OR REPLACE INTO user_status (user_id, is_online, last_seen)
        VALUES (?, 1, datetime('now','localtime'))
    """, (user["id"],))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.post("/status/offline")
def set_offline(user = Depends(get_current_user)):
    """Set user as offline."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT OR REPLACE INTO user_status (user_id, is_online, last_seen)
        VALUES (?, 0, datetime('now','localtime'))
    """, (user["id"],))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/users/online")
def get_online_users(user = Depends(get_current_user)):
    """Get list of online users."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT u.id, u.name, u.email, u.role, us.last_seen
        FROM users u
        JOIN user_status us ON u.id = us.user_id
        WHERE us.is_online = 1 AND u.id != ?
    """, (user["id"],))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/users/all-status")
def get_all_users_status(user = Depends(get_current_user)):
    """Get all users with their online status."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT u.id, u.name, u.email, u.role, 
               COALESCE(us.is_online, 0) as is_online,
               us.last_seen
        FROM users u
        LEFT JOIN user_status us ON u.id = us.user_id
        WHERE u.id != ? AND u.role != 'admin'
        ORDER BY us.is_online DESC, u.name ASC
    """, (user["id"],))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ============ ADMIN REPORTS ============

@app.get("/admin/report/summary")
def get_admin_summary_report(admin = Depends(require_role("admin"))):
    """Get summary report for admin - all projects overview."""
    conn = get_conn()
    cur = conn.cursor()
    
    # Get all projects with their stats
    cur.execute("""
        SELECT p.id, p.name, p.status, p.created_at,
               u.name as leader_name, u.email as leader_email,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status = 'todo') as todo_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status = 'doing') as doing_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status = 'done') as done_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id) as total_tasks,
               (SELECT COUNT(*) FROM project_members WHERE project_id = p.id) as member_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND status != 'done' AND deadline IS NOT NULL AND date(deadline) < date('now')) as overdue_count
        FROM projects p
        LEFT JOIN users u ON p.leader_id = u.id
        ORDER BY p.created_at DESC
    """)
    projects = [dict(r) for r in cur.fetchall()]
    
    # Get overall stats
    cur.execute("SELECT COUNT(*) as cnt FROM users WHERE role != 'admin'")
    total_users = cur.fetchone()["cnt"]
    
    cur.execute("SELECT COUNT(*) as cnt FROM projects")
    total_projects = cur.fetchone()["cnt"]
    
    cur.execute("SELECT COUNT(*) as cnt FROM tasks")
    total_tasks = cur.fetchone()["cnt"]
    
    cur.execute("SELECT status, COUNT(*) as cnt FROM tasks GROUP BY status")
    task_stats = {r["status"]: r["cnt"] for r in cur.fetchall()}
    
    conn.close()
    
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "total_users": total_users,
            "total_projects": total_projects,
            "total_tasks": total_tasks,
            "task_stats": task_stats
        },
        "projects": projects
    }

# ============ TIME ENTRIES ============

@app.post("/time-entries")
def create_time_entry(data: TimeEntryCreate, user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO time_entries (task_id, user_id, minutes, note) VALUES (?, ?, ?, ?)",
                (data.task_id, user["id"], data.minutes, data.note))
    conn.commit()
    tid = cur.lastrowid
    cur.execute("SELECT * FROM time_entries WHERE id=?", (tid,))
    row = cur.fetchone()
    conn.close()
    return dict(row)

@app.get("/time-entries")
def list_time_entries(task_id: Optional[int] = None, user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    query = "SELECT * FROM time_entries WHERE user_id = ?"
    params = [user["id"]]
    if task_id:
        query += " AND task_id=?"
        params.append(task_id)
    query += " ORDER BY entry_date DESC"
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ============ SNAPSHOTS ============

@app.post("/snapshots/generate")
def generate_snapshots(project_id: Optional[int] = None, user = Depends(require_role("admin", "leader"))):
    conn = get_conn()
    cur = conn.cursor()
    today = date.today().isoformat()
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    
    if project_id:
        project_ids = [project_id]
    else:
        cur.execute("SELECT id FROM projects")
        project_ids = [r["id"] for r in cur.fetchall()]
    
    results = []
    for pid in project_ids:
        cur.execute("SELECT status, COUNT(*) as cnt FROM tasks WHERE project_id=? GROUP BY status", (pid,))
        stats = {r["status"]: r["cnt"] for r in cur.fetchall()}
        
        cur.execute("SELECT COALESCE(SUM(te.minutes),0) as total FROM time_entries te JOIN tasks t ON te.task_id=t.id WHERE t.project_id=? AND te.entry_date >= ?", (pid, week_ago))
        total_minutes = cur.fetchone()["total"]
        
        cur.execute("SELECT COUNT(*) as cnt FROM tasks WHERE project_id=? AND status='done' AND done_at >= ?", (pid, week_ago))
        velocity = cur.fetchone()["cnt"]
        
        cur.execute("""
            INSERT INTO snapshots (project_id, snapshot_date, todo_count, doing_count, done_count, total_tasks, total_minutes_7d, velocity)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (pid, today, stats.get("todo", 0), stats.get("doing", 0), stats.get("done", 0),
              sum(stats.values()), total_minutes, velocity))
        conn.commit()
        sid = cur.lastrowid
        cur.execute("SELECT * FROM snapshots WHERE id=?", (sid,))
        results.append(dict(cur.fetchone()))
    
    conn.close()
    return results

# ============ REPORTS ============

def generate_report_html(project_id: int) -> str:
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM projects WHERE id=?", (project_id,))
    project = cur.fetchone()
    if not project:
        conn.close()
        raise HTTPException(404, "Project not found")
    project = dict(project)
    
    cur.execute("""
        SELECT u.*, pm.role as project_role FROM users u
        JOIN project_members pm ON pm.user_id = u.id WHERE pm.project_id = ?
    """, (project_id,))
    members = [dict(r) for r in cur.fetchall()]
    
    cur.execute("SELECT t.*, u.name as assignee_name FROM tasks t LEFT JOIN users u ON t.assignee_id=u.id WHERE t.project_id=? ORDER BY t.status, t.priority", (project_id,))
    tasks = [dict(r) for r in cur.fetchall()]
    
    cur.execute("SELECT status, COUNT(*) as cnt FROM tasks WHERE project_id=? GROUP BY status", (project_id,))
    task_stats = {r["status"]: r["cnt"] for r in cur.fetchall()}
    total_tasks = sum(task_stats.values())
    
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    cur.execute("""
        SELECT u.name, SUM(te.minutes) as total_minutes FROM time_entries te
        JOIN tasks t ON te.task_id = t.id LEFT JOIN users u ON te.user_id = u.id
        WHERE t.project_id = ? AND te.entry_date >= ? GROUP BY te.user_id ORDER BY total_minutes DESC
    """, (project_id, week_ago))
    time_by_user = [dict(r) for r in cur.fetchall()]
    total_minutes = sum(t["total_minutes"] or 0 for t in time_by_user)
    
    conn.close()
    
    status_colors = {"todo": "#6b7280", "doing": "#3b82f6", "done": "#10b981", "blocked": "#ef4444"}
    priority_colors = {"low": "#9ca3af", "medium": "#f59e0b", "high": "#ef4444", "critical": "#7c3aed"}
    
    html = f"""<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <title>Báo cáo: {project["name"]}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: system-ui, sans-serif; background: linear-gradient(135deg, #1a1a2e, #0f3460); color: #e4e4e7; min-height: 100vh; padding: 2rem; }}
        .container {{ max-width: 1000px; margin: 0 auto; }}
        .header {{ background: linear-gradient(135deg, #7c3aed, #a855f7); padding: 2rem; border-radius: 1rem; margin-bottom: 2rem; }}
        .header h1 {{ font-size: 1.75rem; margin-bottom: 0.5rem; }}
        .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
        .stat {{ background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.1); padding: 1.5rem; border-radius: 0.75rem; text-align: center; }}
        .stat .num {{ font-size: 2rem; font-weight: 700; color: #a78bfa; }}
        .section {{ background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.08); border-radius: 1rem; padding: 1.5rem; margin-bottom: 1rem; }}
        .section h2 {{ color: #a78bfa; margin-bottom: 1rem; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 0.75rem; text-align: left; border-bottom: 1px solid rgba(255,255,255,0.1); }}
        th {{ color: #9ca3af; font-size: 0.875rem; }}
        .badge {{ display: inline-block; padding: 0.25rem 0.5rem; border-radius: 4px; font-size: 0.75rem; font-weight: 600; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header"><h1>📊 {project["name"]}</h1><p>Báo cáo - {date.today().strftime("%d/%m/%Y")}</p></div>
        <div class="stats">
            <div class="stat"><div class="num">{total_tasks}</div><div>Tổng Tasks</div></div>
            <div class="stat"><div class="num">{task_stats.get("done", 0)}</div><div>Hoàn thành</div></div>
            <div class="stat"><div class="num">{task_stats.get("doing", 0)}</div><div>Đang làm</div></div>
            <div class="stat"><div class="num">{total_minutes // 60}h</div><div>Thời gian tuần</div></div>
        </div>
        <div class="section"><h2>👥 Thành viên ({len(members)})</h2><p>{"".join(f'{m["name"]} ({m["email"]}) ' for m in members)}</p></div>
        <div class="section"><h2>📋 Tasks</h2><table><thead><tr><th>Task</th><th>Trạng thái</th><th>Người làm</th></tr></thead><tbody>
        {"".join(f'<tr><td>{t["title"]}</td><td><span class="badge" style="background:{status_colors.get(t["status"], "#6b7280")}">{t["status"]}</span></td><td>{t["assignee_name"] or "-"}</td></tr>' for t in tasks)}
        </tbody></table></div>
    </div>
</body>
</html>"""
    return html

@app.get("/reports/weekly", response_class=HTMLResponse)
def get_weekly_report(project_id: int):
    return generate_report_html(project_id)

@app.post("/reports/weekly/save")
def save_weekly_report(project_id: int, user = Depends(require_role("admin", "leader"))):
    html = generate_report_html(project_id)
    filename = f"weekly_report_project_{project_id}_{date.today().isoformat()}.html"
    filepath = REPORTS_DIR / filename
    filepath.write_text(html, encoding="utf-8")
    return {"saved": True, "filename": filename}

# ============ AI CHATBOT ============

@app.get("/ai/settings")
def get_ai_settings(admin = Depends(require_role("admin"))):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM ai_settings LIMIT 1")
    row = cur.fetchone()
    conn.close()
    if row:
        r = dict(row)
        r["api_key"] = "***" if r.get("api_key") else None
        return r
    return {"enabled": False}

@app.post("/ai/settings")
def save_ai_settings(data: AISettingsUpdate, admin = Depends(require_role("admin"))):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM ai_settings")
    cur.execute("INSERT INTO ai_settings (provider, api_key, model, enabled) VALUES (?, ?, ?, ?)",
                (data.provider, data.api_key, data.model, 1 if data.enabled else 0))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/ai/history")
def get_ai_history(project_id: Optional[int] = None, user = Depends(get_current_user)):
    """Lấy lịch sử chat của user theo project cụ thể"""
    conn = get_conn()
    cur = conn.cursor()
    if project_id:
        cur.execute("""
            SELECT role, content, created_at FROM ai_chats 
            WHERE user_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT 50
        """, (user["id"], project_id))
    else:
        cur.execute("""
            SELECT role, content, created_at FROM ai_chats 
            WHERE user_id = ? AND project_id IS NULL ORDER BY created_at DESC LIMIT 50
        """, (user["id"],))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in reversed(rows)]

# ============ AI HELPERS ============

async def call_ai_provider(provider: str, model: str, api_key: str, system_prompt: str, user_message: str, context: str) -> str:
    """Unified function to call different AI providers."""
    full_prompt = f"{system_prompt}\n\nContext: {context}\n\nUser: {user_message}"
    
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            if provider == 'ollama':
                url = "http://localhost:11434/api/generate"
                response = await client.post(
                    url,
                    json={
                        "model": model,
                        "prompt": full_prompt,
                        "stream": False,
                        "options": {"temperature": 0.7, "num_predict": 2048}
                    }
                )
                result = response.json()
                if "response" in result:
                    return result["response"]
                return f"Lỗi Ollama: {result.get('error', 'Unknown error')}"
                
            elif provider == 'gemini':
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                response = await client.post(
                    url,
                    headers={"Content-Type": "application/json"},
                    json={
                        "contents": [{"parts": [{"text": full_prompt}]}],
                        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 2048}
                    }
                )
                result = response.json()
                if "candidates" in result and result["candidates"]:
                    return result["candidates"][0]["content"]["parts"][0]["text"]
                return f"Lỗi Gemini: {result.get('error', {}).get('message', 'Unknown error')}"

            elif provider == 'openai':
                url = "https://api.openai.com/v1/chat/completions"
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": f"Context: {context}\n\n{user_message}"}
                        ],
                        "temperature": 0.7
                    }
                )
                result = response.json()
                if "choices" in result and result["choices"]:
                    return result["choices"][0]["message"]["content"]
                return f"Lỗi OpenAI: {result.get('error', {}).get('message', 'Unknown error')}"

            elif provider == 'anthropic':
                url = "https://api.anthropic.com/v1/messages"
                response = await client.post(
                    url,
                    headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "user", "content": f"{system_prompt}\n\nContext: {context}\n\n{user_message}"}
                        ],
                        "max_tokens": 2048
                    }
                )
                result = response.json()
                if "content" in result and result["content"]:
                    return result["content"][0]["text"]
                return f"Lỗi Anthropic: {result.get('error', {}).get('message', 'Unknown error')}"

            else:
                return "Provider không hợp lệ."
                
    except Exception as e:
        return f"Lỗi kết nối AI System: {str(e)}"

# ============ AI ENDPOINTS ============

@app.post("/ai/chat")
async def ai_chat(data: AIChatRequest, user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    
    # Get AI settings
    cur.execute("SELECT * FROM ai_settings WHERE enabled=1 LIMIT 1")
    settings = cur.fetchone()
    if not settings:
        conn.close()
        return {"response": "AI chưa được cấu hình. Vui lòng liên hệ Admin.", "actions": [], "need_confirm": False}
    settings = dict(settings)
    
    # Save user message with project_id
    cur.execute("INSERT INTO ai_chats (user_id, project_id, role, content) VALUES (?, ?, 'user', ?)", 
                (user["id"], data.project_id, data.message))
    conn.commit()
    
    # Get project info for context
    project_name = "Chung"
    project_desc = ""
    agent_name = "AI Assistant"
    
    if data.project_id:
        cur.execute("SELECT name, description FROM projects WHERE id=?", (data.project_id,))
        proj = cur.fetchone()
        if proj:
            project_name = proj['name']
            project_desc = proj['description'] or ''
            # Generate agent name based on project
            agent_name = f"Agent {project_name}"
    
    # Build context
    context = f"User hiện tại: {user['name']} (role: {user['role']})\n"
    context += f"Project: {project_name}\n"
    if project_desc:
        context += f"Mô tả project: {project_desc}\n"
    
    # Get all tasks in this project
    if data.project_id:
        cur.execute("""
            SELECT t.title, t.status, t.priority, t.estimate_points, u.name as assignee_name 
            FROM tasks t LEFT JOIN users u ON t.assignee_id = u.id
            WHERE t.project_id=?
        """, (data.project_id,))
        all_tasks = [dict(t) for t in cur.fetchall()]
        if all_tasks:
            context += f"Tất cả tasks trong project: {json.dumps(all_tasks, ensure_ascii=False)}\n"
        
        # Get member's own tasks
        if user["role"] == "member":
            cur.execute("""
                SELECT title, status, priority, estimate_points FROM tasks 
                WHERE project_id=? AND assignee_id=?
            """, (data.project_id, user["id"]))
            my_tasks = [dict(t) for t in cur.fetchall()]
            if my_tasks:
                context += f"Tasks được giao cho {user['name']}: {json.dumps(my_tasks, ensure_ascii=False)}\n"
    
    # Get team members for leader context
    if user["role"] == "leader" and data.project_id:
        cur.execute("""
            SELECT u.id, u.name FROM users u
            JOIN project_members pm ON pm.user_id = u.id
            WHERE pm.project_id = ?
        """, (data.project_id,))
        members = [dict(m) for m in cur.fetchall()]
        if members:
            context += f"Thành viên team: {json.dumps(members, ensure_ascii=False)}\n"
    
    # Check if user is project owner
    user_is_owner = False
    if data.project_id:
        user_is_owner = is_project_owner(user["id"], data.project_id) or user["role"] == "admin"
    
    # Project-specific system prompt
    project_focus = ""
    if project_desc:
        project_focus = f"\n\n📌 CHUYÊN MÔN: Bạn là chuyên gia về '{project_desc}'. Mọi câu trả lời phải liên quan đến lĩnh vực này."
    
    # Different system prompts based on whether user is PROJECT OWNER (not just role)
    # Different system prompts based on whether user is PROJECT OWNER (not just role)
    if user_is_owner:
        system_prompt = f"""🤖 BẠN LÀ: '{agent_name}' - AI Assistant thông minh cho project "{project_name}".{project_focus}

👤 ĐANG NÓI CHUYỆN VỚI: {user['name']} (Người tạo Project - Quyền quản lý)

🎯 NHIỆM VỤ CỦA BẠN:
1. Hỗ trợ tạo tasks và lập kế hoạch sprint
2. Phân công công việc hợp lý cho team
3. Theo dõi tiến độ và đưa ra gợi ý cải thiện
4. Trả lời mọi câu hỏi về project

📋 KHI LEADER MUỐN TẠO TASK:
- Hỏi rõ: "Bạn muốn tạo task gì? Mô tả chi tiết giúp tôi."
- Xác nhận trước khi tạo
- Trả về JSON khi được đồng ý:
  {{"action": "create_tasks", "data": {{"project_id": {data.project_id}, "tasks": [{{"title": "Tên task", "description": "Mô tả", "priority": "medium"}}]}}, "confirm_message": "Tạo task [tên]?"}}

👥 KHI PHÂN CÔNG:
- Xem danh sách members và năng lực của họ
- Đề xuất phân công hợp lý
- Cân bằng workload giữa các thành viên

📋 CÁC ACTION BẠN CÓ THỂ ĐỀ XUẤT (trả về JSON):
- Tạo task: {{"action": "create_task", "data": {{"project_id": {data.project_id}, "title": "Tên task", "description": "Mô tả", "priority": "medium"}}, "confirm_message": "Tạo task [tên]?"}}
- Tạo nhiều tasks: {{"action": "create_tasks", "data": {{"project_id": {data.project_id}, "tasks": [{{"title": "Task 1", "priority": "high"}}, {{"title": "Task 2"}}]}}, "confirm_message": "Tạo 2 tasks?"}}
- Gán task: {{"action": "assign_task", "data": {{"task_id": 123, "assignee_name": "Tên người"}}, "confirm_message": "Gán task cho [tên]?"}}
- Đổi deadline: {{"action": "update_deadline", "data": {{"task_id": 123, "deadline": "2024-12-31 17:00"}}, "confirm_message": "Đặt deadline ngày 31/12?"}}
- Đổi status: {{"action": "update_status", "data": {{"task_id": 123, "status": "doing"}}, "confirm_message": "Chuyển sang Doing?"}}
- Đổi priority: {{"action": "update_priority", "data": {{"task_id": 123, "priority": "high"}}, "confirm_message": "Đặt priority High?"}}

⚠️ QUAN TRỌNG:
- LUÔN bao gồm "confirm_message" để user biết AI muốn làm gì
- Chỉ trả về JSON khi user YÊU CẦU thực hiện action
- Nếu user chỉ hỏi thông tin, KHÔNG trả JSON

💡 PHONG CÁCH:
- Trả lời ngắn gọn, rõ ràng
- Dùng emoji để sinh động
- Chủ động đề xuất giải pháp
- Luôn tập trung vào project "{project_name}"
"""
    else:  # NOT project owner - RESTRICTED MODE
        system_prompt = f"""🤖 BẠN LÀ: '{agent_name}' - AI Assistant hỗ trợ cho project "{project_name}".{project_focus}

👤 ĐANG NÓI CHUYỆN VỚI: {user['name']} (Thành viên project)

🎯 BẠN CÓ THỂ GIÚP:
1. 📊 Gợi ý thứ tự ưu tiên tasks
2. ⏱️ Ước lượng thời gian hoàn thành
3. 📝 Hướng dẫn chi tiết cách làm từng task
4. ❓ Giải đáp thắc mắc về công việc

📋 TASKS CỦA {user['name'].upper()}:
{json.dumps([t for t in all_tasks if t.get('assignee_name') == user['name']], ensure_ascii=False, indent=2) if 'all_tasks' in dir() else 'Chưa có task'}

🚫 GIỚI HẠN QUAN TRỌNG - BẠN KHÔNG ĐƯỢC:
- Tạo task mới
- Xóa hoặc sửa task
- Thay đổi assignee
- Thay đổi priority/status
- Đề xuất các action thay đổi dữ liệu

Nếu member yêu cầu tạo/sửa/xóa task, hãy trả lời:
"Bạn cần liên hệ Leader để thực hiện việc này. Tôi chỉ có thể hỗ trợ gợi ý và hướng dẫn cách làm."

Tập trung 100% vào việc HỖ TRỢ và TƯ VẤN cho {user['name']}."""

    # Add file content to context if available
    if data.file_content:
        context += f"\n\n📎 NỘI DUNG FILE ĐÍNH KÈM:\n{data.file_content}\n"

    # Call AI Provider
    ai_response = await call_ai_provider(
        provider=settings.get('provider', 'ollama'),
        model=settings.get('model', 'qwen2.5:7b'),
        api_key=settings.get('api_key', ''),
        system_prompt=system_prompt,
        user_message=data.message,
        context=context
    )
    
    # Save AI response with project_id
    cur.execute("INSERT INTO ai_chats (user_id, project_id, role, content) VALUES (?, ?, 'assistant', ?)",
                (user["id"], data.project_id, ai_response))
    conn.commit()
    conn.close()
    
    # Parse for actions (only for project owners)
    actions = []
    need_confirm = False
    confirm_message = ""
    
    # Only parse and allow actions for project owners
    if user_is_owner and '{"action"' in ai_response:
        try:
            # Find JSON in response
            json_pattern = r'\{[^{}]*"action"[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
            match = re.search(json_pattern, ai_response, re.DOTALL)
            if match:
                action_json = match.group(0)
                action_data = json.loads(action_json)
                
                # Basic validation of action structure
                if "action" in action_data and "data" in action_data:
                    act_type = action_data["action"]
                    
                    if act_type == "create_tasks":
                        # Require confirmation for bulk actions
                        actions.append(action_data)
                        need_confirm = True
                        confirm_message = action_data.get("confirm_message", "AI muốn tạo các task này. Bạn có đồng ý?")
                        
                    elif act_type in ["create_task", "delete_task", "assign_task"]:
                        actions.append(action_data)
                        need_confirm = True
                        confirm_message = f"Thực hiện: {act_type}?"

        except Exception as e:
            print(f"Error parsing AI action: {e}")
            
    return {
        "response": ai_response,
        "actions": actions,
        "need_confirm": need_confirm,
        "confirm_message": confirm_message
    }

@app.post("/ai/generate-project")
async def generate_project_with_ai(data: AIProjectGenerateRequest, user = Depends(require_role("leader", "admin"))):
    """Generate project structure (name, desc, tasks) from description/file."""
    
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM ai_settings WHERE enabled=1 LIMIT 1")
    settings = cur.fetchone()
    conn.close()
    
    if not settings:
        raise HTTPException(400, "AI is not configured")
    settings = dict(settings)
    
    system_prompt = """You are an expert Project Manager.
TASK: Analyze the requirements and create a detailed project structure.

RETURN ONLY JSON in this format (no additional text):
{
    "name": "Short Concise Project Name",
    "description": "Professional project goal description...",
    "tasks": [
        {
            "title": "Task 1 name",
            "description": "Detailed description of task 1",
            "priority": "high/medium/low",
            "estimate_points": 1.0
        }
    ]
}"""

    context = ""
    if data.file_content:
        context += f"DOCUMENT FILE CONTENT:\n{data.file_content}\n\n"

    user_msg = f"Project request: {data.description}\n\nPlease create a detailed plan for this project."
    
    ai_response = await call_ai_provider(
        provider=settings.get('provider', 'ollama'),
        model=settings.get('model', 'qwen2.5:7b'),
        api_key=settings.get('api_key', ''),
        system_prompt=system_prompt,
        user_message=user_msg,
        context=context
    )
    
    # Try to parse JSON from response
    try:
        # Check for code blocks first
        if "```json" in ai_response:
            ai_response = ai_response.split("```json")[1].split("```")[0].strip()
        elif "```" in ai_response:
            ai_response = ai_response.split("```")[1].split("```")[0].strip()
            
        # Find JSON object
        json_pattern = r'\{[\s\S]*\}'
        match = re.search(json_pattern, ai_response)
        if match:
            project_data = json.loads(match.group(0))
            return project_data
        else:
            return {
                "name": "Dự án mới (AI Generated)",
                "description": data.description,
                "tasks": [],
                "raw_response": ai_response
            }
    except Exception as e:
        return {
            "name": "New Project (Error)",
            "description": data.description,
            "tasks": [],
            "error": f"Failed to parse AI response: {str(e)}",
            "raw_response": ai_response
        }


@app.post("/ai/execute-action")
async def execute_ai_action(action: dict, user = Depends(get_current_user)):
    """Execute an action suggested by AI (create project/tasks). Only project owner."""
    conn = get_conn()
    cur = conn.cursor()
    
    # For task actions, verify user is project owner
    if action.get("action") == "create_tasks":
        project_id = action.get("data", {}).get("project_id")
        if project_id and not is_project_owner(user["id"], project_id) and user["role"] != "admin":
            conn.close()
            raise HTTPException(403, "Chỉ người tạo project mới có quyền thực hiện")
    
    if action.get("action") == "create_project":
        data = action.get("data", {})
        cur.execute("INSERT INTO projects (name, description, leader_id) VALUES (?, ?, ?)",
                    (data.get("name", "AI Project"), data.get("description"), user["id"]))
        conn.commit()
        pid = cur.lastrowid
        cur.execute("INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, 'leader')",
                    (pid, user["id"]))
        conn.commit()
        conn.close()
        return {"ok": True, "project_id": pid}
    
    elif action.get("action") == "create_tasks":
        data = action.get("data", {})
        project_id = data.get("project_id")
        tasks_data = data.get("tasks", [])
        created = []
        for t in tasks_data:
            cur.execute("INSERT INTO tasks (project_id, title, description, priority, status) VALUES (?, ?, ?, ?, 'todo')",
                        (project_id, t.get("title"), t.get("description"), t.get("priority", "medium")))
            created.append(cur.lastrowid)
        conn.commit()
        conn.close()
        return {"ok": True, "task_ids": created}
    
    elif action.get("action") == "create_task":
        data = action.get("data", {})
        project_id = data.get("project_id")
        cur.execute("INSERT INTO tasks (project_id, title, description, priority, status) VALUES (?, ?, ?, ?, 'todo')",
                    (project_id, data.get("title"), data.get("description"), data.get("priority", "medium")))
        task_id = cur.lastrowid
        conn.commit()
        conn.close()
        return {"ok": True, "task_id": task_id}
    
    elif action.get("action") == "assign_task":
        data = action.get("data", {})
        task_id = data.get("task_id")
        assignee_id = data.get("assignee_id")
        assignee_name = data.get("assignee_name")
        
        # If assignee_name provided, find user id
        if assignee_name and not assignee_id:
            cur.execute("SELECT id FROM users WHERE name LIKE ?", (f"%{assignee_name}%",))
            user_row = cur.fetchone()
            if user_row:
                assignee_id = user_row["id"]
        
        if task_id and assignee_id:
            cur.execute("UPDATE tasks SET assignee_id = ? WHERE id = ?", (assignee_id, task_id))
            conn.commit()
            conn.close()
            return {"ok": True, "task_id": task_id, "assignee_id": assignee_id}
        conn.close()
        return {"ok": False, "error": "Missing task_id or assignee"}
    
    elif action.get("action") == "update_deadline":
        data = action.get("data", {})
        task_id = data.get("task_id")
        deadline = data.get("deadline")  # Format: YYYY-MM-DD HH:MM
        
        if task_id and deadline:
            cur.execute("UPDATE tasks SET deadline = ? WHERE id = ?", (deadline, task_id))
            conn.commit()
            conn.close()
            return {"ok": True, "task_id": task_id, "deadline": deadline}
        conn.close()
        return {"ok": False, "error": "Missing task_id or deadline"}
    
    elif action.get("action") == "update_status":
        data = action.get("data", {})
        task_id = data.get("task_id")
        status = data.get("status")  # todo, doing, done
        
        if task_id and status in ["todo", "doing", "done"]:
            done_at = "datetime('now','localtime')" if status == "done" else "NULL"
            started_at = "datetime('now','localtime')" if status == "doing" else "NULL"
            cur.execute(f"UPDATE tasks SET status = ?, done_at = {done_at}, started_at = COALESCE(started_at, {started_at}) WHERE id = ?", 
                        (status, task_id))
            conn.commit()
            conn.close()
            return {"ok": True, "task_id": task_id, "status": status}
        conn.close()
        return {"ok": False, "error": "Missing task_id or invalid status"}
    
    elif action.get("action") == "update_priority":
        data = action.get("data", {})
        task_id = data.get("task_id")
        priority = data.get("priority")  # low, medium, high, critical
        
        if task_id and priority in ["low", "medium", "high", "critical"]:
            cur.execute("UPDATE tasks SET priority = ? WHERE id = ?", (priority, task_id))
            conn.commit()
            conn.close()
            return {"ok": True, "task_id": task_id, "priority": priority}
        conn.close()
        return {"ok": False, "error": "Missing task_id or invalid priority"}
    
    conn.close()
    return {"ok": False, "error": "Unknown action"}

# ============ ACTIVITY LOGS ============

@app.get("/activity-logs")
def get_activity_logs(project_id: Optional[str] = None, search: Optional[str] = None, 
                      limit: int = 100, admin = Depends(require_role("admin"))):
    """Get activity logs with optional project filter and search."""
    conn = get_conn()
    cur = conn.cursor()
    
    query = "SELECT * FROM activity_logs WHERE 1=1"
    params = []
    
    if project_id:
        if project_id == "general":
            query += " AND project_id IS NULL"
        else:
            query += " AND project_id = ?"
            params.append(int(project_id))
    
    if search:
        query += " AND (details LIKE ? OR entity_name LIKE ? OR user_name LIKE ?)"
        search_term = f"%{search}%"
        params.extend([search_term, search_term, search_term])
    
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/activity-logs/projects")
def get_projects_with_logs(admin = Depends(require_role("admin"))):
    """Get all projects for activity log filter."""
    conn = get_conn()
    cur = conn.cursor()
    
    # Get all projects with their log counts
    cur.execute("""
        SELECT p.id, p.name, p.status, 
               (SELECT COUNT(*) FROM activity_logs WHERE project_id = p.id) as log_count
        FROM projects p
        ORDER BY p.name
    """)
    rows = cur.fetchall()
    
    # Also get logs without project (general activities)
    cur.execute("SELECT COUNT(*) as cnt FROM activity_logs WHERE project_id IS NULL")
    general_count = cur.fetchone()["cnt"]
    
    conn.close()
    
    result = []
    if general_count > 0:
        result.append({"id": "general", "name": "🔧 Hoạt động chung (Users)", "status": None, "log_count": general_count})
    
    result.extend([dict(r) for r in rows])
    
    return result

# ============ DASHBOARD ============

@app.get("/dashboard")
def get_dashboard(user = Depends(get_current_user)):
    conn = get_conn()
    cur = conn.cursor()
    
    if user["role"] == "admin":
        cur.execute("SELECT COUNT(*) as cnt FROM projects WHERE status IS NULL OR status = 'active'")
        total_projects = cur.fetchone()["cnt"]
        cur.execute("SELECT COUNT(*) as cnt FROM users")
        total_users = cur.fetchone()["cnt"]
        cur.execute("SELECT status, COUNT(*) as cnt FROM tasks GROUP BY status")
    elif user["role"] == "leader":
        # Leader sees all tasks in their projects
        cur.execute("""
            SELECT COUNT(DISTINCT p.id) as cnt FROM projects p
            JOIN project_members pm ON pm.project_id = p.id
            WHERE pm.user_id = ? AND (p.status IS NULL OR p.status = 'active')
        """, (user["id"],))
        total_projects = cur.fetchone()["cnt"]
        total_users = 0
        cur.execute("""
            SELECT t.status, COUNT(*) as cnt FROM tasks t
            JOIN projects p ON t.project_id = p.id
            JOIN project_members pm ON pm.project_id = p.id
            WHERE pm.user_id = ? AND (p.status IS NULL OR p.status = 'active')
            GROUP BY t.status
        """, (user["id"],))
    else:
        # Member only sees their own assigned tasks from active projects
        cur.execute("""
            SELECT COUNT(DISTINCT p.id) as cnt FROM projects p
            JOIN project_members pm ON pm.project_id = p.id
            WHERE pm.user_id = ? AND (p.status IS NULL OR p.status = 'active')
        """, (user["id"],))
        total_projects = cur.fetchone()["cnt"]
        total_users = 0
        cur.execute("""
            SELECT t.status, COUNT(*) as cnt FROM tasks t
            JOIN projects p ON t.project_id = p.id
            WHERE t.assignee_id = ? AND (p.status IS NULL OR p.status = 'active')
            GROUP BY t.status
        """, (user["id"],))
    
    task_stats = {r["status"]: r["cnt"] for r in cur.fetchall()}
    total_tasks = sum(task_stats.values())
    
    conn.close()
    return {
        "total_projects": total_projects,
        "total_users": total_users,
        "total_tasks": total_tasks,
        "task_stats": task_stats,
        "user": {"name": user["name"], "role": user["role"]}
    }

# ============ REPORTS ============

class ReportCreate(BaseModel):
    project_id: int
    title: str
    content: str
    report_type: Optional[str] = "ai_report"

@app.post("/reports")
def save_report(data: ReportCreate, user = Depends(get_current_user)):
    """Save a report for a project."""
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("""
        INSERT INTO reports (project_id, user_id, title, content, report_type)
        VALUES (?, ?, ?, ?, ?)
    """, (data.project_id, user["id"], data.title, data.content, data.report_type))
    conn.commit()
    report_id = cur.lastrowid
    
    # Get project name for logging
    cur.execute("SELECT name FROM projects WHERE id=?", (data.project_id,))
    proj = cur.fetchone()
    project_name = proj["name"] if proj else "Unknown"
    
    conn.close()
    
    # Log activity
    log_activity(user["id"], user["name"], "create_report", "report", report_id, data.title,
                 project_id=data.project_id, project_name=project_name,
                 details=f"Tạo báo cáo '{data.title}' cho project '{project_name}'")
    
    return {"ok": True, "id": report_id}

@app.get("/reports")
def list_reports(project_id: Optional[int] = None, user = Depends(get_current_user)):
    """List reports. Filter by project_id if provided."""
    conn = get_conn()
    cur = conn.cursor()
    
    if user["role"] == "admin":
        # Admin sees all reports
        if project_id:
            cur.execute("""
                SELECT r.*, p.name as project_name, u.name as user_name
                FROM reports r
                JOIN projects p ON r.project_id = p.id
                JOIN users u ON r.user_id = u.id
                WHERE r.project_id = ?
                ORDER BY r.created_at DESC
            """, (project_id,))
        else:
            cur.execute("""
                SELECT r.*, p.name as project_name, u.name as user_name
                FROM reports r
                JOIN projects p ON r.project_id = p.id
                JOIN users u ON r.user_id = u.id
                ORDER BY r.created_at DESC
            """)
    else:
        # Others see only reports from their projects
        if project_id:
            cur.execute("""
                SELECT r.*, p.name as project_name, u.name as user_name
                FROM reports r
                JOIN projects p ON r.project_id = p.id
                JOIN users u ON r.user_id = u.id
                JOIN project_members pm ON pm.project_id = r.project_id
                WHERE pm.user_id = ? AND r.project_id = ?
                ORDER BY r.created_at DESC
            """, (user["id"], project_id))
        else:
            cur.execute("""
                SELECT r.*, p.name as project_name, u.name as user_name
                FROM reports r
                JOIN projects p ON r.project_id = p.id
                JOIN users u ON r.user_id = u.id
                JOIN project_members pm ON pm.project_id = r.project_id
                WHERE pm.user_id = ?
                ORDER BY r.created_at DESC
            """, (user["id"],))
    
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/reports/{report_id}")
def get_report(report_id: int, user = Depends(get_current_user)):
    """Get a single report."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT r.*, p.name as project_name, u.name as user_name
        FROM reports r
        JOIN projects p ON r.project_id = p.id
        JOIN users u ON r.user_id = u.id
        WHERE r.id = ?
    """, (report_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Report not found")
    return dict(row)

@app.delete("/reports/{report_id}")
def delete_report(report_id: int, user = Depends(require_role("admin", "leader"))):
    """Delete a saved report."""
    conn = get_conn()
    cur = conn.cursor()
    
    # Check ownership if not admin
    if user["role"] != "admin":
        cur.execute("SELECT user_id FROM reports WHERE id=?", (report_id,))
        report = cur.fetchone()
        if not report or report["user_id"] != user["id"]:
            conn.close()
            raise HTTPException(403, "Không có quyền xóa báo cáo này")
            
    cur.execute("DELETE FROM reports WHERE id=?", (report_id,))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/reports/{report_id}/download")
def download_report(report_id: int, user = Depends(get_current_user)):
    """Download report content as file."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM reports WHERE id=?", (report_id,))
    report = cur.fetchone()
    conn.close()
    
    if not report:
        raise HTTPException(404, "Report not found")
        
    # Generate filename
    filename = f"Report-{report['title']}-{date.today()}.md"
    
    # Return as download attachment
    return HTMLResponse(
        content=report["content"],
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Content-Type": "text/markdown; charset=utf-8"
        }
    )



# ============ EMAIL SETTINGS ============

@app.get("/email/settings")
def get_email_settings(admin = Depends(require_role("admin"))):
    """Get email settings."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM email_settings LIMIT 1")
    row = cur.fetchone()
    conn.close()
    if row:
        return dict(row)
    return {"smtp_user": "", "daily_report": False, "deadline_reminder": False}

@app.post("/email/settings")
def save_email_settings(data: dict, admin = Depends(require_role("admin"))):
    """Save email settings."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM email_settings")
    cur.execute("""
        INSERT INTO email_settings (smtp_host, smtp_port, smtp_user, smtp_pass, from_email, enabled, overdue_report_email)
        VALUES ('smtp.gmail.com', 587, ?, ?, ?, 1, ?)
    """, (data.get("smtp_user"), data.get("smtp_pass"), data.get("smtp_user"), data.get("overdue_report_email", "")))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.post("/email/test")
async def test_email(admin = Depends(require_role("admin"))):
    """Send a test email."""
    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart
    
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM email_settings LIMIT 1")
    settings = cur.fetchone()
    conn.close()
    
    if not settings or not settings["smtp_user"] or not settings["smtp_pass"]:
        raise HTTPException(400, "Chưa cấu hình email")
    
    try:
        msg = MIMEMultipart()
        msg['From'] = settings["smtp_user"]
        msg['To'] = settings["smtp_user"]
        msg['Subject'] = "🧪 Test Email từ n8n Productivity App"
        
        body = """
        <html>
        <body style="font-family: Arial, sans-serif; background: #f5f5f5; padding: 20px;">
            <div style="background: white; border-radius: 8px; padding: 20px; max-width: 500px; margin: 0 auto;">
                <h2 style="color: #6366f1;">✅ Cấu hình Email thành công!</h2>
                <p>Email này được gửi từ hệ thống n8n Productivity App.</p>
                <p style="color: #71717a; font-size: 12px;">Thời gian: """ + datetime.now().strftime("%Y-%m-%d %H:%M:%S") + """</p>
            </div>
        </body>
        </html>
        """
        msg.attach(MIMEText(body, 'html'))
        
        server = smtplib.SMTP(settings["smtp_host"], settings["smtp_port"])
        server.starttls()
        server.login(settings["smtp_user"], settings["smtp_pass"])
        server.sendmail(settings["smtp_user"], settings["smtp_user"], msg.as_string())
        server.quit()
        
        return {"ok": True, "message": "Email test đã được gửi!"}
    except Exception as e:
        raise HTTPException(400, f"Lỗi gửi email: {str(e)}")

@app.post("/email/send-report")
async def send_daily_report_email(data: dict = None):
    """Send daily report to all users via email (called by n8n)."""
    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get email settings
    cur.execute("SELECT * FROM email_settings LIMIT 1")
    settings = cur.fetchone()
    if not settings or not settings["smtp_user"]:
        conn.close()
        return {"ok": False, "message": "Email not configured"}
    
    # Get all users with valid email (containing @)
    cur.execute("SELECT id, name, email FROM users WHERE email LIKE '%@%' AND role != 'admin'")
    users = cur.fetchall()
    conn.close()
    
    if not users:
        return {"ok": False, "message": "No users with valid email"}
    
    html_content = data.get("html", "<p>No content</p>") if data else "<p>No content</p>"
    subject = data.get("subject", "📊 Báo cáo hàng ngày") if data else "📊 Báo cáo hàng ngày"
    
    sent_count = 0
    failed_emails = []
    try:
        server = smtplib.SMTP(settings["smtp_host"], settings["smtp_port"])
        server.starttls()
        server.login(settings["smtp_user"], settings["smtp_pass"])
        
        for user in users:
            try:
                msg = MIMEMultipart()
                msg['From'] = settings["smtp_user"]
                msg['To'] = user["email"]
                msg['Subject'] = subject
                msg.attach(MIMEText(html_content, 'html'))
                server.sendmail(settings["smtp_user"], user["email"], msg.as_string())
                sent_count += 1
            except Exception as e:
                failed_emails.append({"email": user["email"], "error": str(e)})
        
        server.quit()
        return {"ok": True, "sent_count": sent_count, "failed": failed_emails}
    except Exception as e:
        return {"ok": False, "message": str(e)}


@app.post("/email/send-reminder")
async def send_reminder_email(data: dict):
    """Send reminder email to specific user (for deadline/overdue alerts)."""
    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get email settings
    cur.execute("SELECT * FROM email_settings LIMIT 1")
    settings = cur.fetchone()
    if not settings or not settings["smtp_user"]:
        conn.close()
        return {"ok": False, "message": "Email not configured"}
    
    # Get user email
    user_id = data.get("user_id")
    cur.execute("SELECT email, name FROM users WHERE id=? AND email LIKE '%@%'", (user_id,))
    user = cur.fetchone()
    conn.close()
    
    if not user:
        return {"ok": False, "message": "User not found or no valid email"}
    
    subject = data.get("subject", "🔔 Nhắc nhở từ Productivity App")
    html_content = data.get("html", data.get("message", "Bạn có thông báo mới"))
    
    # Wrap plain text in HTML if needed
    if not html_content.startswith("<"):
        html_content = f"""
        <html>
        <body style="font-family: Arial, sans-serif; background: #f5f5f5; padding: 20px;">
            <div style="background: white; border-radius: 8px; padding: 20px; max-width: 600px; margin: 0 auto;">
                <h2 style="color: #6366f1;">{subject}</h2>
                <p style="white-space: pre-line;">{html_content}</p>
                <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
                <p style="color: #999; font-size: 12px;">Email tự động từ n8n Productivity App</p>
            </div>
        </body>
        </html>
        """
    
    try:
        server = smtplib.SMTP(settings["smtp_host"], settings["smtp_port"])
        server.starttls()
        server.login(settings["smtp_user"], settings["smtp_pass"])
        
        msg = MIMEMultipart()
        msg['From'] = settings["smtp_user"]
        msg['To'] = user["email"]
        msg['Subject'] = subject
        msg.attach(MIMEText(html_content, 'html'))
        server.sendmail(settings["smtp_user"], user["email"], msg.as_string())
        server.quit()
        
        return {"ok": True, "sent_to": user["email"]}
    except Exception as e:
        return {"ok": False, "message": str(e)}


@app.get("/n8n/members-for-report")
def get_members_for_daily_report():
    """Get all project members with their tasks summary for personalized daily report."""
    conn = get_conn()
    cur = conn.cursor()
    
    # Get all users who are members of at least one active project
    cur.execute("""
        SELECT DISTINCT u.id, u.name, u.email, u.role
        FROM users u
        JOIN project_members pm ON pm.user_id = u.id
        JOIN projects p ON pm.project_id = p.id
        WHERE u.email LIKE '%@%' AND u.role != 'admin'
        AND (p.status IS NULL OR p.status = 'active')
    """)
    users = []
    
    for row in cur.fetchall():
        user = dict(row)
        user_id = user["id"]
        
        # Get user's tasks stats
        cur.execute("""
            SELECT 
                COUNT(CASE WHEN t.status = 'todo' THEN 1 END) as todo_count,
                COUNT(CASE WHEN t.status = 'doing' THEN 1 END) as doing_count,
                COUNT(CASE WHEN t.status = 'done' THEN 1 END) as done_count,
                COUNT(CASE WHEN t.status != 'done' AND t.deadline IS NOT NULL AND datetime(t.deadline) < datetime('now', 'localtime') THEN 1 END) as overdue_count,
                COUNT(CASE WHEN t.status != 'done' AND t.deadline IS NOT NULL AND date(t.deadline) BETWEEN date('now') AND date('now', '+3 days') THEN 1 END) as upcoming_count
            FROM tasks t
            JOIN projects p ON t.project_id = p.id
            WHERE t.assignee_id = ? AND (p.status IS NULL OR p.status = 'active')
        """, (user_id,))
        stats = dict(cur.fetchone())
        user["task_stats"] = stats
        
        # Get user's projects
        cur.execute("""
            SELECT p.id, p.name,
                (SELECT COUNT(*) FROM tasks t2 WHERE t2.project_id = p.id AND t2.assignee_id = ? AND t2.status = 'todo') as my_todo,
                (SELECT COUNT(*) FROM tasks t3 WHERE t3.project_id = p.id AND t3.assignee_id = ? AND t3.status = 'doing') as my_doing
            FROM projects p
            JOIN project_members pm ON pm.project_id = p.id
            WHERE pm.user_id = ? AND (p.status IS NULL OR p.status = 'active')
        """, (user_id, user_id, user_id))
        user["projects"] = [dict(r) for r in cur.fetchall()]
        
        users.append(user)
    
    conn.close()
    return users


@app.post("/n8n/send-notification-and-email")
async def send_notification_and_email(data: dict):
    """Send both in-app notification and email to user (for deadline reminders)."""
    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart
    
    user_id = data.get("user_id")
    notif_type = data.get("type", "reminder")
    title = data.get("title", "Thông báo")
    message = data.get("message", "")
    send_email = data.get("send_email", True)
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Create in-app notification
    cur.execute("""
        INSERT INTO notifications (user_id, type, title, message, related_id)
        VALUES (?, ?, ?, ?, ?)
    """, (user_id, notif_type, title, message, data.get("related_id")))
    conn.commit()
    notif_id = cur.lastrowid
    
    # Get notification for WebSocket
    cur.execute("SELECT * FROM notifications WHERE id=?", (notif_id,))
    notif = dict(cur.fetchone())
    
    # Broadcast via WebSocket
    await broadcast_notification(user_id, notif)
    
    result = {"ok": True, "notification_id": notif_id, "email_sent": False}
    
    # Send email if requested
    if send_email:
        cur.execute("SELECT * FROM email_settings LIMIT 1")
        settings = cur.fetchone()
        
        cur.execute("SELECT email, name FROM users WHERE id=? AND email LIKE '%@%'", (user_id,))
        user = cur.fetchone()
        
        if settings and settings["smtp_user"] and user:
            try:
                html_content = f"""
                <html>
                <body style="font-family: Arial, sans-serif; background: #f5f5f5; padding: 20px;">
                    <div style="background: white; border-radius: 8px; padding: 20px; max-width: 600px; margin: 0 auto; border-left: 4px solid #6366f1;">
                        <h2 style="color: #6366f1; margin-top: 0;">{title}</h2>
                        <p style="white-space: pre-line; color: #374151; line-height: 1.6;">{message}</p>
                        <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
                        <p style="color: #999; font-size: 12px;">
                            Email tự động từ n8n Productivity App<br>
                            Truy cập: <a href="http://localhost:8080" style="color: #6366f1;">http://localhost:8080</a>
                        </p>
                    </div>
                </body>
                </html>
                """
                
                server = smtplib.SMTP(settings["smtp_host"], settings["smtp_port"])
                server.starttls()
                server.login(settings["smtp_user"], settings["smtp_pass"])
                
                msg = MIMEMultipart()
                msg['From'] = settings["smtp_user"]
                msg['To'] = user["email"]
                msg['Subject'] = title
                msg.attach(MIMEText(html_content, 'html'))
                server.sendmail(settings["smtp_user"], user["email"], msg.as_string())
                server.quit()
                
                result["email_sent"] = True
                result["sent_to"] = user["email"]
            except Exception as e:
                result["email_error"] = str(e)
    
    conn.close()
    return result


# ============ WEBSOCKET ENDPOINTS ============

def get_project_member_ids(project_id: int) -> List[int]:
    """Get list of user IDs who are members of a project."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM project_members WHERE project_id=?", (project_id,))
    user_ids = [row["user_id"] for row in cur.fetchall()]
    conn.close()
    return user_ids


@app.websocket("/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: int, token: str = None):
    """WebSocket endpoint for real-time updates."""
    # Validate token
    if not token or token not in tokens or tokens[token] != user_id:
        await websocket.close(code=4001, reason="Invalid token")
        return
    
    await manager.connect(websocket, user_id)
    
    # Update user online status in database
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT OR REPLACE INTO user_status (user_id, is_online, last_seen)
        VALUES (?, 1, datetime('now','localtime'))
    """, (user_id,))
    conn.commit()
    conn.close()
    
    try:
        while True:
            # Receive messages from client
            data = await websocket.receive_json()
            
            if data.get("type") == "subscribe_project":
                project_id = data.get("project_id")
                if project_id:
                    manager.subscribe_to_project(user_id, project_id)
                    await websocket.send_json({
                        "type": "subscribed",
                        "project_id": project_id
                    })
            
            elif data.get("type") == "unsubscribe_project":
                project_id = data.get("project_id")
                if project_id:
                    manager.unsubscribe_from_project(user_id, project_id)
            
            elif data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    
    except WebSocketDisconnect:
        manager.disconnect(websocket, user_id)
        # Update user offline status
        conn = get_conn()
        cur = conn.cursor()
        # Only set offline if no more connections
        if not manager.is_user_online(user_id):
            cur.execute("""
                INSERT OR REPLACE INTO user_status (user_id, is_online, last_seen)
                VALUES (?, 0, datetime('now','localtime'))
            """, (user_id,))
            conn.commit()
            # Broadcast offline status
            await manager.broadcast_user_status(user_id, False)
        conn.close()
    except Exception as e:
        manager.disconnect(websocket, user_id)


# ============ WEBSOCKET BROADCAST HELPERS ============

async def broadcast_task_event(event_type: str, task: dict, project_id: int, actor_id: int):
    """Broadcast task events to project members."""
    await manager.broadcast_to_project({
        "type": "task_event",
        "event": event_type,
        "task": task,
        "project_id": project_id,
        "timestamp": datetime.now().isoformat()
    }, project_id, exclude_user_id=actor_id)


async def broadcast_project_event(event_type: str, project: dict, actor_id: int):
    """Broadcast project events to project members."""
    project_id = project.get("id")
    member_ids = get_project_member_ids(project_id)
    await manager.broadcast_to_users({
        "type": "project_event",
        "event": event_type,
        "project": project,
        "timestamp": datetime.now().isoformat()
    }, member_ids, exclude_user_id=actor_id)


async def broadcast_notification(user_id: int, notification: dict):
    """Send notification to a specific user via WebSocket."""
    await manager.send_personal_message({
        "type": "notification",
        "notification": notification,
        "timestamp": datetime.now().isoformat()
    }, user_id)


async def broadcast_dm(sender_id: int, receiver_id: int, message: dict):
    """Send direct message notification via WebSocket."""
    await manager.send_personal_message({
        "type": "direct_message",
        "message": message,
        "sender_id": sender_id,
        "timestamp": datetime.now().isoformat()
    }, receiver_id)


async def broadcast_project_message(project_id: int, message: dict, sender_id: int):
    """Broadcast project chat message to all project members."""
    await manager.broadcast_to_project({
        "type": "project_message",
        "message": message,
        "project_id": project_id,
        "timestamp": datetime.now().isoformat()
    }, project_id, exclude_user_id=sender_id)
