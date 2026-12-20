"""
Verification script for Teacher Session Ownership Fixes.
Checks:
1. Strict integer comparison for teacher IDs in database functions.
2. Handling of legacy NULL teacher_id sessions.
3. Claiming/activating legacy NULL teacher_id sessions safely.
4. Route-level ownership isolation: logged-in teacher only sees their own active session in dashboard.
5. UI template logic: controls rendered only for session owner.
"""

import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.abspath("."))

from server.app import app
from server.database import (
    create_teacher, create_session, get_session_by_id,
    add_app_to_session, remove_app_from_session,
    set_active_session, get_active_session, get_db_connection,
    end_session, cleanup_stale_sessions
)
from werkzeug.security import generate_password_hash

def run_ownership_tests():
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    print("==================================================")
    print("TEST SUITE: TEACHER SESSION OWNERSHIP FIX")
    print("==================================================\n")

    # 1. Create two teachers
    ts = int(time.time())
    cleanup_stale_sessions()
    teacher1_id = create_teacher(f"Teacher One {ts}", f"teacher1_{ts}@test.edu", generate_password_hash("Pass123!"), "CS")
    teacher2_id = create_teacher(f"Teacher Two {ts}", f"teacher2_{ts}@test.edu", generate_password_hash("Pass123!"), "IT")

    print(f"Created Teacher 1 (ID: {teacher1_id}) and Teacher 2 (ID: {teacher2_id})")

    # 2. Teacher 1 creates and activates a session
    sess1_id = create_session(
        name=f"CS Lab {ts}",
        course_code="CS101",
        room="Lab A",
        teacher_name=f"Teacher One {ts}",
        allowed_apps=["python.exe"],
        teacher_id=teacher1_id,
        set_active=True
    )
    print(f"Teacher 1 created and activated Session #{sess1_id}")

    # 3. Test string vs integer ID matching (e.g. session["teacher_id"] = str(teacher1_id))
    # Should succeed because both are converted to int
    success, msg, apps = add_app_to_session(sess1_id, str(teacher1_id), "Calculator", "calc.exe", "Calc app")
    assert success is True, f"Integer vs String teacher_id comparison failed: {msg}"
    print("[PASS] 1. Integer conversion handles string/int teacher_id matching safely")

    # 4. Teacher 2 attempts to add app to Teacher 1's session directly in database function
    success2, msg2, _ = add_app_to_session(sess1_id, teacher2_id, "Notepad", "notepad.exe")
    assert success2 is False, "Teacher 2 should not be able to modify Teacher 1's session!"
    assert "Unauthorized" in msg2
    print(f"[PASS] 2. Non-owner modification rejected safely: '{msg2}'")

    # 5. Non-owner modification via HTTP route /sessions/<id>/apps/add
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher2_id
        sess["teacher_name"] = f"Teacher Two {ts}"
        sess["teacher_email"] = f"teacher2_{ts}@test.edu"

    http_res = client.post(f"/sessions/{sess1_id}/apps/add", json={
        "app_name": "Notepad",
        "executable_name": "notepad.exe"
    })
    assert http_res.status_code == 403, f"Expected 403, got {http_res.status_code}"
    print("[PASS] 3. HTTP endpoint returns 403 when teacher tries modifying another teacher's session")

    # 6. Test Dashboard isolation: Teacher 2 visits dashboard while Teacher 1's session is active
    dash_res = client.get("/")
    dash_html = dash_res.data.decode("utf-8")
    # Teacher 2 has no active session, so dashboard should NOT show Teacher 1's session as active session to edit
    assert "No Active Lab Session" in dash_html, "Teacher 2's dashboard incorrectly showed Teacher 1's active session!"
    print("[PASS] 4. Teacher 2 dashboard shows 'No Active Lab Session' (fallback removed)")

    # 7. Student agent endpoints still see the active lab session (regardless of teacher)
    agent_reg = client.post("/api/agent/register", json={
        "student_id": f"TEST-PC-{ts}",
        "ip_address": "127.0.0.1",
        "hostname": "TEST-PC",
        "os_version": "Windows 11",
        "current_app": "python.exe",
        "current_window": "Python",
        "running_apps": ["python.exe"]
    })
    reg_json = agent_reg.get_json()
    assert reg_json["active_session"]["id"] == sess1_id, f"Student agent didn't receive active session: {reg_json}"
    print(f"[PASS] 5. Student agent receives active session #{sess1_id} with updated whitelist")

    # 8. Handling legacy NULL teacher_id session
    conn = get_db_connection()
    cursor = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO sessions (name, course_code, room, teacher_name, allowed_apps, is_active, teacher_id, created_at)
        VALUES ('Legacy Session Without Teacher', 'LEG101', 'Room 0', 'Unknown', '["cmd.exe"]', 0, NULL, ?)
    """, (now_str,))
    legacy_sess_id = cursor.lastrowid
    conn.commit()
    conn.close()

    # Attempting to add app to NULL-owner session should fail safely
    success_null, msg_null, _ = add_app_to_session(legacy_sess_id, teacher1_id, "Calculator", "calc.exe")
    assert success_null is False, "NULL-owner session modification should be rejected!"
    assert "no designated supervising teacher" in msg_null
    print(f"[PASS] 6. Legacy NULL-owner session rejects arbitrary modification: '{msg_null}'")

    # Activating legacy NULL session assigns the activating teacher safely via COALESCE
    set_active_session(legacy_sess_id, teacher_id=teacher1_id)
    legacy_rec = get_session_by_id(legacy_sess_id)
    assert legacy_rec["teacher_id"] == teacher1_id, f"Activating teacher was not assigned to legacy session: {legacy_rec}"
    print(f"[PASS] 7. Activating legacy session assigns activating teacher #{teacher1_id} safely via COALESCE")

    # Now teacher 1 can modify it
    success_claimed, msg_claimed, _ = add_app_to_session(legacy_sess_id, teacher1_id, "Calculator", "calc.exe")
    assert success_claimed is True, f"Claimed legacy session failed to add app: {msg_claimed}"
    print("[PASS] 8. Claimed legacy session allows modification by assigned supervising teacher")

    # Clean up test sessions so they do not remain active
    end_session(legacy_sess_id)
    end_session(sess1_id)

    print("\n==================================================")
    print("ALL TEACHER OWNERSHIP TESTS PASSED!")
    print("==================================================")
    return True

if __name__ == "__main__":
    if not run_ownership_tests():
        sys.exit(1)
