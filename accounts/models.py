import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "System Administrator"
        STUDENT = "STUDENT", "Student"
        LECTURER = "LECTURER", "Lecturer"
        REGISTRAR = "REGISTRAR", "Registrar"
        FINANCE = "FINANCE", "Finance Officer"
        LIBRARIAN = "LIBRARIAN", "Librarian"
        ACCOMMODATION = "ACCOMMODATION", "Accommodation Officer"
        AUDITOR = "AUDITOR", "Auditor"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.STUDENT,
    )

    must_change_password = models.BooleanField(
        default=False,
        help_text="Require the user to change their password at next login.",
    )

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"


class PasswordResetOTP(models.Model):
    """
    Cryptographically secure, single-use, time-limited OTP for password recovery.
    Stores only the SHA-256 hash of the 6-digit code at rest (never plaintext).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="password_reset_otps",
    )
    otp_hash = models.CharField(
        max_length=64,
        help_text="SHA-256 hash of the 6-digit verification code.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )
    expires_at = models.DateTimeField(
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(
        default=0,
        help_text="Number of failed verification attempts.",
    )
    max_attempts = models.PositiveSmallIntegerField(
        default=5,
        help_text="Maximum allowed incorrect attempts before permanent invalidation.",
    )
    is_used = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Whether this OTP has already been consumed or invalidated.",
    )
    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
        help_text="IP address from which the reset request originated.",
    )
    user_agent = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="User agent string of the requester.",
    )

    class Meta:
        verbose_name = "Password Reset OTP"
        verbose_name_plural = "Password Reset OTPs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_used", "expires_at"]),
        ]

    def __str__(self):
        status = "Used" if self.is_used else ("Expired" if self.is_expired else "Active")
        return f"OTP for {self.user.username} ({status})"

    @staticmethod
    def hash_otp(raw_otp: str) -> str:
        """Computes deterministic SHA-256 hash for constant-time lookup/verification."""
        return hashlib.sha256(str(raw_otp).strip().encode("utf-8")).hexdigest()

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_valid(self) -> bool:
        return not self.is_used and not self.is_expired and self.attempts < self.max_attempts

    def verify_otp(self, raw_otp: str) -> bool:
        """
        Constant-time verification of submitted OTP.
        If incorrect, increments attempts counter and auto-invalidates upon reaching max_attempts.
        """
        if not self.is_valid:
            return False

        expected_hash = self.otp_hash
        submitted_hash = self.hash_otp(raw_otp)

        if secrets.compare_digest(expected_hash, submitted_hash):
            return True

        self.attempts += 1
        if self.attempts >= self.max_attempts:
            self.is_used = True  # Permanently invalidate
        self.save(update_fields=["attempts", "is_used"])
        return False

    def consume(self) -> None:
        """Marks the OTP as used so it can never be replayed."""
        self.is_used = True
        self.save(update_fields=["is_used"])
