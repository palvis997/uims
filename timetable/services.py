from django.core.exceptions import ValidationError
from django.db import transaction

from academics.models import Lecturer, LecturerCourseAssignment, ProgrammeCourse

from .models import TimetableRoom, TimetableSlot


@transaction.atomic
def save_timetable_slot(*, slot, programme_courses, performed_by):
    if slot.assignment_id is None or slot.room_id is None:
        raise ValidationError("A course assignment and room are required.")

    try:
        assignment = LecturerCourseAssignment.objects.select_for_update(
        ).select_related(
            "lecturer",
            "academic_semester",
            "course",
        ).get(pk=slot.assignment_id)
    except LecturerCourseAssignment.DoesNotExist as error:
        raise ValidationError("The selected lecturer assignment is invalid.") from error

    if assignment.status != LecturerCourseAssignment.Status.ACTIVE:
        raise ValidationError("Only active lecturer assignments can be scheduled.")
    lecturer = Lecturer.objects.select_for_update().get(
        pk=assignment.lecturer_id,
    )
    if lecturer.employment_status != Lecturer.EmploymentStatus.ACTIVE:
        raise ValidationError("The assigned lecturer is not active.")

    room = TimetableRoom.objects.select_for_update().filter(
        pk=slot.room_id,
        is_active=True,
    ).first()
    if room is None:
        raise ValidationError("Choose an active timetable room.")

    offering_ids = {offering.pk for offering in programme_courses}
    if not offering_ids:
        raise ValidationError("Select at least one student cohort.")

    offerings = list(
        ProgrammeCourse.objects.select_for_update().filter(
            pk__in=offering_ids,
            course=assignment.course,
            semester=assignment.academic_semester.semester,
            programme__is_active=True,
            programme__department__is_active=True,
            course__is_active=True,
        ).select_related("programme")
        .order_by("pk")
    )
    if len(offerings) != len(offering_ids):
        raise ValidationError(
            "Every selected cohort must have an active offering for this "
            "course and semester."
        )
    selected_cohorts = {
        (
            offering.programme_id,
            offering.academic_year,
            offering.semester,
        )
        for offering in offerings
    }

    slot.updated_by = performed_by
    slot.full_clean()
    slot.save()
    slot.course_offerings.set(offerings)

    overlapping_slots = TimetableSlot.objects.filter(
        is_active=True,
        assignment__academic_semester=assignment.academic_semester,
        weekday=slot.weekday,
        start_time__lt=slot.end_time,
        end_time__gt=slot.start_time,
    ).exclude(pk=slot.pk).select_related(
        "assignment__lecturer",
        "room",
    ).prefetch_related("course_offerings")

    for existing in overlapping_slots:
        if existing.room_id == room.pk:
            raise ValidationError(
                f"Room {room.code} is already booked during this time."
            )
        if existing.assignment.lecturer_id == assignment.lecturer_id:
            raise ValidationError(
                "The lecturer already has a class during this time."
            )
        existing_cohorts = {
            (
                offering.programme_id,
                offering.academic_year,
                offering.semester,
            )
            for offering in existing.course_offerings.all()
        }
        if selected_cohorts.intersection(existing_cohorts):
            raise ValidationError(
                "A selected programme/year/semester cohort already has a "
                "class during this time."
            )

    return slot
