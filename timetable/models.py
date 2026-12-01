from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from academics.models import LecturerCourseAssignment, ProgrammeCourse


class TimetableRoom(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=100)
    building = models.CharField(max_length=100, blank=True)
    capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["building", "code"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class TimetableSlot(models.Model):
    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    assignment = models.ForeignKey(
        LecturerCourseAssignment,
        on_delete=models.PROTECT,
        related_name="timetable_slots",
    )
    room = models.ForeignKey(
        TimetableRoom,
        on_delete=models.PROTECT,
        related_name="timetable_slots",
    )
    course_offerings = models.ManyToManyField(
        ProgrammeCourse,
        related_name="timetable_slots",
    )
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)
    cancellation_note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="timetable_slots_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="timetable_slots_updated",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["weekday", "start_time", "room__code"]
        indexes = [
            models.Index(
                fields=["weekday", "start_time", "end_time", "is_active"],
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F("start_time")),
                name="timetable_slot_end_after_start",
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.start_time is not None
            and self.end_time is not None
            and self.end_time <= self.start_time
        ):
            raise ValidationError(
                {"end_time": "The end time must be after the start time."}
            )

    def __str__(self):
        return (
            f"{self.get_weekday_display()} {self.start_time}-{self.end_time} "
            f"{self.assignment.course.code} ({self.room.code})"
        )
