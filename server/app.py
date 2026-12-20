import os
import io
import re
import csv
import json
import secrets
from typing import Optional, Dict, Any, Tuple, List
from functools import wraps
from datetime import datetime
from flask import Flask, render_template, request, jsonify, redirect, url_for, Response, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

from server.mailer import send_otp_email, load_environment_file
from server.database import (
    init_db, get_db_connection, get_active_session, get_all_sessions, create_session,
    set_active_session, end_session, register_or_update_student,
    get_all_students, get_student_by_id, record_violation, get_violations,
    get_student_violation_counts, get_violation_statistics,
    queue_message, pop_messages_for_student,
    create_teacher, get_teacher_by_email, get_teacher_by_id,
    delete_student, clear_all_students, clear_all_violations,
    update_teacher_password, store_otp, check_and_consume_otp,
    check_resend_cooldown, invalidate_pending_otps,
    get_session_by_id, add_app_to_session, remove_app_from_session,
    get_session_app_audits, get_registered_workstations,
    assign_student_to_session, unassign_student_from_session,
    assign_all_online_students_to_session
)

load_environment_file()

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY", "smart-lab-teacher-auth-secret-key-2026")

# Ensure DB is created on startup
with app.app_context():
    init_db()

# -------------------------------------------------------------
# AUTHENTICATION HELPERS & CONTEXT INJECTION
# -------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "teacher_id" not in session:
            flash("Please sign in with your teacher credentials to access this page.", "warning")
            return redirect(url_for("login_route", next=request.path))
        return f(*args, **kwargs)
    return decorated_function

@app.context_processor
def inject_user():
    """Provides current_user details to all Jinja2 templates."""
    if "teacher_id" in session:
        return {
            "current_user": {
                "id": session.get("teacher_id"),
                "name": session.get("teacher_name"),
                "email": session.get("teacher_email"),
                "department": session.get("teacher_dept")
            }
        }
    return {"current_user": None}

# -------------------------------------------------------------
# AUTHENTICATION ROUTES (LOGIN, REGISTER, LOGOUT, OTP & RESET)
# -------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login_route():
    if "teacher_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        next_page = request.form.get("next") or request.args.get("next")

        if not email or not password:
            flash("Please provide both email and password.", "danger")
            return render_template("login.html", email=email)

        teacher = get_teacher_by_email(email)
        if not teacher or not check_password_hash(teacher["password_hash"], password):
            flash("Invalid email address or password. Please verify your credentials.", "danger")
            return render_template("login.html", email=email)

        # Authentication successful: establish session
        session["teacher_id"] = teacher["id"]
        session["teacher_name"] = teacher["name"]
        session["teacher_email"] = teacher["email"]
        session["teacher_dept"] = teacher.get("department", "")
        
        flash(f"Welcome back, {teacher['name']}! Laboratory control session started.", "success")
        if next_page and next_page.startswith("/"):
            return redirect(next_page)
        return redirect(url_for("dashboard"))

    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register_route():
    if "teacher_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        department = request.form.get("department", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or not email or not password:
            flash("Please fill in all mandatory fields.", "danger")
            return render_template("register.html", name=name, email=email, department=department)

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return render_template("register.html", name=name, email=email, department=department)

        if password != confirm_password:
            flash("Passwords do not match. Please re-enter.", "danger")
            return render_template("register.html", name=name, email=email, department=department)

        # Check if email is already registered
        existing = get_teacher_by_email(email)
        if existing:
            flash("An account with this institutional email already exists. Please log in or reset your password.", "warning")
            return redirect(url_for("login_route"))

        # Check resend cooldown
        can_resend, remaining = check_resend_cooldown(email, "registration")
        if not can_resend:
            flash(f"A verification code was recently generated. Please wait {remaining} seconds before requesting a new code.", "warning")
            return redirect(url_for("verify_otp_route", email=email, purpose="registration"))

        # Generate cryptographically secure 6-digit OTP
        otp_code = f"{secrets.randbelow(900000) + 100000}"
        pwd_hash = generate_password_hash(password)

        payload = {
            "name": name,
            "email": email,
            "department": department,
            "password_hash": pwd_hash
        }

        # Store OTP securely as a hash with 5-minute expiry & 60s cooldown
        store_otp(email=email, otp_code=otp_code, purpose="registration", payload=payload, expiry_minutes=5, cooldown_seconds=60)

        # Send OTP via Gmail SMTP
        sent, err_msg = send_otp_email(to_email=email, otp_code=otp_code, purpose="registration")
        if not sent:
            flash(f"Notice: {err_msg}", "warning")
        else:
            flash(f"A 6-digit verification code has been dispatched to {email}. Please enter it below to complete registration.", "info")

        session["pending_otp_email"] = email
        session["pending_otp_purpose"] = "registration"
        return redirect(url_for("verify_otp_route", email=email, purpose="registration"))

    return render_template("register.html")

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password_route():
    if "teacher_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not email:
            flash("Please enter your registered institutional email address.", "danger")
            return render_template("forgot_password.html")

        # Security requirement: Prevent account enumeration (do not reveal if email exists)
        teacher = get_teacher_by_email(email)
        if teacher:
            can_resend, remaining = check_resend_cooldown(email, "password_reset")
            if can_resend:
                otp_code = f"{secrets.randbelow(900000) + 100000}"
                store_otp(email=email, otp_code=otp_code, purpose="password_reset", expiry_minutes=5, cooldown_seconds=60)
                sent, err_msg = send_otp_email(to_email=email, otp_code=otp_code, purpose="password_reset")
                if not sent:
                    flash(f"Notice: {err_msg}", "warning")
            else:
                flash(f"A verification code was recently generated. Please wait {remaining} seconds before requesting a new code.", "warning")

        flash("If an account associated with that email exists, a 6-digit verification code has been sent. Please check your inbox and spam folder.", "info")
        session["pending_otp_email"] = email
        session["pending_otp_purpose"] = "password_reset"
        return redirect(url_for("verify_otp_route", email=email, purpose="password_reset"))

    return render_template("forgot_password.html")

@app.route("/verify-otp", methods=["GET", "POST"])
def verify_otp_route():
    email = (request.form.get("email") or request.args.get("email") or session.get("pending_otp_email") or "").strip().lower()
    purpose = (request.form.get("purpose") or request.args.get("purpose") or session.get("pending_otp_purpose") or "password_reset").strip()

    if not email:
        flash("No pending verification request found. Please initiate sign in or reset again.", "warning")
        return redirect(url_for("login_route"))

    can_resend, cooldown_remaining = check_resend_cooldown(email, purpose)

    if request.method == "POST":
        otp = request.form.get("otp", "").strip()
        if not otp or len(otp) != 6 or not otp.isdigit():
            flash("Please enter a valid 6-digit verification code.", "danger")
            return render_template("verify_otp.html", email=email, purpose=purpose, cooldown_remaining=cooldown_remaining)

        success, msg, payload = check_and_consume_otp(email=email, otp_code=otp, purpose=purpose)
        if not success:
            flash(msg, "danger")
            can_resend, cooldown_remaining = check_resend_cooldown(email, purpose)
            return render_template("verify_otp.html", email=email, purpose=purpose, cooldown_remaining=cooldown_remaining)

        # Verification successful: handle by purpose
        if purpose == "registration":
            if not payload:
                flash("Registration data was lost or expired. Please register again.", "danger")
                return redirect(url_for("register_route"))

            name = payload.get("name", "Instructor")
            dept = payload.get("department", "")
            pwd_hash = payload.get("password_hash")

            existing = get_teacher_by_email(email)
            if not existing:
                teacher_id = create_teacher(name=name, email=email, password_hash=pwd_hash, department=dept)
            else:
                teacher_id = existing["id"]

            session["teacher_id"] = teacher_id
            session["teacher_name"] = name
            session["teacher_email"] = email
            session["teacher_dept"] = dept
            session.pop("pending_otp_email", None)
            session.pop("pending_otp_purpose", None)

            flash(f"Account successfully verified and created! Welcome, {name}.", "success")
            return redirect(url_for("dashboard"))

        elif purpose == "password_reset":
            # Grant authorization to reset password via session token
            session["reset_verified_email"] = email
            session["reset_token"] = secrets.token_urlsafe(32)
            session.pop("pending_otp_email", None)
            session.pop("pending_otp_purpose", None)

            flash("Verification code confirmed. You can now set your new password.", "success")
            return redirect(url_for("reset_password_route"))

    return render_template("verify_otp.html", email=email, purpose=purpose, cooldown_remaining=cooldown_remaining)

@app.route("/resend-otp", methods=["POST"])
def resend_otp_route():
    email = (request.form.get("email") or session.get("pending_otp_email") or "").strip().lower()
    purpose = (request.form.get("purpose") or session.get("pending_otp_purpose") or "password_reset").strip()

    if not email:
        flash("Unable to resend: missing email parameter.", "danger")
        return redirect(url_for("login_route"))

    can_resend, remaining = check_resend_cooldown(email, purpose)
    if not can_resend:
        flash(f"Please wait {remaining} seconds before requesting a new verification code.", "warning")
        return redirect(url_for("verify_otp_route", email=email, purpose=purpose))

    otp_code = f"{secrets.randbelow(900000) + 100000}"

    if purpose == "password_reset":
        teacher = get_teacher_by_email(email)
        if teacher:
            store_otp(email=email, otp_code=otp_code, purpose="password_reset", expiry_minutes=5, cooldown_seconds=60)
            sent, err_msg = send_otp_email(to_email=email, otp_code=otp_code, purpose="password_reset")
            if not sent:
                flash(f"Notice: {err_msg}", "warning")
            else:
                flash("A new 6-digit verification code has been dispatched to your email.", "info")
        else:
            flash("If an account associated with that email exists, a new verification code has been dispatched.", "info")

    elif purpose == "registration":
        store_otp(email=email, otp_code=otp_code, purpose="registration", expiry_minutes=5, cooldown_seconds=60)
        sent, err_msg = send_otp_email(to_email=email, otp_code=otp_code, purpose="registration")
        if not sent:
            flash(f"Notice: {err_msg}", "warning")
        else:
            flash("A new 6-digit verification code has been dispatched to your email.", "info")

    return redirect(url_for("verify_otp_route", email=email, purpose=purpose))

@app.route("/reset-password", methods=["GET", "POST"])
def reset_password_route():
    if "reset_verified_email" not in session or "reset_token" not in session:
        flash("Password reset authorization has expired or is invalid. Please request a new verification code.", "warning")
        return redirect(url_for("forgot_password_route"))

    email = session["reset_verified_email"]

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return render_template("reset_password.html", email=email)

        if password != confirm_password:
            flash("Passwords do not match. Please re-enter.", "danger")
            return render_template("reset_password.html", email=email)

        new_pwd_hash = generate_password_hash(password)
        update_teacher_password(email, new_pwd_hash)
        invalidate_pending_otps(email, "password_reset")

        session.pop("reset_verified_email", None)
        session.pop("reset_token", None)

        flash("Your password has been successfully reset! You can now sign in.", "success")
        return redirect(url_for("reset_password_success_route"))

    return render_template("reset_password.html", email=email)

@app.route("/reset-password-success")
def reset_password_success_route():
    return render_template("reset_success.html")

@app.route("/logout")
def logout_route():
    session.clear()
    flash("You have successfully signed out of the laboratory console.", "info")
    return redirect(url_for("login_route"))

# -------------------------------------------------------------
# WEB PAGES (TEACHER DASHBOARD) - PROTECTED BY LOGIN
# -------------------------------------------------------------

@app.route("/")
@login_required
def dashboard():
    teacher_id = session.get("teacher_id")
    # Only load the active session belonging to the currently logged-in teacher
    active_session = get_active_session(teacher_id=teacher_id)
    
    # Requirement 1 & 3: Display registered PCs even when no lab session is active; maintain strict teacher session isolation
    if active_session:
        active_sess_id = active_session["id"]
        students = get_registered_workstations(teacher_id=teacher_id, session_id=active_sess_id, timeout_seconds=15)
        counts = get_student_violation_counts(session_id=active_sess_id)
        recent_violations = get_violations(session_id=active_sess_id, limit=10)
        stats = get_violation_statistics(session_id=active_sess_id)
    else:
        active_sess_id = None
        students = get_registered_workstations(teacher_id=teacher_id, timeout_seconds=15)
        counts = {}
        recent_violations = []
        stats = {"total_violations": 0, "top_apps": []}
    
    online_count = sum(1 for s in students if s.get("is_online"))
    violating_count = sum(1 for s in students if s.get("is_online") and (s.get("display_status") == "Violating" or counts.get(s["student_id"], 0) > 0))

    for s in students:
        s["violation_count"] = counts.get(s["student_id"], 0)

    return render_template(
        "dashboard.html",
        active_session=active_session,
        students=students,
        online_count=online_count,
        violating_count=violating_count,
        total_students=len(students),
        recent_violations=recent_violations,
        stats=stats
    )

@app.route("/sessions", methods=["GET", "POST"])
@login_required
def sessions_view():
    teacher_id = session.get("teacher_id")
    teacher_name = session.get("teacher_name", "Instructor")

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        course_code = request.form.get("course_code", "").strip()
        room = request.form.get("room", "").strip()
        custom_teacher_name = request.form.get("teacher_name", "").strip() or teacher_name
        allowed_apps_raw = request.form.get("allowed_apps", "")
        auto_kill = "auto_kill" in request.form
        assign_online = request.form.get("assign_online_pcs") == "1"
        
        apps_list = [app_item.strip().lower() for app_item in allowed_apps_raw.replace("\r", "").split("\n") if app_item.strip()]
        
        if name:
            new_sess_id = create_session(
                teacher_id=teacher_id,
                name=name,
                course_code=course_code,
                room=room,
                teacher_name=custom_teacher_name,
                allowed_apps=apps_list,
                auto_kill=auto_kill,
                set_active=True
            )
            if assign_online and new_sess_id:
                assign_all_online_students_to_session(session_id=new_sess_id, teacher_id=teacher_id)
            flash(f"Lab session '{name}' created and activated successfully!", "success")
        return redirect(url_for("dashboard"))

    # Show sessions created by this teacher
    sessions = get_all_sessions(teacher_id=teacher_id)
    active_session = get_active_session(teacher_id=teacher_id)
    return render_template("sessions.html", sessions=sessions, active_session=active_session)

@app.route("/sessions/<int:session_id>/activate", methods=["POST"])
@login_required
def activate_session_route(session_id):
    teacher_id = session.get("teacher_id")
    set_active_session(session_id, teacher_id=teacher_id)
    flash("Session activated for connected student computers.", "success")
    return redirect(url_for("dashboard"))

@app.route("/sessions/<int:session_id>/end", methods=["POST"])
@login_required
def end_session_route(session_id):
    end_session(session_id)
    flash("Lab session has been concluded.", "info")
    return redirect(url_for("sessions_view"))

@app.route("/sessions/<int:session_id>/apps/add", methods=["POST"])
@login_required
def add_session_app_route(session_id):
    """
    Teacher route to dynamically add permitted applications to an active/existing session.
    Enforces teacher session ownership and logs an audit record.
    Supports both JSON API requests (for real-time dashboard UI) and standard form POSTs.
    """
    teacher_id = session.get("teacher_id")
    data = request.get_json(silent=True) or request.form.to_dict() or {}
    
    app_name = data.get("app_name", "").strip()
    executable_name = data.get("executable_name", "").strip()
    description = data.get("description", "").strip()

    success, msg, allowed_apps = add_app_to_session(
        session_id=session_id,
        teacher_id=teacher_id,
        app_name=app_name,
        executable_name=executable_name,
        description=description
    )

    is_ajax = request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if is_ajax:
        status_code = 200 if success else (403 if "Unauthorized" in msg else 400)
        return jsonify({
            "success": success,
            "message": msg,
            "allowed_apps": allowed_apps
        }), status_code

    flash(msg, "success" if success else "danger")
    return redirect(url_for("dashboard"))

@app.route("/sessions/<int:session_id>/apps/remove", methods=["POST"])
@login_required
def remove_session_app_route(session_id):
    """
    Teacher route to remove an application from the session whitelist.
    Enforces teacher session ownership and logs an audit record.
    Supports both JSON API requests and standard form POSTs.
    """
    teacher_id = session.get("teacher_id")
    data = request.get_json(silent=True) or request.form.to_dict() or {}
    executable_name = data.get("executable_name", "").strip()

    success, msg, allowed_apps = remove_app_from_session(
        session_id=session_id,
        teacher_id=teacher_id,
        executable_name=executable_name
    )

    is_ajax = request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if is_ajax:
        status_code = 200 if success else (403 if "Unauthorized" in msg else 400)
        return jsonify({
            "success": success,
            "message": msg,
            "allowed_apps": allowed_apps
        }), status_code

    flash(msg, "success" if success else "danger")
    return redirect(url_for("dashboard"))

@app.route("/violations")
@login_required
def violations_view():
    teacher_id = session.get("teacher_id")
    active_session = get_active_session(teacher_id=teacher_id)
    
    # Requirement 3 & 6: Display only violations belonging to this teacher's sessions
    req_session_id = request.args.get("session_id", type=int)
    if req_session_id:
        sess_rec = get_session_by_id(req_session_id)
        if sess_rec and sess_rec.get("teacher_id") == teacher_id:
            violations = get_violations(session_id=req_session_id, limit=250)
        else:
            flash("Unauthorized: You cannot view violations for sessions you do not supervise.", "danger")
            violations = []
    elif active_session:
        violations = get_violations(session_id=active_session["id"], limit=250)
    else:
        violations = get_violations(teacher_id=teacher_id, limit=250)

    return render_template("violations.html", violations=violations, active_session=active_session)

@app.route("/violations/export")
@login_required
def export_violations_csv():
    teacher_id = session.get("teacher_id")
    active_session = get_active_session(teacher_id=teacher_id)
    req_session_id = request.args.get("session_id", type=int)

    if req_session_id:
        sess_rec = get_session_by_id(req_session_id)
        if sess_rec and sess_rec.get("teacher_id") == teacher_id:
            violations = get_violations(session_id=req_session_id, limit=1000)
        else:
            violations = []
    elif active_session:
        violations = get_violations(session_id=active_session["id"], limit=1000)
    else:
        violations = get_violations(teacher_id=teacher_id, limit=1000)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Timestamp", "Student ID", "Student Name", "Roll Number", "Hostname", "Session Name", "Unauthorized App", "Window Title", "Process PID", "Action Taken", "Status"])
    
    for v in violations:
        writer.writerow([
            v.get("id"),
            v.get("timestamp"),
            v.get("student_id"),
            v.get("student_name", ""),
            v.get("roll_number", ""),
            v.get("hostname", ""),
            v.get("session_name", ""),
            v.get("app_name"),
            v.get("window_title", ""),
            v.get("process_pid", ""),
            v.get("action_taken", ""),
            v.get("status", "")
        ])

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename=smart_lab_violations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"}
    )

@app.route("/students/clear", methods=["POST"])
@login_required
def clear_students_route():
    teacher_id = session.get("teacher_id")
    active_session = get_active_session(teacher_id=teacher_id)
    if active_session:
        clear_all_students(session_id=active_session["id"])
        flash("Student computer records for active session have been reset.", "info")
    else:
        flash("No active session to clear students from.", "warning")
    return redirect(url_for("dashboard"))

@app.route("/students/<path:student_id>/delete", methods=["POST"])
@login_required
def delete_student_route(student_id):
    teacher_id = session.get("teacher_id")
    active_session = get_active_session(teacher_id=teacher_id)
    session_id = active_session["id"] if active_session else None
    delete_student(student_id, session_id=session_id)
    flash("Workstation entry removed from lab records.", "info")
    return redirect(url_for("dashboard"))

@app.route("/violations/clear", methods=["POST"])
@login_required
def clear_violations_route():
    teacher_id = session.get("teacher_id")
    active_session = get_active_session(teacher_id=teacher_id)
    if active_session:
        clear_all_violations(session_id=active_session["id"])
        flash("Violation logs for active session cleared.", "info")
    else:
        flash("No active session to clear violations from.", "warning")
    return redirect(url_for("violations_view"))

# ----------------- REST APIS FOR DASHBOARD REAL-TIME REFRESH & TEACHER ACTIONS -----------------

@app.route("/api/dashboard/stats", methods=["GET"])
@login_required
def api_dashboard_stats():
    """Live stats endpoint polled by the web UI for smooth real-time dashboard updates."""
    teacher_id = session.get("teacher_id")
    active_session = get_active_session(teacher_id=teacher_id)
    
    if active_session:
        active_sess_id = active_session["id"]
        students = get_registered_workstations(teacher_id=teacher_id, session_id=active_sess_id, timeout_seconds=15)
        counts = get_student_violation_counts(session_id=active_sess_id)
        recent_violations = get_violations(session_id=active_sess_id, limit=10)
        stats = get_violation_statistics(session_id=active_sess_id)
    else:
        active_sess_id = None
        students = get_registered_workstations(teacher_id=teacher_id, timeout_seconds=15)
        counts = {}
        recent_violations = []
        stats = {"total_violations": 0, "top_apps": []}
    
    online_count = sum(1 for s in students if s.get("is_online"))
    violating_count = sum(1 for s in students if s.get("is_online") and (s.get("display_status") == "Violating" or counts.get(s["student_id"], 0) > 0))

    for s in students:
        s["violation_count"] = counts.get(s["student_id"], 0)

    return jsonify({
        "success": True,
        "active_session": active_session,
        "online_count": online_count,
        "violating_count": violating_count,
        "total_students": len(students),
        "students": students,
        "workstations": students,
        "recent_violations": recent_violations,
        "stats": stats
    })

@app.route("/sessions/<int:session_id>/assign_pc", methods=["POST"])
@login_required
def assign_pc_route(session_id: int):
    teacher_id = session.get("teacher_id")
    data = request.get_json() or {}
    student_id = data.get("student_id")
    if not student_id:
        return jsonify({"success": False, "error": "student_id is required"}), 400
    
    success, msg = assign_student_to_session(session_id=session_id, student_id=student_id, teacher_id=teacher_id)
    if success:
        return jsonify({"success": True, "message": msg})
    return jsonify({"success": False, "error": msg}), 400

@app.route("/sessions/<int:session_id>/unassign_pc", methods=["POST"])
@login_required
def unassign_pc_route(session_id: int):
    teacher_id = session.get("teacher_id")
    data = request.get_json() or {}
    student_id = data.get("student_id")
    if not student_id:
        return jsonify({"success": False, "error": "student_id is required"}), 400
    
    success, msg = unassign_student_from_session(session_id=session_id, student_id=student_id, teacher_id=teacher_id)
    if success:
        return jsonify({"success": True, "message": msg})
    return jsonify({"success": False, "error": msg}), 400

@app.route("/sessions/<int:session_id>/assign_all_online", methods=["POST"])
@login_required
def assign_all_online_route(session_id: int):
    teacher_id = session.get("teacher_id")
    success, msg, count = assign_all_online_students_to_session(session_id=session_id, teacher_id=teacher_id)
    if success:
        return jsonify({"success": True, "message": msg, "count": count})
    return jsonify({"success": False, "error": msg}), 400

@app.route("/api/teacher/send-message", methods=["POST"])
@login_required
def api_teacher_send_message():
    data = request.get_json() or {}
    student_id = data.get("student_id")
    message = data.get("message", "").strip()
    command = data.get("command", "ALERT")
    payload = data.get("payload", "")

    if not message:
        return jsonify({"success": False, "error": "Message cannot be empty"}), 400

    teacher_id = session.get("teacher_id")
    active_session = get_active_session(teacher_id=teacher_id)
    session_id = active_session["id"] if active_session else None

    queue_message(student_id=student_id, session_id=session_id, message=message, command=command, payload=payload)
    return jsonify({"success": True, "message": "Notice sent to student agent"})

# ----------------- REST APIS FOR STUDENT AGENT (NO SESSION COOKIE REQUIRED) -----------------

def log_agent_diagnostic(endpoint_name: str, student_id: str, received_session_id: Any, assigned_session: Optional[Dict[str, Any]], standby_reason: str):
    """Outputs structured diagnostic telemetry required for monitoring student agent attachment."""
    active_sess_id = assigned_session["id"] if assigned_session else None
    owner_teacher_id = assigned_session.get("teacher_id") if assigned_session else None
    reg_result = f"Attached to Session #{active_sess_id} ('{assigned_session.get('name')}')" if assigned_session else "Standby Mode"
    reason_str = "N/A (Active)" if assigned_session else standby_reason
    
    print(
        f"[DIAGNOSTIC] [{endpoint_name}] "
        f"Device: '{student_id}' | "
        f"Received Session ID: {received_session_id} | "
        f"Active Session ID: {active_sess_id} | "
        f"Owner Teacher ID: {owner_teacher_id} | "
        f"Result: {reg_result} | "
        f"Standby Reason: {reason_str}",
        flush=True
    )

def resolve_student_session(student_id: str, req_session_id: Optional[int], req_course: str, req_teacher_id: Optional[int], req_room: str = "", is_registration: bool = False) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    Determines the correct active session for a student workstation.
    Enforces strict teacher and session isolation:
    - Never assigns students to arbitrary teachers when multiple sessions are active.
    - Preserves ongoing sessions and transitions to Part 2 when the same teacher starts a new session.
    - When no session is active or student's session ended without a new session, enters Standby.
    - Allows waiting workstations to join a newly started subsequent session in the lab.
    """
    # 1. Explicit course filter
    if req_course:
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT * FROM sessions WHERE is_active = 1 AND LOWER(course_code) = LOWER(?) ORDER BY id DESC LIMIT 1", (req_course.strip(),))
        row = c.fetchone()
        conn.close()
        if row:
            assigned = dict(row)
            assigned["allowed_apps_list"] = json.loads(assigned["allowed_apps"]) if assigned["allowed_apps"] else []
            return assigned, ""
        return None, f"No active session found for course code '{req_course}'"

    # 2. Explicit teacher filter
    if req_teacher_id:
        assigned = get_active_session(teacher_id=req_teacher_id)
        if assigned:
            return assigned, ""
        return None, f"Teacher #{req_teacher_id} has no active lab session"

    # 3. Explicit session_id passed
    if req_session_id:
        sess = get_session_by_id(req_session_id)
        if sess and sess.get("is_active"):
            return sess, ""
        elif sess and sess.get("teacher_id"):
            # Check if the SAME teacher started a new active session
            t_sess = get_active_session(teacher_id=sess["teacher_id"])
            if t_sess:
                return t_sess, ""
            return None, f"Session #{req_session_id} has ended and teacher #{sess.get('teacher_id')} has no active session"
        else:
            return None, f"Session #{req_session_id} is inactive or invalid"

    # 4. Auto-discovery (no explicit session, course, or teacher requested)
    student_rec = get_student_by_id(student_id)
    prev_sess = None
    if student_rec and student_rec.get("session_id"):
        prev_sess = get_session_by_id(student_rec["session_id"])
        if prev_sess and prev_sess.get("is_active"):
            # Student is already in an ongoing active session
            return prev_sess, ""
        elif prev_sess and prev_sess.get("teacher_id"):
            # Teacher started a new session for the class
            t_sess = get_active_session(teacher_id=prev_sess["teacher_id"])
            if t_sess:
                return t_sess, ""

    # At this point, student has no ongoing session or their prior session has ended.
    # Check if there is an unambiguous active session globally (exactly ONE session active).
    candidate = get_active_session()
    if not candidate:
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT COUNT(DISTINCT teacher_id) FROM sessions WHERE is_active = 1")
        teacher_count = c.fetchone()[0]
        conn.close()
        if teacher_count > 1:
            return None, "Multiple teachers are running active sessions concurrently; explicit session/course required"
        return None, "No active lab session running on server"

    # Check Lab Room compatibility if both session and student specify a room
    cand_room = re.sub(r'[^A-Za-z0-9]', '', (candidate.get("room") or "").lower())
    st_room = re.sub(r'[^A-Za-z0-9]', '', ((student_rec.get("lab_room") if student_rec else "") or req_room or "").lower())
    if cand_room and st_room and cand_room != st_room:
        room_label = student_rec.get("lab_room", "") if student_rec else req_room
        return None, f"Workstation in '{room_label}' does not match Session #{candidate['id']} room '{candidate.get('room', '')}'"

    # Exactly ONE session is active globally on this server.
    # Safe to attach if:
    # - Student is registering fresh (is_registration=True)
    # - Student is currently in Standby or has no previous session
    # - Previous session ended before this candidate session started (cand_created > prev_ended)
    prev_ended = prev_sess.get("ended_at") if prev_sess else None
    cand_created = candidate.get("created_at", "")

    is_on_standby = (not student_rec) or (student_rec.get("status") == "Standby") or (student_rec.get("session_id") is None)
    is_subsequent = (prev_ended is not None and cand_created > prev_ended) or (prev_sess is None)

    if is_registration or (is_on_standby and is_subsequent) or (prev_sess is None):
        return candidate, ""
    else:
        return None, f"Previous session #{prev_sess['id']} ended; candidate session #{candidate['id']} started concurrently by another teacher"

@app.route("/api/agent/register", methods=["POST"])
def api_agent_register():
    data = request.get_json() or {}
    pc_number = (data.get("pc_number") or "").strip()
    lab_room = (data.get("lab_room") or "").strip()
    student_id = data.get("student_id")
    
    # Requirement 4: Use PC Number + Lab Room as workstation identity with stable unique device ID
    if not student_id:
        if pc_number and lab_room:
            clean_room = re.sub(r'[^A-Za-z0-9_-]', '', lab_room.upper().replace(' ', '-'))
            clean_pc = re.sub(r'[^A-Za-z0-9_-]', '', pc_number.upper().replace(' ', '-'))
            student_id = f"{clean_room}_{clean_pc}"
            data["student_id"] = student_id
        else:
            return jsonify({"success": False, "error": "student_id or (pc_number and lab_room) is required"}), 400

    req_session_id = data.get("session_id") or request.args.get("session_id", type=int)
    req_course = (data.get("course_code") or request.args.get("course_code", "")).strip()
    req_teacher_id = data.get("teacher_id") or request.args.get("teacher_id", type=int)
    
    assigned_session, standby_reason = resolve_student_session(
        student_id=student_id,
        req_session_id=req_session_id,
        req_course=req_course,
        req_teacher_id=req_teacher_id,
        req_room=lab_room,
        is_registration=True
    )

    log_agent_diagnostic(
        endpoint_name="REGISTER",
        student_id=student_id,
        received_session_id=req_session_id,
        assigned_session=assigned_session,
        standby_reason=standby_reason
    )

    assigned_session_id = assigned_session["id"] if assigned_session else None

    # Link student record with assigned session (or None if waiting)
    data["session_id"] = assigned_session_id
    data["status"] = "Active" if assigned_session_id else "Registered – Waiting for Session"
    register_or_update_student(data)

    return jsonify({
        "success": True,
        "message": "Workstation registered successfully" if assigned_session_id else "Connected to server. Registered – Waiting for Session.",
        "session_id": assigned_session_id,
        "active_session": assigned_session,
        "standby_reason": standby_reason if not assigned_session else None
    })

@app.route("/api/agent/heartbeat", methods=["POST"])
def api_agent_heartbeat():
    data = request.get_json() or {}
    pc_number = (data.get("pc_number") or "").strip()
    lab_room = (data.get("lab_room") or "").strip()
    student_id = data.get("student_id")
    
    if not student_id:
        if pc_number and lab_room:
            clean_room = re.sub(r'[^A-Za-z0-9_-]', '', lab_room.upper().replace(' ', '-'))
            clean_pc = re.sub(r'[^A-Za-z0-9_-]', '', pc_number.upper().replace(' ', '-'))
            student_id = f"{clean_room}_{clean_pc}"
            data["student_id"] = student_id
        else:
            return jsonify({"success": False, "error": "student_id is required"}), 400

    req_session_id = data.get("session_id") or request.args.get("session_id", type=int)
    req_course = (data.get("course_code") or request.args.get("course_code", "")).strip()
    req_teacher_id = data.get("teacher_id") or request.args.get("teacher_id", type=int)
    
    assigned_session, standby_reason = resolve_student_session(
        student_id=student_id,
        req_session_id=req_session_id,
        req_course=req_course,
        req_teacher_id=req_teacher_id,
        req_room=lab_room,
        is_registration=False
    )

    log_agent_diagnostic(
        endpoint_name="HEARTBEAT",
        student_id=student_id,
        received_session_id=req_session_id,
        assigned_session=assigned_session,
        standby_reason=standby_reason
    )

    assigned_session_id = assigned_session["id"] if assigned_session else None
    data["session_id"] = assigned_session_id
    data["status"] = "Active" if assigned_session_id else "Registered – Waiting for Session"
    
    register_or_update_student(data)
    pending_messages = pop_messages_for_student(student_id, session_id=assigned_session_id) if assigned_session_id else []

    return jsonify({
        "success": True,
        "session_id": assigned_session_id,
        "active_session": assigned_session,
        "messages": pending_messages,
        "standby_reason": standby_reason if not assigned_session else None
    })

@app.route("/api/agent/violation", methods=["POST"])
def api_agent_violation():
    data = request.get_json() or {}
    student_id = data.get("student_id")
    pc_number = (data.get("pc_number") or "").strip()
    lab_room = (data.get("lab_room") or "").strip()
    
    if not student_id and pc_number and lab_room:
        clean_room = re.sub(r'[^A-Za-z0-9_-]', '', lab_room.upper().replace(' ', '-'))
        clean_pc = re.sub(r'[^A-Za-z0-9_-]', '', pc_number.upper().replace(' ', '-'))
        student_id = f"{clean_room}_{clean_pc}"
        data["student_id"] = student_id

    app_name = data.get("app_name")
    window_title = data.get("window_title", "")
    pid = data.get("pid", 0)
    req_session_id = data.get("session_id") or request.args.get("session_id", type=int)
    action_taken = data.get("action_taken", "Warning Issued")

    if not student_id or not app_name:
        return jsonify({"success": False, "error": "student_id and app_name are required"}), 400

    # Requirement 1 & 2: Start application monitoring and record violations only for assigned PCs
    student_rec = get_student_by_id(student_id)
    if student_rec and not student_rec.get("session_id") and not req_session_id:
        return jsonify({"success": False, "error": "Workstation is not assigned to an active lab session. Monitoring is paused."}), 400

    # Determine assigned session
    assigned_session = None
    if req_session_id:
        sess = get_session_by_id(req_session_id)
        if sess and sess.get("is_active"):
            assigned_session = sess
        else:
            return jsonify({"success": False, "error": f"Session {req_session_id} is no longer active"}), 400
    else:
        if student_rec and student_rec.get("session_id"):
            sess = get_session_by_id(student_rec["session_id"])
            if sess and sess.get("is_active"):
                assigned_session = sess
        if not assigned_session:
            assigned_session = get_active_session()

    if not assigned_session or not assigned_session.get("is_active"):
        return jsonify({"success": False, "error": "No active lab session running. Violations cannot be logged without an active session."}), 400

    v_id = record_violation(
        session_id=assigned_session["id"],
        student_id=student_id,
        app_name=app_name,
        window_title=window_title,
        pid=pid,
        action_taken=action_taken,
        pc_number=pc_number,
        lab_room=lab_room
    )

    return jsonify({
        "success": True,
        "violation_id": v_id,
        "session_id": assigned_session["id"],
        "message": "Violation recorded"
    })

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
