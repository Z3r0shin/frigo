from datetime import timedelta
from html import unescape

import pytest
from axes.models import AccessAttempt
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token

from board.models import BoardSettings, Category, Member
from tests.factories import PASSWORD, make_family, make_note
from tests.test_auth import sign_in

pytestmark = pytest.mark.django_db

URL = "/reglages/"


@pytest.fixture
def family():
    return make_family()


@pytest.fixture
def parent(family):
    c = Client()
    c.force_login(family.papa.account)
    return c


def test_url_is_the_literal_path():
    assert reverse("reglages") == URL


ROUTES = [
    ("get", URL), ("post", URL),
    ("post", "/reglages/categories/"), ("post", "/reglages/categories/1/"),
    ("post", "/reglages/categories/1/actif/"),
    ("post", "/reglages/jetons/1/creer/"), ("post", "/reglages/jetons/1/revoquer/"),
    ("post", "/reglages/debloquer/"), ("post", "/reglages/couleurs/1/"),
]


@pytest.mark.parametrize("method,path", ROUTES)
@pytest.mark.parametrize("who", ["kid", "stray"])
def test_non_parents_get_french_403(family, who, method, path):
    client = Client()
    if who == "kid":
        client.force_login(family.lea.account)
    else:
        client.force_login(get_user_model().objects.create_user(username="stray", password=PASSWORD, is_staff=True))
    response = getattr(client, method)(path)
    assert response.status_code == 403
    assert "Action refusée" in response.content.decode()


def test_kid_cannot_touch_tokens(family):
    victim = family.zoe.account
    Token.objects.create(user=victim)
    before = list(Token.objects.values_list("user_id", "key"))
    kid = Client()
    kid.force_login(family.lea.account)
    assert kid.post(f"/reglages/jetons/{victim.pk}/revoquer/").status_code == 403
    assert kid.post(f"/reglages/jetons/{victim.pk}/creer/").status_code == 403
    assert kid.post(f"/reglages/jetons/{family.lea.account.pk}/creer/").status_code == 403
    assert list(Token.objects.values_list("user_id", "key")) == before


def test_inactive_account_not_listed_and_404(family, parent):
    acc = family.ines.account
    acc.is_active = False
    acc.save()
    assert "Inès" not in token_section(parent.get(URL))
    assert parent.post(f"/reglages/jetons/{acc.pk}/creer/").status_code == 404
    assert not Token.objects.exists()
    # a leftover token of a deactivated account can still be revoked
    Token.objects.create(user=acc)
    assert parent.post(f"/reglages/jetons/{acc.pk}/revoquer/").status_code == 302
    assert not Token.objects.exists()


def test_category_admin_forbids_delete(family):
    c = Client()
    c.force_login(family.papa.account)
    assert c.post(f"/admin/board/category/{family.ecole.pk}/delete/", {"post": "yes"}).status_code == 403
    assert Category.objects.filter(pk=family.ecole.pk).exists()


def test_anonymous_is_sent_to_login():
    response = Client().get(URL)
    assert response.status_code == 302 and "/connexion/" in response["Location"]


def test_parent_sees_page(parent):
    response = parent.get(URL)
    assert response.status_code == 200
    html = response.content.decode()
    for text in ("Catégories", "Réglages du babillard", "Jetons d'accès", "Comptes verrouillés"):
        assert text in html


def test_csrf_enforced(family):
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(family.papa.account)
    assert strict.post(URL, {"recent_days": 3, "warning_hour": 18}).status_code == 403
    assert BoardSettings.get().recent_days == 7


def test_retired_category_leaves_form_but_old_cards_keep_name(family, parent):
    note = make_note(family.lea, family.papa, family.ecole, text="Devoirs")
    response = parent.post(f"/reglages/categories/{family.ecole.pk}/actif/", {"active": ""})
    assert response.status_code == 302
    family.ecole.refresh_from_db()
    assert family.ecole.active is False
    form_html = parent.get(reverse("note-new")).content.decode()
    assert "École" not in form_html and "Achats" in form_html
    assert "École" in parent.get(reverse("note", args=[note.public_id])).content.decode()
    assert "École" in parent.get(reverse("board")).content.decode()
    # and it can come back
    parent.post(f"/reglages/categories/{family.ecole.pk}/actif/", {"active": "1"})
    family.ecole.refresh_from_db()
    assert family.ecole.active is True


def test_categories_add_rename_reorder_never_delete(family, parent):
    assert parent.post("/reglages/categories/", {"name": "Maison"}).status_code == 302
    maison = Category.objects.get(name="Maison")
    assert maison.active
    parent.post(f"/reglages/categories/{maison.pk}/", {"name": "La maison", "order": 0})
    maison.refresh_from_db()
    assert maison.name == "La maison" and maison.order == 0
    assert list(Category.objects.values_list("name", flat=True))[0] == "La maison"
    # no delete route: a category with notes stays
    make_note(family.lea, family.papa, family.ecole)
    assert parent.post(f"/reglages/categories/{family.ecole.pk}/supprimer/").status_code == 404
    assert Category.objects.filter(pk=family.ecole.pk).exists()


def test_category_errors_in_french(family, parent):
    for data in ({"name": ""}, {"name": "   "}, {"name": "achats"}):
        response = parent.post("/reglages/categories/", data)
        assert response.status_code == 200
        html = response.content.decode()
        assert "Ce champ est obligatoire." in html or "existe déjà" in html
    assert Category.objects.count() == 3
    response = parent.post(f"/reglages/categories/{family.ecole.pk}/", {"name": "Achats", "order": 2})
    assert "existe déjà" in response.content.decode()
    response = parent.post(f"/reglages/categories/{family.ecole.pk}/", {"name": "École", "order": "x"})
    assert response.status_code == 200 and "Valeur invalide." in response.content.decode()


def test_settings_saved(parent):
    assert parent.post(URL, {"recent_days": 14, "warning_hour": 0}).status_code == 302
    s = BoardSettings.get()
    assert (s.recent_days, s.warning_hour) == (14, 0)


@pytest.mark.parametrize("data", [
    {"recent_days": 7, "warning_hour": 25},
    {"recent_days": 0, "warning_hour": 19},
    {"recent_days": "abc", "warning_hour": 19},
    {"recent_days": 7, "warning_hour": -1},
    {"recent_days": "", "warning_hour": 19},
])
def test_settings_refused_with_french_message(parent, data):
    response = parent.post(URL, data)
    assert response.status_code == 200
    html = response.content.decode()
    assert "Ce champ est obligatoire." in html or "Entrez" in html or "doit être" in html or "Valeur invalide." in html
    s = BoardSettings.get()
    assert (s.recent_days, s.warning_hour) == (7, 19)


def test_warning_hour_25_message(parent):
    html = unescape(parent.post(URL, {"recent_days": 7, "warning_hour": 25}).content.decode())
    assert "L'heure doit être entre 0 et 23." in html


def _call(token_key):
    return Client().get("/api/v1/notifications/compte/", HTTP_AUTHORIZATION=f"Token {token_key}")


def test_token_created_shown_once_then_revoked(family, parent):
    pk = family.lea.account.pk
    response = parent.post(f"/reglages/jetons/{pk}/creer/")
    assert response.status_code == 200
    key = Token.objects.get(user_id=pk).key
    assert key in response.content.decode()
    assert key not in parent.get(URL).content.decode()
    assert _call(key).status_code == 200
    # creating again replaces
    again = parent.post(f"/reglages/jetons/{pk}/creer/")
    new_key = Token.objects.get(user_id=pk).key
    assert new_key != key and new_key in again.content.decode()
    assert _call(key).status_code == 401
    assert parent.post(f"/reglages/jetons/{pk}/revoquer/").status_code == 302
    assert not Token.objects.filter(user_id=pk).exists()
    assert _call(new_key).status_code == 401


def test_token_lists_only_member_accounts_and_refuses_others(family, parent):
    stray = get_user_model().objects.create_user(username="stray", password=PASSWORD)
    html = token_section(parent.get(URL))
    assert "Léa" in html and "Théo" not in html and "stray" not in html
    assert parent.post(f"/reglages/jetons/{stray.pk}/creer/").status_code == 404
    assert parent.post("/reglages/jetons/99999/revoquer/").status_code == 404
    assert not Token.objects.exists()


def _lock(username):
    for _ in range(5):
        sign_in(Client(), username, "Mauvais1!")


def test_unlock_lets_sign_in_work_at_once(family, parent):
    _lock("léa")
    assert sign_in(Client(), "léa").status_code != 302  # locked, even with the right password
    html = parent.get(URL).content.decode()
    assert "léa" in html and "Débloquer" in html
    assert parent.post("/reglages/debloquer/", {"username": "léa"}).status_code == 302
    assert sign_in(Client(), "léa").status_code == 302
    assert "Débloquer" not in parent.get(URL).content.decode()


def test_old_failures_and_low_counts_not_listed(family, parent):
    AccessAttempt.objects.create(username="zoe", failures_since_start=2, ip_address=None, user_agent="a",
                                 get_data="", post_data="", http_accept="", path_info="")
    old = AccessAttempt.objects.create(username="ines", failures_since_start=5, ip_address=None, user_agent="b",
                                       get_data="", post_data="", http_accept="", path_info="")
    AccessAttempt.objects.filter(pk=old.pk).update(attempt_time=timezone.now() - timedelta(minutes=30))
    assert "Débloquer" not in parent.get(URL).content.decode()


def test_admin_registered_in_french(family):
    for model in (Member, Category, BoardSettings):
        assert model in admin.site._registry
    assert Member._meta.verbose_name == "membre"
    assert Category._meta.verbose_name_plural == "catégories"
    assert BoardSettings._meta.verbose_name == "réglages du babillard"
    c = Client()
    c.force_login(family.papa.account)
    response = c.get("/admin/board/member/")
    assert response.status_code == 200 and "membre" in response.content.decode()
    kid = Client()
    kid.force_login(family.lea.account)
    assert kid.get("/admin/").status_code in (302, 403)


def token_section(response):
    """The « Jetons d'accès » part of Réglages (the colours section lists every member, account or not)."""
    html = response.content.decode()
    start = html.index("<h2>Jetons d")
    return html[start:html.index("<h2>Comptes verrouillés</h2>", start)]
