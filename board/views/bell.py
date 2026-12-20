from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from board.models import Notification
from board.notify import push_title, unread_count
from board.visibility import get_visible_note, visible_notes

PER_PAGE = 50


def bell_page(user, number):
    """One page of the bell: notifications of notes the user may still see, newest first, each with a title."""
    notifications = (
        Notification.objects.filter(recipient=user, event__note__in=visible_notes(user))
        .select_related("event__note__recipient", "event__note__made_by__member", "event__actor__member")
        .order_by("-event__at", "-id")
    )
    page = Paginator(notifications, PER_PAGE).get_page(number)
    for item in page:
        item.title = push_title(item.event, user)
    return page


def open_notification(user, public_id):
    """Mark the account's notification read, then return its note (Http404 when the note is now hidden)."""
    notification = get_object_or_404(Notification, public_id=public_id, recipient=user)
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    return get_visible_note(user, notification.event.note.public_id)


def mark_all_read(user, up_to=None):
    """Mark the account's unread notifications read, up to the newest one it was shown (a notification's public id;
    none or unknown: all of them). Returns how many were marked."""
    unread = Notification.objects.filter(recipient=user, read_at__isnull=True)
    try:
        limit = Notification.objects.filter(recipient=user, public_id=up_to).values_list("id", flat=True).first()
    except ValidationError:
        limit = None
    if limit is not None:
        unread = unread.filter(id__lte=limit)
    return unread.update(read_at=timezone.now())


def read_note_notifications(user, note):
    """Opening a note reads the account's notifications about it, however the note was reached."""
    Notification.objects.filter(recipient=user, event__note=note, read_at__isnull=True).update(read_at=timezone.now())


def bell(request):
    user = request.user
    # The newest unread one marks how far « Tout marquer comme lu » goes; unread notifications are never cleaned up.
    unread = Notification.objects.filter(recipient=user, read_at__isnull=True)
    newest = unread.order_by("-id").values_list("public_id", flat=True).first()
    ctx = {"page": bell_page(user, request.GET.get("page")), "newest": newest, "unread": unread_count(user)}
    return render(request, "board/cloche.html", ctx)


@require_POST
def bell_read_all(request):
    mark_all_read(request.user, request.POST.get("jusqua"))
    return redirect("bell")


def bell_open(request, public_id):
    note = open_notification(request.user, public_id)
    return redirect("note", public_id=note.public_id)


def bell_count(request):
    return JsonResponse({"unread": unread_count(request.user)})
