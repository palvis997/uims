
import csv

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST

from academics.models import (
    AcademicSemester,
    Course,
    Programme,
    ProgrammeCourse,
    Assessment,
    CourseResult,
    StudentAssessmentMark,
)
from academics.gpa import calculate_gpa
from finance.models import FeeSchedule
from finance.services import (
    MissingFeeSchedule,
    get_invoice_balance,
    get_registration_fee_status,
    issue_student_invoice,
)
from notifications.models import Notification
from notifications.services import notify_user

from .models import (
    Student,
    CourseRegistration,
    CourseRegistrationAudit,
)

from .forms import StudentAdmissionForm, CourseRegistrationForm


User = get_user_model()


@login_required
@require_POST
def drop_course(request, registration_id):

    # 1. Verify student role.
    if request.user.role != "STUDENT":
        raise PermissionDenied(
            "Only student accounts can drop registered units."
        )

    # 2. Retrieve the student's profile.
    try:
        student = Student.objects.get(user=request.user)

    except Student.DoesNotExist:
        raise PermissionDenied(
            "No student profile is linked to this account."
        )

    # 3. Verify student status.
    if student.status != Student.Status.ACTIVE:
        raise PermissionDenied(
            "Your student account is not active."
        )

    try:

        with transaction.atomic():

            # 4. Lock the student record.
            locked_student = (
                Student.objects.select_for_update()
                .get(pk=student.pk)
            )

            # 5. Find and lock the current academic semester.
            academic_semester = (
                AcademicSemester.objects.select_for_update()
                .filter(is_current=True)
                .first()
            )

            if academic_semester is None:
                messages.error(
                    request,
                    "Course dropping is currently unavailable."
                )

                return redirect("students:course_registration")

            # 6. Check the registration period.
            if not academic_semester.is_registration_open():
                messages.error(
                    request,
                    "The course dropping period is currently closed."
                )

                return redirect("students:course_registration")

            # 7. Retrieve only this student's registration.
            registration = (
                CourseRegistration.objects.select_for_update()
                .select_related(
                    "programme_course",
                    "programme_course__course",
                )
                .filter(
                    pk=registration_id,
                    student=locked_student,
                )
                .first()
            )

            if registration is None:
                messages.error(
                    request,
                    "The requested registration was not found."
                )

                return redirect("students:course_registration")

            # 8. Only allow dropping currently registered units.
            if registration.status != CourseRegistration.Status.REGISTERED:
                messages.error(
                    request,
                    "Only units with Registered status can be dropped."
                )

                return redirect("students:course_registration")

            # 9. Only allow dropping units in the current period.
            if (
                registration.academic_year
                != locked_student.current_year_of_study
                or registration.semester
                != academic_semester.semester
            ):
                messages.error(
                    request,
                    "You can only drop units belonging to your "
                    "current academic year and semester."
                )

                return redirect("students:course_registration")

            # 10. Update the registration without deleting it.
            registration.status = CourseRegistration.Status.DROPPED

            registration.save(
                update_fields=["status", "updated_at"]
            )

            # 11. Create the audit record.
            CourseRegistrationAudit.objects.create(
                student=locked_student,
                course_registration=registration,
                programme_course=registration.programme_course,
                performed_by=request.user,
                academic_year=registration.academic_year,
                semester=registration.semester,
                action=CourseRegistrationAudit.Action.DROPPED,
                notes="Unit dropped successfully by the student.",
            )

        messages.success(
            request,
            "Your unit has been successfully dropped."
        )

    except IntegrityError:

        messages.error(
            request,
            "A database conflict occurred. Please try again."
        )

    return redirect("students:course_registration")


@login_required
def student_dashboard(request):

    # 1. Verify that the logged-in user is a student.
    if not request.user.is_active or request.user.role != "STUDENT":
        raise PermissionDenied(
            "This dashboard is for student accounts only."
        )

    # 2. Retrieve the profile belonging to this user.
    try:
        student = Student.objects.select_related(
            "programme",
            "programme__department",
        ).get(user=request.user)

    except Student.DoesNotExist:
        raise PermissionDenied(
            "No student profile is linked to this account."
        )

    # 3. Retrieve only officially published results
    # belonging to this particular student.
    published_results = (
        StudentAssessmentMark.objects
        .filter(
            course_registration__student=student,
            assessment__status=Assessment.Status.PUBLISHED,
            is_published=True,
        )
        .select_related(
            "assessment",
            "assessment__assignment",
            "assessment__assignment__course",
            "assessment__assignment__academic_semester",
            "course_registration",
            "course_registration__programme_course",
        )
        .order_by(
            "-assessment__assignment__academic_semester__academic_year",
            "-assessment__assignment__academic_semester__semester",
            "assessment__assignment__course__code",
            "assessment__assessment_date",
        )
    )

    # 4. Prepare dashboard information.
    context = {
        "student": student,
        "published_results": published_results,
        "published_result_count": published_results.count(),
    }

    return render(
        request,
        "students/dashboard.html",
        context,
    )


@login_required
def student_gpa(request):
    if request.user.role != "STUDENT":
        raise PermissionDenied(
            "Only student accounts can view GPA information."
        )

    try:
        student = Student.objects.select_related(
            "programme",
        ).get(user=request.user)
    except Student.DoesNotExist:
        raise PermissionDenied(
            "No student profile is linked to this account."
        )

    results = (
        CourseResult.objects.filter(
            course_registration__student=student,
            is_published=True,
        )
        .select_related(
            "academic_semester",
            "course_registration__programme_course__course",
        )
        .order_by(
            "-academic_semester__start_date",
            "course_registration__programme_course__course__code",
        )
    )
    semesters = (
        AcademicSemester.objects.filter(
            course_results__course_registration__student=student,
            course_results__is_published=True,
        )
        .distinct()
        .order_by("-start_date")
    )
    semester_gpas = [
        {
            "semester": semester,
            "result": calculate_gpa(
                student,
                academic_semester=semester,
            ),
        }
        for semester in semesters
    ]

    return render(
        request,
        "students/gpa.html",
        {
            "student": student,
            "cumulative_gpa": calculate_gpa(student),
            "semester_gpas": semester_gpas,
            "results": results,
        },
    )


@login_required
def course_registration(request):

    # 1. Verify user role.
    if request.user.role != "STUDENT":
        raise PermissionDenied(
            "Only student accounts can register for units."
        )

    # 2. Retrieve student profile.
    try:
        student = Student.objects.select_related(
            "programme",
            "programme__department",
        ).get(user=request.user)

    except Student.DoesNotExist:
        raise PermissionDenied(
            "No student profile is linked to this account."
        )

    # 3. Verify student eligibility.
    if student.status != Student.Status.ACTIVE:
        raise PermissionDenied(
            "Your student account must be ACTIVE "
            "before you can register for units."
        )

    if not student.programme.is_active:
        raise PermissionDenied(
            "Your academic programme is currently inactive."
        )

    if not student.programme.department.is_active:
        raise PermissionDenied(
            "Your academic department is currently inactive."
        )

    if student.current_year_of_study > student.programme.duration_years:
        raise PermissionDenied(
            "Your current year exceeds your programme duration."
        )

    # 4. Retrieve existing registrations.
    registrations = CourseRegistration.objects.filter(
        student=student,
    ).select_related(
        "programme_course",
        "programme_course__course",
    ).order_by("-created_at")

    # 5. Identify current academic semester.
    academic_semester = AcademicSemester.objects.filter(
        is_current=True
    ).first()

    form = None
    registration_available = False
    registration_message = ""

    if academic_semester is None:

        registration_message = (
            "Course registration is currently unavailable. "
            "The university has not configured a current "
            "academic semester."
        )

    elif not academic_semester.is_registration_open():

        if not academic_semester.registration_open:

            registration_message = (
                "Course registration has been closed "
                "by the university."
            )

        elif academic_semester.reporting_date > timezone.localdate():

            registration_message = (
                "Registration has not started yet. "
                "Please check the official reporting date."
            )

        else:

            registration_message = (
                "The registration period has ended. "
                "Please contact the university for assistance."
            )

    else:
        invoice_balance = get_registration_fee_status(
            student,
            academic_semester,
        )
        fee_schedule_exists = FeeSchedule.objects.filter(
            programme=student.programme,
            academic_semester=academic_semester,
            study_year=student.current_year_of_study,
        ).exists()

        if invoice_balance is not None and not invoice_balance.can_register:
            registration_message = (
                f"At least KES {invoice_balance.minimum_required:,.2f} "
                "must be paid toward your semester fees before you can "
                f"register. Your credited amount is "
                f"KES {invoice_balance.amount_paid:,.2f}."
            )
        elif invoice_balance is None and not fee_schedule_exists:
            registration_message = (
                "No semester fee schedule is configured for your programme "
                "and year of study. Please contact Finance."
            )
        else:
            registration_available = True
            if invoice_balance is None:
                registration_message = (
                    "Your semester invoice will be created when you submit "
                    "your first course registration. At least 60% must be "
                    "paid before registration can be completed."
                )

    if request.method == "POST" or registration_available:
        if request.method == "POST" and not registration_available:
            notify_user(
                recipient=request.user,
                event_type=Notification.EventType.REGISTRATION,
                title="Course registration could not be completed",
                message=registration_message,
                target_url=reverse("students:course_registration"),
            )

        # 6. Process submitted registration.
        if registration_available and request.method == "POST":

            form = CourseRegistrationForm(
                request.POST,
                student=student,
                academic_semester=academic_semester,
            )

            if form.is_valid():

                selected_courses = list(
                    form.cleaned_data["courses"]
                )

                selected_ids = [
                    offering.id
                    for offering in selected_courses
                ]

                created_count = 0
                duplicate_count = 0

                try:

                    with transaction.atomic():

                        # Lock student record.
                        locked_student = (
                            Student.objects.select_for_update()
                            .select_related(
                                "programme",
                                "programme__department",
                            )
                            .get(pk=student.pk)
                        )

                        # Lock academic semester.
                        locked_semester = (
                            AcademicSemester.objects.select_for_update()
                            .get(pk=academic_semester.pk)
                        )

                        # 7. Recheck student status.
                        if (
                            locked_student.status
                            != Student.Status.ACTIVE
                        ):

                            messages.error(
                                request,
                                "Your student status no longer "
                                "allows course registration.",
                            )

                            return redirect(
                                "students:course_registration"
                            )

                        # 8. Recheck programme and department.
                        if (
                            not locked_student.programme.is_active
                            or not locked_student.programme.department.is_active
                        ):

                            messages.error(
                                request,
                                "Your programme or department is inactive.",
                            )

                            return redirect(
                                "students:course_registration"
                            )

                        # 9. Recheck programme duration.
                        if (
                            locked_student.current_year_of_study
                            > locked_student.programme.duration_years
                        ):

                            messages.error(
                                request,
                                "Your current year exceeds your "
                                "programme duration.",
                            )

                            return redirect(
                                "students:course_registration"
                            )

                        # 10. Recheck registration dates.
                        if not locked_semester.is_registration_open():

                            messages.error(
                                request,
                                "The registration period has closed. "
                                "Your units were not registered.",
                            )

                            return redirect(
                                "students:course_registration"
                            )

                        # 11. Validate selected course offerings.
                        valid_offerings = ProgrammeCourse.objects.filter(
                            id__in=selected_ids,
                            programme=locked_student.programme,
                            academic_year=(
                                locked_student.current_year_of_study
                            ),
                            semester=locked_semester.semester,
                            programme__is_active=True,
                            programme__department__is_active=True,
                            course__is_active=True,
                        ).select_related("course")

                        if valid_offerings.count() != len(selected_ids):

                            messages.error(
                                request,
                                "Some selected units are no longer "
                                "available for your current semester.",
                            )

                            return redirect(
                                "students:course_registration"
                            )

                        try:
                            invoice = issue_student_invoice(
                                locked_student,
                                locked_semester,
                                issued_by=request.user,
                            )
                        except MissingFeeSchedule as error:
                            messages.error(request, str(error))
                            notify_user(
                                recipient=request.user,
                                event_type=Notification.EventType.REGISTRATION,
                                title=(
                                    "Course registration could not be completed"
                                ),
                                message=str(error),
                                target_url=reverse(
                                    "students:course_registration"
                                ),
                            )
                            return redirect(
                                "students:course_registration"
                            )

                        payment_status = get_invoice_balance(invoice)
                        if not payment_status.can_register:
                            messages.error(
                                request,
                                f"At least KES "
                                f"{payment_status.minimum_required:,.2f} "
                                "must be paid toward your semester fees "
                                "before you can register. Your credited "
                                f"amount is KES "
                                f"{payment_status.amount_paid:,.2f}.",
                            )
                            notify_user(
                                recipient=request.user,
                                event_type=Notification.EventType.REGISTRATION,
                                title=(
                                    "Course registration could not be completed"
                                ),
                                message=(
                                    "At least KES "
                                    f"{payment_status.minimum_required:,.2f} "
                                    "must be paid toward your semester fees "
                                    "before you can register."
                                ),
                                target_url=reverse(
                                    "students:course_registration"
                                ),
                            )
                            return redirect(
                                "students:course_registration"
                            )

                        # 12. Save registrations and audit records.
                        for offering in valid_offerings:

                            already_registered = (
                                CourseRegistration.objects.filter(
                                    student=locked_student,
                                    programme_course=offering,
                                ).exists()
                            )

                            if already_registered:

                                duplicate_count += 1
                                continue

                            # Create course registration.
                            registration = CourseRegistration.objects.create(
                                student=locked_student,
                                programme_course=offering,
                                academic_year=(
                                    locked_student.current_year_of_study
                                ),
                                semester=locked_semester.semester,
                                status=CourseRegistration.Status.REGISTERED,
                            )

                            # Create audit record.
                            CourseRegistrationAudit.objects.create(
                                student=locked_student,
                                course_registration=registration,
                                programme_course=offering,
                                performed_by=request.user,
                                academic_year=(
                                    locked_student.current_year_of_study
                                ),
                                semester=locked_semester.semester,
                                action=(
                                    CourseRegistrationAudit.Action.REGISTERED
                                ),
                                notes="Unit registered successfully.",
                            )

                            created_count += 1

                except IntegrityError:

                    messages.error(
                        request,
                        "A registration conflict occurred. "
                        "Please review your registrations and try again.",
                    )

                else:

                    if created_count:

                        messages.success(
                            request,
                            f"Successfully registered for "
                            f"{created_count} unit(s).",
                        )
                        notify_user(
                            recipient=request.user,
                            event_type=Notification.EventType.REGISTRATION,
                            title="Course registration successful",
                            message=(
                                f"You registered for {created_count} "
                                "course unit(s)."
                            ),
                            target_url=reverse(
                                "students:course_registration"
                            ),
                        )

                    if duplicate_count:

                        messages.warning(
                            request,
                            f"{duplicate_count} unit(s) "
                            "were already registered.",
                        )

                return redirect(
                    "students:course_registration"
                )

        else:

            form = CourseRegistrationForm(
                student=student,
                academic_semester=academic_semester,
            )

    # 13. Display registration page.
    return render(
        request,
        "students/course_registration.html",
        {
            "student": student,
            "form": form,
            "registrations": registrations,
            "academic_semester": academic_semester,
            "registration_available": registration_available,
            "registration_message": registration_message,
        },
    )


@login_required
def student_admission(request):

    if request.user.role not in ["ADMIN", "REGISTRAR"]:
        raise PermissionDenied(
            "You are not authorized to admit students."
        )

    if request.method == "POST":

        form = StudentAdmissionForm(request.POST)

        if form.is_valid():

            with transaction.atomic():

                admission_number = form.cleaned_data[
                    "admission_number"
                ]

                username_base = (
                    "student-" + slugify(admission_number)
                )[:140]

                username = username_base
                counter = 1

                while User.objects.filter(
                    username=username
                ).exists():

                    username = f"{username_base}-{counter}"
                    counter += 1

                temporary_password = get_random_string(
                    14,
                    allowed_chars=(
                        "abcdefghjkmnpqrstuvwxyz"
                        "ABCDEFGHJKMNPQRSTUVWXYZ"
                        "23456789!@#$%"
                    ),
                )

                user = User.objects.create_user(
                    username=username,
                    email=form.cleaned_data["email"],
                    password=temporary_password,
                    first_name=form.cleaned_data["first_name"],
                    last_name=form.cleaned_data["last_name"],
                    role="STUDENT",
                    must_change_password=True,
                )

                student = form.save(commit=False)
                student.user = user
                student.save()

            return render(
                request,
                "students/admission_success.html",
                {
                    "student": student,
                    "username": username,
                    "temporary_password": temporary_password,
                },
            )

    else:

        form = StudentAdmissionForm()

    return render(
        request,
        "students/admission_form.html",
        {"form": form},
    )


def _enrolment_csv_cell(value):
    if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(
        ("=", "+", "-", "@")
    ):
        return f"'{value}"
    return value


@login_required
@require_GET
def enrolment_report(request):
    user = request.user
    if not user.is_active or (
        user.role not in {"ADMIN", "REGISTRAR"} and not user.is_superuser
    ):
        raise PermissionDenied(
            "Only active registrars and administrators can view enrolment reports."
        )

    semesters = AcademicSemester.objects.order_by("-start_date")
    current_semester = semesters.filter(is_current=True).first()
    semester_id_raw = request.GET.get("semester", "").strip()
    semester_id = semester_id_raw or (
        str(current_semester.pk) if current_semester else ""
    )
    selected_semester = None
    filter_errors = []
    if semester_id:
        try:
            semester_id_value = int(semester_id)
        except ValueError:
            filter_errors.append("Choose a valid academic semester.")
        else:
            selected_semester = semesters.filter(
                pk=semester_id_value,
            ).first()
            if selected_semester is None:
                filter_errors.append("Choose a valid academic semester.")

    programme_id_raw = request.GET.get("programme", "").strip()
    course_id_raw = request.GET.get("course", "").strip()
    study_year_raw = request.GET.get("study_year", "").strip()
    registration_status = request.GET.get("status", "").strip()

    programme_id = None
    if programme_id_raw:
        try:
            programme_id = int(programme_id_raw)
        except ValueError:
            filter_errors.append("Choose a valid programme.")
        else:
            if not Programme.objects.filter(pk=programme_id).exists():
                filter_errors.append("Choose a valid programme.")

    course_id = None
    if course_id_raw:
        try:
            course_id = int(course_id_raw)
        except ValueError:
            filter_errors.append("Choose a valid course.")
        else:
            if not Course.objects.filter(pk=course_id).exists():
                filter_errors.append("Choose a valid course.")

    study_year = None
    if study_year_raw:
        try:
            study_year = int(study_year_raw)
        except ValueError:
            filter_errors.append("Study year must be a positive number.")
        else:
            if study_year < 1:
                filter_errors.append("Study year must be a positive number.")

    valid_statuses = dict(CourseRegistration.Status.choices)
    if registration_status and registration_status not in valid_statuses:
        filter_errors.append("Choose a valid registration status.")

    registrations = CourseRegistration.objects.none()
    summary_rows = []
    page_obj = None
    report_ready = selected_semester is not None
    if report_ready and not filter_errors:
        registrations = CourseRegistration.objects.filter(
            registration_date__date__range=(
                selected_semester.start_date,
                selected_semester.end_date,
            ),
            semester=selected_semester.semester,
        ).select_related(
            "student__programme",
            "programme_course__programme",
            "programme_course__course",
        )
        if programme_id:
            registrations = registrations.filter(
                programme_course__programme_id=programme_id,
            )
        if course_id:
            registrations = registrations.filter(
                programme_course__course_id=course_id,
            )
        if study_year:
            registrations = registrations.filter(
                academic_year=study_year,
            )
        if registration_status:
            registrations = registrations.filter(status=registration_status)

        summary_rows = list(
            registrations.values(
                "programme_course_id",
                "programme_course__programme__code",
                "programme_course__programme__name",
                "programme_course__academic_year",
                "programme_course__semester",
                "programme_course__course__code",
                "programme_course__course__title",
            ).annotate(
                total=Count("pk"),
                registered=Count(
                    "pk",
                    filter=Q(status=CourseRegistration.Status.REGISTERED),
                ),
                approved=Count(
                    "pk",
                    filter=Q(status=CourseRegistration.Status.APPROVED),
                ),
                dropped=Count(
                    "pk",
                    filter=Q(status=CourseRegistration.Status.DROPPED),
                ),
                completed=Count(
                    "pk",
                    filter=Q(status=CourseRegistration.Status.COMPLETED),
                ),
            ).order_by(
                "programme_course__programme__code",
                "programme_course__academic_year",
                "programme_course__semester",
                "programme_course__course__code",
            )
        )

        report_format = request.GET.get("format", "")
        if report_format in {"summary_csv", "roster_csv"}:
            response = HttpResponse(content_type="text/csv; charset=utf-8")
            export_type = "summary" if report_format == "summary_csv" else "roster"
            response["Content-Disposition"] = (
                f'attachment; filename="enrolment_{selected_semester.pk}_'
                f'{export_type}.csv"'
            )
            writer = csv.writer(response)
            writer.writerow(
                [
                    "Academic semester",
                    _enrolment_csv_cell(str(selected_semester)),
                ]
            )
            writer.writerow(
                [
                    "Registration date window",
                    _enrolment_csv_cell(
                        selected_semester.start_date.isoformat()
                    ),
                    _enrolment_csv_cell(
                        selected_semester.end_date.isoformat()
                    ),
                ]
            )
            writer.writerow([])
            if report_format == "summary_csv":
                writer.writerow(
                    [
                        "Programme code",
                        "Programme",
                        "Study year",
                        "Semester",
                        "Course code",
                        "Course title",
                        "Total matching registrations",
                        "Registered",
                        "Approved",
                        "Dropped",
                        "Completed",
                    ]
                )
                for row in summary_rows:
                    writer.writerow(
                        [
                            _enrolment_csv_cell(
                                row["programme_course__programme__code"]
                            ),
                            _enrolment_csv_cell(
                                row["programme_course__programme__name"]
                            ),
                            row["programme_course__academic_year"],
                            row["programme_course__semester"],
                            _enrolment_csv_cell(
                                row["programme_course__course__code"]
                            ),
                            _enrolment_csv_cell(
                                row["programme_course__course__title"]
                            ),
                            row["total"],
                            row["registered"],
                            row["approved"],
                            row["dropped"],
                            row["completed"],
                        ]
                    )
            else:
                writer.writerow(
                    [
                        "Admission number",
                        "Student name",
                        "Programme",
                        "Study year",
                        "Semester",
                        "Course code",
                        "Course title",
                        "Registration status",
                        "Registered on",
                    ]
                )
                for registration in registrations.order_by(
                    "student__admission_number",
                    "programme_course__course__code",
                ).iterator(chunk_size=1000):
                    student = registration.student
                    writer.writerow(
                        [
                            _enrolment_csv_cell(student.admission_number),
                            _enrolment_csv_cell(
                                " ".join(
                                    part
                                    for part in (
                                        student.first_name,
                                        student.middle_name,
                                        student.last_name,
                                    )
                                    if part
                                )
                            ),
                            _enrolment_csv_cell(student.programme.name),
                            registration.academic_year,
                            registration.semester,
                            _enrolment_csv_cell(
                                registration.programme_course.course.code
                            ),
                            _enrolment_csv_cell(
                                registration.programme_course.course.title
                            ),
                            registration.get_status_display(),
                            registration.registration_date.isoformat(),
                        ]
                    )
            return response

        page_obj = Paginator(
            registrations.order_by(
                "student__admission_number",
                "programme_course__course__code",
            ),
            100,
        ).get_page(request.GET.get("page"))

    export_filters = request.GET.copy()
    export_filters.pop("format", None)
    export_filters.pop("page", None)
    summary_filters = export_filters.copy()
    roster_filters = export_filters.copy()
    summary_filters["format"] = "summary_csv"
    roster_filters["format"] = "roster_csv"
    previous_page_query = None
    next_page_query = None
    if page_obj is not None:
        page_filters = export_filters.copy()
        if page_obj.has_previous():
            previous_filters = page_filters.copy()
            previous_filters["page"] = page_obj.previous_page_number()
            previous_page_query = previous_filters.urlencode()
        if page_obj.has_next():
            next_filters = page_filters.copy()
            next_filters["page"] = page_obj.next_page_number()
            next_page_query = next_filters.urlencode()
    context = {
        "semesters": semesters,
        "selected_semester": selected_semester,
        "programmes": Programme.objects.order_by("code"),
        "courses": Course.objects.order_by("code"),
        "study_year": study_year_raw,
        "programme_id": programme_id_raw,
        "course_id": course_id_raw,
        "registration_status": registration_status,
        "status_choices": CourseRegistration.Status.choices,
        "filter_errors": filter_errors,
        "report_ready": report_ready,
        "summary_rows": summary_rows,
        "page_obj": page_obj,
        "summary_csv_query": summary_filters.urlencode(),
        "roster_csv_query": roster_filters.urlencode(),
        "previous_page_query": previous_page_query,
        "next_page_query": next_page_query,
    }
    return render(
        request,
        "students/enrolment_report.html",
        context,
        status=400 if filter_errors else 200,
    )
