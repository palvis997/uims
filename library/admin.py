from django.contrib import admin

from .models import (
    Book,
    BookCategory,
    BookCopy,
    LibraryFine,
    LibraryFineTransaction,
    LibraryLoan,
    LibraryLoanAudit,
    LibraryPolicy,
)


@admin.register(LibraryPolicy)
class LibraryPolicyAdmin(admin.ModelAdmin):
    list_display = (
        "loan_period_days",
        "maximum_active_loans",
        "maximum_renewals",
        "overdue_fine_per_day",
        "updated_at",
    )

    def has_add_permission(self, request):
        return not LibraryPolicy.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BookCategory)
class BookCategoryAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    list_display = ("title", "authors", "isbn", "category", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("title", "authors", "isbn")


@admin.register(BookCopy)
class BookCopyAdmin(admin.ModelAdmin):
    list_display = ("barcode", "book", "status", "added_at")
    list_filter = ("status",)
    search_fields = ("barcode", "book__title", "book__isbn")
    readonly_fields = ("status", "added_at")


@admin.register(LibraryLoan)
class LibraryLoanAdmin(admin.ModelAdmin):
    list_display = (
        "copy",
        "borrower",
        "checked_out_by",
        "checked_out_at",
        "due_date",
        "returned_at",
        "renewed_count",
    )
    list_filter = ("returned_at", "due_date")
    search_fields = (
        "copy__barcode",
        "copy__book__title",
        "borrower__username",
    )
    readonly_fields = tuple(
        field.name for field in LibraryLoan._meta.fields
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LibraryFine)
class LibraryFineAdmin(admin.ModelAdmin):
    list_display = ("loan", "amount_assessed", "assessed_at")
    readonly_fields = ("loan", "amount_assessed", "assessed_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LibraryFineTransaction)
class LibraryFineTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "fine",
        "transaction_type",
        "amount",
        "reference",
        "recorded_by",
        "recorded_at",
    )
    readonly_fields = tuple(
        field.name for field in LibraryFineTransaction._meta.fields
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LibraryLoanAudit)
class LibraryLoanAuditAdmin(admin.ModelAdmin):
    list_display = (
        "loan",
        "action",
        "performed_by",
        "previous_due_date",
        "new_due_date",
        "recorded_at",
    )
    list_filter = ("action", "recorded_at")
    readonly_fields = tuple(
        field.name for field in LibraryLoanAudit._meta.fields
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
