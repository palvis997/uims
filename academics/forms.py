from django import forms

from .models import AttendanceSession, AttendanceRecord


class AttendanceSessionForm(forms.ModelForm):

    class Meta:
        model = AttendanceSession

        fields = [
            "session_date",
            "start_time",
            "end_time",
            "topic",
        ]

        widgets = {
            "session_date": forms.DateInput(
                attrs={
                    "type": "date",
                    "class": "form-control",
                }
            ),

            "start_time": forms.TimeInput(
                attrs={
                    "type": "time",
                    "class": "form-control",
                }
            ),

            "end_time": forms.TimeInput(
                attrs={
                    "type": "time",
                    "class": "form-control",
                }
            ),

            "topic": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Enter lesson topic",
                }
            ),
        }

    def clean(self):
        cleaned_data = super().clean()

        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")

        if start_time and end_time and end_time <= start_time:
            self.add_error(
                "end_time",
                "End time must be later than start time.",
            )

        return cleaned_data


class AttendanceRecordForm(forms.ModelForm):

    class Meta:
        model = AttendanceRecord

        fields = [
            "status",
            "notes",
        ]

        widgets = {
            "status": forms.Select(
                attrs={
                    "class": "form-select",
                }
            ),

            "notes": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Optional attendance notes",
                }
            ),
        }


from .models import Assessment, StudentAssessmentMark


class AssessmentForm(forms.ModelForm):

    class Meta:
        model = Assessment

        fields = [
            "title",
            "assessment_type",
            "maximum_marks",
            "weight_percentage",
            "assessment_date",
            "due_date",
            "instructions",
        ]

        widgets = {
            "title": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Example: CAT 1",
            }),

            "assessment_type": forms.Select(attrs={
                "class": "form-select",
            }),

            "maximum_marks": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0.01",
                "step": "0.01",
            }),

            "weight_percentage": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0.01",
                "max": "100",
                "step": "0.01",
            }),

            "assessment_date": forms.DateInput(attrs={
                "type": "date",
                "class": "form-control",
            }),

            "due_date": forms.DateInput(attrs={
                "type": "date",
                "class": "form-control",
            }),

            "instructions": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Enter assessment instructions",
            }),
        }

    def __init__(self, *args, **kwargs):
        self.assignment = kwargs.pop("assignment", None)
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()

        maximum_marks = cleaned_data.get("maximum_marks")
        weight = cleaned_data.get("weight_percentage")
        assessment_date = cleaned_data.get("assessment_date")
        due_date = cleaned_data.get("due_date")

        if maximum_marks is not None and maximum_marks <= 0:
            self.add_error(
                "maximum_marks",
                "Maximum marks must be greater than zero.",
            )

        if weight is not None and not (0 < weight <= 100):
            self.add_error(
                "weight_percentage",
                "Weight must be between 0 and 100.",
            )

        if assessment_date and self.assignment:
            semester = self.assignment.academic_semester

            if not (
                semester.start_date
                <= assessment_date
                <= semester.end_date
            ):
                self.add_error(
                    "assessment_date",
                    "Assessment date must fall within the assigned semester.",
                )

        if due_date and assessment_date and due_date < assessment_date:
            self.add_error(
                "due_date",
                "Due date cannot be earlier than the assessment date.",
            )

        return cleaned_data


class StudentAssessmentMarkForm(forms.ModelForm):

    class Meta:
        model = StudentAssessmentMark

        fields = [
            "marks_obtained",
            "feedback",
        ]

        widgets = {
            "marks_obtained": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0",
                "step": "0.01",
            }),

            "feedback": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Optional lecturer feedback",
            }),
        }
