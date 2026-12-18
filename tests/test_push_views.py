import json
import struct
import zlib
from pathlib import Path

import pytest
from django.test import Client

from board.models import PushSubscription
from tests.factories import PASSWORD, make_family

pytestmark = pytest.mark.django_db


@pytest.fixture
def fam():
    return make_family()


def post_json(client, url, data, **extra):
    return client.post(url, json.dumps(data), content_type="application/json", **extra)


def sub(endpoint="https://fcm.googleapis.com/abc"):
    return {"endpoint": endpoint, "keys": {"p256dh": "P256", "auth": "AUTH"}}


def test_subscribe_creates_row(fam, client):
    client.force_login(fam.lea.account)
    response = post_json(client, "/push/abonner/", sub())
    assert response.status_code == 200
    row = PushSubscription.objects.get()
    assert (row.account, row.endpoint, row.p256dh, row.auth) == (fam.lea.account, "https://fcm.googleapis.com/abc", "P256", "AUTH")


def test_subscribe_same_account_twice_keeps_one_row(fam, client):
    client.force_login(fam.lea.account)
    post_json(client, "/push/abonner/", sub())
    post_json(client, "/push/abonner/", {"endpoint": sub()["endpoint"], "keys": {"p256dh": "NEW", "auth": "NEWA"}})
    row = PushSubscription.objects.get()
    assert (row.p256dh, row.auth) == ("NEW", "NEWA")


def test_subscribe_moves_endpoint_from_other_account(fam, client):
    client.force_login(fam.lea.account)
    post_json(client, "/push/abonner/", sub())
    client.force_login(fam.zoe.account)
    post_json(client, "/push/abonner/", sub())
    assert PushSubscription.objects.get().account == fam.zoe.account


def test_subscribe_anonymous_redirects_to_login(client):
    response = post_json(client, "/push/abonner/", sub())
    assert response.status_code == 302
    assert response["Location"].startswith("/connexion/")
    assert not PushSubscription.objects.exists()


@pytest.mark.parametrize("body", [{}, {"endpoint": "https://fcm.googleapis.com/x"}, {"endpoint": "https://fcm.googleapis.com/x", "keys": {}}, {"endpoint": 5, "keys": {"p256dh": "a", "auth": "b"}}])
def test_subscribe_rejects_bad_body(fam, client, body):
    client.force_login(fam.lea.account)
    assert post_json(client, "/push/abonner/", body).status_code == 400
    assert not PushSubscription.objects.exists()


def test_subscribe_rejects_invalid_json_and_get(fam, client):
    client.force_login(fam.lea.account)
    assert client.post("/push/abonner/", "nope", content_type="application/json").status_code == 400
    assert client.get("/push/abonner/").status_code == 405


def test_subscribe_enforces_csrf():
    fam = make_family()
    c = Client(enforce_csrf_checks=True)
    c.force_login(fam.lea.account)
    assert post_json(c, "/push/abonner/", sub()).status_code == 403
    c.get("/compte/")
    token = c.cookies["csrftoken"].value
    assert post_json(c, "/push/abonner/", sub(), HTTP_X_CSRFTOKEN=token).status_code == 200


def test_verify_reports_mine_and_removes_foreign(fam, client):
    PushSubscription.objects.create(account=fam.lea.account, endpoint="https://fcm.googleapis.com/e1", p256dh="a", auth="b")
    PushSubscription.objects.create(account=fam.zoe.account, endpoint="https://fcm.googleapis.com/e2", p256dh="a", auth="b")
    client.force_login(fam.lea.account)
    assert post_json(client, "/push/verifier/", {"endpoint": "https://fcm.googleapis.com/e1"}).json() == {"mine": True}
    assert post_json(client, "/push/verifier/", {"endpoint": "https://fcm.googleapis.com/e2"}).json() == {"mine": False}
    assert post_json(client, "/push/verifier/", {"endpoint": "https://fcm.googleapis.com/unknown"}).json() == {"mine": False}
    assert set(PushSubscription.objects.values_list("endpoint", flat=True)) == {"https://fcm.googleapis.com/e1"}


def test_verify_creates_nothing_and_needs_login(fam, client):
    assert post_json(client, "/push/verifier/", {"endpoint": "https://fcm.googleapis.com/e1"}).status_code == 302
    client.force_login(fam.lea.account)
    post_json(client, "/push/verifier/", {"endpoint": "https://fcm.googleapis.com/e1"})
    assert not PushSubscription.objects.exists()
    assert post_json(client, "/push/verifier/", {}).status_code == 400


def test_key_returns_public_key(fam, client, settings, tmp_path):
    (tmp_path / "vapid_public.txt").write_text("PUBKEY\n")
    settings.DATA_DIR = tmp_path
    client.force_login(fam.lea.account)
    assert client.get("/push/cle/").json() == {"key": "PUBKEY"}


def test_key_requires_login(client):
    assert client.get("/push/cle/").status_code == 302


def test_manifest_anonymous(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/manifest+json")
    data = response.json()
    assert data["name"] == "Babillard familial"
    assert data["start_url"] == "/"
    assert data["display"] == "standalone"
    assert data["lang"] == "fr-CA"
    sizes = {i["sizes"] for i in data["icons"]}
    assert {"192x192", "512x512"} <= sizes


def test_service_worker_anonymous(client):
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/javascript")
    assert response["Service-Worker-Allowed"] == "/"
    body = response.content.decode()
    assert "push" in body and "notificationclick" in body


def test_pages_link_manifest_and_icons(fam, client):
    client.force_login(fam.lea.account)
    body = client.get("/").content.decode()
    assert 'rel="manifest"' in body and "apple-touch-icon" in body
    assert "push.js" in body


def test_login_page_has_push_field(client):
    assert 'name="push_endpoint"' in client.get("/connexion/").content.decode()


def test_account_page_has_button_and_iphone_hint(fam, client):
    client.force_login(fam.lea.account)
    body = client.get("/compte/").content.decode()
    assert "Activer les notifications sur cet appareil" in body
    assert "Sur iPhone, ajoutez d'abord le babillard à l'écran d'accueil." in body
    assert "Ce navigateur ne permet pas les notifications" in body
    assert "Notifications activées sur cet appareil" in body
    assert "Impossible d'activer les notifications." in body


def test_icons_are_valid_pngs():
    folder = Path(__file__).resolve().parent.parent / "board" / "static" / "board" / "icons"
    for size in (180, 192, 512):
        data = (folder / f"icon-{size}.png").read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        width, height = struct.unpack(">II", data[16:24])
        assert (width, height) == (size, size)
        pos, idat = 8, b""
        while pos < len(data):
            length, kind = struct.unpack(">I4s", data[pos:pos + 8])
            if kind == b"IDAT":
                idat += data[pos + 8:pos + 8 + length]
            pos += 12 + length
        assert len(zlib.decompress(idat)) == size * (size * 3 + 1)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/x",
        "https://192.168.1.5/x",
        "https://evil.example/x",
        "https://fcm.googleapis.com.evil.example/x",
        "https:///x",
        "https://fcm.googleapis.com/" + "a" * 10000,
        "https://10.0.0.1\\@fcm.googleapis.com/x",
        "https://evil.example\\.notify.windows.com/x",
        "https://evil.example:8443\\@web.push.apple.com/",
        "https://user:pw@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:443/x",
    ],
)
def test_subscribe_and_verify_reject_bad_endpoints(fam, client, endpoint):
    client.force_login(fam.lea.account)
    body = {"endpoint": endpoint, "keys": {"p256dh": "a", "auth": "b"}}
    response = post_json(client, "/push/abonner/", body)
    assert response.status_code == 400
    assert response.json()["error"]
    assert post_json(client, "/push/verifier/", {"endpoint": endpoint}).status_code == 400
    assert not PushSubscription.objects.exists()


@pytest.mark.parametrize("field", ["p256dh", "auth"])
def test_subscribe_rejects_long_key(fam, client, field):
    client.force_login(fam.lea.account)
    keys = {"p256dh": "a", "auth": "b"}
    keys[field] = "k" * 300
    assert post_json(client, "/push/abonner/", {"endpoint": "https://fcm.googleapis.com/x", "keys": keys}).status_code == 400


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/abc",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
    ],
)
def test_subscribe_accepts_known_push_hosts(fam, client, endpoint):
    client.force_login(fam.lea.account)
    body = {"endpoint": endpoint, "keys": {"p256dh": "a", "auth": "b"}}
    assert post_json(client, "/push/abonner/", body).status_code == 200


def test_key_missing_file_gives_503(fam, client, settings, tmp_path, caplog):
    settings.DATA_DIR = tmp_path
    client.force_login(fam.lea.account)
    response = client.get("/push/cle/")
    assert response.status_code == 503
    assert response.json()["error"]
    assert any(r.levelname == "WARNING" for r in caplog.records)
