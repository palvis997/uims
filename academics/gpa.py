from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from .models import CourseRepeatPolicy, CourseResult


@dataclass(frozen=True)
class GPAResult:
    gpa: Decimal | None
    credit_hours: int
    course_count: int
    repeat_course_codes: tuple[str, ...]
    requires_review: bool


def calculate_gpa(student, academic_semester=None):
    results = list(
        CourseResult.objects.filter(
            course_registration__student=student,
            is_published=True,
        )
        .select_related(
            "academic_semester",
            "course_registration",
            "course_registration__programme_course",
            "course_registration__programme_course__course",
        )
        .order_by(
            "academic_semester__start_date",
            "course_registration__created_at",
            "pk",
        )
    )

    if academic_semester is not None:
        results = [
            result
            for result in results
            if result.academic_semester_id == academic_semester.pk
        ]

    if not results:
        return GPAResult(
            gpa=None,
            credit_hours=0,
            course_count=0,
            repeat_course_codes=(),
            requires_review=False,
        )

    attempts_by_course = {}
    for result in results:
        course = result.course_registration.programme_course.course
        attempts_by_course.setdefault(course.pk, []).append(result)

    repeat_course_codes = tuple(
        sorted(
            attempts[0]
            .course_registration.programme_course.course.code
            for attempts in attempts_by_course.values()
            if len(attempts) > 1
        )
    )

    if repeat_course_codes and not CourseRepeatPolicy.objects.exists():
        return GPAResult(
            gpa=None,
            credit_hours=sum(result.credit_hours for result in results),
            course_count=len(results),
            repeat_course_codes=repeat_course_codes,
            requires_review=True,
        )

    selected_results = [
        max(
            attempts,
            key=lambda result: (
                result.academic_semester.start_date,
                result.course_registration.created_at,
                result.pk,
            ),
        )
        for attempts in attempts_by_course.values()
    ]

    credit_hours = sum(result.credit_hours for result in selected_results)
    if credit_hours == 0:
        return GPAResult(
            gpa=None,
            credit_hours=0,
            course_count=0,
            repeat_course_codes=repeat_course_codes,
            requires_review=False,
        )

    weighted_grade_points = sum(
        (
            result.grade_points * result.credit_hours
            for result in selected_results
        ),
        start=Decimal("0"),
    )
    gpa = (weighted_grade_points / credit_hours).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    return GPAResult(
        gpa=gpa,
        credit_hours=credit_hours,
        course_count=len(selected_results),
        repeat_course_codes=repeat_course_codes,
        requires_review=False,
    )
