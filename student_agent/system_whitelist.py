"""
Default OS and System process definitions.
These are critical background system processes that should never be flagged
as unauthorized student activity (e.g. OS shell, hardware drivers, window manager).
"""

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
    """Check if process is an essential operating system background component."""
    if not proc_name:
        return True
    return proc_name.lower().strip() in SYSTEM_PROCESS_WHITELIST
