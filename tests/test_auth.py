from datetime import timedelta

import pytest
from axes.models import AccessAttempt, AccessFailureLog
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django_otp_webauthn.models import WebAuthnCredential

from board.models import PushSubscription
from tests.factories import PASSWORD, make_family

pytestmark = pytest.mark.django_db


@pytest.fixture
def family():
    return make_family()


def sign_in(client, username, password=PASSWORD, **extra):
    return client.post(reverse("login"), {"username": username, "password": password, **extra})


def make_subscription(account, endpoint):
    return PushSubscription.objects.create(account=account, endpoint=endpoint, p256dh="k", auth="a")


def make_passkey(user, n):
    return WebAuthnCredential.objects.create(
        user=user, name=f"Appareil {n}", credential_id=bytes([n]), credential_id_sha256=f"{n:064x}", public_key=b"k"
    )


def test_password_rule():
    validate_password("Abcdef1!")
    for bad in ["abcdef1!", "ABCDEF1!", "Abcdefg!", "Abcdefg1", "Abc1!"]:
        with pytest.raises(ValidationError) as caught:
            validate_password(bad)
        assert all(m.startswith(("Le mot de passe", "Ce mot de passe")) for m in caught.value.messages)


def test_password_rule_messages_are_french():
    with pytest.raises(ValidationError) as caught:
        validate_password("abcdefgh")
    text = " ".join(caught.value.messages)
    assert "majuscule" in text and "chiffre" in text and "spécial" in text


def test_lockout_by_username(client, family):
    # Four failures do not lock: the right password still signs in.
    for _ in range(4):
        sign_in(client, "léa", "mauvais")
    assert sign_in(client, "léa").status_code == 302
    client.post(reverse("logout"))

    # Five failures lock, even with the right password.
    for _ in range(5):
        sign_in(client, "léa", "mauvais")
    locked = sign_in(client, "léa")
    page = locked.content.decode()
    assert "Compte bloqué" in page and "Un parent peut le débloquer" in page
    assert "_auth_user_id" not in client.session

    # Another username from the same client is not affected.
    assert sign_in(client, "zoé").status_code == 302
    client.post(reverse("logout"))

    def move_back(minutes):
        past = timezone.now() - timedelta(minutes=minutes)
        AccessAttempt.objects.update(attempt_time=past)
        AccessFailureLog.objects.update(attempt_time=past)

    move_back(14)
    assert "Compte bloqué" in sign_in(client, "léa").content.decode()
    move_back(16)
    assert sign_in(client, "léa").status_code == 302


def test_lockout_is_per_address(client, family):
    # Five failures from one address lock that username there only.
    elsewhere = {"HTTP_X_FORWARDED_FOR": "203.0.113.7"}
    home = {"HTTP_X_FORWARDED_FOR": "198.51.100.9"}
    for _ in range(5):
        client.post(reverse("login"), {"username": "léa", "password": "mauvais"}, **elsewhere)
    locked = client.post(reverse("login"), {"username": "léa", "password": PASSWORD}, **elsewhere)
    assert "Compte bloqué" in locked.content.decode()
    assert "_auth_user_id" not in client.session

    assert client.post(reverse("login"), {"username": "léa", "password": PASSWORD}, **home).status_code == 302


@pytest.mark.parametrize(
    "meta, expected",
    [
        ({"HTTP_X_FORWARDED_FOR": "203.0.113.7", "REMOTE_ADDR": "127.0.0.1"}, "203.0.113.7"),
        ({"HTTP_X_FORWARDED_FOR": "2001:db8:1:2:aaaa::1", "REMOTE_ADDR": "127.0.0.1"}, "2001:db8:1:2::"),
        ({"HTTP_X_FORWARDED_FOR": "2001:db8:1:2:bbbb::9", "REMOTE_ADDR": "127.0.0.1"}, "2001:db8:1:2::"),
        ({"HTTP_X_FORWARDED_FOR": "::ffff:203.0.113.7", "REMOTE_ADDR": "127.0.0.1"}, "203.0.113.7"),
        ({"HTTP_X_FORWARDED_FOR": "203.0.113.7, 10.0.0.1", "REMOTE_ADDR": "127.0.0.1"}, "127.0.0.1"),
        ({"HTTP_X_FORWARDED_FOR": "pas une adresse", "REMOTE_ADDR": "127.0.0.1"}, "127.0.0.1"),
        ({"REMOTE_ADDR": "127.0.0.1"}, "127.0.0.1"),
    ],
)
def test_client_address(rf, meta, expected):
    from board.client_address import client_address

    assert client_address(rf.get("/", **meta)) == expected


def test_session_age(client, family):
    sign_in(client, "léa")
    assert client.session.get_expiry_age() == 90 * 24 * 3600


def test_signout_deletes_device_subscription(client, family):
    make_subscription(family.lea.account, "https://push/phone")
    make_subscription(family.lea.account, "https://push/tablet")
    sign_in(client, "léa")
    make_subscription(family.zoe.account, "https://push/zoe-phone")
    response = client.post(reverse("logout"), {"push_endpoint": "https://push/phone"})
    assert response.status_code == 302 and response["Location"] == "/connexion/"
    assert set(PushSubscription.objects.values_list("endpoint", flat=True)) == {
        "https://push/tablet",
        "https://push/zoe-phone",
    }
    assert "_auth_user_id" not in client.session


def test_signin_drops_other_accounts_subscription(client, family):
    make_subscription(family.lea.account, "https://push/shared")
    sign_in(client, "zoé", push_endpoint="https://push/shared")
    assert not PushSubscription.objects.filter(endpoint="https://push/shared").exists()

    client.post(reverse("logout"))
    make_subscription(family.zoe.account, "https://push/zoe-phone")
    sign_in(client, "léa", push_endpoint="https://push/zoe-phone")
    assert not PushSubscription.objects.filter(endpoint="https://push/zoe-phone").exists()

    make_subscription(family.lea.account, "https://push/lea-own")
    client.post(reverse("logout"))
    sign_in(client, "léa", push_endpoint="https://push/lea-own")
    assert PushSubscription.objects.filter(endpoint="https://push/lea-own").exists()


def test_passkey_pages_render(client, family):
    page = client.get(reverse("login")).content.decode()
    assert "passkey-verification-placeholder" in page
    assert "Se connecter avec l'empreinte ou Windows Hello" in page
    assert reverse("otp_webauthn:credential-authentication-begin") in page
    for _ in range(5):
        sign_in(client, "inès", "mauvais")
    assert "Compte bloqué" in sign_in(client, "inès").content.decode()

    sign_in(client, "léa")
    account = client.get(reverse("account")).content.decode()
    assert "passkey-registration-placeholder" in account
    assert "Ajouter cet appareil" in account
    assert reverse("otp_webauthn:credential-registration-begin") in account
    assert "Activer les notifications sur cet appareil" in account


def test_anonymous_cannot_register_passkey(client, family):
    for name in ("credential-registration-begin", "credential-registration-complete"):
        response = client.post(reverse(f"otp_webauthn:{name}"))
        assert response.status_code == 302 and response["Location"].startswith("/connexion/")
    login = client.post(reverse("otp_webauthn:credential-authentication-begin"))
    assert login.status_code == 200
    assert login.json()["challenge"]
    assert client.get(reverse("otp_webauthn:js-i18n-catalog")).status_code == 200


def test_unnamed_passkey_is_listed_by_its_date(client, family):
    # The passkey library saves a new device without a name.
    unnamed = make_passkey(family.lea.account, 3)
    WebAuthnCredential.objects.filter(pk=unnamed.pk).update(name="")
    sign_in(client, "léa")
    page = client.get(reverse("account")).content.decode()
    assert "Appareil ajouté le " in page and "Retirer" in page
    assert "dernière connexion" not in page


def test_account_page_reloads_after_a_passkey_is_added():
    from pathlib import Path

    script = (Path(__file__).resolve().parent.parent / "board" / "static" / "board" / "push.js").read_text("utf-8")
    assert 'addEventListener("otp_webauthn.register_complete"' in script
    assert "window.location.reload()" in script


def test_remove_own_passkey_only(client, family):
    mine = make_passkey(family.lea.account, 1)
    hers = make_passkey(family.zoe.account, 2)
    sign_in(client, "léa")
    assert client.post(reverse("remove-passkey", args=[hers.pk])).status_code == 404
    assert WebAuthnCredential.objects.filter(pk=hers.pk).exists()
    assert client.post(reverse("remove-passkey", args=[mine.pk])).status_code == 302
    assert not WebAuthnCredential.objects.filter(pk=mine.pk).exists()


def test_change_password_uses_the_rule(client, family):
    sign_in(client, "léa")
    bad = client.post(reverse("account"), {"old_password": PASSWORD, "new_password1": "abcdefgh", "new_password2": "abcdefgh"})
    assert bad.status_code == 200 and "majuscule" in bad.content.decode()
    ok = client.post(reverse("account"), {"old_password": PASSWORD, "new_password1": "Nouveau9?", "new_password2": "Nouveau9?"})
    assert ok.status_code == 302
    family.lea.account.refresh_from_db()
    assert family.lea.account.check_password("Nouveau9?")
