import os
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("FRIDGE_DEBUG", "").strip().lower() in ("1", "true", "yes")

DATA_DIR = Path(os.environ.get("FRIDGE_DATA_DIR", BASE_DIR / "data"))

_secret_file = DATA_DIR / "secret_key"
_secret = _secret_file.read_text().strip() if _secret_file.exists() else ""
if _secret:
    SECRET_KEY = _secret
elif DEBUG:
    SECRET_KEY = "development-only-key"
else:
    raise ImproperlyConfigured(f"{_secret_file} is missing or empty: run `manage.py init_secrets` first.")

FRIDGE_PUBLIC_HOST = os.environ.get("FRIDGE_PUBLIC_HOST", "")
FRIDGE_PUSH_CONTACT = os.environ.get("FRIDGE_PUSH_CONTACT", "")
if not DEBUG and not FRIDGE_PUBLIC_HOST:
    raise ImproperlyConfigured("FRIDGE_PUBLIC_HOST is not set: production needs the public host name.")

ALLOWED_HOSTS = ["localhost"] + (["127.0.0.1"] if DEBUG else []) + ([FRIDGE_PUBLIC_HOST] if FRIDGE_PUBLIC_HOST else [])
if FRIDGE_PUBLIC_HOST:
    FRIDGE_PUBLIC_ORIGIN = f"https://{FRIDGE_PUBLIC_HOST}"
    CSRF_TRUSTED_ORIGINS = [FRIDGE_PUBLIC_ORIGIN]
    OTP_WEBAUTHN_RP_ID = FRIDGE_PUBLIC_HOST
    OTP_WEBAUTHN_ALLOWED_ORIGINS = [FRIDGE_PUBLIC_ORIGIN]
else:
    CSRF_TRUSTED_ORIGINS = []
    if DEBUG:
        OTP_WEBAUTHN_RP_ID = "localhost"
        OTP_WEBAUTHN_ALLOWED_ORIGINS = ["http://localhost:8000"]

OTP_WEBAUTHN_RP_NAME = "Babillard familial"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "axes",
    "django_otp",
    "django_otp_webauthn",
    "board",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "board.middleware.LoginRequiredEverywhere",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
    "django_otp_webauthn.backends.WebAuthnBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "board.passwords.FamilyPasswordValidator"},
]

ROOT_URLCONF = "fridge.urls"
WSGI_APPLICATION = "fridge.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "db.sqlite3",
        "OPTIONS": {
            "init_command": "PRAGMA journal_mode=WAL;",
            "transaction_mode": "IMMEDIATE",
            "timeout": 20,
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "fr-ca"
TIME_ZONE = "America/Toronto"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Hashed file names (app.3f2a….css), so a phone never keeps an old stylesheet or script after an update.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

LOGIN_URL = "/connexion/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/connexion/"

SESSION_COOKIE_AGE = 90 * 24 * 3600
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
# Tailscale's serve proxy hands plain HTTP to the app, so SECURE_PROXY_SSL_HEADER stays unset;
# the public origin is set explicitly above.

AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_TEMPLATE = "board/verrouille.html"
# Lock a username for one client address only, so a stranger's guesses never lock a kid out of their own phone.
# The address comes from X-Forwarded-For, set by Tailscale's proxy (see board/client_address.py). Nothing else
# reaches gunicorn: in compose.yaml it listens on 127.0.0.1 inside the tailscale container's network.
AXES_CLIENT_IP_CALLABLE = "board.client_address.client_address"
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "board.api.errors.handler",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_CONTENT_NEGOTIATION_CLASS": "board.api.negotiation.JSONOnly",
    "DEFAULT_THROTTLE_RATES": {"password": "5/hour"},
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django": {"handlers": [], "level": "WARNING", "propagate": True}},
}
