"""Notes between the parents: the other parent answers, the kids never see them."""
import re

import pytest
from django.test import Client
from rest_framework.test import APIClient

from board.actions import NotAllowed, answer_note, answerers, asker_side, edit_note, may_change, post_note
from board.models import Notification, Status
from board.notify import unread_count
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)


@pytest.fixture
def fam():
    return make_family()


def post(fam, actor, recipient, **kw):
    args = dict(recipient=recipient, text="Appeler le garage", category=fam.achats, private=False, deadline=None,
                now=NOW)
    args.update(kw)
    return post_note(actor.account, **args)


def test_parent_posts_for_other_parent_and_other_parent_answers(fam):
    note = post(fam, fam.papa, fam.maman)
    assert note.recipient == fam.maman
    assert answerers(note) == [fam.maman.account]
    answer_note(fam.maman.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    note.refresh_from_db()
    assert note.status == Status.ACCEPTE
    with pytest.raises(NotAllowed):
        answer_note(fam.papa.account, note, status=Status.FAIT, comment="", now=NOW)


def test_parent_cannot_post_for_self(fam):
    with pytest.raises(NotAllowed):
        post(fam, fam.papa, fam.papa)


def test_kid_cannot_post_for_parent(fam):
    with pytest.raises(NotAllowed):
        post(fam, fam.lea, fam.papa)


def test_recipient_parent_cannot_edit_note_made_for_them(fam):
    note = post(fam, fam.papa, fam.maman)
    assert may_change(fam.papa.account, note)
    assert not may_change(fam.maman.account, note)
    assert asker_side(note) == [fam.papa.account]
    with pytest.raises(NotAllowed):
        edit_note(fam.maman.account, note, text="Autre", now=NOW)


def test_parent_note_for_kid_keeps_both_parents_on_asker_side(fam):
    note = post(fam, fam.papa, fam.lea)
    assert asker_side(note) == [fam.papa.account, fam.maman.account]
    assert answerers(note) == [fam.lea.account]


def test_posting_notifies_the_recipient_parent_only(fam):
    note = post(fam, fam.papa, fam.maman)
    assert set(Notification.objects.filter(event__note=note).values_list("recipient__username", flat=True)) == {
        "maman"}


def test_answer_on_parent_note_notifies_maker_only(fam):
    note = post(fam, fam.papa, fam.maman)
    Notification.objects.all().delete()
    answer_note(fam.maman.account, note, status=Status.REFUSE, comment="", now=NOW)
    assert list(Notification.objects.values_list("recipient__username", flat=True)) == ["papa"]


def test_private_flag_ignored_for_parent_recipient(fam):
    note = post(fam, fam.papa, fam.maman, private=True)
    assert note.private is False


def test_kids_never_see_parent_notes(fam):
    note = post(fam, fam.papa, fam.maman, text="Secret des parents")
    kid = Client()
    kid.force_login(fam.lea.account)
    assert "Secret des parents" not in kid.get("/").content.decode()
    assert "Secret des parents" not in kid.get("/historique/").content.decode()
    assert kid.get(f"/notes/{note.public_id}/").status_code == 404
    assert unread_count(fam.lea.account) == 0
    api = APIClient()
    api.force_authenticate(fam.lea.account)
    assert "Secret des parents" not in api.get("/api/v1/notes/").content.decode()
    parent = Client()
    parent.force_login(fam.maman.account)
    assert "Secret des parents" in parent.get("/").content.decode()


def test_new_note_form_offers_the_other_parent_not_self(fam):
    c = Client()
    c.force_login(fam.papa.account)
    html = c.get("/notes/nouvelle/").content.decode()
    pour = re.search(r'<select name="recipient".*?</select>', html, re.S).group(0)
    assert f'value="{fam.maman.pk}"' in pour
    assert f'value="{fam.papa.pk}"' not in pour
    r = c.post("/notes/nouvelle/", {"recipient": fam.maman.pk, "text": "Pain", "category": fam.achats.pk})
    assert r.status_code == 302
