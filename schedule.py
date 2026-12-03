"""Tracks the last successful sync so a run missed while the machine was off or asleep is made up."""

from __future__ import annotations

import json
import os
from datetime import datetime, time, timedelta, timezone
from typing import Optional

LAST_SYNC_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last_sync.json")


def is_due(last: datetime, now: datetime, sync_time: time) -> bool:
    """True if a scheduled sync time has passed since `last`. `sync_time` carries the timezone."""
    local_now = now.astimezone(sync_time.tzinfo)
    latest = local_now.replace(hour=sync_time.hour, minute=sync_time.minute, second=0, microsecond=0)
    if latest > local_now:
        latest -= timedelta(days=1)
    return last < latest


def read_last_sync(path: str = LAST_SYNC_FILE) -> Optional[datetime]:
    try:
        with open(path, encoding="utf-8") as f:
            return datetime.fromisoformat(json.load(f)["last_sync"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def record_sync(path: str = LAST_SYNC_FILE, when: Optional[datetime] = None) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"last_sync": (when or datetime.now(timezone.utc)).isoformat()}, f)
