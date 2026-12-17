from django.db.models import Q
from django.core.exceptions import ValidationError
from django.http import Http404

from .models import Note, member_of


def visible_notes(user):
    """The notes this account may see. Parents see all; a kid sees own notes and the non-private ones."""
    member = member_of(user)
    if member is None:
        return Note.objects.none()
    if member.is_parent:
        return Note.objects.all()
    return Note.objects.filter(Q(kid=member) | Q(private=False))


def get_visible_note(user, public_id):
    """Fetch a note by public id, or raise Http404 whether it is absent or hidden (never 403)."""
    try:
        return visible_notes(user).get(public_id=public_id)
    except (Note.DoesNotExist, ValidationError, ValueError, TypeError):
        raise Http404("No such note") from None
