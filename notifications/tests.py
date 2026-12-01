from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from library.models import Book, BookCategory, BookCopy, LibraryLoan

from .models import Notification


class NotificationInboxTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username="notification-owner",
            password="test-password",
            role="STUDENT",
        )
        self.other_user = user_model.objects.create_user(
            username="notification-other",
            password="test-password",
            role="STUDENT",
        )
        self.notification = Notification.objects.create(
            recipient=self.owner,
            event_type=Notification.EventType.FINANCE,
            title="Payment recorded",
            message="A payment was recorded.",
            target_url="/finance/student/",
        )
        self.other_notification = Notification.objects.create(
            recipient=self.other_user,
            event_type=Notification.EventType.FINANCE,
            title="Private payment",
            message="This notification belongs to another user.",
        )

    def test_inbox_shows_only_the_authenticated_users_notifications(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("notifications:inbox"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Payment recorded")
        self.assertNotContains(response, "Private payment")
        self.assertEqual(response.context["unread_count"], 1)

    def test_mark_read_is_post_only_owner_scoped_and_uses_local_redirect(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse(
                "notifications:mark_read",
                args=[self.notification.pk],
            )
        )

        self.assertRedirects(response, "/finance/student/", fetch_redirect_response=False)
        self.notification.refresh_from_db()
        self.assertIsNotNone(self.notification.read_at)

        forbidden_response = self.client.post(
            reverse(
                "notifications:mark_read",
                args=[self.other_notification.pk],
            )
        )
        self.assertEqual(forbidden_response.status_code, 404)

    def test_mark_all_read_changes_only_the_current_users_notifications(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("notifications:mark_all_read")
        )

        self.assertRedirects(
            response,
            reverse("notifications:inbox"),
            fetch_redirect_response=False,
        )
        self.notification.refresh_from_db()
        self.other_notification.refresh_from_db()
        self.assertIsNotNone(self.notification.read_at)
        self.assertIsNone(self.other_notification.read_at)


class LibraryReminderCommandTests(TestCase):
    def test_due_and_overdue_reminders_are_deduplicated(self):
        user_model = get_user_model()
        borrower = user_model.objects.create_user(
            username="library-reminder-borrower",
            password="test-password",
            role="STUDENT",
        )
        staff_user = user_model.objects.create_user(
            username="library-reminder-staff",
            password="test-password",
            role="LIBRARIAN",
        )
        category = BookCategory.objects.create(name="Notification Books")
        book = Book.objects.create(
            title="Reminder Book",
            authors="A. Writer",
            category=category,
        )
        today = timezone.localdate()
        for index, due_date in enumerate(
            [today, today - timedelta(days=1)],
            start=1,
        ):
            copy = BookCopy.objects.create(
                book=book,
                barcode=f"REMINDER-{index}",
                status=BookCopy.Status.ON_LOAN,
            )
            LibraryLoan.objects.create(
                copy=copy,
                borrower=borrower,
                checked_out_by=staff_user,
                due_date=due_date,
            )

        call_command("send_library_due_notifications")
        call_command("send_library_due_notifications")

        self.assertEqual(
            Notification.objects.filter(
                recipient=borrower,
                event_type=Notification.EventType.LIBRARY,
            ).count(),
            2,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=borrower,
                title="Library book due today",
            ).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=borrower,
                title="Library book overdue",
            ).count(),
            1,
        )
