import os
import re
import ssl
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Tuple

def load_environment_file():
    """
    Safely load key-value pairs from .env file into os.environ.
    Supports python-dotenv if installed, otherwise uses robust native parsing.
    """
    try:
        from dotenv import load_dotenv
        load_dotenv()
        return
    except ImportError:
        pass

    # Fallback native .env parser
    possible_paths = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parent.parent / ".env",
        Path(__file__).resolve().parent / ".env"
    ]
    for env_path in possible_paths:
        if env_path.exists() and env_path.is_file():
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if "=" in line:
                            k, v = line.split("=", 1)
                            key = k.strip()
                            val = v.strip().strip("'\"")
                            if key and key not in os.environ:
                                os.environ[key] = val
                break
            except Exception:
                pass

# Load environment on module import
load_environment_file()

SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587

def get_smtp_config():
    """Retrieve and sanitize SMTP credentials from environment variables."""
    # Reload in case .env was edited at runtime
    load_environment_file()
    user = os.getenv("GMAIL_USER") or os.getenv("MAIL_USERNAME") or ""
    password = os.getenv("GMAIL_APP_PASSWORD") or os.getenv("MAIL_PASSWORD") or ""
    # Strip whitespace, spaces that Google sometimes shows in app passwords (e.g. 'abcd efgh ijkl mnop')
    user = user.strip()
    password = password.strip().replace(" ", "")
    return user, password

def send_otp_email(to_email: str, otp_code: str, purpose: str = "password_reset") -> Tuple[bool, str]:
    """
    Sends a cryptographically secure 6-digit OTP code to the recipient email using Gmail SMTP.
    
    Security:
    - Never prints or logs the OTP code or passwords.
    - Connects using TLS on port 587.
    - Returns (True, message) on success or (False, error_description) on failure.
    """
    user, password = get_smtp_config()

    if not user or not password or "your_email" in user or "your_16_char" in password:
        return False, "Gmail SMTP is not configured. Please set valid GMAIL_USER and GMAIL_APP_PASSWORD in the .env file."

    if purpose == "registration":
        subject = "Smart Lab Monitor - Teacher Registration Verification Code"
        action_text = "verify your new teacher account"
        headline = "Teacher Registration Verification"
    else:
        subject = "Smart Lab Monitor - Password Reset Verification Code"
        action_text = "reset your laboratory supervisor password"
        headline = "Teacher Password Reset Request"

    # HTML Email Template matching Smart Lab theme
    html_content = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{
    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    background-color: #0f172a;
    color: #f8fafc;
    margin: 0;
    padding: 24px;
  }}
  .card {{
    max-width: 520px;
    margin: 0 auto;
    background: #1e293b;
    border: 1px solid #334155;
    border-radius: 12px;
    overflow: hidden;
    box-shadow: 0 10px 25px rgba(0,0,0,0.4);
  }}
  .header {{
    background: linear-gradient(135deg, #1e3a8a 0%, #3b82f6 100%);
    padding: 24px;
    text-align: center;
  }}
  .header h1 {{
    margin: 0;
    font-size: 20px;
    font-weight: 700;
    color: #ffffff;
    letter-spacing: -0.02em;
  }}
  .header p {{
    margin: 6px 0 0 0;
    font-size: 13px;
    color: #cbd5e1;
  }}
  .body {{
    padding: 28px 24px;
  }}
  .otp-box {{
    margin: 24px auto;
    text-align: center;
    background: #0f172a;
    border: 1px dashed #3b82f6;
    border-radius: 8px;
    padding: 16px;
    max-width: 280px;
  }}
  .otp-code {{
    font-size: 32px;
    letter-spacing: 8px;
    font-weight: 800;
    color: #38bdf8;
    font-family: 'Courier New', Courier, monospace;
  }}
  .warning {{
    background: rgba(245, 158, 11, 0.12);
    border-left: 4px solid #f59e0b;
    padding: 12px 14px;
    border-radius: 4px;
    font-size: 13px;
    color: #fbbf24;
    margin-top: 20px;
  }}
  .footer {{
    background: #162032;
    padding: 16px 24px;
    border-top: 1px solid #243044;
    font-size: 12px;
    color: #94a3b8;
    text-align: center;
  }}
</style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h1>Smart Lab Monitor</h1>
      <p>Laboratory Application Oversight & Control System</p>
    </div>
    <div class="body">
      <h2 style="font-size: 18px; margin-top: 0; color: #f8fafc;">{headline}</h2>
      <p style="font-size: 14px; line-height: 1.6; color: #cbd5e1;">
        A request was made to {action_text} for institutional email: 
        <strong style="color: #38bdf8;">{to_email}</strong>.
      </p>
      <p style="font-size: 14px; color: #cbd5e1;">Use the 6-digit verification code below to proceed:</p>
      <div class="otp-box">
        <div class="otp-code">{otp_code}</div>
      </div>
      <div class="warning">
        <strong>Security Notice:</strong> This verification code expires in <strong>5 minutes</strong>. 
        Do not share this code with anyone. Lab administrators will never ask for your code.
      </div>
    </div>
    <div class="footer">
      If you did not request this verification code, please ignore this email or review your account security.
    </div>
  </div>
</body>
</html>
"""

    plain_content = f"""Smart Lab Monitor - Verification Code

You requested to {action_text} for: {to_email}

Your 6-digit verification code is: {otp_code}

This code will expire in 5 minutes.
Never share this code with anyone.

Smart Lab Application Monitoring & Control System
"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"Smart Lab Monitor <{user}>"
    msg["To"] = to_email

    msg.attach(MIMEText(plain_content, "plain"))
    msg.attach(MIMEText(html_content, "html"))

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=12) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(user, password)
            server.send_message(msg)
        return True, "Verification email delivered successfully."
    except smtplib.SMTPAuthenticationError:
        return False, "SMTP authentication failed. Please verify your Gmail address and 16-character App Password."
    except smtplib.SMTPConnectError:
        return False, "Could not connect to Gmail SMTP server (smtp.gmail.com:587)."
    except Exception as e:
        return False, f"Failed to send email: {str(e)}"

