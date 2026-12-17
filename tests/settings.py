"""Settings for the test run: development mode, so no secret_key file is needed in the data directory."""
import os

os.environ.setdefault("FRIDGE_DEBUG", "1")

from fridge.settings import *  # noqa: E402,F401,F403

# An existing directory, so whitenoise does not warn about a missing one.
STATIC_ROOT = BASE_DIR / "tests"
