from datetime import date, time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import (
    AcademicSemester,
    Assessment,
    AttendanceRecord,
    AttendanceSession,
    Course,
    CourseRepeatPolicy,
    CourseResult,
    Department,
    Faculty,
    GradeBand,
    GradingScale,
    Lecturer,
    LecturerCourseAssignment,
    Programme,
    ProgrammeCourse,
    StudentAssessmentMark,
)
from students.models import CourseRegistration, Student
from notifications.models import Notification

from .gpa import calculate_gpa
from .grading import GradingError, calculate_course_results


class CreateAssessmentWeightTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.lecturer_user = user_model.objects.create_user(
            username="lecturer-one",
            password="test-password",
            role="LECTURER",
        )
        self.other_lecturer_user = user_model.objects.create_user(
            username="lecturer-two",
            password="test-password",
            role="LECTURER",
        )

        faculty = Faculty.objects.create(
            name="Test Faculty",
            code="TF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Test Department",
            code="TD",
        )
        self.lecturer = Lecturer.objects.create(
            user=self.lecturer_user,
            staff_number="STAFF-001",
            first_name="Test",
            last_name="Lecturer One",
            email="lecturer-one@example.com",
            department=department,
        )
        self.other_lecturer = Lecturer.objects.create(
            user=self.other_lecturer_user,
            staff_number="STAFF-002",
            first_name="Test",
            last_name="Lecturer Two",
            email="lecturer-two@example.com",
            department=department,
        )

        self.course = Course.objects.create(
            department=department,
            title="Test Course",
            code="TEST101",
        )
        self.other_course = Course.objects.create(
            department=department,
            title="Other Course",
            code="TEST102",
        )
        self.semester = AcademicSemester.objects.create(
            academic_year="2025/2026",
            semester=1,
            reporting_date=date(2025, 1, 1),
            start_date=date(2025, 1, 1),
            end_date=date(2025, 6, 30),
        )
        self.other_semester = AcademicSemester.objects.create(
            academic_year="2025/2026",
            semester=2,
            reporting_date=date(2025, 7, 1),
            start_date=date(2025, 7, 1),
            end_date=date(2025, 12, 31),
        )

        self.assignment = self.create_assignment(
            self.lecturer,
            self.course,
            self.semester,
        )
        self.client.force_login(self.lecturer_user)

    def create_assignment(self, lecturer, course, semester):
        return LecturerCourseAssignment.objects.create(
            lecturer=lecturer,
            course=course,
            academic_semester=semester,
            assigned_by=lecturer.user,
        )

    def create_assessment(self, assignment, weight):
        return Assessment.objects.create(
            assignment=assignment,
            title=f"Existing assessment {assignment.pk}",
            assessment_type=Assessment.AssessmentType.CAT,
            maximum_marks=Decimal("100.00"),
            weight_percentage=Decimal(weight),
            assessment_date=assignment.academic_semester.start_date,
            created_by=assignment.lecturer.user,
        )

    def post_assessment(self, assignment, weight):
        return self.client.post(
            reverse(
                "academics:create_assessment",
                args=[assignment.pk],
            ),
            {
                "title": "New assessment",
                "assessment_type": Assessment.AssessmentType.CAT,
                "maximum_marks": "100.00",
                "weight_percentage": str(weight),
                "assessment_date": assignment.academic_semester.start_date.isoformat(),
                "due_date": "",
                "instructions": "",
            },
        )

    def test_weight_limit_includes_other_lecturers_same_course_and_semester(self):
        other_assignment = self.create_assignment(
            self.other_lecturer,
            self.course,
            self.semester,
        )
        self.create_assessment(other_assignment, "70.00")

        response = self.post_assessment(self.assignment, "40.00")

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Total assessment weight for this course cannot exceed 100%.",
            response.context["form"].errors["weight_percentage"],
        )
        self.assertEqual(Assessment.objects.count(), 1)

    def test_weight_limit_ignores_other_courses_and_semesters(self):
        other_semester_assignment = self.create_assignment(
            self.other_lecturer,
            self.course,
            self.other_semester,
        )
        other_course_assignment = self.create_assignment(
            self.other_lecturer,
            self.other_course,
            self.semester,
        )
        self.create_assessment(other_semester_assignment, "40.00")
        self.create_assessment(other_course_assignment, "40.00")

        response = self.post_assessment(self.assignment, "40.00")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Assessment.objects.count(), 3)
        self.assertTrue(
            Assessment.objects.filter(
                assignment=self.assignment,
                title="New assessment",
                weight_percentage=Decimal("40.00"),
            ).exists()
        )


class GPACalculationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        student_user = user_model.objects.create_user(
            username="gpa-student",
            password="test-password",
            role="STUDENT",
        )
        faculty = Faculty.objects.create(
            name="GPA Faculty",
            code="GF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="GPA Department",
            code="GD",
        )
        programme = Programme.objects.create(
            department=department,
            name="GPA Programme",
            code="GP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=3,
        )
        self.programme = programme
        self.student = Student.objects.create(
            user=student_user,
            admission_number="GPA-001",
            first_name="GPA",
            last_name="Student",
            email="gpa-student@example.com",
            programme=programme,
            admission_year=2025,
            current_year_of_study=2,
            status=Student.Status.ACTIVE,
        )
        course = Course.objects.create(
            department=department,
            title="GPA Course",
            code="GPA101",
            credit_hours=3,
        )
        self.course = course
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
        self.registration_one = self.create_registration(
            programme,
            course,
            academic_year=1,
            semester=1,
        )
        self.registration_two = self.create_registration(
            programme,
            course,
            academic_year=2,
            semester=2,
        )
        grading_scale = GradingScale.objects.create(name="GPA Scale")
        grade_band = GradeBand.objects.create(
            grading_scale=grading_scale,
            minimum_percentage=Decimal("0.00"),
            maximum_percentage=Decimal("100.00"),
            letter_grade="A",
            grade_points=Decimal("4.00"),
        )
        self.grading_scale = grading_scale
        self.grade_band = grade_band

    def create_registration(self, programme, course, academic_year, semester):
        programme_course = ProgrammeCourse.objects.create(
            programme=programme,
            course=course,
            academic_year=academic_year,
            semester=semester,
        )
        return CourseRegistration.objects.create(
            student=self.student,
            programme_course=programme_course,
            academic_year=academic_year,
            semester=semester,
            status=CourseRegistration.Status.COMPLETED,
        )

    def create_result(
        self,
        registration,
        semester,
        grade_points,
        grade_band=None,
        final_percentage="80.00",
        letter_grade="A",
    ):
        return CourseResult.objects.create(
            course_registration=registration,
            academic_semester=semester,
            grading_scale=self.grading_scale,
            grade_band=grade_band or self.grade_band,
            final_percentage=Decimal(final_percentage),
            letter_grade=letter_grade,
            grade_points=Decimal(grade_points),
            credit_hours=registration.programme_course.course.credit_hours,
            assessment_weight_total=Decimal("100.00"),
            is_published=True,
        )

    def test_repeat_without_configured_policy_flags_cumulative_gpa(self):
        self.create_result(
            self.registration_one,
            self.semester_one,
            "4.00",
        )
        self.create_result(
            self.registration_two,
            self.semester_two,
            "2.00",
        )

        result = calculate_gpa(self.student)
        semester_result = calculate_gpa(
            self.student,
            academic_semester=self.semester_two,
        )

        self.assertIsNone(result.gpa)
        self.assertTrue(result.requires_review)
        self.assertEqual(result.repeat_course_codes, ("GPA101",))
        self.assertEqual(semester_result.gpa, Decimal("2.00"))
        self.assertFalse(semester_result.requires_review)

    def test_configured_latest_attempt_policy_preserves_all_attempts(self):
        self.create_result(
            self.registration_one,
            self.semester_one,
            "4.00",
        )
        self.create_result(
            self.registration_two,
            self.semester_two,
            "2.00",
        )
        CourseRepeatPolicy.objects.create(
            rule=CourseRepeatPolicy.Rule.LATEST_ATTEMPT,
        )

        result = calculate_gpa(self.student)

        self.assertEqual(result.gpa, Decimal("2.00"))
        self.assertEqual(result.course_count, 1)
        self.assertEqual(result.repeat_course_codes, ("GPA101",))
        self.assertFalse(result.requires_review)
        self.assertEqual(CourseResult.objects.count(), 2)

    def test_failed_course_is_included_in_credit_weighted_gpa(self):
        self.create_result(
            self.registration_one,
            self.semester_one,
            "4.00",
        )
        self.create_result(
            self.registration_two,
            self.semester_two,
            "2.00",
        )
        failing_course = Course.objects.create(
            department=self.course.department,
            title="Failing GPA Course",
            code="GPA102",
            credit_hours=1,
        )
        failing_registration = self.create_registration(
            self.programme,
            failing_course,
            academic_year=2,
            semester=2,
        )
        failing_grade_band = GradeBand.objects.create(
            grading_scale=self.grading_scale,
            minimum_percentage=Decimal("0.00"),
            maximum_percentage=Decimal("49.99"),
            letter_grade="F",
            grade_points=Decimal("0.00"),
        )
        self.create_result(
            failing_registration,
            self.semester_two,
            "0.00",
            grade_band=failing_grade_band,
            final_percentage="40.00",
            letter_grade="F",
        )
        CourseRepeatPolicy.objects.create(
            rule=CourseRepeatPolicy.Rule.LATEST_ATTEMPT,
        )

        result = calculate_gpa(self.student)

        self.assertEqual(result.gpa, Decimal("1.50"))
        self.assertEqual(result.credit_hours, 4)
        self.assertEqual(result.course_count, 2)


class CourseResultCalculationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.lecturer_user = user_model.objects.create_user(
            username="grading-lecturer",
            password="test-password",
            role="LECTURER",
        )
        student_user = user_model.objects.create_user(
            username="grading-student",
            password="test-password",
            role="STUDENT",
        )
        self.student_user = student_user
        faculty = Faculty.objects.create(
            name="Grading Faculty",
            code="RF",
        )
        department = Department.objects.create(
            faculty=faculty,
            name="Grading Department",
            code="RD",
        )
        programme = Programme.objects.create(
            department=department,
            name="Grading Programme",
            code="RP",
            qualification=Programme.Qualification.BACHELORS,
            duration_years=3,
        )
        course = Course.objects.create(
            department=department,
            title="Grading Course",
            code="RGR101",
            credit_hours=3,
        )
        semester = AcademicSemester.objects.create(
            academic_year="2025/2026",
            semester=1,
            reporting_date=date(2025, 1, 1),
            start_date=date(2025, 1, 1),
            end_date=date(2025, 6, 30),
        )
        lecturer = Lecturer.objects.create(
            user=self.lecturer_user,
            staff_number="GRD-001",
            first_name="Grading",
            last_name="Lecturer",
            email="grading-lecturer@example.com",
            department=department,
        )
        self.assignment = LecturerCourseAssignment.objects.create(
            lecturer=lecturer,
            course=course,
            academic_semester=semester,
            assigned_by=self.lecturer_user,
        )
        student = Student.objects.create(
            user=student_user,
            admission_number="GRD-001",
            first_name="Grading",
            last_name="Student",
            email="grading-student@example.com",
            programme=programme,
            admission_year=2025,
            status=Student.Status.ACTIVE,
        )
        programme_course = ProgrammeCourse.objects.create(
            programme=programme,
            course=course,
            academic_year=1,
            semester=1,
        )
        self.registration = CourseRegistration.objects.create(
            student=student,
            programme_course=programme_course,
            academic_year=1,
            semester=1,
            status=CourseRegistration.Status.APPROVED,
        )
        self.grading_scale = GradingScale.objects.create(
            name="Grading Programme Scale",
            programme=programme,
        )
        GradeBand.objects.create(
            grading_scale=self.grading_scale,
            minimum_percentage=Decimal("0.00"),
            maximum_percentage=Decimal("74.99"),
            letter_grade="C",
            grade_points=Decimal("2.00"),
        )
        GradeBand.objects.create(
            grading_scale=self.grading_scale,
            minimum_percentage=Decimal("75.00"),
            maximum_percentage=Decimal("100.00"),
            letter_grade="A",
            grade_points=Decimal("4.00"),
        )
        self.assessment_one = self.create_assessment(
            "CAT 1",
            "60.00",
            "50.00",
        )
        self.assessment_two = self.create_assessment(
            "Exam",
            "40.00",
            "100.00",
        )

    def create_assessment(self, title, weight, maximum_marks):
        return Assessment.objects.create(
            assignment=self.assignment,
            title=title,
            assessment_type=Assessment.AssessmentType.CAT,
            maximum_marks=Decimal(maximum_marks),
            weight_percentage=Decimal(weight),
            assessment_date=self.assignment.academic_semester.start_date,
            status=Assessment.Status.PUBLISHED,
            created_by=self.lecturer_user,
        )

    def create_mark(self, assessment, marks):
        return StudentAssessmentMark.objects.create(
            assessment=assessment,
            course_registration=self.registration,
            marks_obtained=Decimal(marks),
            marked_by=self.lecturer_user,
            is_published=True,
        )

    def test_calculates_weighted_result_using_programme_grading_scale(self):
        self.create_mark(self.assessment_one, "40.00")
        self.create_mark(self.assessment_two, "70.00")

        results = calculate_course_results(
            self.assignment,
            self.lecturer_user,
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].final_percentage, Decimal("76.00"))
        self.assertEqual(results[0].letter_grade, "A")
        self.assertEqual(results[0].grade_points, Decimal("4.00"))
        self.assertEqual(results[0].assessment_weight_total, Decimal("100.00"))
        self.assertFalse(results[0].is_published)

    def test_requires_every_assessment_to_be_published(self):
        self.assessment_two.status = Assessment.Status.DRAFT
        self.assessment_two.save(update_fields=["status", "updated_at"])
        self.create_mark(self.assessment_one, "40.00")
        self.create_mark(self.assessment_two, "70.00")

        with self.assertRaisesMessage(
            GradingError,
            "Publish every assessment before calculating course results.",
        ):
            calculate_course_results(self.assignment, self.lecturer_user)

        self.assertFalse(CourseResult.objects.exists())

    def test_requires_published_marks_for_every_assessment(self):
        self.create_mark(self.assessment_one, "40.00")

        with self.assertRaisesMessage(
            GradingError,
            "Published marks are missing for: GRD-001.",
        ):
            calculate_course_results(self.assignment, self.lecturer_user)

        self.assertFalse(CourseResult.objects.exists())

    def test_requires_assessment_weights_to_equal_one_hundred(self):
        self.assessment_two.weight_percentage = Decimal("30.00")
        self.assessment_two.save(update_fields=["weight_percentage"])
        self.create_mark(self.assessment_one, "40.00")
        self.create_mark(self.assessment_two, "70.00")

        with self.assertRaisesMessage(
            GradingError,
            "Published assessment weights must total exactly 100%.",
        ):
            calculate_course_results(self.assignment, self.lecturer_user)

        self.assertFalse(CourseResult.objects.exists())

    def test_assigned_lecturer_can_view_and_calculate_final_results(self):
        self.client.force_login(self.lecturer_user)
        results_url = reverse(
            "academics:course_results",
            args=[self.assignment.pk],
        )
        response = self.client.get(results_url)
        self.assertEqual(response.status_code, 200)

        self.create_mark(self.assessment_one, "40.00")
        self.create_mark(self.assessment_two, "70.00")
        response = self.client.post(
            reverse(
                "academics:calculate_course_results",
                args=[self.assignment.pk],
            )
        )

        self.assertEqual(response.status_code, 302)
        result = CourseResult.objects.get(
            course_registration=self.registration,
        )
        self.assertFalse(result.is_published)

    def test_registrar_can_publish_complete_final_results(self):
        self.create_mark(self.assessment_one, "40.00")
        self.create_mark(self.assessment_two, "70.00")
        result = calculate_course_results(
            self.assignment,
            self.lecturer_user,
        )[0]
        registrar = get_user_model().objects.create_user(
            username="results-registrar",
            password="test-password",
            role="REGISTRAR",
        )
        self.client.force_login(registrar)

        response = self.client.post(
            reverse(
                "academics:publish_course_results",
                args=[self.assignment.pk],
            )
        )

        self.assertEqual(response.status_code, 302)
        result.refresh_from_db()
        self.assertTrue(result.is_published)
        self.assertEqual(result.published_by, registrar)
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.student_user,
                event_type=Notification.EventType.GRADES,
            ).count(),
            1,
        )

        self.client.force_login(self.student_user)
        student_response = self.client.get(reverse("students:gpa"))

        self.assertEqual(student_response.status_code, 200)
        self.assertContains(student_response, "RGR101")
        self.assertContains(student_response, "4.00")

    def test_student_cannot_access_staff_final_results(self):
        self.client.force_login(self.student_user)

        response = self.client.get(
            reverse(
                "academics:course_results",
                args=[self.assignment.pk],
            )
        )

        self.assertEqual(response.status_code, 403)

    def test_attendance_report_calculates_rate_and_applies_date_range(self):
        statuses = [
            AttendanceRecord.Status.PRESENT,
            AttendanceRecord.Status.LATE,
            AttendanceRecord.Status.ABSENT,
            AttendanceRecord.Status.EXCUSED,
        ]
        for day_offset, status in enumerate(statuses):
            session = AttendanceSession.objects.create(
                assignment=self.assignment,
                session_date=date(2025, 3, 10 + day_offset),
                start_time=time(9, 0),
                created_by=self.lecturer_user,
            )
            AttendanceRecord.objects.create(
                session=session,
                course_registration=self.registration,
                status=status,
                marked_by=self.lecturer_user,
            )

        self.client.force_login(self.lecturer_user)
        url = reverse(
            "academics:attendance_report",
            args=[self.assignment.pk],
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["session_count"], 4)
        self.assertEqual(
            response.context["summaries"][0]["eligible_sessions"],
            3,
        )
        self.assertEqual(
            response.context["summaries"][0]["attendance_rate"],
            Decimal("66.67"),
        )
        self.assertEqual(len(response.context["records"]), 4)

        filtered_response = self.client.get(
            url,
            {"start_date": "2025-03-11", "end_date": "2025-03-13"},
        )
        self.assertEqual(filtered_response.status_code, 200)
        self.assertEqual(filtered_response.context["session_count"], 3)
        self.assertEqual(
            filtered_response.context["summaries"][0]["attendance_rate"],
            Decimal("50.00"),
        )

    def test_attendance_report_rejects_invalid_date_range(self):
        self.client.force_login(self.lecturer_user)

        response = self.client.get(
            reverse(
                "academics:attendance_report",
                args=[self.assignment.pk],
            ),
            {
                "start_date": "2025-03-20",
                "end_date": "2025-03-10",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertContains(
            response,
            "The start date must be on or before the end date.",
            status_code=400,
        )

    def test_attendance_csv_is_scoped_and_escapes_formula_values(self):
        self.registration.student.first_name = "=1+1"
        self.registration.student.save(update_fields=["first_name"])
        session = AttendanceSession.objects.create(
            assignment=self.assignment,
            session_date=date(2025, 3, 10),
            start_time=time(9, 0),
            created_by=self.lecturer_user,
        )
        AttendanceRecord.objects.create(
            session=session,
            course_registration=self.registration,
            status=AttendanceRecord.Status.PRESENT,
            marked_by=self.lecturer_user,
        )
        self.client.force_login(self.lecturer_user)

        response = self.client.get(
            reverse(
                "academics:attendance_report",
                args=[self.assignment.pk],
            ),
            {"format": "summary_csv"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(b"'=1+1", response.content)

        detail_response = self.client.get(
            reverse(
                "academics:attendance_report",
                args=[self.assignment.pk],
            ),
            {"format": "detail_csv"},
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertIn(b"Session date,Start time,Course code", detail_response.content)

        registrar = get_user_model().objects.create_user(
            username="attendance-registrar",
            password="test-password",
            role="REGISTRAR",
        )
        self.client.force_login(registrar)
        registrar_response = self.client.get(
            reverse(
                "academics:attendance_report",
                args=[self.assignment.pk],
            )
        )
        self.assertEqual(registrar_response.status_code, 200)

        finance_user = get_user_model().objects.create_user(
            username="attendance-finance",
            password="test-password",
            role="FINANCE",
        )
        self.client.force_login(finance_user)
        denied_response = self.client.get(
            reverse(
                "academics:attendance_report",
                args=[self.assignment.pk],
            )
        )
        self.assertEqual(denied_response.status_code, 403)

    def test_create_attendance_session_adds_absent_records(self):
        self.client.force_login(self.lecturer_user)

        response = self.client.post(
            reverse(
                "academics:create_attendance_session",
                args=[self.assignment.pk],
            ),
            {
                "session_date": "2025-03-10",
                "start_time": "09:00",
                "end_time": "",
                "topic": "Test topic",
            },
        )

        self.assertEqual(response.status_code, 302)
        session = AttendanceSession.objects.get(
            assignment=self.assignment,
            session_date=date(2025, 3, 10),
            start_time=time(9, 0),
        )
        attendance = AttendanceRecord.objects.get(
            session=session,
            course_registration=self.registration,
        )
        self.assertEqual(attendance.status, AttendanceRecord.Status.ABSENT)

    def test_attendance_marking_updates_only_assignment_session_records(self):
        session = AttendanceSession.objects.create(
            assignment=self.assignment,
            session_date=date(2025, 3, 10),
            start_time=time(9, 0),
            created_by=self.lecturer_user,
        )
        attendance = AttendanceRecord.objects.create(
            session=session,
            course_registration=self.registration,
            status=AttendanceRecord.Status.ABSENT,
            marked_by=self.lecturer_user,
        )
        self.client.force_login(self.lecturer_user)

        response = self.client.post(
            reverse(
                "academics:mark_attendance",
                args=[session.pk],
            ),
            {
                f"status_{attendance.pk}": AttendanceRecord.Status.PRESENT,
                f"notes_{attendance.pk}": "Present for class",
            },
        )

        self.assertEqual(response.status_code, 302)
        attendance.refresh_from_db()
        self.assertEqual(attendance.status, AttendanceRecord.Status.PRESENT)
        self.assertEqual(attendance.notes, "Present for class")
        self.assertEqual(attendance.marked_by, self.lecturer_user)

    def test_attendance_sessions_page_exposes_accessible_table_and_actions(self):
        AttendanceSession.objects.create(
            assignment=self.assignment,
            session_date=date(2025, 3, 10),
            start_time=time(9, 0),
            topic="Integration testing",
            created_by=self.lecturer_user,
        )
        self.client.force_login(self.lecturer_user)

        response = self.client.get(
            reverse(
                "academics:attendance_sessions",
                args=[self.assignment.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Recorded attendance sessions for RGR101")
        self.assertContains(response, 'role="region"')
        self.assertContains(response, 'tabindex="0"')
        self.assertContains(response, 'scope="col"')
        self.assertContains(response, 'scope="row"')
        self.assertContains(
            response,
            "Open attendance register for RGR101 on 10 Mar 2025",
        )
        self.assertContains(response, "Integration testing")

    def test_unassigned_lecturer_cannot_view_attendance(self):
        unassigned_lecturer = get_user_model().objects.create_user(
            username="unassigned-lecturer",
            password="test-password",
            role="LECTURER",
        )
        Lecturer.objects.create(
            user=unassigned_lecturer,
            staff_number="GRD-UNASSIGNED",
            first_name="Unassigned",
            last_name="Lecturer",
            email="unassigned-lecturer@example.com",
            department=self.assignment.lecturer.department,
        )
        self.client.force_login(unassigned_lecturer)

        response = self.client.get(
            reverse(
                "academics:attendance_sessions",
                args=[self.assignment.pk],
            )
        )

        self.assertEqual(response.status_code, 403)
        report_response = self.client.get(
            reverse(
                "academics:attendance_report",
                args=[self.assignment.pk],
            )
        )
        self.assertEqual(report_response.status_code, 403)
