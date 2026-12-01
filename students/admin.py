from django.contrib import admin

from .models import (
    Student,
    CourseRegistration,
    CourseRegistrationAudit,
)


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):

    list_display = (
        "admission_number",
        "first_name",
        "last_name",
        "programme",
        "admission_year",
        "current_year_of_study",
        "status",
    )

    search_fields = (
        "admission_number",
        "first_name",
        "last_name",
        "email",
    )

    list_filter = (
        "status",
        "programme",
        "admission_year",
        "current_year_of_study",
        "gender",
    )

    readonly_fields = ("created_at", "updated_at")

    fieldsets = (
        ("Account and Admission", {
            "fields": (
                "user",
                "admission_number",
                "admission_date",
                "admission_year",
                "status",
            )
        }),
        ("Personal Information", {
            "fields": (
                "first_name",
                "middle_name",
                "last_name",
                "date_of_birth",
                "gender",
            )
        }),
        ("Contact Information", {
            "fields": (
                "email",
                "phone_number",
                "postal_address",
            )
        }),
        ("Academic Information", {
            "fields": (
                "programme",
                "current_year_of_study",
            )
        }),
        ("System Information", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )


@admin.register(CourseRegistration)
class CourseRegistrationAdmin(admin.ModelAdmin):

    list_display = (
        "student",
        "get_course_code",
        "get_course_title",
        "academic_year",
        "semester",
        "status",
        "registration_date",
    )

    search_fields = (
        "student__admission_number",
        "student__first_name",
        "student__last_name",
        "programme_course__course__code",
        "programme_course__course__title",
    )

    list_filter = (
        "status",
        "academic_year",
        "semester",
        "registration_date",
    )

    readonly_fields = (
        "registration_date",
        "created_at",
        "updated_at",
    )

    list_per_page = 25

    @admin.display(description="Course Code")
    def get_course_code(self, obj):
        return obj.programme_course.course.code

    @admin.display(description="Course Title")
    def get_course_title(self, obj):
        return obj.programme_course.course.title


@admin.register(CourseRegistrationAudit)
class CourseRegistrationAuditAdmin(admin.ModelAdmin):

    list_display = (
        "student",
        "get_course_code",
        "get_course_title",
        "academic_year",
        "semester",
        "action",
        "performed_by",
        "timestamp",
    )

    search_fields = (
        "student__admission_number",
        "student__first_name",
        "student__last_name",
        "programme_course__course__code",
        "programme_course__course__title",
        "performed_by__username",
    )

    list_filter = (
        "action",
        "academic_year",
        "semester",
        "timestamp",
    )

    readonly_fields = (
        "student",
        "course_registration",
        "programme_course",
        "performed_by",
        "academic_year",
        "semester",
        "action",
        "timestamp",
        "notes",
    )

    list_per_page = 30

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Course Code")
    def get_course_code(self, obj):
        return obj.programme_course.course.code

    @admin.display(description="Course Title")
    def get_course_title(self, obj):
        return obj.programme_course.course.title