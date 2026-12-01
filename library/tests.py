import csv
import sqlite3
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import Department, Faculty, Lecturer, Programme
from students.models import Student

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
    checkout_copy,
    get_library_policy,
    reserve_book,
    record_fine_transaction,
    renew_loan,
    return_loan,
)
from .views import create_category, index


class LibraryCirculationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.librarian = user_model.objects.create_user(
            username="library-staff",
            password="test-password",
            role="LIBRARIAN",
        )
        self.student_user = user_model.objects.create_user(
            username="library-student",
            password="test-password",
            role="STUDENT",
        )
        self.lecturer_user = user_model.objects.create_user(
            username="library-lecturer",
            password="test-password",
            role="LECTURER",
        )
        self.inactive_user = user_model.objects.create_user(
            username="inactive-library-student",
            password="test-password",
            role="STUDENT",
        )
        faculty = Faculty.objects.create(
            name="Library Faculty",
            code="LIBF",
        )
        self.department = Department.objects.create(
            faculty=faculty,
            name="Library Department",
            code="LIBD",
        )
        self.programme = self._create_programme()
        Student.objects.create(
            user=self.student_user,
            admission_number="LIB-001",
            first_name="Library",
            last_name="Student",
            email="library-student@example.com",
            programme=self.programme,
            admission_year=2025,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )
        Student.objects.create(
            user=self.inactive_user,
            admission_number="LIB-002",
            first_name="Inactive",
            last_name="Student",
            email="inactive-student@example.com",
            programme=self.programme,
            admission_year=2025,
            current_year_of_study=1,
            status=Student.Status.SUSPENDED,
        )
        Lecturer.objects.create(
            user=self.lecturer_user,
            staff_number="LIB-LECT-01",
            first_name="Library",
            last_name="Lecturer",
            email="library-lecturer@example.com",
            department=self.department,
        )
        self.category = BookCategory.objects.create(name="Computing")
        self.book = Book.objects.create(
            title="Safe Django Systems",
            authors="A. Author",
            isbn="9780000000001",
            category=self.category,
        )
        self.copy = BookCopy.objects.create(
            book=self.book,
            barcode="LIB-COPY-001",
        )
        self.second_copy = BookCopy.objects.create(
            book=self.book,
            barcode="LIB-COPY-002",
        )
        self.policy = get_library_policy()

    def _create_programme(self):
        return Programme.objects.create(
            department=self.department,
            name="Library Programme",
            code="LIBP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=3,
        )

    def checkout_student(self, *, copy=None):
        return checkout_copy(
            borrower=self.student_user,
            barcode=(copy or self.copy).barcode,
            checked_out_by=self.librarian,
        )

    def test_selected_circulation_policy_defaults(self):
        self.assertEqual(self.policy.loan_period_days, 14)
        self.assertEqual(self.policy.maximum_active_loans, 1)
        self.assertEqual(self.policy.maximum_renewals, 3)
        self.assertEqual(
            self.policy.overdue_fine_per_day,
            Decimal("100.00"),
        )

    def test_checkout_uses_two_week_due_date_and_marks_copy_on_loan(self):
        loan = self.checkout_student()

        self.assertEqual(
            loan.due_date,
            timezone.localdate() + timedelta(days=14),
        )
        self.copy.refresh_from_db()
        self.assertEqual(self.copy.status, BookCopy.Status.ON_LOAN)
        self.assertEqual(loan.overdue_fine_per_day, Decimal("100.00"))

    def test_enforces_one_active_copy_per_borrower(self):
        self.checkout_student()

        with self.assertRaisesMessage(
            ValidationError,
            "The borrower has reached the active loan limit.",
        ):
            self.checkout_student(copy=self.second_copy)

    def test_checkout_allows_active_lecturer(self):
        loan = checkout_copy(
            borrower=self.lecturer_user,
            barcode=self.copy.barcode,
            checked_out_by=self.librarian,
        )

        self.assertEqual(loan.borrower, self.lecturer_user)

    def test_checkout_rejects_inactive_student(self):
        with self.assertRaisesMessage(
            ValidationError,
            "Only active students may borrow books.",
        ):
            checkout_copy(
                borrower=self.inactive_user,
                barcode=self.copy.barcode,
                checked_out_by=self.librarian,
            )

    def test_checkout_rejects_student_with_unpaid_fine(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=1)
        loan.save(update_fields=["due_date"])
        _, fine = return_loan(loan_id=loan.pk, returned_by=self.librarian)

        with self.assertRaisesMessage(
            ValidationError,
            "Outstanding library fines must be paid or waived",
        ):
            self.checkout_student()

        self.assertEqual(fine.amount_assessed, Decimal("100.00"))

    def test_return_assesses_one_hundred_kes_per_overdue_day(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=2)
        loan.save(update_fields=["due_date"])

        returned_loan, fine = return_loan(
            loan_id=loan.pk,
            returned_by=self.librarian,
        )

        self.assertIsNotNone(returned_loan.returned_at)
        self.assertEqual(fine.amount_assessed, Decimal("200.00"))
        self.copy.refresh_from_db()
        self.assertEqual(self.copy.status, BookCopy.Status.AVAILABLE)

    def test_on_time_return_does_not_create_fine(self):
        loan = self.checkout_student()

        returned_loan, fine = return_loan(
            loan_id=loan.pk,
            returned_by=self.librarian,
        )

        self.assertIsNotNone(returned_loan.returned_at)
        self.assertIsNone(fine)
        self.assertFalse(LibraryFine.objects.exists())

    def test_student_cannot_renew_another_borrowers_loan(self):
        loan = self.checkout_student()
        self.client.force_login(self.lecturer_user)

        response = self.client.post(
            reverse("library:renew", args=[loan.pk]),
        )

        self.assertEqual(response.status_code, 403)

    def test_suspended_student_cannot_renew_through_service(self):
        loan = self.checkout_student()
        student = self.student_user.student_profile
        student.status = Student.Status.SUSPENDED
        student.save(update_fields=["status"])

        with self.assertRaisesMessage(
            ValidationError,
            "Only active students may borrow books.",
        ):
            renew_loan(
                loan_id=loan.pk,
                borrower=self.student_user,
                performed_by=self.student_user,
            )

        loan.refresh_from_db()
        self.assertEqual(loan.renewed_count, 0)
        self.assertEqual(loan.audit_events.count(), 1)

    def test_inactive_account_cannot_renew_through_service(self):
        loan = self.checkout_student()
        self.student_user.is_active = False
        self.student_user.save(update_fields=["is_active"])

        with self.assertRaisesMessage(
            ValidationError,
            "This user account is inactive.",
        ):
            renew_loan(
                loan_id=loan.pk,
                borrower=self.student_user,
                performed_by=self.student_user,
            )

        loan.refresh_from_db()
        self.assertEqual(loan.renewed_count, 0)
        self.assertEqual(loan.audit_events.count(), 1)

    def test_allows_three_renewals_and_blocks_the_fourth(self):
        loan = self.checkout_student()
        for expected_count in range(1, 4):
            loan = renew_loan(
                loan_id=loan.pk,
                borrower=self.student_user,
                performed_by=self.student_user,
            )
            self.assertEqual(loan.renewed_count, expected_count)

        with self.assertRaisesMessage(
            ValidationError,
            "The maximum number of renewals was reached.",
        ):
            renew_loan(
                loan_id=loan.pk,
                borrower=self.student_user,
                performed_by=self.student_user,
            )

    def test_overdue_loan_cannot_be_renewed(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=1)
        loan.save(update_fields=["due_date"])

        with self.assertRaisesMessage(
            ValidationError,
            "Overdue copies must be returned",
        ):
            renew_loan(
                loan_id=loan.pk,
                borrower=self.student_user,
                performed_by=self.student_user,
            )

    def test_fine_payment_and_waiver_are_audited_and_cannot_overpay(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=2)
        loan.save(update_fields=["due_date"])
        _, fine = return_loan(loan_id=loan.pk, returned_by=self.librarian)
        record_fine_transaction(
            fine_id=fine.pk,
            transaction_type=LibraryFineTransaction.Type.PAYMENT,
            amount=Decimal("100.00"),
            reference="LIB-PAY-100",
            recorded_by=self.librarian,
        )
        record_fine_transaction(
            fine_id=fine.pk,
            transaction_type=LibraryFineTransaction.Type.WAIVER,
            amount=Decimal("100.00"),
            recorded_by=self.librarian,
        )

        loan.refresh_from_db()
        self.assertEqual(loan.fine_balance, Decimal("0.00"))
        self.assertEqual(fine.transactions.count(), 2)
        with self.assertRaisesMessage(
            ValidationError,
            "cannot exceed the outstanding fine",
        ):
            record_fine_transaction(
                fine_id=fine.pk,
                transaction_type=LibraryFineTransaction.Type.PAYMENT,
                amount=Decimal("0.01"),
                recorded_by=self.librarian,
            )

    def test_fine_transaction_service_rejects_malformed_amounts(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=1)
        loan.save(update_fields=["due_date"])
        _, fine = return_loan(
            loan_id=loan.pk,
            returned_by=self.librarian,
        )

        for invalid_amount in ("100.00", Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(amount=invalid_amount):
                with self.assertRaisesMessage(
                    ValidationError,
                    "Enter a valid monetary amount.",
                ):
                    record_fine_transaction(
                        fine_id=fine.pk,
                        transaction_type=LibraryFineTransaction.Type.PAYMENT,
                        amount=invalid_amount,
                        recorded_by=self.librarian,
                    )

        self.assertFalse(fine.transactions.exists())

    def test_borrower_can_view_own_fine_receipt_but_not_another_borrowers(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=1)
        loan.save(update_fields=["due_date"])
        _, fine = return_loan(
            loan_id=loan.pk,
            returned_by=self.librarian,
        )
        entry = record_fine_transaction(
            fine_id=fine.pk,
            transaction_type=LibraryFineTransaction.Type.PAYMENT,
            amount=Decimal("100.00"),
            reference="LIB-RECEIPT-001",
            recorded_by=self.librarian,
        )

        self.client.force_login(self.student_user)
        own_response = self.client.get(
            reverse("library:fine_receipt", args=[entry.pk]),
        )
        self.client.force_login(self.lecturer_user)
        other_response = self.client.get(
            reverse("library:fine_receipt", args=[entry.pk]),
        )

        self.assertEqual(own_response.status_code, 200)
        self.assertContains(own_response, "LIB-RECEIPT-001")
        self.assertContains(own_response, "Balance after this record")
        self.assertEqual(other_response.status_code, 403)

    def test_librarian_can_open_fine_receipt_and_transaction_redirects_to_it(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=1)
        loan.save(update_fields=["due_date"])
        _, fine = return_loan(
            loan_id=loan.pk,
            returned_by=self.librarian,
        )
        self.client.force_login(self.librarian)

        response = self.client.post(
            reverse("library:fine_transaction", args=[fine.pk]),
            {
                "transaction_type": LibraryFineTransaction.Type.PAYMENT,
                "amount": "100.00",
                "reference": "LIB-RECEIPT-002",
            },
        )

        entry = LibraryFineTransaction.objects.get(
            fine=fine,
            reference="LIB-RECEIPT-002",
        )
        receipt_url = reverse("library:fine_receipt", args=[entry.pk])
        receipt_response = self.client.get(receipt_url)

        self.assertRedirects(response, receipt_url, fetch_redirect_response=False)
        self.assertEqual(receipt_response.status_code, 200)
        self.assertContains(receipt_response, "LIB-RECEIPT-002")

    def test_checkout_renewal_and_return_are_audited(self):
        loan = self.checkout_student()
        renew_loan(
            loan_id=loan.pk,
            borrower=self.student_user,
            performed_by=self.student_user,
        )
        return_loan(loan_id=loan.pk, returned_by=self.librarian)

        self.assertEqual(
            list(loan.audit_events.values_list("action", flat=True)),
            [
                LibraryLoanAudit.Action.CHECKED_OUT,
                LibraryLoanAudit.Action.RENEWED,
                LibraryLoanAudit.Action.RETURNED,
            ],
        )

    def test_only_librarian_can_manage_catalog(self):
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("library:create_category"),
            {"name": "Unauthorized"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(BookCategory.objects.filter(name="Unauthorized").exists())

    def test_librarian_can_search_catalog_and_access_staff_tools(self):
        self.client.force_login(self.librarian)

        response = self.client.get(
            reverse("library:index"),
            {"q": "Safe Django"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Safe Django Systems")
        self.assertContains(response, "Check out a copy")
        self.assertContains(response, "Add category")
        self.assertContains(response, "Add book")
        self.assertContains(response, "Add copy")
        self.assertContains(response, "Circulation Policy")

    def test_catalog_paginates_search_results_and_preserves_query(self):
        for index in range(13):
            Book.objects.create(
                title=f"Paged Reference {index:02d}",
                authors="Library Team",
                isbn=f"PAGED-{index:02d}",
                category=self.category,
            )
        self.client.force_login(self.student_user)

        first_page = self.client.get(
            reverse("library:index"),
            {"q": "Paged Reference"},
        )
        second_page = self.client.get(
            reverse("library:index"),
            {"q": "Paged Reference", "page": "2"},
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(len(first_page.context["books"]), 12)
        self.assertEqual(first_page.context["books_page"].number, 1)
        self.assertContains(
            first_page,
            "?q=Paged%20Reference&amp;page=2",
        )
        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(len(second_page.context["books"]), 1)
        self.assertEqual(second_page.context["books_page"].number, 2)

    def test_book_detail_shows_inventory_and_description(self):
        self.book.description = "A guide to building reliable systems."
        self.book.save(update_fields=["description"])
        self.client.force_login(self.student_user)

        response = self.client.get(
            reverse("library:book_detail", args=[self.book.pk]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["book"].total_copy_count, 2)
        self.assertEqual(response.context["book"].available_copy_count, 2)
        self.assertContains(response, "A guide to building reliable systems.")
        self.assertContains(response, "2 available to borrow")

    def test_book_detail_hides_inactive_books_and_rejects_ineligible_users(self):
        self.book.is_active = False
        self.book.save(update_fields=["is_active"])
        self.client.force_login(self.student_user)
        hidden_book = self.client.get(
            reverse("library:book_detail", args=[self.book.pk]),
        )
        self.assertEqual(hidden_book.status_code, 404)

        self.client.force_login(self.inactive_user)
        inactive_user = self.client.get(
            reverse("library:book_detail", args=[self.book.pk]),
        )
        self.assertEqual(inactive_user.status_code, 403)

    def test_inactive_librarian_cannot_access_catalog_or_manage_catalog(self):
        self.client.force_login(self.librarian)
        self.librarian.is_active = False
        self.librarian.save(update_fields=["is_active"])

        index_response = self.client.get(reverse("library:index"))
        manage_response = self.client.post(
            reverse("library:create_category"),
            {"name": "Inactive Librarian Category"},
        )

        self.assertRedirects(
            index_response,
            f"{reverse('login')}?next={reverse('library:index')}",
        )
        self.assertRedirects(
            manage_response,
            f"{reverse('login')}?next={reverse('library:create_category')}",
        )
        request_factory = RequestFactory()
        index_request = request_factory.get(reverse("library:index"))
        index_request.user = self.librarian
        with self.assertRaises(PermissionDenied):
            index(index_request)
        manage_request = request_factory.post(
            reverse("library:create_category"),
            {"name": "Inactive Librarian Category"},
        )
        manage_request.user = self.librarian
        with self.assertRaises(PermissionDenied):
            create_category(manage_request)
        self.assertFalse(
            BookCategory.objects.filter(
                name="Inactive Librarian Category"
            ).exists()
        )

    def test_student_sees_only_own_loans_and_no_staff_controls(self):
        self.checkout_student()
        self.client.force_login(self.student_user)

        response = self.client.get(reverse("library:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Safe Django Systems")
        self.assertNotContains(response, "Catalog management")
        self.assertNotContains(response, "Check out a copy")

    def test_student_can_reserve_unavailable_book_from_catalog(self):
        BookCopy.objects.filter(book=self.book).update(
            status=BookCopy.Status.ON_LOAN,
        )
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("library:reserve", args=[self.book.pk]),
        )

        self.assertRedirects(response, reverse("library:index"))
        reservation = BookReservation.objects.get()
        self.assertEqual(reservation.book, self.book)
        self.assertEqual(reservation.borrower, self.student_user)
        self.assertEqual(reservation.status, BookReservation.Status.WAITING)

    def test_student_cannot_reserve_book_with_available_copy(self):
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("library:reserve", args=[self.book.pk]),
            follow=True,
        )

        self.assertRedirects(response, reverse("library:index"))
        self.assertContains(response, "A copy is available.")
        self.assertFalse(BookReservation.objects.exists())

    def test_student_cannot_create_duplicate_active_reservations(self):
        BookCopy.objects.filter(book=self.book).update(
            status=BookCopy.Status.ON_LOAN,
        )
        reserve_book(
            book_id=self.book.pk,
            borrower=self.student_user,
        )
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("library:reserve", args=[self.book.pk]),
            follow=True,
        )

        self.assertRedirects(response, reverse("library:index"))
        self.assertContains(
            response,
            "You already have an active reservation for this book.",
        )
        self.assertEqual(BookReservation.objects.count(), 1)

    def test_borrower_can_cancel_own_waiting_reservation(self):
        BookCopy.objects.filter(book=self.book).update(
            status=BookCopy.Status.ON_LOAN,
        )
        reservation = reserve_book(
            book_id=self.book.pk,
            borrower=self.student_user,
        )
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse(
                "library:cancel_reservation",
                args=[reservation.pk],
            ),
        )

        self.assertRedirects(response, reverse("library:index"))
        reservation.refresh_from_db()
        self.assertEqual(
            reservation.status,
            BookReservation.Status.CANCELLED,
        )

    def test_borrower_cannot_cancel_another_users_reservation(self):
        BookCopy.objects.filter(book=self.book).update(
            status=BookCopy.Status.ON_LOAN,
        )
        reservation = reserve_book(
            book_id=self.book.pk,
            borrower=self.lecturer_user,
        )
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse(
                "library:cancel_reservation",
                args=[reservation.pk],
            ),
        )

        self.assertEqual(response.status_code, 404)
        reservation.refresh_from_db()
        self.assertEqual(
            reservation.status,
            BookReservation.Status.WAITING,
        )

    def test_librarian_can_review_reservation_queue(self):
        BookCopy.objects.filter(book=self.book).update(
            status=BookCopy.Status.ON_LOAN,
        )
        reserve_book(
            book_id=self.book.pk,
            borrower=self.student_user,
        )
        self.client.force_login(self.librarian)

        response = self.client.get(reverse("library:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Reservation Queue")
        self.assertContains(response, "library-student")

    def test_librarian_reservation_queue_is_in_fifo_order(self):
        BookCopy.objects.filter(book=self.book).update(
            status=BookCopy.Status.ON_LOAN,
        )
        first = reserve_book(
            book_id=self.book.pk,
            borrower=self.student_user,
        )
        second = reserve_book(
            book_id=self.book.pk,
            borrower=self.lecturer_user,
        )
        self.client.force_login(self.librarian)

        response = self.client.get(reverse("library:index"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["reservations"]),
            [first, second],
        )

    def test_borrower_account_shows_only_own_library_records(self):
        own_loan = self.checkout_student()
        other_loan = checkout_copy(
            borrower=self.lecturer_user,
            barcode=self.second_copy.barcode,
            checked_out_by=self.librarian,
        )
        self.client.force_login(self.student_user)

        response = self.client.get(reverse("library:account"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["loans"]),
            [own_loan],
        )
        self.assertNotIn(
            other_loan,
            response.context["loans"],
        )
        self.assertContains(response, self.book.title)

    def test_librarian_cannot_open_borrower_library_account(self):
        self.client.force_login(self.librarian)

        response = self.client.get(reverse("library:account"))

        self.assertEqual(response.status_code, 403)

    def test_borrower_circulation_history_is_private_and_searchable(self):
        own_loan = self.checkout_student()
        other_loan = checkout_copy(
            borrower=self.lecturer_user,
            barcode=self.second_copy.barcode,
            checked_out_by=self.librarian,
        )
        self.client.force_login(self.student_user)

        response = self.client.get(
            reverse("library:circulation_history"),
            {"q": self.copy.barcode},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["loans_page"].object_list),
            [own_loan],
        )
        self.assertNotIn(
            other_loan,
            response.context["loans_page"].object_list,
        )
        self.assertContains(response, self.copy.barcode)
        self.assertNotContains(response, self.second_copy.barcode)

    def test_librarian_circulation_history_supports_status_filters(self):
        returned_loan = self.checkout_student()
        return_loan(
            loan_id=returned_loan.pk,
            returned_by=self.librarian,
        )
        active_loan = checkout_copy(
            borrower=self.lecturer_user,
            barcode=self.second_copy.barcode,
            checked_out_by=self.librarian,
        )
        active_loan.due_date = timezone.localdate() - timedelta(days=1)
        active_loan.save(update_fields=["due_date"])
        self.client.force_login(self.librarian)

        for status, expected in (
            ("active", [active_loan]),
            ("overdue", [active_loan]),
            ("returned", [returned_loan]),
        ):
            with self.subTest(status=status):
                response = self.client.get(
                    reverse("library:circulation_history"),
                    {"status": status},
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    list(response.context["loans_page"].object_list),
                    expected,
                )

    def test_circulation_history_ignores_invalid_status_and_paginates(self):
        checked_out_at = timezone.now()
        loans = [
            LibraryLoan.objects.create(
                borrower=self.student_user,
                copy=self.copy,
                checked_out_by=self.librarian,
                checked_out_at=checked_out_at + timedelta(minutes=index),
                due_date=timezone.localdate(),
                returned_at=checked_out_at + timedelta(minutes=index + 1),
            )
            for index in range(26)
        ]
        self.client.force_login(self.librarian)

        first_page = self.client.get(
            reverse("library:circulation_history"),
            {"status": "not-a-status"},
        )
        second_page = self.client.get(
            reverse("library:circulation_history"),
            {"status": "not-a-status", "page": "2"},
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(first_page.context["status_filter"], "all")
        self.assertEqual(len(first_page.context["loans_page"]), 25)
        self.assertEqual(len(second_page.context["loans_page"]), 1)
        self.assertEqual(
            first_page.context["loans_page"].object_list[0],
            loans[-1],
        )
        self.assertEqual(
            second_page.context["loans_page"].object_list[0],
            loans[0],
        )

    def test_borrower_circulation_history_does_not_search_other_borrowers(self):
        other_loan = checkout_copy(
            borrower=self.lecturer_user,
            barcode=self.second_copy.barcode,
            checked_out_by=self.librarian,
        )
        self.client.force_login(self.student_user)

        response = self.client.get(
            reverse("library:circulation_history"),
            {"q": "library-lecturer"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["is_librarian"])
        self.assertEqual(list(response.context["loans_page"]), [])
        self.assertNotContains(response, other_loan.copy.barcode)

    def test_librarian_reports_show_real_circulation_and_fine_data(self):
        loan = self.checkout_student()
        loan.due_date = timezone.localdate() - timedelta(days=2)
        loan.save(update_fields=["due_date"])
        _, fine = return_loan(
            loan_id=loan.pk,
            returned_by=self.librarian,
        )
        record_fine_transaction(
            fine_id=fine.pk,
            transaction_type=LibraryFineTransaction.Type.PAYMENT,
            amount=Decimal("100.00"),
            recorded_by=self.librarian,
        )
        self.client.force_login(self.librarian)

        response = self.client.get(reverse("library:reports"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_books"], 1)
        self.assertEqual(response.context["total_copies"], 2)
        self.assertEqual(response.context["active_loans"], 0)
        self.assertEqual(response.context["outstanding_fines"], Decimal("100"))
        self.assertEqual(
            response.context["most_borrowed"][0].borrow_count,
            1,
        )
        self.assertContains(response, "Monthly borrowing")

    def test_student_cannot_view_library_reports_or_export_loans(self):
        self.client.force_login(self.student_user)

        report_response = self.client.get(reverse("library:reports"))
        export_response = self.client.get(
            reverse("library:export_loans_csv"),
        )

        self.assertEqual(report_response.status_code, 403)
        self.assertEqual(export_response.status_code, 403)

    def test_loan_csv_export_escapes_spreadsheet_formulas(self):
        unsafe_book = Book.objects.create(
            title="=1+1",
            authors="A. Author",
            isbn="CSV-UNSAFE-1",
            category=self.category,
        )
        unsafe_copy = BookCopy.objects.create(
            book=unsafe_book,
            barcode="@SUM(A1:A2)",
        )
        checkout_copy(
            borrower=self.student_user,
            barcode=unsafe_copy.barcode,
            checked_out_by=self.librarian,
        )
        self.client.force_login(self.librarian)

        response = self.client.get(
            reverse("library:export_loans_csv"),
        )
        rows = list(csv.reader(StringIO(response.content.decode("utf-8"))))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(rows[1][1], "'=1+1")
        self.assertEqual(rows[1][2], "'@SUM(A1:A2)")

    def test_librarian_can_open_copy_label_with_existing_barcode(self):
        self.client.force_login(self.librarian)

        list_response = self.client.get(reverse("library:copy_labels"))
        label_response = self.client.get(
            reverse("library:copy_label", args=[self.copy.pk]),
        )

        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, self.copy.barcode)
        self.assertEqual(label_response.status_code, 200)
        self.assertEqual(label_response.context["copy"], self.copy)
        self.assertTrue(
            label_response.context["barcode_data_uri"].startswith(
                "data:image/svg+xml;base64,"
            )
        )
        self.assertTrue(
            label_response.context["qr_data_uri"].startswith(
                "data:image/svg+xml;base64,"
            )
        )
        self.assertContains(label_response, "Print label")

    def test_students_cannot_access_copy_label_pages(self):
        self.client.force_login(self.student_user)

        list_response = self.client.get(reverse("library:copy_labels"))
        label_response = self.client.get(
            reverse("library:copy_label", args=[self.copy.pk]),
        )

        self.assertEqual(list_response.status_code, 403)
        self.assertEqual(label_response.status_code, 403)

    def test_barcode_generators_validate_copy_identifier_length(self):
        from .barcodes import barcode_data_uri, copy_qr_data_uri

        with self.assertRaises(ValueError):
            barcode_data_uri("")
        with self.assertRaises(ValueError):
            copy_qr_data_uri("x" * 51)
        with self.assertRaises(ValueError):
            barcode_data_uri("copy-\u2603")

    def test_book_copy_rejects_non_ascii_scanner_identifiers(self):
        copy = BookCopy(
            book=self.book,
            barcode="COPY-\u2603",
        )

        with self.assertRaises(ValidationError) as error:
            copy.full_clean()

        self.assertIn("barcode", error.exception.message_dict)

    def test_label_page_handles_legacy_non_ascii_barcode(self):
        copy = BookCopy.objects.create(
            book=self.book,
            barcode="LEGACY-\u2603",
        )
        self.client.force_login(self.librarian)

        response = self.client.get(
            reverse("library:copy_label", args=[copy.pk]),
            follow=True,
        )

        self.assertRedirects(response, reverse("library:copy_labels"))
        self.assertContains(
            response,
            "This copy identifier contains characters Code 128 cannot encode.",
        )


class LibraryHubImportTests(TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.source = Path(self.temporary_directory.name) / "libraryhub.sqlite3"

        connection = sqlite3.connect(self.source)
        try:
            connection.executescript(
                """
                CREATE TABLE catalog_book (
                    id INTEGER PRIMARY KEY,
                    title TEXT,
                    author TEXT,
                    isbn TEXT,
                    genre TEXT,
                    publisher TEXT,
                    published_year INTEGER,
                    description TEXT
                );
                CREATE TABLE catalog_member (id INTEGER PRIMARY KEY);
                CREATE TABLE catalog_borrowrecord (
                    id INTEGER PRIMARY KEY,
                    status TEXT,
                    member_id INTEGER,
                    book_id INTEGER
                );
                CREATE TABLE catalog_reservation (
                    id INTEGER PRIMARY KEY,
                    status TEXT,
                    member_id INTEGER,
                    book_id INTEGER
                );
                CREATE TABLE catalog_payment (
                    id INTEGER PRIMARY KEY,
                    status TEXT,
                    borrow_record_id INTEGER
                );
                INSERT INTO catalog_book
                    (id, title, author, isbn, genre, publisher,
                     published_year, description)
                VALUES
                    (1, 'Imported Library Book', 'A. Writer', '978-TEST-1',
                     'Technology', 'Example Press', 2024, 'Historical metadata'),
                    (2, 'Book Without ISBN', 'B. Writer', NULL,
                     'Reference', '', NULL, '');
                INSERT INTO catalog_member (id) VALUES (1);
                INSERT INTO catalog_borrowrecord
                    (id, status, member_id, book_id)
                VALUES (1, 'BORROWED', 1, 1), (2, 'BORROWED', 999, 999);
                INSERT INTO catalog_reservation
                    (id, status, member_id, book_id)
                VALUES (1, 'PENDING', 1, 1);
                INSERT INTO catalog_payment
                    (id, status, borrow_record_id)
                VALUES (1, 'COMPLETED', 1), (2, 'FAILED', 999);
                """
            )
            connection.commit()
        finally:
            connection.close()

    def test_import_command_defaults_to_read_only_dry_run(self):
        output = StringIO()

        call_command(
            "import_libraryhub",
            source=str(self.source),
            stdout=output,
        )

        self.assertFalse(Book.objects.exists())
        self.assertIn("1 eligible, 1 skipped", output.getvalue())
        self.assertIn("borrow records: 1", output.getvalue())
        self.assertIn("payments: 1", output.getvalue())
        self.assertIn("No UIMS records were changed", output.getvalue())

    def test_commit_imports_only_book_metadata_and_never_legacy_copies(self):
        output = StringIO()

        call_command(
            "import_libraryhub",
            source=str(self.source),
            commit=True,
            stdout=output,
        )

        imported = Book.objects.get(isbn="978-TEST-1")
        self.assertEqual(imported.title, "Imported Library Book")
        self.assertEqual(imported.category.name, "Technology")
        self.assertFalse(BookCopy.objects.filter(book=imported).exists())
        self.assertIn("Imported 1 book metadata record(s)", output.getvalue())

        repeated_output = StringIO()
        call_command(
            "import_libraryhub",
            source=str(self.source),
            stdout=repeated_output,
        )
        self.assertIn("ISBN already exists in UIMS", repeated_output.getvalue())
