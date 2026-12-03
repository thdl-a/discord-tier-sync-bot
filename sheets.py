"""Reads the public Google Sheet (MMS + Contracts tabs) as CSV and parses it."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

import aiohttp

DISCORD_ID_RE = re.compile(r"^\d{17,20}$")
SHEET_LINK_RE = re.compile(r"docs\.google\.com/spreadsheets/(?:u/\d+/)?d/([A-Za-z0-9_-]{20,})")
CSV_URL = "https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&headers=1&sheet={tab}"


log = logging.getLogger(__name__)


class SheetError(Exception):
    """The sheet couldn't be read or doesn't look right. Sync must not proceed."""


@dataclass(frozen=True)
class SheetColumns:
    mms_rsc: str
    mms_discord: str
    ct_rsc: str
    ct_name: str
    ct_tier: str
    ct_mmr: str
    ct_base_mmr: str
    ct_status: str
    ct_franchise: str
    ct_team: str


@dataclass(frozen=True)
class Contract:
    rsc_id: str
    name: str
    tier: str
    mmr: str  # effective (current) MMR
    franchise: str
    team: str
    base_mmr: str = ""
    status: str = ""  # roster status


@dataclass
class SheetData:
    discord_to_rsc: Dict[int, str] = field(default_factory=dict)
    contracts: Dict[str, Contract] = field(default_factory=dict)
    ambiguous_discord_ids: Set[int] = field(default_factory=set)
    ambiguous_rsc_ids: Set[str] = field(default_factory=set)
    anomalies: List[str] = field(default_factory=list)

    def lookup(self, discord_id: int) -> Tuple[Optional[str], Optional[Contract]]:
        rsc = self.discord_to_rsc.get(discord_id)
        return rsc, (self.contracts.get(rsc) if rsc else None)


def norm_status(value: str) -> str:
    """Compare statuses by letters only, so 'Perm FA in Waiting.' matches 'permfa in waiting'."""
    return re.sub(r"[^a-z]", "", value.lower())


def norm_rsc(value: str) -> str:
    return value.strip().upper()


def read_csv(text: str, tab: str, required: List[str]) -> List[Dict[str, str]]:
    """Parse CSV text into rows keyed by the *configured* column names (header match is case-insensitive)."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise SheetError(f"The '{tab}' tab is empty.")
    header = {h.strip().lower(): i for i, h in enumerate(rows[0])}
    missing = [c for c in required if c.strip().lower() not in header]
    if missing:
        found = ", ".join(h for h in (c.strip() for c in rows[0]) if h) or "(none)"
        raise SheetError(
            f"The '{tab}' tab is missing column(s): {', '.join(missing)}. Found: {found}. "
            "Check the tab name and column headers in .env (a wrong tab name silently returns the first tab)."
        )
    idx = {c: header[c.strip().lower()] for c in required}
    out = []
    for r in rows[1:]:
        if not any(cell.strip() for cell in r):
            continue
        out.append({c: (r[i].strip() if i < len(r) else "") for c, i in idx.items()})
    if not out:
        raise SheetError(f"The '{tab}' tab has no data rows.")
    return out


def build_sheet_data(mms_csv: str, contracts_csv: str, cols: SheetColumns,
                     mms_tab: str = "MMS", contracts_tab: str = "Contracts") -> SheetData:
    data = SheetData()

    mms_rows = read_csv(mms_csv, mms_tab, [cols.mms_rsc, cols.mms_discord])
    for rownum, row in enumerate(mms_rows, start=2):
        raw_id, rsc = row[cols.mms_discord], norm_rsc(row[cols.mms_rsc])
        if not raw_id:
            continue  # player has no Discord linked
        if not rsc:
            data.anomalies.append(f"{mms_tab} row {rownum}: Discord ID has no RSC ID")
            continue
        if not DISCORD_ID_RE.match(raw_id):
            data.anomalies.append(f"{mms_tab} row {rownum}: invalid Discord ID for {rsc}")
            continue
        did = int(raw_id)
        prev = data.discord_to_rsc.get(did)
        if prev is not None and prev != rsc:
            data.ambiguous_discord_ids.add(did)
            data.anomalies.append(f"{mms_tab} row {rownum}: one Discord account is linked to both {prev} and {rsc}")
        elif prev is None:
            data.discord_to_rsc[did] = rsc

    ct_cols = [cols.ct_rsc, cols.ct_name, cols.ct_tier, cols.ct_mmr, cols.ct_base_mmr, cols.ct_status, cols.ct_franchise, cols.ct_team]
    ct_rows = read_csv(contracts_csv, contracts_tab, ct_cols)
    for row in ct_rows:
        rsc = norm_rsc(row[cols.ct_rsc])
        if not rsc:
            continue
        c = Contract(rsc_id=rsc, name=row[cols.ct_name], tier=row[cols.ct_tier], mmr=row[cols.ct_mmr],
                     franchise=row[cols.ct_franchise], team=row[cols.ct_team],
                     base_mmr=row[cols.ct_base_mmr],
                     status=row[cols.ct_status])
        prev = data.contracts.get(rsc)
        if prev is None:
            data.contracts[rsc] = c
        elif prev.tier.strip().lower() != c.tier.strip().lower() and rsc not in data.ambiguous_rsc_ids:
            data.ambiguous_rsc_ids.add(rsc)
            data.anomalies.append(
                f"{contracts_tab}: {rsc} appears more than once with different tiers ({prev.tier!r} vs {c.tier!r})")

    return data


def extract_sheet_id(link: str) -> Optional[str]:
    """The sheet ID from a normal Google Sheets link, or None."""
    match = SHEET_LINK_RE.search(link.strip())
    return match.group(1) if match else None


def load_sheet_id(path: str, env_id: str) -> str:
    """The sheet saved by /contracts, unless SHEET_ID in .env has been edited since it was saved."""
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        if saved["env_sheet_id"] == env_id:
            return saved["sheet_id"]
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError):
        log.warning("Ignoring unreadable %s; using SHEET_ID from .env", path)
    return env_id


def save_sheet_id(path: str, sheet_id: str, env_id: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"sheet_id": sheet_id, "env_sheet_id": env_id}, f)
    os.replace(tmp, path)


class SheetClient:
    """Fetches both tabs and caches the parsed result for `ttl` seconds."""

    def __init__(self, sheet_id: str, mms_tab: str, contracts_tab: str, cols: SheetColumns, ttl: float = 300):
        self.sheet_id, self.mms_tab, self.contracts_tab, self.cols, self.ttl = sheet_id, mms_tab, contracts_tab, cols, ttl
        self._cache: Optional[SheetData] = None
        self._fetched_at = 0.0

    def use(self, sheet_id: str, data: SheetData) -> None:
        """Switch to another sheet that has already been fetched and checked."""
        self.sheet_id, self._cache, self._fetched_at = sheet_id, data, time.monotonic()

    def _url(self, sheet_id: str, tab: str) -> str:
        return CSV_URL.format(sheet_id=sheet_id, tab=urllib.parse.quote(tab))

    async def _fetch(self, session: aiohttp.ClientSession, sheet_id: str, tab: str) -> str:
        try:
            async with session.get(self._url(sheet_id, tab)) as resp:
                ctype = resp.headers.get("Content-Type", "")
                if resp.status != 200 or "text/html" in ctype:
                    raise SheetError(f"Couldn't read the '{tab}' tab (HTTP {resp.status}). Is the sheet still public?")
                return await resp.text()
        except aiohttp.ClientError as e:
            raise SheetError(f"Network error reading the '{tab}' tab: {e}") from e

    async def get(self, force: bool = False) -> SheetData:
        if not force and self._cache is not None and time.monotonic() - self._fetched_at < self.ttl:
            return self._cache
        timeout = aiohttp.ClientTimeout(total=30)
        sheet_id = self.sheet_id  # /contracts may switch sheets while this fetch is running
        async with aiohttp.ClientSession(timeout=timeout) as session:
            mms = await self._fetch(session, sheet_id, self.mms_tab)
            contracts = await self._fetch(session, sheet_id, self.contracts_tab)
        data = build_sheet_data(mms, contracts, self.cols, self.mms_tab, self.contracts_tab)
        if sheet_id == self.sheet_id:
            self._cache, self._fetched_at = data, time.monotonic()
        return data
