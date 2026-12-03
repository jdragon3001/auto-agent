"""Read iMessage / SMS / RCS from the local Messages database (needs Full Disk Access)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from autoagent.contacts import ContactBook
from autoagent.models import Event

CHAT_DB = Path.home() / "Library/Messages/chat.db"
APPLE_EPOCH = 978307200
OBJ_REPLACEMENT = "￼"


def decode_attributed_body(blob: bytes | None) -> str | None:
    """Extract the plain string from an NSAttributedString typedstream blob.

    Newer macOS stores many message bodies only here (message.text is NULL).
    Layout after the class name: ... 'NSString' 0x01 0x94 0x84 0x01 '+' <len> <utf8>,
    where <len> is one byte, or 0x81 + int16 LE, or 0x82 + int32 LE.
    """
    if not blob:
        return None
    b = bytes(blob)
    i = b.find(b"NSString")
    if i < 0:
        return None
    j = b.find(b"+", i + 8)
    if j < 0 or j - i > 16:
        return None
    j += 1
    if j >= len(b):
        return None
    n = b[j]
    if n == 0x81:
        n = int.from_bytes(b[j + 1 : j + 3], "little")
        j += 3
    elif n == 0x82:
        n = int.from_bytes(b[j + 1 : j + 5], "little")
        j += 5
    else:
        j += 1
    raw = b[j : j + n]
    if len(raw) != n:
        return None
    return raw.decode("utf-8", "replace")


def clean_text(text: str | None) -> str | None:
    if text is None:
        return None
    t = text.replace(OBJ_REPLACEMENT, "").strip()
    return t or None


@dataclass
class ChatInfo:
    rowid: int
    identifier: str
    display_name: str | None
    service: str | None
    members: list[str]


class IMessageSource:
    """Incremental reader. Call `poll()`; it returns new Events since the last cursor."""

    name = "imessage"

    def __init__(self, db_path: Path = CHAT_DB, contacts: ContactBook | None = None):
        self.db_path = db_path
        self.contacts = contacts or ContactBook.load()
        self._chats: dict[int, ChatInfo] = {}
        self.last_scanned_rowid = 0  # highest ROWID the last fetch() looked at, even if it produced no Event

    def _conn(self) -> sqlite3.Connection:
        # read-only, and don't take a write lock on Messages' WAL database
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def max_rowid(self) -> int:
        with self._conn() as c:
            return c.execute("select coalesce(max(ROWID),0) from message").fetchone()[0]

    def _chat(self, c: sqlite3.Connection, chat_id: int) -> ChatInfo:
        if chat_id not in self._chats:
            row = c.execute(
                "select ROWID, chat_identifier, display_name, service_name from chat where ROWID=?",
                (chat_id,),
            ).fetchone()
            members = [
                r[0]
                for r in c.execute(
                    "select h.id from chat_handle_join j join handle h on h.ROWID=j.handle_id where j.chat_id=?",
                    (chat_id,),
                )
            ]
            self._chats[chat_id] = ChatInfo(
                row["ROWID"], row["chat_identifier"], row["display_name"] or None, row["service_name"], members
            )
        return self._chats[chat_id]

    def thread_name(self, chat: ChatInfo) -> str:
        if chat.display_name:
            return chat.display_name
        names = [self.contacts.name_for(m) or m for m in chat.members]
        return ", ".join(names) if names else chat.identifier

    def fetch(
        self,
        after_rowid: int = 0,
        limit: int = 500,
        chat_ids: list[int] | None = None,
        since_unix: float | None = None,
        until_unix: float | None = None,
    ) -> list[tuple[int, Event]]:
        """Return (rowid, Event) pairs with ROWID > after_rowid, oldest first."""
        where = ["m.ROWID > ?", "m.associated_message_type = 0", "m.item_type = 0"]
        args: list = [after_rowid]
        if chat_ids:
            where.append(f"cmj.chat_id in ({','.join('?' * len(chat_ids))})")
            args += chat_ids
        if since_unix is not None:
            where.append("m.date > ?")
            args.append(int((since_unix - APPLE_EPOCH) * 1e9))
        if until_unix is not None:
            where.append("m.date <= ?")
            args.append(int((until_unix - APPLE_EPOCH) * 1e9))
        sql = f"""
            select m.ROWID, m.guid, m.text, m.attributedBody, m.is_from_me, m.date, m.service,
                   m.cache_has_attachments, h.id as handle, cmj.chat_id
            from message m
            join chat_message_join cmj on cmj.message_id = m.ROWID
            left join handle h on h.ROWID = m.handle_id
            where {' and '.join(where)}
            order by m.ROWID
            limit ?"""
        args.append(limit)
        out: list[tuple[int, Event]] = []
        self.last_scanned_rowid = after_rowid
        with self._conn() as c:
            for r in c.execute(sql, args):
                self.last_scanned_rowid = r["ROWID"]
                text = clean_text(r["text"]) or clean_text(decode_attributed_body(r["attributedBody"]))
                if not text:
                    if not r["cache_has_attachments"]:
                        continue
                    text = "[attachment]"
                chat = self._chat(c, r["chat_id"])
                speaker = "me" if r["is_from_me"] else (self.contacts.name_for(r["handle"]) or r["handle"] or "unknown")
                ts = r["date"] / 1e9 + APPLE_EPOCH if r["date"] > 1e12 else r["date"] + APPLE_EPOCH
                out.append(
                    (
                        r["ROWID"],
                        Event(
                            source="imessage",
                            external_id=r["guid"],
                            thread_id=f"imessage:{chat.identifier}",
                            thread_name=self.thread_name(chat),
                            speaker=speaker,
                            text=text,
                            ts=ts,
                            meta={"service": r["service"], "chat_rowid": chat.rowid},
                        ),
                    )
                )
        return out
