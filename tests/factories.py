from datetime import datetime, timezone as dt_timezone
from types import SimpleNamespace

from django.contrib.auth import get_user_model

from board.models import Category, Member, Note, Role

PASSWORD = "Abcdef1!"


def make_member(name, role, with_account=True):
    account = None
    if with_account:
        account = get_user_model().objects.create_user(username=name.lower(), password=PASSWORD)
    return Member.objects.create(name=name, role=role, account=account)


def make_family():
    """Parents Papa and Maman; kids Léa, Zoé, Inès with accounts; the youngest, Théo, without."""
    f = SimpleNamespace()
    f.papa = make_member("Papa", Role.PARENT)
    f.maman = make_member("Maman", Role.PARENT)
    f.lea = make_member("Léa", Role.KID)
    f.zoe = make_member("Zoé", Role.KID)
    f.ines = make_member("Inès", Role.KID)
    f.theo = make_member("Théo", Role.KID, with_account=False)
    f.achats = Category.objects.create(name="Achats", order=1)
    f.ecole = Category.objects.create(name="École", order=2)
    f.activites = Category.objects.create(name="Activités", order=3)
    return f


def make_note(kid, made_by, category, text="Un mot", private=False, **extra):
    """A note straight in the database (no action, no event). made_by is a Member or a user."""
    account = getattr(made_by, "account", made_by)
    return Note.objects.create(recipient=kid, made_by=account, text=text, category=category, private=private, **extra)


def at(year, month, day, hour=12):
    """An aware UTC moment; at noon UTC the Toronto date is the same day."""
    return datetime(year, month, day, hour, tzinfo=dt_timezone.utc)
