from django.urls import path

from . import views


app_name = "academics"


urlpatterns = [
    # Lecturer dashboard
    path(
        "lecturer/dashboard/",
        views.lecturer_dashboard,
        name="lecturer_dashboard",
    ),

        # Assessment management
    path(
        "lecturer/courses/<int:assignment_id>/assessments/",
        views.assessment_list,
        name="assessment_list",
    ),

    path(
        "lecturer/courses/<int:assignment_id>/assessments/create/",
        views.create_assessment,
        name="create_assessment",
    ),

    path(
        "lecturer/courses/<int:assignment_id>/results/",
        views.course_results,
        name="course_results",
    ),

    path(
        "lecturer/courses/<int:assignment_id>/results/calculate/",
        views.calculate_course_results_view,
        name="calculate_course_results",
    ),

    path(
        "results/<int:assignment_id>/publish/",
        views.publish_course_results,
        name="publish_course_results",
    ),

    path(
        "lecturer/assessments/<int:assessment_id>/marks/",
        views.enter_assessment_marks,
        name="enter_assessment_marks",
    ),

    path(
        "lecturer/assessments/<int:assessment_id>/publish/",
        views.publish_assessment_results,
        name="publish_assessment_results",
    ),

    # Lecturer class list
    path(
        "lecturer/courses/<int:assignment_id>/students/",
        views.lecturer_class_list,
        name="lecturer_class_list",
    ),

    # Attendance management
    path(
        "lecturer/courses/<int:assignment_id>/attendance/",
        views.attendance_sessions,
        name="attendance_sessions",
    ),

    path(
        "lecturer/courses/<int:assignment_id>/attendance/report/",
        views.attendance_report,
        name="attendance_report",
    ),

    # Create attendance session
    path(
        "lecturer/courses/<int:assignment_id>/attendance/create/",
        views.create_attendance_session,
        name="create_attendance_session",
    ),

    # Mark student attendance
    path(
        "lecturer/attendance/<int:session_id>/mark/",
        views.mark_attendance,
        name="mark_attendance",
    ),
]