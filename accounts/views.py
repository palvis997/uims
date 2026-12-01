from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.core.exceptions import PermissionDenied
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.csrf import csrf_protect

from .forms import (
    ForgotPasswordRequestForm,
    ResetPasswordForm,
    VerifyOTPForm,
)
from .services import (
    RESET_SIGNER_SALT,
    SESSION_EMAIL_KEY,
    SESSION_TOKEN_KEY,
    complete_password_reset,
    send_password_reset_otp,
    verify_password_reset_otp,
)

User = get_user_model()


@login_required
def dashboard_redirect(request):

    user = request.user

    if user.is_superuser or (user.role == "ADMIN" and user.is_staff):
        return redirect("administrator_workspace")

    # Student dashboard
    if user.role == "STUDENT":
        return redirect("students:dashboard")

    # Lecturer dashboard
    if user.role == "LECTURER":
        return redirect("academics:lecturer_dashboard")

    # Finance dashboard
    if user.role == "FINANCE":
        return redirect("finance:dashboard")

    # Library workspace
    if user.role == "LIBRARIAN":
        return redirect("library:index")

    if user.role == "ACCOMMODATION" and user.is_staff:
        return redirect("admin:index")

    # Other staff dashboards
    return render(
        request,
        "accounts/dashboard.html",
        {
            "user": user,
            "role": user.get_role_display(),
        },
    )


@login_required
def administrator_workspace(request):
    user = request.user
    if not user.is_active or not (
        user.is_superuser
        or (user.is_staff and user.role == "ADMIN")
    ):
        raise PermissionDenied(
            "Only active administrator staff can access this workspace."
        )

    return render(request, "accounts/administrator_workspace.html")


class MandatoryPasswordChangeView(PasswordChangeView):

    template_name = "registration/password_change_form.html"

    success_url = reverse_lazy("dashboard_redirect")

    def form_valid(self, form):

        response = super().form_valid(form)

        self.request.user.must_change_password = False

        self.request.user.save(
            update_fields=["must_change_password"]
        )

        return response


def _mask_email(email: str) -> str:
    """Masks an email for user reassurance without leaking full characters (e.g. j***e@university.ac.ke)."""
    if not email or "@" not in email:
        return email
    local_part, domain = email.split("@", 1)
    if len(local_part) <= 2:
        masked_local = local_part[0] + "***"
    else:
        masked_local = local_part[0] + "***" + local_part[-1]
    return f"{masked_local}@{domain}"


@csrf_protect
def forgot_password_request(request):
    """
    Step 1: User enters their registered email address.
    Generates and emails a 6-digit OTP, then redirects to OTP verification.
    """
    if request.user.is_authenticated:
        return redirect("dashboard_redirect")

    if request.method == "POST":
        form = ForgotPasswordRequestForm(request.POST)
        if form.is_valid():
            identifier = form.cleaned_data.get("identifier") or form.cleaned_data.get("email")
            success, msg, cooldown = send_password_reset_otp(identifier, request=request)
            if success:
                messages.info(request, msg)
                return redirect("accounts:password_reset_verify")
            else:
                messages.error(request, msg)
    else:
        form = ForgotPasswordRequestForm()

    return render(
        request,
        "accounts/password_reset_request.html",
        {
            "form": form,
            "title": "Forgot Password - UIMS",
        },
    )


@csrf_protect
def forgot_password_verify(request):
    """
    Step 2: User enters the 6-digit OTP received via email.
    Supports resend with a live countdown timer and anti-brute-force lockout.
    """
    if request.user.is_authenticated:
        return redirect("dashboard_redirect")

    email = request.session.get(SESSION_EMAIL_KEY, "").strip()
    if not email:
        messages.warning(
            request,
            "Your password reset session has expired. Please enter your email address again.",
        )
        return redirect("accounts:password_reset_request")

    masked_email = _mask_email(email)
    cooldown_seconds = getattr(settings, "PASSWORD_RESET_RESEND_COOLDOWN_SECONDS", 60)

    if request.method == "POST":
        action = request.POST.get("action", "verify")

        # Handle Resend Request
        if action == "resend":
            success, msg, remaining = send_password_reset_otp(email, request=request)
            if success:
                messages.success(request, "A new 6-digit verification code has been dispatched to your email.")
            else:
                messages.error(request, msg)
            return render(
                request,
                "accounts/password_reset_verify.html",
                {
                    "form": VerifyOTPForm(),
                    "masked_email": masked_email,
                    "cooldown_seconds": remaining or cooldown_seconds,
                    "title": "Verify Code - UIMS",
                },
            )

        # Handle Verification
        form = VerifyOTPForm(request.POST)
        if form.is_valid():
            raw_otp = form.cleaned_data["otp"]
            success, msg, signed_token = verify_password_reset_otp(request, raw_otp)
            if success:
                messages.success(request, "Verification code confirmed. Please set your new password.")
                return redirect("accounts:password_reset_confirm")
            else:
                messages.error(request, msg)
    else:
        form = VerifyOTPForm()

    return render(
        request,
        "accounts/password_reset_verify.html",
        {
            "form": form,
            "masked_email": masked_email,
            "cooldown_seconds": cooldown_seconds,
            "title": "Verify Code - UIMS",
        },
    )


@csrf_protect
def forgot_password_confirm(request):
    """
    Step 3: User sets and confirms their new secure password.
    Requires a valid cryptographically signed session token from step 2.
    """
    if request.user.is_authenticated:
        return redirect("dashboard_redirect")

    signed_token = request.session.get(SESSION_TOKEN_KEY)
    if not signed_token:
        messages.error(
            request,
            "Unauthorized password reset attempt or session expired. Please start over.",
        )
        return redirect("accounts:password_reset_request")

    # Peek token to get user context for validators
    signer = TimestampSigner(salt=RESET_SIGNER_SALT)
    expiry_seconds = getattr(settings, "PASSWORD_RESET_OTP_EXPIRY_MINUTES", 10) * 60
    target_user = None

    try:
        token_payload = signer.unsign(signed_token, max_age=expiry_seconds)
        user_id_str, _ = token_payload.split(":")
        target_user = User.objects.get(pk=int(user_id_str), is_active=True)
    except (SignatureExpired, BadSignature, Exception):
        messages.error(request, "Password reset session has expired. Please request a new code.")
        return redirect("accounts:password_reset_request")

    if request.method == "POST":
        form = ResetPasswordForm(request.POST, user=target_user)
        if form.is_valid():
            new_password = form.cleaned_data["new_password"]
            success, msg = complete_password_reset(signed_token, new_password)
            if success:
                # Cleanup session variables
                request.session.pop(SESSION_EMAIL_KEY, None)
                request.session.pop(SESSION_TOKEN_KEY, None)
                messages.success(request, msg)
                return redirect("login")
            else:
                messages.error(request, msg)
    else:
        form = ResetPasswordForm(user=target_user)

    return render(
        request,
        "accounts/password_reset_confirm.html",
        {
            "form": form,
            "target_username": target_user.username,
            "title": "Set New Password - UIMS",
        },
    )
