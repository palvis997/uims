from django.urls import path

from . import api


urlpatterns = [
    path(
        "students/me/finance/",
        api.student_finance_account,
        name="student-finance",
    ),
    path(
        "finance/mpesa/stk-push/",
        api.mpesa_stk_push_initiate,
        name="mpesa-stk-push",
    ),
    path(
        "finance/mpesa/callback/",
        api.mpesa_stk_callback,
        name="mpesa-callback",
    ),
    path(
        "finance/mpesa/status/<str:checkout_request_id>/",
        api.mpesa_payment_status,
        name="mpesa-status",
    ),
]
