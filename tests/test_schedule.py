from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from schedule import is_due, read_last_sync, record_sync

NY = ZoneInfo("America/New_York")
AT_4 = time(4, 0, tzinfo=NY)


def ny(day, hour):
    return datetime(2026, 12, day, hour, 0, tzinfo=NY)


def test_not_due_before_the_next_sync_time():
    assert not is_due(ny(2, 4), ny(3, 3), AT_4)


def test_due_once_the_sync_time_passes():
    assert is_due(ny(2, 4), ny(3, 4), AT_4)


def test_missed_run_is_due_later_that_day():
    assert is_due(ny(2, 4), ny(3, 18), AT_4)


def test_manual_sync_before_the_scheduled_time_does_not_replace_it():
    assert is_due(ny(3, 3), ny(3, 5), AT_4)


def test_timestamps_in_utc_are_compared_correctly():
    assert not is_due(ny(3, 5).astimezone(timezone.utc), ny(3, 23).astimezone(timezone.utc), AT_4)


def test_record_round_trip(tmp_path):
    path = str(tmp_path / "last.json")
    assert read_last_sync(path) is None
    record_sync(path, ny(3, 4))
    assert read_last_sync(path) == ny(3, 4)
