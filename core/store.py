"""SQLite storage: messages, image descriptions, decisions and memory.

Everything the bot knows about a chat lives here, so a restart or a config
change never wipes the context.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import Message
from .people import clean_name

# Each entry upgrades the schema by one version. Never edit a released entry;
# append a new one instead.
MIGRATIONS = (
    """
    CREATE TABLE messages(
        id INTEGER PRIMARY KEY,
        chat TEXT NOT NULL,
        no INTEGER NOT NULL,
        mid TEXT NOT NULL DEFAULT '',
        uid TEXT NOT NULL,
        name TEXT NOT NULL,
        ts REAL NOT NULL,
        is_self INTEGER NOT NULL DEFAULT 0,
        parts TEXT NOT NULL,
        plain TEXT NOT NULL DEFAULT '',
        reply_to TEXT NOT NULL DEFAULT '',
        recalled REAL NOT NULL DEFAULT 0,
        recalled_by TEXT NOT NULL DEFAULT '',
        hidden INTEGER NOT NULL DEFAULT 0,
        note TEXT NOT NULL DEFAULT '',
        UNIQUE(chat, no)
    );
    CREATE INDEX messages_time ON messages(chat, ts, id);
    CREATE UNIQUE INDEX messages_mid ON messages(chat, mid) WHERE mid <> '';
    CREATE TABLE images(
        key TEXT PRIMARY KEY,
        sticker INTEGER NOT NULL DEFAULT 0,
        path TEXT NOT NULL DEFAULT '',
        caption TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        error TEXT NOT NULL DEFAULT '',
        seen INTEGER NOT NULL DEFAULT 1,
        first_ts REAL NOT NULL,
        last_ts REAL NOT NULL,
        edited INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX images_recent ON images(last_ts);
    CREATE TABLE message_images(
        key TEXT NOT NULL,
        message_id INTEGER NOT NULL,
        PRIMARY KEY(key, message_id)
    ) WITHOUT ROWID;
    CREATE TABLE decisions(
        id INTEGER PRIMARY KEY,
        chat TEXT NOT NULL,
        ts REAL NOT NULL,
        source TEXT NOT NULL,
        reply INTEGER NOT NULL,
        state TEXT NOT NULL,
        targets TEXT NOT NULL DEFAULT '[]',
        point TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL DEFAULT '',
        output TEXT NOT NULL DEFAULT '',
        stats TEXT NOT NULL DEFAULT '{}',
        detail TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX decisions_time ON decisions(chat, ts);
    CREATE TABLE members(
        chat TEXT NOT NULL,
        uid TEXT NOT NULL,
        name TEXT NOT NULL,
        names TEXT NOT NULL DEFAULT '[]',
        call TEXT NOT NULL DEFAULT '',
        aliases TEXT NOT NULL DEFAULT '[]',
        messages INTEGER NOT NULL DEFAULT 0,
        last_ts REAL NOT NULL DEFAULT 0,
        facts TEXT NOT NULL DEFAULT '[]',
        facts_ts REAL NOT NULL DEFAULT 0,
        PRIMARY KEY(chat, uid)
    );
    CREATE TABLE diary(
        chat TEXT NOT NULL,
        day TEXT NOT NULL,
        text TEXT NOT NULL,
        PRIMARY KEY(chat, day)
    );
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    """
    CREATE TABLE dropped(
        id INTEGER PRIMARY KEY,
        chat TEXT NOT NULL,
        uid TEXT NOT NULL,
        ts REAL NOT NULL,
        why TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        fact TEXT NOT NULL
    );
    CREATE INDEX dropped_time ON dropped(chat, ts);
    """,
    """
    ALTER TABLE images ADD COLUMN tries INTEGER NOT NULL DEFAULT 0;
    """,
    """
    ALTER TABLE messages ADD COLUMN reactions TEXT NOT NULL DEFAULT '[]';
    """,
)
MAX_NAMES = 5
# Who last wrote the description of a picture, if not the vision model.
BY_USER, BY_BOT = 1, 2
# A picture that could not be described so often is left alone.
MAX_TRIES = 3
# Why a fact is gone: somebody asked for it in the chat or removed it on the
# page, a round of remembering or the daily clean-up let go of it, its last day
# is over, or there was no more room. Or it goes on in other words and this is
# what it said before.
ASKED, PAGE, LEARN, TIDY, EXPIRED, FULL, REWORDED = (
    "asked",
    "page",
    "learn",
    "tidy",
    "expired",
    "full",
    "reworded",
)
# What people removed themselves is never remembered again.
UNWANTED = (ASKED, PAGE)


@dataclass(slots=True)
class Dropped:
    """A fact that is no longer remembered."""

    fact: dict[str, Any]
    why: str
    # What the model gave as its reason.
    note: str = ""


class Store:
    """All reads and writes of the plugin's database."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            if self.path != ":memory:":
                self.db.execute("PRAGMA journal_mode=WAL")
                self.db.execute("PRAGMA synchronous=NORMAL")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[version:], version + 1):
                self.db.executescript(
                    f"BEGIN;{script};PRAGMA user_version={number};COMMIT;"
                )

    def close(self) -> None:
        """Close the database."""
        with self.lock:
            self.db.close()

    def _rows(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, tuple(args)).fetchall()

    @property
    def changes(self) -> int:
        """Grows with every change, so a watcher knows when to look again."""
        return self.db.total_changes

    def _write(self, sql: str, args: Iterable[Any] = ()) -> int:
        with self.lock, self.db:
            return self.db.execute(sql, tuple(args)).rowcount

    # ---- messages ----

    @staticmethod
    def _message(row: sqlite3.Row) -> Message:
        return Message(
            chat=row["chat"],
            uid=row["uid"],
            name=row["name"],
            ts=row["ts"],
            parts=json.loads(row["parts"]),
            mid=row["mid"],
            reply_to=row["reply_to"],
            is_self=bool(row["is_self"]),
            recalled=row["recalled"],
            recalled_by=row["recalled_by"],
            hidden=bool(row["hidden"]),
            note=row["note"],
            reactions=json.loads(row["reactions"]),
            no=row["no"],
            id=row["id"],
        )

    @staticmethod
    def _plain(message: Message) -> str:
        """Searchable text of a message: what was typed, said or shared."""

        def words(parts: Iterable[dict[str, Any]]) -> Iterable[str]:
            for part in parts:
                kind = part.get("t")
                if kind in ("text", "voice", "card", "forward", "file"):
                    yield str(part.get("text") or part.get("name") or "").strip()
                elif kind == "poke":
                    yield f"{part['action']}{part['name']}{part['suffix']}"
                for item in part.get("items") or []:
                    yield from (item["name"], *words(item["parts"]))

        return " ".join(filter(None, words(message.parts)))

    def add(self, message: Message) -> bool:
        """Store a message and give it the chat's next number.

        Args:
            message: The message; ``no`` and ``id`` are filled in.

        Returns:
            False when a message with the same platform ID is already stored,
            in which case ``message`` takes over the stored number.
        """
        # QQ counts whole seconds. With a fraction, one of the bot's messages
        # would sort behind others that came after it in the same second.
        message.ts = float(int(message.ts))
        with self.lock, self.db:
            if message.mid:
                row = self.db.execute(
                    "SELECT id, no FROM messages WHERE chat=? AND mid=?",
                    (message.chat, message.mid),
                ).fetchone()
                if row:
                    message.id, message.no = row["id"], row["no"]
                    return False
            message.no = self.db.execute(
                "SELECT COALESCE(MAX(no), 0) + 1 FROM messages WHERE chat=?",
                (message.chat,),
            ).fetchone()[0]
            message.id = self.db.execute(
                "INSERT INTO messages(chat, no, mid, uid, name, ts, is_self, parts,"
                " plain, reply_to, hidden, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    message.chat,
                    message.no,
                    message.mid,
                    message.uid,
                    message.name,
                    message.ts,
                    int(message.is_self),
                    json.dumps(message.parts, ensure_ascii=False),
                    self._plain(message),
                    message.reply_to,
                    int(message.hidden),
                    message.note,
                ),
            ).lastrowid
            self._link_images(message)
            if not message.is_self and not message.hidden:
                self._touch_member(message)
        return True

    def _link_images(self, message: Message) -> None:
        self.db.executemany(
            "INSERT OR IGNORE INTO message_images(key, message_id) VALUES(?,?)",
            [(part["key"], message.id) for part in message.images() if part.get("key")],
        )

    def _touch_member(self, message: Message) -> None:
        row = self.db.execute(
            "SELECT * FROM members WHERE chat=? AND uid=?", (message.chat, message.uid)
        ).fetchone()
        name = message.name
        names = [name, *json.loads(row["names"])] if row else [name]
        if row and message.ts < row["last_ts"]:
            # An older message that was fetched later only tells a former name.
            name, names = row["name"], [*names[1:], name]
        self.db.execute(
            "INSERT INTO members(chat, uid, name, names, messages, last_ts)"
            " VALUES(?,?,?,?,1,?) ON CONFLICT(chat, uid) DO UPDATE SET"
            " name=excluded.name, names=excluded.names, messages=messages+1,"
            " last_ts=MAX(last_ts, excluded.last_ts)",
            (
                message.chat,
                message.uid,
                name,
                json.dumps(list(dict.fromkeys(names))[:MAX_NAMES], ensure_ascii=False),
                message.ts,
            ),
        )
        if row and row["call"] and row["call"] == clean_name(row["name"]):
            self._follow_rename(row, name)

    def _follow_rename(self, row: sqlite3.Row, name: str) -> None:
        """Give up a name that was only copied from the nickname before.

        What people really call somebody stays when their nickname changes. A
        copy of the old nickname would keep the new one from showing up.
        """
        old = row["call"]
        if old == clean_name(name):
            return
        aliases = json.loads(row["aliases"])
        if all(alias["text"] != old for alias in aliases):
            aliases.append({"text": old})
        self.db.execute(
            "UPDATE members SET call='', aliases=? WHERE chat=? AND uid=?",
            (json.dumps(aliases, ensure_ascii=False), row["chat"], row["uid"]),
        )

    def save_parts(self, message: Message) -> None:
        """Write back parts changed after the message was stored."""
        with self.lock, self.db:
            self.db.execute(
                "UPDATE messages SET parts=?, plain=? WHERE id=?",
                (
                    json.dumps(message.parts, ensure_ascii=False),
                    self._plain(message),
                    message.id,
                ),
            )
            self._link_images(message)

    def set_note(self, messages: Iterable[Message], note: str) -> None:
        """Put a remark below messages in the chat log."""
        with self.lock, self.db:
            self.db.executemany(
                "UPDATE messages SET note=? WHERE id=?",
                [(note, message.id) for message in messages],
            )

    def react(self, chat: str, mid: str, uid: str, code: str, on: bool = True) -> None:
        """Note what somebody put below a message, or took away again.

        Args:
            chat: Chat ID.
            mid: Platform message ID; an unknown one is ignored.
            uid: Who did it, empty for the bot.
            code: What QQ calls the reaction.
            on: Whether it was put there.
        """
        with self.lock, self.db:
            row = self.db.execute(
                "SELECT id, reactions FROM messages WHERE chat=? AND mid=?", (chat, mid)
            ).fetchone()
            if row is None:
                return
            reactions = json.loads(row["reactions"])
            same = next((one for one in reactions if one["code"] == code), None)
            if same is None:
                same = {"code": code, "uids": []}
                reactions.append(same)
            same["uids"] = [other for other in same["uids"] if other != uid]
            if on:
                same["uids"].append(uid)
            reactions = [one for one in reactions if one["uids"]]
            self.db.execute(
                "UPDATE messages SET reactions=? WHERE id=?",
                (json.dumps(reactions, ensure_ascii=False), row["id"]),
            )

    def recall(
        self, chat: str, mid: str, by: str = "", ts: float = 0
    ) -> Message | None:
        """Mark a message as withdrawn; its content is kept.

        Args:
            chat: Chat ID.
            mid: Platform message ID.
            by: Who withdrew it, when that was not its sender.
            ts: When it was withdrawn.

        Returns:
            The message, or None when it was never stored.
        """
        self._write(
            "UPDATE messages SET recalled=?, recalled_by=?"
            " WHERE chat=? AND mid=? AND recalled=0",
            (ts or time.time(), by, chat, mid),
        )
        return self.by_mid(chat, mid)

    def by_mid(self, chat: str, mid: str) -> Message | None:
        """The message with a platform message ID."""
        rows = self._rows("SELECT * FROM messages WHERE chat=? AND mid=?", (chat, mid))
        return self._message(rows[0]) if rows else None

    def by_no(self, chat: str, no: int) -> Message | None:
        """The message with a running number."""
        rows = self._rows("SELECT * FROM messages WHERE chat=? AND no=?", (chat, no))
        return self._message(rows[0]) if rows else None

    def numbered(self, chat: str, first: int, last: int, limit: int) -> list[Message]:
        """The messages with these running numbers, also what models never see."""
        rows = self._rows(
            "SELECT * FROM messages WHERE chat=? AND no BETWEEN ? AND ?"
            " ORDER BY ts, id LIMIT ?",
            (chat, first, last, limit),
        )
        return [self._message(row) for row in rows]

    def window(
        self,
        chat: str,
        *,
        limit: int,
        since: float = 0,
        step: int = 1,
        before_id: int = 0,
        after_id: int = 0,
        everything: bool = False,
    ) -> list[Message]:
        """The latest messages of a chat, oldest first.

        Args:
            chat: Chat ID.
            limit: Most messages to return.
            since: Leave out messages older than this timestamp.
            step: Let the start move in jumps of this many messages. The text
                before it then stays the same between requests, so providers
                that cache prefixes automatically can reuse it.
            before_id: Only messages stored before this one, when set.
            after_id: Only messages stored after this one.
            everything: Include what the models never see.

        Returns:
            At most ``limit`` messages.
        """
        rows = self._rows(
            "SELECT * FROM messages WHERE chat=? AND ts>=? AND id>?"
            + ("" if everything else " AND hidden=0")
            + (" AND id<?" if before_id else "")
            + " ORDER BY ts DESC, id DESC LIMIT ?",
            (chat, since, after_id, *([before_id] if before_id else []), limit),
        )
        messages = [self._message(row) for row in reversed(rows)]
        if step > 1 and len(messages) == limit:
            for index, message in enumerate(messages[:step]):
                if message.no % step == 1:
                    return messages[index:]
        return messages

    def newer(self, chat: str, message: Message) -> list[Message]:
        """Messages that came after ``message`` in the chat."""
        return [
            self._message(row)
            for row in self._rows(
                "SELECT * FROM messages WHERE chat=? AND (ts>? OR (ts=? AND id>?))"
                " ORDER BY ts, id LIMIT 500",
                (chat, message.ts, message.ts, message.id),
            )
        ]

    def closed_forwards(self, chat: str, since: float, limit: int) -> list[Message]:
        """Merged forwards whose messages are not stored yet, newest first."""
        rows = self._rows(
            "SELECT * FROM messages WHERE chat=? AND ts>=? AND mid<>''"
            ' AND parts LIKE \'%"t": "forward"%\' AND parts NOT LIKE \'%"items": %\''
            " ORDER BY id DESC LIMIT ?",
            (chat, since, limit),
        )
        return [self._message(row) for row in rows]

    def newest_id(self, chat: str) -> int:
        """ID of the message stored last, or 0."""
        return (
            self._rows("SELECT MAX(id) FROM messages WHERE chat=?", (chat,))[0][0] or 0
        )

    def after_id(self, chat: str, message_id: int, limit: int) -> list[Message]:
        """Messages stored after an ID, oldest first."""
        return [
            self._message(row)
            for row in self._rows(
                "SELECT * FROM messages WHERE chat=? AND id>? AND hidden=0"
                " ORDER BY id LIMIT ?",
                (chat, message_id, limit),
            )
        ]

    def resembles(self, message: Message) -> bool:
        """Whether the same person's same words are already stored.

        History fetched from QQ may carry other message IDs than the live
        events did.
        """
        rows = self._rows(
            "SELECT plain FROM messages WHERE chat=? AND ABS(ts-?)<=2"
            " AND (uid=? OR is_self=?) AND (mid=? OR plain=?"
            # One of them may not have been opened yet.
            ' OR (? AND parts LIKE \'%"t": "forward"%\'))',
            (
                message.chat,
                message.ts,
                message.uid,
                int(message.is_self) or -1,
                message.mid,
                self._plain(message),
                message.has("forward"),
            ),
        )
        return bool(rows)

    def count_after(self, chat: str, message_id: int) -> int:
        """How many messages were stored after an ID."""
        return self._rows(
            "SELECT COUNT(*) FROM messages WHERE chat=? AND id>? AND hidden=0",
            (chat, message_id),
        )[0][0]

    def around(self, chat: str, message: Message, count: int) -> list[Message]:
        """A message with the ones the models may see before and after it."""
        seen = " FROM messages WHERE chat=? AND hidden=0 AND recalled=0 AND "
        place = (chat, message.ts, message.ts, message.id, count)
        before = self._rows(
            f"SELECT *{seen}(ts<? OR (ts=? AND id<=?)) ORDER BY ts DESC, id DESC LIMIT ?",
            (*place[:-1], count + 1),
        )
        after = self._rows(
            f"SELECT *{seen}(ts>? OR (ts=? AND id>?)) ORDER BY ts, id LIMIT ?", place
        )
        return [self._message(row) for row in [*reversed(before), *after]]

    def search(
        self,
        chat: str,
        words: Iterable[str] = (),
        *,
        uid: str = "",
        kind: str = "",
        since: float = 0,
        until: float = 0,
        limit: int = 20,
        page: int = 1,
        oldest_first: bool = False,
        everything: bool = False,
    ) -> tuple[list[Message], int]:
        """Find messages that hold every word.

        Image descriptions count too, so a picture can be found by what it
        shows.

        Args:
            chat: Chat ID.
            words: Words that must all appear.
            uid: Only messages of this member.
            kind: ``self`` for the bot's own, ``recalled`` for withdrawn ones.
            since: Not before this timestamp, when set.
            until: Before this timestamp, when set.
            limit: Messages per page.
            page: Page number, from 1.
            oldest_first: Count pages from the oldest message on.
            everything: Include withdrawn messages and ignored people, and
                look into nicknames as well.

        Returns:
            The page in chat order, and how many messages match in total.
        """
        where, args = ["m.chat=?"], [chat]
        if not everything:
            where += ["m.recalled=0", "m.hidden=0"]
        for word in words:
            pattern = "%" + re.sub(r"([\\%_])", r"\\\1", word) + "%"
            places = [
                "m.plain LIKE ? ESCAPE '\\'",
                "m.id IN (SELECT mi.message_id FROM message_images mi JOIN images i"
                " ON i.key=mi.key WHERE i.caption LIKE ? ESCAPE '\\')",
            ]
            if everything:
                places.append("m.name LIKE ? ESCAPE '\\'")
            where.append(f"({' OR '.join(places)})")
            args += [pattern] * len(places)
        if kind == "self":
            where.append("m.is_self=1")
        elif kind == "recalled":
            where.append("m.recalled>0")
        for clause, value in (("m.uid=?", uid), ("m.ts>=?", since), ("m.ts<?", until)):
            if value:
                where.append(clause)
                args.append(value)
        clause = " AND ".join(where)
        order = "ASC" if oldest_first else "DESC"
        total = self._rows(f"SELECT COUNT(*) FROM messages m WHERE {clause}", args)[0][
            0
        ]
        rows = self._rows(
            f"SELECT m.* FROM messages m WHERE {clause}"
            f" ORDER BY m.ts {order}, m.id {order} LIMIT ? OFFSET ?",
            (*args, limit, (max(1, page) - 1) * limit),
        )
        found = [self._message(row) for row in rows]
        return (found if oldest_first else found[::-1]), total

    def speakers(self, chat: str) -> list[dict[str, Any]]:
        """Everyone who ever wrote in a chat, the most active first."""
        return [
            dict(row)
            for row in self._rows(
                "SELECT uid, name, COUNT(*) AS messages, MAX(id) FROM messages"
                " WHERE chat=? AND is_self=0 GROUP BY uid ORDER BY messages DESC",
                (chat,),
            )
        ]

    def chats(self) -> list[dict[str, Any]]:
        """Every chat with its message count and last activity."""
        return [
            dict(row)
            for row in self._rows(
                "SELECT chat, COUNT(*) AS messages, MAX(ts) AS last_ts"
                " FROM messages GROUP BY chat ORDER BY last_ts DESC"
            )
        ]

    # ---- numbers about a chat ----

    def day_rows(self, chat: str, since: float, until: float) -> list[sqlite3.Row]:
        """Everything said in a span of time, oldest first.

        Without the people on the ignore list, who are mostly other bots.
        """
        return self._rows(
            "SELECT no, mid, uid, ts, is_self, parts, reply_to, recalled, recalled_by"
            " FROM messages WHERE chat=? AND ts>=? AND ts<? AND hidden=0"
            " ORDER BY ts, id",
            (chat, since, until),
        )

    def day_stamp(self, chat: str, since: float, until: float) -> tuple[int, int]:
        """How many messages there are, and the newest; changes with every new one."""
        row = self._rows(
            "SELECT COUNT(*), MAX(id) FROM messages WHERE chat=? AND ts>=? AND ts<?",
            (chat, since, until),
        )[0]
        return row[0], row[1] or 0

    def oldest(self, chat: str) -> float:
        """When the first message of a chat was sent, 0 without any."""
        row = self._rows("SELECT MIN(ts) FROM messages WHERE chat=?", (chat,))[0]
        return row[0] or 0.0

    def count_between(self, chat: str, since: float, until: float) -> int:
        """How many messages the members sent; pokes are none."""
        return self._rows(
            "SELECT COUNT(*) FROM messages WHERE chat=? AND ts>=? AND ts<?"
            ' AND is_self=0 AND hidden=0 AND parts NOT LIKE \'%"t": "poke"%\''
            " AND parts NOT LIKE '%（戳了戳你）%'",
            (chat, since, until),
        )[0][0]

    def authors(self, chat: str, mids: Iterable[str]) -> dict[str, str]:
        """Who wrote messages, by platform ID; the bot is an empty string."""
        found = {}
        wanted = sorted(mids)
        for start in range(0, len(wanted), 500):
            part = wanted[start : start + 500]
            for row in self._rows(
                "SELECT mid, uid, is_self FROM messages WHERE chat=?"
                f" AND mid IN ({','.join('?' * len(part))})",
                (chat, *part),
            ):
                found[row["mid"]] = "" if row["is_self"] else row["uid"]
        return found

    def pictures(self, keys: Iterable[str]) -> dict[str, sqlite3.Row]:
        """What is known about some pictures: whether sticker, and what it shows."""
        found = {}
        wanted = sorted(keys)
        for start in range(0, len(wanted), 500):
            part = wanted[start : start + 500]
            for row in self._rows(
                "SELECT key, sticker, caption FROM images"
                f" WHERE key IN ({','.join('?' * len(part))})",
                part,
            ):
                found[row["key"]] = row
        return found

    # ---- images ----

    def see_image(
        self, key: str, *, sticker: bool, path: str, ts: float, look: bool = True
    ) -> sqlite3.Row:
        """Register an image and return its row.

        Args:
            key: The image's key.
            sticker: Whether it was sent as a sticker.
            path: The shrunk version.
            ts: When it was sent.
            look: Whether it is going to be described; otherwise it is only kept.
        """
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO images(key, sticker, path, status, first_ts, last_ts)"
                " VALUES(?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET seen=seen+1,"
                " last_ts=MAX(last_ts, excluded.last_ts),"
                " path=CASE WHEN excluded.path<>'' THEN excluded.path ELSE path END,"
                " status=CASE WHEN status='kept' THEN excluded.status ELSE status END",
                (key, int(sticker), path, "pending" if look else "kept", ts, ts),
            )
            return self.db.execute(
                "SELECT * FROM images WHERE key=?", (key,)
            ).fetchone()

    def image(self, key: str) -> sqlite3.Row | None:
        """One image row."""
        rows = self._rows("SELECT * FROM images WHERE key=?", (key,))
        return rows[0] if rows else None

    def set_caption(self, key: str, caption: str, *, edited: int = 0) -> None:
        """Store the description of an image.

        Args:
            key: The image's key.
            caption: The description.
            edited: ``BY_USER`` or ``BY_BOT`` when it is not the vision model's.
        """
        self._write(
            "UPDATE images SET caption=?, edited=?, status='done', error='', tries=0"
            " WHERE key=?",
            (caption, edited, key),
        )

    def caption_failed(self, key: str, error: str) -> None:
        """Note why an image could not be described; an earlier text stays."""
        self._write(
            "UPDATE images SET status=CASE caption WHEN '' THEN 'failed' ELSE status END,"
            " error=?, tries=tries+1 WHERE key=?",
            (error, key),
        )

    def undescribed(self) -> list[str]:
        """Keys of the pictures that still lack a description, the newest first.

        Some failed, others were cut off by a restart. Those nobody wanted to
        have described are left out.
        """
        rows = self._rows(
            "SELECT key FROM images WHERE caption='' AND status<>'kept' AND tries<?"
            " ORDER BY last_ts DESC",
            (MAX_TRIES,),
        )
        return [row["key"] for row in rows]

    def set_sticker(self, key: str, sticker: bool) -> None:
        """Say whether a picture is used as a sticker."""
        self._write("UPDATE images SET sticker=? WHERE key=?", (int(sticker), key))

    def captions(self, messages: Iterable[Message]) -> dict[str, str]:
        """Descriptions of all images in some messages, by image key.

        Also marks the image parts as sticker or photo, which is only known
        for sure once a picture was looked at.
        """
        parts: dict[str, list[dict[str, Any]]] = {}
        for message in messages:
            for part in message.images():
                if part.get("key"):
                    parts.setdefault(part["key"], []).append(part)
        found: dict[str, str] = {}
        ordered = sorted(parts)
        for start in range(0, len(ordered), 400):
            chunk = ordered[start : start + 400]
            for row in self._rows(
                "SELECT key, caption, sticker FROM images"
                f" WHERE key IN ({','.join('?' * len(chunk))})",
                chunk,
            ):
                if row["caption"]:
                    found[row["key"]] = row["caption"]
                    for part in parts[row["key"]]:
                        part["sticker"] = bool(row["sticker"])
        return found

    def list_images(
        self, *, query: str = "", kind: str = "", page: int = 1, size: int = 40
    ) -> tuple[list[dict[str, Any]], int]:
        """Images for the management page, most recent first."""
        where, args = ["1=1"], []
        if query:
            where.append("caption LIKE ?")
            args.append(f"%{query}%")
        if kind == "sticker":
            where.append("sticker=1")
        elif kind == "photo":
            where.append("sticker=0")
        elif kind == "failed":
            where.append("status='failed'")
        clause = " AND ".join(where)
        total = self._rows(f"SELECT COUNT(*) FROM images WHERE {clause}", args)[0][0]
        rows = self._rows(
            f"SELECT * FROM images WHERE {clause} ORDER BY last_ts DESC LIMIT ? OFFSET ?",
            (*args, size, (max(1, page) - 1) * size),
        )
        return [dict(row) for row in rows], total

    # ---- decisions ----

    def add_decision(self, chat: str, **fields: Any) -> int:
        """Log a decision and return its ID."""
        detail = fields.pop("detail", {})
        with self.lock, self.db:
            return int(
                self.db.execute(
                    "INSERT INTO decisions(chat, ts, source, reply, state, targets,"
                    " point, reason, output, stats, detail)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        chat,
                        fields.get("ts") or time.time(),
                        fields.get("source", "gate"),
                        int(bool(fields.get("reply"))),
                        fields.get("state", "done"),
                        json.dumps(fields.get("targets") or []),
                        fields.get("point", ""),
                        fields.get("reason", ""),
                        fields.get("output", ""),
                        json.dumps(fields.get("stats") or {}, ensure_ascii=False),
                        json.dumps(detail, ensure_ascii=False),
                    ),
                ).lastrowid
                or 0
            )

    def update_decision(
        self,
        decision_id: int,
        *,
        state: str | None = None,
        output: str | None = None,
        stats: dict[str, Any] | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """Change a logged decision; ``stats`` and ``detail`` are merged."""
        with self.lock, self.db:
            row = self.db.execute(
                "SELECT stats, detail FROM decisions WHERE id=?", (decision_id,)
            ).fetchone()
            if row is None:
                return
            sets, args = [], []
            if state is not None:
                sets.append("state=?")
                args.append(state)
            if output is not None:
                sets.append("output=?")
                args.append(output)
            if stats:
                sets.append("stats=?")
                args.append(
                    json.dumps(
                        {**json.loads(row["stats"]), **stats}, ensure_ascii=False
                    )
                )
            if detail:
                sets.append("detail=?")
                args.append(
                    json.dumps(
                        {**json.loads(row["detail"]), **detail}, ensure_ascii=False
                    )
                )
            if sets:
                self.db.execute(
                    f"UPDATE decisions SET {', '.join(sets)} WHERE id=?",
                    (*args, decision_id),
                )

    def decisions(
        self, chat: str = "", *, kind: str = "", before: int = 0, limit: int = 40
    ) -> list[dict[str, Any]]:
        """Logged decisions without their full requests, newest first."""
        where, args = ["1=1"], []
        if chat:
            where.append("chat=?")
            args.append(chat)
        if before:
            where.append("id<?")
            args.append(before)
        if kind == "reply":
            where.append("reply=1")
        elif kind == "joined":
            where.append("reply=1 AND source='gate'")
        elif kind == "quiet":
            where.append("reply=0 AND state='quiet'")
        elif kind == "called":
            where.append("source='called'")
        elif kind == "problem":
            where.append("state IN ('error', 'timeout')")
        rows = self._rows(
            "SELECT id, chat, ts, source, reply, state, targets, point, reason,"
            f" output, stats FROM decisions WHERE {' AND '.join(where)}"
            " ORDER BY id DESC LIMIT ?",
            (*args, limit),
        )
        return [
            {
                **dict(row),
                "targets": json.loads(row["targets"]),
                "stats": json.loads(row["stats"]),
            }
            for row in rows
        ]

    def decision(self, decision_id: int) -> dict[str, Any] | None:
        """One decision with the exact requests behind it."""
        rows = self._rows("SELECT * FROM decisions WHERE id=?", (decision_id,))
        if not rows:
            return None
        row = dict(rows[0])
        for field in ("targets", "stats", "detail"):
            row[field] = json.loads(row[field])
        return row

    def decision_links(self, chat: str, since: float, until: float) -> dict[int, int]:
        """Which decision looked at, or sent, each message of a time span.

        Args:
            chat: Chat ID.
            since: Time of the first message.
            until: Time of the last message.

        Returns:
            Decision IDs by message number.
        """
        links: dict[int, int] = {}
        for row in self._rows(
            "SELECT id, stats FROM decisions WHERE chat=? AND ts>=? AND ts<=? ORDER BY id",
            (chat, since - 300, until + 300),
        ):
            stats = json.loads(row["stats"])
            for number in [*stats.get("seen", []), *stats.get("sent", [])]:
                links[number] = row["id"]
        return links

    def trim_decisions(self, before: float, keep_rows: int) -> None:
        """Drop old request texts first, then old log rows.

        Args:
            before: Requests older than this timestamp lose their texts.
            keep_rows: So many rows are kept.
        """
        with self.lock, self.db:
            self.db.execute(
                "UPDATE decisions SET detail='{}' WHERE ts<? AND detail<>'{}'",
                (before,),
            )
            self.db.execute(
                "DELETE FROM decisions WHERE id NOT IN"
                " (SELECT id FROM decisions ORDER BY id DESC LIMIT ?)",
                (keep_rows,),
            )

    def replies_since(self, chat: str, since: float, source: str) -> int:
        """How many replies of one kind were sent since a timestamp."""
        return self._rows(
            "SELECT COUNT(*) FROM decisions WHERE chat=? AND ts>=? AND source=?"
            " AND state='sent'",
            (chat, since, source),
        )[0][0]

    def decisions_between(
        self, chat: str, since: float, until: float
    ) -> list[sqlite3.Row]:
        """What became of the decisions in a span of time."""
        return self._rows(
            "SELECT ts, source, state, targets, stats FROM decisions"
            " WHERE chat=? AND ts>=? AND ts<? ORDER BY id",
            (chat, since, until),
        )

    def oldest_decision(self) -> float:
        """When the first decision still in the log was made, in any chat."""
        return self._rows("SELECT MIN(ts) FROM decisions")[0][0] or 0.0

    # ---- token usage ----

    def add_usage(self, day: str, purpose: str, usage: dict[str, int]) -> None:
        """Add one model call to the day's totals."""
        key = f"usage:{day}:{purpose}"
        with self.lock, self.db:
            row = self.db.execute(
                "SELECT value FROM meta WHERE key=?", (key,)
            ).fetchone()
            total = json.loads(row["value"]) if row else {}
            for name, value in {"calls": 1, **usage}.items():
                total[name] = total.get(name, 0) + int(value or 0)
            self.db.execute(
                "INSERT INTO meta(key, value) VALUES(?,?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(total)),
            )

    def usage(self, days: list[str]) -> dict[str, dict[str, dict[str, int]]]:
        """Token totals by day and purpose."""
        result: dict[str, dict[str, dict[str, int]]] = {}
        for day in days:
            prefix = f"usage:{day}:"
            for row in self._rows(
                "SELECT key, value FROM meta WHERE key LIKE ?", (prefix + "%",)
            ):
                result.setdefault(day, {})[row["key"][len(prefix) :]] = json.loads(
                    row["value"]
                )
        return result

    # ---- memory ----

    def members(
        self, chat: str, uids: Iterable[str] | None = None
    ) -> list[dict[str, Any]]:
        """Members of a chat with what is remembered about them."""
        sql, args = "SELECT * FROM members WHERE chat=?", [chat]
        if uids is not None:
            wanted = sorted(set(uids))
            if not wanted:
                return []
            sql += f" AND uid IN ({','.join('?' * len(wanted))})"
            args += wanted
        rows = self._rows(sql + " ORDER BY last_ts DESC", args)
        owner = self.get_meta(f"owner:{chat}")
        return [
            {
                **dict(row),
                **{key: json.loads(row[key]) for key in ("names", "aliases", "facts")},
                "owner": row["uid"] == owner,
            }
            for row in rows
        ]

    def note_role(self, chat: str, uid: str, role: str) -> None:
        """Keep track of who owns the group; some groups take turns.

        Args:
            chat: Chat ID.
            uid: Who sent a message.
            role: Their role in the group: owner, admin or member; empty when
                the platform does not say.
        """
        known = self.get_meta(f"owner:{chat}") == uid
        if role and known != (role == "owner"):
            self.set_meta(f"owner:{chat}", "" if known else uid)

    def update_member(
        self,
        chat: str,
        uid: str,
        *,
        call: str | None = None,
        aliases: list[dict[str, Any]] | None = None,
        facts: list[dict[str, Any]] | None = None,
        dropped: Iterable[Dropped] = (),
    ) -> None:
        """Change what is known about a member; parts left out stay as they are.

        Args:
            chat: Chat ID.
            uid: The member's QQ number.
            call: The name used for them everywhere.
            aliases: What else people call them, see ``core.people``.
            facts: Everything remembered about them.
            dropped: The facts that are no longer among them, kept aside so
                that they can be brought back.
        """
        changes: dict[str, Any] = {}
        if call is not None:
            changes["call"] = call
        if aliases is not None:
            changes["aliases"] = json.dumps(aliases, ensure_ascii=False)
        if facts is not None:
            changes["facts"] = json.dumps(facts, ensure_ascii=False)
            changes["facts_ts"] = time.time()
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO members(chat, uid, name) VALUES(?,?,?)",
                (chat, uid, uid),
            )
            for column, value in changes.items():
                self.db.execute(
                    f"UPDATE members SET {column}=? WHERE chat=? AND uid=?",
                    (value, chat, uid),
                )
            self.db.executemany(
                "INSERT INTO dropped(chat, uid, ts, why, note, fact)"
                " VALUES(?,?,?,?,?,?)",
                [
                    (
                        chat,
                        uid,
                        time.time(),
                        item.why,
                        item.note,
                        json.dumps(item.fact, ensure_ascii=False),
                    )
                    for item in dropped
                ],
            )

    def chats_of(self, uid: str) -> list[str]:
        """Every chat a person is known in, the liveliest first."""
        rows = self._rows(
            "SELECT chat FROM members WHERE uid=? ORDER BY last_ts DESC", (uid,)
        )
        return [row["chat"] for row in rows]

    def groups_of(self, uid: str) -> list[str]:
        """The groups a person is known in."""
        return [chat for chat in self.chats_of(uid) if ":GroupMessage:" in chat]

    def dropped(self, chat: str, limit: int = 200) -> list[dict[str, Any]]:
        """Facts that were removed, the last one first."""
        rows = self._rows(
            "SELECT * FROM dropped WHERE chat=? ORDER BY ts DESC, id DESC LIMIT ?",
            (chat, limit),
        )
        return [{**dict(row), "fact": json.loads(row["fact"])} for row in rows]

    def unwanted(self, chat: str) -> dict[str, list[str]]:
        """What people do not want to be remembered, by QQ number, newest first."""
        found: dict[str, list[str]] = {}
        for row in self._rows(
            "SELECT uid, fact FROM dropped WHERE chat=?"
            f" AND why IN ({','.join('?' * len(UNWANTED))}) ORDER BY ts DESC, id DESC",
            (chat, *UNWANTED),
        ):
            text = json.loads(row["fact"])["text"]
            if text not in (texts := found.setdefault(row["uid"], [])):
                texts.append(text)
        return found

    def undrop(self, ids: Iterable[int]) -> None:
        """Take facts off the list of removed ones."""
        with self.lock, self.db:
            self.db.executemany(
                "DELETE FROM dropped WHERE id=?", [(number,) for number in ids]
            )

    def trim_dropped(self, chat: str, before: float) -> None:
        """Finally delete what was tidied away long ago, not what people removed."""
        self._write(
            "DELETE FROM dropped WHERE chat=? AND ts<?"
            f" AND why NOT IN ({','.join('?' * len(UNWANTED))})",
            (chat, before, *UNWANTED),
        )

    def set_diary(self, chat: str, day: str, text: str) -> None:
        """Write, or with empty text remove, the diary entry of a day."""
        if not text.strip():
            self._write("DELETE FROM diary WHERE chat=? AND day=?", (chat, day))
            return
        self._write(
            "INSERT INTO diary(chat, day, text) VALUES(?,?,?)"
            " ON CONFLICT(chat, day) DO UPDATE SET text=excluded.text",
            (chat, day, text.strip()),
        )

    def diary(self, chat: str, limit: int = 30) -> list[dict[str, str]]:
        """Diary entries, newest first."""
        return [
            dict(row)
            for row in self._rows(
                "SELECT day, text FROM diary WHERE chat=? ORDER BY day DESC LIMIT ?",
                (chat, limit),
            )
        ]

    # ---- meta ----

    def get_meta(self, key: str, default: str = "") -> str:
        """Read a small stored value."""
        rows = self._rows("SELECT value FROM meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set_meta(self, key: str, value: str) -> None:
        """Write a small stored value."""
        self._write(
            "INSERT INTO meta(key, value) VALUES(?,?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
