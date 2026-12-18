import json
import logging
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from board.notify import MAX_KEY, valid_endpoint
from board.models import PushSubscription

logger = logging.getLogger(__name__)
INVALID = {"error": "Abonnement invalide."}

SERVICE_WORKER_FILE = Path(__file__).resolve().parent.parent / "static" / "board" / "sw.js"

MANIFEST = {
    "name": "Babillard familial",
    "short_name": "Babillard",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "lang": "fr-CA",
    "background_color": "#f4efe6",
    "theme_color": "#f4efe6",
    "icons": [
        {"src": "/static/board/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/static/board/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
    ],
}


def manifest(request):
    return HttpResponse(json.dumps(MANIFEST), content_type="application/manifest+json")


def service_worker(request):
    response = HttpResponse(SERVICE_WORKER_FILE.read_text(encoding="utf-8"), content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


UNAVAILABLE = "Les notifications ne sont pas disponibles pour le moment."


def public_key():
    """The VAPID public key, or None when the file cannot be read (the page and the API answer 503)."""
    try:
        return (Path(settings.DATA_DIR) / "vapid_public.txt").read_text().strip()
    except OSError as exc:
        logger.warning("vapid_public.txt unreadable: %s", exc)
        return None


@require_GET
def push_key(request):
    key = public_key()
    if key is None:
        return JsonResponse({"error": UNAVAILABLE}, status=503)
    return JsonResponse({"key": key})


def _body(request):
    try:
        data = json.loads(request.body)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _text(value):
    return value if isinstance(value, str) and value else None


def store_subscription(user, data):
    """Save this device's subscription for the account. False when the body is not a valid subscription."""
    keys = data.get("keys") if isinstance(data, dict) else None
    keys = keys if isinstance(keys, dict) else {}
    endpoint = data.get("endpoint") if isinstance(data, dict) else None
    p256dh, auth = _text(keys.get("p256dh")), _text(keys.get("auth"))
    if not (valid_endpoint(endpoint) and p256dh and auth and len(p256dh) <= MAX_KEY and len(auth) <= MAX_KEY):
        return False
    PushSubscription.objects.update_or_create(
        endpoint=endpoint, defaults={"account": user, "p256dh": p256dh, "auth": auth}
    )
    return True


@require_POST
def subscribe(request):
    if not store_subscription(request.user, _body(request)):
        return JsonResponse(INVALID, status=400)
    return JsonResponse({"ok": True})


@require_POST
def verify(request):
    """Drop a subscription this browser holds for another account (passkey sign-in or an expired session)."""
    data = _body(request)
    endpoint = data and data.get("endpoint")
    if not valid_endpoint(endpoint):
        return JsonResponse(INVALID, status=400)
    PushSubscription.objects.filter(endpoint=endpoint).exclude(account=request.user).delete()
    return JsonResponse({"mine": PushSubscription.objects.filter(endpoint=endpoint, account=request.user).exists()})
