"""Notifications already read more than 24 hours ago are deleted by the minute tick; the note's history stays."""
from datetime import timedelta

import pytest

from board import deadlines
from board.actions import post_note
from board.models import Event, Notification
from board.notify import prune_read_notifications
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 20)


@pytest.fixture
def fam():
    return make_family()


def notice(fam, *, made, read):
    note = post_note(fam.papa.account, recipient=fam.lea, text="Ranger ta chambre", category=fam.ecole,
                     private=False, deadline=None, now=made)
    item = Notification.objects.get(recipient=fam.lea.account, event__note=note)
    item.read_at = read
    item.save()
    return item


def alive(item):
    return Notification.objects.filter(pk=item.pk).exists()


def test_read_more_than_a_day_ago_is_deleted(fam):
    old = notice(fam, made=NOW - timedelta(days=3), read=NOW - timedelta(hours=25))
    assert prune_read_notifications(NOW) >= 1
    assert not alive(old)
    assert Event.objects.filter(pk=old.event_id).exists()


def test_read_less_than_a_day_ago_is_kept_even_when_the_event_is_old(fam):
    recent = notice(fam, made=NOW - timedelta(days=3), read=NOW - timedelta(hours=23))
    prune_read_notifications(NOW)
    assert alive(recent)


def test_unread_is_kept_however_old(fam):
    unread = notice(fam, made=NOW - timedelta(days=30), read=None)
    prune_read_notifications(NOW)
    assert alive(unread)


@pytest.mark.django_db(transaction=True)  # the tick's backup cannot copy a database held in an open transaction
def test_the_tick_prunes(fam, settings, tmp_path):
    settings.DATA_DIR = tmp_path  # the tick may also write the nightly backup
    old = notice(fam, made=NOW - timedelta(days=3), read=NOW - timedelta(days=2))
    deadlines.run_tick(NOW)
    assert not alive(old)
