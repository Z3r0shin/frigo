from datetime import date

import pytest

from board.actions import (
    NotAllowed,
    answer_note,
    answerers,
    edit_note,
    post_note,
    withdraw_note,
)
from board.models import Event, EventKind, Status
from tests.factories import at, make_family, make_note

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)  # Toronto date: 2026-12-17
TOMORROW = date(2026, 12, 18)
TODAY = date(2026, 12, 17)


@pytest.fixture
def fam():
    return make_family()


def post(fam, actor, kid, **kw):
    args = dict(kid=kid, text="Un mot", category=fam.achats, private=False, deadline=None, now=NOW)
    args.update(kw)
    return post_note(actor.account, **args)


def edit(fam, actor, note, **kw):
    args = dict(text=note.text, category=note.category, private=note.private, deadline=note.deadline, now=NOW)
    args.update(kw)
    return edit_note(actor.account, note, **args)


def test_post_writes_posted_event(fam):
    note = post(fam, fam.lea, fam.lea)
    assert note.status == Status.NOUVEAU and note.made_by == fam.lea.account and note.changed_at == NOW
    assert [e.kind for e in note.events.all()] == [EventKind.POSTED]


def test_kid_posts_only_for_self(fam):
    with pytest.raises(NotAllowed):
        post(fam, fam.lea, fam.zoe)
    assert post(fam, fam.lea, fam.lea).kid == fam.lea


def test_post_for_a_parent_as_kid_refused(fam):
    with pytest.raises(NotAllowed):
        post(fam, fam.papa, fam.maman)


def test_account_without_member_refused(fam, django_user_model):
    stray = django_user_model.objects.create_user(username="stray", password="Abcdef1!")
    with pytest.raises(NotAllowed):
        post_note(stray, kid=fam.lea, text="x", category=fam.achats, private=False, deadline=None, now=NOW)


def test_parent_posts_for_any_kid(fam):
    for kid in (fam.ines, fam.theo):
        note = post(fam, fam.papa, kid)
        assert note.made_by == fam.papa.account and note.kid == kid and note.made_by_parent


def test_answerers(fam):
    parents = {fam.papa.account, fam.maman.account}
    assert set(answerers(post(fam, fam.lea, fam.lea))) == parents
    assert set(answerers(post(fam, fam.papa, fam.lea))) == {fam.lea.account}
    assert set(answerers(post(fam, fam.papa, fam.theo))) == parents


def test_answer_by_wrong_side(fam):
    mine = post(fam, fam.papa, fam.lea)
    with pytest.raises(NotAllowed):
        answer_note(fam.papa.account, mine, status="accepte", comment="", now=NOW)
    own = post(fam, fam.lea, fam.lea)
    with pytest.raises(NotAllowed):
        answer_note(fam.lea.account, own, status="accepte", comment="", now=NOW)
    note = answer_note(fam.lea.account, mine, status="refuse", comment="Non merci", now=NOW)
    assert note.status == Status.REFUSE and note.first_answered_at == NOW
    answered = note.events.filter(kind=EventKind.ANSWERED)
    assert answered.count() == 1 and answered[0].comment == "Non merci" and answered[0].status == "refuse"


def test_answer_requires_status_in_three(fam):
    note = post(fam, fam.papa, fam.lea)
    for bad in ("echu", "nouveau", "bogus"):
        with pytest.raises(NotAllowed):
            answer_note(fam.lea.account, note, status=bad, comment="", now=NOW)
    assert answer_note(fam.lea.account, note, status="accepte", comment="", now=NOW).status == "accepte"


def test_answer_can_change_later(fam):
    note = post(fam, fam.papa, fam.lea)
    answer_note(fam.lea.account, note, status="accepte", comment="", now=NOW)
    later = at(2026, 12, 18)
    note = answer_note(fam.lea.account, note, status="fait", comment="", now=later)
    assert note.status == "fait"
    assert note.first_answered_at == NOW and note.changed_at == later
    assert note.events.filter(kind=EventKind.ANSWERED).count() == 2


def test_answer_after_echu(fam):
    note = make_note(fam.lea, fam.papa, fam.achats, status=Status.ECHU, deadline=date(2026, 12, 1))
    assert answer_note(fam.lea.account, note, status="fait", comment="", now=NOW).status == "fait"


def test_deadline_must_be_tomorrow_or_later(fam):
    with pytest.raises(NotAllowed):
        post(fam, fam.lea, fam.lea, deadline=TODAY)
    assert post(fam, fam.lea, fam.lea, deadline=TOMORROW).deadline == TOMORROW


def test_deadline_uses_local_date(fam):
    # 2026-12-18 03:00 UTC is still the evening of 2026-12-17 in Toronto.
    late = at(2026, 12, 18, 3)
    with pytest.raises(NotAllowed):
        post(fam, fam.lea, fam.lea, deadline=date(2026, 12, 17), now=late)
    assert post(fam, fam.lea, fam.lea, deadline=date(2026, 12, 18), now=late)


def test_retired_category_refused_for_new_note(fam):
    fam.ecole.active = False
    fam.ecole.save()
    with pytest.raises(NotAllowed):
        post(fam, fam.lea, fam.lea, category=fam.ecole)


def test_edit_keeps_retired_category(fam):
    note = post(fam, fam.lea, fam.lea, category=fam.ecole)
    fam.ecole.active = False
    fam.ecole.save()
    note = edit(fam, fam.lea, note, text="Autre texte")
    assert note.text == "Autre texte" and note.category == fam.ecole
    with pytest.raises(NotAllowed):
        post(fam, fam.lea, fam.lea, category=fam.ecole)


def test_edit_to_a_retired_category_refused(fam):
    note = post(fam, fam.lea, fam.lea)
    fam.ecole.active = False
    fam.ecole.save()
    with pytest.raises(NotAllowed):
        edit(fam, fam.lea, note, category=fam.ecole)


def test_edit_text_of_echu_note(fam):
    note = make_note(fam.lea, fam.lea, fam.achats, status=Status.ECHU, deadline=date(2026, 12, 1))
    note = edit(fam, fam.lea, note, text="Nouveau texte")
    assert note.text == "Nouveau texte" and note.status == Status.ECHU
    with pytest.raises(NotAllowed):
        edit(fam, fam.lea, note, deadline=TODAY)


def test_edit_window(fam):
    note = post(fam, fam.lea, fam.lea, text="Avant", deadline=TOMORROW)
    note = edit(fam, fam.lea, note, text="Après", category=fam.ecole, private=True, deadline=None)
    ev = note.events.get(kind=EventKind.EDITED)
    assert ev.data == {"old": {"text": "Avant", "category": fam.achats.id, "private": False, "deadline": "2026-12-18"}}
    assert note.text == "Après" and note.private and note.deadline is None

    answered = post(fam, fam.papa, fam.lea)
    # Maman edits Papa's note for Léa before Léa answers.
    assert edit(fam, fam.maman, answered, text="Par Maman").text == "Par Maman"
    answer_note(fam.lea.account, answered, status="accepte", comment="", now=NOW)
    with pytest.raises(NotAllowed):
        edit(fam, fam.papa, answered, text="Trop tard")

    with pytest.raises(NotAllowed):
        edit(fam, fam.maman, note, text="Pas à Maman")


def test_edit_refused_when_answer_lands_first(fam):
    note = post(fam, fam.papa, fam.lea)
    stale = type(note).objects.get(pk=note.pk)
    answer_note(fam.lea.account, note, status="accepte", comment="", now=NOW)
    assert stale.first_answered_at is None
    with pytest.raises(NotAllowed):
        edit(fam, fam.papa, stale, text="Modifié")
    assert type(note).objects.get(pk=note.pk).text == "Un mot"


def test_edit_moves_echu_back(fam):
    note = make_note(fam.lea, fam.lea, fam.achats, status=Status.ECHU, deadline=date(2026, 12, 1))
    note = edit(fam, fam.lea, note, deadline=date(2026, 12, 30))
    assert note.status == Status.NOUVEAU


def test_withdraw(fam):
    note = post(fam, fam.papa, fam.lea)
    answer_note(fam.lea.account, note, status="accepte", comment="", now=NOW)
    with pytest.raises(NotAllowed):
        withdraw_note(fam.lea.account, note, now=NOW)
    note = withdraw_note(fam.maman.account, note, now=NOW)  # a parent for a parent-made note
    assert note.withdrawn_at == NOW and note.events.filter(kind=EventKind.WITHDRAWN).count() == 1
    with pytest.raises(NotAllowed):
        answer_note(fam.lea.account, note, status="fait", comment="", now=NOW)
    with pytest.raises(NotAllowed):
        edit(fam, fam.papa, note, text="x")
    with pytest.raises(NotAllowed):
        withdraw_note(fam.papa.account, note, now=NOW)


def test_maker_withdraws_after_answer(fam):
    note = post(fam, fam.lea, fam.lea)
    answer_note(fam.papa.account, note, status="refuse", comment="", now=NOW)
    assert withdraw_note(fam.lea.account, note, now=NOW).withdrawn_at == NOW


def test_maman_cannot_withdraw_kid_note(fam):
    note = post(fam, fam.lea, fam.lea)
    with pytest.raises(NotAllowed):
        withdraw_note(fam.maman.account, note, now=NOW)


def test_actions_call_notify(fam, monkeypatch):
    seen = []
    monkeypatch.setattr("board.notify.on_event", lambda e: seen.append(e.kind))
    note = post(fam, fam.papa, fam.lea)
    edit(fam, fam.papa, note, text="y")
    answer_note(fam.lea.account, note, status="fait", comment="", now=NOW)
    withdraw_note(fam.papa.account, note, now=NOW)
    assert seen == ["posted", "edited", "answered", "withdrawn"]
    assert Event.objects.count() == 4


def test_edit_echu_note_to_no_deadline_goes_back_to_nouveau(fam):
    note = make_note(fam.lea, fam.lea, fam.achats, status=Status.ECHU, deadline=date(2026, 12, 1))
    note = edit(fam, fam.lea, note, deadline=None)
    assert note.status == Status.NOUVEAU and note.deadline is None


def test_edit_non_echu_deadline_to_past_or_today_refused(fam):
    note = post(fam, fam.lea, fam.lea, deadline=TOMORROW)
    for bad in (TODAY, date(2026, 12, 1)):
        with pytest.raises(NotAllowed):
            edit(fam, fam.lea, note, deadline=bad)


def test_inactive_kid_account_falls_back_to_parents(fam):
    note = post(fam, fam.papa, fam.lea)
    fam.lea.account.is_active = False
    fam.lea.account.save()
    assert set(answerers(note)) == {fam.papa.account, fam.maman.account}


def test_unauthorized_gets_same_message_whatever_the_state(fam):
    note = post(fam, fam.lea, fam.lea)
    msgs = set()
    for _ in range(2):
        with pytest.raises(NotAllowed) as e:
            edit(fam, fam.zoe, note, text="x")
        msgs.add(str(e.value))
        withdraw_note(fam.lea.account, note, now=NOW) if not note.withdrawn_at else None
        note.refresh_from_db()
    assert len(msgs) == 1
    with pytest.raises(NotAllowed) as a:
        answer_note(fam.zoe.account, note, status="fait", comment="", now=NOW)
    assert "répondre" in str(a.value)


def test_validation_error_message_is_french(fam, monkeypatch):
    with pytest.raises(NotAllowed) as e:
        post(fam, fam.papa, fam.lea, text="")
    assert "invalide" in str(e.value)
    fam.theo.role = "parent"
    fam.theo.save()
    with pytest.raises(NotAllowed) as e:
        post(fam, fam.papa, fam.theo)
    assert "enfant" in str(e.value)


def test_edit_keep_takes_omitted_fields_from_the_locked_row(fam):
    from board.actions import KEEP
    note = make_note(fam.lea, fam.lea, fam.achats, text="avant")
    stale = type(note).objects.get(pk=note.pk)
    edit_note(fam.lea.account, note, text="deux", category=fam.ecole, private=False, deadline=None, now=NOW)
    edit_note(fam.lea.account, stale, text="trois", category=KEEP, private=KEEP, deadline=KEEP, now=NOW)
    note.refresh_from_db()
    assert (note.text, note.category) == ("trois", fam.ecole)
