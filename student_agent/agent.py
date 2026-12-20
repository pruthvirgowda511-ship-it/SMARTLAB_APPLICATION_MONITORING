"""
Smart Lab Student Agent
Lightweight agent installed on student computers to monitor running applications,
verify against active session whitelist, alert students on unauthorized apps,
and report heartbeats and violations to the central teacher server.
"""

import sys
import os
import time
import socket
import platform
import json
import threading
from datetime import datetime
from typing import List, Set, Dict, Any, Optional

import requests
import psutil

# Include parent directory in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from student_agent.system_whitelist import is_system_process

# -------------------------------------------------------------
# PROMINENT HEADLESS ALERT POPUP (LARGE TOPMOST WINDOW)
# -------------------------------------------------------------
_headless_popup_state = {"window": None, "lock": threading.Lock()}

def close_headless_popup():
    """Safely closes any active headless popup when the student complies."""
    with _headless_popup_state["lock"]:
        win = _headless_popup_state["window"]
        if win is not None:
            try:
                win.after(0, win.destroy)
            except Exception:
                pass
            _headless_popup_state["window"] = None

def show_prominent_alert_popup(title: str, header_text: str, body_text: str, app_name: str = "", is_violation: bool = True):
    """
    Displays a prominent, large (540x360), inescapable topmost popup window
    directly in the center of the student's screen in headless mode.
    """
    def _popup():
        with _headless_popup_state["lock"]:
            if _headless_popup_state["window"] is not None:
                try:
                    win = _headless_popup_state["window"]
                    if win.winfo_exists():
                        win.deiconify()
                        win.lift()
                        win.attributes("-topmost", True)
                        win.focus_force()
                        return
                except Exception:
                    pass

        try:
            if platform.system() == "Windows":
                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONHAND)
                except Exception:
                    pass

            import tkinter as tk

            win = tk.Tk()
            with _headless_popup_state["lock"]:
                _headless_popup_state["window"] = win

            win.title(title)
            win_width = 540
            win_height = 360

            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            pos_x = max(0, int((sw - win_width) / 2))
            pos_y = max(0, int((sh - win_height) / 2))
            win.geometry(f"{win_width}x{win_height}+{pos_x}+{pos_y}")
            win.resizable(False, False)

            win.attributes("-topmost", True)
            win.lift()
            win.focus_force()

            bg_main = "#450a0a" if is_violation else "#1e293b"
            bg_hdr = "#7f1d1d" if is_violation else "#0f172a"
            btn_bg = "#dc2626" if is_violation else "#2563eb"

            win.configure(bg=bg_main)

            hdr_frame = tk.Frame(win, bg=bg_hdr, padx=20, pady=14)
            hdr_frame.pack(fill="x")

            lbl_hdr = tk.Label(
                hdr_frame,
                text=header_text,
                font=("Helvetica", 12, "bold"),
                fg="#fee2e2" if is_violation else "#e0f2fe",
                bg=bg_hdr,
                anchor="w"
            )
            lbl_hdr.pack(fill="x")

            body_frame = tk.Frame(win, bg=bg_main, padx=24, pady=16)
            body_frame.pack(fill="both", expand=True)

            if app_name:
                app_box = tk.Frame(body_frame, bg="#2b0606", padx=14, pady=8, relief="ridge", bd=1)
                app_box.pack(fill="x", pady=(0, 12))
                tk.Label(
                    app_box,
                    text=f"Detected Program:  {app_name}",
                    font=("Courier", 12, "bold"),
                    fg="#f87171",
                    bg="#2b0606"
                ).pack(anchor="w")

            lbl_msg = tk.Label(
                body_frame,
                text=body_text,
                font=("Helvetica", 10),
                fg="#fecaca" if is_violation else "#cbd5e1",
                bg=bg_main,
                wraplength=480,
                justify="left"
            )
            lbl_msg.pack(fill="x", pady=(0, 16))

            def on_dismiss():
                try:
                    win.destroy()
                except Exception:
                    pass
                with _headless_popup_state["lock"]:
                    _headless_popup_state["window"] = None

            btn_text = "I Understand — Closing Unauthorized Application Now" if is_violation else "Acknowledge & Dismiss"
            btn_ack = tk.Button(
                body_frame,
                text=btn_text,
                command=on_dismiss,
                font=("Helvetica", 10, "bold"),
                bg=btn_bg,
                fg="#ffffff",
                activebackground="#991b1b" if is_violation else "#1d4ed8",
                activeforeground="#ffffff",
                padx=16,
                pady=10,
                relief="flat",
                cursor="hand2"
            )
            btn_ack.pack(fill="x", side="bottom")

            win.protocol("WM_DELETE_WINDOW", on_dismiss)
            win.mainloop()

        except Exception as e:
            try:
                if platform.system() == "Windows":
                    import ctypes
                    ctypes.windll.user32.MessageBoxW(0, body_text, title, 0x10 | 0x40000)
            except Exception:
                pass
            with _headless_popup_state["lock"]:
                _headless_popup_state["window"] = None

    threading.Thread(target=_popup, daemon=True).start()

def show_system_popup(title: str, message: str):
    show_prominent_alert_popup(title, title, message, is_violation=True)

# Windows-specific active window helper via ctypes (no extra pip libraries needed)
def get_active_window_info() -> Dict[str, Any]:
    """Returns foreground window title, process name, and PID on Windows, or fallback."""
    title = ""
    proc_name = ""
    proc_pid = 0
    try:
        if platform.system() == "Windows":
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value

            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                proc_pid = pid.value
                try:
                    p = psutil.Process(pid.value)
                    proc_name = p.name()
                except Exception:
                    pass
    except Exception:
        pass

    return {"title": title, "process_name": proc_name, "pid": proc_pid}

class StudentAgent:
    def __init__(self, server_url: str = "http://localhost:5000", student_name: str = "Student", roll_number: str = "ROLL-001"):
        self.server_url = server_url.rstrip("/")
        self.hostname = socket.gethostname()
        self.ip_address = self._get_local_ip()
        self.student_id = f"{self.hostname}_{roll_number}"
        self.student_name = student_name
        self.roll_number = roll_number
        self.os_info = f"{platform.system()} {platform.release()}"

        self.running = False
        self.heartbeat_interval = 3.0 # seconds
        self.active_session: Optional[Dict[str, Any]] = None
        self.allowed_apps: Set[str] = set()
        
        # State tracking
        self.known_violations: Dict[str, float] = {} # app_name -> last_reported_time
        self.violation_cooldown = 10.0 # seconds before re-alerting for same process
        self.on_alert_callback = None
        self.on_session_update_callback = None
        self.last_status = "Connected"

    def _get_local_ip(self) -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"

    def register(self) -> bool:
        """Register the student station with the teacher server."""
        url = f"{self.server_url}/api/agent/register"
        payload = {
            "student_id": self.student_id,
            "student_name": self.student_name,
            "roll_number": self.roll_number,
            "hostname": self.hostname,
            "ip_address": self.ip_address,
            "os_info": self.os_info,
            "status": "Active"
        }
        if self.active_session and self.active_session.get("id"):
            payload["session_id"] = self.active_session["id"]
        try:
            resp = requests.post(url, json=payload, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                self._update_session(data.get("active_session"))
                return True
        except Exception as e:
            print(f"[Agent] Registration error: {e}")
        return False

    def _update_session(self, session_data: Optional[Dict[str, Any]]):
        prev_session_id = self.active_session.get("id") if self.active_session else None
        new_session_id = session_data.get("id") if session_data else None

        self.active_session = session_data
        if session_data and "allowed_apps_list" in session_data:
            self.allowed_apps = {app.lower().strip() for app in session_data["allowed_apps_list"]}
        else:
            self.allowed_apps = set()

        if prev_session_id != new_session_id:
            self.known_violations.clear()
            self.was_violating = False
            close_headless_popup()

        if self.on_session_update_callback:
            self.on_session_update_callback(self.active_session)

    def is_whitelisted(self, proc_name: str) -> bool:
        """
        Case-insensitive matching for permitted applications, supporting both with and without .exe.
        """
        if not proc_name:
            return True
        p = proc_name.lower().strip()
        if p in self.allowed_apps:
            return True
        if p.endswith(".exe") and p[:-4] in self.allowed_apps:
            return True
        if f"{p}.exe" in self.allowed_apps:
            return True
        return False

    def scan_applications(self) -> Dict[str, Any]:
        """
        Scan running processes and check foreground active window against allowed whitelist.
        Requirement 8:
        Report violations only when a student actively opens or switches to an unapproved application.
        Do not report normal Windows system processes, background applications, or already approved apps.
        """
        user_processes = []
        violations = []
        current_active = get_active_window_info()
        active_proc = current_active.get("process_name") or ""
        active_title = current_active.get("title") or ""
        active_pid = current_active.get("pid") or 0

        # Collect user-space running processes for telemetry / teacher inspection
        seen_names = set()
        for proc in psutil.process_iter(['name']):
            try:
                name = proc.info['name']
                if not name:
                    continue
                name_clean = name.lower().strip()

                # Filter Windows system processes
                if is_system_process(name_clean):
                    continue

                if name_clean not in seen_names:
                    seen_names.add(name_clean)
                    user_processes.append(name)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # If there is no active session, pause monitoring (no violations reported)
        if not self.active_session or not self.allowed_apps:
            return {
                "running_apps": user_processes[:30],
                "current_app": active_proc or (user_processes[0] if user_processes else "Idle"),
                "current_window": active_title,
                "violations": []
            }

        # Active foreground application check (Requirement 8)
        if active_proc:
            active_clean = active_proc.lower().strip()
            # Only evaluate non-system processes
            if not is_system_process(active_clean):
                if not self.is_whitelisted(active_clean):
                    violations.append({
                        "name": active_proc,
                        "pid": active_pid,
                        "window_title": active_title
                    })

        return {
            "running_apps": user_processes[:30],
            "current_app": active_proc or (user_processes[0] if user_processes else "Idle"),
            "current_window": active_title,
            "violations": violations
        }

    def report_violation(self, app_name: str, window_title: str, pid: int):
        """Submit unauthorized app detection to server."""
        if not self.active_session or not self.active_session.get("id"):
            return

        now = time.time()
        # Cooldown check
        if app_name in self.known_violations:
            if now - self.known_violations[app_name] < self.violation_cooldown:
                return

        self.known_violations[app_name] = now
        url = f"{self.server_url}/api/agent/violation"
        payload = {
            "student_id": self.student_id,
            "session_id": self.active_session["id"] if self.active_session else None,
            "app_name": app_name,
            "window_title": window_title,
            "pid": pid,
            "action_taken": "Warning Issued"
        }
        try:
            requests.post(url, json=payload, timeout=4)
        except Exception as e:
            print(f"[Agent] Failed to post violation: {e}")

        # Trigger local alert
        warning_msg = f"Unauthorized Application Detected: '{app_name}'.\nPlease close it immediately. Laboratory session policy is in effect."
        if self.on_alert_callback:
            self.on_alert_callback(warning_msg, is_violation=True, app_name=app_name)
        else:
            print(f"\n[VIOLATION WARNING] {warning_msg}\n")
            show_system_popup("Smart Lab - Unauthorized Application Warning", warning_msg)

    def heartbeat(self):
        """Send live telemetry to server and process teacher commands/alerts."""
        scan_results = self.scan_applications()
        violations = scan_results["violations"]

        has_violations = len(violations) > 0
        current_status = "Violating" if has_violations else "Active"

        if has_violations:
            self.was_violating = True
            for v in violations:
                self.report_violation(v["name"], v["window_title"], v["pid"])
        elif hasattr(self, "was_violating") and self.was_violating:
            self.was_violating = False
            close_headless_popup()
            if self.on_alert_callback:
                self.on_alert_callback("All running applications comply with lab policy.", is_violation=False, is_resolved=True)

        url = f"{self.server_url}/api/agent/heartbeat"
        payload = {
            "student_id": self.student_id,
            "session_id": self.active_session["id"] if self.active_session else None,
            "student_name": self.student_name,
            "roll_number": self.roll_number,
            "hostname": self.hostname,
            "ip_address": self.ip_address,
            "os_info": self.os_info,
            "status": current_status,
            "current_app": scan_results["current_app"],
            "current_window": scan_results["current_window"],
            "running_apps": scan_results["running_apps"]
        }

        try:
            resp = requests.post(url, json=payload, timeout=4)
            if resp.status_code == 200:
                data = resp.json()
                self._update_session(data.get("active_session"))

                # Process any messages from teacher (only if active session exists)
                if self.active_session:
                    messages = data.get("messages", [])
                    for msg in messages:
                        text = msg.get("message", "")
                        if self.on_alert_callback:
                            self.on_alert_callback(f"Teacher Announcement: {text}", is_violation=False)
                        else:
                            print(f"\n[TEACHER NOTICE] {text}\n")
        except Exception as e:
            # Server might be restarting or momentarily unreachable
            pass

    def start_monitoring_loop(self):
        """Background monitoring worker."""
        self.running = True
        self.register()
        while self.running:
            try:
                self.heartbeat()
            except Exception as e:
                print(f"[Agent Loop Error] {e}")
            time.sleep(self.heartbeat_interval)

    def stop(self):
        self.running = False


# -------------------------------------------------------------
# GRAPHICAL USER INTERFACE (TKINTER) FOR LAB COMPUTERS
# -------------------------------------------------------------

def start_gui_agent(server_url: str, student_name: str, roll_number: str):
    import tkinter as tk
    from tkinter import ttk, messagebox

    agent = StudentAgent(server_url=server_url, student_name=student_name, roll_number=roll_number)

    root = tk.Tk()
    root.title(f"SmartLab Student Station - [{roll_number}]")
    root.geometry("480x420")
    root.configure(bg="#0f172a")

    # Header frame
    header_frame = tk.Frame(root, bg="#1e293b", padx=16, pady=12)
    header_frame.pack(fill="x")

    lbl_title = tk.Label(header_frame, text="Smart Lab Workstation Agent", font=("Helvetica", 13, "bold"), fg="#f8fafc", bg="#1e293b")
    lbl_title.pack(anchor="w")

    lbl_sub = tk.Label(header_frame, text=f"Station: {agent.hostname} | Student: {student_name} ({roll_number})", font=("Helvetica", 9), fg="#94a3b8", bg="#1e293b")
    lbl_sub.pack(anchor="w", pady=(2, 0))

    # Active Session Info Frame
    session_frame = tk.LabelFrame(root, text=" Current Active Lab Session ", font=("Helvetica", 9, "bold"), fg="#38bdf8", bg="#0f172a", padx=12, pady=10)
    session_frame.pack(fill="x", padx=16, pady=12)

    lbl_session_name = tk.Label(session_frame, text="Waiting for teacher to start session...", font=("Helvetica", 10, "bold"), fg="#e2e8f0", bg="#0f172a", wraplength=420, justify="left")
    lbl_session_name.pack(anchor="w")

    lbl_allowed_apps = tk.Label(session_frame, text="Allowed Apps: --", font=("Courier", 8), fg="#10b981", bg="#0f172a", wraplength=420, justify="left")
    lbl_allowed_apps.pack(anchor="w", pady=(6, 0))

    # Alert Box Frame
    alert_frame = tk.Frame(root, bg="#1e293b", padx=12, pady=10, relief="groove", bd=1)
    alert_frame.pack(fill="x", padx=16, pady=4)

    lbl_alert_title = tk.Label(alert_frame, text="Status: Connected & In Compliance", font=("Helvetica", 9, "bold"), fg="#10b981", bg="#1e293b")
    lbl_alert_title.pack(anchor="w")

    lbl_alert_msg = tk.Label(alert_frame, text="No violations detected. Please keep only approved applications open.", font=("Helvetica", 8), fg="#cbd5e1", bg="#1e293b", wraplength=420, justify="left")
    lbl_alert_msg.pack(anchor="w", pady=(4, 0))

    # System Status Bar
    status_bar = tk.Label(root, text=f"Server: {server_url} | Monitoring Active", font=("Helvetica", 8), fg="#64748b", bg="#0f172a", anchor="w", padx=16)
    status_bar.pack(side="bottom", fill="x", pady=8)

    active_popup = {"win": None}

    def show_violation_modal(app_name):
        if active_popup["win"] and active_popup["win"].winfo_exists():
            return
        pop = tk.Toplevel(root)
        pop.title("⚠️ SMART LAB VIOLATION WARNING")
        pop.geometry("450x260")
        pop.configure(bg="#450a0a")
        pop.attributes("-topmost", True)
        pop.lift()
        pop.focus_force()
        active_popup["win"] = pop

        p_hdr = tk.Frame(pop, bg="#7f1d1d", padx=16, pady=12)
        p_hdr.pack(fill="x")
        tk.Label(p_hdr, text="⚠️ UNAUTHORIZED APPLICATION DETECTED", font=("Helvetica", 11, "bold"), fg="#fee2e2", bg="#7f1d1d").pack(anchor="w")

        p_body = tk.Frame(pop, bg="#450a0a", padx=18, pady=14)
        p_body.pack(fill="both", expand=True)

        tk.Label(p_body, text=f"Executable: '{app_name}'", font=("Courier", 11, "bold"), fg="#f87171", bg="#450a0a").pack(anchor="w", pady=(0, 6))
        tk.Label(
            p_body, 
            text="This application is NOT permitted during the active lab session.\n\nPlease close this program immediately to maintain compliance. Your instructor has been notified on the Teacher Dashboard.",
            font=("Helvetica", 9), 
            fg="#fecaca", 
            bg="#450a0a", 
            wraplength=410, 
            justify="left"
        ).pack(anchor="w", pady=(0, 14))

        def acknowledge():
            pop.destroy()
            root.attributes("-topmost", False)

        btn_ack = tk.Button(
            p_body, 
            text="I Understand - Closing Application Now", 
            command=acknowledge, 
            font=("Helvetica", 9, "bold"), 
            bg="#dc2626", 
            fg="#ffffff", 
            relief="flat", 
            padx=12, 
            pady=6, 
            cursor="hand2"
        )
        btn_ack.pack(fill="x")

    # Callbacks to update UI from background agent
    def on_session_update(sess):
        def update():
            if sess:
                lbl_session_name.config(text=f"{sess.get('name', 'Lab Session')} ({sess.get('course_code', '')})", fg="#60a5fa")
                apps = sess.get("allowed_apps_list", [])
                lbl_allowed_apps.config(text="Allowed: " + ", ".join(apps) if apps else "All Allowed")
            else:
                lbl_session_name.config(text="No active session currently configured by teacher.", fg="#94a3b8")
                lbl_allowed_apps.config(text="Allowed: All applications permitted when no session is active.")
        root.after(0, update)

    def on_alert(msg, is_violation=True, is_resolved=False, app_name=""):
        def update():
            if is_violation:
                lbl_alert_title.config(text="[WARNING] Unauthorized Application Detected!", fg="#ef4444")
                lbl_alert_msg.config(text=msg, fg="#fca5a5")
                alert_frame.config(bg="#450a0a")
                lbl_alert_title.config(bg="#450a0a")
                lbl_alert_msg.config(bg="#450a0a")

                try:
                    root.deiconify()
                    root.attributes("-topmost", True)
                    root.lift()
                    root.focus_force()
                except Exception:
                    pass

                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONHAND)
                except Exception:
                    try:
                        root.bell()
                    except Exception:
                        pass

                show_violation_modal(app_name or "Distracting App")

            elif is_resolved:
                lbl_alert_title.config(text="Status: Connected & In Compliance", fg="#10b981")
                lbl_alert_msg.config(text="No violations detected. Please keep only approved applications open.", fg="#cbd5e1")
                alert_frame.config(bg="#1e293b")
                lbl_alert_title.config(bg="#1e293b")
                lbl_alert_msg.config(bg="#1e293b")
                try:
                    root.attributes("-topmost", False)
                    if active_popup["win"] and active_popup["win"].winfo_exists():
                        active_popup["win"].destroy()
                except Exception:
                    pass
            else:
                lbl_alert_title.config(text="[NOTICE] Instructor Message", fg="#fbbf24")
                lbl_alert_msg.config(text=msg, fg="#fef08a")
                alert_frame.config(bg="#422006")
                lbl_alert_title.config(bg="#422006")
                lbl_alert_msg.config(bg="#422006")
                try:
                    root.deiconify()
                    root.attributes("-topmost", True)
                    root.lift()
                except Exception:
                    pass
        root.after(0, update)

    agent.on_session_update_callback = on_session_update
    agent.on_alert_callback = on_alert

    # Start background agent thread
    agent_thread = threading.Thread(target=agent.start_monitoring_loop, daemon=True)
    agent_thread.start()

    def on_closing():
        agent.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()
