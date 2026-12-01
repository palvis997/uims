from decimal import Decimal

from django import forms
from django.core.validators import MinValueValidator

from academics.models import AcademicSemester, Programme

from .models import FeeSchedule, StudentPayment, StudentRefund


class FeeScheduleForm(forms.ModelForm):
    class Meta:
        model = FeeSchedule
        fields = (
            "programme",
            "academic_semester",
            "study_year",
            "amount",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["programme"].queryset = Programme.objects.filter(
            is_active=True,
        ).order_by("code")
        self.fields[
            "academic_semester"
        ].queryset = AcademicSemester.objects.order_by(
            "-start_date",
        )
        self.fields["amount"].validators.append(
            MinValueValidator(Decimal("0.01"))
        )


class StudentPaymentForm(forms.ModelForm):
    class Meta:
        model = StudentPayment
        fields = ("reference", "method", "amount")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amount"].validators.append(
            MinValueValidator(Decimal("0.01"))
        )


class StudentRefundForm(forms.ModelForm):
    class Meta:
        model = StudentRefund
        fields = ("reference", "amount")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amount"].validators.append(
            MinValueValidator(Decimal("0.01"))
        )
