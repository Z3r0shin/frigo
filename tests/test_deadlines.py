from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from board import deadlines
from board.actions import answer_note
from board.models import Event, EventKind, Notification, Status
from tests.factories import make_family, make_note

pytestmark = pytest.mark.django_db(transaction=True)

TORONTO = ZoneInfo("America/Toronto")


def local(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=TORONTO)


@pytest.fixture(autouse=True)
def data_dir(settings, tmp_path):
    """Every tick may back up; keep it out of the real data directory."""
    settings.DATA_DIR = tmp_path
    return tmp_path


@pytest.fixture
def fam():
    return make_family()


def changed_at_of(note):
    note.refresh_from_db()
    return note.changed_at


def kinds(note):
    return [e.kind for e in Event.objects.filter(note=note)]


def test_moments():
    assert deadlines.echu_moment(date(2027, 2, 19)) == local(2027, 2, 19, 0)
    assert deadlines.warning_moment(date(2027, 2, 19), 19) == local(2027, 2, 18, 19)


@pytest.mark.parametrize("deadline", [date(2027, 3, 14), date(2027, 3, 15), date(2027, 11, 7), date(2027, 11, 8)])
def test_moments_across_dst(deadline):
    echu = deadlines.echu_moment(deadline)
    warn = deadlines.warning_moment(deadline, 19)
    assert echu.tzinfo is not None
    e = echu.astimezone(TORONTO)
    w = warn.astimezone(TORONTO)
    assert (e.date(), e.hour, e.minute) == (deadline, 0, 0)
    assert (w.date(), w.hour, w.minute) == (deadline - timedelta(days=1), 19, 0)


def test_tick_echu(fam):
    note = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    deadlines.run_tick(deadlines.echu_moment(date(2027, 2, 19)) - timedelta(seconds=1))
    note.refresh_from_db()
    assert note.status == Status.NOUVEAU
    now = deadlines.echu_moment(date(2027, 2, 19))
    deadlines.run_tick(now)
    note.refresh_from_db()
    assert note.status == Status.ECHU
    assert note.changed_at == now
    assert kinds(note).count(EventKind.ECHU) == 1
    assert Event.objects.get(kind=EventKind.ECHU).actor is None
    deadlines.run_tick(now + timedelta(minutes=1))
    assert kinds(note).count(EventKind.ECHU) == 1


def test_tick_warns_once(fam):
    note = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    warn = deadlines.warning_moment(date(2027, 2, 19), 19)
    deadlines.run_tick(warn - timedelta(minutes=1))
    assert kinds(note) == []
    deadlines.run_tick(warn)
    changed = changed_at_of(note)
    deadlines.run_tick(warn + timedelta(minutes=1))
    deadlines.run_tick(warn + timedelta(hours=2))
    assert kinds(note) == [EventKind.WARNING_SENT]
    assert Event.objects.get().data == {"deadline": "2027-02-19"}
    assert changed_at_of(note) == changed
    # Moving the deadline later re-arms the warning.
    note.deadline = date(2027, 2, 20)
    note.save()
    deadlines.run_tick(warn + timedelta(hours=3))
    assert kinds(note) == [EventKind.WARNING_SENT]
    deadlines.run_tick(deadlines.warning_moment(date(2027, 2, 20), 19))
    assert kinds(note) == [EventKind.WARNING_SENT, EventKind.WARNING_SENT]


def test_warning_hour_setting(fam):
    from board.models import BoardSettings

    s = BoardSettings.get()
    s.warning_hour = 17
    s.save()
    note = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    deadlines.run_tick(local(2027, 2, 18, 17))
    assert kinds(note) == [EventKind.WARNING_SENT]


def test_late_deadline_warns_at_once(fam):
    note = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    deadlines.run_tick(local(2027, 2, 18, 21))
    assert kinds(note) == [EventKind.WARNING_SENT]


def test_answered_or_withdrawn_ignored(fam):
    answered = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19), status=Status.ACCEPTE)
    withdrawn = make_note(
        fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19), withdrawn_at=local(2027, 2, 10, 8)
    )
    deadlines.run_tick(local(2027, 2, 18, 20))
    deadlines.run_tick(local(2027, 2, 20, 8))
    answered.refresh_from_db()
    withdrawn.refresh_from_db()
    assert answered.status == Status.ACCEPTE
    assert withdrawn.status == Status.NOUVEAU
    assert Event.objects.count() == 0


def test_answer_wins_over_tick(fam):
    note = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    answer_note(fam.lea.account, note, status=Status.FAIT, comment="", now=local(2027, 2, 18, 10))
    deadlines.run_tick(local(2027, 2, 20, 8))
    note.refresh_from_db()
    assert note.status == Status.FAIT
    assert EventKind.ECHU not in kinds(note)


def test_warning_goes_to_answerer(fam):
    papas = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    deadlines.run_tick(local(2027, 2, 18, 19))
    event = Event.objects.get(note=papas)
    assert {n.recipient for n in Notification.objects.filter(event=event)} == {fam.lea.account}
    leas = make_note(fam.lea, fam.lea, fam.achats, deadline=date(2027, 2, 19))
    deadlines.run_tick(local(2027, 2, 18, 19, 1))
    event = Event.objects.get(note=leas)
    assert {n.recipient for n in Notification.objects.filter(event=event)} == {
        fam.papa.account, fam.maman.account
    }


def test_echu_notifies_kid_and_parents(fam):
    make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    deadlines.run_tick(local(2027, 2, 19, 0, 5))
    event = Event.objects.get(kind=EventKind.ECHU)
    assert {n.recipient for n in Notification.objects.filter(event=event)} == {
        fam.lea.account, fam.papa.account, fam.maman.account
    }


def test_backup_daily_and_pruned(tmp_path, fam):
    make_note(fam.lea, fam.papa, fam.achats)
    assert deadlines.backup_if_due(local(2027, 2, 1, 2, 59)) is None
    first = deadlines.backup_if_due(local(2027, 2, 1, 3, 0))
    assert first == tmp_path / "backups" / "fridge-2027-02-01.sqlite3"
    assert first.exists() and first.stat().st_size > 0
    import sqlite3

    from board.models import Note

    copy = sqlite3.connect(first)
    try:
        assert copy.execute("select count(*) from board_note").fetchone()[0] == Note.objects.count() >= 1
    finally:
        copy.close()
    assert deadlines.backup_if_due(local(2027, 2, 1, 3, 1)) is None
    assert deadlines.backup_if_due(local(2027, 2, 1, 23, 0)) is None
    for day in range(2, 17):
        deadlines.run_tick(local(2027, 2, day, 3, 0))
        deadlines.run_tick(local(2027, 2, day, 3, 1))
    names = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert len(names) == 14
    assert names[0] == "fridge-2027-02-03.sqlite3"
    assert names[-1] == "fridge-2027-02-16.sqlite3"


def test_ticker_once_runs_a_tick(fam, data_dir):
    from django.core.management import call_command

    note = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2020, 1, 1))
    call_command("ticker", "--once")
    note.refresh_from_db()
    assert note.status == Status.ECHU
    assert (data_dir / "vapid_private.pem").exists()


def test_ticker_survives_a_failing_tick(monkeypatch, caplog):
    from django.core.management import call_command

    def boom(now):
        raise RuntimeError("tick broke")

    monkeypatch.setattr(deadlines, "run_tick", boom)
    call_command("ticker", "--once")
    assert "Tick failed" in caplog.text


@pytest.mark.parametrize("day", [date(2027, 3, 15), date(2027, 11, 8)])
def test_tick_echu_at_local_midnight_across_dst(fam, day):
    note = make_note(fam.lea, fam.papa, fam.achats, deadline=day)
    deadlines.run_tick(local(day.year, day.month, day.day, 0) - timedelta(minutes=1))
    assert kinds(note) == [EventKind.WARNING_SENT]
    deadlines.run_tick(local(day.year, day.month, day.day, 0))
    note.refresh_from_db()
    assert note.status == Status.ECHU


@pytest.mark.parametrize("eve", [date(2027, 3, 14), date(2027, 11, 7)])
def test_tick_warns_at_local_19h_across_dst(fam, eve):
    note = make_note(fam.lea, fam.papa, fam.achats, deadline=eve + timedelta(days=1))
    deadlines.run_tick(local(eve.year, eve.month, eve.day, 18, 59))
    assert kinds(note) == []
    deadlines.run_tick(local(eve.year, eve.month, eve.day, 19))
    assert kinds(note) == [EventKind.WARNING_SENT]


def test_one_failing_note_does_not_stop_the_tick(fam, monkeypatch, tmp_path):
    from board import notify

    bad = make_note(fam.lea, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    good = make_note(fam.zoe, fam.papa, fam.achats, deadline=date(2027, 2, 19))
    real = notify.on_event

    def flaky(event):
        if event.note_id == bad.pk:
            raise RuntimeError("push broke")
        return real(event)

    monkeypatch.setattr(notify, "on_event", flaky)
    deadlines.run_tick(local(2027, 2, 19, 4))
    good.refresh_from_db()
    bad.refresh_from_db()
    assert good.status == Status.ECHU
    assert bad.status == Status.NOUVEAU  # its own transaction rolled back
    assert (tmp_path / "backups" / "fridge-2027-02-19.sqlite3").exists()
