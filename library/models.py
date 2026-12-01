
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class LibraryPolicy(models.Model):
    loan_period_days = models.PositiveSmallIntegerField(default=14)
    maximum_active_loans = models.PositiveSmallIntegerField(default=1)
    maximum_renewals = models.PositiveSmallIntegerField(default=3)
    overdue_fine_per_day = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal("100.00"),
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "library policies"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(loan_period_days__gte=1),
                name="library_loan_period_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(maximum_active_loans__gte=1),
                name="library_active_loan_limit_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(overdue_fine_per_day__gte=0),
                name="library_fine_rate_nonnegative",
            ),
        ]

    def clean(self):
        super().clean()
        if self.loan_period_days is None or self.loan_period_days < 1:
            raise ValidationError(
                {"loan_period_days": "Loan periods must be at least one day."}
            )
        if (
            self.maximum_active_loans is None
            or self.maximum_active_loans < 1
        ):
            raise ValidationError(
                {"maximum_active_loans": "The loan limit must be at least one."}
            )
        if (
            self.overdue_fine_per_day is None
            or self.overdue_fine_per_day < 0
        ):
            raise ValidationError(
                {"overdue_fine_per_day": "The fine rate cannot be negative."}
            )

    def save(self, *args, **kwargs):
        self.pk = 1
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("The library policy cannot be deleted.")

    def __str__(self):
        return "Library circulation policy"


class BookCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "book categories"

    def __str__(self):
        return self.name


class Book(models.Model):
    title = models.CharField(max_length=255)
    authors = models.CharField(max_length=255)
    isbn = models.CharField(max_length=20, blank=True, null=True, unique=True)
    category = models.ForeignKey(
        BookCategory,
        on_delete=models.PROTECT,
        related_name="books",
    )
    publisher = models.CharField(max_length=255, blank=True)
    publication_year = models.PositiveSmallIntegerField(null=True, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "authors"]

    def __str__(self):
        return f"{self.title} - {self.authors}"

    def save(self, *args, **kwargs):
        if self.isbn == "":
            self.isbn = None
        super().save(*args, **kwargs)


class BookCopy(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Available"
        RESERVED = "RESERVED", "Reserved"
        ON_LOAN = "ON_LOAN", "On loan"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    book = models.ForeignKey(
        Book,
        on_delete=models.PROTECT,
        related_name="copies",
    )
    barcode = models.CharField(max_length=50, unique=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["book__title", "barcode"]

    def clean(self):
        super().clean()
        if self.barcode and any(
            not 32 <= ord(character) <= 126
            for character in self.barcode
        ):
            raise ValidationError(
                {
                    "barcode": (
                        "Use printable ASCII characters so scanners and "
                        "Code 128 labels can read the barcode."
                    )
                }
            )

    def __str__(self):
        return f"{self.barcode} - {self.book.title}"


class LibraryLoan(models.Model):
    copy = models.ForeignKey(
        BookCopy,
        on_delete=models.PROTECT,
        related_name="loans",
    )
    borrower = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="library_loans",
    )
    checked_out_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="library_loans_checked_out",
    )
    checked_out_at = models.DateTimeField(default=timezone.now)
    due_date = models.DateField()
    returned_at = models.DateTimeField(null=True, blank=True)
    renewed_count = models.PositiveSmallIntegerField(default=0)
    loan_period_days = models.PositiveSmallIntegerField(default=14)
    overdue_fine_per_day = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal("100.00"),
    )

    class Meta:
        ordering = ["-checked_out_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["copy"],
                condition=models.Q(returned_at__isnull=True),
                name="unique_open_loan_per_copy",
            ),
            models.CheckConstraint(
                condition=models.Q(loan_period_days__gte=1),
                name="library_loan_snapshot_period_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(overdue_fine_per_day__gte=0),
                name="library_loan_snapshot_fine_nonnegative",
            ),
        ]
        indexes = [
            models.Index(fields=["borrower", "returned_at"]),
            models.Index(fields=["due_date", "returned_at"]),
        ]

    @property
    def overdue_days(self):
        effective_date = (
            timezone.localtime(self.returned_at).date()
            if self.returned_at
            else timezone.localdate()
        )
        return max((effective_date - self.due_date).days, 0)

    @property
    def estimated_overdue_fine(self):
        return self.overdue_fine_per_day * self.overdue_days

    @property
    def fine_balance(self):
        fine = getattr(self, "fine", None)
        if fine is None:
            return self.estimated_overdue_fine

        transactions_total = sum(
            (entry.amount for entry in fine.transactions.all()),
            Decimal("0.00"),
        )
        return max(
            fine.amount_assessed - transactions_total,
            Decimal("0.00"),
        )

    def __str__(self):
        return f"{self.borrower} - {self.copy} (due {self.due_date})"


class LibraryFine(models.Model):
    loan = models.OneToOneField(
        LibraryLoan,
        on_delete=models.PROTECT,
        related_name="fine",
    )
    amount_assessed = models.DecimalField(max_digits=10, decimal_places=2)
    assessed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_assessed__gt=0),
                name="library_fine_amount_positive",
            ),
        ]

    def __str__(self):
        return f"{self.loan} - KES {self.amount_assessed}"


class LibraryFineTransaction(models.Model):
    class Type(models.TextChoices):
        PAYMENT = "PAYMENT", "Payment"
        WAIVER = "WAIVER", "Waiver"

    fine = models.ForeignKey(
        LibraryFine,
        on_delete=models.PROTECT,
        related_name="transactions",
    )
    transaction_type = models.CharField(max_length=10, choices=Type.choices)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reference = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="library_fine_transactions",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="library_fine_transaction_amount_positive",
            ),
        ]

    def __str__(self):
        return f"{self.get_transaction_type_display()} - KES {self.amount}"


class LibraryLoanAudit(models.Model):
    class Action(models.TextChoices):
        CHECKED_OUT = "CHECKED_OUT", "Checked out"
        RENEWED = "RENEWED", "Renewed"
        RETURNED = "RETURNED", "Returned"

    loan = models.ForeignKey(
        LibraryLoan,
        on_delete=models.PROTECT,
        related_name="audit_events",
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="library_loan_audit_events",
    )
    previous_due_date = models.DateField(null=True, blank=True)
    new_due_date = models.DateField(null=True, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["recorded_at", "pk"]

    def __str__(self):
        return f"{self.get_action_display()} - {self.loan}"


class BookReservation(models.Model):
    class Status(models.TextChoices):
        WAITING = "WAITING", "Waiting"
        READY = "READY", "Ready for collection"
        FULFILLED = "FULFILLED", "Fulfilled"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    book = models.ForeignKey(
        Book,
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    borrower = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="library_reservations",
    )
    assigned_copy = models.ForeignKey(
        BookCopy,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reservations",
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.WAITING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    hold_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["book", "borrower"],
                condition=models.Q(
                    status__in=["WAITING", "READY"],
                ),
                name="uniq_active_book_reservation",
            ),
        ]
        indexes = [
            models.Index(
                fields=["book", "status", "created_at"],
                name="library_res_queue_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if self.assigned_copy_id and self.book_id:
            if self.assigned_copy.book_id != self.book_id:
                raise ValidationError(
                    "The reserved copy must belong to the reserved book."
                )

        if self.status == self.Status.READY:
            if not self.assigned_copy_id:
                raise ValidationError(
                    "A ready reservation must have an assigned copy."
                )
            if not self.hold_expires_at:
                raise ValidationError(
                    "A ready reservation must have a hold expiry time."
                )

    def __str__(self):
        return (
            f"{self.book.title} - {self.borrower} "
            f"({self.get_status_display()})"
        )
