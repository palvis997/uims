from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class Hostel(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    address = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "code"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class HostelBlock(models.Model):
    hostel = models.ForeignKey(
        Hostel,
        on_delete=models.PROTECT,
        related_name="blocks",
    )
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["hostel__code", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["hostel", "code"],
                name="unique_hostel_block_code",
            ),
        ]

    def __str__(self):
        return f"{self.hostel.code} - {self.code}"


class HostelRoom(models.Model):
    block = models.ForeignKey(
        HostelBlock,
        on_delete=models.PROTECT,
        related_name="rooms",
    )
    room_number = models.CharField(max_length=30)
    floor = models.IntegerField(
        default=0,
        validators=[MinValueValidator(0)],
        help_text="Ground floor is 0; upper floors use positive numbers.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["block__hostel__code", "block__code", "floor", "room_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["block", "room_number"],
                name="unique_hostel_room_number",
            ),
            models.CheckConstraint(
                condition=models.Q(floor__gte=0),
                name="hostel_room_floor_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.block} - Room {self.room_number}"

    @property
    def active_bed_count(self):
        return self.beds.filter(is_active=True).count()


class HostelBed(models.Model):
    room = models.ForeignKey(
        HostelRoom,
        on_delete=models.PROTECT,
        related_name="beds",
    )
    bed_number = models.CharField(max_length=30)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [
            "room__block__hostel__code",
            "room__block__code",
            "room__room_number",
            "bed_number",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["room", "bed_number"],
                name="unique_hostel_bed_number",
            ),
        ]

    def __str__(self):
        return f"{self.room} - Bed {self.bed_number}"


class HostelApplication(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending review"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    student = models.ForeignKey(
        "students.Student",
        on_delete=models.PROTECT,
        related_name="hostel_applications",
    )
    academic_semester = models.ForeignKey(
        "academics.AcademicSemester",
        on_delete=models.PROTECT,
        related_name="hostel_applications",
    )
    preferred_hostel = models.ForeignKey(
        Hostel,
        on_delete=models.PROTECT,
        related_name="applications",
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    review_note = models.CharField(
        max_length=1000,
        blank=True,
        verbose_name="Applicant-facing decision note",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="hostel_applications_reviewed",
        null=True,
        blank=True,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "academic_semester"],
                name="unique_student_hostel_application_semester",
            ),
        ]

    def __str__(self):
        return (
            f"{self.student.admission_number} - "
            f"{self.academic_semester} ({self.get_status_display()})"
        )


class BedAllocation(models.Model):
    class Status(models.TextChoices):
        ALLOCATED = "ALLOCATED", "Allocated"
        CHECKED_IN = "CHECKED_IN", "Checked In"
        CHECKED_OUT = "CHECKED_OUT", "Checked Out"
        REVOKED = "REVOKED", "Revoked"

    application = models.OneToOneField(
        HostelApplication,
        on_delete=models.PROTECT,
        related_name="allocation",
        help_text="The approved housing application this allocation fulfills.",
    )
    student = models.ForeignKey(
        "students.Student",
        on_delete=models.PROTECT,
        related_name="bed_allocations",
    )
    bed = models.ForeignKey(
        HostelBed,
        on_delete=models.PROTECT,
        related_name="allocations",
    )
    academic_semester = models.ForeignKey(
        "academics.AcademicSemester",
        on_delete=models.PROTECT,
        related_name="bed_allocations",
    )
    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.ALLOCATED,
    )
    allocated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="bed_allocations_made",
        null=True,
        blank=True,
    )
    allocated_at = models.DateTimeField(auto_now_add=True)
    check_in_date = models.DateTimeField(null=True, blank=True)
    check_out_date = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-allocated_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["bed", "academic_semester"],
                condition=models.Q(status__in=["ALLOCATED", "CHECKED_IN"]),
                name="unique_active_bed_allocation_per_semester",
            ),
            models.UniqueConstraint(
                fields=["student", "academic_semester"],
                condition=models.Q(status__in=["ALLOCATED", "CHECKED_IN"]),
                name="unique_active_student_bed_allocation_per_semester",
            ),
        ]

    def clean(self):
        super().clean()
        if hasattr(self, "application") and self.application_id:
            if self.application.status != HostelApplication.Status.APPROVED:
                raise ValidationError(
                    "Beds can only be allocated for APPROVED housing applications."
                )
            if self.student_id and self.application.student_id != self.student_id:
                raise ValidationError("Allocation student must match application student.")
            if self.academic_semester_id and self.application.academic_semester_id != self.academic_semester_id:
                raise ValidationError("Allocation semester must match application semester.")
        if hasattr(self, "bed") and self.bed_id:
            if (
                not self.bed.is_active
                or not self.bed.room.is_active
                or not self.bed.room.block.is_active
                or not self.bed.room.block.hostel.is_active
            ):
                raise ValidationError("Cannot allocate an inactive bed, room, block, or hostel.")

    def __str__(self):
        return f"{self.student.admission_number} -> {self.bed} ({self.get_status_display()})"

