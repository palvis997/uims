from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import (
    AcademicSemester,
    Course,
    Department,
    Faculty,
    Programme,
    ProgrammeCourse,
)
from finance.models import FeeSchedule, StudentInvoice
from notifications.models import Notification
from finance.services import record_student_payment

from .models import (
    CourseRegistration,
    CourseRegistrationAudit,
    Student,
)
from .views import student_dashboard


class StudentGPAViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.student_user = user_model.objects.create_user(
            username="student-gpa-view",
            password="test-password",
            role="STUDENT",
        )
        faculty = Faculty.objects.create(
            name="Student View Faculty",
            code="SVF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Student View Department",
            code="SVD",
        )
        programme = Programme.objects.create(
            department=department,
            name="Student View Programme",
            code="SVP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=3,
        )
        Student.objects.create(
            user=self.student_user,
            admission_number="SV-001",
            first_name="Student",
            last_name="View",
            email="student-view@example.com",
            programme=programme,
            admission_year=2025,
            status=Student.Status.ACTIVE,
        )

    def test_student_can_view_own_gpa_page(self):
        self.client.force_login(self.student_user)

        response = self.client.get(reverse("students:gpa"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Academic record and GPA")
        self.assertContains(response, "SV-001")
        self.assertContains(response, "No published course results")

    def test_non_student_cannot_view_gpa_page(self):
        lecturer_user = get_user_model().objects.create_user(
            username="non-student-gpa-view",
            password="test-password",
            role="LECTURER",
        )
        self.client.force_login(lecturer_user)

        response = self.client.get(reverse("students:gpa"))

        self.assertEqual(response.status_code, 403)

    def test_inactive_student_cannot_view_dashboard(self):
        self.client.force_login(self.student_user)
        self.student_user.is_active = False
        self.student_user.save(update_fields=["is_active"])

        response = self.client.get(reverse("students:dashboard"))

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('students:dashboard')}",
        )
        request = RequestFactory().get(reverse("students:dashboard"))
        request.user = self.student_user
        with self.assertRaises(PermissionDenied):
            student_dashboard(request)

    def test_student_api_requires_login(self):
        response = self.client.get("/api/v1/students/me/")

        self.assertEqual(response.status_code, 403)

    def test_student_api_returns_only_the_logged_in_student_profile(self):
        self.client.force_login(self.student_user)

        response = self.client.get("/api/v1/students/me/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["admission_number"], "SV-001")
        self.assertEqual(
            response.json()["programme"]["code"],
            "SVP",
        )
        self.assertNotIn("date_of_birth", response.json())

    def test_student_api_exposes_only_published_result_data(self):
        self.client.force_login(self.student_user)

        results_response = self.client.get("/api/v1/students/me/results/")
        gpa_response = self.client.get("/api/v1/students/me/gpa/")

        self.assertEqual(results_response.status_code, 200)
        self.assertEqual(results_response.json(), [])
        self.assertEqual(gpa_response.status_code, 200)
        self.assertIsNone(gpa_response.json()["cumulative"]["gpa"])
        self.assertEqual(gpa_response.json()["semesters"], [])

    def test_non_student_role_cannot_use_student_api(self):
        lecturer_user = get_user_model().objects.create_user(
            username="non-student-api",
            password="test-password",
            role="LECTURER",
        )
        self.client.force_login(lecturer_user)

        response = self.client.get("/api/v1/students/me/")

        self.assertEqual(response.status_code, 403)


class StudentRegistrationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.finance_user = user_model.objects.create_user(
            username="registration-finance",
            password="test-password",
            role="FINANCE",
        )
        self.student_user = user_model.objects.create_user(
            username="student-registration",
            password="test-password",
            role="STUDENT",
        )
        faculty = Faculty.objects.create(
            name="Registration Faculty",
            code="RFAC",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Registration Department",
            code="RDEP",
        )
        programme = Programme.objects.create(
            department=department,
            name="Registration Programme",
            code="RPROG",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=3,
        )
        self.student = Student.objects.create(
            user=self.student_user,
            admission_number="REG-001",
            first_name="Registration",
            last_name="Student",
            email="registration-student@example.com",
            programme=programme,
            admission_year=2025,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )
        today = timezone.localdate()
        self.semester = AcademicSemester.objects.create(
            academic_year="2025/2026",
            semester=1,
            reporting_date=today - timedelta(days=1),
            start_date=today - timedelta(days=1),
            end_date=today + timedelta(days=90),
            is_current=True,
        )
        FeeSchedule.objects.create(
            programme=programme,
            academic_semester=self.semester,
            study_year=1,
            amount="1000.00",
            created_by=self.finance_user,
        )
        course = Course.objects.create(
            department=department,
            title="Registration Course",
            code="REG101",
        )
        self.offering = ProgrammeCourse.objects.create(
            programme=programme,
            course=course,
            academic_year=1,
            semester=1,
        )

    def test_student_registration_creates_audit_record(self):
        record_student_payment(
            student=self.student,
            amount="600.00",
            reference="REG-PAY-600",
            method="MPESA",
            recorded_by=self.finance_user,
        )
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("students:course_registration"),
            {"courses": [str(self.offering.pk)]},
        )

        self.assertEqual(response.status_code, 302)
        registration = CourseRegistration.objects.get(
            student=self.student,
            programme_course=self.offering,
        )
        self.assertEqual(
            registration.status,
            CourseRegistration.Status.REGISTERED,
        )
        self.assertTrue(
            CourseRegistrationAudit.objects.filter(
                course_registration=registration,
                action=CourseRegistrationAudit.Action.REGISTERED,
                performed_by=self.student_user,
            ).exists()
        )
        self.assertTrue(
            StudentInvoice.objects.filter(
                student=self.student,
                academic_semester=self.semester,
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.student_user,
                event_type=Notification.EventType.REGISTRATION,
                title="Course registration successful",
            ).exists()
        )

    def test_registration_is_blocked_until_sixty_percent_is_paid(self):
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("students:course_registration"),
            {"courses": [str(self.offering.pk)]},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "At least KES 600.00")
        self.assertFalse(
            CourseRegistration.objects.filter(student=self.student).exists()
        )
        self.assertTrue(
            StudentInvoice.objects.filter(
                student=self.student,
                academic_semester=self.semester,
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.student_user,
                event_type=Notification.EventType.REGISTRATION,
                title="Course registration could not be completed",
            ).exists()
        )

    def test_registration_page_does_not_issue_invoice_on_get(self):
        self.client.force_login(self.student_user)

        response = self.client.get(
            reverse("students:course_registration")
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            StudentInvoice.objects.filter(
                student=self.student,
                academic_semester=self.semester,
            ).exists()
        )

    def test_student_drop_marks_registration_and_audits_without_deleting(self):
        registration = CourseRegistration.objects.create(
            student=self.student,
            programme_course=self.offering,
            academic_year=1,
            semester=1,
            status=CourseRegistration.Status.REGISTERED,
        )
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse(
                "students:drop_course",
                args=[registration.pk],
            )
        )

        self.assertEqual(response.status_code, 302)
        registration.refresh_from_db()
        self.assertEqual(registration.status, CourseRegistration.Status.DROPPED)
        self.assertTrue(
            CourseRegistrationAudit.objects.filter(
                course_registration=registration,
                action=CourseRegistrationAudit.Action.DROPPED,
                performed_by=self.student_user,
            ).exists()
        )
        self.assertEqual(CourseRegistration.objects.count(), 1)

    def test_drop_course_rejects_non_post_requests(self):
        self.client.force_login(self.student_user)

        response = self.client.get(
            reverse(
                "students:drop_course",
                args=[999],
            )
        )

        self.assertEqual(response.status_code, 405)


class EnrolmentReportTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.registrar = user_model.objects.create_user(
            username="enrolment-registrar",
            password="test-password",
            role="REGISTRAR",
        )
        self.student_user = user_model.objects.create_user(
            username="enrolment-student",
            password="test-password",
            role="STUDENT",
        )
        faculty = Faculty.objects.create(
            name="Enrolment Faculty",
            code="ENRF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Enrolment Department",
            code="ENRD",
        )
        self.programme = Programme.objects.create(
            department=department,
            name="Enrolment Programme",
            code="ENRP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=4,
        )
        course = Course.objects.create(
            department=department,
            title="Enrolment Course",
            code="ENR101",
        )
        self.offering = ProgrammeCourse.objects.create(
            programme=self.programme,
            course=course,
            academic_year=1,
            semester=1,
        )
        today = timezone.localdate()
        self.semester = AcademicSemester.objects.create(
            academic_year="2026/2027",
            semester=1,
            reporting_date=today,
            start_date=today - timedelta(days=10),
            end_date=today + timedelta(days=90),
            is_current=True,
        )
        self.student = Student.objects.create(
            user=self.student_user,
            admission_number="ENR-001",
            first_name="Enrolment",
            last_name="Student",
            email="enrolment-student@example.com",
            programme=self.programme,
            admission_year=today.year,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )
        self.registration = CourseRegistration.objects.create(
            student=self.student,
            programme_course=self.offering,
            academic_year=1,
            semester=1,
            status=CourseRegistration.Status.REGISTERED,
        )

    def create_registration(self, admission_number, status):
        user = get_user_model().objects.create_user(
            username=f"user-{admission_number.lower()}",
            password="test-password",
            role="STUDENT",
        )
        student = Student.objects.create(
            user=user,
            admission_number=admission_number,
            first_name="Enrolment",
            last_name="Student",
            email=f"{admission_number.lower()}@example.com",
            programme=self.programme,
            admission_year=timezone.localdate().year,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )
        return CourseRegistration.objects.create(
            student=student,
            programme_course=self.offering,
            academic_year=1,
            semester=1,
            status=status,
        )

    def test_report_summarizes_course_statuses_and_filters_roster(self):
        self.create_registration(
            "ENR-002",
            CourseRegistration.Status.APPROVED,
        )
        self.client.force_login(self.registrar)
        url = reverse("students:enrolment_report")

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_semester"], self.semester)
        self.assertEqual(len(response.context["summary_rows"]), 1)
        row = response.context["summary_rows"][0]
        self.assertEqual(row["total"], 2)
        self.assertEqual(row["registered"], 1)
        self.assertEqual(row["approved"], 1)
        self.assertEqual(response.context["page_obj"].paginator.count, 2)

        filtered_response = self.client.get(url, {"status": "APPROVED"})
        self.assertEqual(filtered_response.status_code, 200)
        self.assertEqual(
            filtered_response.context["summary_rows"][0]["total"],
            1,
        )
        self.assertEqual(
            filtered_response.context["summary_rows"][0]["approved"],
            1,
        )

    def test_report_uses_selected_semester_date_window_and_csv_sanitizes_text(self):
        outside_registration = self.create_registration(
            "ENR-003",
            CourseRegistration.Status.DROPPED,
        )
        CourseRegistration.objects.filter(
            pk=outside_registration.pk,
        ).update(
            registration_date=timezone.now() - timedelta(days=365),
        )
        self.student.first_name = "=1+1"
        self.student.save(update_fields=["first_name"])
        self.client.force_login(self.registrar)

        response = self.client.get(
            reverse("students:enrolment_report"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["summary_rows"][0]["total"], 1)
        roster_response = self.client.get(
            reverse("students:enrolment_report"),
            {"format": "roster_csv"},
        )
        self.assertEqual(roster_response.status_code, 200)
        self.assertEqual(
            roster_response["Content-Type"],
            "text/csv; charset=utf-8",
        )
        self.assertIn(b"'=1+1", roster_response.content)
        self.assertNotIn(b"ENR-003", roster_response.content)

    def test_report_restricts_access_and_rejects_invalid_filters(self):
        self.client.force_login(self.student_user)
        denied_response = self.client.get(
            reverse("students:enrolment_report"),
        )
        self.assertEqual(denied_response.status_code, 403)

        self.client.force_login(self.registrar)
        invalid_response = self.client.get(
            reverse("students:enrolment_report"),
            {"status": "UNKNOWN"},
        )
        self.assertEqual(invalid_response.status_code, 400)
        self.assertContains(
            invalid_response,
            "Choose a valid registration status.",
            status_code=400,
        )

        summary_response = self.client.get(
            reverse("students:enrolment_report"),
            {"format": "summary_csv"},
        )
        self.assertEqual(summary_response.status_code, 200)
        self.assertIn(b"Registered,Approved,Dropped,Completed", summary_response.content)
