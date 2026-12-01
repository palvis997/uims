import hashlib
import logging
import secrets
from datetime import timedelta
from typing import Optional, Tuple

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.template.loader import render_to_string
from django.utils import timezone

from .models import PasswordResetOTP

User = get_user_model()
logger = logging.getLogger(__name__)

SESSION_EMAIL_KEY = "password_reset_target_email"
SESSION_TOKEN_KEY = "password_reset_verified_token"
RESET_SIGNER_SALT = "accounts.password_reset_token.salt"


def get_client_ip(request) -> Optional[str]:
    """Safely extracts client IP address from request."""
    if not request:
        return None
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        ip = x_forwarded_for.split(",")[0].strip()
        return ip
    return request.META.get("REMOTE_ADDR")


def generate_secure_otp() -> str:
    """Generates a cryptographically secure 6-digit numeric OTP."""
    code = secrets.randbelow(1_000_000)
    return f"{code:06d}"


def find_user_by_identifier(identifier: str):
    """
    Finds an active user by:
    1. Institutional or Personal Email Address
    2. Student Admission Number (e.g., CT100/G/23456/26) or Recovery Email
    3. Lecturer Staff Number (e.g., LEC/2026/001) or Recovery Email
    4. Account Username
    """
    clean_id = (identifier or "").strip()
    if not clean_id:
        return None

    # 1. By Primary User Email
    user = User.objects.filter(email__iexact=clean_id, is_active=True).first()
    if user:
        return user

    # 2. By Student Admission Number or Recovery Email
    try:
        from django.db.models import Q
        from students.models import Student
        student = (
            Student.objects.filter(
                Q(admission_number__iexact=clean_id) | Q(recovery_email__iexact=clean_id)
            )
            .select_related("user")
            .first()
        )
        if student and student.user and student.user.is_active:
            return student.user
    except Exception:
        pass

    # 3. By Lecturer Staff Number or Recovery Email
    try:
        from django.db.models import Q
        from academics.models import Lecturer
        lecturer = (
            Lecturer.objects.filter(
                Q(staff_number__iexact=clean_id) | Q(recovery_email__iexact=clean_id)
            )
            .select_related("user")
            .first()
        )
        if lecturer and lecturer.user and lecturer.user.is_active:
            return lecturer.user
    except Exception:
        pass

    # 4. By Username
    return User.objects.filter(username__iexact=clean_id, is_active=True).first()


def get_otp_delivery_email(user) -> str:
    """
    Returns the recovery email if configured on the student/lecturer profile,
    otherwise falls back to the user's primary institutional email.
    """
    try:
        student = getattr(user, "student_profile", None)
        if student and student.recovery_email:
            return student.recovery_email.strip()
    except Exception:
        pass

    try:
        lecturer = getattr(user, "lecturer_profile", None)
        if lecturer and lecturer.recovery_email:
            return lecturer.recovery_email.strip()
    except Exception:
        pass

    return (user.email or "").strip()


def send_password_reset_otp(identifier: str, request=None) -> Tuple[bool, str, Optional[int]]:
    """
    Initiates password reset by issuing a 6-digit OTP to the registered user.
    Accepts Institutional Email, Admission Number, Staff Number, or Username.
    """
    clean_id = (identifier or "").strip()
    cooldown_limit = getattr(settings, "PASSWORD_RESET_RESEND_COOLDOWN_SECONDS", 60)
    expiry_minutes = getattr(settings, "PASSWORD_RESET_OTP_EXPIRY_MINUTES", 10)
    max_attempts = getattr(settings, "PASSWORD_RESET_OTP_MAX_ATTEMPTS", 5)

    user = find_user_by_identifier(clean_id)

    # Generic response message to strictly prevent account/email enumeration
    generic_success_msg = (
        "If an account is associated with those credentials, "
        "a 6-digit verification code has been dispatched to your official email."
    )

    delivery_email = get_otp_delivery_email(user) if user else ""

    if not user or not delivery_email:
        # Constant-time dummy computation to mitigate timing attacks
        dummy_otp = generate_secure_otp()
        PasswordResetOTP.hash_otp(dummy_otp)
        if request:
            request.session[SESSION_EMAIL_KEY] = clean_id
        return True, generic_success_msg, None

    # Check cooldown: rate-limit rapid successive requests
    recent_otp = (
        PasswordResetOTP.objects.filter(user=user)
        .order_by("-created_at")
        .first()
    )
    if recent_otp:
        elapsed = (timezone.now() - recent_otp.created_at).total_seconds()
        if elapsed < cooldown_limit:
            remaining = int(cooldown_limit - elapsed)
            return (
                False,
                f"Please wait {remaining} second{'s' if remaining != 1 else ''} before requesting another code.",
                remaining,
            )

    # Check 15-minute rate limit: max 4 OTPs per user in 15 minutes
    window_start = timezone.now() - timedelta(minutes=15)
    recent_requests_count = PasswordResetOTP.objects.filter(
        user=user, created_at__gte=window_start
    ).count()
    if recent_requests_count >= 4:
        return (
            False,
            "Too many password reset requests in a short period. Please try again later.",
            None,
        )

    # Invalidate all prior unconsumed OTPs for this user
    user.password_reset_otps.filter(is_used=False).update(is_used=True)

    # Generate new OTP & store securely hashed
    raw_otp = generate_secure_otp()
    otp_hash = PasswordResetOTP.hash_otp(raw_otp)
    expires_at = timezone.now() + timedelta(minutes=expiry_minutes)

    ip_addr = get_client_ip(request)
    user_agent = request.META.get("HTTP_USER_AGENT", "")[:255] if request else ""

    otp_record = PasswordResetOTP.objects.create(
        user=user,
        otp_hash=otp_hash,
        expires_at=expires_at,
        max_attempts=max_attempts,
        ip_address=ip_addr,
        user_agent=user_agent,
    )

    # Render & send branded email
    context = {
        "user": user,
        "otp": raw_otp,
        "expiry_minutes": expiry_minutes,
        "system_name": "UIMS",
    }
    subject = "UIMS Password Reset Verification Code"
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "UIMS Security <no-reply@uims.ac.ke>")

    try:
        text_content = render_to_string("accounts/emails/password_reset_otp.txt", context)
        html_content = render_to_string("accounts/emails/password_reset_otp.html", context)

        msg = EmailMultiAlternatives(subject, text_content, from_email, [delivery_email])
        msg.attach_alternative(html_content, "text/html")
        msg.send()
    except Exception as exc:
        logger.exception("Failed to send password reset OTP email: %s", exc)

    if request:
        request.session[SESSION_EMAIL_KEY] = delivery_email

    return True, generic_success_msg, cooldown_limit


def verify_password_reset_otp(request, raw_otp: str) -> Tuple[bool, str, Optional[str]]:
    """
    Verifies the submitted 6-digit OTP for the active reset session.
    """
    target = request.session.get(SESSION_EMAIL_KEY, "").strip()
    if not target:
        return (
            False,
            "Your password reset session has expired. Please request a new code.",
            None,
        )

    user = find_user_by_identifier(target)
    if not user:
        return (
            False,
            "The verification code is invalid or has expired.",
            None,
        )

    otp_record = (
        PasswordResetOTP.objects.filter(user=user, is_used=False)
        .order_by("-created_at")
        .first()
    )

    if not otp_record or otp_record.is_expired:
        return (
            False,
            "The verification code has expired. Please request a new code.",
            None,
        )

    if not otp_record.verify_otp(raw_otp):
        if otp_record.attempts >= otp_record.max_attempts:
            return (
                False,
                "Maximum verification attempts exceeded. For your security, this code has been cancelled. Please request a new code.",
                None,
            )
        remaining = otp_record.max_attempts - otp_record.attempts
        return (
            False,
            f"Invalid verification code. {remaining} attempt{'s' if remaining != 1 else ''} remaining.",
            None,
        )

    # Successfully verified: consume OTP to prevent replay
    otp_record.consume()

    # Generate a cryptographically signed one-time reset token bound to this user and OTP ID
    signer = TimestampSigner(salt=RESET_SIGNER_SALT)
    token_payload = f"{user.pk}:{otp_record.pk}"
    signed_token = signer.sign(token_payload)

    # Persist in session for form stage transition
    request.session[SESSION_TOKEN_KEY] = signed_token

    return True, "Code verified successfully.", signed_token


def complete_password_reset(signed_token: str, new_password: str) -> Tuple[bool, str]:
    """
    Completes the password reset by validating the signed token and updating the user password.
    """
    signer = TimestampSigner(salt=RESET_SIGNER_SALT)
    expiry_seconds = getattr(settings, "PASSWORD_RESET_OTP_EXPIRY_MINUTES", 10) * 60

    try:
        token_payload = signer.unsign(signed_token, max_age=expiry_seconds)
    except SignatureExpired:
        return False, "Password reset session has expired. Please start over."
    except BadSignature:
        return False, "Invalid or tampered password reset token."

    try:
        user_id_str, otp_id_str = token_payload.split(":")
        user = User.objects.get(pk=int(user_id_str), is_active=True)
    except Exception:
        return False, "Unable to identify user account."

    # Invalidate all OTPs for this user
    user.password_reset_otps.filter(is_used=False).update(is_used=True)

    # Set new password using Django's password hasher
    user.set_password(new_password)
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password"])

    logger.info("Password successfully reset via OTP for user ID: %s", user.pk)
    return True, "Your password has been reset successfully. You can now log in with your new password."
