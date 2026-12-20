"""
Runner script for the Smart Lab Student Agent.
"""

import argparse
import sys
import os

# Add project root to sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from student_agent.agent import StudentAgent, start_gui_agent

def main():
    parser = argparse.ArgumentParser(description="Smart Lab Monitoring Student Agent")
    parser.add_argument("--server", default="http://localhost:5000", help="Teacher server URL (default: http://localhost:5000)")
    parser.add_argument("--name", default="Student Client", help="Student's full name")
    parser.add_argument("--roll", default="ROLL-101", help="Student Roll or USN / ID")
    parser.add_argument("--headless", action="store_true", help="Run without graphical Tkinter window (background daemon mode)")

    args = parser.parse_args()

    print("=" * 65)
    print("  SMART LAB STUDENT AGENT")
    print("=" * 65)
    print(f" -> Connecting to Server: {args.server}")
    print(f" -> Student Name:         {args.name}")
    print(f" -> Roll Number:          {args.roll}")
    print(f" -> GUI Mode:             {'Disabled (Headless)' if args.headless else 'Enabled'}")
    print("=" * 65)

    if args.headless:
        agent = StudentAgent(server_url=args.server, student_name=args.name, roll_number=args.roll)
        print("[Agent] Starting background monitoring loop. Press Ctrl+C to exit.\n")
        try:
            agent.start_monitoring_loop()
        except KeyboardInterrupt:
            agent.stop()
            print("\n[Agent] Stopped by user.")
    else:
        try:
            start_gui_agent(server_url=args.server, student_name=args.name, roll_number=args.roll)
        except Exception as e:
            print(f"[Agent] GUI could not be initialized ({e}). Falling back to CLI mode...")
            agent = StudentAgent(server_url=args.server, student_name=args.name, roll_number=args.roll)
            try:
                agent.start_monitoring_loop()
            except KeyboardInterrupt:
                agent.stop()

if __name__ == "__main__":
    main()
