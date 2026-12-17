import base64

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.management import BaseCommand
from django.core.management.utils import get_random_secret_key
from py_vapid import Vapid01


def create_exclusive(path, data):
    """Write data to path only if it does not exist yet; return whether it was written."""
    mode = "xb" if isinstance(data, bytes) else "x"
    try:
        with open(path, mode) as handle:
            handle.write(data)
    except FileExistsError:
        return False
    return True


class Command(BaseCommand):
    help = "Create the secret key and the VAPID keys in the data directory when missing."

    def handle(self, *args, **options):
        data_dir = settings.DATA_DIR
        data_dir.mkdir(parents=True, exist_ok=True)

        create_exclusive(data_dir / "secret_key", get_random_secret_key())

        private_path = data_dir / "vapid_private.pem"
        if not private_path.exists():
            vapid = Vapid01()
            vapid.generate_keys()
            create_exclusive(private_path, vapid.private_pem())
        public_path = data_dir / "vapid_public.txt"
        if not public_path.exists():
            vapid = Vapid01.from_file(str(private_path))
            raw = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
            create_exclusive(public_path, base64.urlsafe_b64encode(raw).rstrip(b"=").decode())
