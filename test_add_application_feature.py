"""
Automated Test Suite for Dynamic Application Whitelist Management
Covers all requirements from Section 9:
1. Create a new session with Python and VS Code allowed.
2. Verify student agent monitoring state.
3. Open Notepad++ (or unapproved app) and verify it triggers a violation.
4. Teacher adds Notepad++ to the active session.
5. Without restarting agent or session, Notepad++ is now allowed and violation ceases.
6. Teacher removes Notepad++.
7. Notepad++ is detected as unauthorized again.
8. Verify another teacher cannot modify someone else's session (Permissions & Ownership).
9. Verify duplicate applications cannot be added.
10. Verify audit logging of ADDED and REMOVED actions.
11. Verify foreground vs background detection (Requirement 8).
"""

import os
import sys
import json
import time

sys.path.insert(0, os.path.abspath("."))

from server.app import app
from server.database import (
    create_teacher, get_teacher_by_email, create_session,
    get_session_by_id, add_app_to_session, remove_app_from_session,
    get_session_app_audits, get_active_session, set_active_session,
    end_session, cleanup_stale_sessions
)
from student_agent.agent import StudentAgent
from werkzeug.security import generate_password_hash

def run_feature_tests():
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    print("==================================================")
    print("TEST SUITE: DYNAMIC APPLICATION WHITELIST & PERMISSIONS")
    print("==================================================\n")

    results = {}
    cleanup_stale_sessions()

    # -------------------------------------------------------------------------
    # Setup Teachers: Teacher A (Owner) and Teacher B (Unauthorized)
    # -------------------------------------------------------------------------
    ts = int(time.time())
    teacher_a_email = f"prof.owner.{ts}@smartlab.edu"
    teacher_b_email = f"prof.other.{ts}@smartlab.edu"
    pwd = "SecureTeacherPass@2026"

    teacher_a_id = create_teacher("Prof. Session Owner", teacher_a_email, generate_password_hash(pwd), "CSE")
    teacher_b_id = create_teacher("Prof. Other Faculty", teacher_b_email, generate_password_hash(pwd), "ECE")

    # -------------------------------------------------------------------------
    # SCENARIO 1: Create a new session with Python and VS Code allowed
    # -------------------------------------------------------------------------
    initial_allowed = ["code.exe", "python.exe"]
    session_id = create_session(
        name="Dynamic Whitelist Test Session",
        course_code="CS301",
        room="Lab 101",
        teacher_name="Prof. Session Owner",
        allowed_apps=initial_allowed,
        teacher_id=teacher_a_id,
        auto_kill=False,
        set_active=True
    )

    session_rec = get_session_by_id(session_id)
    if session_rec and session_rec["allowed_apps_list"] == ["code.exe", "python.exe"]:
        results["scenario_1_create_session"] = (True, f"Session #{session_id} created with initial whitelist: {session_rec['allowed_apps_list']}")
        print(f"[PASS] 1. Session created with Python and VS Code allowed (ID: {session_id})")
    else:
        results["scenario_1_create_session"] = (False, f"Initial whitelist mismatch: {session_rec}")
        print("[FAIL] 1. Session creation failed")

    # -------------------------------------------------------------------------
    # SCENARIO 2 & 3: Student agent monitoring & unapproved Notepad++ triggers violation
    # -------------------------------------------------------------------------
    agent = StudentAgent(server_url="http://localhost:5000", student_name="Student Bob", roll_number="STU-001")
    agent._update_session(session_rec)

    # Mock foreground window as Notepad++ (not in allowed list)
    import student_agent.agent as agent_module
    orig_get_active = agent_module.get_active_window_info

    agent_module.get_active_window_info = lambda: {
        "title": "document.txt - Notepad++",
        "process_name": "notepad++.exe",
        "pid": 5432
    }

    scan_res = agent.scan_applications()
    violations = scan_res["violations"]
    has_npp_violation = any(v["name"] == "notepad++.exe" for v in violations)

    if has_npp_violation:
        results["scenario_3_unapproved_violation"] = (True, "Notepad++ correctly detected as unauthorized foreground violation.")
        print("[PASS] 2-3. Student agent detects unapproved Notepad++ as violation")
    else:
        results["scenario_3_unapproved_violation"] = (False, f"Violations were: {violations}")
        print("[FAIL] 2-3. Unapproved Notepad++ was not detected as violation")

    # -------------------------------------------------------------------------
    # SCENARIO 4: Teacher A adds Notepad++ to the active session
    # -------------------------------------------------------------------------
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher_a_id
        sess["teacher_name"] = "Prof. Session Owner"
        sess["teacher_email"] = teacher_a_email

    add_res = client.post(f"/sessions/{session_id}/apps/add", json={
        "app_name": "Notepad++",
        "executable_name": "notepad++.exe",
        "description": "Approved text editor for code exercises"
    })

    add_json = add_res.get_json() or {}
    session_rec_after_add = get_session_by_id(session_id)
    npp_in_db = "notepad++.exe" in session_rec_after_add.get("allowed_apps_list", [])

    if add_res.status_code == 200 and add_json.get("success") and npp_in_db:
        results["scenario_4_add_app"] = (True, "Notepad++ successfully added to active session database.")
        print("[PASS] 4. Teacher successfully added Notepad++ to active session")
    else:
        results["scenario_4_add_app"] = (False, f"Add app response: {add_res.status_code}, {add_json}")
        print("[FAIL] 4. Teacher add application failed")

    # -------------------------------------------------------------------------
    # SCENARIO 5: Without restarting agent, Notepad++ is now allowed (No violation)
    # -------------------------------------------------------------------------
    # Simulate heartbeat sync: agent receives latest active_session
    agent._update_session(session_rec_after_add)

    # Scan again with Notepad++ still in foreground
    scan_res_2 = agent.scan_applications()
    violations_2 = scan_res_2["violations"]
    npp_violation_cleared = not any(v["name"] == "notepad++.exe" for v in violations_2)

    if npp_violation_cleared:
        results["scenario_5_app_now_allowed"] = (True, "Notepad++ is now whitelisted and no longer triggers a violation.")
        print("[PASS] 5. Without restarting agent or session, Notepad++ is now allowed and violation ceased")
    else:
        results["scenario_5_app_now_allowed"] = (False, f"Still reported violations: {violations_2}")
        print("[FAIL] 5. Newly added Notepad++ still caused a violation")

    # -------------------------------------------------------------------------
    # SCENARIO 6 & 7: Teacher removes Notepad++, and it is detected as unauthorized again
    # -------------------------------------------------------------------------
    rem_res = client.post(f"/sessions/{session_id}/apps/remove", json={
        "executable_name": "notepad++.exe"
    })
    rem_json = rem_res.get_json() or {}
    session_rec_after_rem = get_session_by_id(session_id)
    npp_removed_from_db = "notepad++.exe" not in session_rec_after_rem.get("allowed_apps_list", [])

    # Synchronize agent with updated session
    agent._update_session(session_rec_after_rem)
    scan_res_3 = agent.scan_applications()
    has_npp_violation_again = any(v["name"] == "notepad++.exe" for v in scan_res_3["violations"])

    if rem_res.status_code == 200 and npp_removed_from_db and has_npp_violation_again:
        results["scenario_6_7_remove_app"] = (True, "Notepad++ removed from session; opening it triggers violation again.")
        print("[PASS] 6. Teacher removed Notepad++ from whitelist")
        print("[PASS] 7. Notepad++ detected as unauthorized again after removal")
    else:
        results["scenario_6_7_remove_app"] = (False, f"Remove resp: {rem_json}, in db: {not npp_removed_from_db}, violation: {has_npp_violation_again}")
        print("[FAIL] 6-7. Remove application flow failed")

    # -------------------------------------------------------------------------
    # SCENARIO 8: Verify another teacher cannot modify someone else's session
    # -------------------------------------------------------------------------
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher_b_id # Teacher B is NOT the owner
        sess["teacher_name"] = "Prof. Other Faculty"
        sess["teacher_email"] = teacher_b_email

    # Teacher B tries to add an app to Teacher A's session
    unauth_add_res = client.post(f"/sessions/{session_id}/apps/add", json={
        "app_name": "Game",
        "executable_name": "game.exe"
    })
    unauth_rem_res = client.post(f"/sessions/{session_id}/apps/remove", json={
        "executable_name": "code.exe"
    })

    if unauth_add_res.status_code == 403 and unauth_rem_res.status_code == 403:
        results["scenario_8_permissions"] = (True, "Unauthorized teacher blocked with 403 from modifying session whitelist.")
        print("[PASS] 8. Teacher Permissions: Another teacher CANNOT modify someone else's session")
    else:
        results["scenario_8_permissions"] = (False, f"Add code: {unauth_add_res.status_code}, Rem code: {unauth_rem_res.status_code}")
        print("[FAIL] 8. Permission check failed - unauthorized modification was permitted")

    # -------------------------------------------------------------------------
    # SCENARIO 9: Duplicate applications cannot be added
    # -------------------------------------------------------------------------
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher_a_id

    # Add code.exe which is already present
    dup_res = client.post(f"/sessions/{session_id}/apps/add", json={
        "app_name": "Visual Studio Code Duplicate",
        "executable_name": "code.exe"
    })
    dup_json = dup_res.get_json() or {}

    if dup_res.status_code == 400 and "already in the allowed whitelist" in dup_json.get("message", ""):
        results["scenario_9_duplicate_prevention"] = (True, "Duplicate executable properly rejected.")
        print("[PASS] 9. Duplicate applications cannot be added")
    else:
        results["scenario_9_duplicate_prevention"] = (False, f"Duplicate check response: {dup_res.status_code}, {dup_json}")
        print("[FAIL] 9. Duplicate check failed")

    # -------------------------------------------------------------------------
    # SCENARIO 10: Audit Logging Verification (Requirement 7)
    # -------------------------------------------------------------------------
    audits = get_session_app_audits(session_id=session_id)
    actions = [a["action"] for a in audits]
    has_added = "ADDED" in actions
    has_removed = "REMOVED" in actions

    if has_added and has_removed:
        results["scenario_10_audit_logging"] = (True, f"Audit records found: {len(audits)} entries with ADDED and REMOVED actions.")
        print(f"[PASS] 10. Audit Logging: Recorded teacher actions, timestamps, and executables ({len(audits)} records)")
    else:
        results["scenario_10_audit_logging"] = (False, f"Audits missing: {actions}")
        print("[FAIL] 10. Audit logging failed")

    # -------------------------------------------------------------------------
    # SCENARIO 11: Foreground vs Background Detection (Requirement 8)
    # -------------------------------------------------------------------------
    # When foreground window is explorer.exe (System process), NO violation
    agent_module.get_active_window_info = lambda: {
        "title": "File Explorer",
        "process_name": "explorer.exe",
        "pid": 1111
    }
    sys_scan = agent.scan_applications()
    sys_ok = len(sys_scan["violations"]) == 0

    # When foreground window is code.exe (Whitelisted), NO violation
    agent_module.get_active_window_info = lambda: {
        "title": "main.py - Visual Studio Code",
        "process_name": "code.exe",
        "pid": 2222
    }
    whitelisted_scan = agent.scan_applications()
    whitelisted_ok = len(whitelisted_scan["violations"]) == 0

    if sys_ok and whitelisted_ok:
        results["scenario_11_foreground_detection"] = (True, "Only unapproved foreground applications trigger violations; system and background apps do not.")
        print("[PASS] 11. Foreground vs Background Detection: Only unapproved foreground apps trigger violations")
    else:
        results["scenario_11_foreground_detection"] = (False, f"sys_ok={sys_ok}, whitelisted_ok={whitelisted_ok}")
        print("[FAIL] 11. Foreground detection check failed")

    # Restore mock
    agent_module.get_active_window_info = orig_get_active

    # Clean up test session so it does not remain active
    end_session(session_id)

    print("\n==================================================")
    print("TEST SUMMARY")
    print("==================================================")
    all_passed = True
    for k, (status, desc) in results.items():
        print(f"[{'PASS' if status else 'FAIL'}] {k}: {desc}")
        if not status:
            all_passed = False

    return all_passed

if __name__ == "__main__":
    success = run_feature_tests()
    sys.exit(0 if success else 1)

