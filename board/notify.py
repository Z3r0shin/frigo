"""Who hears about an event: Notification rows (the bell) and web pushes (the phone)."""
import json
import logging
import re
from datetime import timedelta
from urllib.parse import urlsplit

from urllib3.util import parse_url

from django.conf import settings
from django.db import transaction
from pywebpush import WebPushException, webpush

from .models import EventKind, Notification, Role, Status, member_of

logger = logging.getLogger(__name__)


PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com")
PUSH_HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com")
MAX_ENDPOINT = 2048
HOST_PATTERN = re.compile(r"^[a-z0-9.-]+$")
MAX_KEY = 255


def valid_endpoint(endpoint):
    """True for an https URL on a known push service host; the server only ever posts to these (no SSRF)."""
    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > MAX_ENDPOINT:
        return False
    if "\\" in endpoint or "@" in endpoint:
        return False
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname
        if parts.username is not None or parts.password is not None or parts.port is not None:
            return False
        # requests/urllib3 is what really connects: it must read the same host as urlsplit does.
        if (parse_url(endpoint).host or "").lower() != host:
            return False
    except ValueError:
        return False
    if parts.scheme != "https" or not host or not HOST_PATTERN.match(host):
        return False
    return host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES)


def _parents():
    from django.contrib.auth import get_user_model

    return set(get_user_model().objects.filter(member__role=Role.PARENT, is_active=True))


def _kid_account(note):
    account = note.recipient.account
    return {account} if account is not None and account.is_active else set()


def _actor_is_parent(event):
    member = member_of(event.actor) if event.actor is not None else None
    return member is not None and member.is_parent


def recipients(event):
    """The accounts to tell about the event, never its actor."""
    from .actions import answerers  # actions imports this module

    from .actions import asker_side

    note, kind = event.note, event.kind
    from .actions import participants

    if kind == EventKind.COMMENTED:
        found = participants(note)
    elif kind in (EventKind.REASKED, EventKind.REFUSAL_OK):
        found = set(answerers(note))
        if kind == EventKind.REASKED and _actor_is_parent(event) and not note.for_parent:
            found |= _parents()  # the other parent hears of it, as when a parent posts to a kid
    elif kind in (EventKind.REASK_BLOCKED, EventKind.REASK_UNBLOCK):
        found = _kid_account(note)
    elif note.for_parent:  # between the parents only; never a kid
        if kind in (EventKind.POSTED, EventKind.WARNING_SENT):
            found = set(answerers(note))
        elif kind == EventKind.ANSWERED:
            found = set(asker_side(note))
        elif kind == EventKind.ECHU:
            found = {note.made_by, *answerers(note)}
        else:
            found = set()
    elif kind == EventKind.POSTED:
        found = _kid_account(note) | _parents() if note.made_by_parent else _parents()
    elif kind == EventKind.ANSWERED:
        # Whoever asked hears the answer; when a parent answers for the kid (the shopping list), the kid hears too.
        found = set(asker_side(note)) | (_kid_account(note) if _actor_is_parent(event) else set())
    elif kind == EventKind.ECHU:
        found = _kid_account(note) | _parents()
    elif kind == EventKind.WARNING_SENT:
        found = set(answerers(note))
    else:  # edited, withdrawn
        found = set()
    found.discard(event.actor)
    return found


def _name(user):
    member = member_of(user) if user is not None else None
    return member.name if member is not None else "Quelqu'un"


def push_title(event, recipient):
    """The push's title for one recipient. It never carries the note's text."""
    note = event.note
    if event.kind == EventKind.POSTED:
        if note.made_by_parent:
            target = "toi" if recipient == note.recipient.account else note.recipient.name
            return f"Nouvelle note de {_name(note.made_by)} pour {target}"
        return f"Nouvelle note de {note.recipient.name}"
    if event.kind == EventKind.ANSWERED:
        return f"{_name(event.actor)} a répondu : {Status(event.status).label}"
    if event.kind == EventKind.COMMENTED:
        return f"{_name(event.actor)} a commenté une note"
    if event.kind == EventKind.REASKED:
        if recipient == note.recipient.account:
            return f"{_name(event.actor)} redemande : note pour toi"
        return f"{_name(event.actor)} redemande : note pour {note.recipient.name}"
    if event.kind == EventKind.REFUSAL_OK:
        return f"{_name(event.actor)} a accepté ton refus"
    if event.kind == EventKind.REASK_BLOCKED:
        return "Redemander n'est plus possible pour ta note"
    if event.kind == EventKind.REASK_UNBLOCK:
        return "Redemander est de nouveau possible pour ta note"
    if event.kind == EventKind.ECHU:
        return f"Note échue : {note.recipient.name}"
    if event.kind == EventKind.WARNING_SENT:
        return f"Échéance demain : note de {note.recipient.name}"
    return ""


def on_event(event):
    """Write the bell rows now (inside the action's transaction); push once it has committed."""
    users = sorted(recipients(event), key=lambda u: u.pk)
    Notification.objects.bulk_create([Notification(recipient=u, event=event) for u in users])
    if not users:
        return
    url = f"/notes/{event.note.public_id}/"
    titles = [(u, push_title(event, u)) for u in users]

    def send_all():
        for user, title in titles:
            send_push(user, title, url)

    transaction.on_commit(send_all)


def send_push(user, title, url):
    """Push to each of the user's devices. Never raises: a push must not fail an action or a tick."""
    try:
        _send_push(user, title, url)
    except Exception as exc:  # noqa: BLE001 - a push must never break the caller
        logger.warning("Push to user %s failed: %s", getattr(user, "pk", None), exc)


def _send_push(user, title, url):
    contact = settings.FRIDGE_PUSH_CONTACT
    if not contact:
        logger.warning("FRIDGE_PUSH_CONTACT is empty: push not sent.")
        return
    claims = {"sub": contact if contact.startswith("mailto:") else f"mailto:{contact}"}
    key = str(settings.DATA_DIR / "vapid_private.pem")
    data = json.dumps({"title": title, "url": url})
    for sub in list(user.push_subscriptions.all()):
        if not valid_endpoint(sub.endpoint):
            logger.warning("Push skipped: subscription %s has a disallowed endpoint.", sub.pk)
            continue
        try:
            webpush(
                subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                data=data,
                vapid_private_key=key,
                vapid_claims=dict(claims),
                ttl=86400,
                timeout=10,
            )
        except WebPushException as exc:
            if getattr(exc.response, "status_code", None) in (404, 410):
                sub.delete()
            else:
                logger.warning("Push to subscription %s failed: %s", sub.pk, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Push to subscription %s failed: %s", sub.pk, exc)


def unread_count(user):
    """Unread notifications of notes the user may still see (same rule as the bell list)."""
    from .visibility import visible_notes

    return Notification.objects.filter(
        recipient=user, read_at__isnull=True, event__note__in=visible_notes(user)
    ).count()


READ_KEPT = timedelta(hours=24)


def prune_read_notifications(now):
    """Delete notifications read more than 24 hours ago (the note's history keeps every event). Returns how many."""
    deleted, _ = Notification.objects.filter(read_at__lt=now - READ_KEPT).delete()
    return deleted
