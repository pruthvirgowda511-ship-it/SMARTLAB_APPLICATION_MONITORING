"""
Smart Lab - Standalone Student Agent (Single-File Version)
Can be copied to any student PC as a single file.

Requirements on student PC:
    py -m pip install requests psutil

Usage:
    py student_standalone_agent.py --server http://10.193.5.54:5000 --name "Student Name" --roll "CS2026-001"
"""

import sys
import os
import re
import time
import socket
import platform
import json
import threading
import argparse
from typing import List, Set, Dict, Any, Optional

try:
    import requests
    import psutil
except ImportError:
    print("=" * 60)
    print("ERROR: Missing required libraries ('requests' and 'psutil').")
    print("Please install them on this student computer by running:")
    print("    py -m pip install requests psutil")
    print("=" * 60)
    input("Press Enter to exit...")
    sys.exit(1)

# -------------------------------------------------------------
# OS SYSTEM PROCESS WHITELIST (PREVENTS FALSE POSITIVES)
# -------------------------------------------------------------
SYSTEM_PROCESS_WHITELIST = {
    # Windows core & system processes
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", 
    "wininit.exe", "services.exe", "lsass.exe", "svchost.exe", "fontdrvhost.exe",
    "winlogon.exe", "dwm.exe", "spoolsv.exe", "explorer.exe", "sihost.exe", 
    "taskhostw.exe", "ctfmon.exe", "runtimebroker.exe", "shellexperiencehost.exe",
    "searchapp.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "lockapp.exe", "applicationframehost.exe", "smartscreen.exe",
    "audiodg.exe", "conhost.exe", "wlanext.exe", "dashost.exe",
    "textinputhost.exe", "dllhost.exe", "taskmgr.exe", "msmpeng.exe",
    "nissrv.exe", "securityhealthservice.exe", "securityhealthsystray.exe",
    "wmiprvse.exe", "compattelrunner.exe", "werfault.exe", "mousocoreworker.exe",
    "usoclient.exe", "trustedinstaller.exe", "tiworker.exe", "wudfhost.exe",
    
    # Common input & hardware helpers
    "igfxcuiservice.exe", "igfxtray.exe", "hkcmd.exe", "nvvsvc.exe",
    "nvcontainer.exe", "rtkngui64.exe", "wavesmaxxaudio.exe", "hpaudioanalytics.exe",
    
    # Student Agent itself
    "smart_lab_agent.exe", "smart_lab_agent", "python.exe", "pythonw.exe", "py.exe",
    
    # Linux system services
    "systemd", "kthreadd", "dbus-daemon", "networkmanager", "pipewire",
    "pulseaudio", "xorg", "wayland", "gnome-shell", "bash", "zsh", "sh"
}

def is_system_process(proc_name: str) -> bool:
    if not proc_name:
        return True
    return proc_name.lower().strip() in SYSTEM_PROCESS_WHITELIST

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
            # If popup is already showing, bring it to the absolute front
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
            # Play audible alert sound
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

            # Center on screen
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            pos_x = max(0, int((sw - win_width) / 2))
            pos_y = max(0, int((sh - win_height) / 2))
            win.geometry(f"{win_width}x{win_height}+{pos_x}+{pos_y}")
            win.resizable(False, False)

            # Force to front and stay on top of any game or full-screen app
            win.attributes("-topmost", True)
            win.lift()
            win.focus_force()

            bg_main = "#450a0a" if is_violation else "#1e293b"
            bg_hdr = "#7f1d1d" if is_violation else "#0f172a"
            btn_bg = "#dc2626" if is_violation else "#2563eb"

            win.configure(bg=bg_main)

            # Top Header Bar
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

            # Main Body Frame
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
            # Fallback to system message box if Tkinter GUI fails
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
    """Fallback helper for backward compatibility."""
    show_prominent_alert_popup(title, title, message, is_violation=True)

def get_active_window_info() -> Dict[str, Any]:
    """Returns foreground window title, process name, and PID on Windows."""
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

# -------------------------------------------------------------
# STUDENT AGENT LOGIC
# -------------------------------------------------------------
class StudentAgent:
    def __init__(
        self,
        server_url: str = "http://10.193.5.54:5000",
        pc_number: str = "",
        lab_room: str = "",
        student_name: str = "",
        roll_number: str = "",
        session_id: Optional[int] = None,
        course_code: str = "",
        teacher_id: Optional[int] = None
    ):
        self.server_url = server_url.rstrip("/")
        self.hostname = socket.gethostname()
        self.ip_address = self._get_local_ip()

        # Workstation Identity: PC Number + Lab Room
        raw_pc = (pc_number or roll_number or self.hostname).strip().upper()
        raw_room = (lab_room or "LAB-1").strip().upper()
        self.pc_number = raw_pc
        self.lab_room = raw_room

        # Derive stable, deterministic workstation device ID (e.g. LAB-1_PC-01)
        clean_room = re.sub(r'[^A-Za-z0-9_-]', '', self.lab_room.replace(' ', '-')) or "LAB-1"
        clean_pc = re.sub(r'[^A-Za-z0-9_-]', '', self.pc_number.replace(' ', '-')) or self.hostname
        self.student_id = f"{clean_room}_{clean_pc}"

        # Backward compatibility for legacy handlers
        self.student_name = student_name or self.pc_number
        self.roll_number = roll_number or self.lab_room
        self.os_info = f"{platform.system()} {platform.release()}"

        self.requested_session_id = session_id
        self.requested_course = course_code.strip() if course_code else ""
        self.requested_teacher_id = teacher_id

        self.running = False
        self.heartbeat_interval = 3.0
        self.active_session: Optional[Dict[str, Any]] = None
        self.allowed_apps: Set[str] = set()
        self.was_violating = False
        
        self.known_violations: Dict[str, float] = {}
        self.violation_cooldown = 10.0
        self.on_alert_callback = None
        self.on_session_update_callback = None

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
        url = f"{self.server_url}/api/agent/register"
        payload = {
            "student_id": self.student_id,
            "pc_number": self.pc_number,
            "lab_room": self.lab_room,
            "student_name": self.student_name,
            "roll_number": self.roll_number,
            "hostname": self.hostname,
            "ip_address": self.ip_address,
            "os_info": self.os_info,
            "status": "Active"
        }
        if self.requested_session_id:
            payload["session_id"] = self.requested_session_id
        elif self.active_session and self.active_session.get("id"):
            payload["session_id"] = self.active_session["id"]
        if self.requested_course:
            payload["course_code"] = self.requested_course
        if self.requested_teacher_id:
            payload["teacher_id"] = self.requested_teacher_id

        try:
            resp = requests.post(url, json=payload, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                self._update_session(data.get("active_session"))
                sess_info = data.get("active_session")
                if sess_info:
                    print(f"[Agent Diagnostic] Registered: Station='{self.pc_number}' ({self.lab_room}) | ID='{self.student_id}' | Session=#{sess_info.get('id')} ('{sess_info.get('name')}') | Teacher ID={sess_info.get('teacher_id')}")
                else:
                    reason = data.get("standby_reason") or "Waiting for teacher to start a lab session"
                    print(f"[Agent Diagnostic] Registered: Station='{self.pc_number}' ({self.lab_room}) | ID='{self.student_id}' | Status=Standby | Reason: {reason}")
                return True
        except Exception as e:
            print(f"[Agent] Unable to reach teacher server ({e}). Retrying...")
        return False

    def _update_session(self, session_data: Optional[Dict[str, Any]]):
        prev_session_id = self.active_session.get("id") if self.active_session else None
        new_session_id = session_data.get("id") if session_data else None

        self.active_session = session_data
        if session_data and "allowed_apps_list" in session_data:
            self.allowed_apps = {app.lower().strip() for app in session_data["allowed_apps_list"]}
        else:
            self.allowed_apps = set()

        # If session changed or concluded, reset violation tracking and close alert popups
        if prev_session_id != new_session_id:
            self.known_violations.clear()
            self.was_violating = False
            close_headless_popup()
            if prev_session_id is None and new_session_id is not None:
                print(f"[Agent] Attached to Active Session #{new_session_id}: '{session_data.get('name')}' (Teacher #{session_data.get('teacher_id')})")
            elif prev_session_id is not None and new_session_id is None:
                print(f"[Agent] Previous Session #{prev_session_id} ended. Returning to Standby mode (monitoring paused).")

        if self.on_session_update_callback:
            self.on_session_update_callback(self.active_session)

    def is_whitelisted(self, proc_name: str) -> bool:
        """Case-insensitive matching for permitted applications, supporting both with and without .exe."""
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
        Requirement 8 & 11:
        Report violations only when an active session is running and student switches to an unapproved app.
        When no session is active, monitoring is paused and no violations are reported.
        """
        user_processes = []
        violations = []
        current_active = get_active_window_info()
        active_proc = current_active.get("process_name") or ""
        active_title = current_active.get("title") or ""
        active_pid = current_active.get("pid") or 0

        seen_names = set()
        for proc in psutil.process_iter(['name']):
            try:
                name = proc.info['name']
                if not name:
                    continue
                name_clean = name.lower().strip()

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
        """Submit unauthorized app detection to server (only when active session exists)."""
        if not self.active_session or not self.active_session.get("id"):
            return

        now = time.time()
        if app_name in self.known_violations:
            if now - self.known_violations[app_name] < self.violation_cooldown:
                return

        self.known_violations[app_name] = now
        url = f"{self.server_url}/api/agent/violation"
        payload = {
            "student_id": self.student_id,
            "pc_number": self.pc_number,
            "lab_room": self.lab_room,
            "session_id": self.active_session["id"],
            "app_name": app_name,
            "window_title": window_title,
            "pid": pid,
            "action_taken": "Warning Issued"
        }
        try:
            requests.post(url, json=payload, timeout=4)
        except Exception:
            pass

        warning_msg = f"Unauthorized Application Detected: '{app_name}'.\nPlease close it immediately. Laboratory session policy is in effect."
        if self.on_alert_callback:
            self.on_alert_callback(warning_msg, is_violation=True, app_name=app_name)
        else:
            print(f"\n[VIOLATION WARNING] {warning_msg}\n")
            show_prominent_alert_popup(
                title="⚠️ SMART LAB VIOLATION WARNING",
                header_text="⚠️ UNAUTHORIZED APPLICATION DETECTED",
                body_text="This program is NOT permitted during the active lab session.\n\nPlease close this application immediately to maintain lab compliance.\nYour instructor has been notified on the Teacher Dashboard.",
                app_name=app_name,
                is_violation=True
            )

    def heartbeat(self):
        scan_results = self.scan_applications()
        violations = scan_results["violations"]

        has_violations = len(violations) > 0
        current_status = "Violating" if has_violations else ("Active" if self.active_session else "Standby")

        if has_violations and self.active_session:
            self.was_violating = True
            for v in violations:
                self.report_violation(v["name"], v["window_title"], v["pid"])
        elif self.was_violating:
            # Student closed the unauthorized apps and is now compliant!
            self.was_violating = False
            close_headless_popup()
            if self.on_alert_callback:
                self.on_alert_callback("All running applications comply with lab policy.", is_violation=False, is_resolved=True)

        url = f"{self.server_url}/api/agent/heartbeat"
        payload = {
            "student_id": self.student_id,
            "pc_number": self.pc_number,
            "lab_room": self.lab_room,
            "session_id": self.active_session["id"] if self.active_session else self.requested_session_id,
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
        if self.requested_course:
            payload["course_code"] = self.requested_course
        if self.requested_teacher_id:
            payload["teacher_id"] = self.requested_teacher_id

        try:
            resp = requests.post(url, json=payload, timeout=4)
            if resp.status_code == 200:
                data = resp.json()
                self._update_session(data.get("active_session"))

                # Process any messages from teacher (only if actively in a valid session)
                if self.active_session:
                    messages = data.get("messages", [])
                    for msg in messages:
                        text = msg.get("message", "")
                        if self.on_alert_callback:
                            self.on_alert_callback(f"Teacher Announcement: {text}", is_violation=False)
                        else:
                            print(f"\n[TEACHER NOTICE] {text}\n")
                            show_prominent_alert_popup(
                                title="📢 INSTRUCTOR NOTICE",
                                header_text="📢 MESSAGE FROM YOUR TEACHER",
                                body_text=f"The teacher has sent you an official instruction:\n\n\"{text}\"",
                                app_name="",
                                is_violation=False
                            )
        except Exception:
            pass

    def start_monitoring_loop(self):
        self.running = True
        self.register()
        while self.running:
            try:
                self.heartbeat()
            except Exception as e:
                pass
            time.sleep(self.heartbeat_interval)

    def stop(self):
        self.running = False


# -------------------------------------------------------------
# SINGLE INSTANCE ENFORCEMENT & RESTORE (REQUIREMENT 7)
# -------------------------------------------------------------
_single_instance_mutex = None

def acquire_single_instance_lock(lock_name: str = "SmartLab_Student_Workstation_Agent") -> bool:
    """
    Ensures only a single instance of the Student Agent runs at any time on this computer.
    Uses a Windows Named Mutex. Returns True if this process acquired the lock, False if another instance is running.
    """
    global _single_instance_mutex
    if platform.system() == "Windows":
        try:
            import ctypes
            mutex_name = f"Local\\{lock_name}"
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateMutexW(None, True, mutex_name)
            last_err = kernel32.GetLastError()
            if handle and last_err == 183:  # ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(handle)
                return False
            _single_instance_mutex = handle
            return True
        except Exception:
            pass
    # Fallback to file lock with live process check
    try:
        lock_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".agent.lock")
        if os.path.exists(lock_file):
            try:
                with open(lock_file, "r") as f:
                    old_pid = int(f.read().strip())
                if psutil.pid_exists(old_pid):
                    return False
            except Exception:
                pass
        with open(lock_file, "w") as f:
            f.write(str(os.getpid()))
        return True
    except Exception:
        return True

def release_single_instance_lock():
    """Releases the named mutex or lock file."""
    global _single_instance_mutex
    if _single_instance_mutex and platform.system() == "Windows":
        try:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(_single_instance_mutex)
        except Exception:
            pass
        _single_instance_mutex = None
    try:
        lock_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".agent.lock")
        if os.path.exists(lock_file):
            os.remove(lock_file)
    except Exception:
        pass

def bring_existing_window_to_front():
    """Finds and restores any existing SmartLab Station window to the foreground on Windows."""
    if platform.system() == "Windows":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            
            def _enum_proc(hwnd, lParam):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if "SmartLab" in buf.value:
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.SetForegroundWindow(hwnd)
                        return False
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            user32.EnumWindows(WNDENUMPROC(_enum_proc), 0)
        except Exception:
            pass

# -------------------------------------------------------------
# GRAPHICAL NOTIFICATION INTERFACE (TKINTER)
# -------------------------------------------------------------
def start_gui(agent: StudentAgent):
    import tkinter as tk
    root = tk.Tk()
    root.title(f"SmartLab Station - [{agent.pc_number} | {agent.lab_room}]")
    root.geometry("480x420")
    root.configure(bg="#0f172a")

    # Header
    hdr = tk.Frame(root, bg="#1e293b", padx=16, pady=12)
    hdr.pack(fill="x")
    tk.Label(hdr, text="Smart Lab Workstation Agent", font=("Helvetica", 13, "bold"), fg="#f8fafc", bg="#1e293b").pack(anchor="w")
    tk.Label(hdr, text=f"Station: {agent.pc_number}  |  Room: {agent.lab_room}  |  Host: {agent.hostname}", font=("Helvetica", 9), fg="#94a3b8", bg="#1e293b").pack(anchor="w", pady=(2, 0))

    # Session Frame
    sf = tk.LabelFrame(root, text=" Active Lab Session ", font=("Helvetica", 9, "bold"), fg="#38bdf8", bg="#0f172a", padx=12, pady=10)
    sf.pack(fill="x", padx=16, pady=12)
    lbl_session = tk.Label(sf, text="Waiting for Teacher to Start a Lab Session", font=("Helvetica", 10, "bold"), fg="#f59e0b", bg="#0f172a", wraplength=420, justify="left")
    lbl_session.pack(anchor="w")
    lbl_apps = tk.Label(sf, text="Allowed Apps: Standby — Monitoring paused.", font=("Courier", 8), fg="#94a3b8", bg="#0f172a", wraplength=420, justify="left")
    lbl_apps.pack(anchor="w", pady=(6, 0))

    # Alert Box
    af = tk.Frame(root, bg="#1e293b", padx=12, pady=10, relief="groove", bd=1)
    af.pack(fill="x", padx=16, pady=4)
    lbl_alt_title = tk.Label(af, text="Status: Registered – Waiting for Session", font=("Helvetica", 9, "bold"), fg="#fbbf24", bg="#1e293b")
    lbl_alt_title.pack(anchor="w")
    lbl_alt_msg = tk.Label(af, text="Registered with teacher server. Waiting for teacher to start a lab session...", font=("Helvetica", 8), fg="#cbd5e1", bg="#1e293b", wraplength=420, justify="left")
    lbl_alt_msg.pack(anchor="w", pady=(4, 0))

    # Bottom status
    tk.Label(root, text=f"Teacher Server: {agent.server_url} | Monitoring Ready", font=("Helvetica", 8), fg="#64748b", bg="#0f172a", anchor="w", padx=16).pack(side="bottom", fill="x", pady=8)

    def on_session_update(sess):
        def update():
            if sess:
                lbl_session.config(text=f"{sess.get('name', 'Lab Session')} ({sess.get('course_code', '')})", fg="#60a5fa")
                apps = sess.get("allowed_apps_list", [])
                lbl_apps.config(text="Allowed: " + (", ".join(apps) if apps else "All Allowed"), fg="#10b981")
                lbl_alt_title.config(text="Status: Connected & In Compliance", fg="#10b981")
                lbl_alt_msg.config(text="Keep only approved applications open for this session.", fg="#cbd5e1")
            else:
                lbl_session.config(text="Waiting for Teacher to Start a Lab Session", fg="#f59e0b")
                lbl_apps.config(text="Allowed Apps: Standby — Monitoring paused.", fg="#94a3b8")
                lbl_alt_title.config(text="Status: Registered – Waiting for Session", fg="#fbbf24")
                lbl_alt_msg.config(text="Registered with teacher server. Waiting for teacher to start a lab session...", fg="#cbd5e1")
        root.after(0, update)

    # Active warning popup tracking
    active_popup = {"win": None}

    def show_violation_modal(app_name):
        """Shows a bright, topmost alert dialog directly over any full-screen or focused app."""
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

    def on_alert(msg, is_violation=True, is_resolved=False, app_name=""):
        def update():
            if is_violation:
                lbl_alt_title.config(text="[WARNING] Unauthorized Application Detected!", fg="#ef4444")
                lbl_alt_msg.config(text=msg, fg="#fca5a5")
                af.config(bg="#450a0a")
                lbl_alt_title.config(bg="#450a0a")
                lbl_alt_msg.config(bg="#450a0a")

                # Bring SmartLab window to front
                try:
                    root.deiconify()
                    root.attributes("-topmost", True)
                    root.lift()
                    root.focus_force()
                except Exception:
                    pass

                # Play alert chime
                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONHAND)
                except Exception:
                    try:
                        root.bell()
                    except Exception:
                        pass

                # Display popup modal on screen
                show_violation_modal(app_name or "Distracting App")

            elif is_resolved:
                # Student closed the app! Return to green
                lbl_alt_title.config(text="Status: Connected & In Compliance", fg="#10b981")
                lbl_alt_msg.config(text="All running applications comply with lab policy.", fg="#cbd5e1")
                af.config(bg="#1e293b")
                lbl_alt_title.config(bg="#1e293b")
                lbl_alt_msg.config(bg="#1e293b")
                try:
                    root.attributes("-topmost", False)
                    if active_popup["win"] and active_popup["win"].winfo_exists():
                        active_popup["win"].destroy()
                except Exception:
                    pass
            else:
                lbl_alt_title.config(text="[NOTICE] Instructor Message", fg="#fbbf24")
                lbl_alt_msg.config(text=msg, fg="#fef08a")
                af.config(bg="#422006")
                lbl_alt_title.config(bg="#422006")
                lbl_alt_msg.config(bg="#422006")
                try:
                    root.deiconify()
                    root.attributes("-topmost", True)
                    root.lift()
                except Exception:
                    pass
        root.after(0, update)

    agent.on_session_update_callback = on_session_update
    agent.on_alert_callback = on_alert

    threading.Thread(target=agent.start_monitoring_loop, daemon=True).start()

    def on_closing():
        if agent.active_session:
            # Requirement 8: Keep monitoring status visible during an active lab session
            try:
                import tkinter.messagebox as mb
                mb.showwarning(
                    "Smart Lab Session in Progress",
                    "A laboratory session is currently active.\nThe workstation monitoring window must remain open during lab sessions.\n\nThe window will be minimized."
                )
            except Exception:
                pass
            root.iconify()
        else:
            agent.stop()
            root.destroy()
            release_single_instance_lock()
            sys.exit(0)

    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()


# -------------------------------------------------------------
# MAIN ENTRYPOINT
# -------------------------------------------------------------
def main():
    # Load cached workstation settings if present (Requirement 1 & 2)
    config_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(config_dir, "workstation_config.json")
    saved_config = {}
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                saved_config = json.load(f)
        except Exception:
            saved_config = {}

    parser = argparse.ArgumentParser(description="Smart Lab Standalone Student Workstation Agent")
    parser.add_argument("--server", default=saved_config.get("server", "http://10.193.5.54:5000"), help="Teacher server URL (e.g. http://10.193.5.54:5000)")
    parser.add_argument("--pc", default=saved_config.get("pc_number", ""), help="PC Number (e.g. PC-01)")
    parser.add_argument("--room", default=saved_config.get("lab_room", ""), help="Lab Room (e.g. LAB-1)")
    parser.add_argument("--session", type=int, default=None, help="Authorized Lab Session ID")
    parser.add_argument("--course", default="", help="Authorized Course Code (e.g. CS101)")
    parser.add_argument("--teacher", type=int, default=None, help="Authorized Teacher ID")
    parser.add_argument("--headless", action="store_true", help="Run without graphical window")
    parser.add_argument("--install-autostart", action="store_true", help="Configure Windows Task Scheduler logon autostart")
    parser.add_argument("--remove-autostart", action="store_true", help="Remove Windows Task Scheduler autostart task")
    # Legacy arguments preserved for backward compatibility without prompting
    parser.add_argument("--name", default="", help=argparse.SUPPRESS)
    parser.add_argument("--roll", default="", help=argparse.SUPPRESS)

    args = parser.parse_args()

    # Handle Task Scheduler configuration requests
    if args.install_autostart or args.remove_autostart:
        try:
            import setup_autostart_task
            if args.install_autostart:
                ok, msg = setup_autostart_task.install_task()
            else:
                ok, msg = setup_autostart_task.remove_task()
            print(f"[{'SUCCESS' if ok else 'ERROR'}] {msg}")
            sys.exit(0 if ok else 1)
        except Exception as e:
            print(f"[ERROR] Task Scheduler configuration failed: {e}")
            sys.exit(1)

    # Requirement 7: Do not create duplicate running agent instances
    if not acquire_single_instance_lock():
        print("[Agent] An instance of Smart Lab Student Agent is already running on this workstation.")
        bring_existing_window_to_front()
        sys.exit(0)

    # Determine PC Number and Lab Room (Requirements 1 & 2)
    pc_number = (args.pc or args.roll or saved_config.get("pc_number") or "").strip().upper()
    lab_room = (args.room or saved_config.get("lab_room") or "").strip().upper()

    # Only ask for PC Number and Lab Room if not provided via command line or config file
    if not pc_number:
        if sys.stdin and sys.stdin.isatty():
            try:
                pc_number = input("Enter PC Number (e.g. PC-01): ").strip().upper()
            except Exception:
                pass
        if not pc_number:
            try:
                import tkinter as tk
                from tkinter import simpledialog
                _root = tk.Tk()
                _root.withdraw()
                pc_val = simpledialog.askstring("Smart Lab Setup", "Enter PC Number (e.g. PC-01):", parent=_root)
                _root.destroy()
                if pc_val:
                    pc_number = pc_val.strip().upper()
            except Exception:
                pass
        if not pc_number:
            pc_number = "PC-01"

    if not lab_room:
        if sys.stdin and sys.stdin.isatty():
            try:
                entered_room = input("Enter Lab Room [default: LAB-1]: ").strip().upper()
                if entered_room:
                    lab_room = entered_room
            except Exception:
                pass
        if not lab_room:
            try:
                import tkinter as tk
                from tkinter import simpledialog
                _root = tk.Tk()
                _root.withdraw()
                rm_val = simpledialog.askstring("Smart Lab Setup", "Enter Lab Room [default: LAB-1]:", parent=_root)
                _root.destroy()
                if rm_val:
                    lab_room = rm_val.strip().upper()
            except Exception:
                pass
        if not lab_room:
            lab_room = "LAB-1"

    # Save workstation identity for automatic future reboots / background service (Requirements 1 & 2)
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump({
                "server": args.server,
                "pc_number": pc_number,
                "lab_room": lab_room
            }, f, indent=2)
    except Exception:
        pass

    # Requirement 6: Restart automatically if the agent crashes, with a reasonable restart delay
    restart_delay = 5.0
    while True:
        try:
            agent = StudentAgent(
                server_url=args.server,
                pc_number=pc_number,
                lab_room=lab_room,
                student_name=args.name.strip() or pc_number,
                roll_number=pc_number,
                session_id=args.session,
                course_code=args.course,
                teacher_id=args.teacher
            )

            print("=" * 65, flush=True)
            print("  SMART LAB WORKSTATION AGENT", flush=True)
            print(f"  Teacher Server: {args.server}", flush=True)
            print(f"  Workstation:    {pc_number} (Room: {lab_room})", flush=True)
            print(f"  Device ID:      {agent.student_id}", flush=True)
            if args.session:
                print(f"  Session Filter: #{args.session}", flush=True)
            if args.course:
                print(f"  Course Filter:  {args.course}", flush=True)
            print("=" * 65, flush=True)

            if args.headless:
                print("[Agent] Running in background mode. Press Ctrl+C to stop.")
                try:
                    agent.start_monitoring_loop()
                except KeyboardInterrupt:
                    agent.stop()
                break
            else:
                try:
                    start_gui(agent)
                    break
                except Exception as e:
                    print(f"[Agent] GUI encountered an issue ({e}). Running in CLI mode...")
                    try:
                        agent.start_monitoring_loop()
                    except KeyboardInterrupt:
                        agent.stop()
                    break

        except (KeyboardInterrupt, SystemExit):
            break
        except Exception as err:
            print(f"\n[Agent Crash Recovery] Unexpected error: {err}")
            print(f"[Agent Crash Recovery] Restarting automatically in {int(restart_delay)} seconds...")
            time.sleep(restart_delay)

    release_single_instance_lock()

if __name__ == "__main__":
    main()
