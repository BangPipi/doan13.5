// === CONFIG ===
const API_URL = 'http://localhost:8000';
const N8N_WEBHOOK_URL = 'http://localhost:5678/webhook';

// === STATE ===
let projects = [];
let tasks = [];
let users = [];
let timeEntries = [];

// === INIT ===
document.addEventListener('DOMContentLoaded', () => {
    initNavigation();
    checkApiConnection();
    loadDashboard();
    loadProjects();
    loadUsers();
    loadTasks();
    loadTimeEntries();
    loadEmailSettings();
});

// === NAVIGATION ===
function initNavigation() {
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const page = item.dataset.page;
            showPage(page);
        });
    });
}

function showPage(pageName) {
    // Update nav
    document.querySelectorAll('.nav-item').forEach(item => {
        item.classList.toggle('active', item.dataset.page === pageName);
    });
    
    // Update pages
    document.querySelectorAll('.page').forEach(page => {
        page.classList.toggle('active', page.id === `page-${pageName}`);
    });
    
    // Refresh data
    switch(pageName) {
        case 'dashboard': loadDashboard(); break;
        case 'projects': loadProjects(); break;
        case 'tasks': loadTasks(); break;
        case 'time': loadTimeEntries(); break;
        case 'team': loadUsers(); break;
        case 'reports': loadProjects(); break;
    }
}

// === API HELPERS ===
async function api(endpoint, options = {}) {
    const url = `${API_URL}${endpoint}`;
    const config = {
        headers: { 'Content-Type': 'application/json' },
        ...options
    };
    if (config.body && typeof config.body === 'object') {
        config.body = JSON.stringify(config.body);
    }
    
    const response = await fetch(url, config);
    if (!response.ok) {
        const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
        throw new Error(error.detail || response.statusText);
    }
    return response.json();
}

async function checkApiConnection() {
    const statusDot = document.querySelector('.status-dot');
    const statusText = document.getElementById('api-status-text');
    
    try {
        await api('/health');
        statusDot.classList.add('connected');
        statusDot.classList.remove('error');
        statusText.textContent = 'API Connected';
    } catch (e) {
        statusDot.classList.add('error');
        statusDot.classList.remove('connected');
        statusText.textContent = 'API Offline';
    }
}

// === TOAST ===
function showToast(message, type = 'success') {
    const toast = document.getElementById('toast');
    toast.textContent = message;
    toast.className = `toast show ${type}`;
    setTimeout(() => toast.classList.remove('show'), 3000);
}

// === MODALS ===
function showModal(id) {
    document.getElementById(id).classList.add('show');
}

function hideModal(id) {
    document.getElementById(id).classList.remove('show');
}

// === DASHBOARD ===
async function loadDashboard() {
    try {
        const data = await api('/dashboard');
        
        document.getElementById('dashboard-stats').innerHTML = `
            <div class="stat-card">
                <span class="icon">📁</span>
                <div class="number">${data.total_projects}</div>
                <div class="label">Projects</div>
            </div>
            <div class="stat-card">
                <span class="icon">✅</span>
                <div class="number">${data.total_tasks}</div>
                <div class="label">Total Tasks</div>
            </div>
            <div class="stat-card">
                <span class="icon">👥</span>
                <div class="number">${data.total_users}</div>
                <div class="label">Team Members</div>
            </div>
            <div class="stat-card">
                <span class="icon">⏱️</span>
                <div class="number">${Math.floor(data.total_minutes_week / 60)}h</div>
                <div class="label">Time This Week</div>
            </div>
        `;
        
        document.getElementById('recent-projects').innerHTML = data.recent_projects.length ? 
            data.recent_projects.map(p => `
                <div class="project-card" onclick="showPage('projects')">
                    <h3>${p.name}</h3>
                    <p>${p.description || 'Không có mô tả'}</p>
                    <div class="project-stats">
                        <span>📋 ${p.task_count || 0} tasks</span>
                    </div>
                </div>
            `).join('') :
            '<div class="empty-state"><div class="icon">📁</div><p>Chưa có project nào</p></div>';
    } catch (e) {
        showToast('Không thể tải dashboard: ' + e.message, 'error');
    }
}

// === PROJECTS ===
async function loadProjects() {
    try {
        projects = await api('/projects');
        
        document.getElementById('projects-list').innerHTML = projects.length ?
            projects.map(p => `
                <div class="project-card" onclick="viewProject(${p.id})">
                    <h3>${p.name}</h3>
                    <p>${p.description || 'Không có mô tả'}</p>
                    <div class="project-stats">
                        <span>📅 ${new Date(p.created_at).toLocaleDateString('vi-VN')}</span>
                    </div>
                </div>
            `).join('') :
            '<div class="empty-state"><div class="icon">📁</div><p>Chưa có project nào. Tạo project đầu tiên!</p></div>';
        
        // Update project selects
        const projectOptions = '<option value="">Chọn project...</option>' + 
            projects.map(p => `<option value="${p.id}">${p.name}</option>`).join('');
        
        ['task-project', 'task-project-filter', 'report-project', 'email-project'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.innerHTML = projectOptions;
        });
    } catch (e) {
        showToast('Không thể tải projects: ' + e.message, 'error');
    }
}

async function createProject(e) {
    e.preventDefault();
    const name = document.getElementById('project-name').value;
    const description = document.getElementById('project-desc').value;
    
    try {
        await api('/projects', {
            method: 'POST',
            body: { name, description }
        });
        hideModal('project-modal');
        document.getElementById('project-form').reset();
        showToast('Tạo project thành công!');
        loadProjects();
        loadDashboard();
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
}

function viewProject(id) {
    document.getElementById('task-project-filter').value = id;
    showPage('tasks');
}

// === TASKS ===
async function loadTasks() {
    const projectId = document.getElementById('task-project-filter')?.value;
    
    try {
        const params = projectId ? `?project_id=${projectId}` : '';
        tasks = await api('/tasks' + params);
        
        const byStatus = { todo: [], doing: [], done: [] };
        tasks.forEach(t => {
            if (byStatus[t.status]) byStatus[t.status].push(t);
        });
        
        ['todo', 'doing', 'done'].forEach(status => {
            document.getElementById(`tasks-${status}`).innerHTML = byStatus[status].length ?
                byStatus[status].map(t => `
                    <div class="task-card" onclick="viewTask(${t.id})">
                        <h4>${t.title}</h4>
                        <div class="task-meta">
                            <span class="task-assignee">${t.assignee_name || 'Chưa gán'}</span>
                            <span class="priority-badge ${t.priority}">${t.priority}</span>
                        </div>
                    </div>
                `).join('') :
                '<div class="empty-state" style="padding:1rem;font-size:0.875rem;">Không có task</div>';
            
            document.getElementById(`count-${status}`).textContent = byStatus[status].length;
        });
        
        // Update task select for time entry
        document.getElementById('time-task').innerHTML = '<option value="">Chọn task...</option>' +
            tasks.map(t => `<option value="${t.id}">${t.title}</option>`).join('');
    } catch (e) {
        showToast('Không thể tải tasks: ' + e.message, 'error');
    }
}

async function createTask(e) {
    e.preventDefault();
    
    const data = {
        project_id: parseInt(document.getElementById('task-project').value),
        title: document.getElementById('task-title').value,
        description: document.getElementById('task-desc').value,
        status: document.getElementById('task-status').value,
        priority: document.getElementById('task-priority').value,
        assignee_id: document.getElementById('task-assignee').value ? parseInt(document.getElementById('task-assignee').value) : null,
        estimate_points: document.getElementById('task-estimate').value ? parseFloat(document.getElementById('task-estimate').value) : null
    };
    
    try {
        // Try n8n webhook first, fallback to direct API
        try {
            await fetch(`${N8N_WEBHOOK_URL}/pp/task`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data)
            });
        } catch {
            await api('/tasks', { method: 'POST', body: data });
        }
        
        hideModal('task-modal');
        document.getElementById('task-form').reset();
        showToast('Tạo task thành công!');
        loadTasks();
        loadDashboard();
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
}

async function viewTask(id) {
    try {
        const task = await api(`/tasks/${id}`);
        // For now, just show a toast with task info
        showToast(`Task: ${task.title} | Total time: ${task.total_minutes || 0} phút`);
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
}

// === USERS ===
async function loadUsers() {
    try {
        users = await api('/users');
        
        document.getElementById('team-list').innerHTML = users.length ?
            users.map(u => `
                <div class="user-card">
                    <div class="user-avatar">${u.name.charAt(0).toUpperCase()}</div>
                    <div class="user-info">
                        <h3>${u.name}</h3>
                        <p>${u.email}</p>
                    </div>
                    <span class="user-role">${u.role}</span>
                </div>
            `).join('') :
            '<div class="empty-state"><div class="icon">👥</div><p>Chưa có thành viên nào</p></div>';
        
        // Update user selects
        const userOptions = '<option value="">Chưa gán</option>' +
            users.map(u => `<option value="${u.id}">${u.name}</option>`).join('');
        
        ['task-assignee', 'time-user'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.innerHTML = userOptions;
        });
    } catch (e) {
        showToast('Không thể tải team: ' + e.message, 'error');
    }
}

async function createUser(e) {
    e.preventDefault();
    
    const data = {
        name: document.getElementById('user-name').value,
        email: document.getElementById('user-email').value,
        role: document.getElementById('user-role').value
    };
    
    try {
        await api('/users', { method: 'POST', body: data });
        hideModal('user-modal');
        document.getElementById('user-form').reset();
        showToast('Thêm thành viên thành công!');
        loadUsers();
        loadDashboard();
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
}

// === TIME ENTRIES ===
async function loadTimeEntries() {
    try {
        timeEntries = await api('/time-entries');
        
        document.getElementById('time-entries-list').innerHTML = timeEntries.length ?
            timeEntries.map(t => {
                const task = tasks.find(tk => tk.id === t.task_id);
                return `
                    <div class="time-entry">
                        <div class="time-entry-info">
                            <h4>${task?.title || `Task #${t.task_id}`}</h4>
                            <p>${t.note || 'Không có ghi chú'} • ${t.entry_date}</p>
                        </div>
                        <div class="time-entry-duration">${Math.floor(t.minutes / 60)}h ${t.minutes % 60}m</div>
                    </div>
                `;
            }).join('') :
            '<div class="empty-state"><div class="icon">⏱️</div><p>Chưa có ghi chép thời gian</p></div>';
    } catch (e) {
        showToast('Không thể tải time entries: ' + e.message, 'error');
    }
}

async function createTimeEntry(e) {
    e.preventDefault();
    
    const data = {
        task_id: parseInt(document.getElementById('time-task').value),
        minutes: parseInt(document.getElementById('time-minutes').value),
        user_id: document.getElementById('time-user').value ? parseInt(document.getElementById('time-user').value) : null,
        note: document.getElementById('time-note').value
    };
    
    try {
        // Try n8n webhook first, fallback to direct API
        try {
            await fetch(`${N8N_WEBHOOK_URL}/pp/time`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data)
            });
        } catch {
            await api('/time-entries', { method: 'POST', body: data });
        }
        
        hideModal('time-modal');
        document.getElementById('time-form').reset();
        showToast('Ghi thời gian thành công!');
        loadTimeEntries();
        loadDashboard();
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
}

// === REPORTS ===
function viewReport() {
    const projectId = document.getElementById('report-project').value;
    if (!projectId) {
        showToast('Vui lòng chọn project', 'error');
        return;
    }
    window.open(`${API_URL}/reports/weekly?project_id=${projectId}`, '_blank');
}

async function saveReport() {
    const projectId = document.getElementById('report-project').value;
    if (!projectId) {
        showToast('Vui lòng chọn project', 'error');
        return;
    }
    
    try {
        const result = await api(`/reports/weekly/save?project_id=${projectId}`, { method: 'POST' });
        showToast(`Đã lưu: ${result.filename}`);
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
}

async function sendReportEmail(e) {
    e.preventDefault();
    
    const projectId = parseInt(document.getElementById('email-project').value);
    const recipientsStr = document.getElementById('email-recipients').value;
    const recipients = recipientsStr ? recipientsStr.split(',').map(s => s.trim()).filter(Boolean) : null;
    
    try {
        const result = await api('/reports/send-email', {
            method: 'POST',
            body: { project_id: projectId, recipient_emails: recipients }
        });
        
        hideModal('email-modal');
        if (result.sent) {
            showToast(`Đã gửi email đến ${result.recipients.join(', ')}`);
        } else {
            showToast('Lỗi: ' + result.error, 'error');
        }
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
}

// === EMAIL SETTINGS ===
async function loadEmailSettings() {
    try {
        const settings = await api('/email-settings');
        document.getElementById('smtp-host').value = settings.smtp_host || '';
        document.getElementById('smtp-port').value = settings.smtp_port || 587;
        document.getElementById('smtp-user').value = settings.smtp_user || '';
        document.getElementById('smtp-pass').value = '';
        document.getElementById('from-email').value = settings.from_email || '';
        document.getElementById('email-enabled').checked = settings.enabled;
    } catch (e) {
        // Ignore if not configured
    }
}

document.getElementById('email-settings-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    
    const data = {
        smtp_host: document.getElementById('smtp-host').value,
        smtp_port: parseInt(document.getElementById('smtp-port').value),
        smtp_user: document.getElementById('smtp-user').value,
        smtp_pass: document.getElementById('smtp-pass').value,
        from_email: document.getElementById('from-email').value,
        enabled: document.getElementById('email-enabled').checked
    };
    
    try {
        await api('/email-settings', { method: 'POST', body: data });
        showToast('Đã lưu cấu hình email');
    } catch (e) {
        showToast('Lỗi: ' + e.message, 'error');
    }
});




