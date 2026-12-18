from datetime import date, datetime
from zoneinfo import ZoneInfo

from board.formatting import qc_datetime, qc_deadline

TORONTO = ZoneInfo("America/Toronto")


def test_qc_formats():
    assert qc_datetime(datetime(2026, 12, 17, 19, 42, tzinfo=TORONTO)) == "17 déc. 19 h 42"
    assert qc_deadline(date(2026, 12, 19)) == "pour sam. 19"  # 2026-12-19 is a Saturday
    assert qc_deadline(date(2026, 12, 18)) == "pour ven. 18"
    assert qc_datetime(datetime(2026, 8, 3, 9, 5, tzinfo=TORONTO)) == "3 août 9 h 05"


def test_qc_datetime_converts_utc_to_local():
    from datetime import timezone

    assert qc_datetime(datetime(2026, 12, 18, 0, 42, tzinfo=timezone.utc)) == "17 déc. 19 h 42"


def test_qc_empty_values():
    assert qc_datetime(None) == "" and qc_deadline(None) == ""
