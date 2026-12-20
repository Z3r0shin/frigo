from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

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


def bell(request):
    return render(request, "board/cloche.html", {"page": bell_page(request.user, request.GET.get("page"))})


def bell_open(request, public_id):
    note = open_notification(request.user, public_id)
    return redirect("note", public_id=note.public_id)


def bell_count(request):
    return JsonResponse({"unread": unread_count(request.user)})
