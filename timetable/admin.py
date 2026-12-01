from django.contrib import admin

from .models import TimetableRoom, TimetableSlot


@admin.register(TimetableRoom)
class TimetableRoomAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "building", "capacity", "is_active")
    list_filter = ("is_active", "building")
    search_fields = ("code", "name", "building")


@admin.register(TimetableSlot)
class TimetableSlotAdmin(admin.ModelAdmin):
    list_display = (
        "assignment",
        "weekday",
        "start_time",
        "end_time",
        "room",
        "is_active",
        "updated_by",
    )
    list_filter = (
        "assignment__academic_semester",
        "weekday",
        "room",
        "is_active",
    )
    search_fields = (
        "assignment__course__code",
        "assignment__lecturer__staff_number",
        "room__code",
    )
    filter_horizontal = ("course_offerings",)
    readonly_fields = ("created_by", "created_at", "updated_at")
