"""The bell's « Tout marquer comme lu », and a note's notifications read once the note is opened."""
import pytest
from django.test import Client
from rest_framework.test import APIClient

from board.actions import comment_note, post_note
from board.models import Event, EventKind, Notification
from board.notify import unread_count
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)
BUTTON = "Tout marquer comme lu"


@pytest.fixture
def fam():
    return make_family()


def client(member):
    c = Client()
    c.force_login(member.account)
    return c


def note_for(fam, recipient, text="Ranger ta chambre"):
    return post_note(fam.papa.account, recipient=recipient, text=text, category=fam.ecole, private=False,
                     deadline=None, now=NOW)


def newest_id(member):
    return str(Notification.objects.filter(recipient=member.account).latest("id").public_id)


def test_button_only_when_something_is_unread(fam):
    lea = client(fam.lea)
    assert BUTTON not in lea.get("/cloche/").content.decode()
    note_for(fam, fam.lea)
    assert BUTTON in lea.get("/cloche/").content.decode()


def test_mark_all_read_reads_only_my_notifications(fam):
    note_for(fam, fam.lea, "Un")
    note_for(fam, fam.lea, "Deux")
    note_for(fam, fam.zoe, "Trois")
    maman_before = unread_count(fam.maman.account)
    response = client(fam.lea).post("/cloche/tout-lu/", {"jusqua": newest_id(fam.lea)})
    assert response.status_code == 302 and response["Location"] == "/cloche/"
    assert unread_count(fam.lea.account) == 0
    assert unread_count(fam.zoe.account) == 1
    assert unread_count(fam.maman.account) == maman_before > 0
    assert BUTTON not in client(fam.lea).get("/cloche/").content.decode()


def test_mark_all_read_spares_what_arrived_after_the_page(fam):
    note_for(fam, fam.lea, "Vue")
    seen_up_to = newest_id(fam.lea)
    note_for(fam, fam.lea, "Arrivée après")
    client(fam.lea).post("/cloche/tout-lu/", {"jusqua": seen_up_to})
    unread = Notification.objects.filter(recipient=fam.lea.account, read_at__isnull=True)
    assert [n.event.note.text for n in unread] == ["Arrivée après"]


def test_mark_all_read_without_a_limit_reads_everything(fam):
    note_for(fam, fam.lea)
    client(fam.lea).post("/cloche/tout-lu/", {"jusqua": "x"})
    assert unread_count(fam.lea.account) == 0


def test_mark_all_read_is_post_only(fam):
    note_for(fam, fam.lea)
    assert client(fam.lea).get("/cloche/tout-lu/").status_code == 405
    assert unread_count(fam.lea.account) == 1


def test_mark_all_read_keeps_the_read_time_of_what_was_already_read(fam):
    note_for(fam, fam.lea)
    first = Notification.objects.get(recipient=fam.lea.account)
    first.read_at = NOW
    first.save()
    note_for(fam, fam.lea, "Deux")
    client(fam.lea).post("/cloche/tout-lu/", {"jusqua": newest_id(fam.lea)})
    first.refresh_from_db()
    assert first.read_at == NOW


def test_opening_a_note_reads_its_notifications_only(fam):
    opened = note_for(fam, fam.lea, "Ouverte")
    note_for(fam, fam.lea, "Pas ouverte")
    comment_note(fam.papa.account, opened, text="Avant le souper", now=NOW)
    client(fam.lea).get(f"/notes/{opened.public_id}/")
    unread = Notification.objects.filter(recipient=fam.lea.account, read_at__isnull=True)
    assert [n.event.note.text for n in unread] == ["Pas ouverte"]


def test_opening_a_note_leaves_other_peoples_notifications(fam):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Des patins", category=fam.achats, private=False,
                     deadline=None, now=NOW)
    client(fam.papa).get(f"/notes/{note.public_id}/")
    assert unread_count(fam.papa.account) == 0 and unread_count(fam.maman.account) == 1


def test_api_mark_all_read(fam):
    note_for(fam, fam.lea, "Un")
    note_for(fam, fam.lea, "Deux")
    api = APIClient()
    api.force_authenticate(fam.lea.account)
    assert api.get("/api/v1/notifications/tout-lu/").status_code == 405
    response = api.post("/api/v1/notifications/tout-lu/", {}, format="json")
    assert response.status_code == 200 and response.json() == {"unread": 0}
    assert unread_count(fam.lea.account) == 0


def test_api_mark_all_read_up_to(fam):
    note_for(fam, fam.lea, "Un")
    limit = newest_id(fam.lea)
    note_for(fam, fam.lea, "Deux")
    api = APIClient()
    api.force_authenticate(fam.lea.account)
    response = api.post("/api/v1/notifications/tout-lu/", {"jusqua": limit}, format="json")
    assert response.json() == {"unread": 1}


def test_mark_all_read_also_clears_notices_of_hidden_notes(fam):
    secret = post_note(fam.lea.account, recipient=fam.lea, text="Secret", category=fam.achats, private=True,
                       deadline=None, now=NOW)
    event = Event.objects.create(note=secret, kind=EventKind.POSTED, actor=fam.lea.account)
    stray = Notification.objects.create(recipient=fam.zoe.account, event=event)
    client(fam.zoe).post("/cloche/tout-lu/")
    stray.refresh_from_db()
    assert stray.read_at is not None


def test_another_accounts_marker_reads_only_my_own(fam):
    note_for(fam, fam.lea, "Pour Léa")
    note_for(fam, fam.zoe, "Pour Zoé")
    client(fam.lea).post("/cloche/tout-lu/", {"jusqua": newest_id(fam.zoe)})
    assert unread_count(fam.lea.account) == 0 and unread_count(fam.zoe.account) == 1


@pytest.mark.parametrize("marker", [5, -1, [1], {"a": 1}, None, 1.5, ""])
def test_api_odd_markers_read_everything(fam, marker):
    note_for(fam, fam.lea, "Un")
    api = APIClient()
    api.force_authenticate(fam.lea.account)
    response = api.post("/api/v1/notifications/tout-lu/", {"jusqua": marker}, format="json")
    assert response.status_code == 200 and response.json() == {"unread": 0}


def test_api_body_must_be_an_object(fam):
    api = APIClient()
    api.force_authenticate(fam.lea.account)
    assert api.post("/api/v1/notifications/tout-lu/", [1], format="json").status_code == 400


def test_mark_all_read_form_needs_the_csrf_token(fam):
    note_for(fam, fam.lea)
    c = Client(enforce_csrf_checks=True)
    c.force_login(fam.lea.account)
    assert c.post("/cloche/tout-lu/").status_code == 403
    assert unread_count(fam.lea.account) == 1


def test_the_page_marker_is_the_newest_unread(fam):
    note_for(fam, fam.lea, "Non lue")
    unread_id = newest_id(fam.lea)
    note_for(fam, fam.lea, "Déjà lue")
    Notification.objects.filter(public_id=newest_id(fam.lea)).update(read_at=NOW)
    assert f'value="{unread_id}"' in client(fam.lea).get("/cloche/").content.decode()
