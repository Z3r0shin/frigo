import base64
import os
import secrets

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.management import BaseCommand
from django.core.management.utils import get_random_secret_key
from py_vapid import Vapid01


def publish_secret(path, data):
    """Create path with the full content, atomically and exclusively; return whether this call did it.

    The content goes to a sibling file first (mode 0o600), which is then hard-linked to the final name:
    the final name never shows a partial file, and a concurrent winner is never overwritten.
    An existing but empty file counts as missing and is replaced.
    """
    if isinstance(data, str):
        data = data.encode()
    sibling = path.with_name(f".{path.name}.{secrets.token_hex(8)}.part")
    fd = os.open(sibling, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        try:
            os.link(sibling, path)
            return True
        except FileExistsError:
            if path.stat().st_size == 0:
                os.replace(sibling, path)
                return True
            return False
    finally:
        if sibling.exists():
            sibling.unlink()


def is_present(path):
    return path.exists() and path.stat().st_size > 0


class Command(BaseCommand):
    help = "Create the secret key and the VAPID keys in the data directory when missing."

    def handle(self, *args, **options):
        data_dir = settings.DATA_DIR
        data_dir.mkdir(parents=True, exist_ok=True)

        secret_path = data_dir / "secret_key"
        if not is_present(secret_path):
            publish_secret(secret_path, get_random_secret_key())

        private_path = data_dir / "vapid_private.pem"
        if not is_present(private_path):
            vapid = Vapid01()
            vapid.generate_keys()
            publish_secret(private_path, vapid.private_pem())
        public_path = data_dir / "vapid_public.txt"
        if not is_present(public_path):
            vapid = Vapid01.from_file(str(private_path))
            raw = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
            publish_secret(public_path, base64.urlsafe_b64encode(raw).rstrip(b"=").decode())
