"""Loads and validates bot configuration from environment variables / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from typing import FrozenSet, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from sheets import SheetColumns, norm_status


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    discord_token: str
    guild_id: int
    sheet_id: str
    mms_tab: str
    contracts_tab: str
    columns: SheetColumns
    tier_roles: Tuple[str, ...]
    spectator_role: str
    staff_roles: Tuple[str, ...]
    clear_role: str  # the only role allowed to run /clearmanual
    nosync_role: str  # members with this role are never changed
    log_channel_id: int
    sync_time: time  # timezone-aware
    max_demote_pct: float
    ignore_statuses: FrozenSet[str]  # normalised; these players don't count as contracted


def _req(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(f"Missing required setting {name} (see .env.example)")
    return value


def _int(name: str) -> int:
    raw = _req(name)
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None


def load_config() -> Config:
    load_dotenv()

    tz_name = os.getenv("TIMEZONE", "America/New_York").strip()
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        raise ConfigError(f"Unknown TIMEZONE {tz_name!r} (use e.g. America/New_York)") from None

    raw_time = os.getenv("SYNC_TIME", "04:00").strip()
    try:
        hh, mm = (int(p) for p in raw_time.split(":"))
        sync_time = time(hour=hh, minute=mm, tzinfo=tz)
    except ValueError:
        raise ConfigError(f"SYNC_TIME must be HH:MM (24h), got {raw_time!r}") from None

    tier_roles = tuple(r.strip() for r in _req("TIER_ROLES").split(",") if r.strip())
    if not tier_roles:
        raise ConfigError("TIER_ROLES must list at least one role name")

    try:
        max_pct = float(os.getenv("MAX_DEMOTE_PCT", "30"))
    except ValueError:
        raise ConfigError("MAX_DEMOTE_PCT must be a number") from None

    return Config(
        discord_token=_req("DISCORD_TOKEN"),
        guild_id=_int("GUILD_ID"),
        sheet_id=_req("SHEET_ID"),
        mms_tab=_req("MMS_TAB"),
        contracts_tab=_req("CONTRACTS_TAB"),
        columns=SheetColumns(
            mms_rsc=_req("MMS_RSC_COL"),
            mms_discord=_req("MMS_DISCORD_COL"),
            ct_rsc=_req("CT_RSC_COL"),
            ct_name=_req("CT_NAME_COL"),
            ct_tier=_req("CT_TIER_COL"),
            ct_mmr=_req("CT_MMR_COL"),
            ct_base_mmr=_req("CT_BASE_MMR_COL"),
            ct_status=_req("CT_STATUS_COL"),
            ct_franchise=_req("CT_FRANCHISE_COL"),
            ct_team=_req("CT_TEAM_COL"),
        ),
        tier_roles=tier_roles,
        spectator_role=os.getenv("SPECTATOR_ROLE", "Spectator").strip() or "Spectator",
        staff_roles=tuple(r.strip() for r in _req("STAFF_ROLE").split(",") if r.strip()),
        clear_role=os.getenv("CLEAR_ROLE", "Bot Overseer").strip() or "Bot Overseer",
        nosync_role=os.getenv("NOSYNC_ROLE", "NoSync").strip() or "NoSync",
        log_channel_id=_int("LOG_CHANNEL_ID"),
        sync_time=sync_time,
        max_demote_pct=max_pct,
        ignore_statuses=frozenset(
            norm_status(s) for s in os.getenv("IGNORE_STATUSES", "Perm FA in Waiting,Former,Dropped").split(",") if norm_status(s)),
    )
