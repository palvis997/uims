import re
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

User = get_user_model()


class ForgotPasswordRequestForm(forms.Form):
    """Form to initiate password reset via university email, admission number, or username."""

    identifier = forms.CharField(
        label="University Email, Admission Number, or Staff ID",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g. mugo.23456@studentskyu.ac.ke or CT100/G/23456/26",
                "autocomplete": "username",
                "required": True,
                "autofocus": True,
            }
        ),
        error_messages={
            "required": "Please enter your university email address or student admission number.",
        },
    )

    def clean_identifier(self):
        return self.cleaned_data.get("identifier", "").strip()


class VerifyOTPForm(forms.Form):
    """Form to verify the six-digit OTP."""

    otp = forms.CharField(
        label="Verification Code",
        min_length=6,
        max_length=6,
        widget=forms.TextInput(
            attrs={
                "class": "form-control otp-input-single",
                "placeholder": "123456",
                "autocomplete": "one-time-code",
                "inputmode": "numeric",
                "pattern": "[0-9]{6}",
                "maxlength": "6",
                "required": True,
                "autofocus": True,
            }
        ),
        error_messages={
            "required": "Please enter the 6-digit verification code sent to your email.",
            "min_length": "The verification code must be exactly 6 digits.",
            "max_length": "The verification code must be exactly 6 digits.",
        },
    )

    def clean_otp(self):
        otp = self.cleaned_data.get("otp", "").strip()
        if not re.match(r"^\d{6}$", otp):
            raise ValidationError("Verification code must consist of exactly 6 digits.")
        return otp


class ResetPasswordForm(forms.Form):
    """Form for setting and confirming the new password."""

    new_password = forms.CharField(
        label="New Password",
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "placeholder": "Enter new secure password",
                "autocomplete": "new-password",
                "required": True,
                "autofocus": True,
            }
        ),
        error_messages={
            "required": "Please enter your new password.",
        },
    )
    confirm_password = forms.CharField(
        label="Confirm New Password",
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "placeholder": "Confirm new secure password",
                "autocomplete": "new-password",
                "required": True,
            }
        ),
        error_messages={
            "required": "Please confirm your new password.",
        },
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        new_password = cleaned_data.get("new_password")
        confirm_password = cleaned_data.get("confirm_password")

        if new_password and confirm_password:
            if new_password != confirm_password:
                self.add_error("confirm_password", "The two password fields do not match.")
            else:
                validate_password(new_password, user=self.user)

        return cleaned_data
