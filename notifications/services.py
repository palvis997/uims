from .models import Notification


def notify_user(
    *,
    recipient,
    event_type,
    title,
    message,
    target_url="",
    dedupe_key=None,
):
    if dedupe_key:
        notification, _ = Notification.objects.get_or_create(
            dedupe_key=dedupe_key,
            defaults={
                "recipient": recipient,
                "event_type": event_type,
                "title": title,
                "message": message,
                "target_url": target_url,
            },
        )
        return notification

    notification = Notification(
        recipient=recipient,
        event_type=event_type,
        title=title,
        message=message,
        target_url=target_url,
    )
    notification.full_clean()
    notification.save()
    return notification
