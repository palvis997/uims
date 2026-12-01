from django.contrib.auth import authenticate
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.authentication import BasicAuthentication, SessionAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from academics.models import AcademicSemester
from students.models import Student

from .models import Hostel, HostelApplication


def _student_for_user(user):
    if user.role != "STUDENT":
        raise PermissionDenied(
            "Only student accounts can access accommodation API resources."
        )
    try:
        student = Student.objects.select_related("programme").get(user=user)
    except Student.DoesNotExist as error:
        raise PermissionDenied(
            "No student profile is linked to this account."
        ) from error

    if student.status != Student.Status.ACTIVE:
        raise PermissionDenied("Only active students can submit housing applications.")
    return student


# ------------------------------------------------------------------
# PUBLIC ENDPOINTS (Any caller / PHP site)
# ------------------------------------------------------------------

@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def hostel_list(request):
    """
    GET /api/v1/accommodation/hostels/

    Returns all active hostels with their blocks, rooms, and bed counts.
    Publicly accessible without login.
    """
    hostels = (
        Hostel.objects.filter(is_active=True)
        .prefetch_related(
            "blocks",
            "blocks__rooms",
            "blocks__rooms__beds",
        )
        .order_by("name")
    )

    data = []
    for hostel in hostels:
        blocks = []
        total_beds = 0
        for block in hostel.blocks.filter(is_active=True):
            rooms = []
            block_beds = 0
            for room in block.rooms.filter(is_active=True):
                bed_count = room.beds.filter(is_active=True).count()
                block_beds += bed_count
                rooms.append(
                    {
                        "room_number": room.room_number,
                        "floor": room.floor,
                        "active_beds": bed_count,
                    }
                )
            total_beds += block_beds
            blocks.append(
                {
                    "code": block.code,
                    "name": block.name,
                    "total_beds": block_beds,
                    "rooms": rooms,
                }
            )
        data.append(
            {
                "code": hostel.code,
                "name": hostel.name,
                "address": hostel.address,
                "total_beds": total_beds,
                "blocks": blocks,
            }
        )

    return Response(data)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def semester_list(request):
    """
    GET /api/v1/accommodation/semesters/

    Returns open / upcoming academic semesters eligible for hostel applications.
    Publicly accessible so PHP dropdown can list available semesters.
    """
    today = timezone.localdate()
    semesters = AcademicSemester.objects.filter(end_date__gte=today).order_by(
        "start_date", "semester"
    )

    return Response(
        [
            {
                "id": s.pk,
                "academic_year": s.academic_year,
                "semester": s.semester,
                "display": str(s),
                "start_date": s.start_date,
                "end_date": s.end_date,
                "is_current": s.is_current,
            }
            for s in semesters
        ]
    )


# ------------------------------------------------------------------
# STUDENT ENDPOINTS (List & Apply)
# ------------------------------------------------------------------

@api_view(["GET", "POST"])
@authentication_classes([SessionAuthentication, BasicAuthentication])
@permission_classes([AllowAny])
def student_accommodation(request):
    """
    GET  /api/v1/students/me/accommodation/
         Returns the authenticated student's application history.

    POST /api/v1/students/me/accommodation/
         Submits a new hostel application for the student.

    Authentication options:
    - Standard Django session cookie (browser / logged in student)
    - HTTP Basic Authentication (username & password)
    - Or passing {"username": "...", "password": "..."} in the JSON body.
    """
    # 1. Determine student identity
    user = request.user
    if not user.is_authenticated:
        # Check if username/admission_number and password were provided in payload
        identifier = (
            request.data.get("username")
            or request.data.get("admission_number")
            or ""
        ).strip()
        raw_password = request.data.get("password", "")

        if not identifier or not raw_password:
            return Response(
                {
                    "detail": (
                        "Authentication required. Log in or provide "
                        "'username' (or 'admission_number') and 'password'."
                    )
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # If user passed admission number, resolve username
        if "/" in identifier or not identifier.startswith("student-"):
            st = Student.objects.filter(admission_number__iexact=identifier).first()
            if st and st.user:
                identifier = st.user.username

        auth_user = authenticate(username=identifier, password=raw_password)
        if auth_user is None or not auth_user.is_active:
            return Response(
                {"detail": "Invalid credentials or inactive student account."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        user = auth_user

    try:
        student = _student_for_user(user)
    except PermissionDenied as err:
        return Response({"detail": str(err)}, status=status.HTTP_403_FORBIDDEN)

    # ------------------
    # GET: List applications
    # ------------------
    if request.method == "GET":
        applications = (
            HostelApplication.objects.filter(student=student)
            .select_related(
                "academic_semester",
                "preferred_hostel",
                "allocation__bed__room__block__hostel",
            )
            .order_by("-submitted_at")
        )

        return Response(
            [
                {
                    "id": app.pk,
                    "academic_year": app.academic_semester.academic_year,
                    "semester": app.academic_semester.semester,
                    "preferred_hostel": (
                        {
                            "code": app.preferred_hostel.code,
                            "name": app.preferred_hostel.name,
                        }
                        if app.preferred_hostel
                        else None
                    ),
                    "status": app.status,
                    "status_display": app.get_status_display(),
                    "review_note": app.review_note,
                    "submitted_at": app.submitted_at,
                    "reviewed_at": app.reviewed_at,
                    "allocation": (
                        {
                            "id": app.allocation.pk,
                            "hostel_name": app.allocation.bed.room.block.hostel.name,
                            "hostel_code": app.allocation.bed.room.block.hostel.code,
                            "block": app.allocation.bed.room.block.name,
                            "room_number": app.allocation.bed.room.room_number,
                            "floor": app.allocation.bed.room.floor,
                            "bed_number": app.allocation.bed.bed_number,
                            "status": app.allocation.status,
                            "status_display": app.allocation.get_status_display(),
                            "check_in_date": app.allocation.check_in_date,
                            "check_out_date": app.allocation.check_out_date,
                        }
                        if hasattr(app, "allocation") and app.allocation
                        else None
                    ),
                }
                for app in applications
            ]
        )

    # ------------------
    # POST: Apply for hostel
    # ------------------
    today = timezone.localdate()

    # Determine semester
    semester_id = request.data.get("academic_semester_id") or request.data.get("academic_semester")
    if semester_id:
        semester = AcademicSemester.objects.filter(
            pk=semester_id, end_date__gte=today
        ).first()
        if not semester:
            return Response(
                {"detail": "Invalid or expired academic semester specified."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    else:
        # Default to current active semester
        semester = AcademicSemester.objects.filter(
            is_current=True, end_date__gte=today
        ).first()
        if not semester:
            # Fall back to next upcoming semester
            semester = AcademicSemester.objects.filter(end_date__gte=today).order_by("start_date").first()
        if not semester:
            return Response(
                {"detail": "No active or upcoming academic semester is open for applications."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # Check for duplicate application
    if HostelApplication.objects.filter(student=student, academic_semester=semester).exists():
        return Response(
            {
                "detail": (
                    f"You have already submitted an application for "
                    f"{semester.academic_year} Semester {semester.semester}."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Preferred hostel (optional)
    hostel_identifier = (
        request.data.get("preferred_hostel_code")
        or request.data.get("preferred_hostel_id")
        or request.data.get("preferred_hostel")
    )
    preferred_hostel = None
    if hostel_identifier:
        if str(hostel_identifier).isdigit():
            preferred_hostel = Hostel.objects.filter(pk=int(hostel_identifier), is_active=True).first()
        else:
            preferred_hostel = Hostel.objects.filter(code__iexact=str(hostel_identifier).strip(), is_active=True).first()

        if not preferred_hostel:
            return Response(
                {"detail": f"Hostel '{hostel_identifier}' not found or is currently inactive."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # Create application
    try:
        with transaction.atomic():
            application = HostelApplication.objects.create(
                student=student,
                academic_semester=semester,
                preferred_hostel=preferred_hostel,
                status=HostelApplication.Status.PENDING,
            )
    except IntegrityError:
        return Response(
            {"detail": "An application already exists for this semester."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    return Response(
        {
            "message": "Hostel application submitted successfully.",
            "application": {
                "id": application.pk,
                "student_admission_number": student.admission_number,
                "academic_year": semester.academic_year,
                "semester": semester.semester,
                "preferred_hostel": (
                    {
                        "code": preferred_hostel.code,
                        "name": preferred_hostel.name,
                    }
                    if preferred_hostel
                    else None
                ),
                "status": application.status,
                "status_display": application.get_status_display(),
                "submitted_at": application.submitted_at,
            },
        },
        status=status.HTTP_201_CREATED,
    )
