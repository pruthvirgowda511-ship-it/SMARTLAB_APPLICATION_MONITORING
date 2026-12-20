"""
Runner script for the Smart Lab Teacher Dashboard Server.
"""

import argparse
import sys
import os

# Add project root to sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from server.app import app

def main():
    parser = argparse.ArgumentParser(description="Smart Lab Application Monitoring Teacher Server")
    parser.add_argument("--host", default="0.0.0.0", help="Host interface to bind (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5000, help="Port to run server on (default: 5000)")
    parser.add_argument("--debug", action="store_true", help="Run Flask in debug mode")

    args = parser.parse_args()

    print("=" * 65)
    print("  SMART LAB APPLICATION MONITORING & CONTROL SYSTEM")
    print("  Teacher Management Console")
    print("=" * 65)
    print(f" -> Local Dashboard URL:   http://localhost:{args.port}")
    print(f" -> Network Lab Bind:      http://{args.host}:{args.port}")
    print("=" * 65)
    print("Press Ctrl+C to terminate the server.\n")

    app.run(host=args.host, port=args.port, debug=args.debug)

if __name__ == "__main__":
    main()
