from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from academics.gpa import calculate_gpa
from academics.models import AcademicSemester, CourseResult

from .models import Student


def _student_for_request(request):
    if request.user.role != "STUDENT":
        raise PermissionDenied(
            "Only student accounts can access student API resources."
        )
    try:
        return Student.objects.select_related(
            "programme",
            "programme__department",
        ).get(user=request.user)
    except Student.DoesNotExist as error:
        raise PermissionDenied(
            "No student profile is linked to this account."
        ) from error


def _gpa_payload(gpa_result):
    return {
        "gpa": gpa_result.gpa,
        "credit_hours": gpa_result.credit_hours,
        "course_count": gpa_result.course_count,
        "repeat_course_codes": gpa_result.repeat_course_codes,
        "requires_review": gpa_result.requires_review,
    }


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def student_profile(request):
    student = _student_for_request(request)
    return Response(
        {
            "admission_number": student.admission_number,
            "first_name": student.first_name,
            "middle_name": student.middle_name,
            "last_name": student.last_name,
            "email": student.email,
            "programme": {
                "code": student.programme.code,
                "name": student.programme.name,
            },
            "current_year_of_study": student.current_year_of_study,
            "status": student.status,
        }
    )


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def student_results(request):
    student = _student_for_request(request)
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
            "academic_semester__start_date",
            "course_registration__programme_course__course__code",
        )
    )
    return Response(
        [
            {
                "course_code": (
                    result.course_registration.programme_course.course.code
                ),
                "course_title": (
                    result.course_registration.programme_course.course.title
                ),
                "academic_year": result.academic_semester.academic_year,
                "semester": result.academic_semester.semester,
                "final_percentage": result.final_percentage,
                "letter_grade": result.letter_grade,
                "grade_points": result.grade_points,
                "credit_hours": result.credit_hours,
            }
            for result in results
        ]
    )


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def student_gpa(request):
    student = _student_for_request(request)
    semester_ids = (
        CourseResult.objects.filter(
            course_registration__student=student,
            is_published=True,
        )
        .values_list("academic_semester_id", flat=True)
        .distinct()
    )
    semesters = AcademicSemester.objects.filter(
        pk__in=semester_ids,
    ).order_by("start_date")
    return Response(
        {
            "cumulative": _gpa_payload(calculate_gpa(student)),
            "semesters": [
                {
                    "academic_year": semester.academic_year,
                    "semester": semester.semester,
                    **_gpa_payload(calculate_gpa(student, semester)),
                }
                for semester in semesters
            ],
        }
    )
