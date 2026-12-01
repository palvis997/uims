
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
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
    recovery_email = models.EmailField(
        blank=True,
        default="",
        help_text="Personal recovery email for receiving password reset OTPs.",
    )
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


class Assessment(models.Model):

    class AssessmentType(models.TextChoices):
        CAT = "CAT", "Continuous Assessment Test"
        ASSIGNMENT = "ASSIGNMENT", "Assignment"
        EXAM = "EXAM", "Final Examination"
        PRACTICAL = "PRACTICAL", "Practical"
        PROJECT = "PROJECT", "Project"
        QUIZ = "QUIZ", "Quiz"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PUBLISHED = "PUBLISHED", "Published"
        CLOSED = "CLOSED", "Closed"

    assignment = models.ForeignKey(
        LecturerCourseAssignment,
        on_delete=models.PROTECT,
        related_name="assessments",
    )

    title = models.CharField(max_length=200)

    assessment_type = models.CharField(
        max_length=20,
        choices=AssessmentType.choices,
    )

    maximum_marks = models.DecimalField(
        max_digits=7,
        decimal_places=2,
    )

    weight_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        help_text="Contribution to the final course result.",
    )

    assessment_date = models.DateField()

    due_date = models.DateField(
        null=True,
        blank=True,
    )

    instructions = models.TextField(blank=True)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assessments_created",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["assessment_date", "title"]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(maximum_marks__gt=0),
                name="assessment_maximum_marks_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(weight_percentage__gt=0)
                    & models.Q(weight_percentage__lte=100)
                ),
                name="assessment_weight_between_zero_and_100",
            ),
        ]

        indexes = [
            models.Index(fields=["assignment", "status"]),
            models.Index(fields=["assessment_date"]),
        ]

    def __str__(self):
        return (
            f"{self.assignment.course.code} - "
            f"{self.title}"
        )


class StudentAssessmentMark(models.Model):

    assessment = models.ForeignKey(
        Assessment,
        on_delete=models.PROTECT,
        related_name="student_marks",
    )

    course_registration = models.ForeignKey(
        "students.CourseRegistration",
        on_delete=models.PROTECT,
        related_name="assessment_marks",
    )

    marks_obtained = models.DecimalField(
        max_digits=7,
        decimal_places=2,
    )

    feedback = models.TextField(blank=True)

    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_assessment_marks_entered",
    )

    is_published = models.BooleanField(default=False)

    marked_at = models.DateTimeField(auto_now=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [
            "course_registration__student__admission_number",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "assessment",
                    "course_registration",
                ],
                name="unique_student_mark_per_assessment",
            ),
            models.CheckConstraint(
                condition=models.Q(marks_obtained__gte=0),
                name="assessment_marks_non_negative",
            ),
        ]

        indexes = [
            models.Index(fields=["assessment", "is_published"]),
        ]

    def __str__(self):
        return (
            f"{self.course_registration.student.admission_number} - "
            f"{self.assessment.title} - "
            f"{self.marks_obtained}"
        )

    def clean(self):
        from django.core.exceptions import ValidationError

        super().clean()

        if self.assessment_id and self.course_registration_id:

            assessment_course = self.assessment.assignment.course_id

            registration_course = (
                self.course_registration.programme_course.course_id
            )

            if assessment_course != registration_course:
                raise ValidationError({
                    "course_registration":
                    "This student is not registered for the assessment course."
                })

            if self.marks_obtained > self.assessment.maximum_marks:
                raise ValidationError({
                    "marks_obtained":
                    "Marks cannot exceed the assessment maximum marks."
                })


# =========================================================
# GRADING AND GPA MANAGEMENT
# =========================================================


class GradingScale(models.Model):
    """
    Configurable grading scale.

    A grading scale can apply to:
    1. The entire university.
    2. A specific qualification.
    3. A specific academic programme.
    """

    name = models.CharField(max_length=100)

    qualification = models.CharField(
        max_length=20,
        choices=Programme.Qualification.choices,
        null=True,
        blank=True,
    )

    programme = models.ForeignKey(
        Programme,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="grading_scales",
    )

    is_active = models.BooleanField(default=True)

    description = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def clean(self):
        super().clean()

        if self.programme_id and self.qualification:
            raise ValidationError(
                "A grading scale cannot be assigned to both "
                "a specific programme and a qualification."
            )

        if not self.is_active:
            return

        existing = GradingScale.objects.filter(is_active=True)

        if self.pk:
            existing = existing.exclude(pk=self.pk)

        if self.programme_id:
            existing = existing.filter(
                programme_id=self.programme_id,
            )
        elif self.qualification:
            existing = existing.filter(
                programme__isnull=True,
                qualification=self.qualification,
            )
        else:
            existing = existing.filter(
                programme__isnull=True,
                qualification__isnull=True,
            )

        if existing.exists():
            raise ValidationError(
                "An active grading scale already exists for this scope."
            )

    def __str__(self):
        if self.programme_id:
            scope = self.programme.code
        elif self.qualification:
            scope = self.get_qualification_display()
        else:
            scope = "University-wide"

        return f"{self.name} ({scope})"


class GradeBand(models.Model):
    """
    Defines a percentage range, letter grade and grade points.
    """

    grading_scale = models.ForeignKey(
        GradingScale,
        on_delete=models.PROTECT,
        related_name="grade_bands",
    )

    minimum_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
    )

    maximum_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
    )

    letter_grade = models.CharField(max_length=5)

    grade_points = models.DecimalField(
        max_digits=4,
        decimal_places=2,
    )

    description = models.CharField(
        max_length=150,
        blank=True,
    )

    class Meta:
        ordering = ["-minimum_percentage"]

        constraints = [
            models.UniqueConstraint(
                fields=["grading_scale", "letter_grade"],
                name="unique_grade_letter_per_scale",
            ),
            models.CheckConstraint(
                condition=models.Q(minimum_percentage__gte=0),
                name="grade_minimum_not_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(maximum_percentage__lte=100),
                name="grade_maximum_not_above_100",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    maximum_percentage__gte=models.F(
                        "minimum_percentage"
                    )
                ),
                name="grade_maximum_not_below_minimum",
            ),
            models.CheckConstraint(
                condition=models.Q(grade_points__gte=0),
                name="grade_points_not_negative",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.minimum_percentage is None
            or self.maximum_percentage is None
            or not self.grading_scale_id
        ):
            return

        if self.minimum_percentage > self.maximum_percentage:
            raise ValidationError(
                "Maximum percentage cannot be below minimum percentage."
            )

        overlapping = GradeBand.objects.filter(
            grading_scale_id=self.grading_scale_id,
            minimum_percentage__lte=self.maximum_percentage,
            maximum_percentage__gte=self.minimum_percentage,
        )

        if self.pk:
            overlapping = overlapping.exclude(pk=self.pk)

        if overlapping.exists():
            raise ValidationError(
                "This percentage range overlaps an existing grade band."
            )

    def __str__(self):
        return (
            f"{self.letter_grade} "
            f"({self.minimum_percentage}% - "
            f"{self.maximum_percentage}%)"
        )


class CourseResult(models.Model):
    """
    Stores a calculated final result for one student course registration.

    Grade values are stored as snapshots to preserve historical results
    if grading scales are changed later.
    """

    course_registration = models.OneToOneField(
        "students.CourseRegistration",
        on_delete=models.PROTECT,
        related_name="course_result",
    )

    academic_semester = models.ForeignKey(
        AcademicSemester,
        on_delete=models.PROTECT,
        related_name="course_results",
    )

    grading_scale = models.ForeignKey(
        GradingScale,
        on_delete=models.PROTECT,
        related_name="course_results",
    )

    grade_band = models.ForeignKey(
        GradeBand,
        on_delete=models.PROTECT,
        related_name="course_results",
    )

    final_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
    )

    letter_grade = models.CharField(max_length=5)

    grade_points = models.DecimalField(
        max_digits=4,
        decimal_places=2,
    )

    credit_hours = models.PositiveSmallIntegerField()

    assessment_weight_total = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0,
    )

    is_published = models.BooleanField(default=False)

    calculated_at = models.DateTimeField(auto_now=True)

    calculated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="course_results_calculated",
    )

    published_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="course_results_published",
    )

    class Meta:
        ordering = [
            "course_registration__student__admission_number",
        ]

        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(final_percentage__gte=0)
                    & models.Q(final_percentage__lte=100)
                ),
                name="course_result_percentage_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(grade_points__gte=0),
                name="course_result_grade_points_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(credit_hours__gt=0),
                name="course_result_credit_hours_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(assessment_weight_total__gte=0)
                    & models.Q(assessment_weight_total__lte=100)
                ),
                name="course_result_weight_total_valid",
            ),
        ]

        indexes = [
            models.Index(
                fields=["academic_semester", "is_published"],
            ),
            models.Index(
                fields=["letter_grade"],
            ),
        ]

    def clean(self):
        super().clean()

        if not self.course_registration_id:
            return

        registration = self.course_registration

        if registration.status == "DROPPED":
            raise ValidationError(
                "Dropped course registrations cannot receive final results."
            )

        if (
            self.academic_semester_id
            and registration.semester != self.academic_semester.semester
        ):
            raise ValidationError(
                "The academic semester does not match the course registration."
            )

        if self.grade_band_id and self.grading_scale_id:

            if self.grade_band.grading_scale_id != self.grading_scale_id:
                raise ValidationError(
                    "The selected grade band does not belong "
                    "to the selected grading scale."
                )

            if not (
                self.grade_band.minimum_percentage
                <= self.final_percentage
                <= self.grade_band.maximum_percentage
            ):
                raise ValidationError(
                    "The final percentage does not fall within "
                    "the selected grade band."
                )

    def __str__(self):
        return (
            f"{self.course_registration.student.admission_number} - "
            f"{self.course_registration.programme_course.course.code} - "
            f"{self.letter_grade}"
        )


class CourseRepeatPolicy(models.Model):
    class Rule(models.TextChoices):
        LATEST_ATTEMPT = "LATEST_ATTEMPT", "Latest attempt replaces earlier attempts"

    singleton = models.PositiveSmallIntegerField(
        default=1,
        unique=True,
        editable=False,
    )

    rule = models.CharField(
        max_length=30,
        choices=Rule.choices,
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(singleton=1),
                name="course_repeat_policy_singleton",
            ),
        ]

    def __str__(self):
        return self.get_rule_display()
