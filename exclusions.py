"""Exclusion list: members the tier sync never touches. Stored as JSON on disk."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from typing import Dict, Optional, Set


class ExclusionStore:
    def __init__(self, path: str):
        self.path = path
        self._entries: Dict[str, dict] = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self._entries = self.parse(f.read())

    @staticmethod
    def parse(text: str) -> Dict[str, dict]:
        """Validate exclusion JSON (from disk or a /exclude restore upload)."""
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("Exclusion file must be a JSON object keyed by Discord ID")
        out = {}
        for key, val in data.items():
            if not str(key).isdigit():
                raise ValueError(f"Invalid Discord ID key: {key!r}")
            out[str(key)] = val if isinstance(val, dict) else {}
        return out

    def _save(self) -> None:
        directory = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".exclusions-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(self.to_json())
        os.replace(tmp, self.path)

    def to_json(self) -> str:
        return json.dumps(self._entries, indent=2, sort_keys=True)

    @property
    def ids(self) -> Set[int]:
        return {int(k) for k in self._entries}

    def __contains__(self, discord_id: int) -> bool:
        return str(discord_id) in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def entries(self) -> Dict[str, dict]:
        return dict(self._entries)

    def add(self, discord_id: int, name: str, note: Optional[str], added_by: str) -> bool:
        if discord_id in self:
            return False
        self._entries[str(discord_id)] = {
            "name": name,
            "note": note or "",
            "added_by": added_by,
            "added_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }
        self._save()
        return True

    def remove(self, discord_id: int) -> Optional[dict]:
        entry = self._entries.pop(str(discord_id), None)
        if entry is not None:
            self._save()
        return entry

    def replace(self, entries: Dict[str, dict]) -> None:
        self._entries = dict(entries)
        self._save()
