from django.urls import path

from . import views


app_name = "finance"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path(
        "reports/semester/",
        views.semester_report,
        name="semester_report",
    ),
    path("my-account/", views.student_account, name="student_account"),
    path("my-account/", views.student_account, name="my_account"),
    path(
        "students/<int:student_id>/",
        views.student_detail,
        name="student_detail",
    ),
    path(
        "students/<int:student_id>/payments/record/",
        views.record_payment,
        name="record_payment",
    ),
    path(
        "payments/<int:payment_id>/refund/",
        views.process_refund,
        name="process_refund",
    ),
    path(
        "payments/<int:payment_id>/receipt/",
        views.payment_receipt,
        name="payment_receipt",
    ),
    path(
        "mpesa/reconciliation/",
        views.mpesa_reconciliation,
        name="mpesa_reconciliation",
    ),
    path(
        "fee-schedules/create/",
        views.create_fee_schedule,
        name="create_fee_schedule",
    ),
]
