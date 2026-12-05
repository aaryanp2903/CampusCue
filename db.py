"""SQLite storage. Every query is scoped by chat_id so groups never mix.

Times are stored as UTC ISO strings ("2026-12-11T11:30:00+00:00"), which
sort correctly as text. Reminder 'sent' flags live in the database, so a
restart never loses or repeats a reminder.
"""
import sqlite3
from datetime import datetime, timezone

from config import DB_PATH, IST

SCHEMA = """
CREATE TABLE IF NOT EXISTS deadlines (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id       INTEGER NOT NULL,
    title         TEXT    NOT NULL,
    due_utc       TEXT    NOT NULL,
    created_by    INTEGER NOT NULL,
    created_name  TEXT,
    sent_evening  INTEGER NOT NULL DEFAULT 0,
    sent_2h       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_deadlines_chat ON deadlines(chat_id, due_utc);

CREATE TABLE IF NOT EXISTS pending (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id      INTEGER NOT NULL,
    user_id      INTEGER NOT NULL,
    user_name    TEXT,
    title        TEXT    NOT NULL,
    due_utc      TEXT    NOT NULL,
    created_utc  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS chats (
    chat_id            INTEGER PRIMARY KEY,
    last_summary_date  TEXT
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    with connect() as c:
        c.executescript(SCHEMA)


def to_utc_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def from_utc_str(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(IST)


def now_utc_str() -> str:
    return to_utc_str(datetime.now(timezone.utc))


# ---------- chats ----------
def register_chat(chat_id: int):
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO chats(chat_id) VALUES (?)", (chat_id,))


def all_chats():
    with connect() as c:
        return c.execute("SELECT * FROM chats").fetchall()


def set_summary_date(chat_id: int, date_str: str):
    with connect() as c:
        c.execute("UPDATE chats SET last_summary_date=? WHERE chat_id=?", (date_str, chat_id))


# ---------- pending confirmations ----------
def add_pending(chat_id, user_id, user_name, title, due_ist) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO pending(chat_id,user_id,user_name,title,due_utc,created_utc) "
            "VALUES (?,?,?,?,?,?)",
            (chat_id, user_id, user_name, title, to_utc_str(due_ist), now_utc_str()),
        )
        return cur.lastrowid


def pop_pending(pending_id: int, chat_id: int):
    with connect() as c:
        row = c.execute(
            "SELECT * FROM pending WHERE id=? AND chat_id=?", (pending_id, chat_id)
        ).fetchone()
        if row:
            c.execute("DELETE FROM pending WHERE id=?", (pending_id,))
        return row


def get_pending(pending_id: int, chat_id: int):
    with connect() as c:
        return c.execute(
            "SELECT * FROM pending WHERE id=? AND chat_id=?", (pending_id, chat_id)
        ).fetchone()


# ---------- deadlines ----------
def add_deadline(chat_id, title, due_ist, user_id, user_name, sent_evening, sent_2h) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO deadlines(chat_id,title,due_utc,created_by,created_name,"
            "sent_evening,sent_2h) VALUES (?,?,?,?,?,?,?)",
            (chat_id, title, to_utc_str(due_ist), user_id, user_name,
             int(sent_evening), int(sent_2h)),
        )
        return cur.lastrowid


def upcoming(chat_id: int, until_utc: str | None = None):
    sql = "SELECT * FROM deadlines WHERE chat_id=? AND due_utc>?"
    args = [chat_id, now_utc_str()]
    if until_utc:
        sql += " AND due_utc<=?"
        args.append(until_utc)
    with connect() as c:
        return c.execute(sql + " ORDER BY due_utc", args).fetchall()


def get_deadline(deadline_id: int, chat_id: int):
    with connect() as c:
        return c.execute(
            "SELECT * FROM deadlines WHERE id=? AND chat_id=?", (deadline_id, chat_id)
        ).fetchone()


def delete_deadline(deadline_id: int, chat_id: int) -> bool:
    with connect() as c:
        cur = c.execute("DELETE FROM deadlines WHERE id=? AND chat_id=?", (deadline_id, chat_id))
        return cur.rowcount > 0


def unsent_future():
    """All deadlines (any chat) that still have a reminder to send."""
    with connect() as c:
        return c.execute(
            "SELECT * FROM deadlines WHERE (sent_evening=0 OR sent_2h=0) ORDER BY due_utc"
        ).fetchall()


def mark_sent(deadline_id: int, column: str):
    assert column in ("sent_evening", "sent_2h")
    with connect() as c:
        c.execute(f"UPDATE deadlines SET {column}=1 WHERE id=?", (deadline_id,))


def cleanup(older_than_utc: str):
    with connect() as c:
        c.execute("DELETE FROM deadlines WHERE due_utc<?", (older_than_utc,))
        c.execute("DELETE FROM pending WHERE created_utc<?", (older_than_utc,))