"""Comments on a note, by the people it concerns; « Vu » once per round for whoever must answer."""
import pytest

from board.actions import (
    NotAllowed,
    accept_refusal,
    answer_note,
    comment_note,
    mark_seen,
    participants,
    post_note,
    reask_note,
    withdraw_note,
)
from board.models import Event, EventKind, Notification, Status
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)
LATER = at(2026, 12, 18)


@pytest.fixture
def fam():
    return make_family()


def kid_note(fam):
    return post_note(fam.lea.account, recipient=fam.lea, text="Des patins", category=fam.achats, private=False,
                     deadline=None, now=NOW)


def test_participants_are_the_recipient_and_both_parents(fam):
    note = kid_note(fam)
    assert participants(note) == {fam.lea.account, fam.papa.account, fam.maman.account}


def test_participant_comment_notifies_the_others(fam):
    note = kid_note(fam)
    Notification.objects.all().delete()
    comment_note(fam.papa.account, note, text="Quelle taille ?", now=LATER)
    note.refresh_from_db()
    assert note.changed_at == LATER and note.status == Status.NOUVEAU
    assert Event.objects.get(note=note, kind=EventKind.COMMENTED).comment == "Quelle taille ?"
    assert set(Notification.objects.values_list("recipient__username", flat=True)) == {"léa", "maman"}


def test_sibling_cannot_comment(fam):
    note = kid_note(fam)
    with pytest.raises(NotAllowed):
        comment_note(fam.zoe.account, note, text="Moi aussi", now=LATER)
    assert not Event.objects.filter(kind=EventKind.COMMENTED).exists()


@pytest.mark.parametrize("text", ["", "   ", "x" * 1001])
def test_comment_length(fam, text):
    with pytest.raises(NotAllowed):
        comment_note(fam.papa.account, kid_note(fam), text=text, now=LATER)


def test_no_comment_on_withdrawn_or_closed(fam):
    gone = kid_note(fam)
    withdraw_note(fam.lea.account, gone, now=NOW)
    with pytest.raises(NotAllowed):
        comment_note(fam.papa.account, gone, text="Ok", now=LATER)
    closed = kid_note(fam)
    answer_note(fam.papa.account, closed, status=Status.REFUSE, comment="", now=NOW)
    accept_refusal(fam.lea.account, closed, now=NOW)
    with pytest.raises(NotAllowed):
        comment_note(fam.papa.account, closed, text="Ok", now=LATER)


def test_seen_once_per_round_by_the_answer_side_only(fam):
    note = kid_note(fam)
    Notification.objects.all().delete()
    assert mark_seen(fam.papa.account, note, now=NOW) is True
    assert mark_seen(fam.papa.account, note, now=LATER) is False
    assert mark_seen(fam.maman.account, note, now=LATER) is True
    assert mark_seen(fam.lea.account, note, now=LATER) is False  # the asker
    assert mark_seen(fam.zoe.account, note, now=LATER) is False  # a sibling
    note.refresh_from_db()
    assert note.changed_at == NOW
    assert Event.objects.filter(note=note, kind=EventKind.SEEN).count() == 2
    assert not Notification.objects.exists()


def test_seen_again_after_a_reask(fam):
    note = kid_note(fam)
    mark_seen(fam.papa.account, note, now=NOW)
    answer_note(fam.papa.account, note, status=Status.REFUSE, comment="", now=NOW)
    reask_note(fam.lea.account, note, comment="Je vais payer la moitié", now=LATER)
    assert mark_seen(fam.papa.account, note, now=LATER) is True
