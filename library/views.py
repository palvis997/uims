import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, F, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from academics.models import Lecturer
from students.models import Student

from .barcodes import barcode_data_uri, copy_qr_data_uri
from .forms import (
    BookCategoryForm,
    BookCopyForm,
    BookForm,
    CheckoutForm,
    FineTransactionForm,
    LibraryPolicyForm,
)
from .models import (
    Book,
    BookCategory,
    BookCopy,
    BookReservation,
    LibraryFine,
    LibraryFineTransaction,
    LibraryLoan,
    LibraryLoanAudit,
    LibraryPolicy,
)
from .services import (
    cancel_reservation as cancel_reservation_service,
    checkout_copy,
    get_library_policy,
    record_fine_transaction,
    reserve_book,
    renew_loan,
    return_loan,
)


def _is_librarian(user):
    return user.is_active and (
        user.is_superuser or user.role in {"LIBRARIAN", "ADMIN"}
    )


def _borrower_profile_is_active(user):
    if not user.is_active:
        return False

    if user.role == "STUDENT":
        try:
            return user.student_profile.status == Student.Status.ACTIVE
        except Student.DoesNotExist:
            return False

    if user.role == "LECTURER":
        try:
            return (
                user.lecturer_profile.employment_status
                == Lecturer.EmploymentStatus.ACTIVE
            )
        except Lecturer.DoesNotExist:
            return False

    return False


def _library_context(request, query="", page_number=1):
    books = (
        Book.objects.filter(is_active=True)
        .select_related("category")
        .annotate(
            available_copy_count=Count(
                "copies",
                filter=Q(copies__status=BookCopy.Status.AVAILABLE),
            ),
        )
        .order_by("title", "authors", "pk")
    )

    if query:
        books = books.filter(
            Q(title__icontains=query)
            | Q(authors__icontains=query)
            | Q(isbn__icontains=query)
            | Q(category__name__icontains=query)
        )

    books_page = Paginator(books, 12).get_page(page_number)
    books = books_page.object_list

    is_librarian = _is_librarian(request.user)

    loans = (
        LibraryLoan.objects.filter(returned_at__isnull=True)
        .select_related(
            "copy__book",
            "borrower",
        )
        .prefetch_related("fine__transactions")
    )

    if not is_librarian:
        loans = loans.filter(borrower=request.user)

    policy = get_library_policy()

    fines = (
        LibraryFine.objects.select_related(
            "loan__copy__book",
            "loan__borrower",
        )
        .prefetch_related("transactions")
    )

    if not is_librarian:
        fines = fines.filter(loan__borrower=request.user)

    reservations = BookReservation.objects.select_related(
        "book",
        "borrower",
        "assigned_copy",
    )
    if is_librarian:
        reservations = reservations.order_by("created_at", "pk")
    else:
        reservations = reservations.filter(
            borrower=request.user,
        ).order_by("-created_at", "-pk")

    active_reservation_book_ids = []
    can_reserve = (
        request.user.role in {"STUDENT", "LECTURER"}
        and _borrower_profile_is_active(request.user)
    )
    if can_reserve:
        active_reservation_book_ids = list(
            BookReservation.objects.filter(
                borrower=request.user,
                status__in=[
                    BookReservation.Status.WAITING,
                    BookReservation.Status.READY,
                ],
            ).values_list("book_id", flat=True)
        )

    # Library dashboard statistics
    total_books = Book.objects.filter(
        is_active=True,
    ).count()

    available_copies = BookCopy.objects.filter(
        status=BookCopy.Status.AVAILABLE,
        book__is_active=True,
    ).count()

    total_active_loans = loans.count()

    overdue_loans = loans.filter(
        due_date__lt=timezone.localdate(),
    ).count()

    return {
        "books": books,
        "books_page": books_page,
        "loans": loans,
        "fines": fines,
        "reservations": reservations,
        "active_reservation_book_ids": active_reservation_book_ids,
        "can_reserve": can_reserve,
        "policy": policy,
        "total_books": total_books,
        "available_copies": available_copies,
        "total_active_loans": total_active_loans,
        "overdue_loans": overdue_loans,
        "search_query": query,
        "is_librarian": is_librarian,
        "categories": BookCategory.objects.order_by("name"),
        "book_form": BookForm() if is_librarian else None,
        "category_form": BookCategoryForm() if is_librarian else None,
        "copy_form": BookCopyForm() if is_librarian else None,
        "checkout_form": CheckoutForm() if is_librarian else None,
        "policy_form": (
            LibraryPolicyForm(instance=policy)
            if is_librarian
            else None
        ),
        "fine_form": FineTransactionForm(),
    }


def _redirect_catalog():
    return redirect("library:index")


def _apply_form_errors(request, form):
    for errors in form.errors.values():
        for error in errors:
            messages.error(request, error)


def _require_library_access(user):
    if not (
        user.role in {"STUDENT", "LECTURER"}
        or _is_librarian(user)
    ):
        raise PermissionDenied(
            "Your account cannot access the library."
        )

    if user.role in {"STUDENT", "LECTURER"} and not (
        _borrower_profile_is_active(user)
    ):
        raise PermissionDenied(
            "Only active student and lecturer accounts can use the library."
        )


@login_required
@require_GET
def index(request):
    _require_library_access(request.user)

    context = _library_context(
        request,
        request.GET.get("q", "").strip(),
        request.GET.get("page", 1),
    )

    return render(request, "library/catalog.html", context)


@login_required
@require_GET
def book_detail(request, book_id):
    _require_library_access(request.user)
    book = get_object_or_404(
        Book.objects.filter(is_active=True)
        .select_related("category")
        .annotate(
            available_copy_count=Count(
                "copies",
                filter=Q(copies__status=BookCopy.Status.AVAILABLE),
            ),
            total_copy_count=Count("copies"),
        ),
        pk=book_id,
    )
    can_reserve = (
        request.user.role in {"STUDENT", "LECTURER"}
        and _borrower_profile_is_active(request.user)
    )
    has_active_reservation = can_reserve and BookReservation.objects.filter(
        book=book,
        borrower=request.user,
        status__in=[
            BookReservation.Status.WAITING,
            BookReservation.Status.READY,
        ],
    ).exists()
    return render(
        request,
        "library/book_detail.html",
        {
            "book": book,
            "is_librarian": _is_librarian(request.user),
            "can_reserve": can_reserve,
            "has_active_reservation": has_active_reservation,
        },
    )


@login_required
@require_GET
def account(request):
    if (
        request.user.role not in {"STUDENT", "LECTURER"}
        or not _borrower_profile_is_active(request.user)
    ):
        raise PermissionDenied(
            "Only active students and lecturers can view a library account."
        )

    loans = (
        LibraryLoan.objects.filter(borrower=request.user)
        .select_related("copy__book", "checked_out_by")
        .prefetch_related("fine__transactions")
    )
    reservations = (
        BookReservation.objects.filter(borrower=request.user)
        .select_related("book", "assigned_copy")
    )
    fines = (
        LibraryFine.objects.filter(loan__borrower=request.user)
        .select_related("loan__copy__book")
        .prefetch_related("transactions")
    )

    return render(
        request,
        "library/account.html",
        {
            "loans": loans,
            "reservations": reservations,
            "fines": fines,
        },
    )


@login_required
@require_GET
def circulation_history(request):
    _require_library_access(request.user)

    is_librarian = _is_librarian(request.user)
    loans = LibraryLoan.objects.select_related(
        "copy__book",
        "borrower",
    ).prefetch_related("fine__transactions")

    if not is_librarian:
        loans = loans.filter(borrower=request.user)

    query = request.GET.get("q", "").strip()
    if query:
        loans = loans.filter(
            Q(copy__barcode__icontains=query)
            | Q(copy__book__title__icontains=query)
            | Q(copy__book__authors__icontains=query)
            | Q(copy__book__isbn__icontains=query)
            | Q(borrower__username__icontains=query)
            | Q(borrower__first_name__icontains=query)
            | Q(borrower__last_name__icontains=query)
            | Q(borrower__email__icontains=query)
        )

    status_filter = request.GET.get("status", "all")
    today = timezone.localdate()
    if status_filter == "active":
        loans = loans.filter(returned_at__isnull=True)
    elif status_filter == "returned":
        loans = loans.filter(returned_at__isnull=False)
    elif status_filter == "overdue":
        loans = loans.filter(
            returned_at__isnull=True,
            due_date__lt=today,
        )
    else:
        status_filter = "all"

    loans_page = Paginator(
        loans.order_by("-checked_out_at", "-pk"),
        25,
    ).get_page(request.GET.get("page"))

    return render(
        request,
        "library/circulation_history.html",
        {
            "loans_page": loans_page,
            "is_librarian": is_librarian,
            "search_query": query,
            "status_filter": status_filter,
        },
    )


@login_required
@require_GET
def reports(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can view library reports."
        )

    today = timezone.localdate()
    fine_balances = LibraryFine.objects.annotate(
        paid=Coalesce(
            Sum("transactions__amount"),
            Value(Decimal("0.00")),
        ),
    ).filter(amount_assessed__gt=F("paid"))
    outstanding_fines = (
        fine_balances.aggregate(
            total=Sum(F("amount_assessed") - F("paid")),
        )["total"]
        or Decimal("0.00")
    )

    context = {
        "total_books": Book.objects.filter(is_active=True).count(),
        "total_copies": BookCopy.objects.filter(
            book__is_active=True,
        ).count(),
        "available_copies": BookCopy.objects.filter(
            book__is_active=True,
            status=BookCopy.Status.AVAILABLE,
        ).count(),
        "borrowed_copies": BookCopy.objects.filter(
            book__is_active=True,
            status=BookCopy.Status.ON_LOAN,
        ).count(),
        "active_loans": LibraryLoan.objects.filter(
            returned_at__isnull=True,
        ).count(),
        "overdue_loans": LibraryLoan.objects.filter(
            returned_at__isnull=True,
            due_date__lt=today,
        ).count(),
        "active_borrowers": LibraryLoan.objects.filter(
            returned_at__isnull=True,
        ).values("borrower_id").distinct().count(),
        "outstanding_fines": outstanding_fines,
        "waiting_reservations": BookReservation.objects.filter(
            status=BookReservation.Status.WAITING,
        ).count(),
        "ready_reservations": BookReservation.objects.filter(
            status=BookReservation.Status.READY,
        ).count(),
        "most_borrowed": (
            Book.objects.annotate(
                borrow_count=Count("copies__loans"),
            )
            .filter(borrow_count__gt=0)
            .order_by("-borrow_count", "title")[:10]
        ),
        "monthly_borrowing": (
            LibraryLoan.objects.annotate(
                month=TruncMonth("checked_out_at"),
            )
            .values("month")
            .annotate(total=Count("pk"))
            .order_by("-month")[:12]
        ),
        "recent_activity": (
            LibraryLoanAudit.objects.select_related(
                "loan__copy__book",
                "loan__borrower",
                "performed_by",
            )[:10]
        ),
        "recent_transactions": (
            LibraryFineTransaction.objects.select_related(
                "fine__loan__copy__book",
                "fine__loan__borrower",
                "recorded_by",
            )[:10]
        ),
    }
    return render(request, "library/reports.html", context)


@login_required
@require_GET
def export_loans_csv(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can export circulation reports."
        )

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        'attachment; filename="uims-library-loans.csv"'
    )
    response["Cache-Control"] = "no-store"
    writer = csv.writer(response)
    writer.writerow(
        [
            "Loan ID",
            "Book title",
            "Barcode",
            "Borrower username",
            "Checked out at",
            "Due date",
            "Returned at",
        ]
    )
    loans = LibraryLoan.objects.select_related(
        "copy__book",
        "borrower",
    ).order_by("checked_out_at", "pk")
    for loan in loans.iterator(chunk_size=500):
        writer.writerow(
            [
                loan.pk,
                _safe_csv_cell(loan.copy.book.title),
                _safe_csv_cell(loan.copy.barcode),
                _safe_csv_cell(loan.borrower.get_username()),
                loan.checked_out_at.isoformat(),
                loan.due_date.isoformat(),
                loan.returned_at.isoformat() if loan.returned_at else "",
            ]
        )
    return response


@login_required
@require_GET
def copy_labels(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can view and print copy labels."
        )

    query = request.GET.get("q", "").strip()
    copies = BookCopy.objects.select_related("book").order_by(
        "book__title",
        "barcode",
    )
    if query:
        copies = copies.filter(
            Q(barcode__icontains=query)
            | Q(book__title__icontains=query)
            | Q(book__isbn__icontains=query)
        )
    page = Paginator(copies, 30).get_page(request.GET.get("page"))
    return render(
        request,
        "library/copy_labels.html",
        {"page": page, "search_query": query},
    )


@login_required
@require_GET
def copy_label(request, copy_id):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can view and print copy labels."
        )

    copy = get_object_or_404(
        BookCopy.objects.select_related("book"),
        pk=copy_id,
    )
    try:
        barcode_image = barcode_data_uri(copy.barcode)
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("library:copy_labels")

    return render(
        request,
        "library/copy_label.html",
        {
            "copy": copy,
            "barcode_data_uri": barcode_image,
            "qr_data_uri": copy_qr_data_uri(copy.barcode),
        },
    )


def _safe_csv_cell(value):
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


@login_required
@require_POST
def reserve(request, book_id):
    if (
        request.user.role not in {"STUDENT", "LECTURER"}
        or not _borrower_profile_is_active(request.user)
    ):
        raise PermissionDenied(
            "Only active students and lecturers can reserve books."
        )

    book = get_object_or_404(Book, pk=book_id, is_active=True)
    try:
        reserve_book(book_id=book.pk, borrower=request.user)
    except ValidationError as error:
        for message in error.messages:
            messages.error(request, message)
    except IntegrityError:
        messages.error(
            request,
            "A reservation conflict occurred. Please try again.",
        )
    else:
        messages.success(
            request,
            f"Your reservation for {book.title} was added to the queue.",
        )

    return _redirect_catalog()


@login_required
@require_POST
def cancel_reservation(request, reservation_id):
    if (
        request.user.role not in {"STUDENT", "LECTURER"}
        or not _borrower_profile_is_active(request.user)
    ):
        raise PermissionDenied(
            "Only active students and lecturers can cancel reservations."
        )

    reservation = get_object_or_404(
        BookReservation,
        pk=reservation_id,
        borrower=request.user,
    )
    try:
        cancel_reservation_service(
            reservation_id=reservation.pk,
            borrower=request.user,
        )
    except ValidationError as error:
        for message in error.messages:
            messages.error(request, message)
    else:
        messages.success(
            request,
            f"Your reservation for {reservation.book.title} was cancelled.",
        )

    return _redirect_catalog()


@login_required
@require_POST
def create_category(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can manage the catalog."
        )

    form = BookCategoryForm(request.POST)

    if form.is_valid():
        try:
            form.save()
        except IntegrityError:
            messages.error(
                request,
                "That category already exists.",
            )
        else:
            messages.success(
                request,
                "Book category created.",
            )
            return _redirect_catalog()

    _apply_form_errors(request, form)
    return _redirect_catalog()


@login_required
@require_POST
def create_book(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can manage the catalog."
        )

    form = BookForm(request.POST)

    if form.is_valid():
        try:
            form.save()
        except IntegrityError:
            messages.error(
                request,
                "That ISBN is already in the catalog.",
            )
        else:
            messages.success(
                request,
                "Book added to the catalog.",
            )
            return _redirect_catalog()

    _apply_form_errors(request, form)
    return _redirect_catalog()


@login_required
@require_POST
def add_copy(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can manage the catalog."
        )

    form = BookCopyForm(request.POST)

    if form.is_valid():
        try:
            form.save()
        except IntegrityError:
            messages.error(
                request,
                "That copy barcode is already in use.",
            )
        else:
            messages.success(
                request,
                "Book copy added.",
            )
            return _redirect_catalog()

    _apply_form_errors(request, form)
    return _redirect_catalog()


@login_required
@require_POST
def update_policy(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can update circulation policy."
        )

    policy = get_library_policy()
    form = LibraryPolicyForm(
        request.POST,
        instance=policy,
    )

    if form.is_valid():
        form.save()
        messages.success(
            request,
            "Library policy updated.",
        )
        return _redirect_catalog()

    _apply_form_errors(request, form)
    return _redirect_catalog()


@login_required
@require_POST
def checkout(request):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can check out copies."
        )

    form = CheckoutForm(request.POST)

    if form.is_valid():
        identifier = form.cleaned_data[
            "borrower_identifier"
        ].strip()

        borrower = None

        student = (
            Student.objects.select_related("user")
            .filter(admission_number__iexact=identifier)
            .first()
        )

        if student is not None:
            borrower = student.user
        else:
            lecturer = (
                Lecturer.objects.select_related("user")
                .filter(staff_number__iexact=identifier)
                .first()
            )

            if lecturer is not None:
                borrower = lecturer.user

        if borrower is None:
            messages.error(
                request,
                "No student or lecturer was found with that identifier.",
            )
        else:
            try:
                loan = checkout_copy(
                    borrower=borrower,
                    barcode=form.cleaned_data["barcode"],
                    checked_out_by=request.user,
                )
            except ValidationError as error:
                for message in error.messages:
                    messages.error(request, message)
            except IntegrityError:
                messages.error(
                    request,
                    "A checkout conflict occurred. Please try again.",
                )
            else:
                messages.success(
                    request,
                    f"Checked out {loan.copy.book.title}; due "
                    f"{loan.due_date}.",
                )
                return _redirect_catalog()

    else:
        _apply_form_errors(request, form)

    return _redirect_catalog()


@login_required
@require_POST
def renew(request, loan_id):
    loan = get_object_or_404(
        LibraryLoan.objects.select_related("borrower"),
        pk=loan_id,
    )

    is_librarian = _is_librarian(request.user)

    if not is_librarian and (
        loan.borrower_id != request.user.pk
        or not _borrower_profile_is_active(request.user)
    ):
        raise PermissionDenied(
            "You can only renew your own library loans."
        )

    try:
        renewed_loan = renew_loan(
            loan_id=loan.pk,
            borrower=None if is_librarian else request.user,
            performed_by=request.user,
        )
    except ValidationError as error:
        for message in error.messages:
            messages.error(request, message)
    else:
        messages.success(
            request,
            f"Loan renewed until {renewed_loan.due_date}.",
        )

    return _redirect_catalog()


@login_required
@require_POST
def checkin(request, loan_id):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can check in copies."
        )

    try:
        _, fine = return_loan(
            loan_id=loan_id,
            returned_by=request.user,
        )
    except ValidationError as error:
        for message in error.messages:
            messages.error(request, message)
    else:
        if fine:
            messages.warning(
                request,
                f"Copy returned. An overdue fine of "
                f"KES {fine.amount_assessed} was assessed.",
            )
        else:
            messages.success(
                request,
                "Copy returned successfully.",
            )

    return _redirect_catalog()


@login_required
@require_POST
def fine_transaction(request, fine_id):
    if not _is_librarian(request.user):
        raise PermissionDenied(
            "Only library staff can manage fines."
        )

    fine = get_object_or_404(
        LibraryFine.objects.select_related("loan__borrower"),
        pk=fine_id,
    )

    form = FineTransactionForm(request.POST)

    if form.is_valid():
        try:
            fine_entry = record_fine_transaction(
                fine_id=fine.pk,
                transaction_type=form.cleaned_data[
                    "transaction_type"
                ],
                amount=form.cleaned_data["amount"],
                reference=form.cleaned_data["reference"],
                recorded_by=request.user,
            )
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        else:
            messages.success(
                request,
                f"{fine_entry.get_transaction_type_display()} recorded.",
            )
            return redirect(
                "library:fine_receipt",
                transaction_id=fine_entry.pk,
            )

    else:
        _apply_form_errors(request, form)

    return _redirect_catalog()


@login_required
@require_GET
def fine_receipt(request, transaction_id):
    entry = get_object_or_404(
        LibraryFineTransaction.objects.select_related(
            "fine__loan__copy__book",
            "fine__loan__borrower",
            "recorded_by",
        ).prefetch_related("fine__transactions"),
        pk=transaction_id,
    )

    if (
        not _is_librarian(request.user)
        and entry.fine.loan.borrower_id != request.user.pk
    ):
        raise PermissionDenied(
            "You can only view your own library fine receipts."
        )

    return render(
        request,
        "library/fine_receipt.html",
        {"entry": entry},
    )