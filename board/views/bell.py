from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from board.models import Notification
from board.notify import push_title, unread_count
from board.visibility import get_visible_note, visible_notes

PER_PAGE = 50


def bell(request):
    user = request.user
    notifications = (
        Notification.objects.filter(recipient=user, event__note__in=visible_notes(user))
        .select_related("event__note__kid", "event__note__made_by__member", "event__actor__member")
        .order_by("-event__at", "-id")
    )
    page = Paginator(notifications, PER_PAGE).get_page(request.GET.get("page"))
    for item in page:
        item.title = push_title(item.event, user)
    return render(request, "board/cloche.html", {"page": page})


def bell_open(request, public_id):
    notification = get_object_or_404(Notification, public_id=public_id, recipient=request.user)
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    note = get_visible_note(request.user, notification.event.note.public_id)
    return redirect("note", public_id=note.public_id)


def bell_count(request):
    return JsonResponse({"unread": unread_count(request.user)})
