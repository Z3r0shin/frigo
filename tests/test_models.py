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
    return Note.objects.create(kid=lea, made_by=papa.account, text="Ranger", category=category)


def test_note_defaults(note):
    assert note.status == Status.NOUVEAU
    assert note.withdrawn_at is None
    assert note.first_answered_at is None
    assert isinstance(note.public_id, uuid.UUID)
    assert note.made_by_parent is True


def test_note_made_by_kid(lea, category):
    n = Note.objects.create(kid=lea, made_by=lea.account, text="Salut", category=category)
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


def test_note_kid_must_be_kid_role(papa, category):
    n = Note(kid=papa, made_by=papa.account, text="x", category=category)
    with pytest.raises(ValidationError) as exc:
        n.full_clean()
    assert "kid" in exc.value.message_dict


def test_note_kid_kid_role_is_valid(note):
    note.full_clean()


def test_event_defaults(note, papa):
    e = Event.objects.create(note=note, kind=EventKind.POSTED, actor=papa.account)
    assert e.status == ""
    assert e.comment == ""
    assert e.data == {}
    assert isinstance(e.public_id, uuid.UUID)
    assert e.at is not None


def test_notification_cascades_and_public_id(note, lea, papa):
    e = Event.objects.create(note=note, kind=EventKind.POSTED, actor=papa.account)
    n = Notification.objects.create(recipient=lea.account, event=e)
    assert n.read_at is None
    assert isinstance(n.public_id, uuid.UUID)
    pk = n.pk
    Notification.objects.filter(pk=pk).delete()
    n = Notification.objects.create(recipient=lea.account, event=e)
    # Notifications belong to the account: deleting a bare account removes them.
    other = User.objects.create_user("tmp", password="x")
    n2 = Notification.objects.create(recipient=other, event=e)
    other.delete()
    assert not Notification.objects.filter(pk=n2.pk).exists()


def test_push_subscription_unique_endpoint(lea):
    PushSubscription.objects.create(account=lea.account, endpoint="https://p/1", p256dh="a", auth="b")
    from django.db import IntegrityError, transaction
    with pytest.raises(IntegrityError), transaction.atomic():
        PushSubscription.objects.create(account=lea.account, endpoint="https://p/1", p256dh="a", auth="b")
