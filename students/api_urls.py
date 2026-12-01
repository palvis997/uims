from django.urls import path

from . import api


urlpatterns = [
    path("students/me/", api.student_profile, name="student-profile"),
    path(
        "students/me/results/",
        api.student_results,
        name="student-results",
    ),
    path("students/me/gpa/", api.student_gpa, name="student-gpa"),
]
