import uuid

import pytest
from django.http import Http404

from board.visibility import get_visible_note, visible_notes
from tests.factories import make_family, make_note

pytestmark = pytest.mark.django_db


@pytest.fixture
def fam():
    f = make_family()
    f.private_note = make_note(f.lea, f.lea, f.achats, private=True)
    f.open_note = make_note(f.lea, f.lea, f.achats, text="Ouvert")
    f.from_papa = make_note(f.lea, f.papa, f.ecole, text="De Papa", private=True)
    return f


def test_other_kid_does_not_see_private(fam):
    assert fam.private_note not in visible_notes(fam.zoe.account)


def test_other_kid_gets_404_as_for_unknown_id(fam):
    with pytest.raises(Http404) as hidden:
        get_visible_note(fam.zoe.account, fam.private_note.public_id)
    with pytest.raises(Http404) as unknown:
        get_visible_note(fam.zoe.account, uuid.uuid4())
    assert str(hidden.value) == str(unknown.value)


def test_parents_see_private(fam):
    for parent in (fam.papa, fam.maman):
        assert fam.private_note in visible_notes(parent.account)
        assert get_visible_note(parent.account, fam.private_note.public_id) == fam.private_note


def test_kid_sees_own_private(fam):
    assert fam.private_note in visible_notes(fam.lea.account)


def test_kid_sees_other_kids_open_note(fam):
    assert fam.open_note in visible_notes(fam.zoe.account)


def test_kid_sees_private_note_a_parent_made_for_her(fam):
    assert fam.from_papa in visible_notes(fam.lea.account)
    assert fam.from_papa not in visible_notes(fam.zoe.account)


def test_account_without_member_sees_nothing(fam, django_user_model):
    stray = django_user_model.objects.create_user(username="stray", password="Abcdef1!")
    assert not visible_notes(stray).exists()
    with pytest.raises(Http404):
        get_visible_note(stray, fam.open_note.public_id)


def test_malformed_id_is_404_like_unknown(fam):
    with pytest.raises(Http404) as bad:
        get_visible_note(fam.zoe.account, "not-a-uuid")
    with pytest.raises(Http404) as unknown:
        get_visible_note(fam.zoe.account, uuid.uuid4())
    assert str(bad.value) == str(unknown.value)
