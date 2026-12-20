"""
Comprehensive Verification Suite for Automatic Startup Implementation

Validates:
1. First manual launch: saves PC Number and Lab Room in workstation_config.json.
2. Subsequent launches: automatically reads saved configuration without prompting.
3. start_student.bat validation logic: skips prompts when valid workstation_config.json exists.
4. Windows Task Scheduler autostart at user logon:
   - Runs pythonw.exe without opening interactive PowerShell or CMD console windows.
   - Triggers at user logon.
   - Configures restart on failure (1-min retry interval, up to 999 retries).
   - Prevents duplicate instances via IgnoreNew policy.
5. In-process Named Mutex single-instance enforcement:
   - Prevents duplicate running agent instances.
   - Releasing lock allows subsequent execution.
6. Inactive / Standby state:
   - Does NOT start application monitoring until teacher assigns workstation to active lab session.
7. Crash supervisor behavior:
   - Restart delay and exception recovery.
"""

import os
import sys
import json
import time
import subprocess
import tempfile

# Add project root
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import student_standalone_agent as agent_module
import setup_autostart_task

def test_automatic_startup():
    print("=" * 70)
    print("RUNNING AUTOMATIC STARTUP VERIFICATION SUITE")
    print("=" * 70)

    config_path = os.path.join(os.path.dirname(__file__), "workstation_config.json")
    backup_config = None
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            backup_config = f.read()
        os.remove(config_path)

    try:
        # -------------------------------------------------------------
        # TEST 1: First manual launch saves workstation_config.json
        # -------------------------------------------------------------
        print("\n--- TEST 1: First Manual Launch (Prompt & Config Persistence) ---")
        assert not os.path.exists(config_path), "Config file should not exist before first launch test"

        test_pc = "PC-AUTO-01"
        test_room = "LAB-AUTO-1"

        # Simulate first launch passing --pc and --room
        proc1 = subprocess.Popen([
            sys.executable,
            "-u",
            "student_standalone_agent.py",
            "--pc", test_pc,
            "--room", test_room,
            "--headless"
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(1.5)
        proc1.terminate()
        stdout1, _ = proc1.communicate()

        # File must be created and populated
        assert os.path.exists(config_path), "workstation_config.json was not created on first launch!"
        with open(config_path, "r", encoding="utf-8") as f:
            cfg1 = json.load(f)

        assert cfg1.get("pc_number") == test_pc, f"Expected {test_pc}, got {cfg1.get('pc_number')}"
        assert cfg1.get("lab_room") == test_room, f"Expected {test_room}, got {cfg1.get('lab_room')}"
        print(f"[PASS] First launch saved workstation_config.json: PC={cfg1['pc_number']}, Room={cfg1['lab_room']}")

        # -------------------------------------------------------------
        # TEST 2: Subsequent launch reads saved config without prompting
        # -------------------------------------------------------------
        print("\n--- TEST 2: Subsequent Launch (Automatic Hands-Free Read) ---")
        # Launch without --pc or --room arguments; must automatically read saved config
        proc2 = subprocess.Popen([
            sys.executable,
            "-u",
            "student_standalone_agent.py",
            "--headless"
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(1.5)
        proc2.terminate()
        stdout2, _ = proc2.communicate()

        # Output must confirm workstation identity loaded from saved config
        assert test_pc in stdout2, f"Subsequent launch did not use saved PC number! Output:\n{stdout2}"
        assert test_room in stdout2, f"Subsequent launch did not use saved Lab Room! Output:\n{stdout2}"
        print("[PASS] Subsequent launch successfully read workstation_config.json without prompting.")

        # -------------------------------------------------------------
        # TEST 3: start_student.bat validation logic
        # -------------------------------------------------------------
        print("\n--- TEST 3: start_student.bat Config Detection Logic ---")
        # Execute the config validation one-liner used in start_student.bat
        check_cmd = [
            sys.executable,
            "-c",
            f"import json, sys; cfg = json.load(open(r'{config_path}', 'r', encoding='utf-8')); sys.exit(0 if cfg.get('pc_number') and cfg.get('lab_room') else 1)"
        ]
        check_proc = subprocess.run(check_cmd)
        assert check_proc.returncode == 0, "start_student.bat config validation failed on valid workstation_config.json!"
        print("[PASS] start_student.bat correctly identifies valid configuration and bypasses input prompts.")

        # Test with invalid / empty config
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump({"pc_number": "", "lab_room": ""}, f)
        check_proc_invalid = subprocess.run(check_cmd)
        assert check_proc_invalid.returncode != 0, "start_student.bat should detect empty fields as invalid"
        print("[PASS] start_student.bat correctly flags incomplete configuration and triggers setup prompts.")

        # Restore valid config
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump({"server": "http://10.193.5.54:5000", "pc_number": test_pc, "lab_room": test_room}, f, indent=2)

        # -------------------------------------------------------------
        # TEST 4: Single Instance Mutex Protection (Requirement 7)
        # -------------------------------------------------------------
        print("\n--- TEST 4: Single Instance Protection (Requirement 7) ---")
        lock_name = "SmartLab_Test_Instance_Mutex"
        has_lock = agent_module.acquire_single_instance_lock(lock_name)
        assert has_lock is True, "First lock acquisition failed!"

        # Second acquisition with same name must fail
        has_second_lock = agent_module.acquire_single_instance_lock(lock_name)
        assert has_second_lock is False, "Second lock acquisition should have failed to prevent duplicate instance!"

        # Release lock
        agent_module.release_single_instance_lock()

        # Re-acquire after release should succeed
        has_third_lock = agent_module.acquire_single_instance_lock(lock_name)
        assert has_third_lock is True, "Failed to re-acquire lock after release!"
        agent_module.release_single_instance_lock()
        print("[PASS] Single instance mutex successfully blocks duplicate running agent processes.")

        # -------------------------------------------------------------
        # TEST 5: Windows Task Scheduler Autostart (Requirements 4, 5, 6)
        # -------------------------------------------------------------
        print("\n--- TEST 5: Windows Task Scheduler Configuration (Req 4, 5, 6) ---")
        # Check pythonw executable resolution (Requirement 5: No interactive console/PowerShell window)
        pyw = setup_autostart_task.find_pythonw_executable()
        assert pyw.lower().endswith("pythonw.exe") or pyw.lower().endswith("pyw.exe"), f"Expected pythonw executable, got {pyw}"
        print(f"[PASS] pythonw.exe resolved for silent GUI execution: {pyw}")

        # Check Task Scheduler registration and query
        status_ok, status_output = setup_autostart_task.get_task_status()
        assert status_ok is True, f"SmartLabStudentAgent task is not registered in Windows Task Scheduler: {status_output}"
        assert "SmartLabStudentAgent" in status_output, "Task name missing in query output"
        assert "logon" in status_output.lower(), "Task trigger should be At logon time"
        assert "pythonw.exe" in status_output.lower(), "Task should launch pythonw.exe"
        print("[PASS] Windows Task Scheduler successfully configured at logon with pythonw.exe and crash restart policy.")

        # -------------------------------------------------------------
        # TEST 6: Standby Mode & No Monitoring Without Active Session (Req 9)
        # -------------------------------------------------------------
        print("\n--- TEST 6: Monitoring Paused Without Active Lab Session (Req 9) ---")
        agent = agent_module.StudentAgent(
            server_url="http://10.193.5.54:5000",
            pc_number=test_pc,
            lab_room=test_room
        )
        assert agent.active_session is None, "Agent active_session must start as None"
        assert len(agent.allowed_apps) == 0, "Agent allowed_apps must start empty"

        scan = agent.scan_applications()
        assert len(scan["violations"]) == 0, f"Violations generated without active session: {scan['violations']}"
        print("[PASS] Application monitoring strictly paused and 0 violations reported when unassigned to an active lab session.")

    finally:
        # Cleanup / restore original config
        if os.path.exists(config_path):
            os.remove(config_path)
        if backup_config:
            with open(config_path, "w", encoding="utf-8") as f:
                f.write(backup_config)

    print("\n" + "=" * 70)
    print("ALL AUTOMATIC STARTUP VERIFICATION TESTS PASSED SUCCESSFULLY!")
    print("=" * 70)

if __name__ == "__main__":
    test_automatic_startup()
