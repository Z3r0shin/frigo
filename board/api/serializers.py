"""JSON in and out. Notes are addressed by public_id only; members and categories carry their own ids."""
from django.utils import timezone
from rest_framework import serializers

from board.models import Category, EventKind, Member, Role
from board.views.pages import _decorate, _who

MAX_TEXT = 2000
MAX_COMMENT = 1000


def _iso(moment):
    return timezone.localtime(moment).isoformat() if moment else None


def category_json(category):
    return {"id": category.pk, "name": category.name, "order": category.order, "active": category.active,
            "on_list": category.on_list}


def note_json(note, user):
    """A note as the API shows it. `note` comes from pages._with_cards (recipient, category, made_by, events loaded)."""
    _decorate(note, user)
    answers = [e for e in note.events_newest if e.kind == EventKind.ANSWERED]
    return {
        "id": str(note.public_id),
        "recipient": {"id": note.recipient_id, "name": note.recipient.name},
        "made_by": {"name": note.maker_name, "is_parent": note.by_parent},
        "text": note.text,
        "category": {"id": note.category_id, "name": note.category.name, "active": note.category.active},
        "private": note.private,
        "deadline": note.deadline.isoformat() if note.deadline else None,
        "status": note.status,
        "status_label": note.get_status_display(),
        "withdrawn": note.withdrawn_at is not None,
        "created_at": _iso(note.created_at),
        "changed_at": _iso(note.changed_at),
        "latest_answer": (
            {"status": answers[0].status, "who": _who(answers[0]), "at": _iso(answers[0].at),
             "comment": answers[0].comment}
            if answers else None
        ),
        "is_list": note.is_list,
        "items": [{"id": i.pk, "text": i.text, "done": i.done_at is not None} for i in note.item_list],
        "closed": note.closed_at is not None,
        "reask_blocked": note.reask_blocked,
        "can_settle": note.can_settle,
        "can_reask": note.can_reask,
        "can_block": note.can_block,
        "can_comment": note.can_comment,
        "can_tick": note.can_tick,
        "can_edit": note.can_edit,
        "can_withdraw": note.can_withdraw,
        "can_answer": note.can_answer,
        "history": [
            {"kind": e.kind, "status": e.status, "comment": e.comment, "who": _who(e), "at": _iso(e.at)}
            for e in note.events_newest
        ],
    }


def notification_json(item):
    return {
        "id": str(item.public_id),
        "note": str(item.event.note.public_id),
        "kind": item.event.kind,
        "title": item.title,
        "at": _iso(item.event.at),
        "read": item.read_at is not None,
        "read_at": _iso(item.read_at),
    }


class NoteInput(serializers.Serializer):
    recipient = serializers.PrimaryKeyRelatedField(queryset=Member.objects.all(), required=False)
    text = serializers.CharField(max_length=MAX_TEXT)
    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.all())
    private = serializers.BooleanField(required=False)
    deadline = serializers.DateField(required=False, allow_null=True)
    is_list = serializers.BooleanField(required=False)


class AnswerInput(serializers.Serializer):
    status = serializers.CharField()
    comment = serializers.CharField(required=False, allow_blank=True, max_length=MAX_COMMENT)


class ReaskInput(serializers.Serializer):
    comment = serializers.CharField(required=False, allow_blank=True, max_length=MAX_COMMENT)
    text = serializers.CharField(required=False, max_length=MAX_TEXT)
    deadline = serializers.DateField(required=False, allow_null=True)


class BlockInput(serializers.Serializer):
    blocked = serializers.BooleanField()


class CommentInput(serializers.Serializer):
    text = serializers.CharField(max_length=MAX_COMMENT)


class TickInput(serializers.Serializer):
    done = serializers.BooleanField()


class PasswordInput(serializers.Serializer):
    old = serializers.CharField(trim_whitespace=False)
    new = serializers.CharField(trim_whitespace=False)
