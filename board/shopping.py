"""The « Liste » tab: what is accepted and still to buy, from the categories marked « sur la liste d'achats »."""
from django.db import transaction

from .actions import NotAllowed, _live, _lock, _member, _record
from .models import EventKind, Status
from .visibility import visible_notes


def _accepted_at(note):
    answers = [e.at for e in note.events.all() if e.kind == EventKind.ANSWERED and e.status == Status.ACCEPTE]
    return max(answers) if answers else note.changed_at


def shopping_list(user):
    """Entries {"note", "item", "text", "recipient"}: accepted, live notes the user may see in an `on_list`
    category, oldest accepted first. A list note gives one entry per unticked item; a plain note one entry."""
    notes = (
        visible_notes(user)
        .filter(status=Status.ACCEPTE, withdrawn_at__isnull=True, closed_at__isnull=True, category__on_list=True)
        .select_related("recipient", "category")
        .prefetch_related("events", "items")
    )
    entries = []
    for note in sorted(notes, key=lambda n: (_accepted_at(n), n.pk)):
        if note.is_list:
            entries += [
                {"note": note, "item": item, "text": item.text, "recipient": note.recipient}
                for item in note.items.all() if item.done_at is None
            ]
        else:
            entries.append({"note": note, "item": None, "text": note.text, "recipient": note.recipient})
    return entries


def buy_note(actor, note, *, now):
    """A parent ticks a plain note on the list: recorded as an answer « Fait » by that parent."""
    if not _member(actor).is_parent:
        raise NotAllowed("Seul un parent coche la liste d'achats.")
    with transaction.atomic():
        note = _lock(note)
        _live(note)
        if note.is_list or note.status != Status.ACCEPTE or not note.category.on_list:
            raise NotAllowed("Cette note n'est pas sur la liste.")
        note.status = Status.FAIT
        note.changed_at = now
        note.save(update_fields=["status", "changed_at"])
        _record(note, EventKind.ANSWERED, actor, now, status=Status.FAIT)
    return note
