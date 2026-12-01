from django.contrib import admin

from .models import (
    FeeSchedule,
    MpesaOnlinePayment,
    StudentInvoice,
    StudentPayment,
    StudentRefund,
)


@admin.register(FeeSchedule)
class FeeScheduleAdmin(admin.ModelAdmin):
    list_display = (
        "programme",
        "academic_semester",
        "study_year",
        "amount",
        "created_by",
        "updated_at",
    )
    list_filter = (
        "academic_semester",
        "programme",
        "study_year",
    )
    search_fields = (
        "programme__code",
        "programme__name",
        "academic_semester__academic_year",
    )
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StudentInvoice)
class StudentInvoiceAdmin(admin.ModelAdmin):
    list_display = (
        "invoice_number",
        "student",
        "academic_semester",
        "study_year",
        "amount_due",
        "issued_at",
    )
    list_filter = ("academic_semester", "study_year")
    search_fields = (
        "invoice_number",
        "student__admission_number",
        "student__first_name",
        "student__last_name",
    )
    readonly_fields = (
        "invoice_number",
        "student",
        "fee_schedule",
        "academic_semester",
        "study_year",
        "amount_due",
        "issued_by",
        "issued_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StudentPayment)
class StudentPaymentAdmin(admin.ModelAdmin):
    list_display = (
        "reference",
        "student",
        "method",
        "amount",
        "paid_at",
        "recorded_by",
    )
    list_filter = ("method", "paid_at")
    search_fields = (
        "reference",
        "student__admission_number",
        "student__first_name",
        "student__last_name",
    )
    readonly_fields = (
        "student",
        "reference",
        "method",
        "amount",
        "paid_at",
        "recorded_by",
        "recorded_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StudentRefund)
class StudentRefundAdmin(admin.ModelAdmin):
    list_display = (
        "reference",
        "payment",
        "amount",
        "processed_at",
        "processed_by",
    )
    list_filter = ("processed_at",)
    search_fields = (
        "reference",
        "payment__reference",
        "payment__student__admission_number",
    )
    readonly_fields = (
        "payment",
        "reference",
        "amount",
        "processed_at",
        "processed_by",
        "recorded_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MpesaOnlinePayment)
class MpesaOnlinePaymentAdmin(admin.ModelAdmin):
    list_display = (
        "mpesa_receipt_number",
        "student",
        "payment_type",
        "amount",
        "phone_number",
        "status",
        "initiated_at",
        "completed_at",
    )
    list_filter = ("status", "payment_type", "initiated_at")
    search_fields = (
        "mpesa_receipt_number",
        "checkout_request_id",
        "merchant_request_id",
        "account_reference",
        "phone_number",
        "student__admission_number",
        "student__first_name",
        "student__last_name",
    )
    readonly_fields = (
        "transaction_id",
        "student",
        "payment_type",
        "invoice",
        "academic_semester",
        "bed_allocation",
        "phone_number",
        "amount",
        "account_reference",
        "transaction_desc",
        "merchant_request_id",
        "checkout_request_id",
        "status",
        "result_code",
        "result_desc",
        "mpesa_receipt_number",
        "student_payment",
        "raw_callback_payload",
        "initiated_at",
        "updated_at",
        "completed_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
