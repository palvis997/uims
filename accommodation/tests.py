from datetime import timedelta

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import AcademicSemester, Department, Faculty, Programme
from students.models import Student

from .models import (
    Hostel,
    HostelApplication,
    HostelBed,
    HostelBlock,
    HostelRoom,
)


class HostelInventoryModelTests(TestCase):
    def setUp(self):
        self.hostel = Hostel.objects.create(
            code="NORTH",
            name="North Hostel",
        )
        self.block = HostelBlock.objects.create(
            hostel=self.hostel,
            code="A",
            name="Block A",
        )
        self.room = HostelRoom.objects.create(
            block=self.block,
            room_number="101",
        )

    def test_inventory_hierarchy_and_active_bed_count(self):
        HostelBed.objects.create(room=self.room, bed_number="1")
        HostelBed.objects.create(room=self.room, bed_number="2")
        HostelBed.objects.create(
            room=self.room,
            bed_number="3",
            is_active=False,
        )

        self.assertEqual(self.room.active_bed_count, 2)

    def test_block_codes_are_unique_within_hostel(self):
        HostelBlock.objects.create(
            hostel=self.hostel,
            code="B",
            name="Block B",
        )
        duplicate = HostelBlock(
            hostel=self.hostel,
            code="A",
            name="Duplicate Block",
        )

        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_room_numbers_are_unique_within_block(self):
        duplicate = HostelRoom(
            block=self.block,
            room_number="101",
        )

        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_bed_numbers_are_unique_within_room(self):
        HostelBed.objects.create(room=self.room, bed_number="1")
        duplicate = HostelBed(room=self.room, bed_number="1")

        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_room_floor_cannot_be_negative(self):
        room = HostelRoom(
            block=self.block,
            room_number="B1",
            floor=-1,
        )

        with self.assertRaises(ValidationError):
            room.full_clean()

    def test_inventory_models_are_registered_in_admin(self):
        for model in (Hostel, HostelBlock, HostelRoom, HostelBed):
            with self.subTest(model=model.__name__):
                self.assertIn(model, admin.site._registry)

    def test_room_admin_displays_active_bed_count(self):
        HostelBed.objects.create(room=self.room, bed_number="1")
        HostelBed.objects.create(
            room=self.room,
            bed_number="2",
            is_active=False,
        )
        room_admin = admin.site._registry[HostelRoom]

        room = room_admin.get_queryset(None).get(pk=self.room.pk)

        self.assertEqual(room_admin.active_beds(room), 1)


class HostelApplicationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.student_user = user_model.objects.create_user(
            username="housing-student",
            password="test-password",
            role="STUDENT",
        )
        self.staff_user = user_model.objects.create_user(
            username="housing-officer",
            password="test-password",
            role="ACCOMMODATION",
            is_staff=True,
        )
        faculty = Faculty.objects.create(
            name="Housing Faculty",
            code="HF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Housing Department",
            code="HD",
        )
        programme = Programme.objects.create(
            department=department,
            name="Housing Programme",
            code="HP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=3,
        )
        self.student = Student.objects.create(
            user=self.student_user,
            admission_number="HOUSE-001",
            first_name="Housing",
            last_name="Student",
            email="housing-student@example.com",
            programme=programme,
            admission_year=2025,
            status=Student.Status.ACTIVE,
        )
        today = timezone.localdate()
        self.semester = AcademicSemester.objects.create(
            academic_year=f"{today.year}/{today.year + 1}",
            semester=1,
            reporting_date=today,
            start_date=today,
            end_date=today + timedelta(days=120),
        )
        self.hostel = Hostel.objects.create(
            code="H-NORTH",
            name="North Hostel",
        )

    def test_active_student_can_submit_one_application_with_preference(self):
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("accommodation:applications"),
            {
                "academic_semester": self.semester.pk,
                "preferred_hostel": self.hostel.pk,
            },
        )

        self.assertRedirects(
            response,
            reverse("accommodation:applications"),
        )
        application = HostelApplication.objects.get()
        self.assertEqual(application.student, self.student)
        self.assertEqual(application.academic_semester, self.semester)
        self.assertEqual(application.preferred_hostel, self.hostel)
        self.assertEqual(application.status, HostelApplication.Status.PENDING)
        self.assertIsNone(application.reviewed_by)
        self.assertIsNone(application.reviewed_at)

    def test_active_student_can_submit_without_hostel_preference(self):
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("accommodation:applications"),
            {
                "academic_semester": self.semester.pk,
                "preferred_hostel": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertIsNone(
            HostelApplication.objects.get().preferred_hostel
        )

    def test_student_sees_only_own_application_history(self):
        other_user = get_user_model().objects.create_user(
            username="other-housing-student",
            password="test-password",
            role="STUDENT",
        )
        other_student = Student.objects.create(
            user=other_user,
            admission_number="HOUSE-002",
            first_name="Other",
            last_name="Student",
            email="other-housing-student@example.com",
            programme=self.student.programme,
            admission_year=2025,
            status=Student.Status.ACTIVE,
        )
        HostelApplication.objects.create(
            student=other_student,
            academic_semester=self.semester,
        )
        self.client.force_login(self.student_user)

        response = self.client.get(reverse("accommodation:applications"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You have not submitted any applications.")
        self.assertNotContains(response, "HOUSE-002")

    def test_student_cannot_submit_duplicate_for_same_semester(self):
        existing = HostelApplication.objects.create(
            student=self.student,
            academic_semester=self.semester,
        )
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("accommodation:applications"),
            {"academic_semester": self.semester.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Submit application")
        self.assertEqual(
            HostelApplication.objects.filter(
                student=self.student,
                academic_semester=self.semester,
            ).count(),
            1,
        )
        self.assertEqual(
            response.context["applications"].get(),
            existing,
        )

    def test_inactive_student_profile_cannot_apply(self):
        self.student.status = Student.Status.SUSPENDED
        self.student.save(update_fields=["status"])
        self.client.force_login(self.student_user)

        response = self.client.get(reverse("accommodation:applications"))

        self.assertEqual(response.status_code, 403)

    def test_nonstudent_cannot_apply(self):
        self.client.force_login(self.staff_user)

        response = self.client.get(reverse("accommodation:applications"))

        self.assertEqual(response.status_code, 403)

    def test_review_is_audited_and_pending_status_reopens_same_application(self):
        application = HostelApplication.objects.create(
            student=self.student,
            academic_semester=self.semester,
        )
        application_id = application.pk
        application_admin = admin.site._registry[HostelApplication]
        request = RequestFactory().post("/")
        request.user = self.staff_user

        application.status = HostelApplication.Status.APPROVED
        application.review_note = "Approved; allocation will follow."
        application_admin.save_model(
            request,
            application,
            form=None,
            change=True,
        )

        application.refresh_from_db()
        self.assertEqual(application.reviewed_by, self.staff_user)
        self.assertIsNotNone(application.reviewed_at)
        self.assertEqual(application.status, HostelApplication.Status.APPROVED)

        application.status = HostelApplication.Status.PENDING
        application_admin.save_model(
            request,
            application,
            form=None,
            change=True,
        )

        application.refresh_from_db()
        self.assertEqual(application.pk, application_id)
        self.assertIsNone(application.reviewed_by)
        self.assertIsNone(application.reviewed_at)

    def test_application_admin_is_limited_to_accommodation_staff(self):
        application_admin = admin.site._registry[HostelApplication]
        student_request = RequestFactory().get("/")
        student_request.user = self.student_user
        staff_request = RequestFactory().get("/")
        staff_request.user = self.staff_user

        self.assertFalse(
            application_admin.has_view_permission(student_request)
        )
        self.assertFalse(
            application_admin.has_add_permission(staff_request)
        )
        self.assertFalse(
            application_admin.has_delete_permission(staff_request)
        )
