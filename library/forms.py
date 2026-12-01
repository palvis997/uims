from decimal import Decimal

from django import forms
from django.core.validators import MinValueValidator

from .models import (
    Book,
    BookCategory,
    BookCopy,
    LibraryFineTransaction,
    LibraryPolicy,
)


class BookCategoryForm(forms.ModelForm):
    class Meta:
        model = BookCategory
        fields = ("name",)


class BookForm(forms.ModelForm):
    class Meta:
        model = Book
        fields = (
            "title",
            "authors",
            "isbn",
            "category",
            "publisher",
            "publication_year",
            "description",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = BookCategory.objects.order_by("name")


class BookCopyForm(forms.ModelForm):
    class Meta:
        model = BookCopy
        fields = ("book", "barcode")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["book"].queryset = Book.objects.filter(
            is_active=True,
        ).order_by("title")


class CheckoutForm(forms.Form):
    borrower_identifier = forms.CharField(
        max_length=100,
        label="Student admission number or lecturer staff number",
    )
    barcode = forms.CharField(max_length=50)


class FineTransactionForm(forms.Form):
    transaction_type = forms.ChoiceField(
        choices=LibraryFineTransaction.Type.choices,
    )
    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    reference = forms.CharField(max_length=100, required=False)


class LibraryPolicyForm(forms.ModelForm):
    class Meta:
        model = LibraryPolicy
        fields = (
            "loan_period_days",
            "maximum_active_loans",
            "maximum_renewals",
            "overdue_fine_per_day",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["overdue_fine_per_day"].validators.append(
            MinValueValidator(Decimal("0.00"))
        )
