"""Échu and warning moments, the minute tick, and the nightly backup."""
import logging
import sqlite3
from datetime import datetime, time, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from . import notify
from .models import BoardSettings, Event, EventKind, Note, Status

logger = logging.getLogger(__name__)

BACKUP_HOUR = 3
BACKUPS_KEPT = 14


def _local_wall(day, at):
    """The wall-clock time `at` on `day` in the project's time zone (DST-safe: never shifted by an hour)."""
    return datetime.combine(day, at, tzinfo=timezone.get_default_timezone())


def echu_moment(deadline):
    """Local midnight starting the deadline's date."""
    return _local_wall(deadline, time(0, 0))


def warning_moment(deadline, hour):
    """Local `hour`:00 on the day before the deadline."""
    return _local_wall(deadline - timedelta(days=1), time(hour, 0))


def _tick_note(pk, now, hour):
    with transaction.atomic():
        # Re-read inside the transaction: an answer, withdrawal or edit that landed meanwhile wins.
        note = (
            Note.objects.select_for_update()
            .select_related("recipient", "made_by")
            .filter(pk=pk, status=Status.NOUVEAU, withdrawn_at__isnull=True, deadline__isnull=False)
            .first()
        )
        if note is None:
            return
        if now >= echu_moment(note.deadline):
            note.status = Status.ECHU
            note.changed_at = now
            note.save(update_fields=["status", "changed_at"])
            event = Event.objects.create(note=note, kind=EventKind.ECHU, actor=None, at=now)
            notify.on_event(event)
        elif now >= warning_moment(note.deadline, hour):
            marker = note.deadline.isoformat()
            already = any(
                e.data.get("deadline") == marker
                for e in Event.objects.filter(note=note, kind=EventKind.WARNING_SENT)
            )
            if not already:
                event = Event.objects.create(
                    note=note, kind=EventKind.WARNING_SENT, actor=None, at=now, data={"deadline": marker}
                )
                notify.on_event(event)


def run_tick(now):
    hour = BoardSettings.get().warning_hour
    pks = list(
        Note.objects.filter(status=Status.NOUVEAU, withdrawn_at__isnull=True, deadline__isnull=False)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    for pk in pks:
        try:
            _tick_note(pk, now, hour)
        except Exception:  # noqa: BLE001 - one bad note must not stop the others or the backup
            logger.exception("Tick failed for note %s", pk)
    try:
        notify.prune_read_notifications(now)
    except Exception:  # noqa: BLE001
        logger.exception("Notification cleanup failed")
    try:
        backup_if_due(now)
    except Exception:  # noqa: BLE001
        logger.exception("Backup failed")


def backup_if_due(now):
    """Back the database up once per local date, from 03:00 on. Returns the new file, or None."""
    local = timezone.localtime(now)
    if local.time() < time(BACKUP_HOUR, 0):
        return None
    folder = Path(settings.DATA_DIR) / "backups"
    target = folder / f"fridge-{local.date().isoformat()}.sqlite3"
    if target.exists():
        return None
    folder.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    partial.unlink(missing_ok=True)
    connection.ensure_connection()
    # The database runs in WAL mode (settings), so this single-step copy never blocks writers.
    dest = sqlite3.connect(partial)
    try:
        connection.connection.backup(dest)
    finally:
        dest.close()
    partial.replace(target)
    for old in sorted(folder.glob("fridge-*.sqlite3"))[:-BACKUPS_KEPT]:
        old.unlink()
    return target
