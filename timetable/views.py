from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from academics.models import (
    AcademicSemester,
    Lecturer,
    LecturerCourseAssignment,
)
from students.models import CourseRegistration, Student
from notifications.models import Notification
from notifications.services import notify_user

from .forms import TimetableRoomForm, TimetableSlotForm
from .models import TimetableRoom, TimetableSlot
from .services import save_timetable_slot


def _can_manage(user):
    return user.is_superuser or user.role in {"ADMIN", "REGISTRAR"}


def _slot_recipient_ids(slot):
    recipient_ids = {slot.assignment.lecturer.user_id}
    offering_ids = slot.course_offerings.values_list("pk", flat=True)
    recipient_ids.update(
        CourseRegistration.objects.filter(
            programme_course_id__in=offering_ids,
            status__in=[
                CourseRegistration.Status.REGISTERED,
                CourseRegistration.Status.APPROVED,
            ],
            student__status=Student.Status.ACTIVE,
            student__user__is_active=True,
            academic_year=F("programme_course__academic_year"),
            semester=F("programme_course__semester"),
        ).values_list("student__user_id", flat=True)
    )
    return recipient_ids


def _notify_slot_recipients(slot, recipient_ids, title, detail):
    course = slot.assignment.course
    message = (
        f"{course.code} — {course.title}: {detail} "
        f"{slot.get_weekday_display()} {slot.start_time:%H:%M}-"
        f"{slot.end_time:%H:%M}, {slot.room.code}."
    )
    users = get_user_model().objects.filter(pk__in=recipient_ids)
    for user in users:
        notify_user(
            recipient=user,
            event_type=Notification.EventType.TIMETABLE,
            title=title,
            message=message,
            target_url=reverse("timetable:index"),
        )


@login_required
@require_GET
def index(request):
    user = request.user
    is_manager = _can_manage(user)
    assignment = None
    student = None

    if user.role == "LECTURER":
        try:
            lecturer = user.lecturer_profile
        except Lecturer.DoesNotExist as error:
            raise PermissionDenied(
                "No lecturer profile is linked to this account."
            ) from error
        if lecturer.employment_status != Lecturer.EmploymentStatus.ACTIVE:
            raise PermissionDenied("The lecturer account is not active.")
    elif user.role == "STUDENT":
        try:
            student = Student.objects.select_related("programme").get(user=user)
        except Student.DoesNotExist as error:
            raise PermissionDenied(
                "No student profile is linked to this account."
            ) from error
    elif not is_manager:
        raise PermissionDenied("Your account cannot access the timetable.")

    current_semester = AcademicSemester.objects.filter(
        is_current=True,
    ).first()
    semester = current_semester
    if is_manager:
        requested_semester = request.GET.get("semester", "").strip()
        if requested_semester:
            semester = AcademicSemester.objects.filter(
                pk=requested_semester,
            ).first()
    slots = TimetableSlot.objects.none()
    if semester is not None:
        slots = TimetableSlot.objects.filter(
            is_active=True,
            assignment__academic_semester=semester,
        ).select_related(
            "assignment__course",
            "assignment__lecturer",
            "room",
        ).prefetch_related(
            "course_offerings__programme",
        )
        if user.role == "LECTURER":
            slots = slots.filter(assignment__lecturer=lecturer)
        elif user.role == "STUDENT":
            if student.status != Student.Status.ACTIVE:
                raise PermissionDenied("Only active students can view timetables.")
            active_registration_ids = CourseRegistration.objects.filter(
                student=student,
                academic_year=student.current_year_of_study,
                semester=semester.semester,
                status__in=[
                    CourseRegistration.Status.REGISTERED,
                    CourseRegistration.Status.APPROVED,
                ],
            ).values("programme_course_id")
            slots = slots.filter(
                course_offerings__in=active_registration_ids,
            ).distinct()

    if is_manager:
        for slot in slots:
            slot.edit_form = TimetableSlotForm(instance=slot)

    context = {
        "semester": semester,
        "semesters": AcademicSemester.objects.order_by("-start_date")
        if is_manager
        else (),
        "slots": slots,
        "is_manager": is_manager,
        "room_form": TimetableRoomForm() if is_manager else None,
        "slot_form": TimetableSlotForm() if is_manager else None,
    }
    return render(request, "timetable/index.html", context)


@login_required
@require_POST
def create_room(request):
    if not _can_manage(request.user):
        raise PermissionDenied("Only registrars and administrators can manage rooms.")
    form = TimetableRoomForm(request.POST)
    if form.is_valid():
        try:
            form.save()
        except IntegrityError:
            messages.error(request, "That room code is already in use.")
        else:
            messages.success(request, "Timetable room created.")
            return redirect("timetable:index")
    _show_form_errors(request, form)
    return redirect("timetable:index")


@login_required
@require_POST
def create_slot(request):
    if not _can_manage(request.user):
        raise PermissionDenied("Only registrars and administrators can schedule classes.")
    form = TimetableSlotForm(request.POST)
    if form.is_valid():
        slot = form.save(commit=False)
        slot.created_by = request.user
        slot.updated_by = request.user
        try:
            save_timetable_slot(
                slot=slot,
                programme_courses=form.cleaned_data["course_offerings"],
                performed_by=request.user,
            )
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        except IntegrityError:
            messages.error(
                request,
                "The timetable slot conflicts with another schedule. "
                "Review lecturer, room, and cohort availability.",
            )
        else:
            _notify_slot_recipients(
                slot,
                _slot_recipient_ids(slot),
                "A class was added to the timetable",
                "Your class is scheduled for",
            )
            messages.success(request, "Timetable slot created.")
            return redirect("timetable:index")
    else:
        _show_form_errors(request, form)
    return redirect("timetable:index")


@login_required
@require_POST
def update_slot(request, slot_id):
    if not _can_manage(request.user):
        raise PermissionDenied("Only registrars and administrators can edit schedules.")
    slot = get_object_or_404(TimetableSlot, pk=slot_id)
    previous_recipient_ids = _slot_recipient_ids(slot)
    form = TimetableSlotForm(request.POST, instance=slot)
    if form.is_valid():
        updated_slot = form.save(commit=False)
        updated_slot.updated_by = request.user
        try:
            save_timetable_slot(
                slot=updated_slot,
                programme_courses=form.cleaned_data["course_offerings"],
                performed_by=request.user,
            )
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        except IntegrityError:
            messages.error(
                request,
                "The timetable slot conflicts with another schedule.",
            )
        else:
            updated_slot.refresh_from_db()
            _notify_slot_recipients(
                updated_slot,
                previous_recipient_ids | _slot_recipient_ids(updated_slot),
                "A timetable class was changed",
                "The updated class time is",
            )
            messages.success(request, "Timetable slot updated.")
            return redirect("timetable:index")
    else:
        _show_form_errors(request, form)
    return redirect("timetable:index")


@login_required
@require_POST
def cancel_slot(request, slot_id):
    if not _can_manage(request.user):
        raise PermissionDenied("Only registrars and administrators can cancel schedules.")
    slot = get_object_or_404(TimetableSlot, pk=slot_id)
    recipient_ids = _slot_recipient_ids(slot)
    note = request.POST.get("cancellation_note", "").strip()
    if not note:
        messages.error(request, "Enter a reason for cancelling this class.")
        return redirect("timetable:index")
    slot.is_active = False
    slot.cancellation_note = note[:255]
    slot.updated_by = request.user
    slot.save(
        update_fields=[
            "is_active",
            "cancellation_note",
            "updated_by",
            "updated_at",
        ]
    )
    _notify_slot_recipients(
        slot,
        recipient_ids,
        "A timetable class was cancelled",
        f"The class was cancelled (reason: {slot.cancellation_note}); "
        "its previous time was",
    )
    messages.success(request, "Timetable slot cancelled.")
    return redirect("timetable:index")


def _show_form_errors(request, form):
    for errors in form.errors.values():
        for error in errors:
            messages.error(request, error)
