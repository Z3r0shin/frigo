"""The history filter, shared by the history page and the API. Bad filter values are ignored."""
from datetime import date

from .models import Status
from .visibility import visible_notes

WITHDRAWN = "retiree"
STATUSES = {s.value for s in Status}


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def history_notes(user, *, personne=None, statut=None, categorie=None, du=None, au=None):
    """Notes the user may see, filtered. `du`/`au` are local dates (inclusive) on created_at."""
    notes = visible_notes(user)
    if (kid := _int(personne)) is not None:
        notes = notes.filter(recipient_id=kid)
    if statut == WITHDRAWN:
        notes = notes.filter(withdrawn_at__isnull=False)
    elif statut in STATUSES:
        notes = notes.filter(status=statut, withdrawn_at__isnull=True)
    if (category := _int(categorie)) is not None:
        notes = notes.filter(category_id=category)
    if (start := _date(du)) is not None:
        notes = notes.filter(created_at__date__gte=start)
    if (end := _date(au)) is not None:
        notes = notes.filter(created_at__date__lte=end)
    return notes
