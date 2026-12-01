import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class FeeSchedule(models.Model):
    programme = models.ForeignKey(
        "academics.Programme",
        on_delete=models.PROTECT,
        related_name="fee_schedules",
    )
    academic_semester = models.ForeignKey(
        "academics.AcademicSemester",
        on_delete=models.PROTECT,
        related_name="fee_schedules",
    )
    study_year = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="fee_schedules_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [
            "academic_semester__start_date",
            "programme__code",
            "study_year",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["programme", "academic_semester", "study_year"],
                name="unique_programme_semester_year_fee",
            ),
            models.CheckConstraint(
                condition=models.Q(study_year__gte=1),
                name="fee_schedule_study_year_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="fee_schedule_amount_positive",
            ),
        ]

    def clean(self):
        super().clean()

        if self.amount is not None and self.amount <= 0:
            raise ValidationError(
                {"amount": "Semester fees must be greater than zero."}
            )

        if (
            self.programme_id
            and self.study_year
            and self.study_year > self.programme.duration_years
        ):
            raise ValidationError(
                {"study_year": "Study year exceeds the programme duration."}
            )

        if self.pk and self.invoices.exists():
            original = FeeSchedule.objects.get(pk=self.pk)
            protected_fields = (
                "programme_id",
                "academic_semester_id",
                "study_year",
                "amount",
            )
            if any(
                getattr(original, field) != getattr(self, field)
                for field in protected_fields
            ):
                raise ValidationError(
                    "A fee schedule used by an invoice cannot be changed."
                )

    def __str__(self):
        return (
            f"{self.programme.code} - "
            f"{self.academic_semester} - "
            f"Year {self.study_year} - KES {self.amount}"
        )


class StudentInvoice(models.Model):
    invoice_number = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )
    student = models.ForeignKey(
        "students.Student",
        on_delete=models.PROTECT,
        related_name="fee_invoices",
    )
    fee_schedule = models.ForeignKey(
        FeeSchedule,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    academic_semester = models.ForeignKey(
        "academics.AcademicSemester",
        on_delete=models.PROTECT,
        related_name="student_invoices",
    )
    study_year = models.PositiveSmallIntegerField()
    amount_due = models.DecimalField(max_digits=12, decimal_places=2)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_invoices_issued",
    )
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_at", "invoice_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "academic_semester"],
                name="unique_student_semester_invoice",
            ),
            models.CheckConstraint(
                condition=models.Q(amount_due__gt=0),
                name="student_invoice_amount_positive",
            ),
        ]

    def clean(self):
        super().clean()

        if not self.student_id or not self.fee_schedule_id:
            return

        if (
            self.student.programme_id != self.fee_schedule.programme_id
            or self.academic_semester_id
            != self.fee_schedule.academic_semester_id
            or self.study_year != self.fee_schedule.study_year
            or self.amount_due != self.fee_schedule.amount
        ):
            raise ValidationError(
                "The invoice, student, and fee schedule must have "
                "matching programme and semester details."
            )

    def __str__(self):
        return f"{self.invoice_number} - {self.student.admission_number}"


class StudentPayment(models.Model):
    class Method(models.TextChoices):
        MPESA = "MPESA", "M-Pesa"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank transfer"
        CASH = "CASH", "Cash"
        CARD = "CARD", "Card"
        OTHER = "OTHER", "Other"

    student = models.ForeignKey(
        "students.Student",
        on_delete=models.PROTECT,
        related_name="payments",
    )
    reference = models.CharField(max_length=100, unique=True)
    method = models.CharField(
        max_length=20,
        choices=Method.choices,
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    paid_at = models.DateTimeField(default=timezone.now)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_payments_recorded",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="student_payment_amount_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["student", "paid_at"]),
        ]

    def clean(self):
        super().clean()
        if self.amount is not None and self.amount <= 0:
            raise ValidationError(
                {"amount": "Payment amount must be greater than zero."}
            )

    def __str__(self):
        return f"{self.reference} - KES {self.amount}"


class StudentRefund(models.Model):
    payment = models.ForeignKey(
        StudentPayment,
        on_delete=models.PROTECT,
        related_name="refunds",
    )
    reference = models.CharField(max_length=100, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    processed_at = models.DateTimeField(default=timezone.now)
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_refunds_processed",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-processed_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="student_refund_amount_positive",
            ),
        ]

    @property
    def student(self):
        return self.payment.student

    def clean(self):
        super().clean()
        if self.amount is None or self.amount <= 0:
            raise ValidationError(
                {"amount": "Refund amount must be greater than zero."}
            )

        if not self.payment_id:
            return

        existing_refunds = StudentRefund.objects.filter(
            payment_id=self.payment_id,
        )
        if self.pk:
            existing_refunds = existing_refunds.exclude(pk=self.pk)
        refunded_amount = existing_refunds.aggregate(
            total=Sum("amount"),
        )["total"] or 0
        if refunded_amount + self.amount > self.payment.amount:
            raise ValidationError(
                {"amount": "Refunds cannot exceed the original payment."}
            )

    def __str__(self):
        return f"{self.reference} - KES {self.amount}"


class MpesaOnlinePayment(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESS = "SUCCESS", "Success"
        FAILED = "FAILED", "Failed"
        CANCELLED = "CANCELLED", "Cancelled by User"
        TIMEOUT = "TIMEOUT", "Timed Out"

    class PaymentType(models.TextChoices):
        TUITION = "TUITION", "Tuition Fees"
        ACCOMMODATION = "ACCOMMODATION", "Accommodation Fees"

    transaction_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )
    student = models.ForeignKey(
        "students.Student",
        on_delete=models.PROTECT,
        related_name="mpesa_online_payments",
    )
    payment_type = models.CharField(
        max_length=20,
        choices=PaymentType.choices,
        default=PaymentType.TUITION,
    )
    invoice = models.ForeignKey(
        StudentInvoice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mpesa_online_payments",
    )
    academic_semester = models.ForeignKey(
        "academics.AcademicSemester",
        on_delete=models.PROTECT,
        related_name="mpesa_online_payments",
        null=True,
        blank=True,
    )
    bed_allocation = models.ForeignKey(
        "accommodation.BedAllocation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mpesa_online_payments",
    )
    phone_number = models.CharField(
        max_length=15,
        help_text="Normalized format: 2547XXXXXXXX or 2541XXXXXXXX",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
    )
    account_reference = models.CharField(
        max_length=50,
        help_text="Student admission number or billing reference.",
    )
    transaction_desc = models.CharField(
        max_length=100,
        default="Tuition/Accommodation Fee Payment",
    )
    merchant_request_id = models.CharField(
        max_length=100,
        blank=True,
        db_index=True,
    )
    checkout_request_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    result_code = models.IntegerField(null=True, blank=True)
    result_desc = models.CharField(max_length=500, blank=True)
    mpesa_receipt_number = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
    )
    student_payment = models.OneToOneField(
        StudentPayment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mpesa_online_payment",
    )
    raw_callback_payload = models.JSONField(
        null=True,
        blank=True,
        help_text="Full raw JSON response received from Safaricom Daraja callback.",
    )
    initiated_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-initiated_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="mpesa_online_payment_amount_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["student", "status"]),
            models.Index(fields=["checkout_request_id"]),
            models.Index(fields=["merchant_request_id"]),
            models.Index(fields=["mpesa_receipt_number"]),
        ]

    def clean(self):
        super().clean()
        if self.amount is not None and self.amount <= 0:
            raise ValidationError(
                {"amount": "Payment amount must be greater than zero."}
            )

    def __str__(self):
        ref = self.mpesa_receipt_number or self.checkout_request_id or str(self.transaction_id)[:8]
        return f"M-Pesa {ref} - {self.student.admission_number} - KES {self.amount} ({self.get_status_display()})"
