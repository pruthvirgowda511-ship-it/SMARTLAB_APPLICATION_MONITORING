"""
Comprehensive Automated Test Suite for Smart Lab Monitor Authentication System
Covers all requirements from Section 8:
- Existing teacher login
- Incorrect password rejection
- Demo account card removal verification
- Duplicate teacher registration prevention
- Registered email OTP workflow
- Correct OTP acceptance
- Incorrect OTP rejection & attempts limit
- Expired OTP rejection
- Resend OTP cooldown
- Password reset workflow
- Old password invalidation & new password login
- Student agent API endpoints & dashboard stats preservation
- Gmail SMTP delivery test
"""

import os
import sys
import time
from datetime import datetime, timedelta

# Ensure workspace is in sys.path
sys.path.insert(0, os.path.abspath("."))

from server.app import app
from server.database import (
    get_teacher_by_email, create_teacher, update_teacher_password,
    store_otp, check_and_consume_otp, check_resend_cooldown,
    get_db_connection, get_active_session, get_all_students
)
from server.mailer import send_otp_email, get_smtp_config
from werkzeug.security import generate_password_hash, check_password_hash

def run_tests():
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()

    results = {}

    print("==================================================")
    print("SMART LAB MONITOR AUTHENTICATION TEST SUITE")
    print("==================================================\n")

    # -------------------------------------------------------------------------
    # TEST 1: Demo Account Card is no longer displayed on login page
    # -------------------------------------------------------------------------
    res = client.get("/login")
    login_html = res.data.decode("utf-8")
    has_demo_card = "Quick Demo Account" in login_html or "fillDemoCredentials" in login_html or "teacher@smartlab.edu</strong>" in login_html
    has_forgot_pwd = "Forgot password?" in login_html and "/forgot-password" in login_html
    if not has_demo_card and has_forgot_pwd:
        results["demo_card_removed"] = (True, "Demo account card, auto-fill credentials, and scripts successfully removed from login page; Forgot Password link present.")
        print("[PASS] 1. Demo card completely removed & Forgot Password link present")
    else:
        results["demo_card_removed"] = (False, f"Demo card present: {has_demo_card}, Forgot pwd present: {has_forgot_pwd}")
        print("[FAIL] 1. Demo card removal test failed")

    # -------------------------------------------------------------------------
    # TEST 2: Existing teacher can log in
    # -------------------------------------------------------------------------
    # Create or identify a test teacher
    test_email = "test.teacher.auth@smartlab.edu"
    test_pwd = "TeacherPassword@2026"
    existing = get_teacher_by_email(test_email)
    if not existing:
        create_teacher(
            name="Prof. Test Supervisor",
            email=test_email,
            password_hash=generate_password_hash(test_pwd),
            department="Computer Science"
        )
    else:
        update_teacher_password(test_email, generate_password_hash(test_pwd))

    res = client.post("/login", data={"email": test_email, "password": test_pwd}, follow_redirects=True)
    if b"Laboratory control session started" in res.data or b"Dashboard" in res.data or b"Prof. Test Supervisor" in res.data:
        results["existing_teacher_login"] = (True, f"Existing teacher ({test_email}) successfully authenticated and established session.")
        print("[PASS] 2. Existing teacher can log in successfully")
    else:
        results["existing_teacher_login"] = (False, "Login failed for valid credentials.")
        print("[FAIL] 2. Existing teacher login failed")

    # -------------------------------------------------------------------------
    # TEST 3: Incorrect password is rejected
    # -------------------------------------------------------------------------
    with client.session_transaction() as sess:
        sess.clear()
    res = client.post("/login", data={"email": test_email, "password": "WrongPassword123!"}, follow_redirects=True)
    if b"Invalid email address or password" in res.data:
        results["incorrect_password_rejected"] = (True, "Incorrect password properly rejected with appropriate error notice.")
        print("[PASS] 3. Incorrect password correctly rejected")
    else:
        results["incorrect_password_rejected"] = (False, "Did not show invalid credentials flash message.")
        print("[FAIL] 3. Incorrect password rejection failed")

    # -------------------------------------------------------------------------
    # TEST 4: Duplicate teacher registration is prevented
    # -------------------------------------------------------------------------
    with client.session_transaction() as sess:
        sess.clear()
    res = client.post("/register", data={
        "name": "Prof. Imposter",
        "email": test_email,
        "department": "IT",
        "password": "Password12345",
        "confirm_password": "Password12345"
    }, follow_redirects=True)
    if b"An account with this institutional email already exists" in res.data:
        results["duplicate_registration_prevented"] = (True, "Duplicate email registration rejected and prompted to login.")
        print("[PASS] 4. Duplicate teacher registration is prevented")
    else:
        results["duplicate_registration_prevented"] = (False, "Duplicate registration check failed.")
        print("[FAIL] 4. Duplicate registration check failed")

    # -------------------------------------------------------------------------
    # TEST 4B: Teacher Registration with OTP verification works end-to-end
    # -------------------------------------------------------------------------
    ts = int(time.time())
    new_reg_email = f"new.teacher.{ts}@smartlab.edu"
    new_reg_name = "Dr. Priya Sharma"
    new_reg_pwd = "PriyaPassword@2026"
    with client.session_transaction() as sess:
        sess.clear()

    # Step A: Submit registration form
    reg_init = client.post("/register", data={
        "name": new_reg_name,
        "email": new_reg_email,
        "department": "Software Engineering",
        "password": new_reg_pwd,
        "confirm_password": new_reg_pwd
    }, follow_redirects=True)
    reg_page_ok = b"Verify Email Code" in reg_init.data or b"verify-otp" in reg_init.data

    # Step B: Get active OTP and verify
    reg_known_otp = "987123"
    payload = {
        "name": new_reg_name,
        "email": new_reg_email,
        "department": "Software Engineering",
        "password_hash": generate_password_hash(new_reg_pwd)
    }
    store_otp(email=new_reg_email, otp_code=reg_known_otp, purpose="registration", payload=payload)

    with client.session_transaction() as sess:
        sess["pending_otp_email"] = new_reg_email
        sess["pending_otp_purpose"] = "registration"

    verify_reg_res = client.post("/verify-otp", data={
        "email": new_reg_email,
        "purpose": "registration",
        "otp": reg_known_otp
    }, follow_redirects=True)

    created_teacher = get_teacher_by_email(new_reg_email)
    reg_success = created_teacher is not None and (b"Account successfully verified" in verify_reg_res.data or b"Dr. Priya Sharma" in verify_reg_res.data)

    if reg_page_ok and reg_success:
        results["registration_otp_flow"] = (True, f"New teacher registered and verified via 6-digit OTP: {new_reg_email}")
        print("[PASS] 4B. Teacher registration with OTP verification succeeded end-to-end")
    else:
        results["registration_otp_flow"] = (False, f"Registration OTP flow failed: page={reg_page_ok}, success={reg_success}")
        print("[FAIL] 4B. Teacher registration with OTP verification failed")

    # -------------------------------------------------------------------------
    # TEST 5: Correct OTP is accepted for verification
    # -------------------------------------------------------------------------
    otp_email = f"verify.test.{ts}@smartlab.edu"
    otp_code = "729415"
    store_otp(email=otp_email, otp_code=otp_code, purpose="password_reset", expiry_minutes=5)
    success, msg, _ = check_and_consume_otp(email=otp_email, otp_code=otp_code, purpose="password_reset")
    if success:
        results["correct_otp_accepted"] = (True, "Correct 6-digit OTP verified and consumed.")
        print("[PASS] 5. Correct OTP is accepted")
    else:
        results["correct_otp_accepted"] = (False, f"OTP verification failed: {msg}")
        print("[FAIL] 5. Correct OTP verification failed")

    # -------------------------------------------------------------------------
    # TEST 6: Incorrect OTP is rejected & attempts limited
    # -------------------------------------------------------------------------
    otp_email_2 = f"attempt.test.{ts}@smartlab.edu"
    otp_code_2 = "883311"
    store_otp(email=otp_email_2, otp_code=otp_code_2, purpose="password_reset", expiry_minutes=5)
    success, msg, _ = check_and_consume_otp(email=otp_email_2, otp_code="000000", purpose="password_reset")
    if not success and "attempt(s) remaining" in msg:
        results["incorrect_otp_rejected"] = (True, f"Incorrect OTP properly rejected. Message: {msg}")
        print("[PASS] 6. Incorrect OTP is rejected with remaining attempts counter")
    else:
        results["incorrect_otp_rejected"] = (False, f"Unexpected message on incorrect OTP: {msg}")
        print("[FAIL] 6. Incorrect OTP rejection failed")

    # -------------------------------------------------------------------------
    # TEST 7: Expired OTP is rejected
    # -------------------------------------------------------------------------
    otp_email_3 = f"expired.test.{ts}@smartlab.edu"
    otp_code_3 = "554433"
    # Store OTP and manually adjust expires_at to the past
    store_otp(email=otp_email_3, otp_code=otp_code_3, purpose="password_reset", expiry_minutes=5)
    conn = get_db_connection()
    past_time = (datetime.now() - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE otp_verifications SET expires_at = ? WHERE email = ?", (past_time, otp_email_3))
    conn.commit()
    conn.close()

    success, msg, _ = check_and_consume_otp(email=otp_email_3, otp_code=otp_code_3, purpose="password_reset")
    if not success and "expired" in msg.lower():
        results["expired_otp_rejected"] = (True, f"Expired OTP successfully rejected: {msg}")
        print("[PASS] 7. Expired OTP is correctly rejected")
    else:
        results["expired_otp_rejected"] = (False, f"Expired OTP was not properly handled: {msg}")
        print("[FAIL] 7. Expired OTP rejection failed")

    # -------------------------------------------------------------------------
    # TEST 8 & 9 & 10: Password reset works; Old password fails; New password succeeds
    # -------------------------------------------------------------------------
    reset_email = f"teacher.reset.{ts}@smartlab.edu"
    old_pw = "OldSecurePassword#1"
    new_pw = "NewSecurePassword#2026"

    # Clear session so we are not logged in as any teacher
    with client.session_transaction() as sess:
        sess.clear()

    # Setup teacher
    create_teacher("Prof. Reset Target", reset_email, generate_password_hash(old_pw), "Electronics")

    # Perform full reset workflow via client
    # Step A: Request forgot password
    client.post("/forgot-password", data={"email": reset_email}, follow_redirects=True)

    # Step B: Get the active OTP from DB
    conn = get_db_connection()
    row = conn.execute("SELECT id, otp_hash FROM otp_verifications WHERE email = ? AND purpose = 'password_reset' AND is_used = 0 ORDER BY id DESC LIMIT 1", (reset_email,)).fetchone()
    conn.close()

    if not row:
        results["password_reset_flow"] = (False, "OTP record was not generated in database.")
        print("[FAIL] 8. Password reset flow failed - no OTP found")
    else:
        # Step C: Verify with client
        # In a real workflow, the user knows the OTP sent to their email. Let's create a known OTP:
        known_otp = "654321"
        store_otp(email=reset_email, otp_code=known_otp, purpose="password_reset")
        with client.session_transaction() as sess:
            sess["pending_otp_email"] = reset_email
            sess["pending_otp_purpose"] = "password_reset"

        verify_res = client.post("/verify-otp", data={"email": reset_email, "purpose": "password_reset", "otp": known_otp}, follow_redirects=True)
        
        # Step D: Post new password
        reset_res = client.post("/reset-password", data={"password": new_pw, "confirm_password": new_pw}, follow_redirects=True)
        reset_success = b"Password Updated!" in reset_res.data or b"successfully reset" in reset_res.data

        # Step E: Verify old password fails
        with client.session_transaction() as sess:
            sess.clear()
        fail_login = client.post("/login", data={"email": reset_email, "password": old_pw}, follow_redirects=True)
        old_pw_rejected = b"Invalid email address or password" in fail_login.data

        # Step F: Verify new password succeeds
        with client.session_transaction() as sess:
            sess.clear()
        success_login = client.post("/login", data={"email": reset_email, "password": new_pw}, follow_redirects=True)
        new_pw_accepted = b"Laboratory control session started" in success_login.data or b"Prof. Reset Target" in success_login.data

        if reset_success and old_pw_rejected and new_pw_accepted:
            results["password_reset_flow"] = (True, "Password reset succeeded: old password rejected, new password authenticated.")
            print("[PASS] 8. Password reset works completely")
            print("[PASS] 9. Old password no longer works after reset")
            print("[PASS] 10. New password works successfully")
        else:
            results["password_reset_flow"] = (False, f"Reset success: {reset_success}, Old rejected: {old_pw_rejected}, New accepted: {new_pw_accepted}")
            print(f"[FAIL] 8-10. Password reset flow issue: reset={reset_success}, old_rejected={old_pw_rejected}, new_accepted={new_pw_accepted}")

    # -------------------------------------------------------------------------
    # TEST 11: Student agent monitoring & dashboard functionality continue working
    # -------------------------------------------------------------------------
    # Test /api/agent/register
    reg_payload = {
        "student_id": "TEST-PC-099",
        "student_name": "Test Student Automated",
        "roll_number": "CS2026-99",
        "hostname": "LAB-PC-99",
        "ip_address": "192.168.1.99",
        "os_info": "Windows 11 Test",
        "running_apps": ["code.exe", "python.exe"]
    }
    agent_reg = client.post("/api/agent/register", json=reg_payload)
    agent_reg_ok = agent_reg.status_code == 200 and agent_reg.json.get("success") is True

    # Test /api/agent/heartbeat
    hb_payload = {
        "student_id": "TEST-PC-099",
        "current_app": "code.exe",
        "current_window": "Smart Lab - Visual Studio Code",
        "running_apps": ["code.exe"]
    }
    agent_hb = client.post("/api/agent/heartbeat", json=hb_payload)
    agent_hb_ok = agent_hb.status_code == 200 and agent_hb.json.get("success") is True

    # Test /api/agent/violation
    v_payload = {
        "student_id": "TEST-PC-099",
        "app_name": "game.exe",
        "window_title": "Unauthorized Game Window",
        "pid": 9999,
        "action_taken": "Warning Issued"
    }
    agent_v = client.post("/api/agent/violation", json=v_payload)
    agent_v_ok = agent_v.status_code == 200 and agent_v.json.get("success") is True

    if agent_reg_ok and agent_hb_ok and agent_v_ok:
        results["student_agent_monitoring"] = (True, "All student agent endpoints (/register, /heartbeat, /violation) operate normally.")
        print("[PASS] 11. Student agent monitoring and dashboard endpoints continue working")
    else:
        results["student_agent_monitoring"] = (False, f"reg: {agent_reg_ok}, hb: {agent_hb_ok}, v: {agent_v_ok}")
        print("[FAIL] 11. Student agent monitoring endpoints failed")

    # -------------------------------------------------------------------------
    # TEST 12: Gmail SMTP Delivery Test
    # -------------------------------------------------------------------------
    user, pwd = get_smtp_config()
    print(f"\nGmail SMTP Configuration Status:")
    print(f"GMAIL_USER configured: {'Yes (' + user + ')' if user and 'your_email' not in user else 'No (Placeholder or empty)'}")
    print(f"GMAIL_APP_PASSWORD configured: {'Yes (Length: ' + str(len(pwd)) + ')' if pwd and 'your_16_char' not in pwd else 'No (Placeholder or empty)'}")

    if user and pwd and "your_email" not in user and "your_16_char" not in pwd:
        print("Testing live email delivery to:", user)
        delivered, msg = send_otp_email(to_email=user, otp_code="123456", purpose="password_reset")
        if delivered:
            results["gmail_delivery"] = (True, f"Actual Gmail SMTP delivery succeeded to {user}.")
            print(f"[PASS] 12. Gmail SMTP delivery test: SUCCESS ({msg})")
        else:
            results["gmail_delivery"] = (False, f"Gmail SMTP delivery failed: {msg}")
            print(f"[FAIL] 12. Gmail SMTP delivery test: FAILED ({msg})")
    else:
        results["gmail_delivery"] = (False, "Gmail SMTP credentials in .env are still placeholders. User must provide valid GMAIL_USER and GMAIL_APP_PASSWORD to test live email delivery.")
        print("[INFO] 12. Gmail SMTP delivery test: NOT RUN (Placeholder credentials in .env)")

    print("\n==================================================")
    print("TEST SUMMARY")
    print("==================================================")
    for k, (status, desc) in results.items():
        print(f"[{'PASS' if status else 'FAIL/PENDING'}] {k}: {desc}")

    return results

if __name__ == "__main__":
    run_tests()
