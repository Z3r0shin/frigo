"""After a refusal: « D'accord », « Redemander », the hidden explanation rule, and the parents' block."""
from datetime import date

import pytest

from board.actions import (
    NotAllowed,
    accept_refusal,
    answer_note,
    can_settle,
    edit_note,
    post_note,
    real_explanation,
    reask_note,
    set_reask_blocked,
    withdraw_note,
)
from board.models import Event, EventKind, Notification, Status
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)  # Toronto date 2026-12-17
LATER = at(2026, 12, 18)
REAL = "pas ce soir"


@pytest.fixture
def fam():
    return make_family()


def post(fam, actor, recipient, **kw):
    args = dict(recipient=recipient, text="Ranger ta chambre", category=fam.ecole, private=False, deadline=None,
                now=NOW)
    args.update(kw)
    return post_note(actor.account, **args)


def refused_by_lea(fam, **kw):
    note = post(fam, fam.papa, fam.lea, **kw)
    answer_note(fam.lea.account, note, status=Status.REFUSE, comment="J'ai un examen", now=NOW)
    note.refresh_from_db()
    return note


def refused_by_parent(fam):
    note = post(fam, fam.lea, fam.lea, text="Des patins")
    answer_note(fam.papa.account, note, status=Status.REFUSE, comment="", now=NOW)
    note.refresh_from_db()
    return note


def recipients_of(kind):
    return set(Notification.objects.filter(event__kind=kind).values_list("recipient__username", flat=True))


@pytest.mark.parametrize("text,ok", [
    ("xxxxxxx", False), ("a b", False), ("  ab cd  ", False), ("", False), ("abc defg", True), (REAL, True),
    ("  pas ce soir  ", True),
])
def test_real_explanation(text, ok):
    assert real_explanation(text) is ok


def test_kid_refusing_a_parent_note_must_explain(fam):
    note = post(fam, fam.papa, fam.lea)
    with pytest.raises(NotAllowed) as e:
        answer_note(fam.lea.account, note, status=Status.REFUSE, comment="xxxxxxx", now=NOW)
    assert str(e.value) == "Explique ta réponse."
    answer_note(fam.lea.account, note, status=Status.REFUSE, comment=REAL, now=NOW)


def test_kid_accepting_needs_no_comment(fam):
    answer_note(fam.lea.account, post(fam, fam.papa, fam.lea), status=Status.ACCEPTE, comment="", now=NOW)


def test_parent_refusing_needs_no_comment(fam):
    refused_by_parent(fam)


def test_daccord_closes_the_note(fam):
    note = refused_by_lea(fam)
    assert can_settle(fam.papa.account, note) and can_settle(fam.maman.account, note)
    assert not can_settle(fam.lea.account, note)
    accept_refusal(fam.maman.account, note, now=LATER)
    note.refresh_from_db()
    assert note.closed_at == LATER and note.status == Status.REFUSE and note.changed_at == LATER
    assert Event.objects.filter(note=note, kind=EventKind.REFUSAL_OK).count() == 1
    assert recipients_of(EventKind.REFUSAL_OK) == {"léa"}
    with pytest.raises(NotAllowed):
        answer_note(fam.lea.account, note, status=Status.ACCEPTE, comment="", now=LATER)
    with pytest.raises(NotAllowed):
        reask_note(fam.papa.account, note, comment=REAL, now=LATER)
    with pytest.raises(NotAllowed):
        accept_refusal(fam.papa.account, note, now=LATER)
    withdraw_note(fam.papa.account, note, now=LATER)


def test_daccord_only_on_a_refused_note(fam):
    note = post(fam, fam.papa, fam.lea)
    with pytest.raises(NotAllowed):
        accept_refusal(fam.papa.account, note, now=NOW)


def test_reask_reopens_with_comment_and_changes(fam):
    note = refused_by_lea(fam, deadline=date(2026, 12, 20))
    reask_note(fam.papa.account, note, comment="Après ton examen alors", text="Ranger après l'examen",
               deadline=date(2026, 12, 21), now=LATER)
    note.refresh_from_db()
    assert note.status == Status.NOUVEAU and note.text == "Ranger après l'examen"
    assert note.deadline == date(2026, 12, 21) and note.changed_at == LATER
    event = Event.objects.get(note=note, kind=EventKind.REASKED)
    assert event.comment == "Après ton examen alors"
    assert event.data["old"]["text"] == "Ranger ta chambre" and event.data["old"]["deadline"] == "2026-12-20"
    assert recipients_of(EventKind.REASKED) == {"léa", "maman"}
    answer_note(fam.lea.account, note, status=Status.ACCEPTE, comment="", now=LATER)


def test_reask_needs_a_real_explanation(fam):
    note = refused_by_lea(fam)
    with pytest.raises(NotAllowed) as e:
        reask_note(fam.papa.account, note, comment="redemande", now=LATER)
    assert str(e.value) == "Explique ta demande."


def test_reask_with_a_passed_deadline_needs_a_new_one(fam):
    note = refused_by_lea(fam, deadline=date(2026, 12, 18))
    with pytest.raises(NotAllowed):
        reask_note(fam.papa.account, note, comment=REAL, now=LATER)  # 12-18 is today at LATER
    reask_note(fam.papa.account, note, comment=REAL, deadline=None, now=LATER)


def test_kid_reasks_a_refused_request_unlimited(fam):
    note = refused_by_parent(fam)
    assert can_settle(fam.lea.account, note) and not can_settle(fam.papa.account, note)
    for _ in range(3):
        reask_note(fam.lea.account, note, comment="Je vais payer la moitié", now=LATER)
        answer_note(fam.papa.account, note, status=Status.REFUSE, comment="", now=LATER)
    assert recipients_of(EventKind.REASKED) == {"papa", "maman"}


def test_kid_accepts_a_parent_refusal(fam):
    note = refused_by_parent(fam)
    accept_refusal(fam.lea.account, note, now=LATER)
    assert recipients_of(EventKind.REFUSAL_OK) == {"papa", "maman"}


def test_parent_blocks_and_unblocks_reask(fam):
    note = refused_by_parent(fam)
    set_reask_blocked(fam.maman.account, note, True, now=LATER)
    note.refresh_from_db()
    assert note.reask_blocked and note.changed_at == NOW
    assert recipients_of(EventKind.REASK_BLOCKED) == {"léa"}
    with pytest.raises(NotAllowed) as e:
        reask_note(fam.lea.account, note, comment="Je vais payer la moitié", now=LATER)
    assert "plus possible" in str(e.value)
    accept_refusal(fam.lea.account, note, now=LATER)  # « D'accord » stays possible


def test_unblock_allows_reask_again(fam):
    note = refused_by_parent(fam)
    set_reask_blocked(fam.papa.account, note, True, now=LATER)
    set_reask_blocked(fam.papa.account, note, False, now=LATER)
    assert Event.objects.filter(note=note, kind=EventKind.REASK_UNBLOCK).count() == 1
    reask_note(fam.lea.account, note, comment="Je vais payer la moitié", now=LATER)


def test_block_only_by_a_parent_on_a_kids_own_note(fam):
    with pytest.raises(NotAllowed):
        set_reask_blocked(fam.lea.account, refused_by_parent(fam), True, now=LATER)
    with pytest.raises(NotAllowed):
        set_reask_blocked(fam.papa.account, refused_by_lea(fam), True, now=LATER)


def test_note_for_member_without_account_cannot_be_settled(fam):
    note = post(fam, fam.papa, fam.theo)
    answer_note(fam.maman.account, note, status=Status.REFUSE, comment="", now=NOW)
    note.refresh_from_db()
    assert not can_settle(fam.papa.account, note)
    with pytest.raises(NotAllowed):
        reask_note(fam.papa.account, note, comment=REAL, now=LATER)
    with pytest.raises(NotAllowed):
        accept_refusal(fam.papa.account, note, now=LATER)


def test_sibling_cannot_settle(fam):
    note = refused_by_parent(fam)
    with pytest.raises(NotAllowed):
        reask_note(fam.zoe.account, note, comment="Je vais payer la moitié", now=LATER)


def test_closed_note_cannot_be_edited(fam):
    note = post(fam, fam.lea, fam.lea)
    answer_note(fam.papa.account, note, status=Status.REFUSE, comment="", now=NOW)
    accept_refusal(fam.lea.account, note, now=NOW)
    with pytest.raises(NotAllowed):
        edit_note(fam.lea.account, note, text="Autre", now=NOW)
