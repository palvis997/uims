from django.core.management.base import BaseCommand
from django.urls import reverse
from django.utils import timezone

from library.models import LibraryLoan
from notifications.models import Notification
from notifications.services import notify_user


class Command(BaseCommand):
    help = "Create deduplicated in-app reminders for due and overdue loans."

    def handle(self, *args, **options):
        today = timezone.localdate()
        due_loans = LibraryLoan.objects.filter(
            returned_at__isnull=True,
            due_date=today,
        ).select_related("borrower", "copy__book")
        overdue_loans = LibraryLoan.objects.filter(
            returned_at__isnull=True,
            due_date__lt=today,
        ).select_related("borrower", "copy__book")

        due_count = 0
        for loan in due_loans:
            notify_user(
                recipient=loan.borrower,
                event_type=Notification.EventType.LIBRARY,
                title="Library book due today",
                message=(
                    f"Return {loan.copy.book.title} today "
                    f"({loan.due_date})."
                ),
                target_url=reverse("library:index"),
                dedupe_key=f"library-loan-{loan.pk}-due",
            )
            due_count += 1

        overdue_count = 0
        for loan in overdue_loans:
            notify_user(
                recipient=loan.borrower,
                event_type=Notification.EventType.LIBRARY,
                title="Library book overdue",
                message=(
                    f"{loan.copy.book.title} was due on {loan.due_date}. "
                    "Please return it to the library."
                ),
                target_url=reverse("library:index"),
                dedupe_key=f"library-loan-{loan.pk}-overdue",
            )
            overdue_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Processed {due_count} due and {overdue_count} overdue loan(s)."
            )
        )
