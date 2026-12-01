from django import forms
from django.utils import timezone

from academics.models import AcademicSemester

from .models import Hostel, HostelApplication


class HostelApplicationForm(forms.ModelForm):
    class Meta:
        model = HostelApplication
        fields = ("academic_semester", "preferred_hostel")
        labels = {
            "academic_semester": "Academic semester",
            "preferred_hostel": "Preferred hostel (optional)",
        }

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        today = timezone.localdate()
        self.fields["academic_semester"].queryset = (
            AcademicSemester.objects.filter(end_date__gte=today)
            .exclude(hostel_applications__student=student)
            .order_by("start_date", "semester")
        )
        self.fields["preferred_hostel"].queryset = Hostel.objects.filter(
            is_active=True,
        ).order_by("name", "code")
