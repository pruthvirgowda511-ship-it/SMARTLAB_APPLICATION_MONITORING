"""
Integration Test Suite: Permanent Student PC Registration & Session Assignment
Verifies:
1. Registration before any lab session starts:
   - Student workstations register with the server.
   - Workstations persist permanently in SQLite.
   - Teacher dashboard displays registered workstations even with NO active session.
   - Workstation status displays as 'Registered – Waiting for Session' with accurate online/offline state.
   - Monitoring is paused and 0 violations are reported.
2. Lab session activation & assignment:
   - Teacher creates active session.
   - Teacher assigns registered PC to the session.
   - Assigned PC receives allowed application whitelist on heartbeat.
   - Monitoring begins only for assigned PC; unassigned PCs remain in waiting mode.
   - Violation is detected and logged under the teacher's session when an unapproved app is used.
3. Lab session termination:
   - Teacher ends the session.
   - Monitoring ceases for all session workstations.
   - Workstation registrations and hardware records are preserved permanently.
   - Workstation status cleanly reverts to 'Registered – Waiting for Session'.
   - Available to be assigned to future sessions.
4. Multi-teacher isolation:
   - When Teacher 2 logs in, Teacher 2 cannot view or assign workstations actively assigned to Teacher 1.
   - When Teacher 1's session concludes, workstations become available for subsequent sessions.
"""

import os
import sys
import time
from typing import Dict, Any

sys.path.insert(0, os.path.abspath("."))

from server.app import app
from server.database import (
    create_teacher, create_session, end_session,
    get_all_students, get_student_by_id, get_violations,
    get_active_session, cleanup_stale_sessions,
    get_registered_workstations, assign_student_to_session,
    unassign_student_from_session, assign_all_online_students_to_session
)
from student_standalone_agent import StudentAgent
from werkzeug.security import generate_password_hash

def run_tests():
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    print("=" * 70)
    print("INTEGRATION TEST: PERMANENT STUDENT PC REGISTRATION & ASSIGNMENT")
    print("=" * 70)

    ts = int(time.time())
    cleanup_stale_sessions()

    # 1. Setup Teachers
    pwd = generate_password_hash("TeacherSecurePass@2026")
    t1_email = f"prof.alpha_{ts}@smartlab.edu"
    t2_email = f"prof.beta_{ts}@smartlab.edu"
    teacher1_id = create_teacher("Prof. Alpha", t1_email, pwd, "Computer Science")
    teacher2_id = create_teacher("Prof. Beta", t2_email, pwd, "Information Science")
    print(f"[Setup] Teacher 1 (ID {teacher1_id}) and Teacher 2 (ID {teacher2_id}) created.")

    # -------------------------------------------------------------------------
    # PART 1: Register Student PCs Before ANY Session Starts
    # -------------------------------------------------------------------------
    print("\n--- PART 1: PC Registration Before Any Session Starts ---")
    pc1_id = f"PC-LAB-01_{ts}"
    pc2_id = f"PC-LAB-02_{ts}"

    # PC 1 registers
    r1 = client.post("/api/agent/register", json={
        "student_id": pc1_id,
        "student_name": "Alice Smith",
        "roll_number": "CS-101",
        "hostname": "WORKSTATION-01",
        "ip_address": "192.168.1.101",
        "os_info": "Windows 11 Pro",
        "status": "Active" # Agent default, server maps to waiting when unassigned
    })
    r1_json = r1.get_json() or {}
    assert r1.status_code == 200, f"PC 1 registration failed: {r1_json}"
    assert r1_json.get("active_session") is None, "Should have no active session before session starts"
    print(f"[Pass] PC 1 registered: {r1_json.get('message')}")

    # PC 2 registers
    r2 = client.post("/api/agent/register", json={
        "student_id": pc2_id,
        "student_name": "Bob Jones",
        "roll_number": "CS-102",
        "hostname": "WORKSTATION-02",
        "ip_address": "192.168.1.102",
        "os_info": "Windows 11 Pro",
        "status": "Active"
    })
    r2_json = r2.get_json() or {}
    assert r2.status_code == 200, f"PC 2 registration failed: {r2_json}"
    assert r2_json.get("active_session") is None, "Should have no active session before session starts"
    print(f"[Pass] PC 2 registered: {r2_json.get('message')}")

    # Verify Database Persistence
    pc1_db = get_student_by_id(pc1_id)
    pc2_db = get_student_by_id(pc2_id)
    assert pc1_db is not None and pc1_db["hostname"] == "WORKSTATION-01", "PC 1 record missing in DB"
    assert pc2_db is not None and pc2_db["hostname"] == "WORKSTATION-02", "PC 2 record missing in DB"
    assert pc1_db["status"] == "Registered – Waiting for Session", f"Unexpected status: {pc1_db['status']}"
    assert pc1_db["session_id"] is None, "session_id should be NULL before assignment"
    print("[Pass] Workstations permanently stored in SQLite with status 'Registered – Waiting for Session'")

    # Teacher 1 visits Dashboard when NO session is active
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher1_id
        sess["teacher_name"] = "Prof. Alpha"
        sess["teacher_email"] = t1_email

    dash_res = client.get("/api/dashboard/stats")
    dash_json = dash_res.get_json() or {}
    assert dash_json.get("active_session") is None, "Should report no active session"
    assert dash_json.get("total_students", 0) >= 2, f"Dashboard should show registered PCs, got {dash_json.get('total_students')}"
    assert dash_json.get("online_count", 0) >= 2, f"Dashboard should show online PCs, got {dash_json.get('online_count')}"
    assert dash_json.get("violating_count", 0) == 0, "No violations should exist before session"

    dash_pcs = {s["student_id"]: s for s in dash_json.get("students", [])}
    assert pc1_id in dash_pcs, "PC 1 must appear on dashboard"
    assert pc2_id in dash_pcs, "PC 2 must appear on dashboard"
    assert dash_pcs[pc1_id]["display_status"] == "Registered – Waiting for Session", f"Status mismatch: {dash_pcs[pc1_id]['display_status']}"
    assert dash_pcs[pc1_id]["is_online"] is True, "PC 1 should be online"
    assert dash_pcs[pc1_id]["is_assigned"] is False, "PC 1 should not be assigned yet"
    print("[Pass] Teacher Dashboard correctly displays all registered PCs as 'Registered – Waiting for Session' with NO active session")

    # Verify Student Agent Monitoring Paused & No Violations Allowed
    agent1 = StudentAgent(server_url="http://localhost:5000", student_name="Alice Smith", roll_number="CS-101")
    agent1.student_id = pc1_id
    agent1._update_session(None)
    scan = agent1.scan_applications()
    assert len(scan["violations"]) == 0, "Scan must not generate violations when no session is active"

    # Attempting violation post directly while unassigned must be rejected
    v_res = client.post("/api/agent/violation", json={
        "student_id": pc1_id,
        "app_name": "game.exe"
    })
    assert v_res.status_code == 400, "Violations must be rejected when PC is not assigned to an active session"
    print("[Pass] Application monitoring is paused and violation submission rejected for unassigned PC")

    # -------------------------------------------------------------------------
    # PART 2: Teacher Starts Lab Session & Assigns PC
    # -------------------------------------------------------------------------
    print("\n--- PART 2: Teacher Starts Lab Session & Assigns PC ---")
    sess1_id = create_session(
        name="Advanced Python Lab",
        course_code="CS401",
        room="Room 305",
        teacher_name="Prof. Alpha",
        allowed_apps=["code.exe", "python.exe"],
        teacher_id=teacher1_id,
        set_active=True
    )
    print(f"[Setup] Teacher 1 created Session #{sess1_id}")

    # Teacher assigns PC 1 to Session 1
    assign_res = client.post(f"/sessions/{sess1_id}/assign_pc", json={
        "student_id": pc1_id
    })
    assign_json = assign_res.get_json() or {}
    assert assign_res.status_code == 200 and assign_json.get("success"), f"Assignment failed: {assign_json}"
    print(f"[Pass] PC 1 successfully assigned to Session #{sess1_id}")

    # PC 1 sends heartbeat -> should receive Session 1 & whitelist
    hb1_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc1_id,
        "status": "Active",
        "current_app": "code.exe",
        "current_window": "VS Code",
        "running_apps": ["code.exe"]
    })
    hb1_json = hb1_res.get_json() or {}
    assert hb1_json.get("session_id") == sess1_id, f"Expected session {sess1_id}, got {hb1_json.get('session_id')}"
    active_s = hb1_json.get("active_session")
    assert active_s is not None and "code.exe" in active_s.get("allowed_apps_list", []), "Allowed apps not delivered"
    agent1._update_session(active_s)
    assert "code.exe" in agent1.allowed_apps and "python.exe" in agent1.allowed_apps
    print("[Pass] Assigned PC 1 received session whitelist ('code.exe', 'python.exe')")

    # PC 1 triggers a violation by switching to an unapproved app ('spotify.exe')
    v_report_res = client.post("/api/agent/violation", json={
        "student_id": pc1_id,
        "session_id": sess1_id,
        "app_name": "spotify.exe",
        "window_title": "Spotify Music",
        "pid": 4321
    })
    v_report_json = v_report_res.get_json() or {}
    assert v_report_res.status_code == 200 and v_report_json.get("success"), f"Violation failed: {v_report_json}"
    print(f"[Pass] Violation recorded for assigned PC 1: {v_report_json}")

    # Dashboard check under Teacher 1
    dash1_res = client.get("/api/dashboard/stats")
    dash1_json = dash1_res.get_json() or {}
    dash1_pcs = {s["student_id"]: s for s in dash1_json.get("students", [])}
    assert dash1_pcs[pc1_id]["is_assigned"] is True, "PC 1 must be marked assigned"
    assert dash1_pcs[pc1_id]["display_status"] == "Violating", f"PC 1 status: {dash1_pcs[pc1_id]['display_status']}"
    assert dash1_pcs[pc1_id]["violation_count"] >= 1, "PC 1 should have violation count >= 1"
    assert dash1_pcs[pc2_id]["is_assigned"] is False, "PC 2 must remain unassigned"
    assert dash1_pcs[pc2_id]["display_status"] == "Registered – Waiting for Session", f"PC 2 status: {dash1_pcs[pc2_id]['display_status']}"
    print("[Pass] Dashboard correctly shows PC 1 as Assigned (Violating) and PC 2 as Available (Waiting for Session)")

    # -------------------------------------------------------------------------
    # PART 3: Teacher Ends Session -> Permanent Retention & Waiting State
    # -------------------------------------------------------------------------
    print("\n--- PART 3: Session Concludes & State Reset ---")
    end_session(sess1_id)
    print(f"[Action] Session #{sess1_id} ended by teacher")

    # PC 1 sends heartbeat after session ended
    post_hb = client.post("/api/agent/heartbeat", json={
        "student_id": pc1_id,
        "status": "Active"
    })
    post_hb_json = post_hb.get_json() or {}
    assert post_hb_json.get("active_session") is None, "PC 1 should have no active session after end"
    agent1._update_session(post_hb_json.get("active_session"))
    assert agent1.active_session is None, "Agent must return to standby mode"
    assert len(agent1.allowed_apps) == 0, "Agent whitelist must be empty"
    print("[Pass] Student agent monitoring stopped and whitelist cleared")

    # Verify SQLite permanence: PC records STILL exist!
    pc1_after = get_student_by_id(pc1_id)
    pc2_after = get_student_by_id(pc2_id)
    assert pc1_after is not None and pc1_after["student_name"] == "Alice Smith", "PC 1 data lost!"
    assert pc2_after is not None and pc2_after["student_name"] == "Bob Jones", "PC 2 data lost!"
    assert pc1_after["session_id"] is None, "PC 1 session_id should be reset to NULL"
    print("[Pass] Student PC registration and hardware records permanently retained in SQLite")

    # Dashboard after session end: shows both PCs as Waiting for Session
    post_dash_res = client.get("/api/dashboard/stats")
    post_dash_json = post_dash_res.get_json() or {}
    post_pcs = {s["student_id"]: s for s in post_dash_json.get("students", [])}
    assert post_pcs[pc1_id]["display_status"] == "Registered – Waiting for Session"
    assert post_pcs[pc2_id]["display_status"] == "Registered – Waiting for Session"
    assert post_dash_json.get("online_count", 0) >= 2
    assert post_dash_json.get("violating_count", 0) == 0
    print("[Pass] Both online PCs display as 'Registered – Waiting for Session' on teacher dashboard")

    # -------------------------------------------------------------------------
    # PART 4: Multi-Teacher Isolation & Subsequent Assignment
    # -------------------------------------------------------------------------
    print("\n--- PART 4: Multi-Teacher Isolation & Future Session Assignment ---")
    # Teacher 2 creates a new session and assigns PC 1
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher2_id
        sess["teacher_name"] = "Prof. Beta"
        sess["teacher_email"] = t2_email

    sess2_id = create_session(
        name="Embedded Systems Lab",
        course_code="ECE302",
        room="Hardware Lab",
        teacher_name="Prof. Beta",
        allowed_apps=["keil.exe"],
        teacher_id=teacher2_id,
        set_active=True
    )
    # Teacher 2 assigns PC 1
    t2_assign_res = client.post(f"/sessions/{sess2_id}/assign_pc", json={
        "student_id": pc1_id
    })
    assert t2_assign_res.status_code == 200, f"Teacher 2 assign failed: {t2_assign_res.get_json()}"
    print(f"[Pass] Teacher 2 successfully assigned previously released PC 1 to Session #{sess2_id}")

    # Now Teacher 1 checks their dashboard
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher1_id
        sess["teacher_name"] = "Prof. Alpha"
        sess["teacher_email"] = t1_email

    t1_check_res = client.get("/api/dashboard/stats")
    t1_check_json = t1_check_res.get_json() or {}
    t1_visible_pcs = [s["student_id"] for s in t1_check_json.get("students", [])]

    # Teacher 1 MUST NOT see PC 1 because PC 1 is currently assigned to Teacher 2's active session!
    assert pc1_id not in t1_visible_pcs, f"Isolation leak: Teacher 1 can see PC 1 which belongs to Teacher 2! {t1_visible_pcs}"
    # Teacher 1 CAN see unassigned PC 2
    assert pc2_id in t1_visible_pcs, f"Teacher 1 should see unassigned PC 2: {t1_visible_pcs}"
    print("[Pass] Strict multi-teacher isolation verified: Teacher 1 cannot see or access PC 1 while assigned to Teacher 2")

    # Cleanup Session 2
    end_session(sess2_id)
    cleanup_stale_sessions()
    print("[Teardown] Test sessions cleaned up cleanly.")

    print("\n" + "=" * 70)
    print("ALL PERMANENT PC REGISTRATION & ASSIGNMENT TESTS PASSED!")
    print("=" * 70)

if __name__ == "__main__":
    run_tests()

