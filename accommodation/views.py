from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from students.models import Student

from .forms import HostelApplicationForm
from .models import HostelApplication


def _active_student_for_request(user):
    if not user.is_active or user.role != "STUDENT":
        raise PermissionDenied(
            "Only active student accounts can submit housing applications."
        )
    try:
        student = Student.objects.get(user=user)
    except Student.DoesNotExist as error:
        raise PermissionDenied(
            "No student profile is linked to this account."
        ) from error
    if student.status != Student.Status.ACTIVE:
        raise PermissionDenied(
            "Only active students can submit housing applications."
        )
    return student


@login_required
@require_http_methods(["GET", "POST"])
def applications(request):
    student = _active_student_for_request(request.user)
    existing_applications = (
        HostelApplication.objects.filter(student=student)
        .select_related(
            "academic_semester",
            "preferred_hostel",
            "allocation__bed__room__block__hostel",
        )
    )

    if request.method == "POST":
        form = HostelApplicationForm(request.POST, student=student)
        if form.is_valid():
            application = form.save(commit=False)
            application.student = student
            try:
                with transaction.atomic():
                    application.save()
            except IntegrityError:
                form.add_error(
                    "academic_semester",
                    "An application already exists for that semester.",
                )
            else:
                messages.success(
                    request,
                    "Your housing application was submitted for review.",
                )
                return redirect("accommodation:applications")
    else:
        form = HostelApplicationForm(student=student)

    return render(
        request,
        "accommodation/applications.html",
        {
            "form": form,
            "applications": existing_applications,
        },
    )
