import random, string, json, urllib.request, urllib.error, asyncio
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from database import get_db
import models, schemas
from auth import hash_password, verify_password, create_access_token, get_current_user
from config import settings

# ── Rate limiting ─────────────────────────────────────────────────────────────
try:
    from slowapi import Limiter
    from slowapi.util import get_remote_address
    limiter = Limiter(key_func=get_remote_address)
    _rate_limit_enabled = True
except ImportError:
    limiter = None
    _rate_limit_enabled = False

def _rate_limit(rate: str):
    """Decorator that applies rate limiting only when slowapi is available."""
    def decorator(func):
        if _rate_limit_enabled and limiter:
            return limiter.limit(rate)(func)
        return func
    return decorator

router = APIRouter(prefix="/users", tags=["Users"])


# ── Email sending (Resend) ────────────────────────────────────────────────────

def _send_email(to: str, subject: str, html: str) -> None:
    if not settings.RESEND_API_KEY:
        print(f"\n{'='*52}\n[DEV EMAIL] To: {to}\nSubject: {subject}\n(Add RESEND_API_KEY to .env to send real emails)\n{'='*52}\n")
        return

    payload = json.dumps({
        "from":    settings.EMAIL_FROM or "Pawlo <onboarding@resend.dev>",
        "to":      [to],
        "subject": subject,
        "html":    html,
    }).encode()

    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data    = payload,
        headers = {
            "Authorization": f"Bearer {settings.RESEND_API_KEY}",
            "Content-Type":  "application/json",
            "User-Agent":    "Mozilla/5.0 (compatible; Pawlo/1.0)",
        },
        method = "POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        print(f"[RESEND ERROR] {e.code}: {body}")
        raise Exception(f"Resend error {e.code}: {body}")
    except Exception as e:
        print(f"[RESEND ERROR] {e}")
        raise


# ── Email templates ───────────────────────────────────────────────────────────

def _base_email(title: str, subtitle: str, body_html: str) -> str:
    year = datetime.now().year
    site = settings.SITE_NAME
    accent = "#ff6b35"
    return f"""<!DOCTYPE html><html><head><meta charset="UTF-8"/></head>
<body style="margin:0;padding:0;background:#f5f5f7;font-family:'Helvetica Neue',Arial,sans-serif">
<table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:48px 20px">
<table width="460" cellpadding="0" cellspacing="0" style="background:#fff;border-radius:20px;overflow:hidden;box-shadow:0 4px 32px rgba(0,0,0,.07)">
  <tr><td style="padding:36px 44px 20px;text-align:center">
    <div style="font-size:28px;font-weight:700;color:#111;letter-spacing:-.5px">{site}</div>
    <div style="margin-top:6px;font-size:14px;color:#888">{subtitle}</div>
  </td></tr>
  <tr><td style="padding:0 44px 36px">{body_html}</td></tr>
  <tr><td style="padding:20px 44px;border-top:1px solid #ebebeb;text-align:center">
    <div style="font-size:12px;color:#bbb">&copy; {year} {site} &nbsp;·&nbsp; Helping pets find forever homes</div>
  </td></tr>
</table>
</td></tr></table></body></html>"""


def _otp_body(code: str, action: str, expiry_mins: int = 10) -> str:
    return f"""
<div style="font-size:15px;color:#444;line-height:1.7;margin-bottom:28px;text-align:center">
  {action}<br/>
  <span style="font-size:13px;color:#888">This code expires in <strong>{expiry_mins} minutes</strong>.</span>
</div>
<div style="background:#f5f5f7;border-radius:16px;padding:24px 40px;text-align:center;margin-bottom:24px">
  <span style="font-size:46px;font-weight:700;letter-spacing:12px;color:#111">{code}</span>
</div>
<div style="text-align:center;font-size:12px;color:#bbb">If you didn&apos;t request this, you can safely ignore it.</div>"""


def _email_otp_html(code: str) -> str:
    return _base_email(
        "Email Verification", "Verify your email address",
        _otp_body(code, "Enter this code to verify your email and create your account.")
    )


def _login_otp_html(code: str, name: str) -> str:
    return _base_email(
        "Sign-In Code", "Passwordless sign-in",
        _otp_body(code, f"Hi {name or 'there'} 👋 — use this code to sign in to your account.")
    )


def _reset_otp_html(code: str) -> str:
    return _base_email(
        "Reset Your Password", "Password reset request",
        _otp_body(code, "We received a request to reset your password. Enter this code to continue.")
    )


def _welcome_html(name: str) -> str:
    site = settings.SITE_NAME
    url  = settings.SITE_URL
    body = f"""
<div style="text-align:center;margin-bottom:28px">
  <div style="font-size:40px;margin-bottom:12px">🐾</div>
  <div style="font-size:22px;font-weight:700;color:#111;letter-spacing:-.3px">Welcome to {site}, {name or 'friend'}!</div>
  <div style="margin-top:10px;font-size:15px;color:#555;line-height:1.7">
    Your account is all set. Browse available pets,<br/>
    chat with owners, and help a pet find a forever home.
  </div>
</div>
<div style="text-align:center;margin-bottom:8px">
  <a href="{url}" style="display:inline-block;background:#ff6b35;color:#fff;font-size:15px;font-weight:600;padding:14px 36px;border-radius:14px;text-decoration:none;letter-spacing:-.1px">Browse Pets</a>
</div>"""
    return _base_email("Welcome!", f"You're in — let's find a companion", body)


def _password_changed_html(name: str) -> str:
    body = f"""
<div style="text-align:center;margin-bottom:24px">
  <div style="font-size:36px;margin-bottom:12px">🔒</div>
  <div style="font-size:20px;font-weight:700;color:#111">Password Updated</div>
  <div style="margin-top:10px;font-size:15px;color:#555;line-height:1.7">
    Hi {name or 'there'}, your {settings.SITE_NAME} password was just changed.<br/>
    If this was you, no action needed.
  </div>
</div>
<div style="background:#fff0eb;border-radius:14px;padding:16px 20px;font-size:13px;color:#c0440a;line-height:1.6">
  <strong>Wasn&apos;t you?</strong> Contact us immediately and reset your password to secure your account.
</div>"""
    return _base_email("Password Changed", "Security notification", body)


# ── OTP helpers ───────────────────────────────────────────────────────────────

def _gen_code() -> str:
    return "".join(random.choices(string.digits, k=6))


def _issue_otp(email: str, purpose: str, db: Session) -> str:
    """Invalidate old OTPs for this email+purpose, create and return a new code."""
    db.query(models.OTPRecord).filter(
        models.OTPRecord.email   == email,
        models.OTPRecord.purpose == purpose,
        models.OTPRecord.used    == False,
    ).delete()
    db.commit()
    code    = _gen_code()
    expires = datetime.now(timezone.utc) + timedelta(minutes=10)
    db.add(models.OTPRecord(email=email, code=code, purpose=purpose, expires_at=expires))
    db.commit()
    return code


_OTP_MAX_ATTEMPTS = 5

def _consume_otp(email: str, code: str, purpose: str, db: Session) -> None:
    """Verify OTP. Invalidates after 5 bad attempts to prevent brute-force."""
    now = datetime.now(timezone.utc)
    otp = db.query(models.OTPRecord).filter(
        models.OTPRecord.email      == email,
        models.OTPRecord.purpose    == purpose,
        models.OTPRecord.used       == False,
        models.OTPRecord.expires_at >  now,
    ).first()

    if not otp:
        raise HTTPException(400, "Invalid or expired verification code")

    # Always increment attempt counter before checking
    otp.failed_attempts = (otp.failed_attempts or 0) + 1

    if otp.failed_attempts > _OTP_MAX_ATTEMPTS:
        otp.used = True   # permanently invalidate on too many attempts
        db.commit()
        raise HTTPException(429, "Too many incorrect attempts. Please request a new code.")

    if otp.code != code:
        db.commit()
        raise HTTPException(400, "Invalid or expired verification code")

    otp.used = True
    db.commit()


def _try_send(to: str, subject: str, html: str) -> None:
    try:
        _send_email(to, subject, html)
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        raise HTTPException(500, f"Failed to send email: {e}")


# ── Registration ──────────────────────────────────────────────────────────────

@router.get("/check-username", status_code=200)
@_rate_limit("30/minute")
def check_username(request: Request, username: str, db: Session = Depends(get_db)):
    """Check if a username is available. Rate limited to 30/min per IP."""
    username = username.strip().lower()
    if not username or len(username) < 3 or len(username) > 30:
        return {"available": False}
    import re
    if not re.match(r'^[a-zA-Z0-9_]+$', username):
        return {"available": False}
    taken = db.query(models.User).filter(models.User.username == username).first()
    return {"available": taken is None}


@router.post("/send-otp", status_code=200)
@_rate_limit("5/minute")
def send_register_otp(request: Request, data: schemas.OTPSend, db: Session = Depends(get_db)):
    """Step 1 of registration — send email verification OTP."""
    email = data.email.lower().strip()
    if db.query(models.User).filter(models.User.email == email).first():
        raise HTTPException(400, "Email already registered")
    code = _issue_otp(email, "register", db)
    _try_send(email, f"Your {settings.SITE_NAME} verification code: {code}", _email_otp_html(code))
    return {"detail": "OTP sent"}


@router.post("/register", response_model=schemas.Token, status_code=201)
@_rate_limit("5/minute")
def register(request: Request, data: schemas.UserRegister, db: Session = Depends(get_db)):
    """Step 2 of registration — verify OTP and create account."""
    email = data.email.lower().strip()
    _consume_otp(email, data.otp_code, "register", db)

    if db.query(models.User).filter(models.User.email == email).first():
        raise HTTPException(400, "Email already registered")
    if db.query(models.User).filter(models.User.username == data.username).first():
        raise HTTPException(400, "Username already taken")

    user = models.User(
        email           = email,
        username        = data.username.lower(),
        hashed_password = hash_password(data.password),
        full_name       = data.full_name,
        city            = data.city,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Welcome email (fire-and-forget — don't fail registration if it errors)
    try:
        _send_email(
            email,
            f"Welcome to {settings.SITE_NAME} 🐾",
            _welcome_html(data.full_name or data.username),
        )
    except Exception as e:
        print(f"[WELCOME EMAIL ERROR] {e}")

    return {"access_token": create_access_token(user.id)}


# ── Login ─────────────────────────────────────────────────────────────────────

@router.post("/login", response_model=schemas.Token)
@_rate_limit("10/minute")
def login(request: Request, data: schemas.UserLogin, db: Session = Depends(get_db)):
    """Sign in with email/username + password."""
    identifier = data.identifier.strip()
    user = (
        db.query(models.User).filter(models.User.email == identifier.lower()).first()
        if "@" in identifier else
        db.query(models.User).filter(models.User.username == identifier.lower()).first()
    )
    if not user:
        raise HTTPException(401, "No account found with that username or email. Did you mean to register?")
    if not verify_password(data.password, user.hashed_password):
        raise HTTPException(401, "Incorrect password. Please try again or use 'Forgot password'.")
    return {"access_token": create_access_token(user.id)}


# ── OTP login (passwordless) ──────────────────────────────────────────────────

def _mask_email(email: str) -> str:
    """Mask email like j***@gmail.com — reveals first char and domain only."""
    parts = email.split("@", 1)
    if len(parts) != 2:
        return email
    local, domain = parts
    return local[0] + "***@" + domain


@router.post("/send-login-otp", status_code=200)
@_rate_limit("5/minute")
def send_login_otp(request: Request, data: schemas.LoginOTPSend, db: Session = Depends(get_db)):
    """Send a one-time sign-in code — no password needed."""
    identifier = data.identifier.strip()
    user = (
        db.query(models.User).filter(models.User.email == identifier.lower()).first()
        if "@" in identifier else
        db.query(models.User).filter(models.User.username == identifier.lower()).first()
    )
    if not user:
        raise HTTPException(404, "No account found with that username or email.")
    code = _issue_otp(user.email, "login", db)
    _try_send(
        user.email,
        f"Your {settings.SITE_NAME} sign-in code: {code}",
        _login_otp_html(code, user.full_name or user.username),
    )
    return {"detail": "Sign-in code sent.", "email": user.email, "masked_email": _mask_email(user.email)}


@router.post("/login-otp", response_model=schemas.Token)
def login_with_otp(data: schemas.LoginOTPVerify, db: Session = Depends(get_db)):
    """Verify login OTP and return access token."""
    email = data.email.lower().strip()
    _consume_otp(email, data.code, "login", db)
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user:
        raise HTTPException(404, "User not found")
    return {"access_token": create_access_token(user.id)}


# ── Forgot / reset password ───────────────────────────────────────────────────

@router.post("/forgot-password", status_code=200)
@_rate_limit("5/minute")
def forgot_password(request: Request, data: schemas.ForgotPasswordSend, db: Session = Depends(get_db)):
    """Send a password-reset OTP to the account email."""
    identifier = data.identifier.strip()
    user = (
        db.query(models.User).filter(models.User.email == identifier.lower()).first()
        if "@" in identifier else
        db.query(models.User).filter(models.User.username == identifier.lower()).first()
    )
    if not user:
        raise HTTPException(404, "No account found with that email or username. Please register first.")
    code = _issue_otp(user.email, "reset", db)
    _try_send(
        user.email,
        f"Reset your {settings.SITE_NAME} password",
        _reset_otp_html(code),
    )
    return {"detail": "Reset code sent", "email": user.email, "masked_email": _mask_email(user.email)}


@router.post("/reset-password", status_code=200)
def reset_password(data: schemas.ResetPassword, db: Session = Depends(get_db)):
    """Verify reset OTP and set new password."""
    email = data.email.lower().strip()
    _consume_otp(email, data.code, "reset", db)
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user:
        raise HTTPException(404, "User not found")
    user.hashed_password = hash_password(data.new_password)
    db.commit()

    # Notify user
    try:
        _send_email(
            email,
            f"Your {settings.SITE_NAME} password was changed",
            _password_changed_html(user.full_name or user.username),
        )
    except Exception as e:
        print(f"[PASS CHANGED EMAIL ERROR] {e}")

    return {"detail": "Password reset successfully"}


# ── Profile ───────────────────────────────────────────────────────────────────

@router.get("/me", response_model=schemas.UserOut)
def me(current_user: models.User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=schemas.UserOut)
def update_profile(
    data: schemas.UserUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    if data.username and data.username != current_user.username:
        if db.query(models.User).filter(
            models.User.username == data.username,
            models.User.id != current_user.id,
        ).first():
            raise HTTPException(400, "Username already taken")
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(current_user, field, value)
    db.commit()
    db.refresh(current_user)
    return current_user


@router.patch("/me/password", response_model=schemas.UserOut)
def change_password(
    data: schemas.PasswordUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    if not verify_password(data.current_password, current_user.hashed_password):
        raise HTTPException(400, "Current password is incorrect")
    current_user.hashed_password = hash_password(data.new_password)
    db.commit()
    db.refresh(current_user)

    # Notify
    try:
        _send_email(
            current_user.email,
            f"Your {settings.SITE_NAME} password was changed",
            _password_changed_html(current_user.full_name or current_user.username),
        )
    except Exception as e:
        print(f"[PASS CHANGED EMAIL ERROR] {e}")

    return current_user


@router.get("/{username}", response_model=schemas.UserPublic)
def get_user(username: str, db: Session = Depends(get_db)):
    """Public profile endpoint — returns UserPublic (no email)."""
    user = db.query(models.User).filter(models.User.username == username).first()
    if not user:
        raise HTTPException(404, "User not found")
    return user
