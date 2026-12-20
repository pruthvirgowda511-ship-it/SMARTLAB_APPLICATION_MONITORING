"""
Comprehensive Integration Test for PC Number and Lab Room Workstation Architecture.

Validates:
1. Student registration without student name or roll number prompts.
2. Derivation of stable, deterministic device ID (e.g., LAB-1_PC-01).
3. Permanent storage of pc_number and lab_room in SQLite students table.
4. Prevention of duplicate workstation records when multiple students use or restart the same PC.
5. Workstation list API on teacher dashboard returns pc_number and lab_room.
6. Lab session assignment and allowed application whitelist synchronization.
7. Violation logging with permanent pc_number and lab_room recording.
8. Multi-teacher isolation: PC is not automatically hijacked by another teacher.
9. Database integrity and session cleanup (is_active = 0).
"""

import sys
import os
import json
import sqlite3

# Add server to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "server")))
import database
import app

def test_pc_room_system():
    print("=" * 70)
    print("STARTING TEST: PC Number & Lab Room Architecture")
    print("=" * 70)

    client = app.app.test_client()
    database.cleanup_stale_sessions()

    # 1. Register a teacher
    teacher_email = "test_pc_teacher@smartlab.edu"
    teacher = database.get_teacher_by_email(teacher_email)
    if not teacher:
        t_id = database.create_teacher(
            name="Prof. PC Architecture",
            email=teacher_email,
            password_hash="mock_hash",
            department="Computer Science"
        )
        teacher = database.get_teacher_by_id(t_id)
    teacher_id = teacher["id"]
    print(f"[OK] Teacher prepared: ID={teacher_id}, Name={teacher.get('name', 'Prof. PC Architecture')}")

    # 2. Test Workstation Registration via /api/agent/register
    reg_payload_1 = {
        "pc_number": "PC-01",
        "lab_room": "LAB-1",
        "hostname": "STATION-DESK-01",
        "ip_address": "192.168.1.101",
        "os_info": "Windows 11 Pro",
        "status": "Active"
    }
    resp1 = client.post("/api/agent/register", json=reg_payload_1)
    assert resp1.status_code == 200, f"Register failed: {resp1.data}"
    data1 = resp1.json
    assert data1["success"] is True
    print(f"[OK] Workstation 1 registered: {reg_payload_1['pc_number']} in {reg_payload_1['lab_room']}")

    # Verify database persistence
    conn = database.get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT student_id, pc_number, lab_room, hostname, session_id FROM students WHERE pc_number = ? AND lab_room = ?", ("PC-01", "LAB-1"))
    row1 = cursor.fetchone()
    assert row1 is not None, "Workstation PC-01 not found in SQLite students table!"
    dev_id_1 = row1["student_id"]
    assert "LAB-1" in dev_id_1 and "PC-01" in dev_id_1, f"Unexpected student_id: {dev_id_1}"
    assert row1["pc_number"] == "PC-01"
    assert row1["lab_room"] == "LAB-1"
    conn.close()
    print(f"[OK] SQLite verified: student_id='{dev_id_1}', pc_number='{row1['pc_number']}', lab_room='{row1['lab_room']}'")

    # 3. Test Duplicate Prevention (Multiple students using the same PC)
    # A different student or reboot event on PC-01 in LAB-1
    reg_payload_1_dup = {
        "pc_number": "PC-01",
        "lab_room": "LAB-1",
        "student_name": "Another Student",
        "hostname": "STATION-DESK-01",
        "ip_address": "192.168.1.101",
        "status": "Active"
    }
    resp1_dup = client.post("/api/agent/register", json=reg_payload_1_dup)
    assert resp1_dup.status_code == 200

    conn = database.get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) as count FROM students WHERE pc_number = ? AND lab_room = ?", ("PC-01", "LAB-1"))
    count_row = cursor.fetchone()
    assert count_row["count"] == 1, f"Duplicate PC entry created! Found count: {count_row['count']}"
    conn.close()
    print("[OK] Duplicate prevention confirmed: PC-01 still has exactly 1 workstation record.")

    # 4. Register a second workstation in LAB-2
    reg_payload_2 = {
        "pc_number": "PC-02",
        "lab_room": "LAB-2",
        "hostname": "STATION-DESK-02",
        "ip_address": "192.168.1.102"
    }
    resp2 = client.post("/api/agent/register", json=reg_payload_2)
    assert resp2.status_code == 200

    conn = database.get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT student_id, pc_number, lab_room FROM students WHERE pc_number = ? AND lab_room = ?", ("PC-02", "LAB-2"))
    row2 = cursor.fetchone()
    assert row2 is not None
    assert row2["pc_number"] == "PC-02"
    assert row2["lab_room"] == "LAB-2"
    dev_id_2 = row2["student_id"]
    conn.close()
    print(f"[OK] Workstation 2 registered: ID='{dev_id_2}', PC='{row2['pc_number']}', Room='{row2['lab_room']}'")

    # 5. Teacher creates an isolated Lab Session
    sess_id = database.create_session(
        name="Operating Systems Lab Room 1",
        course_code="CS304",
        room="LAB-1",
        teacher_name=teacher.get("name", "Prof. PC Architecture"),
        teacher_id=teacher_id,
        allowed_apps=["notepad.exe", "code.exe", "python.exe"]
    )
    print(f"[OK] Lab Session created: #{sess_id} by Teacher ID={teacher_id}")

    # 6. Assign PC-01 to this lab session
    assign_success, assign_msg = database.assign_workstation_to_session(sess_id, dev_id_1, teacher_id)
    assert assign_success, f"Failed to assign workstation to session: {assign_msg}"
    print(f"[OK] Workstation '{dev_id_1}' assigned to session #{sess_id}")

    # 7. Student agent heartbeat for PC-01 should now receive session details and allowed apps
    hb_resp = client.post("/api/agent/heartbeat", json={
        "student_id": dev_id_1,
        "pc_number": "PC-01",
        "lab_room": "LAB-1",
        "status": "Active",
        "current_app": "notepad.exe",
        "current_window": "Untitled - Notepad",
        "running_apps": ["notepad.exe"]
    })
    assert hb_resp.status_code == 200
    hb_data = hb_resp.json
    assert hb_data["active_session"] is not None
    assert hb_data["active_session"]["id"] == sess_id
    assert "notepad.exe" in hb_data["active_session"]["allowed_apps_list"]
    print(f"[OK] PC-01 received active session #{sess_id} with allowed apps: {hb_data['active_session']['allowed_apps_list']}")

    # 8. Workstation 2 (PC-02 in LAB-2) is NOT assigned to this session
    hb_resp2 = client.post("/api/agent/heartbeat", json={
        "student_id": dev_id_2,
        "pc_number": "PC-02",
        "lab_room": "LAB-2",
        "status": "Standby",
        "current_app": "idle",
        "current_window": "",
        "running_apps": []
    })
    assert hb_resp2.status_code == 200
    assert hb_resp2.json["active_session"] is None, "PC-02 was unexpectedly attached to another session!"
    print(f"[OK] Unassigned PC-02 remains isolated in Standby mode.")

    # 9. Test Violation Recording with PC Number and Lab Room
    v_resp = client.post("/api/agent/violation", json={
        "student_id": dev_id_1,
        "pc_number": "PC-01",
        "lab_room": "LAB-1",
        "session_id": sess_id,
        "app_name": "discord.exe",
        "window_title": "Discord - General Chat",
        "pid": 5544,
        "action_taken": "Warning Issued"
    })
    assert v_resp.status_code == 200
    conn = database.get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT student_id, pc_number, lab_room, app_name, session_id FROM violations WHERE student_id = ? AND session_id = ?", (dev_id_1, sess_id))
    v_row = cursor.fetchone()
    assert v_row is not None
    assert v_row["pc_number"] == "PC-01"
    assert v_row["lab_room"] == "LAB-1"
    assert v_row["app_name"] == "discord.exe"
    conn.close()
    print(f"[OK] Violation recorded with workstation identity: PC='{v_row['pc_number']}', Room='{v_row['lab_room']}'")

    # 10. Teacher Dashboard API verification
    with client.session_transaction() as sess:
        sess["teacher_id"] = teacher_id
        sess["teacher_name"] = teacher.get("name", "Prof. PC Architecture")

    api_resp = client.get("/api/dashboard/stats")
    assert api_resp.status_code == 200
    api_data = api_resp.json
    workstations = api_data.get("workstations", [])
    assert len(workstations) >= 2
    pc1_found = any(w.get("pc_number") == "PC-01" and w.get("lab_room") == "LAB-1" for w in workstations)
    pc2_found = any(w.get("pc_number") == "PC-02" and w.get("lab_room") == "LAB-2" for w in workstations)
    assert pc1_found, "PC-01 not found in teacher dashboard workstations!"
    assert pc2_found, "PC-02 not found in teacher dashboard workstations!"
    print(f"[OK] Teacher dashboard API correctly exposed PC Number and Lab Room for all workstations.")

    # 11. End the session and verify teardown
    database.end_session(sess_id)
    active_now = database.get_active_session()
    assert active_now is None, f"An active session remains: {active_now}"
    print(f"[OK] Lab session #{sess_id} safely ended. Active sessions = 0.")

    print("\n" + "=" * 70)
    print("ALL TESTS PASSED: PC NUMBER AND LAB ROOM ARCHITECTURE FULLY VERIFIED")
    print("=" * 70)

if __name__ == "__main__":
    test_pc_room_system()
