import logging
import logging.config
import os
from pathlib import Path
from unittest import mock

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import RequestFactory

from tests.factories import make_family, make_note

ROOT = Path(__file__).resolve().parent.parent


def skip_unless_repo_file(name):
    """Skip a repository-file test when the file is absent (the image's test stage copies only the app and tests)."""
    return pytest.mark.skipif(
        not (ROOT / name).is_file(), reason="repository file not present (image test stage)"
    )


def test_logging_config_reaches_console(settings, capsys):
    config = settings.LOGGING
    assert config["root"]["level"] == "INFO"
    assert config["loggers"]["django"] == {"handlers": [], "level": "WARNING", "propagate": True}
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    try:
        logging.config.dictConfig(config)
        logging.getLogger("django.request").error("boom-request")
        logging.getLogger("django.request").info("quiet")
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])
        logging.getLogger("django").setLevel(logging.NOTSET)
    err = capsys.readouterr().err
    assert err.count("boom-request") == 1
    assert "quiet" not in err


@pytest.mark.django_db
def test_french_404_page_same_for_hidden_and_missing(settings, client):
    settings.DEBUG = False
    fam = make_family()
    hidden = make_note(fam.lea, fam.lea, fam.achats, private=True)
    client.force_login(fam.zoe.account)
    missing = client.get("/notes/00000000-0000-0000-0000-000000000000/")
    other = client.get(f"/notes/{hidden.public_id}/")
    nowhere = client.get("/nulle-part/")
    assert missing.status_code == other.status_code == nowhere.status_code == 404
    assert "Page introuvable." in missing.content.decode()
    assert missing.content == other.content


def test_500_template_is_plain_french():
    text = (ROOT / "board" / "templates" / "500.html").read_text(encoding="utf-8")
    assert "Erreur du serveur." in text
    assert "{%" not in text and "{{" not in text


def test_secret_sibling_name_is_random_not_pid(tmp_path):
    from board.management.commands import init_secrets

    seen = []
    real_open = os.open

    def spy(path, *args, **kwargs):
        seen.append(Path(path).name)
        return real_open(path, *args, **kwargs)

    with mock.patch("board.management.commands.init_secrets.secrets.token_hex", return_value="cafe"), \
            mock.patch("board.management.commands.init_secrets.os.open", side_effect=spy):
        init_secrets.publish_secret(tmp_path / "secret_key", "x")
    assert seen == [".secret_key.cafe.part"]
    assert str(os.getpid()) not in seen[0]


@skip_unless_repo_file("entrypoint.sh")
def test_entrypoint_umask_and_control_socket():
    text = (ROOT / "entrypoint.sh").read_text(encoding="utf-8")
    lines = text.splitlines()
    assert "umask 077" in lines[:4]
    assert "--no-control-socket" in text
    assert '--bind "${FRIDGE_BIND:-127.0.0.1:8000}"' in text


@skip_unless_repo_file("Dockerfile")
def test_dockerfile_has_no_floating_syntax_line():
    assert "syntax=" not in (ROOT / "Dockerfile").read_text(encoding="utf-8")


@pytest.mark.django_db
def test_user_admin_never_deletes_accounts():
    User = get_user_model()
    model_admin = admin.site._registry[User]
    request = RequestFactory().get("/")
    request.user = User.objects.create_superuser("root-test", password="Aa1!aaaa")
    assert model_admin.has_delete_permission(request) is False
    assert model_admin.has_delete_permission(request, request.user) is False
    assert model_admin.has_change_permission(request) is True
