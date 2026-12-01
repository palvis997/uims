from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F

from students.models import CourseRegistration

from .models import (
    Assessment,
    CourseResult,
    GradeBand,
    GradingScale,
    LecturerCourseAssignment,
    StudentAssessmentMark,
)


class GradingError(Exception):
    pass


def _grading_scale_for_student(student):
    scopes = (
        GradingScale.objects.filter(
            programme_id=student.programme_id,
            is_active=True,
        ),
        GradingScale.objects.filter(
            programme__isnull=True,
            qualification=student.programme.qualification,
            is_active=True,
        ),
        GradingScale.objects.filter(
            programme__isnull=True,
            qualification__isnull=True,
            is_active=True,
        ),
    )

    for scales in scopes:
        matching_scales = list(scales[:2])
        if len(matching_scales) > 1:
            raise GradingError(
                "More than one active grading scale matches this student."
            )
        if matching_scales:
            return matching_scales[0]

    raise GradingError(
        "No active grading scale is configured for this student."
    )


def _grade_band_for_percentage(grading_scale, percentage):
    bands = list(
        GradeBand.objects.filter(
            grading_scale=grading_scale,
            minimum_percentage__lte=percentage,
            maximum_percentage__gte=percentage,
        )[:2]
    )

    if not bands:
        raise GradingError(
            f"No grade band covers {percentage}% in {grading_scale.name}."
        )
    if len(bands) > 1:
        raise GradingError(
            f"Multiple grade bands cover {percentage}% in {grading_scale.name}."
        )
    return bands[0]


def get_result_registrations(assignment):
    semester_number = assignment.academic_semester.semester
    programme_courses = assignment.course.programme_offerings.filter(
        semester=semester_number,
        programme__is_active=True,
        programme__department__is_active=True,
        course__is_active=True,
    )
    return (
        CourseRegistration.objects.filter(
            programme_course__in=programme_courses,
            programme_course__programme_id=F("student__programme_id"),
            academic_year=F("programme_course__academic_year"),
            student__current_year_of_study=F(
                "programme_course__academic_year"
            ),
            semester=semester_number,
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
            "programme_course__course",
        )
        .order_by("student__admission_number", "pk")
    )


def calculate_course_results(assignment, user):
    if not isinstance(assignment, LecturerCourseAssignment):
        raise TypeError("assignment must be a LecturerCourseAssignment.")

    with transaction.atomic():
        assessments = list(
            Assessment.objects.select_for_update()
            .filter(
                assignment__course_id=assignment.course_id,
                assignment__academic_semester_id=(
                    assignment.academic_semester_id
                ),
            )
            .select_related("assignment")
            .order_by("pk")
        )

        if not assessments:
            raise GradingError(
                "There are no assessments for this course and semester."
            )

        if any(
            assessment.status != Assessment.Status.PUBLISHED
            for assessment in assessments
        ):
            raise GradingError(
                "Publish every assessment before calculating course results."
            )

        assessment_weight_total = sum(
            (assessment.weight_percentage for assessment in assessments),
            start=Decimal("0.00"),
        )
        if assessment_weight_total != Decimal("100.00"):
            raise GradingError(
                "Published assessment weights must total exactly 100%."
            )

        registrations = list(
            get_result_registrations(assignment)
            .select_for_update()
        )

        if not registrations:
            raise GradingError(
                "There are no eligible course registrations to calculate."
            )

        registration_ids = [registration.pk for registration in registrations]
        marks = list(
            StudentAssessmentMark.objects.select_for_update()
            .filter(
                assessment_id__in=[
                    assessment.pk for assessment in assessments
                ],
                course_registration_id__in=registration_ids,
                is_published=True,
            )
        )
        marks_by_key = {
            (mark.course_registration_id, mark.assessment_id): mark
            for mark in marks
        }

        missing_marks = [
            registration.student.admission_number
            for registration in registrations
            if any(
                (registration.pk, assessment.pk) not in marks_by_key
                for assessment in assessments
            )
        ]
        if missing_marks:
            raise GradingError(
                "Published marks are missing for: "
                + ", ".join(missing_marks)
                + "."
            )

        existing_results = {
            result.course_registration_id: result
            for result in CourseResult.objects.select_for_update().filter(
                course_registration_id__in=registration_ids
            )
        }
        if any(result.is_published for result in existing_results.values()):
            raise GradingError(
                "Published course results cannot be recalculated."
            )

        calculated_results = []
        for registration in registrations:
            weighted_percentage = sum(
                (
                    marks_by_key[(registration.pk, assessment.pk)]
                    .marks_obtained
                    / assessment.maximum_marks
                    * assessment.weight_percentage
                    for assessment in assessments
                ),
                start=Decimal("0"),
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            grading_scale = _grading_scale_for_student(registration.student)
            grade_band = _grade_band_for_percentage(
                grading_scale,
                weighted_percentage,
            )
            course = registration.programme_course.course
            if course.credit_hours <= 0:
                raise GradingError(
                    f"{course.code} must have positive credit hours "
                    "before results can be calculated."
                )

            result = existing_results.get(registration.pk)
            if result is None:
                result = CourseResult(
                    course_registration=registration,
                )

            result.academic_semester = assignment.academic_semester
            result.grading_scale = grading_scale
            result.grade_band = grade_band
            result.final_percentage = weighted_percentage
            result.letter_grade = grade_band.letter_grade
            result.grade_points = grade_band.grade_points
            result.credit_hours = course.credit_hours
            result.assessment_weight_total = assessment_weight_total
            result.calculated_by = user

            try:
                result.full_clean()
            except ValidationError as error:
                raise GradingError(
                    f"Could not validate the result for "
                    f"{registration.student.admission_number}: {error}"
                ) from error

            result.save()
            calculated_results.append(result)

        return calculated_results
