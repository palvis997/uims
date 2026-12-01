from django.contrib import admin
from django.db.models import Count, Q
from django.utils import timezone

from .models import (
    BedAllocation,
    Hostel,
    HostelApplication,
    HostelBed,
    HostelBlock,
    HostelRoom,
)


class InventoryModelAdmin(admin.ModelAdmin):
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Hostel)
class HostelAdmin(InventoryModelAdmin):
    list_display = ("code", "name", "address", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("code", "name", "address")


@admin.register(HostelBlock)
class HostelBlockAdmin(InventoryModelAdmin):
    list_display = ("hostel", "code", "name", "is_active", "updated_at")
    list_filter = ("hostel", "is_active")
    search_fields = ("hostel__code", "hostel__name", "code", "name")
    list_select_related = ("hostel",)


@admin.register(HostelRoom)
class HostelRoomAdmin(InventoryModelAdmin):
    list_display = (
        "block",
        "room_number",
        "floor",
        "active_beds",
        "is_active",
        "updated_at",
    )
    list_filter = ("block__hostel", "block", "floor", "is_active")
    search_fields = (
        "block__hostel__code",
        "block__code",
        "room_number",
    )
    list_select_related = ("block__hostel",)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _active_bed_count=Count(
                "beds",
                filter=Q(beds__is_active=True),
            ),
        )

    @admin.display(description="Active beds", ordering="_active_bed_count")
    def active_beds(self, obj):
        return obj._active_bed_count


@admin.register(HostelBed)
class HostelBedAdmin(InventoryModelAdmin):
    list_display = ("room", "bed_number", "is_active", "updated_at")
    list_filter = ("room__block__hostel", "room__block", "is_active")
    search_fields = (
        "room__block__hostel__code",
        "room__block__code",
        "room__room_number",
        "bed_number",
    )
    list_select_related = ("room__block__hostel",)


@admin.register(HostelApplication)
class HostelApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "academic_semester",
        "preferred_hostel",
        "status",
        "allocation_status",
        "submitted_at",
        "reviewed_by",
    )
    list_filter = ("status", "academic_semester", "preferred_hostel")
    search_fields = (
        "student__admission_number",
        "student__first_name",
        "student__last_name",
        "student__user__username",
    )
    list_select_related = (
        "student",
        "academic_semester",
        "preferred_hostel",
        "reviewed_by",
        "allocation__bed__room__block__hostel",
    )

    @admin.display(description="Bed Allocation")
    def allocation_status(self, obj):
        if hasattr(obj, "allocation") and obj.allocation:
            return f"{obj.allocation.bed} ({obj.allocation.get_status_display()})"
        if obj.status == HostelApplication.Status.APPROVED:
            return "Eligible (Unallocated)"
        return "—"
    readonly_fields = (
        "student",
        "academic_semester",
        "preferred_hostel",
        "submitted_at",
        "reviewed_by",
        "reviewed_at",
        "updated_at",
    )
    fields = (
        "student",
        "academic_semester",
        "preferred_hostel",
        "status",
        "review_note",
        "submitted_at",
        "reviewed_by",
        "reviewed_at",
        "updated_at",
    )

    def _is_accommodation_staff(self, request):
        user = request.user
        return user.is_active and (
            user.is_superuser
            or (
                user.is_staff
                and user.role in {"ADMIN", "ACCOMMODATION"}
            )
        )

    def has_view_permission(self, request, obj=None):
        return self._is_accommodation_staff(request) and super().has_view_permission(
            request,
            obj,
        )

    def has_change_permission(self, request, obj=None):
        return self._is_accommodation_staff(request) and super().has_change_permission(
            request,
            obj,
        )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        previous_status = None
        previous_note = None
        if change:
            previous = HostelApplication.objects.get(pk=obj.pk)
            previous_status = previous.status
            previous_note = previous.review_note

        if obj.status == HostelApplication.Status.PENDING:
            obj.reviewed_by = None
            obj.reviewed_at = None
        elif (
            not change
            or previous_status != obj.status
            or previous_note != obj.review_note
        ):
            obj.reviewed_by = request.user
            obj.reviewed_at = timezone.now()

        super().save_model(request, obj, form, change)


@admin.register(BedAllocation)
class BedAllocationAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "bed_info",
        "academic_semester",
        "status",
        "allocated_at",
        "check_in_date",
        "check_out_date",
        "allocated_by",
    )
    list_filter = (
        "status",
        "academic_semester",
        "bed__room__block__hostel",
        "bed__room__block",
    )
    search_fields = (
        "student__admission_number",
        "student__first_name",
        "student__last_name",
        "bed__bed_number",
        "bed__room__room_number",
        "bed__room__block__name",
        "bed__room__block__hostel__name",
    )
    list_select_related = (
        "student",
        "bed__room__block__hostel",
        "academic_semester",
        "allocated_by",
        "application",
    )
    readonly_fields = ("allocated_at", "updated_at")
    actions = ["mark_checked_in", "mark_checked_out", "revoke_allocation"]

    @admin.display(description="Bed & Room", ordering="bed__room__room_number")
    def bed_info(self, obj):
        return f"{obj.bed.room.block.hostel.code} - {obj.bed.room.block.code} - Room {obj.bed.room.room_number} (Bed {obj.bed.bed_number})"

    def _is_accommodation_staff(self, request):
        user = request.user
        return user.is_active and (
            user.is_superuser
            or (user.is_staff and user.role in {"ADMIN", "ACCOMMODATION"})
        )

    def has_view_permission(self, request, obj=None):
        return self._is_accommodation_staff(request) and super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return self._is_accommodation_staff(request) and super().has_change_permission(request, obj)

    def has_add_permission(self, request):
        return self._is_accommodation_staff(request) and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "application":
            # Only approved applications without an active allocation
            kwargs["queryset"] = HostelApplication.objects.filter(
                status=HostelApplication.Status.APPROVED,
            ).filter(
                Q(allocation__isnull=True)
            ).select_related("student", "academic_semester")
        elif db_field.name == "bed":
            # Only active beds
            kwargs["queryset"] = HostelBed.objects.filter(
                is_active=True,
                room__is_active=True,
                room__block__is_active=True,
                room__block__hostel__is_active=True,
            ).select_related("room__block__hostel")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        if not change:
            if not obj.allocated_by:
                obj.allocated_by = request.user
            # Auto sync student and semester from the application
            if obj.application:
                obj.student = obj.application.student
                obj.academic_semester = obj.application.academic_semester
        super().save_model(request, obj, form, change)

    @admin.action(description="Mark selected allocations as Checked In")
    def mark_checked_in(self, request, queryset):
        count = queryset.filter(status=BedAllocation.Status.ALLOCATED).update(
            status=BedAllocation.Status.CHECKED_IN,
            check_in_date=timezone.now(),
        )
        self.message_user(request, f"{count} student(s) marked as Checked In.")

    @admin.action(description="Mark selected allocations as Checked Out")
    def mark_checked_out(self, request, queryset):
        count = queryset.filter(status=BedAllocation.Status.CHECKED_IN).update(
            status=BedAllocation.Status.CHECKED_OUT,
            check_out_date=timezone.now(),
        )
        self.message_user(request, f"{count} student(s) marked as Checked Out.")

    @admin.action(description="Revoke selected bed allocations")
    def revoke_allocation(self, request, queryset):
        count = queryset.filter(
            status__in=[BedAllocation.Status.ALLOCATED, BedAllocation.Status.CHECKED_IN]
        ).update(
            status=BedAllocation.Status.REVOKED,
            check_out_date=timezone.now(),
        )
        self.message_user(request, f"{count} allocation(s) revoked.")

