import logging
import time

from django.core.management import BaseCommand, CommandError, call_command
from django.utils import timezone

from board import deadlines

logger = logging.getLogger(__name__)

TICK_SECONDS = 60
MIGRATION_WAIT_SECONDS = 5


def migrations_applied():
    try:
        call_command("migrate", check=True, verbosity=0)
    except (SystemExit, CommandError):
        return False
    return True


class Command(BaseCommand):
    help = "Run the Échu, warning and backup tick every minute (the second compose service)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Run one tick and exit.")

    def handle(self, *args, **options):
        call_command("init_secrets")
        while not migrations_applied():
            self.stdout.write("Waiting for the migrations...")
            time.sleep(MIGRATION_WAIT_SECONDS)
        while True:
            try:
                deadlines.run_tick(timezone.now())
            except Exception:  # noqa: BLE001 - one bad tick must not stop the ticker
                logger.exception("Tick failed")
            if options["once"]:
                return
            time.sleep(TICK_SECONDS)
