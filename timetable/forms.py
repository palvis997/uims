from django import forms

from academics.models import LecturerCourseAssignment, ProgrammeCourse

from .models import TimetableRoom, TimetableSlot


class TimetableRoomForm(forms.ModelForm):
    class Meta:
        model = TimetableRoom
        fields = ("code", "name", "building", "capacity")


class TimetableSlotForm(forms.ModelForm):
    course_offerings = forms.ModelMultipleChoiceField(
        queryset=ProgrammeCourse.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        label="Student cohorts",
    )

    class Meta:
        model = TimetableSlot
        fields = (
            "assignment",
            "course_offerings",
            "weekday",
            "start_time",
            "end_time",
            "room",
        )
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        assignments = LecturerCourseAssignment.objects.filter(
            status=LecturerCourseAssignment.Status.ACTIVE,
            lecturer__employment_status="ACTIVE",
            lecturer__user__is_active=True,
            course__is_active=True,
        ).select_related(
            "course",
            "lecturer",
            "academic_semester",
        )
        self.fields["assignment"].queryset = assignments
        self.fields["room"].queryset = TimetableRoom.objects.filter(
            is_active=True,
        )
        self.fields["course_offerings"].queryset = (
            ProgrammeCourse.objects.filter(
                semester__in=assignments.values_list(
                    "academic_semester__semester",
                    flat=True,
                ),
                programme__is_active=True,
                programme__department__is_active=True,
                course__is_active=True,
            )
            .select_related("programme")
            .order_by("programme__code", "academic_year")
        )

    def clean(self):
        cleaned_data = super().clean()
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")
        if start_time and end_time and end_time <= start_time:
            self.add_error("end_time", "End time must be after start time.")
        assignment = cleaned_data.get("assignment")
        offerings = cleaned_data.get("course_offerings")
        if assignment and offerings:
            if any(
                offering.course_id != assignment.course_id
                or offering.semester != assignment.academic_semester.semester
                for offering in offerings
            ):
                self.add_error(
                    "course_offerings",
                    "Choose only cohorts offered for the selected course "
                    "and academic semester.",
                )
        return cleaned_data
