"""French (Quebec) date and time display, in the local time zone."""
from django.utils import timezone

MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
DAYS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")  # indexed by date.weekday()


def qc_datetime(dt):
    """« 17 déc. 19 h 42 »."""
    if dt is None:
        return ""
    local = timezone.localtime(dt)
    return f"{local.day} {MONTHS[local.month - 1]} {local.hour} h {local.minute:02d}"


def qc_deadline(d):
    """« pour ven. 19 »."""
    if d is None:
        return ""
    return f"pour {DAYS[d.weekday()]} {d.day}"
