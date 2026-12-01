from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import (
    AcademicSemester,
    Course,
    Department,
    Faculty,
    Lecturer,
    LecturerCourseAssignment,
    Programme,
    ProgrammeCourse,
)
from students.models import CourseRegistration, Student
from notifications.models import Notification

from .models import TimetableRoom, TimetableSlot
from .services import save_timetable_slot


class TimetableTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.registrar = user_model.objects.create_user(
            username="timetable-registrar",
            password="test-password",
            role="REGISTRAR",
        )
        self.admin = user_model.objects.create_user(
            username="timetable-admin",
            password="test-password",
            role="ADMIN",
        )
        self.lecturer_user = user_model.objects.create_user(
            username="timetable-lecturer",
            password="test-password",
            role="LECTURER",
        )
        self.other_lecturer_user = user_model.objects.create_user(
            username="timetable-other-lecturer",
            password="test-password",
            role="LECTURER",
        )
        self.student_user = user_model.objects.create_user(
            username="timetable-student",
            password="test-password",
            role="STUDENT",
        )
        faculty = Faculty.objects.create(
            name="Timetable Faculty",
            code="TTF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Timetable Department",
            code="TTD",
        )
        self.programme = Programme.objects.create(
            department=department,
            name="Timetable Programme",
            code="TTP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=4,
        )
        self.other_programme = Programme.objects.create(
            department=department,
            name="Other Timetable Programme",
            code="TTP2",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=4,
        )
        self.semester = AcademicSemester.objects.create(
            academic_year="2025/2026",
            semester=1,
            reporting_date=timezone.localdate(),
            start_date=timezone.localdate(),
            end_date=timezone.localdate() + timedelta(days=120),
            is_current=True,
        )
        self.lecturer = Lecturer.objects.create(
            user=self.lecturer_user,
            staff_number="TT-001",
            first_name="Timetable",
            last_name="Lecturer",
            email="timetable-lecturer@example.com",
            department=department,
        )
        self.other_lecturer = Lecturer.objects.create(
            user=self.other_lecturer_user,
            staff_number="TT-002",
            first_name="Other",
            last_name="Lecturer",
            email="other-timetable-lecturer@example.com",
            department=department,
        )
        self.course = Course.objects.create(
            department=department,
            title="Timetable Course",
            code="TT101",
        )
        self.other_course = Course.objects.create(
            department=department,
            title="Other Timetable Course",
            code="TT102",
        )
        self.offering = ProgrammeCourse.objects.create(
            programme=self.programme,
            course=self.course,
            academic_year=1,
            semester=1,
        )
        self.second_offering = ProgrammeCourse.objects.create(
            programme=self.programme,
            course=self.other_course,
            academic_year=1,
            semester=1,
        )
        self.other_cohort_offering = ProgrammeCourse.objects.create(
            programme=self.other_programme,
            course=self.course,
            academic_year=1,
            semester=1,
        )
        self.assignment = LecturerCourseAssignment.objects.create(
            lecturer=self.lecturer,
            course=self.course,
            academic_semester=self.semester,
            assigned_by=self.registrar,
        )
        self.other_assignment = LecturerCourseAssignment.objects.create(
            lecturer=self.other_lecturer,
            course=self.other_course,
            academic_semester=self.semester,
            assigned_by=self.registrar,
        )
        self.same_lecturer_assignment = LecturerCourseAssignment.objects.create(
            lecturer=self.lecturer,
            course=self.other_course,
            academic_semester=self.semester,
            assigned_by=self.registrar,
        )
        self.other_cohort_assignment = LecturerCourseAssignment.objects.create(
            lecturer=self.other_lecturer,
            course=self.course,
            academic_semester=self.semester,
            assigned_by=self.registrar,
        )
        self.room = TimetableRoom.objects.create(
            code="TT-R1",
            name="Timetable Room 1",
            capacity=40,
        )
        self.other_room = TimetableRoom.objects.create(
            code="TT-R2",
            name="Timetable Room 2",
            capacity=40,
        )
        self.student = Student.objects.create(
            user=self.student_user,
            admission_number="TT-STU-01",
            first_name="Timetable",
            last_name="Student",
            email="timetable-student@example.com",
            programme=self.programme,
            admission_year=2025,
            current_year_of_study=1,
            status=Student.Status.ACTIVE,
        )

    def make_slot(
        self,
        *,
        assignment=None,
        room=None,
        offerings=None,
        start=time(9, 0),
        end=time(10, 0),
    ):
        slot = TimetableSlot(
            assignment=assignment or self.assignment,
            room=room or self.room,
            weekday=TimetableSlot.Weekday.MONDAY,
            start_time=start,
            end_time=end,
            created_by=self.registrar,
            updated_by=self.registrar,
        )
        return save_timetable_slot(
            slot=slot,
            programme_courses=offerings or [self.offering],
            performed_by=self.registrar,
        )

    def test_saves_a_recurring_slot_and_cohort_associations(self):
        slot = self.make_slot()

        self.assertEqual(slot.assignment, self.assignment)
        self.assertEqual(slot.room, self.room)
        self.assertEqual(list(slot.course_offerings.all()), [self.offering])

    def test_rejects_end_time_not_after_start_time(self):
        with self.assertRaisesMessage(
            ValidationError,
            "The end time must be after the start time.",
        ):
            self.make_slot(start=time(10, 0), end=time(9, 0))

    def test_rejects_room_overlap(self):
        self.make_slot()

        with self.assertRaisesMessage(
            ValidationError,
            f"Room {self.room.code} is already booked",
        ):
            self.make_slot(
                assignment=self.other_assignment,
                offerings=[self.second_offering],
            )

    def test_rejects_lecturer_overlap_even_in_different_rooms(self):
        self.make_slot()

        with self.assertRaisesMessage(
            ValidationError,
            "The lecturer already has a class",
        ):
            self.make_slot(
                assignment=self.same_lecturer_assignment,
                room=self.other_room,
                offerings=[self.second_offering],
            )

    def test_rejects_cohort_overlap_for_different_lecturer_and_room(self):
        self.make_slot()

        with self.assertRaisesMessage(
            ValidationError,
            "A selected programme/year/semester cohort already has a class",
        ):
            self.make_slot(
                assignment=self.other_assignment,
                room=self.other_room,
                offerings=[self.second_offering],
            )

    def test_adjacent_classes_do_not_conflict(self):
        first = self.make_slot()
        second = self.make_slot(
            assignment=self.other_cohort_assignment,
            room=self.other_room,
            offerings=[self.other_cohort_offering],
            start=first.end_time,
            end=time(11, 0),
        )

        self.assertNotEqual(first.pk, second.pk)

    def test_students_see_only_slots_for_their_registered_cohort(self):
        student_slot = self.make_slot()
        other_slot = self.make_slot(
            assignment=self.other_cohort_assignment,
            room=self.other_room,
            offerings=[self.other_cohort_offering],
            start=time(10, 0),
            end=time(11, 0),
        )
        CourseRegistration.objects.create(
            student=self.student,
            programme_course=self.offering,
            academic_year=1,
            semester=1,
            status=CourseRegistration.Status.REGISTERED,
        )
        self.client.force_login(self.student_user)

        response = self.client.get(reverse("timetable:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.course.code)
        self.assertEqual(
            set(response.context["slots"].values_list("pk", flat=True)),
            {student_slot.pk},
        )
        self.assertNotIn(
            other_slot.pk,
            response.context["slots"].values_list("pk", flat=True),
        )

    def test_lecturer_sees_only_own_assigned_slots(self):
        own_slot = self.make_slot()
        self.make_slot(
            assignment=self.other_cohort_assignment,
            room=self.other_room,
            offerings=[self.other_cohort_offering],
            start=time(10, 0),
            end=time(11, 0),
        )
        self.client.force_login(self.lecturer_user)

        response = self.client.get(reverse("timetable:index"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["slots"].values_list("pk", flat=True)),
            [own_slot.pk],
        )

    def test_only_registrar_or_admin_can_create_timetable_slots(self):
        self.client.force_login(self.student_user)

        response = self.client.post(
            reverse("timetable:create_slot"),
            {},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(TimetableSlot.objects.exists())

    def test_registrar_can_create_room(self):
        self.client.force_login(self.registrar)

        response = self.client.post(
            reverse("timetable:create_room"),
            {
                "code": "TT-R3",
                "name": "Timetable Room 3",
                "building": "North",
                "capacity": 24,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(TimetableRoom.objects.filter(code="TT-R3").exists())

    def test_registrar_can_cancel_slot_without_deleting_it(self):
        slot = self.make_slot()
        CourseRegistration.objects.create(
            student=self.student,
            programme_course=self.offering,
            academic_year=1,
            semester=1,
            status=CourseRegistration.Status.REGISTERED,
        )
        self.client.force_login(self.registrar)

        response = self.client.post(
            reverse("timetable:cancel_slot", args=[slot.pk]),
            {"cancellation_note": "Room is being repaired."},
        )

        self.assertRedirects(response, reverse("timetable:index"))
        slot.refresh_from_db()
        self.assertFalse(slot.is_active)
        self.assertEqual(
            slot.cancellation_note,
            "Room is being repaired.",
        )
        self.assertEqual(TimetableSlot.objects.count(), 1)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.lecturer_user,
                event_type=Notification.EventType.TIMETABLE,
                title="A timetable class was cancelled",
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.student_user,
                event_type=Notification.EventType.TIMETABLE,
                title="A timetable class was cancelled",
            ).exists()
        )

    def test_cannot_cancel_slot_without_a_reason(self):
        slot = self.make_slot()
        self.client.force_login(self.registrar)

        response = self.client.post(
            reverse("timetable:cancel_slot", args=[slot.pk]),
            {"cancellation_note": "   "},
        )

        self.assertRedirects(response, reverse("timetable:index"))
        slot.refresh_from_db()
        self.assertTrue(slot.is_active)

    def test_registrar_can_create_slot_from_timetable_form(self):
        CourseRegistration.objects.create(
            student=self.student,
            programme_course=self.offering,
            academic_year=1,
            semester=1,
            status=CourseRegistration.Status.REGISTERED,
        )
        self.client.force_login(self.registrar)

        response = self.client.post(
            reverse("timetable:create_slot"),
            {
                "assignment": self.assignment.pk,
                "course_offerings": [self.offering.pk],
                "weekday": TimetableSlot.Weekday.TUESDAY,
                "start_time": "09:00",
                "end_time": "10:00",
                "room": self.room.pk,
            },
        )

        self.assertRedirects(response, reverse("timetable:index"))
        slot = TimetableSlot.objects.get()
        self.assertEqual(slot.created_by, self.registrar)
        self.assertEqual(
            list(slot.course_offerings.all()),
            [self.offering],
        )
        self.assertEqual(
            Notification.objects.filter(
                event_type=Notification.EventType.TIMETABLE,
                title="A class was added to the timetable",
            ).count(),
            2,
        )

    def test_timetable_form_rejects_cohort_for_wrong_course(self):
        self.client.force_login(self.registrar)

        response = self.client.post(
            reverse("timetable:create_slot"),
            {
                "assignment": self.assignment.pk,
                "course_offerings": [self.second_offering.pk],
                "weekday": TimetableSlot.Weekday.TUESDAY,
                "start_time": "09:00",
                "end_time": "10:00",
                "room": self.room.pk,
            },
        )

        self.assertRedirects(response, reverse("timetable:index"))
        self.assertFalse(TimetableSlot.objects.exists())
