from datetime import date, timedelta
from zoneinfo import ZoneInfo
from datetime import datetime

import pytest
from django.utils import timezone

from board.actions import answer_note, post_note, withdraw_note
from board.models import Note
from tests.factories import make_family, make_note

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 17, 19, 42, tzinfo=ZoneInfo("America/Toronto"))


@pytest.fixture
def fam():
    return make_family()


def client_for(client, member):
    client.force_login(member.account)
    return client


def url(note, suffix=""):
    return f"/notes/{note.public_id}/{suffix}"


def test_sibling_cannot_see_private_anywhere(fam, client):
    note = make_note(fam.lea, fam.lea, fam.achats, text="Secret de Léa", private=True)
    client_for(client, fam.zoe)
    assert "Secret de Léa" not in client.get("/").content.decode()
    assert client.get(url(note)).status_code == 404
    assert client.get(url(note, "modifier/")).status_code == 404
    assert client.post(url(note, "retirer/")).status_code == 404
    assert client.post(url(note, "repondre/"), {"status": "accepte"}).status_code == 404


def test_withdrawn_leaves_en_attente(fam, client):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Un mot", category=fam.achats, private=False,
                     deadline=None, now=timezone.now())
    client_for(client, fam.lea)
    from board.views.pages import board_sections

    assert note in board_sections(fam.lea.account, timezone.now())["en_attente"]
    withdraw_note(fam.lea.account, note, now=timezone.now())
    sections = board_sections(fam.lea.account, timezone.now())
    assert note not in sections["en_attente"] and note in sections["recents"]
    assert "Retirée" in client.get("/").content.decode()


def test_answer_form_only_for_answerer(fam, client):
    from_papa = post_note(fam.papa.account, recipient=fam.lea, text="Range ta chambre", category=fam.ecole,
                          private=False, deadline=None, now=NOW)
    from_lea = post_note(fam.lea.account, recipient=fam.lea, text="Des crayons", category=fam.achats,
                         private=False, deadline=None, now=NOW)
    marker = 'action="' + url(from_papa, "repondre/")
    marker2 = 'action="' + url(from_lea, "repondre/")
    # Answers are given from the note page only; the board shows no answer form.
    client_for(client, fam.lea)
    assert marker not in client.get("/").content.decode()
    assert marker in client.get(url(from_papa)).content.decode()
    assert marker2 not in client.get(url(from_lea)).content.decode()
    client.logout()
    client_for(client, fam.papa)
    assert marker2 not in client.get("/").content.decode()
    assert marker2 in client.get(url(from_lea)).content.decode()
    assert marker not in client.get(url(from_papa)).content.decode()


def test_parent_form_has_kid_choice(fam, client):
    client_for(client, fam.papa)
    html = client.get("/notes/nouvelle/").content.decode()
    assert 'name="recipient"' in html and "Théo" in html
    client.logout()
    client_for(client, fam.lea)
    assert 'name="recipient"' not in client.get("/notes/nouvelle/").content.decode()


def test_post_answer_flow(fam, client):
    note = post_note(fam.ines.account, recipient=fam.ines, text="Signer ma dictée", category=fam.ecole,
                     private=False, deadline=date(2026, 12, 19), now=NOW)
    answer_note(fam.papa.account, note, status="accepte", comment="Je la signe ce soir.", now=NOW)
    client_for(client, fam.ines)
    text = page_text(client.get(url(note)))
    assert "Papa Accepté · 17 déc. 19 h 42" in text
    assert "pour samedi 19" in text  # « pour » is read by screen readers only
    assert "Je la signe ce soir." in text


def test_recent_window(fam):
    from board.views.pages import board_sections

    now = timezone.now()
    old = make_note(fam.lea, fam.lea, fam.achats, text="Vieille", changed_at=now - timedelta(days=8))
    old.status = "fait"
    old.save()
    fresh = make_note(fam.lea, fam.lea, fam.achats, text="Fraîche", status="fait", changed_at=now - timedelta(days=6))
    sections = board_sections(fam.lea.account, now)
    assert old not in sections["recents"] and fresh in sections["recents"]


def test_post_through_form_and_refusals(fam, client):
    client_for(client, fam.lea)
    tomorrow = (timezone.localtime().date() + timedelta(days=1)).isoformat()
    r = client.post("/notes/nouvelle/", {"text": "Des piles", "category": fam.achats.pk, "deadline": tomorrow})
    assert r.status_code == 302 and Note.objects.get().text == "Des piles"
    r = client.post("/notes/nouvelle/", {"text": "Hier", "category": fam.achats.pk,
                                         "deadline": timezone.localtime().date().isoformat()})
    assert r.status_code == 200 and "demain ou plus tard" in r.content.decode()
    assert Note.objects.count() == 1


def test_not_allowed_is_french_403(fam, client):
    note = make_note(fam.zoe, fam.zoe, fam.achats)
    client_for(client, fam.lea)
    r = client.post(url(note, "retirer/"))
    assert r.status_code == 403 and "Vous ne pouvez pas retirer" in r.content.decode()


def test_answer_post_and_edit_flow(fam, client):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Un mot", category=fam.achats, private=False,
                     deadline=None, now=timezone.now())
    client_for(client, fam.lea)
    r = client.post(url(note, "modifier/"), {"text": "Un autre mot", "category": fam.ecole.pk})
    assert r.status_code == 302
    note.refresh_from_db()
    assert note.text == "Un autre mot" and note.category == fam.ecole
    client.logout()
    client_for(client, fam.papa)
    r = client.post(url(note, "repondre/"), {"status": "fait", "comment": "Bravo"})
    assert r.status_code == 302
    note.refresh_from_db()
    assert note.status == "fait"
    assert "Bravo" in client.get(url(note)).content.decode()


def test_non_maker_post_to_edit_is_403_even_with_invalid_data(fam, client):
    note = make_note(fam.lea, fam.lea, fam.achats)
    client_for(client, fam.zoe)
    r = client.post(url(note, "modifier/"), {"text": "", "category": fam.achats.pk})
    assert r.status_code == 403 and "Vous ne pouvez pas modifier" in r.content.decode()
    assert client.get(url(note, "modifier/")).status_code == 403


def test_answered_note_edit_is_403(fam, client):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Un mot", category=fam.achats, private=False,
                     deadline=None, now=timezone.now())
    answer_note(fam.papa.account, note, status="accepte", comment="", now=timezone.now())
    client_for(client, fam.lea)
    assert client.post(url(note, "modifier/"), {"text": "", "category": fam.achats.pk}).status_code == 403


def test_text_is_escaped(fam, client):
    note = make_note(fam.lea, fam.lea, fam.achats, text="<script>alert(1)</script>")
    client_for(client, fam.lea)
    for page in ("/", url(note)):
        html = client.get(page).content.decode()
        assert "<script>alert(1)</script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_system_event_shows_babillard(fam, client):
    from board.models import Event, EventKind

    note = make_note(fam.lea, fam.lea, fam.achats)
    Event.objects.create(note=note, kind=EventKind.ECHU, actor=None, at=timezone.now())
    client_for(client, fam.lea)
    text = page_text(client.get(url(note)))
    assert "Babillard Échue ·" in text and "Quelqu'un" not in text


def test_too_long_text_is_french(fam, client):
    client_for(client, fam.lea)
    r = client.post("/notes/nouvelle/", {"text": "x" * 2001, "category": fam.achats.pk})
    assert r.status_code == 200 and "trop long" in r.content.decode()


def test_recipient_select_placeholder(fam, client):
    client_for(client, fam.papa)
    assert "Choisir une personne" in client.get("/notes/nouvelle/").content.decode()

def page_text(response):
    """The page's visible words, tags removed and spaces collapsed."""
    from html import unescape

    from django.utils.html import strip_tags

    return " ".join(unescape(strip_tags(response.content.decode())).split())
