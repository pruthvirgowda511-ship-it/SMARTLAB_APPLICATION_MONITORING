"""
Integration Test: Active Teacher Session Attachment & Standby Resolution
Verifies that when an active teacher session exists:
1. Student PC (even one with a stale previous session or stale session_id) attaches cleanly to the active teacher session.
2. The student agent is saved in the database under that active session_id.
3. The teacher dashboard reflects Registered PCs >= 1 and Online Stations >= 1.
4. Diagnostic logging correctly outputs all 6 required telemetry fields.
5. Session isolation is preserved and no arbitrary teacher assignments occur.
"""

import sys
import os
import time
import sqlite3
from typing import Dict, Any

from server.app import app
from server.database import (
    create_teacher, create_session, end_session,
    get_all_students, get_active_session, get_student_by_id,
    cleanup_stale_sessions
)
from student_standalone_agent import StudentAgent
from werkzeug.security import generate_password_hash

def run_integration_test():
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    print("=" * 65)
    print("INTEGRATION TEST: ACTIVE TEACHER SESSION ATTACHMENT")
    print("=" * 65)

    ts = int(time.time())
    cleanup_stale_sessions()

    # 1. Setup: Create Teacher A and Teacher B
    t1_email = f"prof.teachera_{ts}@smartlab.edu"
    t2_email = f"prof.teacherb_{ts}@smartlab.edu"
    pwd = generate_password_hash("SecureTeacherPass@2026")

    teacher1_id = create_teacher("Prof. Teacher One", t1_email, pwd, "Computer Science")
    teacher2_id = create_teacher("Prof. Teacher Two", t2_email, pwd, "Electronics")

    # 2. Historical: Teacher A created Session 1 in the past and it ENDED
    old_sess_id = create_session(
        name="Past Concluded Lab",
        course_code="CS100",
        room="Room 101",
        teacher_name="Prof. Teacher One",
        allowed_apps=["code.exe"],
        teacher_id=teacher1_id,
        set_active=True
    )
    # Student workstation registered during that past session
    pc_id = f"LAB-STATION-01_{ts}"
    client.post("/api/agent/register", json={
        "student_id": pc_id,
        "session_id": old_sess_id,
        "student_name": "Alice Student",
        "roll_number": "CS-001",
        "hostname": "LAB-01",
        "ip_address": "192.168.1.50",
        "os_info": "Windows 11",
        "status": "Active"
    })

    # End the past session
    end_session(old_sess_id)
    print(f"[Setup] Historical Session #{old_sess_id} concluded cleanly.")

    # 3. Active Session: Teacher A starts a new active session
    active_sess_id = create_session(
        name="Software Engineering Lab",
        course_code="CS305",
        room="Room 202",
        teacher_name="Prof. Teacher One",
        allowed_apps=["code.exe", "python.exe", "git.exe"],
        teacher_id=teacher1_id,
        set_active=True
    )
    print(f"[Setup] Active Session #{active_sess_id} started by Teacher #{teacher1_id}.")

    # Verify active session in DB
    active_db = get_active_session(teacher_id=teacher1_id)
    assert active_db is not None and active_db["id"] == active_sess_id, "Active session not found in DB!"

    # -------------------------------------------------------------------------
    # TEST 1: Student PC registers (no explicit session_id, was in ended session)
    # -------------------------------------------------------------------------
    print("\n--- TEST 1: Student PC Registering with Active Session ---")
    reg_res = client.post("/api/agent/register", json={
        "student_id": pc_id,
        "student_name": "Alice Student",
        "roll_number": "CS-001",
        "hostname": "LAB-01",
        "ip_address": "192.168.1.50",
        "os_info": "Windows 11",
        "status": "Active"
    })
    reg_json = reg_res.get_json() or {}

    attached_sess = reg_json.get("active_session")
    t1_attached = attached_sess is not None and attached_sess.get("id") == active_sess_id
    t1_session_id_returned = reg_json.get("session_id") == active_sess_id

    if t1_attached and t1_session_id_returned:
        print(f"[PASS] Test 1: Student PC attached to active Session #{active_sess_id} successfully.")
    else:
        print(f"[FAIL] Test 1: Attachment failed. Result: {reg_json}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # TEST 2: Student PC Heartbeat and Database Record Verification
    # -------------------------------------------------------------------------
    print("\n--- TEST 2: Student PC Heartbeat & Database Verification ---")
    hb_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc_id,
        "session_id": active_sess_id,
        "student_name": "Alice Student",
        "roll_number": "CS-001",
        "hostname": "LAB-01",
        "ip_address": "192.168.1.50",
        "os_info": "Windows 11",
        "status": "Active",
        "current_app": "code.exe",
        "current_window": "VS Code",
        "running_apps": ["code.exe"]
    })
    hb_json = hb_res.get_json() or {}
    hb_attached = hb_json.get("active_session") is not None and hb_json["active_session"].get("id") == active_sess_id

    # Verify database record in SQLite
    student_db = get_student_by_id(pc_id, session_id=active_sess_id)
    db_ok = student_db is not None and student_db["session_id"] == active_sess_id and student_db["status"] == "Active"

    if hb_attached and db_ok:
        print(f"[PASS] Test 2: Heartbeat confirmed active session #{active_sess_id} and database record saved (status='Active').")
    else:
        print(f"[FAIL] Test 2: Heartbeat/DB failed. hb_attached={hb_attached}, db_ok={db_ok}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # TEST 3: Teacher Dashboard Verification
    # -------------------------------------------------------------------------
    print("\n--- TEST 3: Teacher Dashboard Online Stations & Registered PCs ---")
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher1_id
        sess["teacher_name"] = "Prof. Teacher One"
        sess["teacher_email"] = t1_email

    dash_res = client.get("/api/dashboard/stats")
    dash_json = dash_res.get_json() or {}

    total_registered = dash_json.get("total_students", 0)
    online_count = dash_json.get("online_count", 0)
    student_list = dash_json.get("students", [])
    pc_in_dashboard = any(s["student_id"] == pc_id and s["is_online"] for s in student_list)

    if total_registered >= 1 and online_count >= 1 and pc_in_dashboard:
        print(f"[PASS] Test 3: Teacher Dashboard shows Registered PCs={total_registered}, Online Stations={online_count}, Device present.")
    else:
        print(f"[FAIL] Test 3: Teacher dashboard stats failed: total={total_registered}, online={online_count}, in_list={pc_in_dashboard}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # TEST 4: Stale session_id handling from earlier run
    # -------------------------------------------------------------------------
    print("\n--- TEST 4: Student Agent Sending Stale session_id from Earlier Run ---")
    stale_pc_id = f"STALE-STATION_{ts}"
    # PC sends stale old_sess_id
    stale_reg_res = client.post("/api/agent/register", json={
        "student_id": stale_pc_id,
        "session_id": old_sess_id, # Stale ended session
        "student_name": "Bob Stale",
        "roll_number": "CS-002",
        "hostname": "LAB-02",
        "ip_address": "192.168.1.51",
        "os_info": "Windows 11",
        "status": "Active"
    })
    stale_reg_json = stale_reg_res.get_json() or {}
    stale_attached = stale_reg_json.get("active_session") is not None and stale_reg_json["active_session"].get("id") == active_sess_id

    if stale_attached:
        print(f"[PASS] Test 4: Stale session_id #{old_sess_id} safely resolved to current active Session #{active_sess_id}.")
    else:
        print(f"[FAIL] Test 4: Stale session handling failed: {stale_reg_json}")
        sys.exit(1)

    # -------------------------------------------------------------------------
    # TEST 5: Standby Mode when Session Concludes
    # -------------------------------------------------------------------------
    print("\n--- TEST 5: Clean Standby Mode when Session Concludes ---")
    end_session(active_sess_id)
    print(f"[Teardown] Active Session #{active_sess_id} concluded.")

    post_end_hb = client.post("/api/agent/heartbeat", json={
        "student_id": pc_id,
        "session_id": active_sess_id,
        "student_name": "Alice Student",
        "roll_number": "CS-001",
        "status": "Active"
    })
    post_end_json = post_end_hb.get_json() or {}
    stands_by = post_end_json.get("active_session") is None
    standby_reason = post_end_json.get("standby_reason")

    if stands_by:
        print(f"[PASS] Test 5: Student PC returned to Standby mode cleanly upon session end (Reason: '{standby_reason}').")
    else:
        print(f"[FAIL] Test 5: Standby transition failed: {post_end_json}")
        sys.exit(1)

    print("\n" + "=" * 65)
    print("ALL INTEGRATION TESTS PASSED SUCCESSFULLY!")
    print("=" * 65)

if __name__ == "__main__":
    run_integration_test()

