
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from academics.models import Lecturer
from students.models import Student
from notifications.models import Notification
from notifications.services import notify_user

from .models import (
    Book,
    BookCopy,
    BookReservation,
    LibraryFine,
    LibraryFineTransaction,
    LibraryLoan,
    LibraryLoanAudit,
    LibraryPolicy,
)


RESERVATION_HOLD_DAYS = 2


def get_library_policy():
    try:
        policy, _ = LibraryPolicy.objects.get_or_create(pk=1)
    except IntegrityError:
        policy = LibraryPolicy.objects.get(pk=1)

    return policy


def _validate_borrower(user):
    if not user.is_active:
        raise ValidationError("This user account is inactive.")

    if user.role == "STUDENT":
        try:
            student = user.student_profile
        except Student.DoesNotExist as error:
            raise ValidationError(
                "No student profile is linked to this account."
            ) from error

        if student.status != student.Status.ACTIVE:
            raise ValidationError("Only active students may borrow books.")

        return

    if user.role == "LECTURER":
        try:
            lecturer = user.lecturer_profile
        except Lecturer.DoesNotExist as error:
            raise ValidationError(
                "No lecturer profile is linked to this account."
            ) from error

        if lecturer.employment_status != lecturer.EmploymentStatus.ACTIVE:
            raise ValidationError("Only active lecturers may borrow books.")

        return

    raise ValidationError("Only students and lecturers may borrow books.")


def _outstanding_fines(user):
    fines = LibraryFine.objects.filter(
        loan__borrower=user,
    ).prefetch_related("transactions")

    outstanding = Decimal("0.00")

    for fine in fines:
        transactions = sum(
            (entry.amount for entry in fine.transactions.all()),
            Decimal("0.00"),
        )

        outstanding += max(
            fine.amount_assessed - transactions,
            Decimal("0.00"),
        )

    return outstanding


def _allocate_waiting_reservations(book):
    """
    Allocate available copies to waiting borrowers in queue order.

    The caller must be inside transaction.atomic() and must
    hold a lock on the corresponding Book row.
    """

    available_copies = list(
        BookCopy.objects.select_for_update()
        .filter(
            book=book,
            status=BookCopy.Status.AVAILABLE,
        )
        .order_by("pk")
    )

    waiting_reservations = list(
        BookReservation.objects.select_for_update()
        .filter(
            book=book,
            status=BookReservation.Status.WAITING,
        )
        .select_related("borrower", "book")
        .order_by("created_at", "pk")
    )

    now = timezone.now()
    hold_expires_at = now + timedelta(days=RESERVATION_HOLD_DAYS)

    for copy, reservation in zip(
        available_copies,
        waiting_reservations,
    ):
        reservation.assigned_copy = copy
        reservation.status = BookReservation.Status.READY
        reservation.ready_at = now
        reservation.hold_expires_at = hold_expires_at

        reservation.full_clean()
        reservation.save(
            update_fields=[
                "assigned_copy",
                "status",
                "ready_at",
                "hold_expires_at",
            ]
        )

        copy.status = BookCopy.Status.RESERVED
        copy.save(update_fields=["status"])

        notify_user(
            recipient=reservation.borrower,
            event_type=Notification.EventType.LIBRARY,
            title="Library book ready for collection",
            message=(
                f"Your reservation for '{book.title}' is ready. "
                f"Please collect it within "
                f"{RESERVATION_HOLD_DAYS} days."
            ),
            target_url="/library/",
            dedupe_key=f"library-reservation-ready-{reservation.pk}",
        )


def _refresh_book_reservations(book_id):
    """
    Expire overdue collection holds and allocate available copies
    to the next waiting borrowers.

    The caller must be inside transaction.atomic().
    """

    book = Book.objects.select_for_update().get(pk=book_id)
    now = timezone.now()

    # Do not add select_related("assigned_copy") here.
    # assigned_copy is nullable, and PostgreSQL does not allow
    # FOR UPDATE on the nullable side of an outer join.
    expired_reservations = list(
        BookReservation.objects.select_for_update()
        .filter(
            book=book,
            status=BookReservation.Status.READY,
            hold_expires_at__lte=now,
        )
        .order_by("created_at", "pk")
    )

    for reservation in expired_reservations:
        if reservation.assigned_copy_id:
            copy = BookCopy.objects.select_for_update().get(
                pk=reservation.assigned_copy_id,
            )

            if copy.status == BookCopy.Status.RESERVED:
                copy.status = BookCopy.Status.AVAILABLE
                copy.save(update_fields=["status"])

        reservation.status = BookReservation.Status.EXPIRED
        reservation.save(update_fields=["status"])

        notify_user(
            recipient=reservation.borrower,
            event_type=Notification.EventType.LIBRARY,
            title="Library reservation expired",
            message=(
                f"Your collection period for '{book.title}' has expired."
            ),
            target_url="/library/",
            dedupe_key=f"library-reservation-expired-{reservation.pk}",
        )

    _allocate_waiting_reservations(book)

    return book


def reserve_book(*, book_id, borrower):
    """
    Create a reservation for a book with no immediately available copies.
    """

    User = get_user_model()

    with transaction.atomic():
        locked_borrower = User.objects.select_for_update().get(
            pk=borrower.pk,
        )

        _validate_borrower(locked_borrower)

        book = Book.objects.select_for_update().filter(
            pk=book_id,
            is_active=True,
        ).first()

        if book is None:
            raise ValidationError(
                "This book does not exist or is inactive."
            )

        _refresh_book_reservations(book.pk)

        existing = BookReservation.objects.filter(
            book=book,
            borrower=locked_borrower,
            status__in=[
                BookReservation.Status.WAITING,
                BookReservation.Status.READY,
            ],
        ).exists()

        if existing:
            raise ValidationError(
                "You already have an active reservation for this book."
            )

        if BookCopy.objects.filter(
            book=book,
            status=BookCopy.Status.AVAILABLE,
        ).exists():
            raise ValidationError(
                "A copy is available. Please borrow it instead "
                "of creating a reservation."
            )

        reservation = BookReservation(
            book=book,
            borrower=locked_borrower,
            status=BookReservation.Status.WAITING,
        )

        reservation.full_clean()
        reservation.save()

        return reservation


def cancel_reservation(*, reservation_id, borrower):
    """
    Allow a borrower to cancel their own waiting or ready reservation.
    """

    with transaction.atomic():
        reservation_info = BookReservation.objects.filter(
            pk=reservation_id,
        ).values("book_id").first()

        if reservation_info is None:
            raise ValidationError("Reservation not found.")

        book = Book.objects.select_for_update().get(
            pk=reservation_info["book_id"],
        )

        reservation = BookReservation.objects.select_for_update().get(
            pk=reservation_id,
        )

        if reservation.borrower_id != borrower.pk:
            raise ValidationError(
                "You can only cancel your own reservations."
            )

        if reservation.status not in [
            BookReservation.Status.WAITING,
            BookReservation.Status.READY,
        ]:
            raise ValidationError(
                "This reservation can no longer be cancelled."
            )

        if reservation.status == BookReservation.Status.READY:
            if reservation.assigned_copy_id:
                copy = BookCopy.objects.select_for_update().get(
                    pk=reservation.assigned_copy_id,
                )

                if copy.status == BookCopy.Status.RESERVED:
                    copy.status = BookCopy.Status.AVAILABLE
                    copy.save(update_fields=["status"])

        reservation.status = BookReservation.Status.CANCELLED
        reservation.save(update_fields=["status"])

        _refresh_book_reservations(book.pk)

        return reservation


def checkout_copy(*, borrower, barcode, checked_out_by):
    User = get_user_model()

    with transaction.atomic():
        locked_borrower = User.objects.select_for_update().get(
            pk=borrower.pk,
        )

        _validate_borrower(locked_borrower)

        policy = get_library_policy()
        policy = LibraryPolicy.objects.select_for_update().get(pk=policy.pk)

        if _outstanding_fines(locked_borrower) > 0:
            raise ValidationError(
                "Outstanding library fines must be paid or waived "
                "before another checkout."
            )

        active_loans = LibraryLoan.objects.filter(
            borrower=locked_borrower,
            returned_at__isnull=True,
        ).count()

        if active_loans >= policy.maximum_active_loans:
            raise ValidationError(
                "The borrower has reached the active loan limit."
            )

        try:
            copy_info = BookCopy.objects.select_related("book").get(
                barcode=barcode.strip(),
            )
        except BookCopy.DoesNotExist as error:
            raise ValidationError(
                "No library copy has that barcode."
            ) from error

        _refresh_book_reservations(copy_info.book_id)

        copy = BookCopy.objects.select_for_update().select_related(
            "book",
        ).get(pk=copy_info.pk)

        if not copy.book.is_active:
            raise ValidationError(
                "This book is not available for borrowing."
            )

        reservation = None

        if copy.status == BookCopy.Status.RESERVED:
            reservation = BookReservation.objects.filter(
                assigned_copy=copy,
                status=BookReservation.Status.READY,
            ).first()

            if reservation is None:
                raise ValidationError(
                    "This copy is reserved and cannot be checked out."
                )

            if (
                reservation.hold_expires_at is None
                or reservation.hold_expires_at <= timezone.now()
            ):
                raise ValidationError(
                    "This reservation has expired. Refresh the reservation "
                    "queue before checking out this copy."
                )

            if reservation.borrower_id != locked_borrower.pk:
                raise ValidationError(
                    "This copy is reserved for another borrower."
                )

        elif copy.status != BookCopy.Status.AVAILABLE:
            raise ValidationError(
                "This copy is not currently available."
            )

        today = timezone.localdate()

        loan = LibraryLoan(
            copy=copy,
            borrower=locked_borrower,
            checked_out_by=checked_out_by,
            checked_out_at=timezone.now(),
            due_date=today + timedelta(days=policy.loan_period_days),
            loan_period_days=policy.loan_period_days,
            overdue_fine_per_day=policy.overdue_fine_per_day,
        )

        loan.full_clean()
        loan.save()

        LibraryLoanAudit.objects.create(
            loan=loan,
            action=LibraryLoanAudit.Action.CHECKED_OUT,
            performed_by=checked_out_by,
            new_due_date=loan.due_date,
        )

        if reservation is not None:
            reservation.status = BookReservation.Status.FULFILLED
            reservation.save(update_fields=["status"])

        copy.status = BookCopy.Status.ON_LOAN
        copy.save(update_fields=["status"])

        return loan


def renew_loan(*, loan_id, borrower=None, performed_by):
    with transaction.atomic():
        loan = LibraryLoan.objects.select_for_update().select_related(
            "borrower",
        ).get(pk=loan_id)

        if borrower is not None:
            if loan.borrower_id != borrower.pk:
                raise ValidationError("You can only renew your own loans.")

            locked_borrower = get_user_model().objects.select_for_update().get(
                pk=loan.borrower_id,
            )
            _validate_borrower(locked_borrower)

        if loan.returned_at is not None:
            raise ValidationError("A returned loan cannot be renewed.")

        if timezone.localdate() > loan.due_date:
            raise ValidationError(
                "Overdue copies must be returned and the fine settled "
                "before borrowing again."
            )

        policy = get_library_policy()
        policy = LibraryPolicy.objects.select_for_update().get(pk=policy.pk)

        if loan.renewed_count >= policy.maximum_renewals:
            raise ValidationError(
                "The maximum number of renewals was reached."
            )

        if _outstanding_fines(loan.borrower) > 0:
            raise ValidationError(
                "Outstanding library fines must be paid or waived "
                "before renewing."
            )

        previous_due_date = loan.due_date
        loan.due_date += timedelta(days=loan.loan_period_days)
        loan.renewed_count += 1

        loan.save(update_fields=["due_date", "renewed_count"])

        LibraryLoanAudit.objects.create(
            loan=loan,
            action=LibraryLoanAudit.Action.RENEWED,
            performed_by=performed_by,
            previous_due_date=previous_due_date,
            new_due_date=loan.due_date,
        )

        return loan


def return_loan(*, loan_id, returned_by):
    with transaction.atomic():
        loan = LibraryLoan.objects.select_for_update().select_related(
            "copy",
        ).get(pk=loan_id)

        if loan.returned_at is not None:
            raise ValidationError("This copy has already been returned.")

        book = Book.objects.select_for_update().get(
            pk=loan.copy.book_id,
        )

        copy = BookCopy.objects.select_for_update().get(
            pk=loan.copy_id,
        )

        returned_at = timezone.now()

        overdue_days = max(
            (timezone.localdate() - loan.due_date).days,
            0,
        )

        loan.returned_at = returned_at
        loan.save(update_fields=["returned_at"])

        LibraryLoanAudit.objects.create(
            loan=loan,
            action=LibraryLoanAudit.Action.RETURNED,
            performed_by=returned_by,
            previous_due_date=loan.due_date,
        )

        copy.status = BookCopy.Status.AVAILABLE
        copy.save(update_fields=["status"])

        if overdue_days:
            fine = LibraryFine(
                loan=loan,
                amount_assessed=(
                    loan.overdue_fine_per_day * overdue_days
                ),
            )

            fine.full_clean()
            fine.save()
        else:
            fine = None

        # Allocate the returned copy to the next waiting borrower.
        _refresh_book_reservations(book.pk)

        return loan, fine


def record_fine_transaction(
    *,
    fine_id,
    transaction_type,
    amount,
    recorded_by,
    reference="",
):
    if transaction_type not in LibraryFineTransaction.Type.values:
        raise ValidationError(
            "Choose a valid fine transaction type."
        )

    if not isinstance(amount, Decimal) or not amount.is_finite():
        raise ValidationError("Enter a valid monetary amount.")

    with transaction.atomic():
        fine = LibraryFine.objects.select_for_update().get(pk=fine_id)

        transactions_total = fine.transactions.aggregate(
            total=Sum("amount"),
        )["total"] or Decimal("0.00")

        outstanding = fine.amount_assessed - transactions_total

        if amount <= 0:
            raise ValidationError(
                "The amount must be greater than zero."
            )

        if amount > outstanding:
            raise ValidationError(
                "The payment or waiver cannot exceed the outstanding fine."
            )

        entry = LibraryFineTransaction(
            fine=fine,
            transaction_type=transaction_type,
            amount=amount,
            reference=reference,
            recorded_by=recorded_by,
        )

        entry.full_clean()
        entry.save()

        return entry