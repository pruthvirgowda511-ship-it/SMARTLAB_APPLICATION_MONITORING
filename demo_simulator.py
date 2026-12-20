"""
Smart Lab Multi-Student Lab Simulator
Simulates multiple student workstations in a computer laboratory session to demonstrate
live dashboard metrics, real-time heartbeats, process tracking, and unauthorized application detection.
"""

import time
import random
import requests
import sys
import os
import threading

SERVER_URL = "http://localhost:5000"

STUDENTS = [
    {"name": "Aarav Sharma",   "roll": "CS2026-001", "ip": "192.168.1.101", "unauthorized_chance": 0.0, "bad_app": "discord.exe"},
    {"name": "Diya Sen",       "roll": "CS2026-002", "ip": "192.168.1.102", "unauthorized_chance": 0.0, "bad_app": "spotify.exe"},
    {"name": "Rohan Verma",    "roll": "CS2026-003", "ip": "192.168.1.103", "unauthorized_chance": 0.6, "bad_app": "discord.exe"},
    {"name": "Ananya Joshi",   "roll": "CS2026-004", "ip": "192.168.1.104", "unauthorized_chance": 0.0, "bad_app": "steam.exe"},
    {"name": "Karthik Menon",  "roll": "CS2026-005", "ip": "192.168.1.105", "unauthorized_chance": 0.8, "bad_app": "steam.exe"},
    {"name": "Meera Patel",    "roll": "CS2026-006", "ip": "192.168.1.106", "unauthorized_chance": 0.0, "bad_app": "vlc.exe"},
    {"name": "Varun Reddy",    "roll": "CS2026-007", "ip": "192.168.1.107", "unauthorized_chance": 0.7, "bad_app": "spotify.exe"},
    {"name": "Tanvi Gupta",    "roll": "CS2026-008", "ip": "192.168.1.108", "unauthorized_chance": 0.0, "bad_app": "epicgameslauncher.exe"}
]

ALLOWED_PRESET = ["code.exe", "python.exe", "py.exe", "cmd.exe", "windowsterminal.exe", "idle.exe"]

def simulate_student(student_info: dict, stop_event: threading.Event):
    student_id = f"LAB-PC{student_info['roll'][-3:]}_{student_info['roll']}"
    name = student_info["name"]
    roll = student_info["roll"]
    ip = student_info["ip"]
    hostname = f"LAB-PC{student_info['roll'][-3:]}"
    bad_app = student_info["bad_app"]
    violation_prob = student_info["unauthorized_chance"]

    # Initial registration
    reg_payload = {
        "student_id": student_id,
        "student_name": name,
        "roll_number": roll,
        "hostname": hostname,
        "ip_address": ip,
        "os_info": "Windows 11 Education",
        "status": "Active"
    }
    try:
        requests.post(f"{SERVER_URL}/api/agent/register", json=reg_payload, timeout=5)
    except Exception as e:
        print(f"[{name}] Register failed: {e}")

    violation_reported = False

    while not stop_event.is_set():
        try:
            # Determine apps running
            running_apps = ["code.exe", "python.exe", "cmd.exe", "explorer.exe"]
            is_violating = False
            current_app = "code.exe"

            # Check if this student decides to launch an unapproved app
            if random.random() < violation_prob:
                is_violating = True
                current_app = bad_app
                if bad_app not in running_apps:
                    running_apps.append(bad_app)

            status = "Violating" if is_violating else "Active"

            # If violating, post violation event periodically
            if is_violating and not violation_reported:
                v_payload = {
                    "student_id": student_id,
                    "app_name": bad_app,
                    "window_title": f"{bad_app.split('.')[0].title()} - Inactive Workspace",
                    "pid": random.randint(3000, 18000),
                    "action_taken": "Warning Issued"
                }
                requests.post(f"{SERVER_URL}/api/agent/violation", json=v_payload, timeout=4)
                violation_reported = True
                print(f"[VIOLATION DETECTED] {name} ({roll}) running unauthorized app: {bad_app}")
            elif not is_violating:
                violation_reported = False

            # Send heartbeat
            hb_payload = {
                "student_id": student_id,
                "student_name": name,
                "roll_number": roll,
                "hostname": hostname,
                "ip_address": ip,
                "os_info": "Windows 11 Education",
                "status": status,
                "current_app": current_app,
                "current_window": f"{current_app} - Active Session",
                "running_apps": running_apps
            }
            resp = requests.post(f"{SERVER_URL}/api/agent/heartbeat", json=hb_payload, timeout=4)
            if resp.status_code == 200:
                data = resp.json()
                for msg in data.get("messages", []):
                    print(f"[{name} received teacher notice]: {msg.get('message')}")

        except Exception as e:
            pass

        # Jitter sleep around 3 seconds
        time.sleep(2.5 + random.random() * 1.5)

def main():
    print("=" * 65)
    print("  SMART LAB MULTI-COMPUTER SIMULATOR")
    print(f"  Target Server: {SERVER_URL}")
    print(f"  Simulating {len(STUDENTS)} laboratory workstations simultaneously...")
    print("=" * 65)

    stop_event = threading.Event()
    threads = []

    for s in STUDENTS:
        t = threading.Thread(target=simulate_student, args=(s, stop_event), daemon=True)
        t.start()
        threads.append(t)
        time.sleep(0.3)

    print("\n[Simulator Running] Open http://localhost:5000 in your browser to watch live!")
    print("Press Ctrl+C to terminate the simulator.\n")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping simulated student agents...")
        stop_event.set()
        for t in threads:
            t.join(timeout=1.0)
        print("Simulator finished.")

if __name__ == "__main__":
    main()
