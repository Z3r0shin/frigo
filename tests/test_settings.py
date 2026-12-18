import base64
import importlib.util
import os
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command

SETTINGS_FILE = Path(__file__).resolve().parent.parent / "fridge" / "settings.py"


def load_settings(monkeypatch, tmp_path, secret="test-key", **env):
    """Import a fresh copy of fridge/settings.py under the given environment."""
    for name in ("FRIDGE_DEBUG", "FRIDGE_PUBLIC_HOST", "FRIDGE_PUSH_CONTACT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FRIDGE_DATA_DIR", str(tmp_path))
    (tmp_path / "secret_key").write_text(secret)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    spec = importlib.util.spec_from_file_location("fridge_settings_copy", SETTINGS_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_anonymous_page_redirects_to_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response["Location"] == "/connexion/?next=/"


@pytest.mark.parametrize("path", ["/manifest.webmanifest", "/sw.js"])
def test_manifest_and_sw_load_anonymously(client, path):
    assert client.get(path).status_code == 200


def test_static_prefix_is_not_redirected_to_login(client):
    response = client.get("/static/board/missing.css")
    assert response.status_code != 302


def test_api_paths_are_left_to_drf(client):
    response = client.get("/api/v1/anything/")
    assert response.status_code != 302


def test_settings_values(monkeypatch, tmp_path):
    s = load_settings(monkeypatch, tmp_path, FRIDGE_PUBLIC_HOST="fridge.example.ts.net")
    assert s.TIME_ZONE == "America/Toronto"
    assert s.USE_TZ is True
    assert s.LANGUAGE_CODE == "fr-ca"
    assert s.SESSION_COOKIE_AGE == 90 * 24 * 3600
    assert s.SESSION_COOKIE_SECURE is True
    assert s.CSRF_COOKIE_SECURE is True
    assert "fridge.example.ts.net" in s.ALLOWED_HOSTS
    assert "localhost" in s.ALLOWED_HOSTS
    assert s.CSRF_TRUSTED_ORIGINS == ["https://fridge.example.ts.net"]
    assert s.OTP_WEBAUTHN_RP_ID == "fridge.example.ts.net"
    assert s.OTP_WEBAUTHN_ALLOWED_ORIGINS == ["https://fridge.example.ts.net"]
    assert s.AXES_CLIENT_IP_CALLABLE == "board.client_address.client_address"
    assert s.AXES_LOCKOUT_PARAMETERS == [["username", "ip_address"]]
    assert s.DATABASES["default"]["OPTIONS"]["transaction_mode"] == "IMMEDIATE"
    assert s.SECRET_KEY == "test-key"
    assert s.DATA_DIR == tmp_path


def test_debug_mode_relaxes_cookies(monkeypatch, tmp_path):
    s = load_settings(monkeypatch, tmp_path, FRIDGE_DEBUG="1")
    assert s.SESSION_COOKIE_SECURE is False
    assert s.CSRF_COOKIE_SECURE is False


def test_init_secrets_creates_and_keeps(settings, tmp_path):
    settings.DATA_DIR = tmp_path
    call_command("init_secrets")
    names = ("secret_key", "vapid_private.pem", "vapid_public.txt")
    first = {n: (tmp_path / n).read_bytes() for n in names}
    assert all(first.values())
    public = (tmp_path / "vapid_public.txt").read_text().strip()
    assert "=" not in public
    raw = base64.urlsafe_b64decode(public + "=" * (-len(public) % 4))
    assert len(raw) == 65 and raw[0] == 4  # uncompressed P-256 point
    call_command("init_secrets")
    assert {n: (tmp_path / n).read_bytes() for n in names} == first


@pytest.mark.parametrize("value", ["0", "false", "no", ""])
def test_debug_flag_other_than_true_values_is_production(monkeypatch, tmp_path, value):
    s = load_settings(monkeypatch, tmp_path, FRIDGE_DEBUG=value, FRIDGE_PUBLIC_HOST="fridge.example.ts.net")
    assert s.DEBUG is False
    assert s.SESSION_COOKIE_SECURE is True


@pytest.mark.parametrize("value", ["1", "true", "YES"])
def test_debug_flag_true_values(monkeypatch, tmp_path, value):
    assert load_settings(monkeypatch, tmp_path, FRIDGE_DEBUG=value).DEBUG is True


def test_empty_secret_key_file_is_missing(monkeypatch, tmp_path):
    with pytest.raises(ImproperlyConfigured):
        load_settings(monkeypatch, tmp_path, secret="")


def test_init_secrets_fills_only_what_is_missing(settings, tmp_path):
    settings.DATA_DIR = tmp_path
    (tmp_path / "secret_key").write_text("kept-key")
    call_command("init_secrets")
    assert (tmp_path / "secret_key").read_text() == "kept-key"
    assert (tmp_path / "vapid_private.pem").stat().st_size > 0
    assert (tmp_path / "vapid_public.txt").stat().st_size > 0


def test_init_secrets_replaces_empty_file_and_leaves_no_leftovers(settings, tmp_path):
    settings.DATA_DIR = tmp_path
    (tmp_path / "secret_key").write_text("")
    call_command("init_secrets")
    assert (tmp_path / "secret_key").stat().st_size > 0
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "secret_key",
        "vapid_private.pem",
        "vapid_public.txt",
    ]


@pytest.mark.skipif(os.name == "nt", reason="Windows does not report POSIX file modes")
def test_secret_files_are_private(settings, tmp_path):
    settings.DATA_DIR = tmp_path
    call_command("init_secrets")
    for name in ("secret_key", "vapid_private.pem"):
        assert (tmp_path / name).stat().st_mode & 0o777 == 0o600


def test_system_check_passes_under_test_settings():
    call_command("check")
