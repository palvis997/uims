import logging
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.db import transaction

from accounts.institutional_emails import (
    generate_student_institutional_email,
    generate_staff_institutional_email,
    STAFF_EMAIL_DOMAIN,
    STUDENT_EMAIL_DOMAIN,
)

User = get_user_model()
logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Provisions official university institutional emails (@studentskyu.ac.ke and @kyu.ac.ke) for students and staff."

    def handle(self, *args, **options):
        self.stdout.write("Beginning institutional email provisioning...")

        from students.models import Student
        from academics.models import Lecturer

        students_count = 0
        lecturers_count = 0
        staff_count = 0

        with transaction.atomic():
            # 1. Provision Students
            for student in Student.objects.select_related("user"):
                inst_email = generate_student_institutional_email(
                    last_name=student.last_name,
                    admission_number=student.admission_number,
                )
                update_fields = ["email"]
                if (
                    student.email
                    and not student.email.lower().endswith(f"@{STUDENT_EMAIL_DOMAIN}")
                    and not student.recovery_email
                ):
                    student.recovery_email = student.email
                    update_fields.append("recovery_email")
                student.email = inst_email
                student.save(update_fields=update_fields)

                if student.user:
                    student.user.email = inst_email
                    student.user.save(update_fields=["email"])

                students_count += 1
                self.stdout.write(
                    f"  [Student] {student.admission_number} ({student.first_name} {student.last_name}) -> {inst_email}"
                )

            # 2. Provision Lecturers
            for lecturer in Lecturer.objects.select_related("user"):
                inst_email = generate_staff_institutional_email(
                    first_name=lecturer.first_name,
                    last_name=lecturer.last_name,
                    staff_number=lecturer.staff_number,
                )
                update_fields = ["email"]
                if (
                    lecturer.email
                    and not lecturer.email.lower().endswith(f"@{STAFF_EMAIL_DOMAIN}")
                    and not lecturer.recovery_email
                ):
                    lecturer.recovery_email = lecturer.email
                    update_fields.append("recovery_email")
                lecturer.email = inst_email
                lecturer.save(update_fields=update_fields)

                if lecturer.user:
                    lecturer.user.email = inst_email
                    lecturer.user.save(update_fields=["email"])

                lecturers_count += 1
                self.stdout.write(
                    f"  [Lecturer] {lecturer.staff_number} ({lecturer.first_name} {lecturer.last_name}) -> {inst_email}"
                )

            # 3. Provision Admin / Other Users without institutional emails
            for user in User.objects.filter(role__in=[User.Role.ADMIN, User.Role.REGISTRAR, User.Role.FINANCE, User.Role.LIBRARIAN, User.Role.ACCOMMODATION]):
                if not user.email.endswith(STAFF_EMAIL_DOMAIN):
                    clean_user = user.username.replace("-", ".").replace("_", ".")
                    inst_email = f"{clean_user}@{STAFF_EMAIL_DOMAIN}"
                    user.email = inst_email
                    user.save(update_fields=["email"])
                    staff_count += 1
                    self.stdout.write(f"  [Staff/Admin] {user.username} -> {inst_email}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully provisioned institutional emails: "
                f"{students_count} student(s), {lecturers_count} lecturer(s), {staff_count} staff user(s)."
            )
        )
