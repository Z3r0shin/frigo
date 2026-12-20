"""The note actions: post, edit, withdraw, answer. Views and the API both call these, so each rule exists once."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import deadlines, notify
from .models import Category, Event, EventKind, ListItem, Member, Note, Role, Status, member_of

ANSWER_STATUSES = (Status.ACCEPTE, Status.REFUSE, Status.FAIT)


KEEP = object()  # "leave this field as the locked row has it" (edit_note)


class NotAllowed(Exception):
    """The action is refused; the message is user-facing French."""


def _member(actor):
    member = member_of(actor)
    if member is None:
        raise NotAllowed("Ce compte n'est pas un membre de la famille.")
    return member


def _local_date(now):
    return timezone.localtime(now).date()


def _check_deadline(deadline, now):
    if deadline is not None and deadline < _local_date(now) + timedelta(days=1):
        raise NotAllowed("L'échéance doit être demain ou plus tard.")


def _echu_moment_ahead(deadline, now):
    """True when the deadline's Échu moment has not come yet (no deadline counts as not passed)."""
    return deadline is None or deadlines.echu_moment(deadline) > now


def _invalid_message(exc):
    """A fixed Quebec French message for a model validation error (the model's own texts are English)."""
    return "La note est incomplète ou invalide."


def _lock(note):
    """Re-read the note inside the transaction (a no-op lock on SQLite, where IMMEDIATE does the locking)."""
    return Note.objects.select_for_update().select_related("recipient", "made_by", "category").get(pk=note.pk)


def _record(note, kind, actor, now, **fields):
    event = Event.objects.create(note=note, kind=kind, actor=actor, at=now, **fields)
    notify.on_event(event)
    return event


# Actions rely on may_change/answerers excluding siblings; views must fetch the note via get_visible_note first.
def may_change(user, note):
    """May this account edit or withdraw the note: the maker, or any parent when a parent made it for a kid.

    A note between the parents belongs to its maker alone: the recipient parent answers it, never edits it."""
    member = member_of(user)
    if member is None:
        return False
    if note.made_by_id == user.pk:
        return True
    return member.is_parent and note.made_by_parent and not note.for_parent


def _active_parents():
    return list(get_user_model().objects.filter(member__role=Role.PARENT, is_active=True).order_by("pk"))


def asker_side(note):
    """The active accounts on the asking side: those who may edit or withdraw it (see may_change)."""
    candidates = _active_parents()
    if note.made_by not in candidates:
        candidates.append(note.made_by)
    return sorted((u for u in candidates if u.is_active and may_change(u, note)), key=lambda u: u.pk)


def answerers(note):
    """The accounts that may answer: the other side from whoever made the note."""
    if note.for_parent:
        account = note.recipient.account
        return [account] if account is not None and account.is_active else []
    parents = _active_parents()
    if not note.made_by_parent:
        return parents
    kid_account = note.recipient.account
    if kid_account is not None and kid_account.is_active:
        return [kid_account]
    return parents


MAX_ITEMS = 30
MAX_ITEM_LENGTH = 200


def split_items(text):
    """A list note's items: its non-empty lines, stripped, in order."""
    found = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if len(found) > MAX_ITEMS or any(len(line) > MAX_ITEM_LENGTH for line in found):
        raise NotAllowed("La liste est trop longue.")
    return found


def _set_items(note, text):
    """Replace a list note's items with the lines of `text` (ticks reset). Nothing for a plain note."""
    if not note.is_list:
        return
    found = split_items(text)
    if not found:
        raise NotAllowed("La liste est vide.")
    note.items.all().delete()
    ListItem.objects.bulk_create([ListItem(note=note, position=i, text=t) for i, t in enumerate(found)])


def post_note(actor, *, recipient, text, category, private, deadline, now, is_list=False):
    member = _member(actor)
    if not member.is_parent and recipient.pk != member.pk:
        raise NotAllowed("Un enfant ne peut publier que pour lui-même.")
    if member.is_parent and recipient.pk == member.pk:
        raise NotAllowed("Choisissez à qui est destinée la note.")
    if recipient.role == Role.PARENT:
        private = False  # a note between the parents is hidden from the kids anyway
    if not category.active:
        raise NotAllowed("Cette catégorie est retirée.")
    _check_deadline(deadline, now)
    with transaction.atomic():
        note = Note(
            recipient=recipient, made_by=actor, text=text, category=category, private=private,
            deadline=deadline, created_at=now, changed_at=now, is_list=is_list,
        )
        try:
            note.full_clean(exclude=["public_id"])
        except ValidationError as exc:
            raise NotAllowed(_invalid_message(exc)) from exc
        note.save()
        _set_items(note, text)
        _record(note, EventKind.POSTED, actor, now)
    return note


def edit_note(actor, note, *, text=KEEP, category=KEEP, private=KEEP, deadline=KEEP, is_list=KEEP, now):
    """Edit a note. A field passed as KEEP is taken from the row re-read inside the transaction."""
    member = _member(actor)
    with transaction.atomic():
        note = _lock(note)
        text = note.text if text is KEEP else text
        category = note.category if category is KEEP else category
        private = note.private if private is KEEP else private
        deadline = note.deadline if deadline is KEEP else deadline
        is_list = note.is_list if is_list is KEEP else is_list
        if not may_change(actor, note):
            raise NotAllowed("Vous ne pouvez pas modifier cette note.")
        if note.withdrawn_at is not None:
            raise NotAllowed("Cette note est retirée.")
        if note.first_answered_at is not None:
            raise NotAllowed("Cette note a déjà reçu une réponse.")
        if category.pk != note.category_id and not category.active:
            raise NotAllowed("Cette catégorie est retirée.")
        if deadline != note.deadline:
            _check_deadline(deadline, now)
        old = {
            "text": note.text,
            "category": note.category_id,
            "private": note.private,
            "deadline": note.deadline.isoformat() if note.deadline else None,
        }
        note.text, note.category, note.private, note.deadline = text, category, private, deadline
        if note.for_parent:
            note.private = False
        if not is_list and note.is_list:
            note.items.all().delete()
        note.is_list = is_list
        if note.status == Status.ECHU and _echu_moment_ahead(deadline, now):
            note.status = Status.NOUVEAU
        note.changed_at = now
        try:
            note.full_clean(exclude=["public_id"])
        except ValidationError as exc:
            raise NotAllowed(_invalid_message(exc)) from exc
        note.save()
        _set_items(note, text)
        _record(note, EventKind.EDITED, actor, now, data={"old": old})
    return note


def withdraw_note(actor, note, *, now):
    member = _member(actor)
    with transaction.atomic():
        note = _lock(note)
        if not may_change(actor, note):
            raise NotAllowed("Vous ne pouvez pas retirer cette note.")
        if note.withdrawn_at is not None:
            raise NotAllowed("Cette note est déjà retirée.")
        note.withdrawn_at = now
        note.changed_at = now
        note.save(update_fields=["withdrawn_at", "changed_at"])
        _record(note, EventKind.WITHDRAWN, actor, now)
    return note


def real_explanation(text):
    """The hidden rule for a refusal or a « Redemander »: a few real words, not "xxxxxxx".

    Never shown to the family; the error messages only ask for an explanation."""
    text = (text or "").strip()
    return len(text) >= 7 and " " in text


def _live(note):
    if note.withdrawn_at is not None:
        raise NotAllowed("Cette note est retirée.")
    if note.closed_at is not None:
        raise NotAllowed("Cette note est fermée.")


def answer_note(actor, note, *, status, comment, now):
    member = _member(actor)
    if status not in ANSWER_STATUSES:
        raise NotAllowed("Réponse invalide.")
    with transaction.atomic():
        note = _lock(note)
        if actor.pk not in {a.pk for a in answerers(note)}:
            raise NotAllowed("Ce n'est pas à vous de répondre à cette note.")
        _live(note)
        if status == Status.REFUSE and not member.is_parent and note.made_by_parent and not real_explanation(comment):
            raise NotAllowed("Explique ta réponse.")
        note.status = status
        note.changed_at = now
        fields = ["status", "changed_at"]
        if note.first_answered_at is None:
            note.first_answered_at = now
            fields.append("first_answered_at")
        note.save(update_fields=fields)
        _record(note, EventKind.ANSWERED, actor, now, status=status, comment=comment)
    return note


def can_settle(user, note):
    """May this account use « D'accord » or « Redemander »: a refused, live note, on its asking side.

    A note for a member without an account has none: the parents are both its asker and its answer side."""
    return (
        note.status == Status.REFUSE
        and note.withdrawn_at is None
        and note.closed_at is None
        and note.recipient.account_id is not None
        and user.pk in {u.pk for u in asker_side(note)}
    )


def _check_settle(actor, note):
    _live(note)
    if note.status != Status.REFUSE:
        raise NotAllowed("Cette note n'a pas été refusée.")
    if not can_settle(actor, note):
        raise NotAllowed("Ce n'est pas à vous de régler cette note.")


def accept_refusal(actor, note, *, now):
    """« D'accord »: the asker accepts the refusal; the note is closed and stays Refusé."""
    _member(actor)
    with transaction.atomic():
        note = _lock(note)
        _check_settle(actor, note)
        note.closed_at = now
        note.changed_at = now
        note.save(update_fields=["closed_at", "changed_at"])
        _record(note, EventKind.REFUSAL_OK, actor, now)
    return note


def reask_note(actor, note, *, comment, text=KEEP, deadline=KEEP, now):
    """« Redemander »: back to Nouveau with a required explanation, optionally a new text or deadline."""
    member = _member(actor)
    with transaction.atomic():
        note = _lock(note)
        _check_settle(actor, note)
        if not member.is_parent and note.reask_blocked:
            raise NotAllowed("Redemander n'est plus possible pour cette note.")
        if not real_explanation(comment):
            raise NotAllowed("Explique ta demande.")
        text = note.text if text is KEEP else text
        deadline = note.deadline if deadline is KEEP else deadline
        if deadline != note.deadline:
            _check_deadline(deadline, now)
        elif deadline is not None and deadline < _local_date(now) + timedelta(days=1):
            raise NotAllowed("L'échéance est passée : choisissez-en une nouvelle ou retirez-la.")
        if not (text or "").strip():
            raise NotAllowed("La note est incomplète ou invalide.")
        old = {}
        if text != note.text:
            old["text"] = note.text
        if deadline != note.deadline:
            old["deadline"] = note.deadline.isoformat() if note.deadline else None
        note.text, note.deadline = text, deadline
        note.status = Status.NOUVEAU
        note.changed_at = now
        note.save(update_fields=["text", "deadline", "status", "changed_at"])
        _set_items(note, text)
        _record(note, EventKind.REASKED, actor, now, comment=comment.strip(), data={"old": old} if old else {})
    return note


def set_reask_blocked(actor, note, blocked, *, now):
    """A parent blocks (or unblocks) the kid's « Redemander » on the kid's own note."""
    member = _member(actor)
    if not member.is_parent:
        raise NotAllowed("Seul un parent peut bloquer Redemander.")
    with transaction.atomic():
        note = _lock(note)
        _live(note)
        if note.made_by_parent or note.for_parent or note.recipient.account_id is None:
            raise NotAllowed("Redemander ne se bloque que sur la note d'un enfant.")
        if note.reask_blocked == blocked:
            return note
        note.reask_blocked = blocked
        note.save(update_fields=["reask_blocked"])
        _record(note, EventKind.REASK_BLOCKED if blocked else EventKind.REASK_UNBLOCK, actor, now)
    return note


def participants(note):
    """The people a note concerns: its recipient (with an account), its maker and both parents. Never a sibling."""
    found = set(_active_parents())
    if note.made_by.is_active:
        found.add(note.made_by)
    account = note.recipient.account
    if account is not None and account.is_active:
        found.add(account)
    return found


def comment_note(actor, note, *, text, now):
    """Add a comment under the note. It changes no status; it does bring the note back to « Récemment modifiés »."""
    _member(actor)
    text = (text or "").strip()
    if not text:
        raise NotAllowed("Le commentaire est vide.")
    if len(text) > 1000:
        raise NotAllowed("Le commentaire est trop long.")
    with transaction.atomic():
        note = _lock(note)
        if actor not in participants(note):
            raise NotAllowed("Vous ne pouvez pas commenter cette note.")
        _live(note)
        note.changed_at = now
        note.save(update_fields=["changed_at"])
        return _record(note, EventKind.COMMENTED, actor, now, comment=text)


ROUND_STARTS = (EventKind.POSTED, EventKind.EDITED, EventKind.REASKED)


def mark_seen(user, note, *, now):
    """Record « Vu » the first time someone on the answer side opens the note in this round. True if recorded.

    No notification and no change to `changed_at`: seeing is not a change."""
    if user.pk == note.made_by_id or user.pk not in {a.pk for a in answerers(note)} or note.withdrawn_at is not None:
        return False  # the maker reading their own note is not « Vu » (a note for a member without an account)
    with transaction.atomic():
        start = note.events.filter(kind__in=ROUND_STARTS).order_by("-at", "-id").first()
        seen = note.events.filter(kind=EventKind.SEEN, actor=user)
        if start is not None:
            seen = seen.filter(at__gte=start.at, id__gt=start.id)
        if seen.exists():
            return False
        _record(note, EventKind.SEEN, user, now)
    return True


def tick_item(actor, item, done, *, now):
    """Tick (or untick) one item of an accepted list note. Ticking the last one makes the note Fait."""
    _member(actor)
    with transaction.atomic():
        note = _lock(item.note)
        item = note.items.get(pk=item.pk)
        _live(note)
        if note.status != Status.ACCEPTE:
            raise NotAllowed("La liste se coche une fois la note acceptée.")
        on_shopping_list = note.category.on_list and _member(actor).is_parent
        if actor.pk not in {a.pk for a in answerers(note)} and not on_shopping_list:
            raise NotAllowed("Ce n'est pas à vous de cocher cette liste.")
        if (item.done_at is not None) == done:
            return item
        item.done_at, item.done_by = (now, actor) if done else (None, None)
        item.save(update_fields=["done_at", "done_by"])
        _record(note, EventKind.ITEM_DONE if done else EventKind.ITEM_UNDONE, actor, now, comment=item.text)
        if done and not note.items.filter(done_at__isnull=True).exists():
            note.status = Status.FAIT
            note.changed_at = now
            note.save(update_fields=["status", "changed_at"])
            _record(note, EventKind.ANSWERED, actor, now, status=Status.FAIT)
    return item
