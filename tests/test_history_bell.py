import re
from datetime import datetime, timezone as dt_timezone

import pytest
from django.utils import timezone

from board.actions import answer_note, post_note, withdraw_note
from board.models import Notification
from board.notify import unread_count
from tests.factories import at, make_family, make_note

pytestmark = pytest.mark.django_db


@pytest.fixture
def fam():
    return make_family()


def login(client, member):
    client.force_login(member.account)
    return client


def test_history_filters(fam, client):
    refused = make_note(fam.lea, fam.lea, fam.achats, text="Note refusée", status="refuse")
    other = make_note(fam.zoe, fam.zoe, fam.ecole, text="Note de Zoé", created_at=at(2026, 12, 5))
    gone = make_note(fam.lea, fam.lea, fam.activites, text="Note retirée", withdrawn_at=at(2026, 12, 10))
    login(client, fam.papa)

    body = client.get("/historique/", {"statut": "refuse"}).content.decode()
    assert "Note refusée" in body and "Note de Zoé" not in body and "Note retirée" not in body

    body = client.get("/historique/", {"personne": fam.zoe.pk}).content.decode()
    assert "Note de Zoé" in body and "Note refusée" not in body

    body = client.get("/historique/", {"categorie": fam.ecole.pk}).content.decode()
    assert "Note de Zoé" in body and "Note refusée" not in body

    body = client.get("/historique/", {"du": "2026-12-04", "au": "2026-12-05"}).content.decode()
    assert "Note de Zoé" in body and "Note refusée" not in body

    body = client.get("/historique/", {"statut": "retiree"}).content.decode()
    assert "Note retirée" in body and re.search(r'class="note [^"]*withdrawn', body) and "Note refusée" not in body
    assert refused and other and gone


def test_history_date_range_is_local_and_inclusive(fam, client):
    # 03:00 UTC on the 6th is 22:00 on the 5th in Toronto.
    make_note(fam.zoe, fam.zoe, fam.ecole, text="Tard le 5", created_at=datetime(2026, 12, 6, 3, tzinfo=dt_timezone.utc))
    login(client, fam.papa)
    assert "Tard le 5" in client.get("/historique/", {"du": "2026-12-05", "au": "2026-12-05"}).content.decode()
    assert "Tard le 5" not in client.get("/historique/", {"du": "2026-12-06"}).content.decode()


def test_history_ignores_bad_values(fam, client):
    make_note(fam.lea, fam.lea, fam.achats, text="Visible")
    login(client, fam.papa)
    r = client.get("/historique/", {"personne": "x", "statut": "zzz", "categorie": "y", "du": "nope", "au": "2026-99-99"})
    assert r.status_code == 200 and "Visible" in r.content.decode()


def test_history_respects_privacy(fam, client):
    make_note(fam.lea, fam.lea, fam.achats, text="Secret de Léa", private=True)
    make_note(fam.lea, fam.lea, fam.achats, text="Public de Léa")
    login(client, fam.zoe)
    r = client.get("/historique/", {"personne": fam.lea.pk})
    body = r.content.decode()
    assert "Secret de Léa" not in body and "Public de Léa" in body
    from board.history import history_notes

    assert history_notes(fam.zoe.account, personne=str(fam.lea.pk)).count() == 1


def test_history_personne_options_are_kids_only(fam, client):
    login(client, fam.papa)
    body = client.get("/historique/").content.decode()
    assert "Théo" in body and "Léa" in body
    assert "Papa" not in body and "Maman" not in body


def test_bell_count_and_read(fam, client):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Un mot", category=fam.achats, private=False,
                     deadline=None, now=timezone.now())
    login(client, fam.papa)
    assert unread_count(fam.papa.account) == 1
    assert client.get("/cloche/compte/").json() == {"unread": 1}
    notification = Notification.objects.get(recipient=fam.papa.account)
    r = client.get(f"/cloche/{notification.public_id}/")
    assert r.status_code == 302 and r["Location"] == f"/notes/{note.public_id}/"
    assert unread_count(fam.papa.account) == 0
    assert client.get("/cloche/compte/").json() == {"unread": 0}


def test_bell_list_newest_first_and_header_badge(fam, client):
    post_note(fam.lea.account, recipient=fam.lea, text="Premier", category=fam.achats, private=False,
              deadline=None, now=timezone.now())
    post_note(fam.zoe.account, recipient=fam.zoe, text="Second", category=fam.achats, private=False,
              deadline=None, now=timezone.now())
    login(client, fam.papa)
    body = client.get("/cloche/").content.decode()
    assert body.index("Zoé") < body.index("Léa")
    assert "Premier" not in body  # the note's text is not repeated
    assert 'id="bell-count"' in body and ">2<" in body


def test_bell_only_own_notifications(fam, client):
    post_note(fam.lea.account, recipient=fam.lea, text="Un mot", category=fam.achats, private=False,
              deadline=None, now=timezone.now())
    notification = Notification.objects.get(recipient=fam.papa.account)
    login(client, fam.maman)
    assert client.get(f"/cloche/{notification.public_id}/").status_code == 404
    notification.refresh_from_db()
    assert notification.read_at is None


def test_bell_hidden_note_cannot_be_opened(fam, client):
    note = post_note(fam.maman.account, recipient=fam.lea, text="Pour Léa", category=fam.achats, private=False,
                     deadline=None, now=timezone.now())
    notification = Notification.objects.get(recipient=fam.lea.account)
    note.private = True
    note.recipient = fam.zoe
    note.save()
    login(client, fam.lea)
    assert unread_count(fam.lea.account) == 0
    assert client.get("/cloche/compte/").json() == {"unread": 0}
    assert "Zoé" not in client.get("/cloche/").content.decode()
    assert client.get(f"/cloche/{notification.public_id}/").status_code == 404
    notification.refresh_from_db()
    assert notification.read_at is not None


def test_bell_pagination(fam, client):
    for i in range(60):
        post_note(fam.lea.account, recipient=fam.lea, text=f"n{i}", category=fam.achats, private=False,
                  deadline=None, now=timezone.now())
    login(client, fam.papa)
    assert client.get("/cloche/").content.decode().count('class="bell-item') == 50
    assert client.get("/cloche/", {"page": 2}).content.decode().count('class="bell-item') == 10
    assert client.get("/cloche/", {"page": "zz"}).status_code == 200


def test_header_links(fam, client):
    # The tab bar is on every page; Réglages and Administration sit under « Moi », for parents only.
    login(client, fam.lea)
    body = client.get("/").content.decode()
    for label in ("Cloche", "Babillard", "Historique", "Moi"):
        assert f"<span>{label}</span>" in body
    kid_menu = client.get("/compte/").content.decode()
    for page in (body, kid_menu):
        assert "Réglages" not in page
        assert "Administration" not in page and "/admin/" not in page
    login(client, fam.papa)
    parent = client.get("/compte/").content.decode()
    assert 'href="/reglages/"' in parent
    assert re.search(r'href="/admin/">.*?Administration</a>', parent)
