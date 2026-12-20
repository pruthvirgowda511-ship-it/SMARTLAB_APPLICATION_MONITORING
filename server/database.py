import sqlite3
import json
import os
import re
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from werkzeug.security import generate_password_hash, check_password_hash

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smart_lab.db")

def get_db_connection():
    """Returns a SQLite connection with row factory configured as dictionary-like Row objects."""
    conn = sqlite3.connect(DB_FILE, timeout=20.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    return conn

def init_db():
    """Initialize database tables, run schema migrations, and seed default teacher and presets if empty."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Teachers table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS teachers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        department TEXT DEFAULT '',
        created_at TEXT NOT NULL
    );
    """)

    # Sessions table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        teacher_id INTEGER,
        name TEXT NOT NULL,
        course_code TEXT DEFAULT '',
        room TEXT DEFAULT '',
        teacher_name TEXT DEFAULT '',
        allowed_apps TEXT NOT NULL,
        auto_kill INTEGER DEFAULT 0,
        is_active INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        ended_at TEXT,
        FOREIGN KEY (teacher_id) REFERENCES teachers(id)
    );
    """)

    # Check if teacher_id column exists in sessions (migration for existing DBs)
    cursor.execute("PRAGMA table_info(sessions)")
    columns = [col["name"] for col in cursor.fetchall()]
    if "teacher_id" not in columns:
        cursor.execute("ALTER TABLE sessions ADD COLUMN teacher_id INTEGER REFERENCES teachers(id)")

    # Students table (with session_id, pc_number, lab_room)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS students (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER,
        student_id TEXT NOT NULL,
        pc_number TEXT DEFAULT '',
        lab_room TEXT DEFAULT '',
        student_name TEXT DEFAULT 'Student',
        roll_number TEXT DEFAULT '',
        hostname TEXT DEFAULT '',
        ip_address TEXT DEFAULT '',
        os_info TEXT DEFAULT '',
        status TEXT DEFAULT 'Offline',
        current_app TEXT DEFAULT '',
        current_window TEXT DEFAULT '',
        running_apps TEXT DEFAULT '[]',
        last_heartbeat TEXT,
        registered_at TEXT,
        FOREIGN KEY (session_id) REFERENCES sessions(id)
    );
    """)

    # Safe migration: if students table is missing session_id, pc_number, or lab_room
    cursor.execute("PRAGMA table_info(students)")
    student_cols = [col["name"] for col in cursor.fetchall()]
    if "session_id" not in student_cols:
        cursor.execute("PRAGMA foreign_keys = OFF;")
        cursor.execute("""
        CREATE TABLE students_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER,
            student_id TEXT NOT NULL,
            pc_number TEXT DEFAULT '',
            lab_room TEXT DEFAULT '',
            student_name TEXT DEFAULT 'Student',
            roll_number TEXT DEFAULT '',
            hostname TEXT DEFAULT '',
            ip_address TEXT DEFAULT '',
            os_info TEXT DEFAULT '',
            status TEXT DEFAULT 'Offline',
            current_app TEXT DEFAULT '',
            current_window TEXT DEFAULT '',
            running_apps TEXT DEFAULT '[]',
            last_heartbeat TEXT,
            registered_at TEXT,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );
        """)
        cursor.execute("""
        INSERT INTO students_new (id, session_id, student_id, pc_number, lab_room, student_name, roll_number, hostname, ip_address, os_info, status, current_app, current_window, running_apps, last_heartbeat, registered_at)
        SELECT s.id, 
               COALESCE((SELECT session_id FROM violations WHERE student_id = s.student_id ORDER BY id DESC LIMIT 1), 
                        (SELECT id FROM sessions WHERE is_active = 1 ORDER BY id DESC LIMIT 1)),
               s.student_id, '', '', s.student_name, s.roll_number, s.hostname, s.ip_address, s.os_info, s.status, s.current_app, s.current_window, s.running_apps, s.last_heartbeat, s.registered_at
        FROM students s;
        """)
        cursor.execute("DROP TABLE students;")
        cursor.execute("ALTER TABLE students_new RENAME TO students;")
        cursor.execute("PRAGMA foreign_keys = ON;")

    cursor.execute("PRAGMA table_info(students)")
    student_cols = [col["name"] for col in cursor.fetchall()]
    if "pc_number" not in student_cols:
        cursor.execute("ALTER TABLE students ADD COLUMN pc_number TEXT DEFAULT ''")
    if "lab_room" not in student_cols:
        cursor.execute("ALTER TABLE students ADD COLUMN lab_room TEXT DEFAULT ''")

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_students_session_student ON students (session_id, student_id);")

    # Violations table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS violations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER,
        student_id TEXT NOT NULL,
        pc_number TEXT DEFAULT '',
        lab_room TEXT DEFAULT '',
        app_name TEXT NOT NULL,
        window_title TEXT DEFAULT '',
        process_pid INTEGER DEFAULT 0,
        severity TEXT DEFAULT 'Warning',
        status TEXT DEFAULT 'Active',
        action_taken TEXT DEFAULT 'Warning Issued',
        timestamp TEXT NOT NULL,
        FOREIGN KEY (session_id) REFERENCES sessions(id)
    );
    """)

    cursor.execute("PRAGMA table_info(violations)")
    violation_cols = [col["name"] for col in cursor.fetchall()]
    if "pc_number" not in violation_cols:
        cursor.execute("ALTER TABLE violations ADD COLUMN pc_number TEXT DEFAULT ''")
    if "lab_room" not in violation_cols:
        cursor.execute("ALTER TABLE violations ADD COLUMN lab_room TEXT DEFAULT ''")

    # Backfill missing pc_number / lab_room in existing rows
    cursor.execute("""
    UPDATE students 
    SET pc_number = COALESCE(NULLIF(hostname, ''), NULLIF(student_name, ''), student_id),
        lab_room = 'LAB-1'
    WHERE (pc_number IS NULL OR pc_number = '') AND student_id != '';
    """)
    cursor.execute("""
    UPDATE violations 
    SET pc_number = COALESCE((SELECT pc_number FROM students WHERE students.student_id = violations.student_id ORDER BY id DESC LIMIT 1), violations.student_id),
        lab_room = COALESCE((SELECT lab_room FROM students WHERE students.student_id = violations.student_id ORDER BY id DESC LIMIT 1), 'LAB-1')
    WHERE pc_number IS NULL OR pc_number = '';
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_violations_session ON violations (session_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_violations_student ON violations (student_id);")

    # Teacher Messages/Commands
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS teacher_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER,
        student_id TEXT, -- NULL means broadcast to all in session
        message TEXT NOT NULL,
        command TEXT DEFAULT 'ALERT', -- ALERT, TERMINATE_APP, LOCK
        payload TEXT DEFAULT '',
        sent_at TEXT NOT NULL,
        is_read INTEGER DEFAULT 0,
        FOREIGN KEY (session_id) REFERENCES sessions(id)
    );
    """)

    cursor.execute("PRAGMA table_info(teacher_messages)")
    msg_cols = [col["name"] for col in cursor.fetchall()]
    if "session_id" not in msg_cols:
        cursor.execute("ALTER TABLE teacher_messages ADD COLUMN session_id INTEGER REFERENCES sessions(id)")

    # OTP Verifications table for password reset and registration
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS otp_verifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT NOT NULL,
        otp_hash TEXT NOT NULL,
        purpose TEXT NOT NULL, -- 'password_reset' or 'registration'
        payload TEXT DEFAULT '',
        attempts_left INTEGER DEFAULT 5,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        resend_available_at TEXT NOT NULL,
        is_used INTEGER DEFAULT 0
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_otp_lookup ON otp_verifications (email, purpose, is_used);")

    # Session Application Whitelist Audits (Requirement 7)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS session_app_audits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        teacher_id INTEGER,
        teacher_name TEXT DEFAULT '',
        app_name TEXT DEFAULT '',
        executable_name TEXT NOT NULL,
        description TEXT DEFAULT '',
        action TEXT NOT NULL, -- 'ADDED' or 'REMOVED'
        timestamp TEXT NOT NULL,
        FOREIGN KEY (session_id) REFERENCES sessions(id),
        FOREIGN KEY (teacher_id) REFERENCES teachers(id)
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_session_app_audits ON session_app_audits (session_id);")

    conn.commit()

    # Determine default teacher ID if any legitimate teacher exists
    cursor.execute("SELECT id, name FROM teachers ORDER BY id ASC LIMIT 1")
    teacher_row = cursor.fetchone()
    default_teacher_id = teacher_row["id"] if teacher_row else None
    default_teacher_name = teacher_row["name"] if teacher_row else "Lab Supervisor"

    # Invalidate stale orphan messages with NULL session_id so they never leak to student stations
    cursor.execute("UPDATE teacher_messages SET is_read = 1 WHERE session_id IS NULL")
    conn.commit()

    # Seed an initial default session if none exists
    cursor.execute("SELECT COUNT(*) FROM sessions")
    if cursor.fetchone()[0] == 0:
        default_apps = json.dumps([
            "code.exe", "python.exe", "py.exe", "idle.exe", 
            "cmd.exe", "powershell.exe", "windowsterminal.exe",
            "notepad.exe", "calculatorapp.exe", "git.exe"
        ])
        cursor.execute("""
        INSERT INTO sessions (teacher_id, name, course_code, room, teacher_name, allowed_apps, is_active, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 1, ?)
        """, (
            default_teacher_id,
            "Python Programming & Data Structures Lab",
            "CS201",
            "Lab Room 304",
            default_teacher_name,
            default_apps,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))
        conn.commit()

    conn.close()

# ----------------- TEACHER AUTH OPERATIONS -----------------

def create_teacher(name: str, email: str, password_hash: str, department: str = "") -> int:
    """Create a new teacher account in the database."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
    INSERT INTO teachers (name, email, password_hash, department, created_at)
    VALUES (?, ?, ?, ?, ?)
    """, (name.strip(), email.strip().lower(), password_hash, department.strip(), now_str))
    teacher_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return teacher_id

def get_teacher_by_email(email: str) -> Optional[Dict[str, Any]]:
    """Lookup teacher record by email address."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM teachers WHERE LOWER(email) = LOWER(?)", (email.strip(),))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def get_teacher_by_id(teacher_id: int) -> Optional[Dict[str, Any]]:
    """Lookup teacher record by ID."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM teachers WHERE id = ?", (teacher_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def update_teacher_password(email: str, new_password_hash: str) -> bool:
    """Updates password hash for a registered teacher."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE teachers 
    SET password_hash = ? 
    WHERE LOWER(email) = LOWER(?)
    """, (new_password_hash, email.strip()))
    updated = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return updated

# ----------------- OTP & PASSWORD RESET OPERATIONS -----------------

def store_otp(email: str, otp_code: str, purpose: str, payload: Optional[Dict[str, Any]] = None, expiry_minutes: int = 5, cooldown_seconds: int = 60) -> int:
    """
    Securely stores an OTP as a hash with expiration, cooldown, and attempt limits.
    Invalidates any previous active OTPs for the same email and purpose.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    now = datetime.now()
    expires_at = (now + timedelta(minutes=expiry_minutes)).strftime("%Y-%m-%d %H:%M:%S")
    resend_available_at = (now + timedelta(seconds=cooldown_seconds)).strftime("%Y-%m-%d %H:%M:%S")
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")

    # If payload is omitted, inherit from previous active/pending verification if present
    if payload is None:
        cursor.execute("""
        SELECT payload FROM otp_verifications 
        WHERE LOWER(email) = LOWER(?) AND purpose = ? 
        ORDER BY id DESC LIMIT 1
        """, (email.strip(), purpose))
        prev_row = cursor.fetchone()
        if prev_row and prev_row["payload"]:
            try:
                payload = json.loads(prev_row["payload"])
            except Exception:
                pass

    # Invalidate previous unused OTPs for the same email and purpose
    cursor.execute("""
    UPDATE otp_verifications 
    SET is_used = 1 
    WHERE LOWER(email) = LOWER(?) AND purpose = ? AND is_used = 0
    """, (email.strip(), purpose))

    # Securely hash the OTP using Werkzeug PBKDF2/scrypt before storage
    otp_hash = generate_password_hash(otp_code.strip())
    payload_json = json.dumps(payload) if payload else ""

    cursor.execute("""
    INSERT INTO otp_verifications (email, otp_hash, purpose, payload, attempts_left, created_at, expires_at, resend_available_at, is_used)
    VALUES (?, ?, ?, ?, 5, ?, ?, ?, 0)
    """, (email.strip().lower(), otp_hash, purpose, payload_json, created_at, expires_at, resend_available_at))

    otp_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return otp_id

def check_and_consume_otp(email: str, otp_code: str, purpose: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    Verifies the provided OTP against the securely hashed value in the database.
    Checks for expiration, attempt limits, and single-use invalidation.
    Returns (success, message, optional_payload_dict).
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
    SELECT * FROM otp_verifications 
    WHERE LOWER(email) = LOWER(?) AND purpose = ? AND is_used = 0 
    ORDER BY id DESC LIMIT 1
    """, (email.strip(), purpose))
    
    row = cursor.fetchone()
    if not row:
        conn.close()
        return False, "No active verification code found or it has already expired. Please request a new one.", None

    record = dict(row)
    now = datetime.now()
    
    # Check expiry
    try:
        expires_at_dt = datetime.strptime(record["expires_at"], "%Y-%m-%d %H:%M:%S")
    except Exception:
        expires_at_dt = now

    if now > expires_at_dt:
        cursor.execute("UPDATE otp_verifications SET is_used = 1 WHERE id = ?", (record["id"],))
        conn.commit()
        conn.close()
        return False, "The verification code has expired (valid for 5 minutes). Please request a new code.", None

    # Check attempt limits
    attempts_left = record["attempts_left"]
    if attempts_left <= 0:
        cursor.execute("UPDATE otp_verifications SET is_used = 1 WHERE id = ?", (record["id"],))
        conn.commit()
        conn.close()
        return False, "Maximum verification attempts exceeded. Please request a new verification code.", None

    # Check OTP hash match
    is_match = check_password_hash(record["otp_hash"], otp_code.strip())
    
    if not is_match:
        new_attempts = attempts_left - 1
        if new_attempts <= 0:
            cursor.execute("UPDATE otp_verifications SET attempts_left = 0, is_used = 1 WHERE id = ?", (record["id"],))
            conn.commit()
            conn.close()
            return False, "Invalid verification code. You have exceeded the maximum attempts. Please request a new code.", None
        else:
            cursor.execute("UPDATE otp_verifications SET attempts_left = ? WHERE id = ?", (new_attempts, record["id"]))
            conn.commit()
            conn.close()
            return False, f"Invalid verification code. You have {new_attempts} attempt(s) remaining.", None

    # Valid OTP: Invalidate upon successful use
    cursor.execute("UPDATE otp_verifications SET is_used = 1 WHERE id = ?", (record["id"],))
    conn.commit()
    conn.close()

    payload_dict = None
    if record.get("payload"):
        try:
            payload_dict = json.loads(record["payload"])
        except Exception:
            payload_dict = None

    return True, "Verification successful.", payload_dict

def check_resend_cooldown(email: str, purpose: str) -> Tuple[bool, int]:
    """
    Checks if enough time has passed to resend an OTP for cooldown enforcement.
    Returns (can_resend: bool, remaining_seconds: int).
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT resend_available_at FROM otp_verifications 
    WHERE LOWER(email) = LOWER(?) AND purpose = ? 
    ORDER BY id DESC LIMIT 1
    """, (email.strip(), purpose))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return True, 0

    try:
        avail_dt = datetime.strptime(row["resend_available_at"], "%Y-%m-%d %H:%M:%S")
        now = datetime.now()
        if now < avail_dt:
            diff = int((avail_dt - now).total_seconds())
            return False, max(1, diff)
    except Exception:
        pass

    return True, 0

def invalidate_pending_otps(email: str, purpose: str):
    """Explicitly invalidates any pending OTPs for the given email and purpose."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE otp_verifications 
    SET is_used = 1 
    WHERE LOWER(email) = LOWER(?) AND purpose = ?
    """, (email.strip(), purpose))
    conn.commit()
    conn.close()

# ----------------- SESSION OPERATIONS -----------------

def get_active_session(teacher_id: Optional[int] = None, session_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Retrieve currently active session.
    - If session_id is provided, gets that specific session if active.
    - If teacher_id is provided, gets that teacher's active session.
    - If neither is provided, returns an active session only if exactly ONE session is active globally.
      If 0 active sessions or multiple sessions across different teachers are active, returns None to prevent
      attaching students to arbitrary or stale sessions.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    row = None
    if session_id:
        cursor.execute("SELECT * FROM sessions WHERE is_active = 1 AND id = ?", (session_id,))
        row = cursor.fetchone()
    elif teacher_id:
        cursor.execute("SELECT * FROM sessions WHERE is_active = 1 AND teacher_id = ? ORDER BY id DESC LIMIT 1", (teacher_id,))
        row = cursor.fetchone()
    else:
        cursor.execute("SELECT * FROM sessions WHERE is_active = 1 ORDER BY id DESC")
        active_rows = cursor.fetchall()
        if len(active_rows) == 1:
            row = active_rows[0]
        else:
            row = None

    conn.close()
    if row:
        session = dict(row)
        session["allowed_apps_list"] = json.loads(session["allowed_apps"]) if session["allowed_apps"] else []
        return session
    return None

def get_all_sessions(teacher_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Get all lab sessions, optionally filtered by teacher."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if teacher_id:
        cursor.execute("SELECT * FROM sessions WHERE teacher_id = ? ORDER BY id DESC", (teacher_id,))
    else:
        cursor.execute("SELECT * FROM sessions ORDER BY id DESC")
    rows = cursor.fetchall()
    conn.close()
    sessions = []
    for r in rows:
        item = dict(r)
        item["allowed_apps_list"] = json.loads(item["allowed_apps"]) if item["allowed_apps"] else []
        sessions.append(item)
    return sessions

def create_session(name: str, course_code: str, room: str, teacher_name: str, allowed_apps: List[str], teacher_id: Optional[int] = None, auto_kill: bool = False, set_active: bool = True) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    if set_active:
        # Deactivate any previous active sessions for this teacher
        if teacher_id:
            cursor.execute("UPDATE sessions SET is_active = 0, ended_at = ? WHERE teacher_id = ? AND is_active = 1", (now_str, teacher_id))
        else:
            cursor.execute("UPDATE sessions SET is_active = 0, ended_at = ? WHERE is_active = 1", (now_str,))
    
    apps_json = json.dumps([a.strip().lower() for a in allowed_apps if a.strip()])
    
    cursor.execute("""
    INSERT INTO sessions (teacher_id, name, course_code, room, teacher_name, allowed_apps, auto_kill, is_active, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (teacher_id, name, course_code, room, teacher_name, apps_json, 1 if auto_kill else 0, 1 if set_active else 0, now_str))
    
    session_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return session_id

def set_active_session(session_id: int, teacher_id: Optional[int] = None):
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if teacher_id:
        cursor.execute("UPDATE sessions SET is_active = 0, ended_at = ? WHERE teacher_id = ? AND is_active = 1", (now_str, teacher_id))
        # Activate session; if legacy session has NULL teacher_id, assign the activating teacher as owner
        cursor.execute("""
        UPDATE sessions 
        SET is_active = 1,
            ended_at = NULL,
            teacher_id = COALESCE(teacher_id, ?)
        WHERE id = ? AND (teacher_id = ? OR teacher_id IS NULL)
        """, (teacher_id, session_id, teacher_id))
    else:
        cursor.execute("UPDATE sessions SET is_active = 0, ended_at = ? WHERE is_active = 1", (now_str,))
        cursor.execute("UPDATE sessions SET is_active = 1, ended_at = NULL WHERE id = ?", (session_id,))
    conn.commit()
    conn.close()

def end_session(session_id: int):
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("UPDATE sessions SET is_active = 0, ended_at = ? WHERE id = ?", (now_str, session_id))
    # Mark all pending notifications for this ended session as read to prevent posthumous leakage
    cursor.execute("UPDATE teacher_messages SET is_read = 1 WHERE session_id = ?", (session_id,))
    # Keep student device registrations permanently; return workstations to waiting state
    cursor.execute("""
    UPDATE students 
    SET session_id = NULL, 
        status = 'Registered – Waiting for Session' 
    WHERE session_id = ?
    """, (session_id,))
    conn.commit()
    conn.close()

def cleanup_stale_sessions():
    """Safely deactivates leftover active sessions, marking them ended without deleting any records."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
    UPDATE students 
    SET session_id = NULL, 
        status = 'Registered – Waiting for Session' 
    WHERE session_id IN (SELECT id FROM sessions WHERE is_active = 1)
    """)
    cursor.execute("""
    UPDATE sessions 
    SET is_active = 0, 
        ended_at = COALESCE(ended_at, ?) 
    WHERE is_active = 1
    """, (now_str,))
    cursor.execute("UPDATE teacher_messages SET is_read = 1")
    conn.commit()
    conn.close()

def get_session_by_id(session_id: int) -> Optional[Dict[str, Any]]:
    """Retrieve session details by session_id."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        session = dict(row)
        session["allowed_apps_list"] = json.loads(session["allowed_apps"]) if session["allowed_apps"] else []
        return session
    return None

def add_app_to_session(session_id: int, teacher_id: int, app_name: str, executable_name: str, description: str = "") -> Tuple[bool, str, List[str]]:
    """
    Adds a new permitted application to the session whitelist.
    Enforces that only the session-owning teacher can modify it.
    Validates executable name, prevents duplicates, saves permanently to SQLite,
    and logs an audit trail record.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return False, "Lab session not found.", []

    session_data = dict(row)
    sess_owner = session_data.get("teacher_id")

    # Strict ownership check: Disallow modifying sessions without a designated supervising teacher
    if sess_owner is None:
        conn.close()
        return False, "Unauthorized: This lab session has no designated supervising teacher. Please create or activate a session under your teacher account.", []

    # Safe comparison using integer conversion (Requirements 4 & 5)
    try:
        if int(sess_owner) != int(teacher_id):
            conn.close()
            return False, "Unauthorized: You can only modify application whitelists for sessions you supervise.", []
    except (ValueError, TypeError):
        conn.close()
        return False, "Unauthorized: Invalid teacher identity.", []

    # Validation (Requirement 3)
    exe_clean = executable_name.strip().lower()
    app_clean = app_name.strip()
    if not exe_clean:
        conn.close()
        return False, "Executable / process name is required.", []

    # If the user omitted .exe and it has no common extension, normalize to .exe
    if not any(exe_clean.endswith(ext) for ext in [".exe", ".bat", ".cmd", ".py", ".com"]):
        exe_clean = f"{exe_clean}.exe"

    current_apps = json.loads(session_data["allowed_apps"]) if session_data["allowed_apps"] else []
    current_apps_lower = [a.lower().strip() for a in current_apps]

    # Duplicate check (Requirement 3)
    if exe_clean in current_apps_lower:
        conn.close()
        return False, f"Application '{exe_clean}' is already in the allowed whitelist.", current_apps

    # Append to whitelist
    current_apps.append(exe_clean)
    updated_json = json.dumps(current_apps)
    cursor.execute("UPDATE sessions SET allowed_apps = ? WHERE id = ?", (updated_json, session_id))

    # Audit Logging (Requirement 7)
    cursor.execute("SELECT name FROM teachers WHERE id = ?", (teacher_id,))
    t_row = cursor.fetchone()
    teacher_name = t_row["name"] if t_row else "Teacher"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("""
    INSERT INTO session_app_audits (session_id, teacher_id, teacher_name, app_name, executable_name, description, action, timestamp)
    VALUES (?, ?, ?, ?, ?, ?, 'ADDED', ?)
    """, (session_id, teacher_id, teacher_name, app_clean, exe_clean, description.strip(), now_str))

    # Broadcast notification to student agents (Requirement 4)
    display_title = app_clean or exe_clean
    cursor.execute("""
    INSERT INTO teacher_messages (session_id, student_id, message, command, payload, sent_at, is_read)
    VALUES (?, NULL, ?, 'POLICY_UPDATE', ?, ?, 0)
    """, (session_id, f"Session policy updated: '{display_title}' has been approved.", exe_clean, now_str))

    conn.commit()
    conn.close()
    return True, f"Application '{display_title}' ({exe_clean}) successfully added to allowed list.", current_apps

def remove_app_from_session(session_id: int, teacher_id: int, executable_name: str) -> Tuple[bool, str, List[str]]:
    """
    Removes an application from the session whitelist.
    Enforces that only the session-owning teacher can modify it.
    Updates the database and records an audit log.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return False, "Lab session not found.", []

    session_data = dict(row)
    sess_owner = session_data.get("teacher_id")

    # Strict ownership check: Disallow modifying sessions without a designated supervising teacher
    if sess_owner is None:
        conn.close()
        return False, "Unauthorized: This lab session has no designated supervising teacher. Please create or activate a session under your teacher account.", []

    # Safe comparison using integer conversion (Requirements 4 & 5)
    try:
        if int(sess_owner) != int(teacher_id):
            conn.close()
            return False, "Unauthorized: You can only modify application whitelists for sessions you supervise.", []
    except (ValueError, TypeError):
        conn.close()
        return False, "Unauthorized: Invalid teacher identity.", []

    exe_target = executable_name.strip().lower()
    current_apps = json.loads(session_data["allowed_apps"]) if session_data["allowed_apps"] else []
    
    # Filter matching
    new_apps = [a for a in current_apps if a.lower().strip() != exe_target and a.lower().strip() != exe_target.replace('.exe', '')]
    
    if len(new_apps) == len(current_apps):
        conn.close()
        return False, f"Application '{executable_name}' was not found in the allowed list.", current_apps

    updated_json = json.dumps(new_apps)
    cursor.execute("UPDATE sessions SET allowed_apps = ? WHERE id = ?", (updated_json, session_id))

    # Audit Logging (Requirement 7)
    cursor.execute("SELECT name FROM teachers WHERE id = ?", (teacher_id,))
    t_row = cursor.fetchone()
    teacher_name = t_row["name"] if t_row else "Teacher"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("""
    INSERT INTO session_app_audits (session_id, teacher_id, teacher_name, app_name, executable_name, description, action, timestamp)
    VALUES (?, ?, ?, '', ?, '', 'REMOVED', ?)
    """, (session_id, teacher_id, teacher_name, exe_target, now_str))

    # Broadcast notification to student agents (Requirement 6)
    cursor.execute("""
    INSERT INTO teacher_messages (session_id, student_id, message, command, payload, sent_at, is_read)
    VALUES (?, NULL, ?, 'POLICY_UPDATE', ?, ?, 0)
    """, (session_id, f"Session policy updated: '{exe_target}' is no longer permitted.", exe_target, now_str))

    conn.commit()
    conn.close()
    return True, f"Application '{executable_name}' successfully removed from allowed list.", new_apps

def get_session_app_audits(session_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """Retrieve audit history of applications added or removed from sessions."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id:
        cursor.execute("SELECT * FROM session_app_audits WHERE session_id = ? ORDER BY id DESC LIMIT ?", (session_id, limit))
    else:
        cursor.execute("SELECT * FROM session_app_audits ORDER BY id DESC LIMIT ?", (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ----------------- STUDENT OPERATIONS -----------------

def register_or_update_student(student_data: Dict[str, Any]):
    """
    Registers a student PC or updates their live status/heartbeat.
    Associates the workstation record with pc_number and lab_room (Requirement 3 & 4).
    Uses PC Number + Lab Room as the workstation identity, with a stable unique device ID.
    Multiple students may use the same PC without creating duplicate registrations.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    pc_number = (student_data.get("pc_number") or "").strip()
    lab_room = (student_data.get("lab_room") or "").strip()
    student_id = (student_data.get("student_id") or "").strip()

    # Stable unique device ID derivation if student_id not explicitly given
    if not student_id and pc_number and lab_room:
        clean_room = re.sub(r'[^A-Za-z0-9_-]', '', lab_room.upper().replace(' ', '-'))
        clean_pc = re.sub(r'[^A-Za-z0-9_-]', '', pc_number.upper().replace(' ', '-'))
        student_id = f"{clean_room}_{clean_pc}"
    elif not student_id:
        student_id = "UNKNOWN_PC"

    session_id = student_data.get("session_id")
    raw_name = student_data.get("student_name")
    student_name = raw_name.strip() if raw_name else ""
    raw_roll = student_data.get("roll_number")
    roll_number = raw_roll.strip() if raw_roll else ""
    raw_host = student_data.get("hostname")
    hostname = raw_host.strip() if raw_host else ""
    raw_ip = student_data.get("ip_address")
    ip_address = raw_ip.strip() if raw_ip else ""
    raw_os = student_data.get("os_info")
    os_info = raw_os.strip() if raw_os else ""
    
    default_status = "Active" if session_id is not None else "Registered – Waiting for Session"
    status = student_data.get("status") or default_status
    if session_id is None and status == "Active":
        status = "Registered – Waiting for Session"
    current_app = student_data.get("current_app", "")
    current_window = student_data.get("current_window", "")
    running_apps = json.dumps(student_data.get("running_apps", []))

    # Match existing workstation by student_id OR (pc_number and lab_room)
    existing = None
    if session_id is not None:
        cursor.execute("SELECT id FROM students WHERE student_id = ? AND session_id = ?", (student_id, session_id))
        existing = cursor.fetchone()
        if not existing and pc_number and lab_room:
            cursor.execute("SELECT id FROM students WHERE pc_number = ? AND lab_room = ? AND session_id = ?", (pc_number, lab_room, session_id))
            existing = cursor.fetchone()
        if not existing:
            # Check if there is an existing standby or unassigned record for this device
            cursor.execute("""
            SELECT id FROM students 
            WHERE (student_id = ? OR (pc_number != '' AND pc_number = ? AND lab_room = ?)) 
              AND (session_id IS NULL OR status LIKE 'Registered%' OR status = 'Standby') 
            ORDER BY id DESC LIMIT 1
            """, (student_id, pc_number, lab_room))
            existing = cursor.fetchone()
    else:
        cursor.execute("""
        SELECT id FROM students 
        WHERE student_id = ? OR (pc_number != '' AND pc_number = ? AND lab_room = ?) 
        ORDER BY id DESC LIMIT 1
        """, (student_id, pc_number, lab_room))
        existing = cursor.fetchone()

    if existing:
        cursor.execute("""
        UPDATE students SET 
            session_id = ?,
            pc_number = COALESCE(NULLIF(?, ''), pc_number),
            lab_room = COALESCE(NULLIF(?, ''), lab_room),
            student_name = COALESCE(NULLIF(?, ''), student_name, pc_number),
            roll_number = COALESCE(NULLIF(?, ''), roll_number, lab_room),
            hostname = COALESCE(NULLIF(?, ''), hostname),
            ip_address = COALESCE(NULLIF(?, ''), ip_address),
            os_info = COALESCE(NULLIF(?, ''), os_info),
            status = ?,
            current_app = ?,
            current_window = ?,
            running_apps = ?,
            last_heartbeat = ?
        WHERE id = ?
        """, (session_id, pc_number, lab_room, student_name, roll_number, hostname, ip_address, os_info, status, current_app, current_window, running_apps, now_str, existing["id"]))
    else:
        cursor.execute("""
        INSERT INTO students (session_id, student_id, pc_number, lab_room, student_name, roll_number, hostname, ip_address, os_info, status, current_app, current_window, running_apps, last_heartbeat, registered_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (session_id, student_id, pc_number, lab_room, student_name or pc_number or "Workstation", roll_number or lab_room or "", hostname, ip_address, os_info, status, current_app, current_window, running_apps, now_str, now_str))

    conn.commit()
    conn.close()

def get_student_by_id(student_id: str, session_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Retrieve a student workstation record by student_id or pc_number, optionally for a specific session_id."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id is not None:
        cursor.execute("SELECT * FROM students WHERE (student_id = ? OR pc_number = ?) AND session_id = ? ORDER BY id DESC LIMIT 1", (student_id, student_id, session_id))
    else:
        cursor.execute("SELECT * FROM students WHERE student_id = ? OR pc_number = ? ORDER BY id DESC LIMIT 1", (student_id, student_id))
    row = cursor.fetchone()
    conn.close()
    if row:
        s = dict(row)
        s["running_apps_list"] = json.loads(s["running_apps"]) if s["running_apps"] else []
        return s
    return None

def get_all_students(session_id: Optional[int] = None, timeout_seconds: int = 15) -> List[Dict[str, Any]]:
    """
    Retrieve students with live online/offline dynamic status determination based on heartbeat timestamp.
    Requirement 3: When session_id is provided, filters strictly to student PCs registered under that session.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id is not None:
        cursor.execute("SELECT * FROM students WHERE session_id = ? ORDER BY student_name ASC", (session_id,))
    else:
        cursor.execute("SELECT * FROM students ORDER BY student_name ASC")
    rows = cursor.fetchall()
    conn.close()
    
    students = []
    now = datetime.now()

    for r in rows:
        s = dict(r)
        s["running_apps_list"] = json.loads(s["running_apps"]) if s["running_apps"] else []
        
        # Determine offline status if last heartbeat was older than timeout_seconds
        if s["last_heartbeat"]:
            try:
                last_dt = datetime.strptime(s["last_heartbeat"], "%Y-%m-%d %H:%M:%S")
                diff = (now - last_dt).total_seconds()
                s["seconds_since_heartbeat"] = int(diff)
                if diff > timeout_seconds:
                    s["is_online"] = False
                    s["display_status"] = "Offline"
                else:
                    s["is_online"] = True
                    s["display_status"] = s["status"]
            except Exception:
                s["is_online"] = False
                s["display_status"] = "Unknown"
        else:
            s["is_online"] = False
            s["display_status"] = "Offline"

        students.append(s)

    return students

def assign_student_to_session(session_id: int, student_id: str, teacher_id: int) -> Tuple[bool, str]:
    """
    Assigns a registered workstation to a teacher's active lab session.
    Enforces strict teacher ownership and prevents assigning PCs from another teacher's active session.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Verify session exists, is active, and owned by teacher_id
    cursor.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
    sess_row = cursor.fetchone()
    if not sess_row:
        conn.close()
        return False, "Session not found."
    sess = dict(sess_row)
    if not sess.get("is_active"):
        conn.close()
        return False, "Cannot assign workstations to an inactive session."
    if sess.get("teacher_id") is None or int(sess["teacher_id"]) != int(teacher_id):
        conn.close()
        return False, "Unauthorized: You can only assign workstations to sessions you supervise."

    # Check if student PC exists
    cursor.execute("""
    SELECT s.*, sess.teacher_id as active_t_id, sess.is_active as is_sess_active 
    FROM students s 
    LEFT JOIN sessions sess ON s.session_id = sess.id 
    WHERE s.student_id = ? 
    ORDER BY s.id DESC LIMIT 1
    """, (student_id,))
    st_row = cursor.fetchone()
    if not st_row:
        conn.close()
        return False, f"Workstation '{student_id}' is not registered."
    
    st_data = dict(st_row)
    # Check if currently assigned to another teacher's active session
    if st_data.get("session_id") and st_data.get("is_sess_active") == 1:
        if st_data.get("active_t_id") and int(st_data["active_t_id"]) != int(teacher_id):
            conn.close()
            return False, "Conflict: Workstation is currently assigned to another teacher's active session."

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
    UPDATE students 
    SET session_id = ?, 
        status = 'Active',
        last_heartbeat = COALESCE(last_heartbeat, ?)
    WHERE student_id = ?
    """, (session_id, now_str, student_id))
    
    conn.commit()
    conn.close()
    return True, f"Workstation '{student_id}' successfully assigned to session."

def unassign_student_from_session(session_id: int, student_id: str, teacher_id: int) -> Tuple[bool, str]:
    """
    Unassigns a student workstation from an active session, returning it to 'Registered – Waiting for Session'.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
    sess_row = cursor.fetchone()
    if not sess_row:
        conn.close()
        return False, "Session not found."
    sess = dict(sess_row)
    if sess.get("teacher_id") is None or int(sess["teacher_id"]) != int(teacher_id):
        conn.close()
        return False, "Unauthorized: You can only unassign workstations from sessions you supervise."

    cursor.execute("""
    UPDATE students 
    SET session_id = NULL, 
        status = 'Registered – Waiting for Session'
    WHERE student_id = ? AND session_id = ?
    """, (student_id, session_id))

    conn.commit()
    conn.close()
    return True, f"Workstation '{student_id}' unassigned from session."

# Workstation aliases for semantic clarity
assign_workstation_to_session = assign_student_to_session
unassign_workstation_from_session = unassign_student_from_session

def assign_all_online_students_to_session(session_id: int, teacher_id: int, timeout_seconds: int = 15) -> Tuple[bool, str, int]:
    """
    Assigns all currently online and unassigned workstations to the teacher's active session.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
    sess_row = cursor.fetchone()
    if not sess_row:
        conn.close()
        return False, "Session not found.", 0
    sess = dict(sess_row)
    if not sess.get("is_active"):
        conn.close()
        return False, "Cannot assign workstations to an inactive session.", 0
    if sess.get("teacher_id") is None or int(sess["teacher_id"]) != int(teacher_id):
        conn.close()
        return False, "Unauthorized: You can only assign workstations to sessions you supervise.", 0

    now = datetime.now()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    # Fetch all latest workstation records
    cursor.execute("""
    SELECT s.*, sess.is_active as is_sess_active, sess.teacher_id as sess_teacher_id
    FROM students s
    LEFT JOIN sessions sess ON s.session_id = sess.id
    WHERE s.id IN (SELECT MAX(id) FROM students GROUP BY student_id)
    """)
    rows = cursor.fetchall()
    
    assigned_count = 0
    for r in rows:
        item = dict(r)
        # Skip if already assigned to another active session
        if item.get("session_id") and item.get("is_sess_active") == 1:
            continue
        
        # Check if online
        if item.get("last_heartbeat"):
            try:
                last_dt = datetime.strptime(item["last_heartbeat"], "%Y-%m-%d %H:%M:%S")
                if (now - last_dt).total_seconds() <= timeout_seconds:
                    cursor.execute("""
                    UPDATE students 
                    SET session_id = ?, 
                        status = 'Active' 
                    WHERE student_id = ?
                    """, (session_id, item["student_id"]))
                    assigned_count += 1
            except Exception:
                pass

    conn.commit()
    conn.close()
    return True, f"Successfully assigned {assigned_count} online workstation(s) to session.", assigned_count

def get_registered_workstations(teacher_id: Optional[int] = None, session_id: Optional[int] = None, timeout_seconds: int = 15) -> List[Dict[str, Any]]:
    """
    Retrieves all registered workstations in the lab.
    - If teacher_id is provided, excludes workstations actively assigned to another teacher's session.
    - If session_id is provided, marks workstations in this session as is_assigned=True, and other available workstations as is_assigned=False.
    - Accurately computes is_online and display_status.
    - Accurately exposes pc_number and lab_room.
    - When not assigned to an active session, display_status is 'Registered – Waiting for Session' (if online) or 'Offline'.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
    SELECT s.*, sess.name as session_name, sess.teacher_id as session_teacher_id, sess.is_active as session_is_active
    FROM students s
    LEFT JOIN sessions sess ON s.session_id = sess.id
    WHERE s.id IN (SELECT MAX(id) FROM students GROUP BY student_id)
    ORDER BY s.lab_room ASC, s.pc_number ASC, s.student_name ASC, s.hostname ASC
    """)
    rows = cursor.fetchall()
    conn.close()
    
    workstations = []
    now = datetime.now()
    
    for r in rows:
        item = dict(r)
        item["running_apps_list"] = json.loads(item["running_apps"]) if item.get("running_apps") else []
        
        # Ensure pc_number and lab_room fallbacks for existing historical records
        if not item.get("pc_number"):
            item["pc_number"] = item.get("student_name") or item.get("hostname") or item.get("student_id") or "PC"
        if not item.get("lab_room"):
            item["lab_room"] = item.get("roll_number") or "LAB-1"

        # Calculate online status
        is_online = False
        if item.get("last_heartbeat"):
            try:
                last_dt = datetime.strptime(item["last_heartbeat"], "%Y-%m-%d %H:%M:%S")
                diff = (now - last_dt).total_seconds()
                item["seconds_since_heartbeat"] = int(diff)
                if diff <= timeout_seconds:
                    is_online = True
            except Exception:
                pass
        item["is_online"] = is_online

        # Session & isolation checks
        s_sess_id = item.get("session_id")
        s_is_active = bool(s_sess_id and item.get("session_is_active") == 1)
        s_teacher_id = item.get("session_teacher_id")

        # Multi-teacher isolation: Exclude if actively assigned to ANOTHER teacher's active session
        if s_is_active and teacher_id is not None and s_teacher_id is not None:
            try:
                if int(s_teacher_id) != int(teacher_id):
                    continue
            except (ValueError, TypeError):
                continue

        # Assigned state
        if session_id is not None and s_sess_id == session_id and s_is_active:
            item["is_assigned"] = True
            item["assigned_session_id"] = session_id
            if item.get("status") == "Violating":
                item["display_status"] = "Violating"
            elif is_online:
                item["display_status"] = "Active"
            else:
                item["display_status"] = "Offline"
        elif s_is_active:
            # Active under some session (e.g. this teacher's active session when session_id not explicitly given)
            item["is_assigned"] = True
            item["assigned_session_id"] = s_sess_id
            if item.get("status") == "Violating":
                item["display_status"] = "Violating"
            elif is_online:
                item["display_status"] = item.get("status", "Active")
            else:
                item["display_status"] = "Offline"
        else:
            item["is_assigned"] = False
            item["assigned_session_id"] = None
            if is_online:
                item["display_status"] = "Registered – Waiting for Session"
            else:
                item["display_status"] = "Offline"

        workstations.append(item)

    return workstations

# ----------------- VIOLATIONS OPERATIONS -----------------

def record_violation(session_id: Optional[int], student_id: str, app_name: str, window_title: str = "", pid: int = 0, action_taken: str = "Warning Issued", pc_number: str = "", lab_room: str = "") -> int:
    """
    Requirement 2: Every violation is stored with its verified corresponding session_id.
    Includes workstation identity (pc_number and lab_room).
    Never associates a violation with another teacher's session.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if not pc_number or not lab_room:
        cursor.execute("SELECT pc_number, lab_room FROM students WHERE student_id = ? ORDER BY id DESC LIMIT 1", (student_id,))
        st_row = cursor.fetchone()
        if st_row:
            pc_number = pc_number or st_row["pc_number"] or ""
            lab_room = lab_room or st_row["lab_room"] or ""

    cursor.execute("""
    INSERT INTO violations (session_id, student_id, pc_number, lab_room, app_name, window_title, process_pid, severity, status, action_taken, timestamp)
    VALUES (?, ?, ?, ?, ?, ?, ?, 'Warning', 'Active', ?, ?)
    """, (session_id, student_id, pc_number, lab_room, app_name, window_title, pid, action_taken, now_str))

    v_id = cursor.lastrowid
    
    # Update student status to 'Violating' for this session
    if session_id is not None:
        cursor.execute("UPDATE students SET status = 'Violating' WHERE student_id = ? AND session_id = ?", (student_id, session_id))
    else:
        cursor.execute("UPDATE students SET status = 'Violating' WHERE student_id = ?", (student_id,))
    
    conn.commit()
    conn.close()
    return v_id

def get_violations(session_id: Optional[int] = None, teacher_id: Optional[int] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """
    Requirement 3: Retrieve violations filtered by session_id or teacher_id.
    Prevents viewing violations belonging to other teachers.
    Exposes workstation identity (pc_number and lab_room).
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id is not None:
        cursor.execute("""
        SELECT v.*, 
               COALESCE(NULLIF(v.pc_number, ''), s.pc_number, s.student_name, v.student_id) as pc_number,
               COALESCE(NULLIF(v.lab_room, ''), s.lab_room, 'LAB-1') as lab_room,
               s.student_name, s.roll_number, s.hostname, sess.name as session_name 
        FROM violations v
        LEFT JOIN sessions sess ON v.session_id = sess.id
        LEFT JOIN students s ON v.student_id = s.student_id AND (s.session_id = v.session_id OR s.session_id IS NULL)
        WHERE v.session_id = ?
        ORDER BY v.id DESC LIMIT ?
        """, (session_id, limit))
    elif teacher_id is not None:
        cursor.execute("""
        SELECT v.*, 
               COALESCE(NULLIF(v.pc_number, ''), s.pc_number, s.student_name, v.student_id) as pc_number,
               COALESCE(NULLIF(v.lab_room, ''), s.lab_room, 'LAB-1') as lab_room,
               s.student_name, s.roll_number, s.hostname, sess.name as session_name 
        FROM violations v
        JOIN sessions sess ON v.session_id = sess.id
        LEFT JOIN students s ON v.student_id = s.student_id AND (s.session_id = v.session_id OR s.session_id IS NULL)
        WHERE sess.teacher_id = ?
        ORDER BY v.id DESC LIMIT ?
        """, (teacher_id, limit))
    else:
        cursor.execute("""
        SELECT v.*, 
               COALESCE(NULLIF(v.pc_number, ''), s.pc_number, s.student_name, v.student_id) as pc_number,
               COALESCE(NULLIF(v.lab_room, ''), s.lab_room, 'LAB-1') as lab_room,
               s.student_name, s.roll_number, s.hostname, sess.name as session_name
        FROM violations v
        LEFT JOIN sessions sess ON v.session_id = sess.id
        LEFT JOIN students s ON v.student_id = s.student_id AND (s.session_id = v.session_id OR s.session_id IS NULL)
        ORDER BY v.id DESC LIMIT ?
        """, (limit,))

    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_student_violation_counts(session_id: Optional[int] = None) -> Dict[str, int]:
    """Retrieve violation counts grouped by student_id, filtered by session_id."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id is not None:
        cursor.execute("""
        SELECT student_id, COUNT(*) as count 
        FROM violations 
        WHERE session_id = ? 
        GROUP BY student_id
        """, (session_id,))
    else:
        cursor.execute("SELECT student_id, COUNT(*) as count FROM violations GROUP BY student_id")
    
    rows = cursor.fetchall()
    conn.close()
    return {r["student_id"]: r["count"] for r in rows}

def get_violation_statistics(session_id: Optional[int] = None) -> Dict[str, Any]:
    """Generates analytics: top violating apps, hourly trend, total counts filtered by session_id."""
    conn = get_db_connection()
    cursor = conn.cursor()

    query_filter = "WHERE session_id = ?" if session_id is not None else ""
    params = (session_id,) if session_id is not None else ()

    # Total count
    cursor.execute(f"SELECT COUNT(*) FROM violations {query_filter}", params)
    total_violations = cursor.fetchone()[0]

    # Top apps
    cursor.execute(f"""
    SELECT app_name, COUNT(*) as count 
    FROM violations {query_filter}
    GROUP BY app_name 
    ORDER BY count DESC 
    LIMIT 5
    """, params)
    top_apps = [dict(r) for r in cursor.fetchall()]

    conn.close()
    return {
        "total_violations": total_violations,
        "top_apps": top_apps
    }

# ----------------- TEACHER COMMANDS / MESSAGES -----------------

def queue_message(student_id: Optional[str], session_id: Optional[int] = None, message: str = "", command: str = "ALERT", payload: str = ""):
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
    INSERT INTO teacher_messages (student_id, session_id, message, command, payload, sent_at, is_read)
    VALUES (?, ?, ?, ?, ?, ?, 0)
    """, (student_id, session_id, message, command, payload, now_str))
    conn.commit()
    conn.close()

def delete_student(student_id: str, session_id: Optional[int] = None):
    """Remove a student PC from the database, optionally scoped to a session."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id is not None:
        cursor.execute("DELETE FROM students WHERE student_id = ? AND session_id = ?", (student_id, session_id))
        cursor.execute("DELETE FROM violations WHERE student_id = ? AND session_id = ?", (student_id, session_id))
    else:
        cursor.execute("DELETE FROM students WHERE student_id = ?", (student_id,))
        cursor.execute("DELETE FROM violations WHERE student_id = ?", (student_id,))
    conn.commit()
    conn.close()

def clear_all_students(session_id: Optional[int] = None):
    """Remove registered student PCs, optionally scoped to a session."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id is not None:
        cursor.execute("DELETE FROM students WHERE session_id = ?", (session_id,))
    else:
        cursor.execute("DELETE FROM students")
    conn.commit()
    conn.close()

def clear_all_violations(session_id: Optional[int] = None):
    """Clear violation history, optionally scoped to a session."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if session_id is not None:
        cursor.execute("DELETE FROM violations WHERE session_id = ?", (session_id,))
    else:
        cursor.execute("DELETE FROM violations")
    conn.commit()
    conn.close()

def pop_messages_for_student(student_id: str, session_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Retrieve unread messages addressed to this student or broadcast to session/lab, and mark as read."""
    if not session_id:
        return []
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT * FROM teacher_messages 
    WHERE (student_id = ? OR student_id IS NULL OR student_id = '')
      AND session_id = ?
      AND is_read = 0
    ORDER BY id ASC
    """, (student_id, session_id))
    rows = cursor.fetchall()
    messages = [dict(r) for r in rows]

    if messages:
        msg_ids = [m["id"] for m in messages]
        if msg_ids:
            cursor.execute(f"UPDATE teacher_messages SET is_read = 1 WHERE id IN ({','.join(['?']*len(msg_ids))})", msg_ids)
            conn.commit()

    conn.close()
    return messages
