import hashlib
import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.signing import TimestampSigner
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import PasswordResetOTP
from accounts.services import (
    RESET_SIGNER_SALT,
    SESSION_EMAIL_KEY,
    SESSION_TOKEN_KEY,
)
from accounts.institutional_emails import (
    generate_student_institutional_email,
    generate_staff_institutional_email,
)

User = get_user_model()


class AdministratorWorkspaceTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.administrator = user_model.objects.create_user(
            username="workspace-admin",
            password="test-password",
            role="ADMIN",
            is_staff=True,
        )
        self.finance_staff = user_model.objects.create_user(
            username="workspace-finance",
            password="test-password",
            role="FINANCE",
            is_staff=True,
        )
        self.nonstaff_administrator = user_model.objects.create_user(
            username="workspace-nonstaff-admin",
            password="test-password",
            role="ADMIN",
        )

    def test_administrator_can_open_workspace(self):
        self.client.force_login(self.administrator)

        response = self.client.get(reverse("administrator_workspace"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Administration workspace")
        for url_name in (
            "admin:index",
            "students:enrolment_report",
            "finance:dashboard",
            "finance:semester_report",
            "library:index",
            "timetable:index",
        ):
            self.assertContains(response, reverse(url_name))

    def test_workspace_rejects_non_administrator_and_nonstaff_admin(self):
        for user in (self.finance_staff, self.nonstaff_administrator):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(
                    reverse("administrator_workspace")
                )
                self.assertEqual(response.status_code, 403)

    def test_dashboard_redirects_administrator_to_workspace(self):
        self.client.force_login(self.administrator)

        response = self.client.get(reverse("dashboard_redirect"))

        self.assertRedirects(
            response,
            reverse("administrator_workspace"),
        )

    def test_accommodation_staff_redirects_to_django_admin(self):
        accommodation_staff = get_user_model().objects.create_user(
            username="workspace-accommodation",
            password="test-password",
            role="ACCOMMODATION",
            is_staff=True,
        )
        self.client.force_login(accommodation_staff)

        response = self.client.get(reverse("dashboard_redirect"))

        self.assertRedirects(response, reverse("admin:index"))

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse("administrator_workspace"))

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('administrator_workspace')}",
        )


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PASSWORD_RESET_OTP_EXPIRY_MINUTES=10,
    PASSWORD_RESET_OTP_MAX_ATTEMPTS=5,
    PASSWORD_RESET_RESEND_COOLDOWN_SECONDS=60,
)
class ForgotPasswordOTPTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="student-johndoe",
            email="mugo.23456@studentskyu.ac.ke",
            password="OriginalPassword#2026",
            role=User.Role.STUDENT,
            must_change_password=True,
        )
        self.request_url = reverse("accounts:password_reset_request")
        self.verify_url = reverse("accounts:password_reset_verify")
        self.confirm_url = reverse("accounts:password_reset_confirm")
        self.login_url = reverse("login")
        mail.outbox.clear()

    def test_institutional_email_generator_formats(self):
        """Verifies institutional email generator for students and staff."""
        self.assertEqual(
            generate_student_institutional_email("Mugo", "CT100/G/31456/26"),
            "mugo.31456@studentskyu.ac.ke",
        )
        self.assertEqual(
            generate_student_institutional_email("Muruga", "CT100/G/23456/26"),
            "muruga.23456@studentskyu.ac.ke",
        )
        self.assertEqual(
            generate_staff_institutional_email("James", "Mwangi"),
            "james.mwangi@kyu.ac.ke",
        )

    def test_login_page_renders_forgot_password_link(self):
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.request_url)
        self.assertContains(response, "Forgot your password?")

    def test_request_otp_unknown_email_prevents_enumeration(self):
        """Unknown identifier returns generic success without creating OTP or sending email."""
        response = self.client.post(
            self.request_url,
            {"identifier": "unknown-nonexistent@studentskyu.ac.ke"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "verification code has been dispatched")
        self.assertEqual(PasswordResetOTP.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_request_otp_registered_email_creates_hashed_otp_and_sends_email(self):
        """Registered active email receives email with 6-digit code and creates hashed record."""
        response = self.client.post(
            self.request_url,
            {"identifier": self.user.email},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertRedirects(response, self.verify_url)

        self.assertEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[0]
        self.assertEqual(sent_email.to, [self.user.email])
        self.assertIn("Verification Code", sent_email.subject)

        otp_match = re.search(r"\b(\d{6})\b", sent_email.body)
        self.assertIsNotNone(otp_match)
        raw_otp = otp_match.group(1)

        otp_record = PasswordResetOTP.objects.filter(user=self.user).first()
        self.assertIsNotNone(otp_record)
        self.assertFalse(otp_record.is_used)
        self.assertEqual(otp_record.attempts, 0)
        self.assertEqual(otp_record.otp_hash, hashlib.sha256(raw_otp.encode("utf-8")).hexdigest())

    def test_request_otp_by_student_admission_number(self):
        """Entering student admission number finds the student and sends OTP to their institutional email."""
        from students.models import Student
        from academics.models import Faculty, Department, Programme

        faculty = Faculty.objects.create(name="Science Faculty", code="SCI_TEST")
        dept = Department.objects.create(faculty=faculty, name="Computing Dept", code="COMP_TEST")
        prog = Programme.objects.create(
            department=dept,
            name="BSc Information Technology",
            code="BSIT_TEST",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=4,
        )
        Student.objects.create(
            user=self.user,
            admission_number="CT100/G/23456/26",
            first_name="Pavis",
            last_name="Mugo",
            email=self.user.email,
            programme=prog,
            admission_year=2026,
            status=Student.Status.ACTIVE,
        )

        response = self.client.post(
            self.request_url,
            {"identifier": "CT100/G/23456/26"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertRedirects(response, self.verify_url)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])

    def test_resend_cooldown_enforced(self):
        """Requesting another OTP within cooldown period is rate-limited."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(PasswordResetOTP.objects.count(), 1)

        response = self.client.post(self.verify_url, {"action": "resend"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please wait")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(PasswordResetOTP.objects.count(), 1)

    def test_resend_after_cooldown_invalidates_prior_otp(self):
        """Resend after cooldown creates new OTP and invalidates prior OTP."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        first_otp = PasswordResetOTP.objects.get(user=self.user)

        PasswordResetOTP.objects.filter(pk=first_otp.pk).update(
            created_at=timezone.now() - timedelta(seconds=65)
        )

        response = self.client.post(self.verify_url, {"action": "resend"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "new 6-digit verification code has been dispatched")

        self.assertEqual(len(mail.outbox), 2)
        first_otp.refresh_from_db()
        self.assertTrue(first_otp.is_used)

        new_otp = PasswordResetOTP.objects.filter(user=self.user, is_used=False).first()
        self.assertIsNotNone(new_otp)
        self.assertNotEqual(new_otp.pk, first_otp.pk)

    def test_verify_valid_otp_succeeds_and_sets_signed_token(self):
        """Submitting correct OTP marks code as used and redirects to confirm page."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        raw_otp = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)

        response = self.client.post(
            self.verify_url,
            {"action": "verify", "otp": raw_otp},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertRedirects(response, self.confirm_url)

        otp_record = PasswordResetOTP.objects.get(user=self.user)
        self.assertTrue(otp_record.is_used)

        session = self.client.session
        self.assertIn(SESSION_TOKEN_KEY, session)

    def test_verify_invalid_otp_increments_attempts(self):
        """Submitting wrong code increments attempts and displays remaining attempts."""
        self.client.post(self.request_url, {"identifier": self.user.email})

        response = self.client.post(
            self.verify_url,
            {"action": "verify", "otp": "000000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid verification code")
        self.assertContains(response, "4 attempts remaining")

        otp_record = PasswordResetOTP.objects.get(user=self.user)
        self.assertEqual(otp_record.attempts, 1)
        self.assertFalse(otp_record.is_used)

    def test_verify_exceeding_max_attempts_invalidates_otp(self):
        """5 incorrect submissions permanently locks and invalidates the OTP."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        otp_record = PasswordResetOTP.objects.get(user=self.user)

        for attempt in range(1, 6):
            response = self.client.post(
                self.verify_url,
                {"action": "verify", "otp": f"{attempt:06d}"},
            )

        self.assertContains(response, "Maximum verification attempts exceeded")
        otp_record.refresh_from_db()
        self.assertEqual(otp_record.attempts, 5)
        self.assertTrue(otp_record.is_used)

    def test_verify_expired_otp_fails(self):
        """OTP older than 10 minutes is rejected as expired."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        raw_otp = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)

        PasswordResetOTP.objects.filter(user=self.user).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        response = self.client.post(
            self.verify_url,
            {"action": "verify", "otp": raw_otp},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The verification code has expired")

    def test_confirm_password_mismatch_rejected(self):
        """Confirming passwords that do not match displays validation error."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        raw_otp = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)
        self.client.post(self.verify_url, {"action": "verify", "otp": raw_otp})

        response = self.client.post(
            self.confirm_url,
            {
                "new_password": "NewSecurePassword#2026",
                "confirm_password": "DifferentPassword#2026",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The two password fields do not match")

    def test_confirm_weak_password_rejected_by_django_validators(self):
        """Passwords failing Django's built-in password validators are rejected."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        raw_otp = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)
        self.client.post(self.verify_url, {"action": "verify", "otp": raw_otp})

        response = self.client.post(
            self.confirm_url,
            {
                "new_password": "12345678",
                "confirm_password": "12345678",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "entirely numeric")

        response2 = self.client.post(
            self.confirm_url,
            {
                "new_password": "abc",
                "confirm_password": "abc",
            },
        )
        self.assertEqual(response2.status_code, 200)
        self.assertContains(response2, "at least 8 characters")

    def test_confirm_successful_reset_flow(self):
        """Full end-to-end: resets password, resets must_change_password, and allows new login."""
        self.client.post(self.request_url, {"identifier": self.user.email})
        raw_otp = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)

        self.client.post(self.verify_url, {"action": "verify", "otp": raw_otp})

        new_pw = "NewStrongPassword#2026!"
        response = self.client.post(
            self.confirm_url,
            {
                "new_password": new_pw,
                "confirm_password": new_pw,
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertRedirects(response, self.login_url)
        self.assertContains(response, "Your password has been reset successfully")

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_pw))
        self.assertFalse(self.user.check_password("OriginalPassword#2026"))
        self.assertFalse(self.user.must_change_password)

        session = self.client.session
        self.assertNotIn(SESSION_EMAIL_KEY, session)
        self.assertNotIn(SESSION_TOKEN_KEY, session)

        login_success = self.client.login(username=self.user.username, password=new_pw)
        self.assertTrue(login_success)

    def test_direct_access_to_confirm_without_verification_denied(self):
        """Attempting to access /accounts/password-reset/confirm/ directly is blocked."""
        response = self.client.get(self.confirm_url)
        self.assertRedirects(response, self.request_url)

    def test_request_otp_routes_to_recovery_email_when_set(self):
        """When student has a recovery_email, OTP is delivered there while institutional email stays primary."""
        from students.models import Student
        from academics.models import Faculty, Department, Programme

        faculty = Faculty.objects.create(name="Engineering Faculty", code="ENG_TEST")
        dept = Department.objects.create(faculty=faculty, name="Software Dept", code="SW_TEST")
        prog = Programme.objects.create(
            department=dept,
            name="BSc Software Engineering",
            code="BSSE_TEST",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=4,
        )
        Student.objects.create(
            user=self.user,
            admission_number="CT100/G/77777/26",
            first_name="Pavis",
            last_name="Mugo",
            email=self.user.email,
            recovery_email="pavis.personal@gmail.com",
            programme=prog,
            admission_year=2026,
            status=Student.Status.ACTIVE,
        )

        response = self.client.post(
            self.request_url,
            {"identifier": "CT100/G/77777/26"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertRedirects(response, self.verify_url)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["pavis.personal@gmail.com"])

        raw_otp = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)
        verify_response = self.client.post(
            self.verify_url,
            {"action": "verify", "otp": raw_otp},
            follow=True,
        )
        self.assertRedirects(verify_response, self.confirm_url)

    def test_browser_helper_endpoints_return_no_content(self):
        """Browser favicon and service-worker requests do not emit 404 errors."""
        self.assertEqual(self.client.get("/favicon.ico").status_code, 204)
        self.assertEqual(self.client.get("/service-worker.js").status_code, 204)
