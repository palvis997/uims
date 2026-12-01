from django.contrib import admin
from django.http import HttpResponse
from django.urls import path, include

from accounts.views import (
    MandatoryPasswordChangeView,
    administrator_workspace,
    dashboard_redirect,
)
from config.views import health, home

urlpatterns = [
    path("", home, name="home"),
    path("health/", health, name="health"),

    path(
        "accounts/dashboard/",
        dashboard_redirect,
        name="dashboard_redirect",
    ),
    path(
        "administration/",
        administrator_workspace,
        name="administrator_workspace",
    ),

    path("admin/", admin.site.urls),

    path(
        "accounts/password_change/",
        MandatoryPasswordChangeView.as_view(),
        name="password_change",
    ),

    path("accounts/", include("accounts.urls")),
    path("accounts/", include("django.contrib.auth.urls")),

    path("students/", include("students.urls")),

    path("academics/", include("academics.urls")),

    path("finance/", include("finance.urls")),
    path("library/", include("library.urls")),
    path("timetable/", include("timetable.urls")),
    path("accommodation/", include("accommodation.urls")),
    path("notifications/", include("notifications.urls")),

    path("api/v1/", include("students.api_urls")),
    path("api/v1/", include("finance.api_urls")),
    path("api/v1/", include("accommodation.api_urls")),
    path("service-worker.js", lambda request: HttpResponse(status=204)),
    path("favicon.ico", lambda request: HttpResponse(status=204)),
]