"""The board's look: colours per member, notes grouped by kid, day labels, answer buttons, colours in Réglages."""
import json
import re
from datetime import date, timedelta
from html import unescape

import pytest
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.test import Client

from board import formatting
from board.models import Member, Note
from tests.factories import make_family, make_note

pytestmark = pytest.mark.django_db

YELLOW = {"new": "#e2c71d", "yes": "#eed669", "done": "#f1db7d", "no": "#aa9b65"}


@pytest.fixture
def family():
    return make_family()


@pytest.fixture
def parent(family):
    c = Client()
    c.force_login(family.papa.account)
    return c


# --- Member colours -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("shades", [{"yes": "red"}, {"other": "#ffffff"}, {"new": "#fffff"}, ["#ffffff"]])
def test_bad_shades_are_refused(family, shades):
    family.lea.shades = shades
    with pytest.raises(ValidationError):
        family.lea.full_clean()


@pytest.mark.parametrize("shades", [{}, YELLOW, {"yes": "#EED669"}])
def test_good_shades_are_accepted(family, shades):
    family.lea.color = "#e2c71d"
    family.lea.shades = shades
    family.lea.full_clean()


def test_bad_colour_is_refused(family):
    family.lea.color = "jaune"
    with pytest.raises(ValidationError):
        family.lea.full_clean()


# --- Day label ------------------------------------------------------------------------------------------------------

def test_day_label(monkeypatch):
    monkeypatch.setattr(formatting.timezone, "localdate", lambda: date(2026, 12, 18))
    assert formatting.qc_day(date(2026, 12, 25)) == "vendredi 25"
    assert formatting.qc_day(date(2027, 1, 2)) == "samedi 2 janvier"
    assert formatting.qc_day(None) == ""


# --- Babillard ------------------------------------------------------------------------------------------------------

def _groups(html):
    """The kid names of each kid-group, in page order, and the note texts inside each."""
    out = []
    for block in re.findall(r'<div class="kid-group".*?</div>\s*</div>', html, re.S):
        name = unescape(re.search(r'<h3 class="kid-label">(.*?)</h3>', block).group(1))
        texts = [unescape(t).strip() for t in re.findall(r'<p class="note-text">(.*?)</p>', block, re.S)]
        out.append((name, texts))
    return out


def test_notes_are_grouped_by_kid_in_their_order(family, parent):
    for kid, text in [(family.zoe, "Z1"), (family.lea, "L1"), (family.zoe, "Z2"), (family.lea, "L2")]:
        make_note(kid, kid, family.achats, text=text)
    response = parent.get("/")
    groups = _groups(response.content.decode())
    assert [name for name, _ in groups] == ["Léa", "Zoé"]  # by member order (Léa was added first)
    listed = [n.text for n in response.context["en_attente"]]
    for _, texts in groups:
        assert texts == [t for t in listed if t in texts]
    assert sorted(t for _, texts in groups for t in texts) == ["L1", "L2", "Z1", "Z2"]


def test_card_carries_the_kids_exact_shades(family, parent):
    family.lea.color = "#e2c71d"
    family.lea.shades = YELLOW
    family.lea.save()
    make_note(family.lea, family.lea, family.achats, text="Crayons")
    html = parent.get("/").content.decode()
    assert "--c-new:#e2c71d" in html and "--c-yes:#eed669" in html


def test_parents_note_has_the_outline_and_name_tab(family, parent):
    family.papa.color = "#688b23"
    family.papa.save()
    make_note(family.lea, family.papa, family.achats, text="Ranger ta chambre")
    html = parent.get("/").content.decode()
    assert "by-parent" in html
    assert "--ring:#688b23" in html
    assert re.search(r'class="by-tab">.*?</span>Papa</span>', html)


def test_member_without_colour_still_draws(family, parent):
    make_note(family.theo, family.papa, family.achats, text="Bain")
    assert parent.get("/").status_code == 200


# --- Note page ------------------------------------------------------------------------------------------------------

def test_note_page_has_three_answer_buttons_that_answer(family):
    note = make_note(family.lea, family.lea, family.achats, text="Souliers")
    c = Client()
    c.force_login(family.maman.account)
    html = c.get(f"/notes/{note.public_id}/").content.decode()
    assert re.findall(r'<button type="submit" name="status" value="(\w+)"', html) == ["accepte", "refuse", "fait"]
    response = c.post(f"/notes/{note.public_id}/repondre/", {"status": "refuse", "comment": "Pas ce mois-ci"})
    assert response.status_code in (200, 302)
    note.refresh_from_db()
    assert note.status == "refuse"


# --- Réglages: colours ----------------------------------------------------------------------------------------------

def test_parent_sets_a_kids_colours(family, parent):
    response = parent.post(f"/reglages/couleurs/{family.lea.pk}/", {"color": "#E2C71D", **YELLOW})
    assert response.status_code == 302 and response["Location"] == "/reglages/"
    family.lea.refresh_from_db()
    assert family.lea.color == "#e2c71d"
    assert family.lea.shades == YELLOW


def test_parent_sets_a_parents_colour_without_shades(family, parent):
    response = parent.post(f"/reglages/couleurs/{family.maman.pk}/", {"color": "#6a34cb"})
    assert response.status_code == 302
    family.maman.refresh_from_db()
    assert family.maman.color == "#6a34cb" and family.maman.shades == {}


def test_bad_colour_is_not_saved(family, parent):
    response = parent.post(f"/reglages/couleurs/{family.lea.pk}/", {"color": "red", **YELLOW})
    assert response.status_code == 200
    assert "#rrggbb" in unescape(response.content.decode())
    family.lea.refresh_from_db()
    assert family.lea.color == ""


def test_kid_cannot_set_colours(family):
    kid = Client()
    kid.force_login(family.lea.account)
    response = kid.post(f"/reglages/couleurs/{family.lea.pk}/", {"color": "#000000"})
    assert response.status_code == 403
    family.lea.refresh_from_db()
    assert family.lea.color == ""


def test_reglages_lists_colour_pickers(family, parent):
    html = parent.get("/reglages/").content.decode()
    assert html.count('type="color"') >= 6  # one colour per member at least


# --- Live colours command -------------------------------------------------------------------------------------------

def _write(tmp_path, data):
    path = tmp_path / "colours.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_set_colors_by_username(family, tmp_path):
    path = _write(tmp_path, {
        "parents": [{"username": "papa", "color": "#688b23"}],
        "kids": [{"username": "léa", "color": "#e2c71d", "shades": YELLOW}],
    })
    call_command("set_colors", path)
    family.papa.refresh_from_db()
    family.lea.refresh_from_db()
    assert family.papa.color == "#688b23"
    assert (family.lea.color, family.lea.shades) == ("#e2c71d", YELLOW)


def test_set_colors_by_name_for_a_kid_without_account(family, tmp_path):
    path = _write(tmp_path, {"parents": [], "kids": [{"name": "Théo", "color": "#33becc", "shades": {}}]})
    call_command("set_colors", path)
    family.theo.refresh_from_db()
    assert family.theo.color == "#33becc"


def test_set_colors_unknown_member_saves_nothing(family, tmp_path):
    path = _write(tmp_path, {
        "parents": [{"username": "papa", "color": "#688b23"}],
        "kids": [{"username": "personne", "color": "#e2c71d"}],
    })
    with pytest.raises(CommandError):
        call_command("set_colors", path)
    family.papa.refresh_from_db()
    assert family.papa.color == ""


def test_set_colors_bad_value_saves_nothing(family, tmp_path):
    path = _write(tmp_path, {"parents": [{"username": "papa", "color": "#688b23"}],
                             "kids": [{"username": "léa", "color": "#e2c71d", "shades": {"yes": "rouge"}}]})
    with pytest.raises(CommandError):
        call_command("set_colors", path)
    family.papa.refresh_from_db()
    assert family.papa.color == ""


# --- Static files ---------------------------------------------------------------------------------------------------

def test_production_static_files_have_hashed_names():
    import fridge.settings as prod

    assert prod.STORAGES["staticfiles"]["BACKEND"] == "whitenoise.storage.CompressedManifestStaticFilesStorage"


def test_colour_with_a_trailing_newline_is_refused(family):
    family.lea.shades = {"yes": "#abcdef\n"}
    with pytest.raises(ValidationError):
        family.lea.full_clean()
    family.lea.shades = {}
    family.lea.color = "#abcdef\n"
    with pytest.raises(ValidationError):
        family.lea.full_clean()


def test_odd_stored_shades_do_not_break_the_board(family, parent):
    Member.objects.filter(pk=family.lea.pk).update(shades=["#ffffff"], color="garbage")
    make_note(family.lea, family.papa, family.achats, text="Bain")
    html = parent.get("/").content.decode()
    assert "garbage" not in html and "Bain" in html


@pytest.mark.parametrize("data", [
    [], {"parents": {}}, {"kids": ["léa"]},
    {"kids": [{"username": "léa", "color": None}]},
    {"kids": [{"username": "léa", "color": "#e2c71d", "shades": {"yes": 3}}]},
])
def test_set_colors_bad_shapes_are_reported(family, tmp_path, data):
    with pytest.raises(CommandError):
        call_command("set_colors", _write(tmp_path, data))
