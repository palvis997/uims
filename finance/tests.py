from datetime import date, datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academics.models import (
    AcademicSemester,
    Department,
    Faculty,
    Programme,
)
from students.models import Student
from notifications.models import Notification

from .models import FeeSchedule, StudentInvoice, StudentPayment
from .services import (
    MissingFeeSchedule,
    get_invoice_balance,
    issue_student_invoice,
    record_student_payment,
    record_student_refund,
)
from .views import _require_finance_access, student_account


class SemesterFeeTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.finance_user = user_model.objects.create_user(
            username="finance-officer",
            password="test-password",
            role="FINANCE",
        )
        self.student_user = user_model.objects.create_user(
            username="finance-student",
            password="test-password",
            role="STUDENT",
        )
        faculty = Faculty.objects.create(
            name="Finance Faculty",
            code="FF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Finance Department",
            code="FD",
        )
        self.programme = Programme.objects.create(
            department=department,
            name="Finance Programme",
            code="FP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=3,
        )
        self.student = Student.objects.create(
            user=self.student_user,
            admission_number="FIN-001",
            first_name="Finance",
            last_name="Student",
            email="finance-student@example.com",
            programme=self.programme,
            admission_year=2025,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )
        self.semester_one = AcademicSemester.objects.create(
            academic_year="2025/2026",
            semester=1,
            reporting_date=date(2025, 1, 1),
            start_date=date(2025, 1, 1),
            end_date=date(2025, 6, 30),
        )
        self.semester_two = AcademicSemester.objects.create(
            academic_year="2025/2026",
            semester=2,
            reporting_date=date(2025, 7, 1),
            start_date=date(2025, 7, 1),
            end_date=date(2025, 12, 31),
        )
        self.schedule_one = FeeSchedule.objects.create(
            programme=self.programme,
            academic_semester=self.semester_one,
            study_year=1,
            amount=Decimal("1000.00"),
            created_by=self.finance_user,
        )
        self.schedule_two = FeeSchedule.objects.create(
            programme=self.programme,
            academic_semester=self.semester_two,
            study_year=1,
            amount=Decimal("1000.00"),
            created_by=self.finance_user,
        )

    def issue_invoice(self, semester):
        return issue_student_invoice(
            self.student,
            semester,
            issued_by=self.student_user,
        )

    def record_payment(self, amount, reference):
        return record_student_payment(
            student=self.student,
            amount=Decimal(amount),
            reference=reference,
            method="MPESA",
            recorded_by=self.finance_user,
        )

    def test_registration_gate_requires_sixty_percent_of_invoice(self):
        invoice = self.issue_invoice(self.semester_one)
        self.record_payment("599.99", "PAY-599")

        balance = get_invoice_balance(invoice)

        self.assertEqual(balance.minimum_required, Decimal("600.00"))
        self.assertEqual(balance.amount_paid, Decimal("599.99"))
        self.assertFalse(balance.can_register)

        self.record_payment("0.01", "PAY-001")
        balance = get_invoice_balance(invoice)
        self.assertEqual(balance.amount_paid, Decimal("600.00"))
        self.assertTrue(balance.can_register)

    def test_missing_schedule_does_not_create_an_invoice(self):
        third_semester = AcademicSemester.objects.create(
            academic_year="2026/2027",
            semester=1,
            reporting_date=date(2026, 1, 1),
            start_date=date(2026, 1, 1),
            end_date=date(2026, 6, 30),
        )

        with self.assertRaises(MissingFeeSchedule):
            self.issue_invoice(third_semester)

        self.assertFalse(
            StudentInvoice.objects.filter(
                student=self.student,
                academic_semester=third_semester,
            ).exists()
        )

    def test_refunds_reduce_net_paid_and_cannot_exceed_payment(self):
        invoice = self.issue_invoice(self.semester_one)
        payment = self.record_payment("700.00", "PAY-700")
        record_student_refund(
            payment_id=payment.pk,
            amount=Decimal("150.00"),
            reference="REF-150",
            processed_by=self.finance_user,
        )

        balance = get_invoice_balance(invoice)
        self.assertEqual(balance.amount_paid, Decimal("550.00"))
        self.assertFalse(balance.can_register)

        with self.assertRaises(ValidationError):
            record_student_refund(
                payment_id=payment.pk,
                amount=Decimal("600.00"),
                reference="REF-600",
                processed_by=self.finance_user,
            )

    def test_overpayment_carries_forward_to_the_next_semester_invoice(self):
        prior_invoice = self.issue_invoice(self.semester_one)
        self.record_payment("1600.00", "PAY-1600")
        current_invoice = self.issue_invoice(self.semester_two)

        prior_balance = get_invoice_balance(prior_invoice)
        current_balance = get_invoice_balance(current_invoice)

        self.assertEqual(prior_balance.amount_paid, Decimal("1000.00"))
        self.assertEqual(current_balance.amount_paid, Decimal("600.00"))
        self.assertEqual(current_balance.credit_balance, Decimal("0.00"))
        self.assertTrue(current_balance.can_register)

    def test_invoice_uses_a_fee_amount_snapshot(self):
        invoice = self.issue_invoice(self.semester_one)

        self.assertEqual(invoice.amount_due, Decimal("1000.00"))
        self.schedule_one.amount = Decimal("1200.00")
        with self.assertRaises(ValidationError):
            self.schedule_one.full_clean()

    def test_student_can_view_only_their_own_finance_account(self):
        invoice = self.issue_invoice(self.semester_one)
        self.client.force_login(self.student_user)

        response = self.client.get(reverse("finance:student_account"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, str(invoice.invoice_number))
        self.assertEqual(
            self.client.get(reverse("finance:dashboard")).status_code,
            403,
        )

    def test_student_finance_api_returns_only_own_statement(self):
        invoice = self.issue_invoice(self.semester_one)
        self.client.force_login(self.student_user)

        response = self.client.get("/api/v1/students/me/finance/")

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["currency"], "KES")
        self.assertEqual(data["admission_number"], "FIN-001")
        self.assertEqual(
            data["invoices"][0]["invoice_number"],
            str(invoice.invoice_number),
        )
        self.assertEqual(data["payments"], [])

    def test_student_finance_api_requires_student_role(self):
        self.client.force_login(self.finance_user)

        response = self.client.get("/api/v1/students/me/finance/")

        self.assertEqual(response.status_code, 403)

    def test_finance_user_can_record_a_confirmed_payment(self):
        self.client.force_login(self.finance_user)

        response = self.client.post(
            reverse(
                "finance:record_payment",
                args=[self.student.pk],
            ),
            {
                "reference": "VIEW-PAY-100",
                "method": "MPESA",
                "amount": "100.00",
            },
        )

        self.assertRedirects(
            response,
            reverse("finance:student_detail", args=[self.student.pk]),
        )
        self.assertTrue(
            self.student.payments.filter(reference="VIEW-PAY-100").exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.student_user,
                event_type=Notification.EventType.FINANCE,
                title="Payment recorded",
            ).exists()
        )

    def test_finance_dashboard_redirects_to_finance_workspace(self):
        self.client.force_login(self.finance_user)

        response = self.client.get(reverse("dashboard_redirect"))

        self.assertRedirects(response, reverse("finance:dashboard"))

    def test_inactive_finance_user_cannot_access_finance_workspace(self):
        self.client.force_login(self.finance_user)
        self.finance_user.is_active = False
        self.finance_user.save(update_fields=["is_active"])

        response = self.client.get(reverse("finance:dashboard"))

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('finance:dashboard')}",
        )
        with self.assertRaises(PermissionDenied):
            _require_finance_access(self.finance_user)

    def test_inactive_student_cannot_access_finance_account(self):
        self.client.force_login(self.student_user)
        self.student_user.is_active = False
        self.student_user.save(update_fields=["is_active"])

        response = self.client.get(reverse("finance:student_account"))

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('finance:student_account')}",
        )
        request = RequestFactory().get(reverse("finance:student_account"))
        request.user = self.student_user
        with self.assertRaises(PermissionDenied):
            student_account(request)

    def test_student_cannot_record_a_payment(self):
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse(
                "finance:record_payment",
                args=[self.student.pk],
            ),
            {
                "reference": "FORBIDDEN-PAY",
                "method": "MPESA",
                "amount": "100.00",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            self.student.payments.filter(reference="FORBIDDEN-PAY").exists()
        )

    def test_finance_user_can_process_a_refund(self):
        payment = self.record_payment("200.00", "VIEW-REFUND-PAY")
        self.client.force_login(self.finance_user)

        response = self.client.post(
            reverse(
                "finance:process_refund",
                args=[payment.pk],
            ),
            {
                "reference": "VIEW-REFUND-50",
                "amount": "50.00",
            },
        )

        self.assertRedirects(
            response,
            reverse("finance:student_detail", args=[self.student.pk]),
        )
        self.assertEqual(payment.refunds.get().amount, Decimal("50.00"))
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.student_user,
                event_type=Notification.EventType.FINANCE,
                title="Refund processed",
            ).exists()
        )

    def test_finance_user_can_create_fee_schedule(self):
        new_semester = AcademicSemester.objects.create(
            academic_year="2026/2027",
            semester=1,
            reporting_date=date(2026, 1, 1),
            start_date=date(2026, 1, 1),
            end_date=date(2026, 6, 30),
        )
        self.client.force_login(self.finance_user)

        response = self.client.post(
            reverse("finance:create_fee_schedule"),
            {
                "programme": self.programme.pk,
                "academic_semester": new_semester.pk,
                "study_year": 1,
                "amount": "1100.00",
            },
        )

        self.assertRedirects(response, reverse("finance:dashboard"))
        self.assertTrue(
            FeeSchedule.objects.filter(
                programme=self.programme,
                academic_semester=new_semester,
                study_year=1,
                amount=Decimal("1100.00"),
            ).exists()
        )

    def test_semester_report_uses_current_balances_and_separate_activity(self):
        self.issue_invoice(self.semester_one)
        current_invoice = self.issue_invoice(self.semester_two)
        payment = record_student_payment(
            student=self.student,
            amount=Decimal("1600.00"),
            reference="REPORT-PAY-1600",
            method=StudentPayment.Method.MPESA,
            recorded_by=self.finance_user,
            paid_at=timezone.make_aware(datetime(2025, 8, 1, 12, 0)),
        )
        record_student_refund(
            payment_id=payment.pk,
            amount=Decimal("100.00"),
            reference="REPORT-REF-100",
            processed_by=self.finance_user,
            processed_at=timezone.make_aware(datetime(2025, 9, 1, 12, 0)),
        )
        self.student.first_name = "=1+1"
        self.student.save(update_fields=["first_name"])
        self.client.force_login(self.finance_user)
        report_url = reverse("finance:semester_report")

        response = self.client.get(
            report_url,
            {
                "semester": self.semester_two.pk,
                "programme": self.programme.pk,
                "study_year": 1,
            },
        )

        self.assertEqual(response.status_code, 200)
        totals = response.context["totals"]
        self.assertEqual(totals["invoice_count"], 1)
        self.assertEqual(totals["amount_due"], Decimal("1000.00"))
        self.assertEqual(totals["amount_paid"], Decimal("500.00"))
        self.assertEqual(totals["outstanding"], Decimal("500.00"))
        self.assertEqual(totals["payments"], Decimal("1600.00"))
        self.assertEqual(totals["refunds"], Decimal("100.00"))
        self.assertEqual(
            response.context["payment_summaries"][0]["method_label"],
            "M-Pesa",
        )
        self.assertEqual(
            response.context["refund_summaries"][0]["method_label"],
            "M-Pesa",
        )
        self.assertEqual(
            response.context["invoice_page"][0]["invoice"],
            current_invoice,
        )

        no_match_response = self.client.get(
            report_url,
            {
                "semester": self.semester_two.pk,
                "programme": self.programme.pk,
                "study_year": 2,
            },
        )
        self.assertEqual(no_match_response.status_code, 200)
        self.assertEqual(
            no_match_response.context["totals"]["invoice_count"],
            0,
        )
        self.assertEqual(
            no_match_response.context["totals"]["payments"],
            Decimal("0.00"),
        )

        csv_response = self.client.get(
            report_url,
            {"semester": self.semester_two.pk, "format": "csv"},
        )
        self.assertEqual(csv_response.status_code, 200)
        self.assertEqual(csv_response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(b"'=1+1", csv_response.content)
        self.assertIn(b"REPORT-PAY-1600", csv_response.content)
        self.assertIn(b"REPORT-REF-100", csv_response.content)

    def test_semester_report_access_and_filter_validation(self):
        report_url = reverse("finance:semester_report")
        self.client.force_login(self.student_user)
        student_response = self.client.get(
            report_url,
            {"semester": self.semester_one.pk},
        )
        self.assertEqual(student_response.status_code, 403)

        registrar = get_user_model().objects.create_user(
            username="finance-report-registrar",
            password="test-password",
            role="REGISTRAR",
        )
        self.client.force_login(registrar)
        registrar_response = self.client.get(
            report_url,
            {"semester": self.semester_one.pk},
        )
        self.assertEqual(registrar_response.status_code, 403)

        self.client.force_login(self.finance_user)
        invalid_response = self.client.get(
            report_url,
            {"semester": "invalid"},
        )
        self.assertEqual(invalid_response.status_code, 400)
        self.assertContains(
            invalid_response,
            "Choose a valid academic semester.",
            status_code=400,
        )


class MpesaDarajaIntegrationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.student_user = user_model.objects.create_user(
            username="student-mpesa-test",
            password="test-password",
            role="STUDENT",
        )
        self.other_student_user = user_model.objects.create_user(
            username="student-other-test",
            password="test-password",
            role="STUDENT",
        )
        self.finance_user = user_model.objects.create_user(
            username="finance-admin-test",
            password="test-password",
            role="FINANCE",
        )

        faculty = Faculty.objects.create(name="Tech Faculty", code="TF")
        department = Department.objects.create(faculty=faculty, name="IT Dept", code="ITD")
        self.programme = Programme.objects.create(
            department=department,
            name="BSc IT",
            code="BSIT",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=4,
        )
        self.student = Student.objects.create(
            user=self.student_user,
            admission_number="CT100/TEST/001",
            first_name="Alice",
            last_name="Wanjiku",
            email="alice@example.com",
            phone_number="0712345678",
            programme=self.programme,
            admission_year=2026,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )
        self.other_student = Student.objects.create(
            user=self.other_student_user,
            admission_number="CT100/TEST/002",
            first_name="Bob",
            last_name="Otieno",
            email="bob@example.com",
            phone_number="0722000000",
            programme=self.programme,
            admission_year=2026,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )

        self.semester = AcademicSemester.objects.create(
            academic_year="2026/2027",
            semester=1,
            reporting_date=date(2026, 11, 10),
            start_date=date(2026, 11, 10),
            end_date=date(2027, 2, 28),
            is_current=True,
            registration_open=True,
        )

        self.schedule = FeeSchedule.objects.create(
            programme=self.programme,
            academic_semester=self.semester,
            study_year=1,
            amount=Decimal("10000.00"),
            created_by=self.finance_user,
        )
        self.invoice = issue_student_invoice(self.student, self.semester, self.finance_user)

    def test_phone_normalization(self):
        from finance.daraja import normalize_phone_number
        self.assertEqual(normalize_phone_number("0712345678"), "254712345678")
        self.assertEqual(normalize_phone_number("0112345678"), "254112345678")
        self.assertEqual(normalize_phone_number("+254712345678"), "254712345678")
        self.assertEqual(normalize_phone_number("254712345678"), "254712345678")
        self.assertEqual(normalize_phone_number("712345678"), "254712345678")

        with self.assertRaises(ValidationError):
            normalize_phone_number("0812345678")  # Non-Kenyan prefix
        with self.assertRaises(ValidationError):
            normalize_phone_number("12345")       # Invalid length

    def test_stk_password_generation(self):
        from finance.daraja import generate_stk_password
        pwd = generate_stk_password("174379", "testpasskey", "20261121190000")
        self.assertTrue(len(pwd) > 20)

    @override_settings(
        DARAJA_SIMULATION_MODE=False,
        DARAJA_CONSUMER_KEY="mock_consumer_key",
        DARAJA_CONSUMER_SECRET="mock_consumer_secret",
        DARAJA_PASSKEY="mock_passkey",
        DARAJA_CALLBACK_URL="https://example.com/api/v1/finance/mpesa/callback/",
    )
    @patch("finance.daraja._http_request")
    def test_initiate_stk_push_flow(self, mock_http):
        mock_http.side_effect = [
            # 1. OAuth response
            (200, {"access_token": "mocked-token-123", "expires_in": 3599}),
            # 2. STK push response
            (200, {
                "ResponseCode": "0",
                "ResponseDescription": "Success. Request accepted for processing",
                "MerchantRequestID": "MOCK-MERCHANT-1",
                "CheckoutRequestID": "ws_CO_TEST_001",
                "CustomerMessage": "Success"
            }),
        ]

        from finance.services import initiate_student_mpesa_payment
        payment = initiate_student_mpesa_payment(
            student=self.student,
            phone_number="0712345678",
            amount=Decimal("5000.00"),
            payment_type="TUITION",
            invoice=self.invoice,
        )

        self.assertEqual(payment.status, "PENDING")
        self.assertEqual(payment.checkout_request_id, "ws_CO_TEST_001")
        self.assertEqual(payment.merchant_request_id, "MOCK-MERCHANT-1")
        self.assertEqual(payment.amount, Decimal("5000.00"))

    @override_settings(
        DARAJA_SIMULATION_MODE=True,
    )
    @patch("finance.daraja._trigger_simulated_callback")
    def test_initiate_stk_push_simulation_mode(self, mock_callback_trigger):
        from finance.services import initiate_student_mpesa_payment
        payment = initiate_student_mpesa_payment(
            student=self.student,
            phone_number="0712345678",
            amount=Decimal("2500.00"),
            payment_type="TUITION",
            invoice=self.invoice,
        )

        self.assertEqual(payment.status, "PENDING")
        self.assertTrue(payment.checkout_request_id.startswith("ws_CO_SIM_"))
        self.assertTrue(payment.merchant_request_id.startswith("SIM_"))
        self.assertEqual(payment.amount, Decimal("2500.00"))
        mock_callback_trigger.assert_called_once()

    def test_callback_success_settles_invoice_and_creates_payment(self):
        from finance.models import MpesaOnlinePayment
        from finance.services import process_mpesa_stk_callback

        payment = MpesaOnlinePayment.objects.create(
            student=self.student,
            payment_type="TUITION",
            invoice=self.invoice,
            phone_number="254712345678",
            amount=Decimal("6000.00"),
            account_reference=self.student.admission_number,
            merchant_request_id="MOCK-M-2",
            checkout_request_id="ws_CO_TEST_002",
            status="PENDING",
        )

        callback_payload = {
            "Body": {
                "stkCallback": {
                    "MerchantRequestID": "MOCK-M-2",
                    "CheckoutRequestID": "ws_CO_TEST_002",
                    "ResultCode": 0,
                    "ResultDesc": "The service request is processed successfully.",
                    "CallbackMetadata": {
                        "Item": [
                            {"Name": "Amount", "Value": 6000.00},
                            {"Name": "MpesaReceiptNumber", "Value": "QKH99887711"},
                            {"Name": "TransactionDate", "Value": 20261121191530},
                            {"Name": "PhoneNumber", "Value": 254712345678},
                        ]
                    },
                }
            }
        }

        success, msg, updated = process_mpesa_stk_callback(callback_payload)
        self.assertTrue(success)
        self.assertEqual(updated.status, "SUCCESS")
        self.assertEqual(updated.mpesa_receipt_number, "QKH99887711")
        self.assertIsNotNone(updated.student_payment)

        # Check that invoice balance was reduced
        bal = get_invoice_balance(self.invoice)
        self.assertEqual(bal.amount_paid, Decimal("6000.00"))
        self.assertEqual(bal.amount_due, Decimal("4000.00"))
        self.assertTrue(bal.can_register)

    def test_callback_amount_mismatch_does_not_settle(self):
        from finance.models import MpesaOnlinePayment, StudentPayment
        from finance.services import process_mpesa_stk_callback

        payment = MpesaOnlinePayment.objects.create(
            student=self.student,
            payment_type="TUITION",
            invoice=self.invoice,
            phone_number="254712345678",
            amount=Decimal("6000.00"),
            account_reference=self.student.admission_number,
            merchant_request_id="MOCK-M-MISMATCH",
            checkout_request_id="ws_CO_TEST_MISMATCH",
            status="PENDING",
        )
        callback_payload = {
            "Body": {
                "stkCallback": {
                    "MerchantRequestID": "MOCK-M-MISMATCH",
                    "CheckoutRequestID": "ws_CO_TEST_MISMATCH",
                    "ResultCode": 0,
                    "ResultDesc": "Success",
                    "CallbackMetadata": {
                        "Item": [
                            {"Name": "Amount", "Value": 5999.00},
                            {"Name": "MpesaReceiptNumber", "Value": "QKH_MISMATCH"},
                        ]
                    },
                }
            }
        }

        success, message, updated = process_mpesa_stk_callback(callback_payload)

        self.assertFalse(success)
        self.assertEqual(message, "Callback amount mismatch")
        self.assertEqual(updated.status, MpesaOnlinePayment.Status.FAILED)
        self.assertIsNone(updated.student_payment)
        self.assertFalse(
            StudentPayment.objects.filter(reference="QKH_MISMATCH").exists()
        )

    def test_callback_idempotency_prevents_duplicate_settlement(self):
        from finance.models import MpesaOnlinePayment, StudentPayment
        from finance.services import process_mpesa_stk_callback

        payment = MpesaOnlinePayment.objects.create(
            student=self.student,
            payment_type="TUITION",
            invoice=self.invoice,
            phone_number="254712345678",
            amount=Decimal("3000.00"),
            account_reference=self.student.admission_number,
            merchant_request_id="MOCK-M-3",
            checkout_request_id="ws_CO_TEST_003",
            status="PENDING",
        )

        callback_payload = {
            "Body": {
                "stkCallback": {
                    "MerchantRequestID": "MOCK-M-3",
                    "CheckoutRequestID": "ws_CO_TEST_003",
                    "ResultCode": 0,
                    "ResultDesc": "Success",
                    "CallbackMetadata": {
                        "Item": [
                            {"Name": "Amount", "Value": 3000.00},
                            {"Name": "MpesaReceiptNumber", "Value": "QKH33333333"},
                        ]
                    },
                }
            }
        }

        # First callback
        process_mpesa_stk_callback(callback_payload)
        initial_payments_count = StudentPayment.objects.filter(student=self.student).count()

        # Duplicate callback from Safaricom
        success2, msg2, _ = process_mpesa_stk_callback(callback_payload)
        self.assertTrue(success2)
        self.assertEqual(msg2, "Already settled")

        # Total payments count must not increase
        self.assertEqual(
            StudentPayment.objects.filter(student=self.student).count(),
            initial_payments_count,
        )

    def test_callback_user_cancelled_does_not_settle(self):
        from finance.models import MpesaOnlinePayment, StudentPayment
        from finance.services import process_mpesa_stk_callback

        payment = MpesaOnlinePayment.objects.create(
            student=self.student,
            payment_type="TUITION",
            invoice=self.invoice,
            phone_number="254712345678",
            amount=Decimal("2000.00"),
            account_reference=self.student.admission_number,
            merchant_request_id="MOCK-M-4",
            checkout_request_id="ws_CO_TEST_004",
            status="PENDING",
        )

        cancel_payload = {
            "Body": {
                "stkCallback": {
                    "MerchantRequestID": "MOCK-M-4",
                    "CheckoutRequestID": "ws_CO_TEST_004",
                    "ResultCode": 1032,
                    "ResultDesc": "Request cancelled by user",
                }
            }
        }

        success, msg, updated = process_mpesa_stk_callback(cancel_payload)
        self.assertTrue(success)
        self.assertEqual(updated.status, "CANCELLED")
        self.assertIsNone(updated.student_payment)
        self.assertEqual(StudentPayment.objects.filter(reference="QKH_ANY").count(), 0)

    def test_callback_timeout_does_not_settle(self):
        from finance.models import MpesaOnlinePayment
        from finance.services import process_mpesa_stk_callback

        payment = MpesaOnlinePayment.objects.create(
            student=self.student,
            payment_type="TUITION",
            invoice=self.invoice,
            phone_number="254712345678",
            amount=Decimal("1500.00"),
            account_reference=self.student.admission_number,
            merchant_request_id="MOCK-M-5",
            checkout_request_id="ws_CO_TEST_005",
            status="PENDING",
        )

        timeout_payload = {
            "Body": {
                "stkCallback": {
                    "MerchantRequestID": "MOCK-M-5",
                    "CheckoutRequestID": "ws_CO_TEST_005",
                    "ResultCode": 1037,
                    "ResultDesc": "DS timeout user cannot be reached",
                }
            }
        }

        success, msg, updated = process_mpesa_stk_callback(timeout_payload)
        self.assertTrue(success)
        self.assertEqual(updated.status, "TIMEOUT")
        self.assertIsNone(updated.student_payment)

    def test_security_cross_student_access_denied(self):
        from finance.models import MpesaOnlinePayment
        payment = MpesaOnlinePayment.objects.create(
            student=self.student,
            phone_number="254712345678",
            amount=Decimal("1000.00"),
            account_reference=self.student.admission_number,
            checkout_request_id="ws_CO_TEST_SECURITY",
            status="SUCCESS",
            mpesa_receipt_number="QKH_SECRET_01",
        )

        # Other student tries to query status of Alice's payment
        self.client.force_login(self.other_student_user)
        response = self.client.get(f"/api/v1/finance/mpesa/status/{payment.checkout_request_id}/")
        self.assertEqual(response.status_code, 403)
