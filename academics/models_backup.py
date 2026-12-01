
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Faculty(models.Model):
    name = models.CharField(max_length=150, unique=True)
    code = models.CharField(max_length=20, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Department(models.Model):
    faculty = models.ForeignKey(
        Faculty,
        on_delete=models.PROTECT,
        related_name="departments",
    )
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["faculty", "name"],
                name="unique_department_name_per_faculty",
            )
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Programme(models.Model):
    class Qualification(models.TextChoices):
        CERTIFICATE = "CERTIFICATE", "Certificate"
        DIPLOMA = "DIPLOMA", "Diploma"
        BACHELORS = "BACHELORS", "Bachelor's Degree"
        MASTERS = "MASTERS", "Master's Degree"
        DOCTORATE = "DOCTORATE", "Doctorate"

    class StudyMode(models.TextChoices):
        FULL_TIME = "FULL_TIME", "Full-time"
        PART_TIME = "PART_TIME", "Part-time"
        ONLINE = "ONLINE", "Online"
        EVENING = "EVENING", "Evening"

    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="programmes",
    )
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=30, unique=True)
    qualification = models.CharField(
        max_length=20,
        choices=Qualification.choices,
    )
    duration_years = models.PositiveSmallIntegerField()
    study_mode = models.CharField(
        max_length=20,
        choices=StudyMode.choices,
        default=StudyMode.FULL_TIME,
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Course(models.Model):
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="courses",
    )
    title = models.CharField(max_length=200)
    code = models.CharField(max_length=30, unique=True)
    credit_hours = models.PositiveSmallIntegerField(default=3)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.title}"


class ProgrammeCourse(models.Model):

    class Semester(models.IntegerChoices):
        FIRST = 1, "Semester 1"
        SECOND = 2, "Semester 2"
        THIRD = 3, "Semester 3"

    class CourseType(models.TextChoices):
        COMPULSORY = "COMPULSORY", "Compulsory"
        ELECTIVE = "ELECTIVE", "Elective"

    programme = models.ForeignKey(
        Programme,
        on_delete=models.PROTECT,
        related_name="curriculum_courses",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="programme_offerings",
    )
    academic_year = models.PositiveSmallIntegerField()
    semester = models.PositiveSmallIntegerField(
        choices=Semester.choices,
    )
    course_type = models.CharField(
        max_length=20,
        choices=CourseType.choices,
        default=CourseType.COMPULSORY,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["academic_year", "semester", "course__code"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "programme",
                    "course",
                    "academic_year",
                    "semester",
                ],
                name="unique_course_per_programme_period",
            ),
            models.CheckConstraint(
                condition=models.Q(academic_year__gte=1),
                name="programme_course_year_at_least_one",
            ),
        ]

    def __str__(self):
        return (
            f"{self.programme.code} - {self.course.code} "
            f"(Year {self.academic_year}, Semester {self.semester})"
        )


class AcademicSemester(models.Model):

    academic_year = models.CharField(
        max_length=20,
        help_text="Example: 2026/2027",
    )

    semester = models.PositiveSmallIntegerField(
        choices=ProgrammeCourse.Semester.choices,
    )

    reporting_date = models.DateField(
        help_text="Official date students report for this semester.",
    )

    registration_deadline = models.DateField(
        editable=False,
        blank=True,
        null=True,
    )

    start_date = models.DateField()
    end_date = models.DateField()

    is_current = models.BooleanField(default=False)

    registration_open = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_date"]

        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "semester"],
                name="unique_academic_year_semester",
            ),
            models.UniqueConstraint(
                fields=["is_current"],
                condition=models.Q(is_current=True),
                name="only_one_current_academic_semester",
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F("start_date")),
                name="academic_semester_end_after_start",
            ),
        ]

    def save(self, *args, **kwargs):
        self.registration_deadline = self.reporting_date + timedelta(days=20)

        super().save(*args, **kwargs)

    def is_registration_open(self):
        today = timezone.localdate()

        return (
            self.is_current
            and self.registration_open
            and self.reporting_date <= today
            and today <= self.registration_deadline
        )

    def __str__(self):
        return (
            f"{self.academic_year} - "
            f"Semester {self.semester}"
        )

class Lecturer(models.Model):

    class EmploymentStatus(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        ON_LEAVE = "ON_LEAVE", "On Leave"
        INACTIVE = "INACTIVE", "Inactive"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="lecturer_profile",
    )

    staff_number = models.CharField(
        max_length=30,
        unique=True,
    )

    first_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100)

    email = models.EmailField()
    phone_number = models.CharField(max_length=20, blank=True)

    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="lecturers",
    )

    designation = models.CharField(
        max_length=100,
        blank=True,
    )

    employment_status = models.CharField(
        max_length=20,
        choices=EmploymentStatus.choices,
        default=EmploymentStatus.ACTIVE,
    )

    date_joined = models.DateField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["staff_number"]

        indexes = [
            models.Index(fields=["last_name", "first_name"]),
            models.Index(fields=["department", "employment_status"]),
        ]

    def __str__(self):
        return (
            f"{self.staff_number} - "
            f"{self.first_name} {self.last_name}"
        )


class LecturerCourseAssignment(models.Model):

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    lecturer = models.ForeignKey(
        Lecturer,
        on_delete=models.PROTECT,
        related_name="course_assignments",
    )

    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="lecturer_assignments",
    )

    academic_semester = models.ForeignKey(
        AcademicSemester,
        on_delete=models.PROTECT,
        related_name="lecturer_assignments",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="lecturer_course_assignments_created",
    )

    assigned_at = models.DateTimeField(
        auto_now_add=True,
    )

    notes = models.TextField(blank=True)

    class Meta:
        ordering = [
            "-assigned_at",
            "course__code",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "lecturer",
                    "course",
                    "academic_semester",
                ],
                name="unique_lecturer_course_semester",
            ),
        ]

        indexes = [
            models.Index(
                fields=["lecturer", "status"],
            ),
            models.Index(
                fields=["course", "academic_semester"],
            ),
        ]

    def __str__(self):
        return (
            f"{self.lecturer} - "
            f"{self.course.code} - "
            f"{self.academic_semester}"
        )


class AttendanceSession(models.Model):

    assignment = models.ForeignKey(
        LecturerCourseAssignment,
        on_delete=models.PROTECT,
        related_name="attendance_sessions",
    )

    session_date = models.DateField()

    start_time = models.TimeField()

    end_time = models.TimeField(
        null=True,
        blank=True,
    )

    topic = models.CharField(
        max_length=255,
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="attendance_sessions_created",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = [
            "-session_date",
            "-start_time",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "assignment",
                    "session_date",
                    "start_time",
                ],
                name="unique_attendance_assignment_session",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(end_time__isnull=True)
                    | models.Q(end_time__gt=models.F("start_time"))
                ),
                name="attendance_end_after_start",
            ),
        ]

        indexes = [
            models.Index(
                fields=["assignment", "session_date"],
            ),
        ]

    def __str__(self):
        return (
            f"{self.assignment.course.code} - "
            f"{self.session_date} - "
            f"{self.start_time}"
        )


class AttendanceRecord(models.Model):

    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        ABSENT = "ABSENT", "Absent"
        LATE = "LATE", "Late"
        EXCUSED = "EXCUSED", "Excused"

    session = models.ForeignKey(
        AttendanceSession,
        on_delete=models.PROTECT,
        related_name="attendance_records",
    )

    course_registration = models.ForeignKey(
        "students.CourseRegistration",
        on_delete=models.PROTECT,
        related_name="attendance_records",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ABSENT,
    )

    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="attendance_records_marked",
    )

    marked_at = models.DateTimeField(
        auto_now=True,
    )

    notes = models.TextField(
        blank=True,
    )

    class Meta:
        ordering = [
            "course_registration__student__admission_number",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "session",
                    "course_registration",
                ],
                name="unique_student_attendance_per_session",
            ),
        ]

        indexes = [
            models.Index(
                fields=["session", "status"],
            ),
        ]

    def __str__(self):
        return (
            f"{self.course_registration.student.admission_number} - "
            f"{self.session.assignment.course.code} - "
            f"{self.get_status_display()}"
        )
