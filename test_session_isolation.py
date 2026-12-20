"""
Comprehensive Automated Test Suite for Session-Based Student & Violation Isolation
Scenarios:
- Test A: Teacher 1 starts Session 1 and Student PC-01 registers.
- Test B: Student PC-01 opens an unapproved app and a violation is recorded.
- Test C: Teacher 2 starts Session 2 and Student PC-02 registers.
- Test D: Teacher 2 sees PC-02 but cannot see PC-01.
- Test E: Teacher 2 cannot see Teacher 1's violations.
- Test F: Teacher 1 can still see PC-01 and its violation.
- Test G: Both teachers can independently manage their own application whitelists.
- Test H: Student agents continue working without unnecessary restarts.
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
from student_agent.agent import StudentAgent
from werkzeug.security import generate_password_hash

def run_session_isolation_tests():
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    print("==================================================")
    print("TEST SUITE: SESSION-BASED STUDENT & VIOLATION ISOLATION")
    print("==================================================\n")

    results = {}
    ts = int(time.time())
    cleanup_stale_sessions()

    # Setup Teacher 1 and Teacher 2
    pwd = "SecureTeacherPass@2026"
    t1_email = f"teacher1.{ts}@smartlab.edu"
    t2_email = f"teacher2.{ts}@smartlab.edu"

    teacher1_id = create_teacher("Prof. Teacher One", t1_email, generate_password_hash(pwd), "CSE")
    teacher2_id = create_teacher("Prof. Teacher Two", t2_email, generate_password_hash(pwd), "ECE")
    print(f"Created Teacher 1 (ID: {teacher1_id}) and Teacher 2 (ID: {teacher2_id})")

    # -------------------------------------------------------------------------
    # TEST A: Teacher 1 starts Session 1 and Student PC-01 registers
    # -------------------------------------------------------------------------
    sess1_id = create_session(
        name=f"CS101 Lab - T1 - {ts}",
        course_code="CS101",
        room="Lab 101",
        teacher_name="Prof. Teacher One",
        allowed_apps=["code.exe", "python.exe"],
        teacher_id=teacher1_id,
        auto_kill=False,
        set_active=True
    )
    print(f"\n[Test A] Teacher 1 created & activated Session 1 (ID: {sess1_id})")

    # Student PC-01 registers
    pc01_id = f"PC-01_{ts}"
    agent1 = StudentAgent(server_url="http://localhost:5000", student_name="Alice Student", roll_number="CS-001")
    agent1.student_id = pc01_id

    reg1_res = client.post("/api/agent/register", json={
        "student_id": pc01_id,
        "student_name": "Alice Student",
        "roll_number": "CS-001",
        "hostname": "PC-01",
        "ip_address": "192.168.1.101",
        "os_info": "Windows 11",
        "status": "Active"
    })
    reg1_data = reg1_res.get_json() or {}
    agent1._update_session(reg1_data.get("active_session"))

    student1_rec = get_student_by_id(pc01_id, session_id=sess1_id)
    if reg1_res.status_code == 200 and reg1_data.get("session_id") == sess1_id and student1_rec and student1_rec["session_id"] == sess1_id:
        results["test_a"] = (True, f"Student PC-01 registered with Session 1 (ID: {sess1_id})")
        print(f"[PASS] Test A: PC-01 registered and attached to Session 1 (#{sess1_id})")
    else:
        results["test_a"] = (False, f"Registration failed or session mismatch: {reg1_data}")
        print(f"[FAIL] Test A: Registration failed: {reg1_data}")

    # -------------------------------------------------------------------------
    # TEST B: Student PC-01 opens an unapproved app and a violation is recorded
    # -------------------------------------------------------------------------
    v_res = client.post("/api/agent/violation", json={
        "student_id": pc01_id,
        "session_id": sess1_id,
        "app_name": "game.exe",
        "window_title": "Action Game 3D",
        "pid": 4567,
        "action_taken": "Warning Issued"
    })
    v_data = v_res.get_json() or {}
    t1_violations = get_violations(session_id=sess1_id)
    has_t1_violation = any(v["student_id"] == pc01_id and v["app_name"] == "game.exe" and v["session_id"] == sess1_id for v in t1_violations)

    if v_res.status_code == 200 and v_data.get("success") and has_t1_violation:
        results["test_b"] = (True, f"Violation logged for PC-01 under Session 1 (#{sess1_id})")
        print(f"[PASS] Test B: Violation recorded for PC-01 under Session 1")
    else:
        results["test_b"] = (False, f"Violation recording failed: {v_data}")
        print(f"[FAIL] Test B: Violation recording failed: {v_data}")

    # -------------------------------------------------------------------------
    # TEST C: Teacher 2 starts Session 2 and Student PC-02 registers
    # -------------------------------------------------------------------------
    sess2_id = create_session(
        name=f"EC201 Lab - T2 - {ts}",
        course_code="EC201",
        room="Lab 202",
        teacher_name="Prof. Teacher Two",
        allowed_apps=["code.exe", "notepad.exe"],
        teacher_id=teacher2_id,
        auto_kill=False,
        set_active=True
    )
    print(f"\n[Test C] Teacher 2 created & activated Session 2 (ID: {sess2_id})")

    # Student PC-02 registers
    pc02_id = f"PC-02_{ts}"
    agent2 = StudentAgent(server_url="http://localhost:5000", student_name="Bob Student", roll_number="EC-002")
    agent2.student_id = pc02_id

    reg2_res = client.post("/api/agent/register", json={
        "student_id": pc02_id,
        "session_id": sess2_id,
        "student_name": "Bob Student",
        "roll_number": "EC-002",
        "hostname": "PC-02",
        "ip_address": "192.168.1.102",
        "os_info": "Windows 11",
        "status": "Active"
    })
    reg2_data = reg2_res.get_json() or {}
    agent2._update_session(reg2_data.get("active_session"))

    student2_rec = get_student_by_id(pc02_id, session_id=sess2_id)
    if reg2_res.status_code == 200 and reg2_data.get("session_id") == sess2_id and student2_rec and student2_rec["session_id"] == sess2_id:
        results["test_c"] = (True, f"Student PC-02 registered with Session 2 (ID: {sess2_id})")
        print(f"[PASS] Test C: PC-02 registered and attached to Session 2 (#{sess2_id})")
    else:
        results["test_c"] = (False, f"Registration failed or session mismatch: {reg2_data}")
        print(f"[FAIL] Test C: Registration failed: {reg2_data}")

    # -------------------------------------------------------------------------
    # TEST D: Teacher 2 sees PC-02 but cannot see PC-01
    # -------------------------------------------------------------------------
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher2_id
        sess["teacher_name"] = "Prof. Teacher Two"
        sess["teacher_email"] = t2_email

    t2_dash_res = client.get("/api/dashboard/stats")
    t2_dash_data = t2_dash_res.get_json() or {}
    t2_students = t2_dash_data.get("students", [])
    t2_student_ids = [s["student_id"] for s in t2_students]

    sees_pc02 = pc02_id in t2_student_ids
    cannot_see_pc01 = pc01_id not in t2_student_ids

    if sees_pc02 and cannot_see_pc01:
        results["test_d"] = (True, f"Teacher 2 sees PC-02 and does NOT see PC-01 (students in T2 dash: {t2_student_ids})")
        print(f"[PASS] Test D: Teacher 2 sees PC-02 and cannot see PC-01")
    else:
        results["test_d"] = (False, f"Isolation failure! sees_pc02={sees_pc02}, cannot_see_pc01={cannot_see_pc01}, list={t2_student_ids}")
        print(f"[FAIL] Test D: Teacher 2 student isolation failure: {t2_student_ids}")

    # -------------------------------------------------------------------------
    # TEST E: Teacher 2 cannot see Teacher 1's violations
    # -------------------------------------------------------------------------
    t2_recent_v = t2_dash_data.get("recent_violations", [])
    t2_sees_t1_v = any(v.get("student_id") == pc01_id or v.get("session_id") == sess1_id for v in t2_recent_v)

    # Also test the /violations page under Teacher 2
    t2_v_page_res = client.get("/violations")
    t2_v_html = t2_v_page_res.data.decode("utf-8")
    t2_sees_t1_in_page = pc01_id in t2_v_html or "Action Game 3D" in t2_v_html

    if not t2_sees_t1_v and not t2_sees_t1_in_page:
        results["test_e"] = (True, "Teacher 2 cannot see Teacher 1's violations on dashboard or violations page.")
        print("[PASS] Test E: Teacher 2 cannot see Teacher 1's violations")
    else:
        results["test_e"] = (False, f"Teacher 2 leaked Teacher 1 violations: in_stats={t2_sees_t1_v}, in_page={t2_sees_t1_in_page}")
        print("[FAIL] Test E: Violation isolation failed - Teacher 2 saw Teacher 1's violations")

    # -------------------------------------------------------------------------
    # TEST F: Teacher 1 can still see PC-01 and its violation
    # -------------------------------------------------------------------------
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher1_id
        sess["teacher_name"] = "Prof. Teacher One"
        sess["teacher_email"] = t1_email

    t1_dash_res = client.get("/api/dashboard/stats")
    t1_dash_data = t1_dash_res.get_json() or {}
    t1_students = t1_dash_data.get("students", [])
    t1_student_ids = [s["student_id"] for s in t1_students]
    t1_recent_v = t1_dash_data.get("recent_violations", [])

    t1_sees_pc01 = pc01_id in t1_student_ids
    t1_cannot_see_pc02 = pc02_id not in t1_student_ids
    t1_sees_violation = any(v.get("student_id") == pc01_id and v.get("app_name") == "game.exe" for v in t1_recent_v)

    if t1_sees_pc01 and t1_cannot_see_pc02 and t1_sees_violation:
        results["test_f"] = (True, "Teacher 1 can still see PC-01 and its violation, and does NOT see PC-02.")
        print("[PASS] Test F: Teacher 1 can still see PC-01 and its violation")
    else:
        results["test_f"] = (False, f"t1_sees_pc01={t1_sees_pc01}, t1_cannot_see_pc02={t1_cannot_see_pc02}, t1_sees_v={t1_sees_violation}")
        print(f"[FAIL] Test F: Teacher 1 checks failed: {results['test_f']}")

    # -------------------------------------------------------------------------
    # TEST G: Both teachers can independently manage their own application whitelists
    # -------------------------------------------------------------------------
    # Teacher 1 adds 'calc.exe' to Session 1
    t1_add_res = client.post(f"/sessions/{sess1_id}/apps/add", json={
        "app_name": "Calculator",
        "executable_name": "calc.exe"
    })
    # Teacher 2 logs in and removes 'notepad.exe' from Session 2
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher2_id
    t2_rem_res = client.post(f"/sessions/{sess2_id}/apps/remove", json={
        "executable_name": "notepad.exe"
    })

    # Verify Session 1 in database
    s1_updated = get_session_by_id(sess1_id)
    s1_apps = s1_updated.get("allowed_apps_list", [])
    # Verify Session 2 in database
    s2_updated = get_session_by_id(sess2_id)
    s2_apps = s2_updated.get("allowed_apps_list", [])

    # Student PC-01 heartbeats and receives Session 1 updates
    hb1_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc01_id,
        "session_id": sess1_id,
        "status": "Active",
        "current_app": "calc.exe",
        "current_window": "Calculator",
        "running_apps": ["calc.exe"]
    })
    hb1_data = hb1_res.get_json() or {}
    agent1._update_session(hb1_data.get("active_session"))

    # Student PC-02 heartbeats and receives Session 2 updates
    hb2_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc02_id,
        "session_id": sess2_id,
        "status": "Active",
        "current_app": "notepad.exe",
        "current_window": "Notepad",
        "running_apps": ["notepad.exe"]
    })
    hb2_data = hb2_res.get_json() or {}
    agent2._update_session(hb2_data.get("active_session"))

    calc_allowed_on_pc01 = agent1.is_whitelisted("calc.exe")
    notepad_allowed_on_pc01 = agent1.is_whitelisted("notepad.exe") # notepad was not in sess1
    notepad_allowed_on_pc02 = agent2.is_whitelisted("notepad.exe") # notepad was removed from sess2
    calc_allowed_on_pc02 = agent2.is_whitelisted("calc.exe") # calc was not in sess2

    whitelist_isolated = (
        "calc.exe" in s1_apps and "calc.exe" not in s2_apps and
        "notepad.exe" not in s2_apps and
        calc_allowed_on_pc01 is True and
        notepad_allowed_on_pc02 is False
    )

    if whitelist_isolated:
        results["test_g"] = (True, "Both teachers independently manage whitelists; agents receive respective policies.")
        print("[PASS] Test G: Both teachers independently manage application whitelists")
    else:
        results["test_g"] = (False, f"s1_apps={s1_apps}, s2_apps={s2_apps}, pc01_calc={calc_allowed_on_pc01}, pc02_notepad={notepad_allowed_on_pc02}")
        print(f"[FAIL] Test G: Whitelist isolation failed: {results['test_g']}")

    # -------------------------------------------------------------------------
    # TEST H: Student agents continue working without unnecessary restarts
    # -------------------------------------------------------------------------
    # Teacher 1 ends Session 1
    end_session(sess1_id)
    # Teacher 1 creates and activates Session 3
    sess3_id = create_session(
        name=f"CS101 Lab Part 2 - T1 - {ts}",
        course_code="CS101",
        room="Lab 101",
        teacher_name="Prof. Teacher One",
        allowed_apps=["code.exe", "python.exe", "git.exe"],
        teacher_id=teacher1_id,
        set_active=True
    )

    # PC-01 sends heartbeat without restarting process
    hb3_res = client.post("/api/agent/heartbeat", json={
        "student_id": pc01_id,
        "session_id": sess1_id, # Old ended session
        "status": "Active",
        "current_app": "git.exe",
        "current_window": "Git Bash",
        "running_apps": ["git.exe"]
    })
    hb3_data = hb3_res.get_json() or {}
    agent1._update_session(hb3_data.get("active_session"))

    # PC-01 should now be linked to Session 3 and have git.exe whitelisted
    sess3_adopted = agent1.active_session and agent1.active_session.get("id") == sess3_id
    git_allowed = agent1.is_whitelisted("git.exe")

    # Also verify student agent cannot spoof arbitrary session
    spoof_res = client.post("/api/agent/violation", json={
        "student_id": pc01_id,
        "session_id": 999999, # Arbitrary non-existent session
        "app_name": "malware.exe",
        "window_title": "Bad",
        "pid": 666
    })
    spoof_blocked = spoof_res.status_code == 400

    if sess3_adopted and git_allowed and spoof_blocked:
        results["test_h"] = (True, f"Agent transitioned seamlessly to Session #{sess3_id} without restarting; arbitrary session spoofing rejected.")
        print("[PASS] Test H: Student agent transitions smoothly to new session without restarting; spoofing blocked.")
    else:
        results["test_h"] = (False, f"sess3_adopted={sess3_adopted}, git_allowed={git_allowed}, spoof_blocked={spoof_blocked}")
        print(f"[FAIL] Test H: Session transition or spoofing check failed: {results['test_h']}")

    # Teardown remaining active sessions from test
    end_session(sess2_id)
    end_session(sess3_id)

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
    success = run_session_isolation_tests()
    sys.exit(0 if success else 1)

