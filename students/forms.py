from django import forms

from academics.models import (
    Programme,
    ProgrammeCourse,
    AcademicSemester,
)

from .models import Student, CourseRegistration


class StudentAdmissionForm(forms.ModelForm):

    programme = forms.ModelChoiceField(
        queryset=Programme.objects.filter(
            is_active=True
        ).select_related("department"),
        empty_label="Select a programme",
    )

    class Meta:
        model = Student

        fields = [
            "admission_number",
            "first_name",
            "middle_name",
            "last_name",
            "date_of_birth",
            "gender",
            "email",
            "phone_number",
            "postal_address",
            "programme",
            "admission_date",
            "admission_year",
            "status",
        ]

        widgets = {
            "date_of_birth": forms.DateInput(
                attrs={"type": "date"}
            ),
            "admission_date": forms.DateInput(
                attrs={"type": "date"}
            ),
        }

    def clean_admission_number(self):
        admission_number = self.cleaned_data[
            "admission_number"
        ].strip().upper()

        if Student.objects.filter(
            admission_number=admission_number
        ).exists():
            raise forms.ValidationError(
                "This admission number is already registered."
            )

        return admission_number

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class CourseRegistrationForm(forms.Form):

    courses = forms.ModelMultipleChoiceField(
        label="Select Units",
        queryset=ProgrammeCourse.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        required=True,
    )

    def __init__(
        self,
        *args,
        student,
        academic_semester,
        **kwargs
    ):
        super().__init__(*args, **kwargs)

        self.student = student
        self.academic_semester = academic_semester

        current_year = student.current_year_of_study
        current_semester = academic_semester.semester

        # Only units belonging to the student's current
        # programme, year of study and current semester.
        available_courses = ProgrammeCourse.objects.filter(
            programme=student.programme,
            academic_year=current_year,
            semester=current_semester,
            programme__is_active=True,
            programme__department__is_active=True,
            course__is_active=True,
        ).select_related(
            "programme",
            "course",
            "course__department",
        )

        # Exclude units already registered by this student.
        registered_course_ids = CourseRegistration.objects.filter(
            student=student,
        ).values_list(
            "programme_course_id",
            flat=True,
        )

        available_courses = available_courses.exclude(
            id__in=registered_course_ids
        )

        self.fields["courses"].queryset = available_courses

        self.fields["courses"].label_from_instance = (
            lambda offering: (
                f"{offering.course.code} - "
                f"{offering.course.title} "
                f"({'Compulsory' if offering.course_type == 'COMPULSORY' else 'Elective'})"
            )
        )

    def clean(self):
        cleaned_data = super().clean()

        courses = cleaned_data.get("courses")

        current_year = self.student.current_year_of_study
        current_semester = self.academic_semester.semester

        if courses:
            valid_courses = ProgrammeCourse.objects.filter(
                programme=self.student.programme,
                academic_year=current_year,
                semester=current_semester,
                programme__is_active=True,
                programme__department__is_active=True,
                course__is_active=True,
                id__in=courses.values_list("id", flat=True),
            )

            if valid_courses.count() != courses.count():
                raise forms.ValidationError(
                    "Some selected units are not available "
                    "for your current year and semester."
                )

        return cleaned_data