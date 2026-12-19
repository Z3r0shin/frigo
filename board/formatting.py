"""French (Quebec) date and time display, in the local time zone."""
from django.utils import timezone

MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
DAYS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")  # indexed by date.weekday()
FULL_DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
FULL_MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
               "novembre", "décembre")


def qc_day(d):
    """« vendredi 25 », or « vendredi 2 janvier » outside the current month."""
    if d is None:
        return ""
    today = timezone.localdate()
    text = f"{FULL_DAYS[d.weekday()]} {d.day}"
    if (d.year, d.month) != (today.year, today.month):
        text += f" {FULL_MONTHS[d.month - 1]}"
    return text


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
