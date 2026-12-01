
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Student(models.Model):

    class Gender(models.TextChoices):
        MALE = "MALE", "Male"
        FEMALE = "FEMALE", "Female"
        OTHER = "OTHER", "Other"
        NOT_SPECIFIED = "NOT_SPECIFIED", "Prefer not to say"

    class Status(models.TextChoices):
        APPLICANT = "APPLICANT", "Applicant"
        ACTIVE = "ACTIVE", "Active"
        DEFERRED = "DEFERRED", "Deferred"
        SUSPENDED = "SUSPENDED", "Suspended"
        COMPLETED = "COMPLETED", "Completed"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_profile",
    )

    admission_number = models.CharField(
        max_length=30,
        unique=True,
    )

    first_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100)

    date_of_birth = models.DateField(
        null=True,
        blank=True,
    )

    gender = models.CharField(
        max_length=20,
        choices=Gender.choices,
        default=Gender.NOT_SPECIFIED,
    )

    email = models.EmailField()
    recovery_email = models.EmailField(
        blank=True,
        default="",
        help_text="Personal recovery email for receiving password reset OTPs.",
    )
    phone_number = models.CharField(max_length=20, blank=True)
    postal_address = models.CharField(max_length=255, blank=True)

    programme = models.ForeignKey(
        "academics.Programme",
        on_delete=models.PROTECT,
        related_name="students",
    )

    admission_date = models.DateField(
        default=timezone.localdate,
    )

    admission_year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(2000)],
    )

    current_year_of_study = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="Current academic year assigned by the Registrar.",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.APPLICANT,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["admission_number"]

        indexes = [
            models.Index(fields=["last_name", "first_name"]),
            models.Index(fields=["status", "programme"]),
            models.Index(fields=["admission_year"]),
        ]

    def __str__(self):
        return (
            f"{self.admission_number} - "
            f"{self.first_name} {self.last_name}"
        )


class CourseRegistration(models.Model):

    class Status(models.TextChoices):
        REGISTERED = "REGISTERED", "Registered"
        APPROVED = "APPROVED", "Approved"
        DROPPED = "DROPPED", "Dropped"
        COMPLETED = "COMPLETED", "Completed"

    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="course_registrations",
    )

    programme_course = models.ForeignKey(
        "academics.ProgrammeCourse",
        on_delete=models.PROTECT,
        related_name="student_registrations",
    )

    academic_year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
    )

    semester = models.PositiveSmallIntegerField(
        choices=[
            (1, "Semester 1"),
            (2, "Semester 2"),
            (3, "Semester 3"),
        ],
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.REGISTERED,
    )

    registration_date = models.DateTimeField(
        auto_now_add=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-registration_date"]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "student",
                    "programme_course",
                    "academic_year",
                    "semester",
                ],
                name="unique_student_course_registration",
            ),
        ]

    def __str__(self):
        return (
            f"{self.student.admission_number} - "
            f"{self.programme_course.course.code}"
        )

class CourseRegistrationAudit(models.Model):

    class Action(models.TextChoices):
        REGISTERED = "REGISTERED", "Unit Registered"
        DROPPED = "DROPPED", "Unit Dropped"

    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="registration_audit_logs",
    )

    course_registration = models.ForeignKey(
        CourseRegistration,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )

    programme_course = models.ForeignKey(
        "academics.ProgrammeCourse",
        on_delete=models.PROTECT,
        related_name="registration_audit_logs",
    )

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="course_registration_actions",
    )

    academic_year = models.PositiveSmallIntegerField()

    semester = models.PositiveSmallIntegerField(
        choices=[
            (1, "Semester 1"),
            (2, "Semester 2"),
            (3, "Semester 3"),
        ],
    )

    action = models.CharField(
        max_length=20,
        choices=Action.choices,
    )

    timestamp = models.DateTimeField(auto_now_add=True)

    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-timestamp"]

        indexes = [
            models.Index(
                fields=["student", "timestamp"],
            ),
            models.Index(
                fields=["action", "timestamp"],
            ),
        ]

    def __str__(self):
        return (
            f"{self.student.admission_number} - "
            f"{self.programme_course.course.code} - "
            f"{self.action}"
        )
