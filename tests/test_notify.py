import json
import logging
from unittest import mock

import pytest
import requests
from pywebpush import WebPushException

from board import notify
from board.actions import answer_note, post_note, withdraw_note
from board.models import Event, EventKind, Notification, PushSubscription, Status
from tests.factories import at, make_family, make_note

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)
SECRET = "Texte secret de la note"


@pytest.fixture
def fam():
    return make_family()


@pytest.fixture
def push_ready(settings, tmp_path):
    settings.DATA_DIR = tmp_path
    settings.FRIDGE_PUSH_CONTACT = "famille@example.invalid"
    return tmp_path


def event(note, kind, actor=None, **kw):
    return Event.objects.create(note=note, kind=kind, actor=actor, at=NOW, **kw)


def users(*members):
    return {m.account for m in members}


def subscribe(member, endpoint="https://fcm.googleapis.com/1"):
    return PushSubscription.objects.create(account=member.account, endpoint=endpoint, p256dh="k", auth="a")


def test_recipients_table(fam):
    kid_note = make_note(fam.lea, fam.lea, fam.achats)
    parent_note = make_note(fam.lea, fam.papa, fam.achats)
    youngest_note = make_note(fam.theo, fam.papa, fam.achats)
    # posted
    assert notify.recipients(event(kid_note, EventKind.POSTED, fam.lea.account)) == users(fam.papa, fam.maman)
    assert notify.recipients(event(parent_note, EventKind.POSTED, fam.papa.account)) == users(fam.lea, fam.maman)
    assert notify.recipients(event(youngest_note, EventKind.POSTED, fam.papa.account)) == users(fam.maman)
    # answered
    assert notify.recipients(
        event(kid_note, EventKind.ANSWERED, fam.papa.account, status=Status.FAIT)
    ) == users(fam.lea)
    assert notify.recipients(
        event(parent_note, EventKind.ANSWERED, fam.lea.account, status=Status.FAIT)
    ) == users(fam.papa, fam.maman)
    # echu, warning
    assert notify.recipients(event(kid_note, EventKind.ECHU)) == users(fam.lea, fam.papa, fam.maman)
    assert notify.recipients(event(youngest_note, EventKind.ECHU)) == users(fam.papa, fam.maman)
    assert notify.recipients(event(kid_note, EventKind.WARNING_SENT)) == users(fam.papa, fam.maman)
    assert notify.recipients(event(parent_note, EventKind.WARNING_SENT)) == users(fam.lea)
    assert notify.recipients(event(youngest_note, EventKind.WARNING_SENT)) == users(fam.papa, fam.maman)
    # edited, withdrawn
    assert notify.recipients(event(kid_note, EventKind.EDITED, fam.lea.account)) == set()
    assert notify.recipients(event(kid_note, EventKind.WITHDRAWN, fam.lea.account)) == set()


def test_actor_never_a_recipient(fam):
    note = make_note(fam.lea, fam.papa, fam.achats)
    assert fam.papa.account not in notify.recipients(event(note, EventKind.ECHU, fam.papa.account))


def test_inactive_accounts_skipped(fam):
    fam.maman.account.is_active = False
    fam.maman.account.save()
    fam.lea.account.is_active = False
    fam.lea.account.save()
    note = make_note(fam.lea, fam.papa, fam.achats)
    assert notify.recipients(event(note, EventKind.ECHU)) == users(fam.papa)


def test_private_note_never_reaches_sibling(fam):
    for maker in (fam.lea, fam.papa):
        note = make_note(fam.lea, maker, fam.achats, private=True)
        for kind in EventKind.values:
            for actor in (fam.lea.account, fam.papa.account, None):
                got = notify.recipients(event(note, kind, actor, status=Status.FAIT))
                assert fam.zoe.account not in got and fam.ines.account not in got


def test_titles(fam):
    kid_note = make_note(fam.lea, fam.lea, fam.achats)
    parent_note = make_note(fam.lea, fam.papa, fam.achats)
    papa = fam.papa.account
    assert notify.push_title(event(kid_note, EventKind.POSTED, fam.lea.account), papa) == "Nouvelle note de Léa"
    posted = event(parent_note, EventKind.POSTED, papa)
    assert notify.push_title(posted, fam.lea.account) == "Nouvelle note de Papa pour toi"
    assert notify.push_title(posted, fam.maman.account) == "Nouvelle note de Papa pour Léa"
    answered = event(kid_note, EventKind.ANSWERED, papa, status=Status.REFUSE)
    assert notify.push_title(answered, fam.lea.account) == "Papa a répondu : Refusé"
    assert notify.push_title(event(kid_note, EventKind.ECHU), papa) == "Note échue : Léa"
    assert notify.push_title(event(kid_note, EventKind.WARNING_SENT), papa) == "Échéance demain : note de Léa"


def test_title_without_member_falls_back(fam):
    from django.contrib.auth import get_user_model

    stray = get_user_model().objects.create_user(username="stray", password="Abcdef1!")
    note = make_note(fam.lea, stray, fam.achats)
    ev = event(note, EventKind.ANSWERED, stray, status=Status.FAIT)
    assert notify.push_title(ev, fam.lea.account) == "Quelqu'un a répondu : Fait"
    posted = event(note, EventKind.POSTED, stray)
    assert notify.push_title(posted, fam.papa.account) == "Nouvelle note de Léa"


def test_send_all_survives_a_failing_user(fam, push_ready, django_capture_on_commit_callbacks, caplog):
    subscribe(fam.maman)
    note = make_note(fam.lea, fam.lea, fam.achats)
    ev = event(note, EventKind.POSTED, fam.lea.account)
    real = notify._send_push

    def flaky(user, title, url):
        if user == fam.papa.account:
            raise RuntimeError("db locked")
        return real(user, title, url)

    with mock.patch("board.notify._send_push", side_effect=flaky), mock.patch("board.notify.webpush") as wp:
        with caplog.at_level(logging.WARNING, logger="board.notify"):
            with django_capture_on_commit_callbacks(execute=True):
                notify.on_event(ev)
    assert wp.call_count == 1  # Maman still pushed
    assert any("db locked" in r.getMessage() for r in caplog.records)


def test_subscription_query_failure_never_raises(fam, push_ready, caplog):
    subscribe(fam.papa)
    user = mock.Mock(pk=1)
    user.push_subscriptions.all.side_effect = RuntimeError("query failed")
    with caplog.at_level(logging.WARNING, logger="board.notify"):
        notify.send_push(user, "t", "/u")
    assert any("query failed" in r.getMessage() for r in caplog.records)


def test_delete_failure_never_raises(fam, push_ready, caplog):
    sub = subscribe(fam.papa)
    with mock.patch("board.notify.webpush", side_effect=WebPushException("x", response=mock.Mock(status_code=410))):
        with mock.patch("board.models.PushSubscription.delete", side_effect=RuntimeError("delete failed")):
            with caplog.at_level(logging.WARNING, logger="board.notify"):
                notify.send_push(fam.papa.account, "t", "/u")
    assert PushSubscription.objects.filter(pk=sub.pk).exists()
    assert any("delete failed" in r.getMessage() for r in caplog.records)


def test_on_event_creates_notifications_and_pushes_after_commit(
    fam, push_ready, django_capture_on_commit_callbacks
):
    subscribe(fam.papa)
    note = make_note(fam.lea, fam.lea, fam.achats, text=SECRET)
    ev = event(note, EventKind.POSTED, fam.lea.account)
    with mock.patch("board.notify.webpush") as wp:
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            notify.on_event(ev)
            assert wp.call_count == 0  # nothing before commit
        assert len(callbacks) == 1
    assert set(Notification.objects.filter(event=ev).values_list("recipient", flat=True)) == {
        fam.papa.account.pk, fam.maman.account.pk,
    }
    assert wp.call_count == 1
    kwargs = wp.call_args.kwargs
    assert json.loads(kwargs["data"]) == {"title": "Nouvelle note de Léa", "url": f"/notes/{note.public_id}/"}
    assert kwargs["vapid_private_key"] == str(push_ready / "vapid_private.pem")
    assert kwargs["vapid_claims"] == {"sub": "mailto:famille@example.invalid"}
    assert kwargs["ttl"] == 86400
    assert kwargs["subscription_info"] == {
        "endpoint": "https://fcm.googleapis.com/1", "keys": {"p256dh": "k", "auth": "a"},
    }


def test_push_payload_has_no_note_text(fam, push_ready, django_capture_on_commit_callbacks):
    subscribe(fam.papa)
    subscribe(fam.lea, "https://fcm.googleapis.com/2")
    with mock.patch("board.notify.webpush") as wp:
        with django_capture_on_commit_callbacks(execute=True):
            n = post_note(fam.lea.account, recipient=fam.lea, text=SECRET, category=fam.achats,
                           private=False, deadline=None, now=NOW)
            answer_note(fam.papa.account, n, status=Status.FAIT, comment=SECRET, now=NOW)
            withdraw_note(fam.lea.account, n, now=NOW)
    assert wp.call_count >= 2
    for call in wp.call_args_list:
        assert SECRET not in call.kwargs["data"]


def test_action_pushes_only_after_commit(fam, push_ready, django_capture_on_commit_callbacks):
    subscribe(fam.papa)
    with mock.patch("board.notify.webpush") as wp:
        with django_capture_on_commit_callbacks(execute=False) as callbacks:
            post_note(fam.lea.account, recipient=fam.lea, text="x", category=fam.achats,
                      private=False, deadline=None, now=NOW)
        assert wp.call_count == 0
        for cb in callbacks:
            cb()
        assert wp.call_count == 1


def test_gone_subscription_deleted(fam, push_ready, django_capture_on_commit_callbacks, caplog):
    sub_gone = subscribe(fam.papa, "https://fcm.googleapis.com/gone")
    sub_500 = subscribe(fam.maman, "https://fcm.googleapis.com/500")
    note = make_note(fam.lea, fam.lea, fam.achats)
    ev = event(note, EventKind.POSTED, fam.lea.account)

    def fake(subscription_info, **kw):
        if subscription_info["endpoint"].endswith("gone"):
            raise WebPushException("gone", response=mock.Mock(status_code=410))
        raise WebPushException("boom", response=mock.Mock(status_code=500))

    with mock.patch("board.notify.webpush", side_effect=fake):
        with caplog.at_level(logging.WARNING, logger="board.notify"):
            with django_capture_on_commit_callbacks(execute=True):
                notify.on_event(ev)
    assert not PushSubscription.objects.filter(pk=sub_gone.pk).exists()
    assert PushSubscription.objects.filter(pk=sub_500.pk).exists()
    assert Notification.objects.filter(event=ev).count() == 2
    assert any(r.name == "board.notify" and r.levelno == logging.WARNING for r in caplog.records)


def test_404_deletes_too(fam, push_ready):
    sub = subscribe(fam.papa)
    with mock.patch("board.notify.webpush", side_effect=WebPushException("x", response=mock.Mock(status_code=404))):
        notify.send_push(fam.papa.account, "t", "/u")
    assert not PushSubscription.objects.filter(pk=sub.pk).exists()


def test_connection_error_swallowed_and_logged(fam, push_ready, caplog):
    sub = subscribe(fam.papa)
    with mock.patch("board.notify.webpush", side_effect=requests.ConnectionError("down")):
        with caplog.at_level(logging.WARNING, logger="board.notify"):
            notify.send_push(fam.papa.account, "t", "/u")
    assert PushSubscription.objects.filter(pk=sub.pk).exists()
    assert caplog.records


def test_missing_key_file_swallowed(fam, push_ready, caplog):
    subscribe(fam.papa)
    with mock.patch("board.notify.webpush", side_effect=FileNotFoundError("vapid_private.pem")):
        with caplog.at_level(logging.WARNING, logger="board.notify"):
            notify.send_push(fam.papa.account, "t", "/u")
    assert any("vapid_private.pem" in r.getMessage() for r in caplog.records)


def test_no_contact_skips_sending_with_warning(fam, push_ready, settings, caplog):
    settings.FRIDGE_PUSH_CONTACT = ""
    subscribe(fam.papa)
    subscribe(fam.papa, "https://fcm.googleapis.com/2")
    with mock.patch("board.notify.webpush") as wp:
        with caplog.at_level(logging.WARNING, logger="board.notify"):
            notify.send_push(fam.papa.account, "t", "/u")
    assert wp.call_count == 0
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_unread_count(fam):
    note = make_note(fam.lea, fam.lea, fam.achats)
    ev = event(note, EventKind.POSTED, fam.lea.account)
    notify.on_event(ev)
    assert notify.unread_count(fam.papa.account) == 1
    Notification.objects.filter(recipient=fam.papa.account).update(read_at=NOW)
    assert notify.unread_count(fam.papa.account) == 0
    assert notify.unread_count(fam.lea.account) == 0


@pytest.mark.parametrize(
    "endpoint",
    ["http://fcm.googleapis.com/1", "https://192.168.1.5/x", "https://evil.example/x", "https:///x", "https://fcm.googleapis.com.evil.example/x"],
)
def test_send_push_skips_bad_stored_endpoint(fam, push_ready, caplog, endpoint):
    subscribe(fam.papa, endpoint)
    with mock.patch("board.notify.webpush") as wp:
        with caplog.at_level(logging.WARNING, logger="board.notify"):
            notify.send_push(fam.papa.account, "t", "/u")
    assert wp.call_count == 0
    assert any("endpoint" in r.getMessage() for r in caplog.records)


def test_send_push_still_sends_to_good_endpoint_beside_bad(fam, push_ready):
    subscribe(fam.papa, "http://internal.lan/x")
    subscribe(fam.papa, "https://web.push.apple.com/abc")
    with mock.patch("board.notify.webpush") as wp:
        notify.send_push(fam.papa.account, "t", "/u")
    assert wp.call_count == 1


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://10.0.0.1\\@fcm.googleapis.com/x",
        "https://evil.example\\.notify.windows.com/x",
        "https://evil.example:8443\\@web.push.apple.com/",
        "https://user:pw@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:443/x",
        "https://fcm.googleapis.com:bad/x",
        "https://fcm.googleapis.com@evil.example/x",
        "http://fcm.googleapis.com/x",
        "https://evil.example/x",
    ],
)
def test_valid_endpoint_rejects_bypasses(endpoint):
    assert notify.valid_endpoint(endpoint) is False


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/abc",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
    ],
)
def test_valid_endpoint_accepts_push_hosts(endpoint):
    assert notify.valid_endpoint(endpoint) is True


def test_webpush_gets_a_timeout(fam, push_ready):
    subscribe(fam.papa)
    with mock.patch("board.notify.webpush") as wp:
        notify.send_push(fam.papa.account, "t", "/u")
    assert wp.call_args.kwargs["timeout"] == 10
