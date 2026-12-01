
import csv
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET

from notifications.models import Notification
from notifications.services import notify_user
from students.models import CourseRegistration
from .forms import AssessmentForm, AttendanceSessionForm
from .models import (
    Assessment,
    AttendanceRecord,
    CourseResult,
    Lecturer,
    LecturerCourseAssignment,
    AttendanceSession,
    StudentAssessmentMark,
)
from .grading import (
    GradingError,
    calculate_course_results as calculate_final_course_results,
    get_result_registrations,
)


# =========================================================
# LECTURER DASHBOARD
# =========================================================

@login_required
def lecturer_dashboard(request):

    if not request.user.is_active or request.user.role != "LECTURER":
        raise PermissionDenied(
            "This dashboard is for active lecturer accounts only."
        )

    try:
        lecturer = request.user.lecturer_profile
    except Lecturer.DoesNotExist:
        raise PermissionDenied(
            "No lecturer profile is linked to this account."
        )

    if lecturer.employment_status != "ACTIVE":
        raise PermissionDenied(
            "Your lecturer account is not currently active."
        )

    assignments = (
        LecturerCourseAssignment.objects.filter(
            lecturer=lecturer,
            status=LecturerCourseAssignment.Status.ACTIVE,
        )
        .select_related(
            "course",
            "academic_semester",
            "course__department",
        )
        .order_by(
            "academic_semester__start_date",
            "course__code",
        )
    )

    return render(
        request,
        "academics/lecturer_dashboard.html",
        {
            "lecturer": lecturer,
            "assignments": assignments,
        },
    )


# =========================================================
# LECTURER CLASS LIST
# =========================================================

@login_required
def lecturer_class_list(request, assignment_id):

    if not request.user.is_active or request.user.role != "LECTURER":
        raise PermissionDenied(
            "Only active lecturers can access class lists."
        )

    try:
        lecturer = request.user.lecturer_profile
    except Lecturer.DoesNotExist:
        raise PermissionDenied(
            "No lecturer profile is linked to this account."
        )

    if lecturer.employment_status != "ACTIVE":
        raise PermissionDenied(
            "Your lecturer account is not currently active."
        )

    assignment = (
        LecturerCourseAssignment.objects
        .select_related(
            "course",
            "academic_semester",
            "course__department",
        )
        .filter(
            pk=assignment_id,
            lecturer=lecturer,
            status=LecturerCourseAssignment.Status.ACTIVE,
        )
        .first()
    )

    if assignment is None:
        raise PermissionDenied(
            "This course is not assigned to your account."
        )

    programme_courses = (
        assignment.course.programme_offerings.filter(
            semester=assignment.academic_semester.semester,
            programme__is_active=True,
            programme__department__is_active=True,
            course__is_active=True,
        )
    )

    registrations = (
        CourseRegistration.objects
        .filter(
            programme_course__in=programme_courses,
            programme_course__programme_id=F(
                "student__programme_id"
            ),
            academic_year=F(
                "programme_course__academic_year"
            ),
            student__current_year_of_study=F(
                "programme_course__academic_year"
            ),
            semester=assignment.academic_semester.semester,
            status__in=[
                CourseRegistration.Status.REGISTERED,
                CourseRegistration.Status.APPROVED,
            ],
            student__status="ACTIVE",
            student__user__is_active=True,
        )
        .select_related(
            "student",
            "student__programme",
            "programme_course",
        )
        .order_by(
            "student__admission_number"
        )
        .distinct()
    )

    search_query = request.GET.get("q", "").strip()

    if search_query:
        registrations = registrations.filter(
            Q(student__admission_number__icontains=search_query)
            | Q(student__first_name__icontains=search_query)
            | Q(student__middle_name__icontains=search_query)
            | Q(student__last_name__icontains=search_query)
        )

    return render(
        request,
        "academics/lecturer_class_list.html",
        {
            "lecturer": lecturer,
            "assignment": assignment,
            "registrations": registrations,
            "search_query": search_query,
            "student_count": registrations.count(),
        },
    )


# =========================================================
# LECTURER ASSIGNMENT ACCESS CONTROL
# =========================================================

def get_lecturer_assignment(request, assignment_id):
    """
    Return an active course assignment belonging to
    the currently logged-in lecturer.
    """

    if (
        not request.user.is_active
        or request.user.role != "LECTURER"
    ):
        raise PermissionDenied(
            "Only active lecturer accounts can manage attendance."
        )

    try:
        lecturer = request.user.lecturer_profile
    except Lecturer.DoesNotExist:
        raise PermissionDenied(
            "No lecturer profile is linked to this account."
        )

    if lecturer.employment_status != "ACTIVE":
        raise PermissionDenied(
            "Your lecturer account is not currently active."
        )

    assignment = (
        LecturerCourseAssignment.objects
        .select_related(
            "course",
            "academic_semester",
            "lecturer",
        )
        .filter(
            pk=assignment_id,
            lecturer=lecturer,
            status=LecturerCourseAssignment.Status.ACTIVE,
        )
        .first()
    )

    if assignment is None:
        raise PermissionDenied(
            "This course is not assigned to your account."
        )

    return assignment


# =========================================================
# ELIGIBLE STUDENT REGISTRATIONS
# =========================================================

def get_eligible_registrations(assignment):
    """
    Return students registered for the exact course,
    programme, semester and year of study.
    """

    programme_courses = (
        assignment.course.programme_offerings.filter(
            semester=assignment.academic_semester.semester,
            programme__is_active=True,
            programme__department__is_active=True,
            course__is_active=True,
        )
    )

    return (
        CourseRegistration.objects
        .filter(
            programme_course__in=programme_courses,
            programme_course__programme_id=F(
                "student__programme_id"
            ),
            academic_year=F(
                "programme_course__academic_year"
            ),
            student__current_year_of_study=F(
                "programme_course__academic_year"
            ),
            semester=assignment.academic_semester.semester,
            status__in=[
                CourseRegistration.Status.REGISTERED,
                CourseRegistration.Status.APPROVED,
            ],
            student__status="ACTIVE",
            student__user__is_active=True,
        )
        .select_related(
            "student",
            "student__programme",
            "programme_course",
        )
        .order_by(
            "student__admission_number"
        )
        .distinct()
    )


# =========================================================
# ATTENDANCE SESSION LIST
# =========================================================

@login_required
def attendance_sessions(request, assignment_id):

    assignment = get_lecturer_assignment(
        request,
        assignment_id,
    )

    sessions = (
        AttendanceSession.objects
        .filter(assignment=assignment)
        .order_by(
            "-session_date",
            "-start_time",
        )
    )

    return render(
        request,
        "academics/attendance_sessions.html",
        {
            "assignment": assignment,
            "sessions": sessions,
        },
    )


def _attendance_report_assignment(request, assignment_id):
    if not request.user.is_active:
        raise PermissionDenied("Your account is inactive.")
    if request.user.role == "LECTURER":
        return get_lecturer_assignment(request, assignment_id)
    if request.user.is_superuser or request.user.role in {"ADMIN", "REGISTRAR"}:
        return get_object_or_404(
            LecturerCourseAssignment.objects.select_related(
                "course",
                "academic_semester",
                "lecturer",
            ),
            pk=assignment_id,
            status=LecturerCourseAssignment.Status.ACTIVE,
        )
    raise PermissionDenied(
        "Only assigned lecturers, registrars, or administrators can view "
        "attendance reports."
    )


def _attendance_csv_cell(value):
    if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(
        ("=", "+", "-", "@")
    ):
        return f"'{value}"
    return value


@login_required
@require_GET
def attendance_report(request, assignment_id):
    assignment = _attendance_report_assignment(request, assignment_id)
    start_date_raw = request.GET.get("start_date", "").strip()
    end_date_raw = request.GET.get("end_date", "").strip()
    start_date = parse_date(start_date_raw) if start_date_raw else None
    end_date = parse_date(end_date_raw) if end_date_raw else None
    date_errors = []

    if start_date_raw and start_date is None:
        date_errors.append("Enter the start date in YYYY-MM-DD format.")
    if end_date_raw and end_date is None:
        date_errors.append("Enter the end date in YYYY-MM-DD format.")
    if start_date and end_date and start_date > end_date:
        date_errors.append("The start date must be on or before the end date.")

    if date_errors:
        return render(
            request,
            "academics/attendance_report.html",
            {
                "assignment": assignment,
                "start_date": start_date_raw,
                "end_date": end_date_raw,
                "date_errors": date_errors,
            },
            status=400,
        )

    sessions = AttendanceSession.objects.filter(assignment=assignment)
    if start_date:
        sessions = sessions.filter(session_date__gte=start_date)
    if end_date:
        sessions = sessions.filter(session_date__lte=end_date)
    records = list(
        AttendanceRecord.objects.filter(
            session__in=sessions,
        ).select_related(
            "session",
            "marked_by",
            "course_registration__student__programme",
        ).order_by(
            "course_registration__student__admission_number",
            "session__session_date",
            "session__start_time",
        )
    )

    summary_by_student = {}
    for record in records:
        student = record.course_registration.student
        summary = summary_by_student.setdefault(
            student.pk,
            {
                "student": student,
                "counts": defaultdict(int),
            },
        )
        summary["counts"][record.status] += 1

    summaries = []
    for summary in summary_by_student.values():
        counts = summary["counts"]
        eligible_sessions = sum(
            count
            for status, count in counts.items()
            if status != AttendanceRecord.Status.EXCUSED
        )
        attended_sessions = (
            counts[AttendanceRecord.Status.PRESENT]
            + counts[AttendanceRecord.Status.LATE]
        )
        attendance_rate = (
            (
                Decimal(attended_sessions * 100)
                / Decimal(eligible_sessions)
            ).quantize(Decimal("0.01"))
            if eligible_sessions
            else None
        )
        summaries.append(
            {
                **summary,
                "eligible_sessions": eligible_sessions,
                "attendance_rate": attendance_rate,
            }
        )

    report_format = request.GET.get("format", "")
    if report_format in {"summary_csv", "detail_csv"}:
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        filename_part = "summary" if report_format == "summary_csv" else "detail"
        response["Content-Disposition"] = (
            f'attachment; filename="attendance_{assignment.pk}_{filename_part}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(
            [
                "Course",
                _attendance_csv_cell(
                    f"{assignment.course.code} - {assignment.course.title}"
                ),
            ]
        )
        writer.writerow(
            ["Academic year", assignment.academic_semester.academic_year]
        )
        writer.writerow(
            [
                "Semester",
                assignment.academic_semester.get_semester_display(),
            ]
        )
        writer.writerow(["From", start_date_raw or "All dates"])
        writer.writerow(["Through", end_date_raw or "All dates"])
        writer.writerow([])
        if report_format == "summary_csv":
            writer.writerow(
                [
                    "Admission number",
                    "Student name",
                    "Programme",
                    "Present",
                    "Late",
                    "Absent",
                    "Excused",
                    "Eligible sessions",
                    "Attendance rate (%)",
                ]
            )
            for summary in summaries:
                student = summary["student"]
                name = " ".join(
                    part
                    for part in (
                        student.first_name,
                        student.middle_name,
                        student.last_name,
                    )
                    if part
                )
                counts = summary["counts"]
                writer.writerow(
                    [
                        _attendance_csv_cell(student.admission_number),
                        _attendance_csv_cell(name),
                        _attendance_csv_cell(student.programme.name),
                        counts[AttendanceRecord.Status.PRESENT],
                        counts[AttendanceRecord.Status.LATE],
                        counts[AttendanceRecord.Status.ABSENT],
                        counts[AttendanceRecord.Status.EXCUSED],
                        summary["eligible_sessions"],
                        (
                            f"{summary['attendance_rate']:.2f}"
                            if summary["attendance_rate"] is not None
                            else ""
                        ),
                    ]
                )
        else:
            writer.writerow(
                [
                    "Session date",
                    "Start time",
                    "Course code",
                    "Student admission number",
                    "Student name",
                    "Programme",
                    "Status",
                    "Lesson topic",
                    "Marked by",
                    "Marked at",
                ]
            )
            for record in records:
                student = record.course_registration.student
                name = " ".join(
                    part
                    for part in (
                        student.first_name,
                        student.middle_name,
                        student.last_name,
                    )
                    if part
                )
                writer.writerow(
                    [
                        record.session.session_date.isoformat(),
                        record.session.start_time.strftime("%H:%M"),
                        _attendance_csv_cell(assignment.course.code),
                        _attendance_csv_cell(student.admission_number),
                        _attendance_csv_cell(name),
                        _attendance_csv_cell(student.programme.name),
                        record.get_status_display(),
                        _attendance_csv_cell(record.session.topic),
                        _attendance_csv_cell(record.marked_by.get_username()),
                        record.marked_at.isoformat(),
                    ]
                )
        return response

    summary_query = request.GET.copy()
    summary_query.pop("format", None)
    detail_query = summary_query.copy()
    summary_query["format"] = "summary_csv"
    detail_query["format"] = "detail_csv"
    return render(
        request,
        "academics/attendance_report.html",
        {
            "assignment": assignment,
            "start_date": start_date_raw,
            "end_date": end_date_raw,
            "summaries": summaries,
            "records": records,
            "session_count": sessions.count(),
            "summary_csv_query": summary_query.urlencode(),
            "detail_csv_query": detail_query.urlencode(),
        },
    )


# =========================================================
# CREATE ATTENDANCE SESSION
# =========================================================

@login_required
def create_attendance_session(request, assignment_id):

    assignment = get_lecturer_assignment(
        request,
        assignment_id,
    )

    semester = assignment.academic_semester

    if request.method == "POST":

        form = AttendanceSessionForm(request.POST)

        if form.is_valid():

            session_date = form.cleaned_data["session_date"]
            start_time = form.cleaned_data["start_time"]

            if not (
                semester.start_date
                <= session_date
                <= semester.end_date
            ):
                form.add_error(
                    "session_date",
                    "The session date must fall within the assigned academic semester.",
                )

            elif AttendanceSession.objects.filter(
                assignment=assignment,
                session_date=session_date,
                start_time=start_time,
            ).exists():

                form.add_error(
                    None,
                    "An attendance session already exists for this course at that date and time.",
                )

            else:

                try:
                    with transaction.atomic():
                        session = form.save(commit=False)
                        session.assignment = assignment
                        session.created_by = request.user
                        session.save()

                        eligible_registrations = (
                            get_eligible_registrations(assignment)
                        )

                        records = [
                            AttendanceRecord(
                                session=session,
                                course_registration=registration,
                                status=AttendanceRecord.Status.ABSENT,
                                marked_by=request.user,
                            )
                            for registration in eligible_registrations
                        ]

                        AttendanceRecord.objects.bulk_create(records)

                except IntegrityError:
                    messages.error(
                        request,
                        "A session or attendance-record conflict occurred. "
                        "No session was created.",
                    )
                    return redirect(
                        "academics:attendance_sessions",
                        assignment_id=assignment.pk,
                    )

                messages.success(
                    request,
                    "Attendance session created successfully.",
                )

                if not records:
                    messages.warning(
                        request,
                        "No eligible students were found for this session.",
                    )

                return redirect(
                    "academics:mark_attendance",
                    session_id=session.pk,
                )

    else:
        form = AttendanceSessionForm(
            initial={
                "session_date": timezone.localdate(),
            }
        )

    return render(
        request,
        "academics/create_attendance_session.html",
        {
            "assignment": assignment,
            "form": form,
        },
    )


# =========================================================
# MARK STUDENT ATTENDANCE
# =========================================================

@login_required
def mark_attendance(request, session_id):

    session = get_object_or_404(
        AttendanceSession.objects.select_related(
            "assignment",
            "assignment__course",
            "assignment__academic_semester",
        ),
        pk=session_id,
    )

    assignment = get_lecturer_assignment(
        request,
        session.assignment_id,
    )

    if session.assignment_id != assignment.pk:
        raise PermissionDenied(
            "You cannot manage attendance for this session."
        )

    if request.method == "POST":

        valid_statuses = dict(
            AttendanceRecord.Status.choices
        )

        validation_errors = []

        with transaction.atomic():

            locked_records = list(
                AttendanceRecord.objects
                .select_for_update()
                .filter(session=session)
                .select_related(
                    "course_registration__programme_course",
                    "course_registration__student",
                )
                .order_by("pk")
            )

            attendance_updates = []

            # Validate every submitted record before saving.
            for record in locked_records:

                status = request.POST.get(
                    f"status_{record.pk}"
                )

                notes = request.POST.get(
                    f"notes_{record.pk}",
                    "",
                ).strip()

                if status not in valid_statuses:
                    validation_errors.append(
                        f"Invalid attendance status for "
                        f"{record.course_registration.student.admission_number}."
                    )
                    continue

                attendance_updates.append(
                    (record, status, notes)
                )

            # Save only if every submitted status is valid.
            if not validation_errors:

                for record, status, notes in attendance_updates:

                    record.status = status
                    record.notes = notes
                    record.marked_by = request.user

                    record.save(
                        update_fields=[
                            "status",
                            "notes",
                            "marked_by",
                            "marked_at",
                        ]
                    )

        if validation_errors:

            for error in validation_errors:
                messages.error(request, error)

            return redirect(
                "academics:mark_attendance",
                session_id=session.pk,
            )

        if not locked_records:
            messages.warning(
                request,
                "There are no students registered for this attendance session.",
            )
        else:
            messages.success(
                request,
                "Student attendance saved successfully.",
            )

        return redirect(
            "academics:mark_attendance",
            session_id=session.pk,
        )

    records = (
        AttendanceRecord.objects
        .filter(session=session)
        .select_related(
            "course_registration",
            "course_registration__student",
            "course_registration__student__programme",
        )
        .order_by(
            "course_registration__student__admission_number"
        )
    )

    return render(
        request,
        "academics/mark_attendance.html",
        {
            "assignment": assignment,
            "session": session,
            "records": records,
            "student_count": records.count(),
            "status_choices": AttendanceRecord.Status.choices,
        },
    )


# =========================================================
# LECTURER ASSESSMENT MANAGEMENT
# =========================================================

@login_required
def assessment_list(request, assignment_id):

    assignment = get_lecturer_assignment(
        request,
        assignment_id,
    )

    assessments = (
        Assessment.objects
        .filter(assignment=assignment)
        .order_by("-assessment_date", "title")
    )

    return render(
        request,
        "academics/assessment_list.html",
        {
            "assignment": assignment,
            "assessments": assessments,
        },
    )


# =========================================================
# CREATE ASSESSMENT
# =========================================================

@login_required
def create_assessment(request, assignment_id):

    assignment = get_lecturer_assignment(
        request,
        assignment_id,
    )

    if request.method == "POST":

        form = AssessmentForm(
            request.POST,
            assignment=assignment,
        )

        if form.is_valid():

            existing_weight = (
                Assessment.objects
                .filter(
                    assignment__course=assignment.course,
                    assignment__academic_semester=assignment.academic_semester,
                )
                .aggregate(total=Sum("weight_percentage"))["total"]
                or Decimal("0.00")
            )
            new_weight = form.cleaned_data["weight_percentage"]

            if existing_weight + new_weight > Decimal("100"):
                form.add_error(
                    "weight_percentage",
                    "Total assessment weight for this course cannot exceed 100%.",
                )

            else:
                assessment = form.save(commit=False)
                assessment.assignment = assignment
                assessment.created_by = request.user
                assessment.save()

                messages.success(
                    request,
                    "Assessment created successfully.",
                )

                return redirect(
                    "academics:assessment_list",
                    assignment_id=assignment.pk,
                )

    else:
        form = AssessmentForm(
            assignment=assignment,
            initial={
                "assessment_date": timezone.localdate(),
            },
        )

    return render(
        request,
        "academics/create_assessment.html",
        {
            "assignment": assignment,
            "form": form,
        },
    )


# =========================================================
# ENTER STUDENT ASSESSMENT MARKS
# =========================================================

@login_required
def enter_assessment_marks(request, assessment_id):

    assessment = get_object_or_404(
        Assessment.objects.select_related(
            "assignment",
            "assignment__course",
            "assignment__academic_semester",
        ),
        pk=assessment_id,
    )

    assignment = get_lecturer_assignment(
        request,
        assessment.assignment_id,
    )

    if assessment.status != Assessment.Status.DRAFT:
        messages.error(
            request,
            "Only draft assessments can be edited.",
        )

        return redirect(
            "academics:assessment_list",
            assignment_id=assignment.pk,
        )

    registrations = list(
        get_eligible_registrations(assignment)
    )

    existing_marks = {
        mark.course_registration_id: mark
        for mark in StudentAssessmentMark.objects.filter(
            assessment=assessment,
        )
    }

    if request.method == "POST":

        validation_errors = []
        submitted_marks = []

        for registration in registrations:

            raw_marks = request.POST.get(
                f"marks_{registration.pk}",
                "",
            ).strip()

            feedback = request.POST.get(
                f"feedback_{registration.pk}",
                "",
            ).strip()

            if not raw_marks:
                continue

            try:
                marks = Decimal(raw_marks)

            except InvalidOperation:
                validation_errors.append(
                    f"Invalid marks for {registration.student.admission_number}."
                )
                continue

            if not marks.is_finite():
                validation_errors.append(
                    f"Invalid marks for {registration.student.admission_number}."
                )
                continue

            if marks < 0 or marks > assessment.maximum_marks:
                validation_errors.append(
                    f"Marks for {registration.student.admission_number} "
                    f"must be between 0 and {assessment.maximum_marks}."
                )
                continue

            submitted_marks.append(
                (registration, marks, feedback)
            )

        if validation_errors:

            for error in validation_errors:
                messages.error(request, error)

        elif submitted_marks:

            with transaction.atomic():

                for registration, marks, feedback in submitted_marks:

                    StudentAssessmentMark.objects.update_or_create(
                        assessment=assessment,
                        course_registration=registration,
                        defaults={
                            "marks_obtained": marks,
                            "feedback": feedback,
                            "marked_by": request.user,
                            "is_published": False,
                        },
                    )

            messages.success(
                request,
                "Student assessment marks saved successfully.",
            )

        else:
            messages.warning(
                request,
                "Enter at least one student's marks before saving.",
            )

        return redirect(
            "academics:enter_assessment_marks",
            assessment_id=assessment.pk,
        )

    mark_rows = [
        {
            "registration": registration,
            "existing_mark": existing_marks.get(registration.pk),
        }
        for registration in registrations
    ]

    return render(
        request,
        "academics/assessment_marks.html",
        {
            "assignment": assignment,
            "assessment": assessment,
            "registrations": registrations,
            "existing_marks": existing_marks,
            "mark_rows": mark_rows,
            "student_count": len(registrations),
        },
    )
# =========================================================
# PUBLISH ASSESSMENT RESULTS
# =========================================================

@login_required
def publish_assessment_results(request, assessment_id):

    if request.method != "POST":
        raise PermissionDenied(
            "Results can only be published using POST."
        )

    assessment = get_object_or_404(
        Assessment.objects.select_related("assignment"),
        pk=assessment_id,
    )

    assignment = get_lecturer_assignment(
        request,
        assessment.assignment_id,
    )

    if assessment.status != Assessment.Status.DRAFT:
        messages.error(
            request,
            "This assessment is not available for publication.",
        )

        return redirect(
            "academics:assessment_list",
            assignment_id=assignment.pk,
        )


    registrations = get_eligible_registrations(
        assignment
    )

    registration_ids = list(
        registrations.values_list("pk", flat=True)
    )

    with transaction.atomic():

        assessment = (
            Assessment.objects
            .select_for_update()
            .get(pk=assessment.pk)
        )

        if assessment.status != Assessment.Status.DRAFT:
            messages.error(
                request,
                "This assessment has already been processed.",
            )

            return redirect(
                "academics:assessment_list",
                assignment_id=assignment.pk,
            )

        marks = StudentAssessmentMark.objects.filter(
            assessment=assessment,
            course_registration_id__in=registration_ids,
        )

        entered_count = marks.count()

        if not registration_ids:
            messages.error(
                request,
                "There are no eligible students for this assessment.",
            )

        elif entered_count != len(registration_ids):
            messages.error(
                request,
                "Enter marks for every eligible student before publishing.",
            )

        else:

            marks.update(is_published=True)

            assessment.status = Assessment.Status.PUBLISHED
            assessment.save(update_fields=[
                "status",
                "updated_at",
            ])

            messages.success(
                request,
                "Assessment results published successfully.",
            )

    return redirect(
        "academics:assessment_list",
        assignment_id=assignment.pk,
    )


# =========================================================
# FINAL COURSE RESULTS
# =========================================================

def get_course_results_assignment(request, assignment_id):
    if not request.user.is_active:
        raise PermissionDenied(
            "Inactive accounts cannot access course results."
        )

    if request.user.role == "LECTURER":
        return get_lecturer_assignment(request, assignment_id)

    if request.user.role in {"ADMIN", "REGISTRAR"}:
        return get_object_or_404(
            LecturerCourseAssignment.objects.select_related(
                "course",
                "academic_semester",
                "lecturer",
            ),
            pk=assignment_id,
        )

    raise PermissionDenied(
        "You are not allowed to access course results."
    )


@login_required
def course_results(request, assignment_id):
    assignment = get_course_results_assignment(
        request,
        assignment_id,
    )
    results = (
        CourseResult.objects.filter(
            academic_semester=assignment.academic_semester,
            course_registration__programme_course__course=assignment.course,
        )
        .select_related(
            "course_registration__student",
            "course_registration__programme_course__course",
            "grade_band",
        )
        .order_by(
            "course_registration__student__admission_number",
        )
    )

    return render(
        request,
        "academics/course_results.html",
        {
            "assignment": assignment,
            "results": results,
            "can_calculate": request.user.role == "LECTURER",
            "can_publish": request.user.role in {"ADMIN", "REGISTRAR"},
        },
    )


@login_required
def calculate_course_results_view(request, assignment_id):
    if request.method != "POST":
        raise PermissionDenied(
            "Course results can only be calculated using POST."
        )

    assignment = get_lecturer_assignment(
        request,
        assignment_id,
    )

    try:
        results = calculate_final_course_results(
            assignment,
            request.user,
        )
    except GradingError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            f"Calculated {len(results)} final course result(s). "
            "They are not visible to students until published.",
        )

    return redirect(
        "academics:course_results",
        assignment_id=assignment.pk,
    )


@login_required
def publish_course_results(request, assignment_id):
    if request.method != "POST":
        raise PermissionDenied(
            "Course results can only be published using POST."
        )

    if (
        not request.user.is_active
        or request.user.role not in {"ADMIN", "REGISTRAR"}
    ):
        raise PermissionDenied(
            "Only active administrators or registrars can publish "
            "final course results."
        )

    assignment = get_object_or_404(
        LecturerCourseAssignment.objects.select_related(
            "course",
            "academic_semester",
        ),
        pk=assignment_id,
    )

    with transaction.atomic():
        expected_registration_ids = set(
            get_result_registrations(assignment).values_list(
                "pk",
                flat=True,
            )
        )
        results = list(
            CourseResult.objects.select_for_update().filter(
                academic_semester=assignment.academic_semester,
                course_registration__programme_course__course=(
                    assignment.course
                ),
            )
        )
        result_registration_ids = {
            result.course_registration_id
            for result in results
        }

        if not expected_registration_ids:
            messages.error(
                request,
                "There are no eligible course registrations to publish.",
            )
        elif result_registration_ids != expected_registration_ids:
            messages.error(
                request,
                "Calculate final results for every eligible registration "
                "before publishing.",
            )
        else:
            unpublished_ids = [
                result.pk
                for result in results
                if not result.is_published
            ]
            if not unpublished_ids:
                messages.warning(
                    request,
                    "There are no unpublished final results to publish.",
                )
            else:
                CourseResult.objects.filter(
                    pk__in=unpublished_ids,
                ).update(
                    is_published=True,
                    published_at=timezone.now(),
                    published_by=request.user,
                )
                published_results = CourseResult.objects.filter(
                    pk__in=unpublished_ids,
                ).select_related(
                    "course_registration__student__user",
                )
                for result in published_results:
                    notify_user(
                        recipient=result.course_registration.student.user,
                        event_type=Notification.EventType.GRADES,
                        title="Final course grades published",
                        message=(
                            f"Your final result for "
                            f"{assignment.course.code} is now available."
                        ),
                        target_url=reverse("students:gpa"),
                    )
                messages.success(
                    request,
                    f"Published {len(unpublished_ids)} final course result(s).",
                )

    return redirect(
        "academics:course_results",
        assignment_id=assignment.pk,
    )
