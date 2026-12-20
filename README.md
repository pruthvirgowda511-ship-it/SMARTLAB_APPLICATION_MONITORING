# Smart Lab Application Monitoring and Control System

A software-based monitoring and supervision system designed to reduce distractions and improve student focus during computer laboratory sessions.

## 🎯 Objectives
1. **Application Usage Monitoring**: Monitor active processes and foreground applications on student workstations during laboratory sessions.
2. **Unauthorized Application Detection**: Instantly detect applications that are not approved by the teacher in the active session whitelist, alert the student, and log the event.
3. **Centralized Teacher Dashboard & Authentication**: Provide instructors with secure personal accounts (email & password login/signup) to manage their own lab sessions, track connected workstations, and communicate directly with students.

---

## 🔐 Teacher Authentication & Multi-Teacher System

Each teacher can create an account, log in securely, and create their own customized laboratory sessions:

- **Sign In (`/login`)**:
  - Secure password hashing (`Werkzeug security / PBKDF2:SHA256`).
  - "Remember Me" session persistence.
  - Quick 1-click **Demo Account auto-fill** button.
  - Password visibility toggle (Show/Hide).
- **Teacher Registration (`/register`)**:
  - Full Name & Academic Title (e.g., *Prof. Rajesh Kumar*).
  - Institutional Email (e.g., *teacher@smartlab.edu*).
  - Department / Faculty designation.
  - Password matching and minimum length validation.
- **Data Isolation & Personalization**:
  - Lab sessions created by each instructor are tied to their `teacher_id`.
  - Instructor's name and department appear in the top-right user profile badge.
  - One-click **Sign Out (`/logout`)** with clean session invalidation.

> [!TIP]
> **Pre-configured Demo Teacher Account**:
> - **Email**: `teacher@smartlab.edu`
> - **Password**: `admin123`
>
> You can also click **"Create Teacher Account"** on the login page to register any number of new instructors.

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    subgraph Teachers["Teachers & Instructors"]
        T1["Teacher A (Email / Password Login)"]
        T2["Teacher B (Email / Password Login)"]
    end

    T1 -->|Creates & Activates Session A| Dashboard["Teacher Web Dashboard (Flask + HTML/CSS/JS)"]
    T2 -->|Creates & Activates Session B| Dashboard
    Dashboard -->|Reads / Writes| SQLite[("SQLite Database (smart_lab.db)")]
    
    subgraph Lab_Workstations["Student Lab Workstations"]
        PC1["Student Agent (PC-01)"]
        PC2["Student Agent (PC-02)"]
        PCn["Student Agent (PC-N)"]
    end
    
    PC1 <-->|Heartbeat & Process Telemetry / REST API| Dashboard
    PC2 <-->|Heartbeat & Process Telemetry / REST API| Dashboard
    PCn <-->|Heartbeat & Process Telemetry / REST API| Dashboard

    PC1 -.->|Unapproved App Detected| Alert1["Local Warning Banner & Sound"]
    PC2 -.->|Unapproved App Detected| Alert2["Local Warning Banner & Sound"]
```

---

## 🛠️ Technology Stack
- **Backend**: Python 3, Flask, SQLite3, Werkzeug Security (Password Hashing)
- **Frontend**: HTML5, CSS3 (Modern Responsive Slate Theme), JavaScript (Vanilla ES6, Live Polling, Modals)
- **Student Agent**: Python, `psutil` (Cross-platform process enumeration), Windows API ctypes (Foreground window capture), Tkinter (Optional workstation notification UI)
- **Simulator**: Multi-threaded laboratory simulation module for testing without requiring 10 physical machines.

---

## 📂 Project Structure

```
smart-lab-monitor/
├── server/
│   ├── app.py                 # Flask server, Auth routes (@login_required) & APIs
│   ├── database.py            # SQLite schema, teachers table, queries, & helpers
│   ├── templates/
│   │   ├── base.html          # Base layout, navbar with user profile & logout
│   │   ├── login.html         # Teacher login page with demo 1-click fill
│   │   ├── register.html      # Teacher signup page with client-side validation
│   │   ├── dashboard.html     # Real-time workstation grid, violation feed, metrics
│   │   ├── sessions.html      # Personal lab session manager & presets
│   │   └── violations.html    # Full audit log with search and CSV export
│   └── static/
│       ├── css/style.css      # Custom styling, dark slate UI, auth cards, badges
│       └── js/dashboard.js    # Live polling, process inspector, warning dialog
├── student_agent/
│   ├── agent.py               # Lightweight background scanner & Tkinter UI
│   └── system_whitelist.py    # OS-level background service whitelist
├── demo_simulator.py          # Classroom simulator (simulates 8 lab stations)
├── run_server.py              # Launch script for Teacher Dashboard
├── run_agent.py               # Launch script for Student Agent
├── requirements.txt           # Python dependencies
└── README.md                  # Documentation
```

---

## 🚀 Quick Start Guide

### 1. Install Dependencies
Open PowerShell or your command prompt in the project root:
```bash
py -m pip install -r requirements.txt
```

### 2. Launch the Teacher Server
```bash
py run_server.py
```
- Open your browser at: **`http://localhost:5000`**
- You will be greeted with the **Teacher Sign In** page.
- Log in using either:
  - **Quick Demo Account**: Click the demo box (or enter `teacher@smartlab.edu` / `admin123`)
  - **New Account**: Click **"Create Teacher Account"** and register with your email and password.

### 3. Create Your Lab Session
- Once logged in, visit **"My Lab Sessions"** in the top navigation bar.
- Choose a whitelist preset (e.g., Python, Web Dev, C/C++, Java, Database, or Exam Mode) or type custom executable names.
- Click **"Save & Launch Session Now"**.

### 4. Connect Student Computers
On student lab computers:
```bash
# Graphical status window:
py run_agent.py --server http://<TEACHER_IP>:5000 --name "Student Name" --roll "CS2026-001"

# Or silent background mode:
py run_agent.py --server http://<TEACHER_IP>:5000 --name "Student Name" --roll "CS2026-001" --headless
```

### 5. Multi-Student Lab Simulator (Recommended for Demonstration)
To demonstrate the full dashboard with 8 simulated student computers running simultaneously:
```bash
py demo_simulator.py
```
The dashboard will immediately display active student PCs, status changes, and real-time violation logs when students launch unapproved applications (e.g. Discord, Steam, Spotify).

---

## 🌐 Publishing the Teacher Dashboard Online

You can publish the Teacher Dashboard so that students, teachers, or evaluators can access it from anywhere:

### Method 1: Instant 1-Click Public URL (Cloudflare Tunnel - Free, No Account Needed)
Double-click **`publish_dashboard.bat`** or run:
```bash
py publish.py
```
This automatically starts the server and outputs a secure public HTTPS link:
```
  [SUCCESS] TEACHER DASHBOARD IS NOW PUBLISHED AND LIVE ONLINE!
  Public HTTPS URL:    https://xxxx-xxxx-xxxx.trycloudflare.com
  Local Network (LAN): http://10.193.5.54:5000
```
Anyone with that HTTPS URL can open the dashboard from any network, mobile phone, or laptop.

### Method 2: Permanent Cloud Deployment (Render / Railway / PythonAnywhere)
The repository includes **`Procfile`**, **`wsgi.py`**, and **`requirements.txt`**:
1. Push this repository to GitHub.
2. In [Render.com](https://render.com) or [Railway.app](https://railway.app), create a new **Web Service**.
3. Set the build command to `pip install -r requirements.txt` and start command to `gunicorn wsgi:app`.
4. Your dashboard will be live 24/7 on a permanent `.onrender.com` or custom domain.
