"""
Smart Lab Workstation Agent - Windows Task Scheduler Autostart Manager

Configures Windows Task Scheduler to automatically launch the Student Agent at user logon:
- Runs silently via pythonw.exe without opening an interactive PowerShell or CMD console window (Requirement 5).
- Automatically triggers at user logon (Requirement 4).
- Restarts automatically if the agent crashes, with a 1-minute interval and up to 999 retries (Requirement 6).
- Uses IgnoreNew multiple-instance policy to prevent duplicate running instances (Requirement 7).
- Unlimited execution time limit (runs continuously as a background service).
- Starts in the agent directory so workstation_config.json is always located accurately.
"""

import os
import sys
import shutil
import getpass
import tempfile
import subprocess
from typing import Tuple, Dict, Any, Optional

TASK_NAME = "SmartLabStudentAgent"

def get_current_user_account() -> str:
    """Returns the current Windows user account in DOMAIN\\Username format."""
    username = os.environ.get("USERNAME") or getpass.getuser()
    user_domain = os.environ.get("USERDOMAIN", "")
    if user_domain:
        return f"{user_domain}\\{username}"
    return username

def find_pythonw_executable() -> str:
    """Finds pythonw.exe or pyw.exe to run without opening a console or PowerShell window."""
    cur_dir = os.path.dirname(sys.executable)
    for name in ["pythonw.exe", "pyw.exe"]:
        cand = os.path.join(cur_dir, name)
        if os.path.exists(cand):
            return cand
    for name in ["pythonw.exe", "pyw.exe"]:
        found = shutil.which(name)
        if found:
            return found
    return sys.executable

def get_agent_script_path() -> str:
    """Returns absolute path to student_standalone_agent.py in the same folder as this script."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    target = os.path.join(base_dir, "student_standalone_agent.py")
    if os.path.exists(target):
        return target
    # Fallback to current working directory
    cand = os.path.abspath("student_standalone_agent.py")
    if os.path.exists(cand):
        return cand
    return target

def generate_task_xml(python_exe: str, script_path: str, work_dir: str, user_account: str = "") -> str:
    """Generates the Windows Task Scheduler XML definition with restart and single-instance policies."""
    user_tag = f"<UserId>{user_account}</UserId>" if user_account else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Smart Lab Student Workstation Agent - Launches automatically at user logon without opening a console window.</Description>
    <URI>\\{TASK_NAME}</URI>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      {user_tag}
      <Enabled>true</Enabled>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      {user_tag}
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{python_exe}</Command>
      <Arguments>"{script_path}"</Arguments>
      <WorkingDirectory>{work_dir}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""

def install_task() -> Tuple[bool, str]:
    """Registers the logon scheduled task in Windows Task Scheduler."""
    python_exe = find_pythonw_executable()
    script_path = get_agent_script_path()
    work_dir = os.path.dirname(script_path)
    user_account = get_current_user_account()

    if not os.path.exists(script_path):
        return False, f"Agent script not found at: {script_path}"

    xml_content = generate_task_xml(python_exe, script_path, work_dir, user_account)
    tmp_xml = os.path.join(tempfile.gettempdir(), f"{TASK_NAME}_def.xml")
    
    try:
        with open(tmp_xml, "w", encoding="utf-16") as f:
            f.write(xml_content)

        cmd = ["schtasks", "/create", "/tn", TASK_NAME, "/xml", tmp_xml, "/f"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            return True, f"Successfully registered '{TASK_NAME}' in Windows Task Scheduler.\nUser: {user_account}\nBinary: {python_exe} (No console/PowerShell window)\nTarget: \"{script_path}\"\nTrigger: User Logon\nAuto-Restart: 1-minute interval on crash (up to 999 retries)"
        else:
            return False, f"Failed to register task (exit code {proc.returncode}):\n{proc.stderr.strip() or proc.stdout.strip()}"
    except Exception as e:
        return False, f"Exception while configuring Task Scheduler: {e}"
    finally:
        if os.path.exists(tmp_xml):
            try:
                os.remove(tmp_xml)
            except Exception:
                pass

def remove_task() -> Tuple[bool, str]:
    """Removes the scheduled task from Windows Task Scheduler."""
    cmd = ["schtasks", "/delete", "/tn", TASK_NAME, "/f"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 0:
        return True, f"Successfully removed task '{TASK_NAME}' from Windows Task Scheduler."
    else:
        return False, f"Could not remove task '{TASK_NAME}': {proc.stderr.strip() or proc.stdout.strip()}"

def get_task_status() -> Tuple[bool, str]:
    """Queries Windows Task Scheduler for the task status."""
    cmd = ["schtasks", "/query", "/tn", TASK_NAME, "/fo", "LIST", "/v"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 0:
        return True, proc.stdout
    else:
        return False, f"Task '{TASK_NAME}' is not installed."

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Configure Windows Task Scheduler for Smart Lab Student Agent")
    parser.add_argument("--install", action="store_true", help="Install / update logon scheduled task")
    parser.add_argument("--remove", action="store_true", help="Remove scheduled task")
    parser.add_argument("--status", action="store_true", help="Check current task status")
    parser.add_argument("--run-now", action="store_true", help="Trigger scheduled task now")
    args = parser.parse_args()

    if args.remove:
        success, msg = remove_task()
        print(f"[{'SUCCESS' if success else 'ERROR'}] {msg}")
        sys.exit(0 if success else 1)

    if args.status:
        installed, details = get_task_status()
        if installed:
            print(f"[INSTALLED] Scheduled Task '{TASK_NAME}' details:\n")
            print(details)
            sys.exit(0)
        else:
            print(f"[NOT INSTALLED] {details}")
            sys.exit(1)

    if args.run_now:
        cmd = ["schtasks", "/run", "/tn", TASK_NAME]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        print(proc.stdout or proc.stderr)
        sys.exit(proc.returncode)

    # Default action or --install
    print("=" * 65)
    print("  SMART LAB AGENT - WINDOWS AUTOSTART CONFIGURATION")
    print("=" * 65)
    success, msg = install_task()
    print(f"\n[{'SUCCESS' if success else 'ERROR'}] {msg}\n")
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    main()
