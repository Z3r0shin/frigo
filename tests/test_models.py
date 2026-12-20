import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.utils import timezone

from board.models import (
    BoardSettings, Category, Event, EventKind, Member, Note, Notification,
    PushSubscription, Status, member_of,
)

User = get_user_model()


@pytest.fixture
def papa(db):
    user = User.objects.create_user("papa", password="x")
    return Member.objects.create(name="Papa", role="parent", account=user)


@pytest.fixture
def lea(db):
    user = User.objects.create_user("lea", password="x")
    return Member.objects.create(name="Léa", role="kid", account=user)


@pytest.fixture
def category(db):
    return Category.objects.create(name="Chambre", order=1)


@pytest.fixture
def note(lea, papa, category):
    return Note.objects.create(recipient=lea, made_by=papa.account, text="Ranger", category=category)


def test_note_defaults(note):
    assert note.status == Status.NOUVEAU
    assert note.withdrawn_at is None
    assert note.first_answered_at is None
    assert isinstance(note.public_id, uuid.UUID)
    assert note.made_by_parent is True


def test_note_made_by_kid(lea, category):
    n = Note.objects.create(recipient=lea, made_by=lea.account, text="Salut", category=category)
    assert n.made_by_parent is False


def test_status_labels():
    assert [(s.value, s.label) for s in Status] == [
        ("nouveau", "Nouveau"), ("accepte", "Accepté"), ("refuse", "Refusé"),
        ("fait", "Fait"), ("echu", "Échu"),
    ]


def test_board_settings_singleton_defaults(db):
    a = BoardSettings.get()
    b = BoardSettings.get()
    assert a.pk == b.pk == 1
    assert a.recent_days == 7
    assert a.warning_hour == 19
    assert BoardSettings.objects.count() == 1


def test_category_and_parent_delete_refused(note, category, papa):
    with pytest.raises(ProtectedError):
        category.delete()
    with pytest.raises(ProtectedError):
        papa.account.delete()
    category.active = False
    category.save()
    note.refresh_from_db()
    assert note.category.name == "Chambre"


def test_member_without_account(db):
    theo = Member.objects.create(name="Théo", role="kid")
    assert theo.account is None
    assert theo.is_parent is False


def test_member_role_sets_staff(papa, lea):
    papa.account.refresh_from_db()
    lea.account.refresh_from_db()
    assert papa.account.is_staff and papa.account.is_superuser
    assert not lea.account.is_staff and not lea.account.is_superuser
    # Changing the role updates the account.
    papa.role = "kid"
    papa.save()
    papa.account.refresh_from_db()
    assert not papa.account.is_staff and not papa.account.is_superuser


def test_member_of(papa):
    assert member_of(papa.account) == papa


def test_account_with_history_cannot_be_deleted(note, lea):
    Event.objects.create(note=note, kind=EventKind.ANSWERED, actor=lea.account,
                         status=Status.ACCEPTE)
    with pytest.raises(ProtectedError):
        lea.account.delete()
    lea.account.is_active = False
    lea.account.save()
    assert Event.objects.filter(note=note).count() == 1


def test_member_with_notes_cannot_be_deleted(note, lea):
    with pytest.raises(ProtectedError):
        lea.delete()


def test_note_may_be_for_a_parent(papa, category):
    # Since v.0.6 a note is for any member; who may post for whom is checked in post_note.
    n = Note(recipient=papa, made_by=papa.account, text="x", category=category)
    n.full_clean()
    assert n.for_parent


def test_note_kid_kid_role_is_valid(note):
    note.full_clean()


def test_event_defaults(note, papa):
    e = Event.objects.create(note=note, kind=EventKind.POSTED, actor=papa.account)
    assert e.status == ""
    assert e.comment == ""
    assert e.data == {}
    assert isinstance(e.public_id, uuid.UUID)
    assert e.at is not None


def test_notification_defaults(note, lea, papa):
    e = Event.objects.create(note=note, kind=EventKind.POSTED, actor=papa.account)
    n = Notification.objects.create(recipient=lea.account, event=e)
    assert n.read_at is None
    assert isinstance(n.public_id, uuid.UUID)


def test_notification_deleted_with_recipient(note, papa):
    e = Event.objects.create(note=note, kind=EventKind.POSTED, actor=papa.account)
    other = User.objects.create_user("tmp", password="x")
    n = Notification.objects.create(recipient=other, event=e)
    other.delete()
    assert not Notification.objects.filter(pk=n.pk).exists()


def test_notification_deleted_with_event(note, papa, lea):
    e = Event.objects.create(note=note, kind=EventKind.POSTED, actor=papa.account)
    n = Notification.objects.create(recipient=lea.account, event=e)
    e.delete()
    assert not Notification.objects.filter(pk=n.pk).exists()


def test_bare_actor_account_cannot_be_deleted(note):
    bare = User.objects.create_user("bare", password="x")
    Event.objects.create(note=note, kind=EventKind.ANSWERED, actor=bare)
    with pytest.raises(ProtectedError):
        bare.delete()


def test_bare_made_by_account_cannot_be_deleted(lea, category):
    bare = User.objects.create_user("bare2", password="x")
    Note.objects.create(recipient=lea, made_by=bare, text="x", category=category)
    with pytest.raises(ProtectedError):
        bare.delete()


def test_member_of_account_without_member(db):
    bare = User.objects.create_superuser("root", password="x")
    assert member_of(bare) is None


def test_made_by_parent_without_member(lea, category):
    bare = User.objects.create_superuser("root", password="x")
    n = Note.objects.create(recipient=lea, made_by=bare, text="x", category=category)
    assert n.made_by_parent is False


@pytest.mark.parametrize("field,value", [("recent_days", 0), ("warning_hour", 24)])
def test_board_settings_rejects_out_of_range(db, field, value):
    s = BoardSettings.get()
    setattr(s, field, value)
    with pytest.raises(ValidationError) as exc:
        s.full_clean()
    assert field in exc.value.message_dict


@pytest.mark.parametrize("field,value", [("recent_days", 1), ("warning_hour", 0), ("warning_hour", 23)])
def test_board_settings_accepts_range_edges(db, field, value):
    s = BoardSettings.get()
    setattr(s, field, value)
    s.full_clean()


def test_push_subscription_unique_endpoint(lea):
    PushSubscription.objects.create(account=lea.account, endpoint="https://p/1", p256dh="a", auth="b")
    from django.db import IntegrityError, transaction
    with pytest.raises(IntegrityError), transaction.atomic():
        PushSubscription.objects.create(account=lea.account, endpoint="https://p/1", p256dh="a", auth="b")
