from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import PasswordResetOTP, User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ("University Information", {"fields": ("role", "must_change_password")}),
    )

    add_fieldsets = UserAdmin.add_fieldsets + (
        ("University Information", {"fields": ("role", "must_change_password")}),
    )

    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "role",
        "must_change_password",
        "is_active",
        "is_staff",
    )

    list_filter = ("role", "must_change_password", "is_active", "is_staff")
    search_fields = ("username", "email", "first_name", "last_name")


@admin.register(PasswordResetOTP)
class PasswordResetOTPAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "created_at",
        "expires_at",
        "attempts",
        "max_attempts",
        "is_used",
        "ip_address",
    )
    list_filter = ("is_used", "created_at")
    search_fields = ("user__username", "user__email", "ip_address")
    readonly_fields = (
        "user",
        "otp_hash",
        "created_at",
        "expires_at",
        "attempts",
        "max_attempts",
        "is_used",
        "ip_address",
        "user_agent",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
