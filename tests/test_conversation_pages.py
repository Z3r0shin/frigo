"""The note page's thread and buttons, the new POST routes, and the same actions over the API."""
from html import unescape

import pytest
from django.test import Client
from django.utils.html import strip_tags
from rest_framework.test import APIClient

from board.actions import answer_note, post_note
from board.models import Event, EventKind, Status
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)
REAL = "pas ce soir"


@pytest.fixture
def fam():
    return make_family()


def client(member):
    c = Client()
    c.force_login(member.account)
    return c


def text_of(response):
    return " ".join(unescape(strip_tags(response.content.decode())).split())


def url(note, tail=""):
    return f"/notes/{note.public_id}/{tail}"


def parent_note_refused(fam):
    note = post_note(fam.papa.account, recipient=fam.lea, text="Ranger ta chambre", category=fam.ecole,
                     private=False, deadline=None, now=NOW)
    answer_note(fam.lea.account, note, status=Status.REFUSE, comment="J'ai un examen", now=NOW)
    return note


def kid_note_refused(fam):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Des patins", category=fam.achats, private=False,
                     deadline=None, now=NOW)
    answer_note(fam.papa.account, note, status=Status.REFUSE, comment="", now=NOW)
    return note


def test_opening_the_page_records_seen_for_the_answer_side(fam):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Des patins", category=fam.achats, private=False,
                     deadline=None, now=NOW)
    client(fam.lea).get(url(note))
    assert not Event.objects.filter(kind=EventKind.SEEN).exists()
    client(fam.maman).get(url(note))
    assert "Vu par Maman" in text_of(client(fam.lea).get(url(note)))


def test_thread_shows_answers_comments_and_buttons_for_the_asker(fam):
    note = parent_note_refused(fam)
    papa = client(fam.papa)
    papa.post(url(note, "commenter/"), {"text": "Après l'examen alors ?"})
    page = papa.get(url(note))
    words = text_of(page)
    assert "J'ai un examen" in words and "Après l'examen alors ?" in words
    html = page.content.decode()
    assert f'action="{url(note, "daccord/")}"' in html and f'action="{url(note, "redemander/")}"' in html
    lea_html = client(fam.lea).get(url(note)).content.decode()
    assert url(note, "daccord/") not in lea_html and url(note, "commenter/") in lea_html
    zoe_html = client(fam.zoe).get(url(note)).content.decode()
    assert url(note, "commenter/") not in zoe_html


def test_daccord_route(fam):
    note = parent_note_refused(fam)
    assert client(fam.lea).post(url(note, "daccord/")).status_code == 403
    response = client(fam.maman).post(url(note, "daccord/"))
    assert response.status_code == 302 and response["Location"] == url(note)
    note.refresh_from_db()
    assert note.closed_at is not None


def test_redemander_route_keeps_the_typed_text_on_a_vague_comment(fam):
    note = parent_note_refused(fam)
    papa = client(fam.papa)
    response = papa.post(url(note, "redemander/"), {"comment": "encore", "text": "Ranger demain", "deadline": ""})
    assert response.status_code == 400
    words = text_of(response)
    assert "Explique ta demande." in words
    assert "Ranger demain" in response.content.decode()
    response = papa.post(url(note, "redemander/"), {"comment": "Après ton examen", "text": "Ranger demain",
                                                    "deadline": ""})
    assert response.status_code == 302
    note.refresh_from_db()
    assert note.status == Status.NOUVEAU and note.text == "Ranger demain"


def test_refusal_without_explanation_shows_the_message_on_the_page(fam):
    note = post_note(fam.papa.account, recipient=fam.lea, text="Ranger ta chambre", category=fam.ecole,
                     private=False, deadline=None, now=NOW)
    response = client(fam.lea).post(url(note, "repondre/"), {"status": "refuse", "comment": "non"})
    assert response.status_code == 400 and "Explique ta réponse." in text_of(response)
    note.refresh_from_db()
    assert note.status == Status.NOUVEAU


def test_block_buttons_for_parents_on_a_kids_refused_note(fam):
    note = kid_note_refused(fam)
    html = client(fam.papa).get(url(note)).content.decode()
    assert f'action="{url(note, "bloquer/")}"' in html
    assert client(fam.lea).post(url(note, "bloquer/"), {"blocked": "1"}).status_code == 403
    client(fam.papa).post(url(note, "bloquer/"), {"blocked": "1"})
    lea_page = client(fam.lea).get(url(note))
    assert "Redemander n'est plus possible pour cette note." in text_of(lea_page)
    assert url(note, "redemander/") not in lea_page.content.decode()
    assert url(note, "daccord/") in lea_page.content.decode()


def test_sibling_comment_forged_post_is_refused(fam):
    note = kid_note_refused(fam)
    assert client(fam.zoe).post(url(note, "commenter/"), {"text": "Moi aussi"}).status_code == 403
    assert not Event.objects.filter(kind=EventKind.COMMENTED).exists()


def test_list_note_page_ticks_items(fam):
    note = post_note(fam.papa.account, recipient=fam.lea, text="Ranger\nVider", category=fam.ecole,
                     private=False, deadline=None, now=NOW, is_list=True)
    answer_note(fam.lea.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    first = note.items.order_by("position").first()
    lea = client(fam.lea)
    assert f"/elements/{first.pk}/cocher/" in lea.get(url(note)).content.decode()
    lea.post(f"/elements/{first.pk}/cocher/", {"done": "1"})
    first.refresh_from_db()
    assert first.done_at is not None
    assert "1 sur 2" in text_of(client(fam.papa).get("/"))


def test_new_note_form_makes_a_list(fam):
    response = client(fam.lea).post("/notes/nouvelle/", {"text": "Crayons\nCahier", "category": fam.achats.pk,
                                                          "is_list": "on"})
    assert response.status_code == 302
    note = fam.lea.notes.get()
    assert note.is_list and note.items.count() == 2


# ---------------------------------------------------------------- API


def api(member):
    c = APIClient()
    c.force_authenticate(member.account)
    return c


def api_url(note, tail=""):
    return f"/api/v1/notes/{note.public_id}/{tail}"


def test_api_settle_comment_and_block(fam):
    note = kid_note_refused(fam)
    lea, papa = api(fam.lea), api(fam.papa)
    assert lea.post(api_url(note, "commenter/"), {"text": "S'il te plaît"}, format="json").status_code == 200
    assert lea.post(api_url(note, "redemander/"), {"comment": "encore"}, format="json").json()["detail"] == (
        "Explique ta demande.")
    body = lea.post(api_url(note, "redemander/"), {"comment": "Je vais payer la moitié"}, format="json").json()
    assert body["status"] == "nouveau"
    answer_note(fam.papa.account, note, status=Status.REFUSE, comment="", now=NOW)
    assert papa.post(api_url(note, "bloquer/"), {"blocked": True}, format="json").json()["reask_blocked"] is True
    assert lea.post(api_url(note, "redemander/"), {"comment": "Je vais payer la moitié"},
                    format="json").status_code == 403
    assert lea.post(api_url(note, "daccord/"), format="json").json()["closed"] is True


def test_api_list_and_items(fam):
    fam.achats.on_list = True
    fam.achats.save()
    note = post_note(fam.lea.account, recipient=fam.lea, text="Crayons\nCahier", category=fam.achats,
                     private=False, deadline=None, now=NOW, is_list=True)
    answer_note(fam.papa.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    papa = api(fam.papa)
    entries = papa.get("/api/v1/liste/").json()["results"]
    assert [e["text"] for e in entries] == ["Crayons", "Cahier"]
    item_id = entries[0]["item"]
    body = papa.post(f"/api/v1/elements/{item_id}/cocher/", {"done": True}, format="json").json()
    assert body["items"][0]["done"] is True


def test_reasked_card_does_not_show_the_previous_answer(fam):
    note = kid_note_refused(fam)
    client(fam.papa).post(url(note, "commenter/"), {"text": "Non merci"})
    client(fam.lea).post(url(note, "redemander/"), {"comment": "Je vais payer la moitié", "text": "", "deadline": ""})
    words = text_of(client(fam.maman).get("/"))
    assert "Nouveau · Papa" not in words and "Nouveau" in words


def test_answer_by_a_parent_tells_the_parent_who_asked(fam):
    from board.models import Notification
    from board.shopping import buy_note

    fam.achats.on_list = True
    fam.achats.save()
    note = post_note(fam.maman.account, recipient=fam.lea, text="Lait", category=fam.achats, private=False,
                     deadline=None, now=NOW)
    answer_note(fam.lea.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    Notification.objects.all().delete()
    buy_note(fam.papa.account, note, now=NOW)
    assert set(Notification.objects.values_list("recipient__username", flat=True)) == {"léa", "maman"}


def test_answer_on_a_note_for_a_member_without_account_tells_the_maker(fam):
    from board.models import Notification

    note = post_note(fam.papa.account, recipient=fam.theo, text="Dentiste", category=fam.ecole, private=False,
                     deadline=None, now=NOW)
    Notification.objects.all().delete()
    answer_note(fam.maman.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    assert set(Notification.objects.values_list("recipient__username", flat=True)) == {"papa"}


def test_maker_opening_own_note_is_not_seen(fam):
    note = post_note(fam.papa.account, recipient=fam.theo, text="Dentiste", category=fam.ecole, private=False,
                     deadline=None, now=NOW)
    client(fam.papa).get(url(note))
    assert not Event.objects.filter(kind=EventKind.SEEN).exists()
    client(fam.maman).get(url(note))
    assert Event.objects.filter(kind=EventKind.SEEN, actor=fam.maman.account).count() == 1


def test_reask_form_open_hides_the_comment_box(fam):
    note = parent_note_refused(fam)
    response = client(fam.papa).post(url(note, "redemander/"), {"comment": "encore", "text": "", "deadline": ""})
    html = response.content.decode()
    assert url(note, "redemander/") in html and url(note, "commenter/") not in html
    page = client(fam.papa).get(url(note)).content.decode()
    assert 'class="comment-form"' in page and 'data-hide-when-reask' in page
