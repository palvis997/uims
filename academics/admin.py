
from django.contrib import admin

from .models import (
    Faculty,
    Department,
    Programme,
    Course,
    ProgrammeCourse,
    AcademicSemester,
    Lecturer,
    LecturerCourseAssignment,
    AttendanceSession,
    AttendanceRecord,
    Assessment,
    StudentAssessmentMark,
    GradingScale,
    GradeBand,
    CourseResult,
    CourseRepeatPolicy,
)


# =========================================================
# ACADEMIC STRUCTURE
# =========================================================

@admin.register(Faculty)
class FacultyAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_active", "created_at")
    search_fields = ("code", "name")
    list_filter = ("is_active",)


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "faculty", "is_active")
    search_fields = ("code", "name", "faculty__name")
    list_filter = ("faculty", "is_active")


@admin.register(Programme)
class ProgrammeAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "name",
        "department",
        "qualification",
        "study_mode",
        "is_active",
    )
    search_fields = ("code", "name", "department__name")
    list_filter = ("qualification", "study_mode", "is_active")


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "title",
        "department",
        "credit_hours",
        "is_active",
    )
    search_fields = ("code", "title", "department__name")
    list_filter = ("department", "is_active")


@admin.register(ProgrammeCourse)
class ProgrammeCourseAdmin(admin.ModelAdmin):
    list_display = (
        "programme",
        "course",
        "academic_year",
        "semester",
        "course_type",
    )
    list_filter = (
        "programme",
        "academic_year",
        "semester",
        "course_type",
    )
    search_fields = (
        "programme__code",
        "course__code",
        "course__title",
    )


@admin.register(AcademicSemester)
class AcademicSemesterAdmin(admin.ModelAdmin):
    list_display = (
        "academic_year",
        "semester",
        "reporting_date",
        "registration_deadline",
        "is_current",
        "registration_open",
    )

    list_filter = (
        "academic_year",
        "semester",
        "is_current",
        "registration_open",
    )

    search_fields = ("academic_year",)

    readonly_fields = (
        "registration_deadline",
        "created_at",
        "updated_at",
    )

    fieldsets = (
        ("Academic Period", {
            "fields": (
                "academic_year",
                "semester",
                "start_date",
                "end_date",
            )
        }),
        ("Registration Period", {
            "fields": (
                "reporting_date",
                "registration_deadline",
                "registration_open",
            )
        }),
        ("Current Semester Settings", {
            "fields": ("is_current",)
        }),
        ("System Information", {
            "fields": (
                "created_at",
                "updated_at",
            )
        }),
    )


# =========================================================
# LECTURER MANAGEMENT
# =========================================================

@admin.register(Lecturer)
class LecturerAdmin(admin.ModelAdmin):
    list_display = (
        "staff_number",
        "first_name",
        "last_name",
        "department",
        "designation",
        "employment_status",
        "email",
    )

    search_fields = (
        "staff_number",
        "first_name",
        "middle_name",
        "last_name",
        "email",
        "department__name",
    )

    list_filter = (
        "department",
        "employment_status",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    fieldsets = (
        ("Account Information", {
            "fields": (
                "user",
                "staff_number",
            )
        }),
        ("Personal Information", {
            "fields": (
                "first_name",
                "middle_name",
                "last_name",
                "email",
                "phone_number",
            )
        }),
        ("Employment Information", {
            "fields": (
                "department",
                "designation",
                "employment_status",
                "date_joined",
            )
        }),
        ("System Information", {
            "fields": (
                "created_at",
                "updated_at",
            )
        }),
    )

    list_select_related = ("user", "department")


@admin.register(LecturerCourseAssignment)
class LecturerCourseAssignmentAdmin(admin.ModelAdmin):
    list_display = (
        "lecturer",
        "course",
        "academic_semester",
        "status",
        "assigned_by",
        "assigned_at",
    )

    search_fields = (
        "lecturer__staff_number",
        "lecturer__first_name",
        "lecturer__last_name",
        "course__code",
        "course__title",
        "academic_semester__academic_year",
    )

    list_filter = (
        "status",
        "academic_semester",
        "course__department",
    )

    readonly_fields = ("assigned_at",)

    fieldsets = (
        ("Teaching Assignment", {
            "fields": (
                "lecturer",
                "course",
                "academic_semester",
                "status",
            )
        }),
        ("Assignment Records", {
            "fields": (
                "assigned_by",
                "assigned_at",
                "notes",
            )
        }),
    )

    list_select_related = (
        "lecturer",
        "course",
        "academic_semester",
        "assigned_by",
    )


# =========================================================
# ATTENDANCE MANAGEMENT
# =========================================================

@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = (
        "assignment",
        "session_date",
        "start_time",
        "end_time",
        "created_by",
    )

    search_fields = (
        "assignment__course__code",
        "assignment__course__title",
        "assignment__lecturer__first_name",
        "assignment__lecturer__last_name",
        "topic",
    )

    list_filter = (
        "session_date",
        "assignment__academic_semester",
        "assignment__course",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_select_related = (
        "assignment",
        "assignment__course",
        "assignment__lecturer",
        "created_by",
    )


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = (
        "session",
        "course_registration",
        "status",
        "marked_by",
        "marked_at",
    )

    search_fields = (
        "course_registration__student__admission_number",
        "course_registration__student__first_name",
        "course_registration__student__last_name",
        "session__assignment__course__code",
    )

    list_filter = (
        "status",
        "session__session_date",
        "session__assignment__course",
    )

    readonly_fields = ("marked_at",)

    list_select_related = (
        "session",
        "course_registration",
        "course_registration__student",
        "marked_by",
    )


# =========================================================
# ASSESSMENT AND MARKS MANAGEMENT
# =========================================================

@admin.register(Assessment)
class AssessmentAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "assignment",
        "assessment_type",
        "maximum_marks",
        "weight_percentage",
        "assessment_date",
        "status",
    )

    list_filter = (
        "assessment_type",
        "status",
        "assessment_date",
    )

    search_fields = (
        "title",
        "assignment__course__code",
        "assignment__course__title",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )


@admin.register(StudentAssessmentMark)
class StudentAssessmentMarkAdmin(admin.ModelAdmin):
    list_display = (
        "assessment",
        "course_registration",
        "marks_obtained",
        "is_published",
        "marked_by",
        "marked_at",
    )

    list_filter = (
        "is_published",
        "assessment",
    )

    search_fields = (
        "assessment__title",
        "course_registration__student__admission_number",
    )

    readonly_fields = ("marked_at",)


# =========================================================
# GRADING SCALE MANAGEMENT
# =========================================================

class GradeBandInline(admin.TabularInline):
    model = GradeBand
    extra = 1
    fields = (
        "minimum_percentage",
        "maximum_percentage",
        "letter_grade",
        "grade_points",
        "description",
    )


@admin.register(GradingScale)
class GradingScaleAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "qualification",
        "programme",
        "is_active",
        "created_at",
    )

    list_filter = (
        "qualification",
        "is_active",
    )

    search_fields = (
        "name",
        "description",
        "programme__code",
        "programme__name",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    inlines = [GradeBandInline]


@admin.register(GradeBand)
class GradeBandAdmin(admin.ModelAdmin):
    list_display = (
        "grading_scale",
        "minimum_percentage",
        "maximum_percentage",
        "letter_grade",
        "grade_points",
    )

    list_filter = (
        "grading_scale",
        "letter_grade",
    )

    search_fields = (
        "letter_grade",
        "grading_scale__name",
    )


# =========================================================
# FINAL COURSE RESULTS
# =========================================================

@admin.register(CourseResult)
class CourseResultAdmin(admin.ModelAdmin):
    list_display = (
        "course_registration",
        "academic_semester",
        "final_percentage",
        "letter_grade",
        "grade_points",
        "credit_hours",
        "is_published",
    )

    list_filter = (
        "academic_semester",
        "letter_grade",
        "is_published",
    )

    search_fields = (
        "course_registration__student__admission_number",
        "course_registration__student__first_name",
        "course_registration__student__last_name",
        "course_registration__programme_course__course__code",
    )

    readonly_fields = (
        "course_registration",
        "academic_semester",
        "grading_scale",
        "grade_band",
        "final_percentage",
        "letter_grade",
        "grade_points",
        "credit_hours",
        "assessment_weight_total",
        "is_published",
        "calculated_at",
        "calculated_by",
        "published_at",
        "published_by",
    )

    list_select_related = (
        "course_registration",
        "course_registration__student",
        "academic_semester",
        "grading_scale",
        "grade_band",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CourseRepeatPolicy)
class CourseRepeatPolicyAdmin(admin.ModelAdmin):
    list_display = ("rule", "updated_at")
    readonly_fields = ("updated_at",)

    def has_add_permission(self, request):
        return (
            not CourseRepeatPolicy.objects.exists()
            and super().has_add_permission(request)
        )
