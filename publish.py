"""
Publish Smart Lab Teacher Dashboard with a public HTTPS URL via Cloudflare Tunnel.
"""

import subprocess
import re
import sys
import os
import time
import urllib.request
import webbrowser

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLOUDFLARED = os.path.join(BASE_DIR, "cloudflared.exe")

def is_server_running(port=5000):
    try:
        urllib.request.urlopen(f"http://localhost:{port}/", timeout=2)
        return True
    except Exception:
        return False

def main():
    print("=" * 65, flush=True)
    print("      SMART LAB TEACHER DASHBOARD - PUBLIC PUBLISHER", flush=True)
    print("=" * 65, flush=True)

    if not os.path.exists(CLOUDFLARED):
        print(f"[ERROR] cloudflared.exe not found at {CLOUDFLARED}", flush=True)
        sys.exit(1)

    server_process = None
    if not is_server_running(5000):
        print("[*] Starting local Teacher Dashboard server on port 5000...", flush=True)
        server_process = subprocess.Popen(
            [sys.executable, "run_server.py"],
            cwd=BASE_DIR,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        time.sleep(2)
    else:
        print("[+] Teacher Dashboard is already running locally on port 5000.", flush=True)

    print("[*] Generating secure public HTTPS tunnel via Cloudflare...", flush=True)
    tunnel_cmd = [CLOUDFLARED, "tunnel", "--url", "http://localhost:5000"]
    tunnel_process = subprocess.Popen(
        tunnel_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        universal_newlines=True
    )

    public_url = None
    url_pattern = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

    # Cloudflare prints the tunnel URL to stderr
    start_time = time.time()
    while time.time() - start_time < 30:
        line = tunnel_process.stderr.readline()
        if not line:
            if tunnel_process.poll() is not None:
                break
            time.sleep(0.1)
            continue

        match = url_pattern.search(line)
        if match:
            public_url = match.group(0)
            break

    if public_url:
        print("\n" + "=" * 65, flush=True)
        print("  [SUCCESS] TEACHER DASHBOARD IS NOW PUBLISHED AND LIVE ONLINE!", flush=True)
        print("=" * 65, flush=True)
        print(f"  Public HTTPS URL:    {public_url}", flush=True)
        print(f"  Local Machine URL:   http://localhost:5000", flush=True)
        print(f"  Local Network (LAN): http://10.193.5.54:5000", flush=True)
        print("=" * 65, flush=True)
        print("  * Anyone can access the dashboard from anywhere using the Public URL.", flush=True)
        print("  * Student agents can also connect directly to this public URL.", flush=True)
        print("  * Keep this window open. Press Ctrl+C to stop publishing.\n", flush=True)

        try:
            webbrowser.open(public_url)
        except Exception:
            pass

        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nShutting down public tunnel...")
    else:
        print("[ERROR] Could not extract public URL from Cloudflare tunnel.")

    if tunnel_process:
        try:
            tunnel_process.terminate()
        except Exception:
            pass

    if server_process:
        try:
            server_process.terminate()
        except Exception:
            pass

if __name__ == "__main__":
    main()
