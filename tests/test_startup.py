"""Production start-up, run in subprocesses with the real settings module (the test settings force debug)."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_manage(data_dir, *args, debug=False, host="board.example.test"):
    env = {k: v for k, v in os.environ.items() if not k.startswith("FRIDGE_")}
    env["DJANGO_SETTINGS_MODULE"] = "fridge.settings"
    env["FRIDGE_DATA_DIR"] = str(data_dir)
    if host is not None:
        env["FRIDGE_PUBLIC_HOST"] = host
    if debug:
        env["FRIDGE_DEBUG"] = "1"
    return subprocess.run(
        [sys.executable, "manage.py", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )


def test_empty_data_dir_start_up_sequence(tmp_path):
    plain = run_manage(tmp_path, "init_secrets")
    assert plain.returncode != 0  # the trap the entrypoint works around
    entrypoint_form = run_manage(tmp_path, "init_secrets", debug=True)
    assert entrypoint_form.returncode == 0, entrypoint_form.stderr
    assert (tmp_path / "secret_key").stat().st_size > 0
    check = run_manage(tmp_path, "check")
    assert check.returncode == 0, check.stderr


def test_production_without_public_host_fails_naming_it(tmp_path):
    run_manage(tmp_path, "init_secrets", debug=True)
    for host in (None, ""):
        result = run_manage(tmp_path, "check", host=host)
        assert result.returncode != 0
        assert "FRIDGE_PUBLIC_HOST" in result.stderr


def test_debug_without_public_host_still_loads(tmp_path):
    result = run_manage(tmp_path, "check", debug=True, host=None)
    assert result.returncode == 0, result.stderr
