from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    path(
        "password-reset/",
        views.forgot_password_request,
        name="password_reset_request",
    ),
    path(
        "password-reset/verify/",
        views.forgot_password_verify,
        name="password_reset_verify",
    ),
    path(
        "password-reset/confirm/",
        views.forgot_password_confirm,
        name="password_reset_confirm",
    ),
]
