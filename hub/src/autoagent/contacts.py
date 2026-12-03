"""Map phone numbers / emails to names using the local macOS Contacts database."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

AB_ROOT = Path.home() / "Library/Application Support/AddressBook"


def normalize(handle: str | None) -> str | None:
    if not handle:
        return None
    h = handle.strip().lower()
    if "@" in h:
        return h
    digits = re.sub(r"\D", "", h)
    if not digits:
        return None
    return digits[-10:]


class ContactBook:
    def __init__(self, mapping: dict[str, str] | None = None):
        self.mapping = mapping or {}

    @classmethod
    def load(cls, root: Path = AB_ROOT) -> "ContactBook":
        mapping: dict[str, str] = {}
        for db in [root / "AddressBook-v22.abcddb", *root.glob("Sources/*/AddressBook-v22.abcddb")]:
            if not db.exists():
                continue
            try:
                conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                q = """
                    select trim(coalesce(r.ZFIRSTNAME,'') || ' ' || coalesce(r.ZLASTNAME,'')) as name,
                           r.ZORGANIZATION as org, x.val
                    from ZABCDRECORD r join (
                        select ZOWNER, ZFULLNUMBER as val from ZABCDPHONENUMBER
                        union all select ZOWNER, ZADDRESS as val from ZABCDEMAILADDRESS
                    ) x on x.ZOWNER = r.Z_PK"""
                for name, org, val in conn.execute(q):
                    key = normalize(val)
                    label = name or org
                    if key and label:
                        mapping.setdefault(key, label)
                conn.close()
            except sqlite3.Error:
                continue
        return cls(mapping)

    def name_for(self, handle: str | None) -> str | None:
        key = normalize(handle)
        return self.mapping.get(key) if key else None
