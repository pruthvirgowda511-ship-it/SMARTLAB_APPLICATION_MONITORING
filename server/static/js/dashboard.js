// Smart Lab Dashboard Interactive Controller

let currentStudents = [];
let targetStudentId = null;

document.addEventListener('DOMContentLoaded', () => {
    initSearch();
    startLivePolling();
});

function initSearch() {
    const searchInput = document.getElementById('studentSearchInput');
    if (searchInput) {
        searchInput.addEventListener('input', (e) => {
            const query = e.target.value.toLowerCase().trim();
            const rows = document.querySelectorAll('.student-row');
            rows.forEach(row => {
                const pc = row.dataset.pc || '';
                const room = row.dataset.room || '';
                const name = row.dataset.name || '';
                const roll = row.dataset.roll || '';
                const host = row.dataset.host || '';
                const id = row.dataset.id || '';
                const match = pc.includes(query) || room.includes(query) || name.includes(query) || roll.includes(query) || host.includes(query) || id.includes(query);
                row.style.display = match ? '' : 'none';
            });
        });
    }
}

// Polling interval
let pollTimer = null;
function startLivePolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(fetchDashboardStats, 3000);
}

async function fetchDashboardStats() {
    try {
        const response = await fetch('/api/dashboard/stats');
        if (!response.ok) return;
        const data = await response.json();
        if (data.success) {
            updateDashboardUI(data);
        }
    } catch (err) {
        console.warn("Failed to poll dashboard stats:", err);
    }
}

function updateDashboardUI(data) {
    // 1. Update metric counters
    const onlineEl = document.getElementById('statOnlineCount');
    const violatingEl = document.getElementById('statViolatingCount');
    const totalEl = document.getElementById('statTotalCount');
    const totalViolationsEl = document.getElementById('statTotalViolations');

    if (onlineEl) onlineEl.textContent = data.online_count;
    if (violatingEl) violatingEl.textContent = data.violating_count;
    if (totalEl) totalEl.textContent = data.total_students;
    if (totalViolationsEl && data.stats) totalViolationsEl.textContent = data.stats.total_violations;

    // Cache active session & update allowed whitelist live
    if (data.active_session) {
        window.ACTIVE_SESSION_ID = data.active_session.id;
        if (data.active_session.allowed_apps_list) {
            renderAllowedApps(data.active_session.allowed_apps_list);
        }
    }

    // Cache students
    currentStudents = data.students || [];

    // 2. Refresh student table
    const tbody = document.getElementById('studentsTableBody');
    if (tbody) {
        if (currentStudents.length === 0) {
            tbody.innerHTML = `
            <tr>
                <td colspan="6" style="text-align: center; color: #64748b; padding: 2rem;">
                    <i class="fa-solid fa-laptop-code" style="font-size: 2rem; margin-bottom: 0.5rem; display: block;"></i>
                    No student workstations registered yet. Launch the Student Agent on lab computers to connect.
                </td>
            </tr>`;
        } else {
            const searchQuery = (document.getElementById('studentSearchInput')?.value || '').toLowerCase().trim();
            
            let html = '';
            currentStudents.forEach(s => {
                const isMatch = !searchQuery || 
                    (s.pc_number && s.pc_number.toLowerCase().includes(searchQuery)) ||
                    (s.lab_room && s.lab_room.toLowerCase().includes(searchQuery)) ||
                    (s.student_name && s.student_name.toLowerCase().includes(searchQuery)) ||
                    (s.roll_number && s.roll_number.toLowerCase().includes(searchQuery)) ||
                    (s.hostname && s.hostname.toLowerCase().includes(searchQuery)) ||
                    (s.student_id && s.student_id.toLowerCase().includes(searchQuery));
                
                const displayStyle = isMatch ? '' : 'display: none;';
                
                let statusClass = 'offline';
                let statusIcon = 'fa-power-off';
                if (s.display_status === 'Violating') {
                    statusClass = 'violating';
                    statusIcon = 'fa-circle-exclamation';
                } else if (s.display_status === 'Registered – Waiting for Session' || (!s.is_assigned && s.is_online)) {
                    statusClass = 'waiting';
                    statusIcon = 'fa-clock';
                } else if (s.is_online) {
                    statusClass = 'online';
                    statusIcon = 'fa-circle';
                }
                
                const violationBadge = s.violation_count > 0 
                    ? `<span class="badge badge-danger"><i class="fa-solid fa-triangle-exclamation"></i> ${s.violation_count}</span>` 
                    : `<span class="badge badge-success"><i class="fa-solid fa-check"></i> 0</span>`;
                
                const currentAppText = s.current_app ? `<code style="color: #60a5fa;">${escapeHtml(s.current_app)}</code>` : '<span style="color:#64748b;">Idle / Unknown</span>';

                let assignBtn = '';
                if (window.ACTIVE_SESSION_ID && window.IS_SESSION_OWNER) {
                    if (s.is_assigned) {
                        assignBtn = `<button class="btn btn-outline btn-sm" style="color: #f59e0b; border-color: #f59e0b; padding: 0.2rem 0.5rem; font-size: 0.75rem;" onclick="unassignStudent('${escapeHtml(s.student_id)}')" title="Unassign from Session"><i class="fa-solid fa-link-slash"></i> Unassign</button>`;
                    } else {
                        assignBtn = `<button class="btn btn-primary btn-sm" style="padding: 0.2rem 0.5rem; font-size: 0.75rem;" onclick="assignStudent('${escapeHtml(s.student_id)}')" title="Assign to Session"><i class="fa-solid fa-link"></i> Assign</button>`;
                    }
                }

                const pcDisplay = escapeHtml(s.pc_number || s.student_name || s.hostname || 'PC Client');
                const roomDisplay = escapeHtml(s.lab_room || 'Lab Station');

                html += `
                <tr class="student-row" data-pc="${(s.pc_number || '').toLowerCase()}" data-room="${(s.lab_room || '').toLowerCase()}" data-name="${(s.student_name || '').toLowerCase()}" data-roll="${(s.roll_number || '').toLowerCase()}" data-host="${(s.hostname || '').toLowerCase()}" data-id="${(s.student_id || '').toLowerCase()}" style="${displayStyle}">
                    <td>
                        <div class="student-identity">
                            <span class="student-title">
                                <i class="fa-solid fa-desktop" style="color: #38bdf8; font-size: 0.85rem; margin-right: 0.35rem;"></i>
                                <strong>${pcDisplay}</strong>
                            </span>
                            <span class="student-subtitle">
                                <span class="badge badge-secondary" style="font-size: 0.72rem; padding: 0.15rem 0.45rem;">
                                    <i class="fa-solid fa-door-open" style="font-size: 0.65rem;"></i> ${roomDisplay}
                                </span>
                                &bull; ${escapeHtml(s.hostname || s.student_id)}
                            </span>
                        </div>
                    </td>
                    <td><span style="font-family: monospace; font-size: 0.8rem; color: #94a3b8;">${escapeHtml(s.ip_address || '127.0.0.1')}</span></td>
                    <td>
                        <span class="status-badge ${statusClass}">
                            <i class="fa-solid ${statusIcon}"></i>
                            ${escapeHtml(s.display_status || 'Unknown')}
                        </span>
                    </td>
                    <td>${currentAppText}</td>
                    <td>${violationBadge}</td>
                    <td>
                        <div style="display: flex; gap: 0.4rem; align-items: center; flex-wrap: wrap;">
                            ${assignBtn}
                            <button class="btn btn-outline btn-sm" onclick="openProcessModal('${escapeHtml(s.student_id)}')" title="Inspect Processes">
                                <i class="fa-solid fa-magnifying-glass"></i> Inspect
                            </button>
                            <button class="btn btn-danger btn-sm" onclick="openMessageModal('${escapeHtml(s.student_id)}', '${pcDisplay} (${roomDisplay})')" title="Send Direct Warning">
                                <i class="fa-solid fa-bell"></i> Warn
                            </button>
                            <form method="POST" action="/students/${encodeURIComponent(s.student_id)}/delete" onsubmit="return confirm('Remove this workstation?');" style="display: inline;">
                                <button type="submit" class="btn btn-outline btn-sm" style="color: #ef4444;" title="Remove this record">
                                    <i class="fa-solid fa-trash-can"></i>
                                </button>
                            </form>
                        </div>
                    </td>
                </tr>
                `;
            });
            tbody.innerHTML = html;
        }
    }

    // 3. Update violation stream list
    const streamContainer = document.getElementById('violationStreamList');
    if (streamContainer && data.recent_violations) {
        if (data.recent_violations.length === 0) {
            streamContainer.innerHTML = '<div style="text-align: center; color: #64748b; padding: 2rem;"><i class="fa-solid fa-shield-halved" style="font-size: 2rem; margin-bottom: 0.5rem; display:block;"></i>No violations detected in active session</div>';
        } else {
            let vHtml = '';
            data.recent_violations.forEach(v => {
                const pcMeta = escapeHtml(v.pc_number || v.student_name || v.student_id);
                const roomMeta = escapeHtml(v.lab_room || 'Lab Station');
                vHtml += `
                <div class="violation-item">
                    <div>
                        <div class="violation-header">
                            <span class="violation-app"><i class="fa-solid fa-ban"></i> ${escapeHtml(v.app_name)}</span>
                            <span class="badge badge-danger">${escapeHtml(v.action_taken || 'Warned')}</span>
                        </div>
                        <div class="violation-meta">
                            <strong>${pcMeta}</strong> (${roomMeta} &bull; ${escapeHtml(v.hostname || 'PC')})
                            ${v.window_title ? `&bull; <em>"${escapeHtml(v.window_title.substring(0, 30))}"</em>` : ''}
                        </div>
                    </div>
                    <span style="font-size: 0.72rem; color: #64748b; font-family: monospace;">${escapeHtml(v.timestamp.split(' ')[1] || v.timestamp)}</span>
                </div>
                `;
            });
            streamContainer.innerHTML = vHtml;
        }
    }
}

// MODAL CONTROLS: PROCESS INSPECTOR
function openProcessModal(studentId) {
    const student = currentStudents.find(s => s.student_id === studentId);
    if (!student) return;

    document.getElementById('modalStudentTitle').textContent = `${student.student_name || 'Student'} (${student.roll_number || student.hostname})`;
    
    const appsList = student.running_apps_list || [];
    const listEl = document.getElementById('modalProcessList');
    
    if (appsList.length === 0) {
        listEl.innerHTML = '<p style="color: #94a3b8; font-style: italic;">No user application processes currently active or reported.</p>';
    } else {
        let itemsHtml = '<div style="display: flex; flex-wrap: wrap; gap: 0.5rem;">';
        appsList.forEach(proc => {
            itemsHtml += `
            <div style="background: #0f172a; border: 1px solid #334155; padding: 0.35rem 0.65rem; border-radius: 6px; font-family: monospace; font-size: 0.8rem; display: flex; align-items: center; gap: 0.4rem;">
                <i class="fa-solid fa-cube" style="color: #38bdf8;"></i> ${escapeHtml(proc)}
            </div>`;
        });
        itemsHtml += '</div>';
        listEl.innerHTML = itemsHtml;
    }

    document.getElementById('processModal').classList.add('show');
}

function closeProcessModal() {
    document.getElementById('processModal').classList.remove('show');
}

// MODAL CONTROLS: WARNING MESSAGE
function openMessageModal(studentId = null, studentName = 'Entire Lab') {
    targetStudentId = studentId;
    document.getElementById('messageTargetLabel').textContent = studentId ? `Target: ${studentName}` : 'Target: Broadcast to All Lab PCs';
    document.getElementById('customWarningText').value = studentId 
        ? 'Please close all unauthorized applications immediately. Laboratory activity is being monitored.'
        : 'Teacher Notice: Please remain focused on the lab tasks and keep only approved applications open.';
    document.getElementById('messageModal').classList.add('show');
}

function closeMessageModal() {
    document.getElementById('messageModal').classList.remove('show');
}

async function sendTeacherWarning() {
    const message = document.getElementById('customWarningText').value.trim();
    if (!message) {
        alert("Please enter a warning message.");
        return;
    }

    try {
        const response = await fetch('/api/teacher/send-message', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                student_id: targetStudentId,
                message: message,
                command: 'ALERT'
            })
        });

        const result = await response.json();
        if (result.success) {
            closeMessageModal();
            showToast("Warning successfully dispatched to agent(s)!");
        } else {
            alert("Error sending message: " + (result.error || "Unknown error"));
        }
    } catch (err) {
        console.error("Error sending warning:", err);
        alert("Failed to communicate with server.");
    }
}

// Toast helper
function showToast(text) {
    const toast = document.createElement('div');
    toast.style.position = 'fixed';
    toast.style.bottom = '20px';
    toast.style.right = '20px';
    toast.style.background = '#10b981';
    toast.style.color = '#fff';
    toast.style.padding = '0.75rem 1.25rem';
    toast.style.borderRadius = '8px';
    toast.style.boxShadow = '0 4px 12px rgba(0,0,0,0.4)';
    toast.style.zIndex = '9999';
    toast.style.fontSize = '0.85rem';
    toast.style.display = 'flex';
    toast.style.alignItems = 'center';
    toast.style.gap = '0.5rem';
    toast.innerHTML = `<i class="fa-solid fa-circle-check"></i> ${escapeHtml(text)}`;

    document.body.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transition = 'opacity 0.4s ease';
        setTimeout(() => toast.remove(), 400);
    }, 2800);
}

function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

// -------------------------------------------------------------
// DYNAMIC APPLICATION WHITELIST CONTROLS (REQUIREMENTS 1, 2, 3, 6)
// -------------------------------------------------------------

function renderAllowedApps(appsList) {
    const container = document.getElementById('allowedAppsList');
    if (!container || !Array.isArray(appsList)) return;
    
    // Avoid redrawing if identical to current DOM
    const currentPills = Array.from(container.querySelectorAll('.app-pill')).map(p => p.dataset.app);
    if (JSON.stringify(currentPills) === JSON.stringify(appsList)) return;

    const isOwner = window.IS_SESSION_OWNER === true;
    let html = '';
    appsList.forEach(app => {
        html += `
        <span class="app-pill" data-app="${escapeHtml(app)}">
            <i class="fa-solid fa-check" style="color: #10b981; font-size: 0.7rem;"></i> ${escapeHtml(app)}
            ${isOwner ? `<button type="button" class="btn-remove-app" onclick="removeApplication('${escapeHtml(app)}')" title="Remove '${escapeHtml(app)}' from allowed whitelist">&times;</button>` : ''}
        </span>`;
    });
    container.innerHTML = html;
}

function openAddAppModal() {
    if (!window.IS_SESSION_OWNER) {
        alert("Unauthorized: You can only modify application whitelists for sessions you supervise.");
        return;
    }
    if (!window.ACTIVE_SESSION_ID) {
        alert("No active lab session is running. Please create or start a session first.");
        return;
    }
    const form = document.getElementById('addAppForm');
    if (form) form.reset();
    const errBox = document.getElementById('addAppErrorMsg');
    if (errBox) errBox.style.display = 'none';

    document.getElementById('addAppModal').classList.add('show');
    setTimeout(() => {
        document.getElementById('addAppName')?.focus();
    }, 100);
}

function closeAddAppModal() {
    const modal = document.getElementById('addAppModal');
    if (modal) modal.classList.remove('show');
}

async function submitAddApplication(e) {
    if (e) e.preventDefault();

    if (!window.ACTIVE_SESSION_ID) {
        alert("No active session ID found.");
        return;
    }

    const appNameInput = document.getElementById('addAppName');
    const exeNameInput = document.getElementById('addAppExecutable');
    const descInput = document.getElementById('addAppDescription');
    const errBox = document.getElementById('addAppErrorMsg');
    const errText = document.getElementById('addAppErrorText');
    const submitBtn = document.getElementById('btnAddAppSubmit');

    const appName = appNameInput.value.trim();
    const executableName = exeNameInput.value.trim();
    const description = descInput ? descInput.value.trim() : '';

    if (!appName || !executableName) {
        if (errBox && errText) {
            errText.textContent = "Please fill in both Application Name and Executable Name.";
            errBox.style.display = 'block';
        }
        return;
    }

    submitBtn.disabled = true;
    submitBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Adding...';

    try {
        const response = await fetch(`/sessions/${window.ACTIVE_SESSION_ID}/apps/add`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: JSON.stringify({
                app_name: appName,
                executable_name: executableName,
                description: description
            })
        });

        const data = await response.json();

        if (response.ok && data.success) {
            closeAddAppModal();
            renderAllowedApps(data.allowed_apps);
            showToast(data.message || `Added ${executableName} to allowed whitelist!`);
        } else {
            if (errBox && errText) {
                errText.textContent = data.message || "Failed to add application.";
                errBox.style.display = 'block';
            } else {
                alert(data.message || "Error adding application.");
            }
        }
    } catch (err) {
        console.error("Error adding application:", err);
        if (errBox && errText) {
            errText.textContent = "Network error connecting to lab server.";
            errBox.style.display = 'block';
        }
    } finally {
        submitBtn.disabled = false;
        submitBtn.innerHTML = '<i class="fa-solid fa-plus"></i> Add Application';
    }
}

async function removeApplication(executableName) {
    if (!window.IS_SESSION_OWNER) {
        alert("Unauthorized: You can only modify application whitelists for sessions you supervise.");
        return;
    }
    if (!window.ACTIVE_SESSION_ID) {
        alert("No active session ID found.");
        return;
    }

    const confirmMsg = `Remove '${executableName}' from the allowed applications list?\n\nConnected student workstations will immediately flag this program as unauthorized if opened.`;
    if (!confirm(confirmMsg)) return;

    try {
        const response = await fetch(`/sessions/${window.ACTIVE_SESSION_ID}/apps/remove`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: JSON.stringify({
                executable_name: executableName
            })
        });

        const data = await response.json();

        if (response.ok && data.success) {
            renderAllowedApps(data.allowed_apps);
            showToast(`Removed '${executableName}' from allowed whitelist.`);
        } else {
            alert(data.message || "Failed to remove application.");
        }
    } catch (err) {
        console.error("Error removing application:", err);
        alert("Network error communicating with lab server.");
    }
}

async function assignStudent(studentId) {
    if (!window.ACTIVE_SESSION_ID) {
        alert("No active session running.");
        return;
    }
    try {
        const resp = await fetch(`/sessions/${window.ACTIVE_SESSION_ID}/assign_pc`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ student_id: studentId })
        });
        const data = await resp.json();
        if (data.success) {
            fetchDashboardStats();
            showToast(`Workstation '${studentId}' assigned to session.`);
        } else {
            alert(data.error || "Failed to assign workstation.");
        }
    } catch (err) {
        console.error("Assign error:", err);
    }
}

async function unassignStudent(studentId) {
    if (!window.ACTIVE_SESSION_ID) return;
    try {
        const resp = await fetch(`/sessions/${window.ACTIVE_SESSION_ID}/unassign_pc`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ student_id: studentId })
        });
        const data = await resp.json();
        if (data.success) {
            fetchDashboardStats();
            showToast(`Workstation '${studentId}' unassigned.`);
        } else {
            alert(data.error || "Failed to unassign workstation.");
        }
    } catch (err) {
        console.error("Unassign error:", err);
    }
}

async function assignAllOnline() {
    if (!window.ACTIVE_SESSION_ID) {
        alert("No active session running.");
        return;
    }
    try {
        const resp = await fetch(`/sessions/${window.ACTIVE_SESSION_ID}/assign_all_online`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' }
        });
        const data = await resp.json();
        if (data.success) {
            fetchDashboardStats();
            showToast(data.message || "Online workstations assigned.");
        } else {
            alert(data.error || "Failed to assign online workstations.");
        }
    } catch (err) {
        console.error("Assign all error:", err);
    }
}
