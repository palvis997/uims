
from django.urls import path
from . import views

app_name = "students"

urlpatterns = [
    path(
        "dashboard/",
        views.student_dashboard,
        name="dashboard",
    ),

    path(
        "gpa/",
        views.student_gpa,
        name="gpa",
    ),

    path(
        "admission/",
        views.student_admission,
        name="admission",
    ),

    path(
        "reports/enrolment/",
        views.enrolment_report,
        name="enrolment_report",
    ),

    path(
        "course-registration/",
        views.course_registration,
        name="course_registration",
    ),

    path(
        "course-registration/<int:registration_id>/drop/",
        views.drop_course,
        name="drop_course",
    ),
]
