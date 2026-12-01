from django.urls import path

from . import api

urlpatterns = [
    path(
        "accommodation/hostels/",
        api.hostel_list,
        name="accommodation-hostel-list",
    ),
    path(
        "accommodation/semesters/",
        api.semester_list,
        name="accommodation-semester-list",
    ),
    path(
        "accommodation/apply/",
        api.student_accommodation,
        name="accommodation-apply-alias",
    ),
    path(
        "students/me/accommodation/",
        api.student_accommodation,
        name="student-accommodation",
    ),
]
