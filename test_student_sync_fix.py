"""
Automated Verification Suite for Student Agent Session Synchronization & Registration Fix
Tests:
1. Start with NO active session:
   - Student registers / heartbeats.
   - Student must be in Waiting / Standby state (active_session = None).
   - Student must NOT receive any old policy announcement or old whitelist.
   - Student scanning pauses; no violations are reported.
2. Teacher 1 starts session (e.g. Session T1):
   - Student automatically detects and attaches to Teacher 1's live session.
   - Student receives allowed apps for Session T1.
   - Teacher 1 dashboard shows this registered student PC.
   - Student opens unapproved app -> violation logged with Session T1.
3. Teacher 2 starts session (e.g. Session T2):
   - Multi-teacher session isolation: Teacher 2 sees ONLY their own session.
   - Teacher 2 does NOT see Teacher 1's student PC or Teacher 1's violation.
   - Explicit assignment / course assignment: Student PC-02 registering for Session T2 connects to Session T2.
   - Teacher 2 dashboard shows PC-02 and does NOT show PC-01.
4. Session Termination:
   - Teacher 1 ends Session T1.
   - Student PC-01 heartbeats: immediately transitions to active_session = None ("Waiting for Teacher to Start a Lab Session").
   - Old whitelist is cleared; old policy is NOT enforced.
   - Old announcements are marked read and NOT displayed after session termination.
"""

import os
import sys
import time

sys.path.insert(0, os.path.abspath("."))

from server.app import app
from server.database import (
    create_teacher, create_session, end_session,
    add_app_to_session, remove_app_from_session,
    get_all_students, get_violations, get_session_by_id,
    get_student_by_id, get_active_session, set_active_session,
    cleanup_stale_sessions
)
from student_standalone_agent import StudentAgent
from werkzeug.security import generate_password_hash

def run_sync_tests():
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    print("==================================================")
    print("TEST SUITE: STUDENT AGENT SESSION SYNC & REGISTRATION")
    print("==================================================\n")

    results = {}
    ts = int(time.time())

    # Ensure no stale zombie sessions exist before test
    cleanup_stale_sessions()

    # Create two test teachers
    pwd = "SecureTeacherPass@2026"
    t1_email = f"prof.one.{ts}@smartlab.edu"
    t2_email = f"prof.two.{ts}@smartlab.edu"
    teacher1_id = create_teacher("Prof. Teacher One", t1_email, generate_password_hash(pwd), "CSE")
    teacher2_id = create_teacher("Prof. Teacher Two", t2_email, generate_password_hash(pwd), "ECE")

    # -------------------------------------------------------------------------
    # SCENARIO 1: Start with NO active session
    # -------------------------------------------------------------------------
    print("--- SCENARIO 1: NO ACTIVE SESSION ---")
    pc_id = f"STUDENT-PC-{ts}"
    agent = StudentAgent(server_url="http://localhost:5000", student_name="John Doe", roll_number="CS-001")
    agent.student_id = pc_id

    # Student registers while no session is running
    reg_res = client.post("/api/agent/register", json={
        "student_id": pc_id,
        "student_name": "John Doe",
        "roll_number": "CS-001",
        "hostname": "LAB-PC-01",
        "ip_address": "192.168.1.10",
        "os_info": "Windows 11",
        "status": "Active"
    })
    reg_json = reg_res.get_json() or {}
    agent._update_session(reg_json.get("active_session"))

    # Heartbeat
    hb_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc_id,
        "student_name": "John Doe",
        "roll_number": "CS-001",
        "hostname": "LAB-PC-01",
        "ip_address": "192.168.1.10",
        "os_info": "Windows 11",
        "status": "Active",
        "current_app": "notepad.exe",
        "current_window": "Notepad",
        "running_apps": ["notepad.exe"]
    })
    hb_json = hb_res.get_json() or {}
    messages = hb_json.get("messages", [])

    # Check that active session is None and no old policy messages received
    no_active_session = reg_json.get("active_session") is None and hb_json.get("active_session") is None
    no_messages = len(messages) == 0
    agent_waiting = agent.active_session is None and len(agent.allowed_apps) == 0

    # Scan applications should return 0 violations because session is not active
    scan = agent.scan_applications()
    no_violations_when_idle = len(scan["violations"]) == 0

    if no_active_session and no_messages and agent_waiting and no_violations_when_idle:
        results["scenario_1_no_session"] = (True, "Student agent remains in waiting state when no session is active; no old policies received.")
        print("[PASS] 1. With no active session, student agent correctly waits; no old session or policy messages delivered.")
    else:
        results["scenario_1_no_session"] = (False, f"reg_sess={reg_json.get('active_session')}, msgs={messages}, agent_sess={agent.active_session}")
        print(f"[FAIL] 1. Failed no-session check: {results['scenario_1_no_session']}")

    # -------------------------------------------------------------------------
    # SCENARIO 2: Teacher 1 starts a lab session
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 2: TEACHER 1 STARTS SESSION ---")
    sess1_id = create_session(
        name="Operating Systems Lab",
        course_code="CS302",
        room="Lab 201",
        teacher_name="Prof. Teacher One",
        allowed_apps=["code.exe", "python.exe"],
        teacher_id=teacher1_id,
        set_active=True
    )
    print(f"Teacher 1 created & activated Session #{sess1_id}")

    # Student PC sends next heartbeat
    hb_sess_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc_id,
        "student_name": "John Doe",
        "roll_number": "CS-001",
        "hostname": "LAB-PC-01",
        "ip_address": "192.168.1.10",
        "os_info": "Windows 11",
        "status": "Active",
        "current_app": "code.exe",
        "current_window": "VS Code",
        "running_apps": ["code.exe"]
    })
    hb_sess_json = hb_sess_res.get_json() or {}
    agent._update_session(hb_sess_json.get("active_session"))

    # Student should now be attached to Session 1
    attached_to_s1 = agent.active_session and agent.active_session.get("id") == sess1_id
    allowed_apps_ok = "code.exe" in agent.allowed_apps and "python.exe" in agent.allowed_apps

    # Check Teacher 1 Dashboard
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher1_id
        sess["teacher_name"] = "Prof. Teacher One"
        sess["teacher_email"] = t1_email

    t1_dash_res = client.get("/api/dashboard/stats")
    t1_dash_json = t1_dash_res.get_json() or {}
    t1_students = t1_dash_json.get("students", [])
    pc_in_t1_dash = any(s["student_id"] == pc_id for s in t1_students)
    t1_counts = t1_dash_json.get("online_count", 0)

    if attached_to_s1 and allowed_apps_ok and pc_in_t1_dash and t1_counts >= 1:
        results["scenario_2_teacher1_session"] = (True, f"Student successfully attached to Teacher 1 Session #{sess1_id}; appears in Teacher 1 dashboard.")
        print(f"[PASS] 2. Student agent attached to Teacher 1 session #{sess1_id} and appears in Teacher 1 dashboard (Online={t1_counts}).")
    else:
        results["scenario_2_teacher1_session"] = (False, f"attached={attached_to_s1}, apps={agent.allowed_apps}, in_dash={pc_in_t1_dash}")
        print(f"[FAIL] 2. Teacher 1 session attachment failed: {results['scenario_2_teacher1_session']}")

    # -------------------------------------------------------------------------
    # SCENARIO 3: Violation logging under Teacher 1 session
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 3: VIOLATION RECORDING ---")
    v_res = client.post("/api/agent/violation", json={
        "student_id": pc_id,
        "session_id": sess1_id,
        "app_name": "game.exe",
        "window_title": "Game Window",
        "pid": 5555,
        "action_taken": "Warning Issued"
    })
    v_json = v_res.get_json() or {}
    violation_saved = v_res.status_code == 200 and v_json.get("session_id") == sess1_id

    if violation_saved:
        results["scenario_3_violation"] = (True, f"Violation logged with session_id={sess1_id}")
        print(f"[PASS] 3. Violation correctly associated with active Session #{sess1_id}.")
    else:
        results["scenario_3_violation"] = (False, f"v_res={v_json}")
        print(f"[FAIL] 3. Violation recording failed: {v_json}")

    # -------------------------------------------------------------------------
    # SCENARIO 4: Teacher 2 starts session & Multi-Teacher Isolation
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 4: TEACHER 2 ISOLATION ---")
    # Teacher 2 logs in
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher2_id
        sess["teacher_name"] = "Prof. Teacher Two"
        sess["teacher_email"] = t2_email

    # Teacher 2 starts their own session
    sess2_id = create_session(
        name="Microprocessors Lab",
        course_code="EC305",
        room="Lab 301",
        teacher_name="Prof. Teacher Two",
        allowed_apps=["code.exe", "keil.exe"],
        teacher_id=teacher2_id,
        set_active=True
    )
    print(f"Teacher 2 created & activated Session #{sess2_id}")

    # Student PC-02 registers explicitly for Teacher 2's session
    pc2_id = f"STUDENT-PC2-{ts}"
    reg2_res = client.post("/api/agent/register", json={
        "student_id": pc2_id,
        "session_id": sess2_id,
        "student_name": "Jane Smith",
        "roll_number": "EC-002",
        "hostname": "LAB-PC-02",
        "ip_address": "192.168.1.11",
        "os_info": "Windows 11",
        "status": "Active"
    })
    reg2_json = reg2_res.get_json() or {}

    # Teacher 2 checks dashboard
    t2_dash_res = client.get("/api/dashboard/stats")
    t2_dash_json = t2_dash_res.get_json() or {}
    t2_students = [s["student_id"] for s in t2_dash_json.get("students", [])]
    t2_violations = [v["student_id"] for v in t2_dash_json.get("recent_violations", [])]

    # Teacher 2 must see PC-02, but NEVER PC-01, and NEVER PC-01's violation
    t2_sees_pc2 = pc2_id in t2_students
    t2_blocked_pc1 = pc_id not in t2_students
    t2_blocked_t1_v = pc_id not in t2_violations

    if t2_sees_pc2 and t2_blocked_pc1 and t2_blocked_t1_v:
        results["scenario_4_teacher2_isolation"] = (True, "Teacher 2 sees only their own student PC and none of Teacher 1's students or violations.")
        print("[PASS] 4. Teacher 2 dashboard strictly isolated: sees PC-02, zero leakage of Teacher 1's PC-01 or violations.")
    else:
        results["scenario_4_teacher2_isolation"] = (False, f"t2_students={t2_students}, t2_v={t2_violations}")
        print(f"[FAIL] 4. Teacher 2 isolation failed: {results['scenario_4_teacher2_isolation']}")

    # -------------------------------------------------------------------------
    # SCENARIO 5: Session Termination & Policy Invalidation
    # -------------------------------------------------------------------------
    print("\n--- SCENARIO 5: SESSION TERMINATION & CLEANUP ---")
    # Teacher 1 adds a policy notice
    add_app_to_session(sess1_id, teacher1_id, "Calculator", "calc.exe")

    # Teacher 1 ends Session 1
    end_session(sess1_id)
    print(f"Teacher 1 concluded Session #{sess1_id}")

    # Student PC-01 heartbeats after session conclusion
    hb_ended_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc_id,
        "session_id": sess1_id,
        "student_name": "John Doe",
        "roll_number": "CS-001",
        "hostname": "LAB-PC-01",
        "ip_address": "192.168.1.10",
        "os_info": "Windows 11",
        "status": "Active",
        "current_app": "calc.exe",
        "current_window": "Calculator",
        "running_apps": ["calc.exe"]
    })
    hb_ended_json = hb_ended_res.get_json() or {}
    agent._update_session(hb_ended_json.get("active_session"))

    # Verify agent returned to waiting/standby state
    returned_to_standby = agent.active_session is None and len(agent.allowed_apps) == 0
    no_ended_messages = len(hb_ended_json.get("messages", [])) == 0

    # Attempting to log a violation after session ended is rejected with 400
    late_v_res = client.post("/api/agent/violation", json={
        "student_id": pc_id,
        "session_id": sess1_id,
        "app_name": "calc.exe",
        "window_title": "Calculator",
        "pid": 9999
    })
    late_v_rejected = late_v_res.status_code == 400

    # Cleanup Teacher 2 session as well
    end_session(sess2_id)

    if returned_to_standby and no_ended_messages and late_v_rejected:
        results["scenario_5_session_termination"] = (True, "When session ends, agent returns to standby; old whitelist and announcements are wiped; violations blocked.")
        print("[PASS] 5. Session termination stops policy enforcement, wipes old whitelist & notices, rejects post-session violations.")
    else:
        results["scenario_5_session_termination"] = (False, f"standby={returned_to_standby}, msgs={hb_ended_json.get('messages')}, late_code={late_v_res.status_code}")
        print(f"[FAIL] 5. Session termination handling failed: {results['scenario_5_session_termination']}")

    print("\n==================================================")
    print("TEST SUMMARY")
    print("==================================================")
    all_passed = True
    for k, (status, desc) in results.items():
        print(f"[{'PASS' if status else 'FAIL'}] {k.upper()}: {desc}")
        if not status:
            all_passed = False

    return all_passed

if __name__ == "__main__":
    success = run_sync_tests()
    sys.exit(0 if success else 1)

