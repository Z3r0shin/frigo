from datetime import date, timedelta

import pytest
from axes.models import AccessAttempt
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from board.models import BoardSettings, Category, Event, EventKind, Notification, PushSubscription, Status
from tests.factories import PASSWORD, make_family, make_note

pytestmark = pytest.mark.django_db

API = "/api/v1/"
TOMORROW = (timezone.localdate() + timedelta(days=1)).isoformat()
SUB = {"endpoint": "https://fcm.googleapis.com/abc", "keys": {"p256dh": "P256", "auth": "AUTH"}}


@pytest.fixture
def fam():
    return make_family()


def as_user(member):
    client = APIClient()
    client.force_authenticate(member.account)
    return client


def note_url(note, tail=""):
    return f"{API}notes/{note.public_id}/{tail}"


def post_note_json(client, fam, **extra):
    data = {"recipient": fam.lea.pk, "text": "Ranger ta chambre", "category": fam.achats.pk, **extra}
    return client.post(f"{API}notes/", data, format="json")


# ---------------------------------------------------------------- authentication


ALL_ENDPOINTS = [
    ("get", "notes/"),
    ("post", "notes/"),
    ("get", "notes/00000000-0000-4000-8000-000000000000/"),
    ("patch", "notes/00000000-0000-4000-8000-000000000000/"),
    ("post", "notes/00000000-0000-4000-8000-000000000000/retirer/"),
    ("post", "notes/00000000-0000-4000-8000-000000000000/repondre/"),
    ("get", "notifications/"),
    ("get", "notifications/compte/"),
    ("post", "notifications/00000000-0000-4000-8000-000000000000/lu/"),
    ("get", "push/cle/"),
    ("post", "push/abonner/"),
    ("post", "compte/mot-de-passe/"),
    ("get", "categories/"),
    ("post", "categories/"),
    ("patch", "categories/1/"),
    ("get", "reglages/"),
    ("patch", "reglages/"),
    ("post", "jetons/1/"),
    ("delete", "jetons/1/"),
    ("post", "deblocage/lea/"),
]


@pytest.mark.parametrize("method,path", ALL_ENDPOINTS)
def test_every_endpoint_answers_401_without_credentials(method, path):
    assert getattr(APIClient(), method)(API + path, {}, format="json").status_code == 401


@pytest.mark.parametrize("method,path", ALL_ENDPOINTS)
def test_every_endpoint_answers_401_with_a_wrong_token(method, path):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Token " + "0" * 40)
    assert getattr(client, method)(API + path, {}, format="json").status_code == 401


def test_token_auth_works_and_revoked_token_stops(fam):
    token = Token.objects.create(user=fam.lea.account)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    assert client.get(f"{API}notifications/compte/").status_code == 200
    parent = as_user(fam.papa)
    assert parent.delete(f"{API}jetons/{fam.lea.account.pk}/").status_code == 204
    assert client.get(f"{API}notifications/compte/").status_code == 401


def test_session_clients_need_csrf_but_token_clients_do_not(fam):
    session = APIClient(enforce_csrf_checks=True)
    session.force_login(fam.lea.account)
    assert post_note_json(session, fam).status_code == 403
    assert not session.get(f"{API}notes/").status_code == 401
    token = Token.objects.create(user=fam.lea.account)
    by_token = APIClient(enforce_csrf_checks=True)
    by_token.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    assert post_note_json(by_token, fam).status_code == 201


# ---------------------------------------------------------------- notes


def test_kid_posts_and_json_never_shows_database_ids(fam):
    response = post_note_json(as_user(fam.lea), fam, deadline=TOMORROW)
    assert response.status_code == 201
    body = response.json()
    note = fam.lea.notes.get()
    assert body["id"] == str(note.public_id)
    assert body["recipient"] == {"id": fam.lea.pk, "name": "Léa"}
    assert body["made_by"] == {"name": "Léa", "is_parent": False}
    assert body["text"] == "Ranger ta chambre"
    assert body["category"]["name"] == "Achats"
    assert (body["private"], body["deadline"], body["status"]) == (False, TOMORROW, "nouveau")
    assert body["history"][0]["kind"] == "posted" and body["history"][0]["who"] == "Léa"
    assert "pk" not in body and body["id"] != str(note.pk)


def test_kid_without_kid_field_posts_for_self(fam):
    response = as_user(fam.lea).post(
        f"{API}notes/", {"text": "Salut", "category": fam.achats.pk}, format="json"
    )
    assert response.status_code == 201 and response.json()["recipient"]["name"] == "Léa"


def test_parent_posts_for_a_kid_and_needs_a_kid(fam):
    parent = as_user(fam.papa)
    body = post_note_json(parent, fam, recipient=fam.theo.pk).json()
    assert body["recipient"]["name"] == "Théo" and body["made_by"] == {"name": "Papa", "is_parent": True}
    missing = parent.post(f"{API}notes/", {"text": "x", "category": fam.achats.pk}, format="json")
    assert missing.status_code == 400 and "detail" in missing.json()


def test_post_rejects_bad_input_with_french_detail(fam):
    response = as_user(fam.papa).post(f"{API}notes/", {"recipient": fam.lea.pk, "category": fam.achats.pk}, format="json")
    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str) and response.json()["detail"]


def test_list_views_and_filters(fam):
    mine = make_note(fam.lea, fam.lea, fam.achats, text="a")
    other = make_note(fam.zoe, fam.papa, fam.ecole, text="b", status=Status.FAIT)
    client = as_user(fam.papa)
    ids = lambda r: {n["id"] for n in r.json()}  # noqa: E731
    assert ids(client.get(f"{API}notes/")) == {str(mine.public_id), str(other.public_id)}
    assert ids(client.get(f"{API}notes/", {"personne": fam.zoe.pk})) == {str(other.public_id)}
    assert ids(client.get(f"{API}notes/", {"statut": "fait"})) == {str(other.public_id)}
    assert ids(client.get(f"{API}notes/", {"categorie": fam.achats.pk})) == {str(mine.public_id)}
    assert ids(client.get(f"{API}notes/", {"statut": "n'importe quoi"})) == {str(mine.public_id), str(other.public_id)}
    assert ids(client.get(f"{API}notes/", {"vue": "en_attente"})) == {str(mine.public_id)}
    assert ids(client.get(f"{API}notes/", {"vue": "recents"})) == {str(other.public_id)}


def test_zoe_never_sees_leas_private_note_anywhere(fam):
    secret = make_note(fam.lea, fam.lea, fam.achats, private=True)
    zoe = as_user(fam.zoe)
    assert zoe.get(note_url(secret)).status_code == 404
    assert zoe.patch(note_url(secret), {"text": "x"}, format="json").status_code == 404
    assert zoe.post(note_url(secret, "retirer/")).status_code == 404
    assert zoe.post(note_url(secret, "repondre/"), {"status": "fait"}, format="json").status_code == 404
    for params in ({}, {"vue": "recents"}, {"vue": "en_attente"}, {"personne": fam.lea.pk}):
        assert zoe.get(f"{API}notes/", params).json() == []
    # unknown and malformed ids look the same as hidden ones
    assert zoe.get(f"{API}notes/00000000-0000-4000-8000-000000000000/").status_code == 404
    assert as_user(fam.lea).get(note_url(secret)).status_code == 200
    assert as_user(fam.papa).get(note_url(secret)).status_code == 200


def test_lea_answers_papas_note_through_the_api(fam):
    note = make_note(fam.lea, fam.papa, fam.ecole, text="Ta chambre")
    response = as_user(fam.lea).post(
        note_url(note, "repondre/"), {"status": "accepte", "comment": "Demain"}, format="json"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "accepte"
    newest = body["history"][0]
    assert (newest["kind"], newest["status"], newest["comment"], newest["who"]) == ("answered", "accepte", "Demain", "Léa")
    assert newest["at"][-6] in "+-" and "T" in newest["at"]  # ISO 8601 with offset
    note.refresh_from_db()
    assert note.status == "accepte" and note.first_answered_at is not None


def test_history_is_newest_first_and_system_events_are_babillard(fam):
    note = make_note(fam.lea, fam.papa, fam.ecole)
    now = timezone.now()
    Event.objects.create(note=note, kind=EventKind.POSTED, actor=fam.papa.account, at=now - timedelta(hours=2))
    Event.objects.create(note=note, kind=EventKind.ECHU, actor=None, at=now - timedelta(hours=1))
    history = as_user(fam.lea).get(note_url(note)).json()["history"]
    assert [h["kind"] for h in history] == ["echu", "posted"]
    assert [h["who"] for h in history] == ["Babillard", "Papa"]


def test_flags_tell_the_client_what_it_may_do(fam):
    note = make_note(fam.lea, fam.lea, fam.achats)
    assert {k: as_user(fam.lea).get(note_url(note)).json()[k] for k in ("can_edit", "can_withdraw", "can_answer")} == {
        "can_edit": True, "can_withdraw": True, "can_answer": False}
    assert as_user(fam.papa).get(note_url(note)).json()["can_answer"] is True


def test_patch_edits_a_note(fam):
    note = make_note(fam.lea, fam.lea, fam.achats, text="avant")
    response = as_user(fam.lea).patch(
        note_url(note), {"text": "après", "category": fam.ecole.pk, "deadline": TOMORROW, "private": True}, format="json"
    )
    assert response.status_code == 200
    note.refresh_from_db()
    assert (note.text, note.category, note.private, note.deadline) == (
        "après", fam.ecole, True, date.fromisoformat(TOMORROW))
    assert response.json()["history"][0]["kind"] == "edited"
    partial = as_user(fam.lea).patch(note_url(note), {"text": "encore"}, format="json")
    note.refresh_from_db()
    assert partial.status_code == 200 and note.text == "encore" and note.category == fam.ecole and note.private


def test_patch_clears_the_deadline(fam):
    note = make_note(fam.lea, fam.lea, fam.achats, deadline=date.fromisoformat(TOMORROW))
    assert as_user(fam.lea).patch(note_url(note), {"deadline": None}, format="json").status_code == 200
    note.refresh_from_db()
    assert note.deadline is None


def test_withdraw(fam):
    note = make_note(fam.lea, fam.lea, fam.achats)
    response = as_user(fam.lea).post(note_url(note, "retirer/"))
    assert response.status_code == 200 and response.json()["withdrawn"] is True
    note.refresh_from_db()
    assert note.withdrawn_at is not None


# The API refuses what the pages refuse (Task 3's cases, one each).


def test_kid_cannot_post_for_a_sibling(fam):
    assert post_note_json(as_user(fam.lea), fam, recipient=fam.zoe.pk).status_code == 403
    assert not Event.objects.exists()


def test_deadline_today_is_refused(fam):
    response = post_note_json(as_user(fam.papa), fam, deadline=timezone.localdate().isoformat())
    assert response.status_code == 403 and response.json() == {"detail": "L'échéance doit être demain ou plus tard."}


def test_retired_category_refused_for_a_new_note(fam):
    Category.objects.filter(pk=fam.achats.pk).update(active=False)
    assert post_note_json(as_user(fam.papa), fam).status_code == 403


def test_account_without_member_refused(fam):
    stray = get_user_model().objects.create_user(username="stray", password=PASSWORD)
    client = APIClient()
    client.force_authenticate(stray)
    assert client.post(f"{API}notes/", {"text": "x", "category": fam.achats.pk}, format="json").status_code == 403
    assert client.get(f"{API}notes/").json() == []


def test_edit_refused_after_an_answer(fam):
    note = make_note(fam.lea, fam.lea, fam.achats)
    assert as_user(fam.papa).post(note_url(note, "repondre/"), {"status": "fait"}, format="json").status_code == 200
    response = as_user(fam.lea).patch(note_url(note), {"text": "trop tard"}, format="json")
    assert response.status_code == 403 and response.json()["detail"] == "Cette note a déjà reçu une réponse."


def test_parent_cannot_edit_or_withdraw_a_kids_note(fam):
    note = make_note(fam.lea, fam.lea, fam.achats)
    assert as_user(fam.maman).patch(note_url(note), {"text": "x"}, format="json").status_code == 403
    assert as_user(fam.maman).post(note_url(note, "retirer/")).status_code == 403


def test_sibling_cannot_withdraw_a_visible_note(fam):
    note = make_note(fam.lea, fam.lea, fam.achats)
    assert as_user(fam.zoe).post(note_url(note, "retirer/")).status_code == 403


def test_withdraw_twice_refused(fam):
    note = make_note(fam.lea, fam.lea, fam.achats)
    client = as_user(fam.lea)
    assert client.post(note_url(note, "retirer/")).status_code == 200
    assert client.post(note_url(note, "retirer/")).status_code == 403


def test_answer_by_the_wrong_side_refused(fam):
    note = make_note(fam.lea, fam.papa, fam.ecole)
    assert as_user(fam.maman).post(note_url(note, "repondre/"), {"status": "fait"}, format="json").status_code == 403
    assert as_user(fam.zoe).post(note_url(note, "repondre/"), {"status": "fait"}, format="json").status_code == 403


@pytest.mark.parametrize("body", [{"status": "nouveau"}, {"status": "echu"}, {}, {"status": "fait", "comment": "x" * 1001}])
def test_invalid_answer_refused(fam, body):
    note = make_note(fam.lea, fam.papa, fam.ecole)
    response = as_user(fam.lea).post(note_url(note, "repondre/"), body, format="json")
    assert response.status_code == 403 and response.json() == {"detail": "Réponse invalide."}


def test_answer_to_a_withdrawn_note_refused(fam):
    note = make_note(fam.lea, fam.papa, fam.ecole, withdrawn_at=timezone.now())
    assert as_user(fam.lea).post(note_url(note, "repondre/"), {"status": "fait"}, format="json").status_code == 403


# ---------------------------------------------------------------- bell


def test_bell_list_count_and_read(fam):
    post_note_json(as_user(fam.papa), fam)
    lea = as_user(fam.lea)
    assert lea.get(f"{API}notifications/compte/").json() == {"unread": 1}
    items = lea.get(f"{API}notifications/").json()["results"]
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "Nouvelle note de Papa pour toi" and item["read"] is False
    assert item["note"] == str(fam.lea.notes.get().public_id)
    assert "Ranger" not in str(item)
    assert lea.post(f"{API}notifications/{item['id']}/lu/").status_code == 200
    assert lea.get(f"{API}notifications/compte/").json() == {"unread": 0}
    assert lea.get(f"{API}notifications/").json()["results"][0]["read"] is True


def test_bell_hides_notifications_of_hidden_notes_and_lu_is_404_but_marks_read(fam):
    note = make_note(fam.lea, fam.lea, fam.achats, private=True)
    event = Event.objects.create(note=note, kind=EventKind.POSTED, actor=fam.lea.account)
    notification = Notification.objects.create(recipient=fam.zoe.account, event=event)
    zoe = as_user(fam.zoe)
    assert zoe.get(f"{API}notifications/").json()["results"] == []
    assert zoe.get(f"{API}notifications/compte/").json() == {"unread": 0}
    assert zoe.post(f"{API}notifications/{notification.public_id}/lu/").status_code == 404
    notification.refresh_from_db()
    assert notification.read_at is not None


def test_bell_lu_is_for_the_recipient_only(fam):
    post_note_json(as_user(fam.papa), fam)
    notification = Notification.objects.get(recipient=fam.lea.account)
    assert as_user(fam.zoe).post(f"{API}notifications/{notification.public_id}/lu/").status_code == 404


def test_bell_is_paged(fam):
    note = make_note(fam.lea, fam.papa, fam.ecole)
    for _ in range(55):
        event = Event.objects.create(note=note, kind=EventKind.POSTED, actor=fam.papa.account)
        Notification.objects.create(recipient=fam.lea.account, event=event)
    lea = as_user(fam.lea)
    first = lea.get(f"{API}notifications/").json()
    assert len(first["results"]) == 50 and first["page"] == 1 and first["num_pages"] == 2
    assert len(lea.get(f"{API}notifications/", {"page": 2}).json()["results"]) == 5


# ---------------------------------------------------------------- push


def test_push_key_and_subscribe(fam, settings, tmp_path):
    (tmp_path / "vapid_public.txt").write_text("PUBKEY\n")
    settings.DATA_DIR = tmp_path
    lea = as_user(fam.lea)
    assert lea.get(f"{API}push/cle/").json() == {"key": "PUBKEY"}
    assert lea.post(f"{API}push/abonner/", SUB, format="json").status_code == 200
    assert PushSubscription.objects.get().account == fam.lea.account
    zoe = as_user(fam.zoe)
    zoe.post(f"{API}push/abonner/", SUB, format="json")
    assert PushSubscription.objects.get().account == fam.zoe.account


def test_push_key_missing_gives_503(fam, settings, tmp_path):
    settings.DATA_DIR = tmp_path
    response = as_user(fam.lea).get(f"{API}push/cle/")
    assert response.status_code == 503 and "detail" in response.json()


@pytest.mark.parametrize("body", [{}, {"endpoint": "https://evil.example/x", "keys": {"p256dh": "a", "auth": "b"}},
                                  {"endpoint": SUB["endpoint"], "keys": {}}])
def test_push_subscribe_rejects_bad_bodies(fam, body):
    response = as_user(fam.lea).post(f"{API}push/abonner/", body, format="json")
    assert response.status_code == 400 and response.json() == {"detail": "Abonnement invalide."}
    assert not PushSubscription.objects.exists()


# ---------------------------------------------------------------- password


def test_password_change(fam):
    client = APIClient()
    client.force_login(fam.lea.account)
    response = client.post(f"{API}compte/mot-de-passe/", {"old": PASSWORD, "new": "Nouveau9?"}, format="json")
    assert response.status_code == 200
    fam.lea.account.refresh_from_db()
    assert fam.lea.account.check_password("Nouveau9?")
    assert client.get(f"{API}notifications/compte/").status_code == 200  # still signed in


@pytest.mark.parametrize("old,new,fragment", [
    (PASSWORD, "abcdef1!", "majuscule"),
    (PASSWORD, "Abc1!", "au minimum 8"),
    ("Mauvais1!", "Nouveau9?", "ancien"),
])
def test_password_change_refused_in_french(fam, old, new, fragment):
    response = as_user(fam.lea).post(f"{API}compte/mot-de-passe/", {"old": old, "new": new}, format="json")
    assert response.status_code == 400 and fragment in response.json()["detail"]
    fam.lea.account.refresh_from_db()
    assert fam.lea.account.check_password(PASSWORD)


def test_password_change_by_token_client(fam):
    token = Token.objects.create(user=fam.lea.account)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    assert client.post(f"{API}compte/mot-de-passe/", {"old": PASSWORD, "new": "Nouveau9?"}, format="json").status_code == 200


# ---------------------------------------------------------------- parents-only


PARENT_ONLY = [
    ("post", "categories/", {"name": "Sport"}),
    ("patch", "categories/{cat}/", {"name": "Sport"}),
    ("get", "reglages/", None),
    ("patch", "reglages/", {"recent_days": 3}),
    ("post", "jetons/{acc}/", {}),
    ("delete", "jetons/{acc}/", None),
    ("post", "deblocage/lea/", {}),
]


@pytest.mark.parametrize("who", ["lea", "stray"])
@pytest.mark.parametrize("method,path,body", PARENT_ONLY)
def test_non_parents_get_403_on_parent_endpoints(fam, who, method, path, body):
    if who == "lea":
        client = as_user(fam.lea)
    else:
        client = APIClient()
        client.force_authenticate(get_user_model().objects.create_user(username="stray", password=PASSWORD))
    url = API + path.format(cat=fam.achats.pk, acc=fam.zoe.account.pk)
    response = getattr(client, method)(url, body, format="json")
    assert response.status_code == 403
    assert response.json() == {"detail": "Cette page est réservée aux parents."}
    assert not Token.objects.exists() and Category.objects.count() == 3


def test_every_signed_in_account_reads_categories(fam):
    Category.objects.filter(pk=fam.ecole.pk).update(active=False)
    rows = as_user(fam.lea).get(f"{API}categories/").json()
    assert [(r["name"], r["active"]) for r in rows] == [("Achats", True), ("École", False), ("Activités", True)]
    assert set(rows[0]) == {"id", "name", "order", "active", "on_list"}


def test_categories_add_rename_reorder_retire(fam):
    papa = as_user(fam.papa)
    created = papa.post(f"{API}categories/", {"name": "Sport"}, format="json")
    assert created.status_code == 201 and created.json()["order"] == 4 and created.json()["active"] is True
    pk = created.json()["id"]
    assert papa.patch(f"{API}categories/{pk}/", {"name": "Sports", "order": 0}, format="json").status_code == 200
    assert papa.patch(f"{API}categories/{pk}/", {"active": False}, format="json").json()["active"] is False
    category = Category.objects.get(pk=pk)
    assert (category.name, category.order, category.active) == ("Sports", 0, False)
    assert papa.patch(f"{API}categories/{pk}/", {"active": True}, format="json").json()["active"] is True
    assert papa.delete(f"{API}categories/{pk}/").status_code == 405  # never deleted


def test_category_errors_in_french(fam):
    papa = as_user(fam.papa)
    duplicate = papa.post(f"{API}categories/", {"name": "achats"}, format="json")
    assert duplicate.status_code == 400 and duplicate.json()["detail"] == "Une catégorie de ce nom existe déjà."
    assert papa.post(f"{API}categories/", {"name": "  "}, format="json").status_code == 400
    assert papa.patch(f"{API}categories/{fam.achats.pk}/", {"name": "École"}, format="json").status_code == 400
    assert papa.patch(f"{API}categories/{fam.achats.pk}/", {"name": "Achats"}, format="json").status_code == 200
    assert papa.patch(f"{API}categories/99999/", {"name": "x"}, format="json").status_code == 404


def test_settings_read_and_write(fam):
    papa = as_user(fam.papa)
    body = papa.get(f"{API}reglages/").json()
    assert (body["recent_days"], body["warning_hour"]) == (7, 19)
    assert {m["name"] for m in body["members"]} == {"Papa", "Maman", "Léa", "Zoé", "Inès"}
    assert papa.patch(f"{API}reglages/", {"warning_hour": 20}, format="json").status_code == 200
    saved = BoardSettings.get()
    assert (saved.recent_days, saved.warning_hour) == (7, 20)


@pytest.mark.parametrize("body,message", [
    ({"warning_hour": 25}, "L'heure doit être entre 0 et 23."),
    ({"recent_days": 0}, "Le nombre de jours doit être de 1 ou plus."),
    ({"recent_days": "abc"}, "Valeur invalide."),
])
def test_settings_refused_in_french(fam, body, message):
    response = as_user(fam.papa).patch(f"{API}reglages/", body, format="json")
    assert response.status_code == 400 and response.json()["detail"] == message
    assert BoardSettings.get().warning_hour == 19


def test_tokens_create_replace_revoke(fam):
    papa, pk = as_user(fam.papa), fam.lea.account.pk
    first = papa.post(f"{API}jetons/{pk}/")
    assert first.status_code == 201 and first["Cache-Control"] == "no-store"
    key = first.json()["key"]
    assert Token.objects.get(user_id=pk).key == key
    second = papa.post(f"{API}jetons/{pk}/").json()["key"]
    assert second != key and Token.objects.filter(user_id=pk).count() == 1
    by_old = APIClient()
    by_old.credentials(HTTP_AUTHORIZATION=f"Token {key}")
    assert by_old.get(f"{API}notifications/compte/").status_code == 401
    assert papa.delete(f"{API}jetons/{pk}/").status_code == 204
    assert not Token.objects.exists()


def test_tokens_only_for_active_member_accounts(fam):
    stray = get_user_model().objects.create_user(username="stray", password=PASSWORD)
    fam.zoe.account.is_active = False
    fam.zoe.account.save()
    papa = as_user(fam.papa)
    assert papa.post(f"{API}jetons/{stray.pk}/").status_code == 404
    assert papa.post(f"{API}jetons/{fam.zoe.account.pk}/").status_code == 404
    assert papa.post(f"{API}jetons/99999/").status_code == 404
    assert not Token.objects.exists()
    # a token can still be revoked for a deactivated member account
    Token.objects.create(user=fam.zoe.account)
    assert papa.delete(f"{API}jetons/{fam.zoe.account.pk}/").status_code == 204
    assert not Token.objects.exists()
    assert papa.delete(f"{API}jetons/{stray.pk}/").status_code == 404


def test_unlock_only_currently_locked_usernames(fam):
    from django.test import Client
    from django.urls import reverse
    for _ in range(5):
        Client().post(reverse("login"), {"username": "léa", "password": "Mauvais1!"})
    papa = as_user(fam.papa)
    assert papa.get(f"{API}reglages/").json()["locked"] == ["léa"]
    assert papa.post(f"{API}deblocage/zoe/").status_code == 404
    assert papa.post(f"{API}deblocage/léa/").status_code == 200
    assert not AccessAttempt.objects.filter(username="léa").exists()
    assert Client().post(reverse("login"), {"username": "léa", "password": PASSWORD}).status_code == 302


# ---------------------------------------------------------------- hardening (fix round 1)


@pytest.fixture(autouse=True)
def _fresh_throttle_cache():
    from django.core.cache import cache
    cache.clear()
    yield
    cache.clear()


@pytest.mark.parametrize("method,path", [("post", "categories/"), ("patch", "categories/{cat}/"), ("patch", "reglages/"),
                                         ("post", "notes/"), ("post", "push/abonner/"), ("post", "compte/mot-de-passe/")])
@pytest.mark.parametrize("body", [[], "x", 5])
def test_non_object_json_body_is_400_not_500(fam, method, path, body):
    client = as_user(fam.papa)
    response = getattr(client, method)(API + path.format(cat=fam.achats.pk), body, format="json")
    assert response.status_code == 400 and response.json()["detail"] in ("Corps invalide.", "Abonnement invalide.")


def test_malformed_json_gets_french_detail(fam):
    response = as_user(fam.papa).post(f"{API}categories/", "{nope", content_type="application/json")
    assert response.status_code == 400 and response.json() == {"detail": "JSON invalide."}


def test_unknown_api_paths_are_json_404(fam):
    response = as_user(fam.papa).get(f"{API}rien/du/tout/")
    assert response.status_code == 404 and response.json() == {"detail": "Introuvable."}
    assert response["Content-Type"].startswith("application/json")
    missing = as_user(fam.papa).get(f"{API}notes/00000000-0000-4000-8000-000000000000/")
    assert missing.status_code == 404 and missing.json() == {"detail": "Introuvable."}


def test_html_accept_still_gets_json(fam):
    response = as_user(fam.papa).get(f"{API}categories/", HTTP_ACCEPT="text/html")
    assert response.status_code == 200 and response["Content-Type"].startswith("application/json")


def test_password_change_is_throttled_with_french_429(fam):
    client = as_user(fam.lea)
    for _ in range(5):
        assert client.post(f"{API}compte/mot-de-passe/", {"old": "Mauvais1!", "new": "Nouveau9?"}, format="json").status_code == 400
    response = client.post(f"{API}compte/mot-de-passe/", {"old": PASSWORD, "new": "Nouveau9?"}, format="json")
    assert response.status_code == 429 and "Trop de tentatives" in response.json()["detail"]
    fam.lea.account.refresh_from_db()
    assert fam.lea.account.check_password(PASSWORD)
    assert as_user(fam.zoe).post(f"{API}compte/mot-de-passe/", {"old": "Mauvais1!", "new": "Nouveau9?"}, format="json").status_code == 400


def test_patch_ignores_kid_status_and_made_by(fam):
    note = make_note(fam.lea, fam.lea, fam.achats, text="avant")
    response = as_user(fam.lea).patch(
        note_url(note),
        {"text": "après", "recipient": fam.zoe.pk, "status": "fait", "made_by": {"name": "Papa"}, "id": "x"},
        format="json",
    )
    assert response.status_code == 200
    note.refresh_from_db()
    assert (note.recipient, note.status, note.made_by, note.text) == (fam.lea, "nouveau", fam.lea.account, "après")


def test_patch_keeps_fields_changed_by_a_concurrent_edit(fam, monkeypatch):
    from board.visibility import get_visible_note
    note = make_note(fam.lea, fam.papa, fam.achats, text="avant")
    stale = get_visible_note(fam.papa.account, note.public_id)
    other = as_user(fam.papa).patch(note_url(note), {"category": fam.ecole.pk}, format="json")
    assert other.status_code == 200
    monkeypatch.setattr("board.api.views.get_visible_note", lambda user, public_id: stale)
    assert as_user(fam.papa).patch(note_url(note), {"text": "nouveau"}, format="json").status_code == 200
    note.refresh_from_db()
    assert (note.text, note.category) == ("nouveau", fam.ecole)


def test_kid_cannot_read_settings(fam):
    response = as_user(fam.lea).get(f"{API}reglages/")
    assert response.status_code == 403 and "members" not in response.json()
