"""The « Liste » tab: accepted notes from the shopping categories, ticked at the store by a parent."""
import importlib

import pytest
from django.apps import apps as global_apps
from django.test import Client

from board.actions import NotAllowed, accept_refusal, answer_note, post_note, tick_item
from board.models import Category, Status
from board.shopping import buy_note, shopping_list
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)
LATER = at(2026, 12, 18)


@pytest.fixture
def fam():
    f = make_family()
    f.achats.on_list = True
    f.achats.save()
    return f


def request(fam, kid, text, *, category=None, accept=True, private=False, is_list=False, when=NOW):
    note = post_note(kid.account, recipient=kid, text=text, category=category or fam.achats, private=private,
                     deadline=None, now=when, is_list=is_list)
    if accept:
        answer_note(fam.papa.account, note, status=Status.ACCEPTE, comment="", now=when)
    return note


def texts(user):
    return [e["text"] for e in shopping_list(user)]


def test_list_shows_accepted_shopping_notes_oldest_first(fam):
    request(fam, fam.zoe, "Bottes", when=LATER)
    request(fam, fam.lea, "Crayons", when=NOW)
    request(fam, fam.lea, "Pas encore", accept=False)
    request(fam, fam.lea, "Dictée", category=fam.ecole)
    refused = request(fam, fam.lea, "Tablette", accept=False)
    answer_note(fam.papa.account, refused, status=Status.REFUSE, comment="", now=NOW)
    assert texts(fam.papa.account) == ["Crayons", "Bottes"]


def test_list_note_shows_its_unticked_items(fam):
    note = request(fam, fam.lea, "Crayons\nCahier\nGomme", is_list=True)
    tick_item(fam.papa.account, note.items.get(text="Cahier"), True, now=LATER)
    entries = shopping_list(fam.papa.account)
    assert [e["text"] for e in entries] == ["Crayons", "Gomme"]
    assert all(e["item"] is not None and e["note"] == note for e in entries)


def test_kid_sees_only_what_she_may_see(fam):
    request(fam, fam.zoe, "Secret de Zoé", private=True)
    request(fam, fam.zoe, "Bottes de Zoé")
    between_parents = post_note(fam.papa.account, recipient=fam.maman, text="Cadeau de Léa", category=fam.achats,
                                private=False, deadline=None, now=NOW)
    answer_note(fam.maman.account, between_parents, status=Status.ACCEPTE, comment="", now=NOW)
    assert texts(fam.lea.account) == ["Bottes de Zoé"]
    assert "Cadeau de Léa" in texts(fam.papa.account)


def test_parent_buys_a_note(fam):
    note = request(fam, fam.lea, "Crayons")
    buy_note(fam.maman.account, note, now=LATER)
    note.refresh_from_db()
    assert note.status == Status.FAIT
    assert texts(fam.papa.account) == []


def test_kid_cannot_buy(fam):
    note = request(fam, fam.lea, "Crayons")
    with pytest.raises(NotAllowed):
        buy_note(fam.lea.account, note, now=LATER)


def test_any_parent_ticks_a_list_item_on_the_list_even_when_the_kid_answers(fam):
    note = post_note(fam.papa.account, recipient=fam.lea, text="Lait\nPain", category=fam.achats, private=False,
                     deadline=None, now=NOW, is_list=True)
    answer_note(fam.lea.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    tick_item(fam.maman.account, note.items.first(), True, now=LATER)


def test_buy_refused_on_a_closed_or_list_note(fam):
    listed = request(fam, fam.lea, "A\nB", is_list=True)
    with pytest.raises(NotAllowed):
        buy_note(fam.papa.account, listed, now=LATER)
    refused = request(fam, fam.lea, "Tablette", accept=False)
    answer_note(fam.papa.account, refused, status=Status.REFUSE, comment="", now=NOW)
    accept_refusal(fam.lea.account, refused, now=NOW)
    with pytest.raises(NotAllowed):
        buy_note(fam.papa.account, refused, now=LATER)


def test_liste_page_and_buttons(fam):
    note = request(fam, fam.lea, "Crayons")
    parent, kid = Client(), Client()
    parent.force_login(fam.papa.account)
    kid.force_login(fam.lea.account)
    assert "Crayons" in parent.get("/liste/").content.decode()
    kid_html = kid.get("/liste/").content.decode()
    assert "Crayons" in kid_html and f"/liste/acheter/{note.public_id}/" not in kid_html
    assert kid.post(f"/liste/acheter/{note.public_id}/").status_code == 403
    response = parent.post(f"/liste/acheter/{note.public_id}/")
    assert response.status_code == 302 and response["Location"] == "/liste/"
    note.refresh_from_db()
    assert note.status == Status.FAIT


def test_tab_bar_has_liste(fam):
    c = Client()
    c.force_login(fam.lea.account)
    assert "<span>Liste</span>" in c.get("/").content.decode()


def test_migration_puts_achats_on_the_list(fam):
    Category.objects.update(on_list=False)
    migration = importlib.import_module("board.migrations.0008_category_on_list")
    migration.achats_on_list(global_apps, None)
    assert list(Category.objects.filter(on_list=True).values_list("name", flat=True)) == ["Achats"]


def test_reglages_sets_on_list(fam):
    c = Client()
    c.force_login(fam.papa.account)
    c.post(f"/reglages/categories/{fam.ecole.pk}/", {"name": "École", "order": 2, "on_list": "on"})
    fam.ecole.refresh_from_db()
    assert fam.ecole.on_list
