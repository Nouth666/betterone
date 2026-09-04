import json
import time
from typing import Any, Optional

import aiosqlite

from config import ADMIN_IDS, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id      INTEGER PRIMARY KEY,
    username     TEXT,
    first_name   TEXT,
    last_name    TEXT,
    source       TEXT DEFAULT 'direct',
    created_at   INTEGER,
    last_active  INTEGER,
    is_blocked   INTEGER DEFAULT 0,
    starts       INTEGER DEFAULT 1,
    last_bot_msg INTEGER
);

CREATE TABLE IF NOT EXISTS sections (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id    INTEGER,
    title        TEXT NOT NULL,
    content_type TEXT DEFAULT 'text',
    text         TEXT DEFAULT '',
    media_id     TEXT DEFAULT '',
    media_group  TEXT DEFAULT '[]',
    buttons      TEXT DEFAULT '[]',
    position     INTEGER DEFAULT 0,
    is_active    INTEGER DEFAULT 1,
    created_at   INTEGER
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER,
    type       TEXT,
    target     TEXT,
    created_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type, created_at);
CREATE INDEX IF NOT EXISTS idx_events_user ON events(user_id);

CREATE TABLE IF NOT EXISTS admins (
    user_id  INTEGER PRIMARY KEY,
    added_at INTEGER,
    added_by INTEGER
);

CREATE TABLE IF NOT EXISTS broadcasts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    content_type TEXT,
    text         TEXT,
    media_id     TEXT,
    media_group  TEXT DEFAULT '[]',
    buttons      TEXT DEFAULT '[]',
    segment      TEXT DEFAULT 'all',
    status       TEXT DEFAULT 'draft',
    total        INTEGER DEFAULT 0,
    sent         INTEGER DEFAULT 0,
    failed       INTEGER DEFAULT 0,
    blocked      INTEGER DEFAULT 0,
    created_at   INTEGER,
    started_at   INTEGER,
    finished_at  INTEGER,
    scheduled_at INTEGER,
    created_by   INTEGER
);
"""

DEFAULT_SETTINGS = {
    "welcome_type": "text",
    "welcome_text": (
        "Приветственное сообщение пока не настроено.\n\n"
        "Откройте <b>/admin</b> → «Приветствие» и задайте свой текст."
    ),
    "welcome_media": "",
    "welcome_buttons": "[]",
    "back_text": "◀️ Назад",
    "menu_text": "🏠 В меню",
    "menu_columns": "1",
    "clean_chat": "0",
    "notify_new_user": "0",
    "tz_offset": "3",
    "broadcast_rate": "20",
    "bot_enabled": "1",
    "maintenance_text": "🛠 Бот временно на технических работах. Загляните чуть позже.",
}

_settings: dict[str, str] = {}


def now() -> int:
    return int(time.time())


def tz_seconds() -> int:
    try:
        return int(float(_settings.get("tz_offset", "3")) * 3600)
    except ValueError:
        return 3 * 3600


MIGRATIONS = (
    ("sections", "media_group", "TEXT DEFAULT '[]'"),
    ("broadcasts", "media_group", "TEXT DEFAULT '[]'"),
)


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.executescript(SCHEMA)
        for table, column, definition in MIGRATIONS:
            try:
                await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            except aiosqlite.OperationalError:
                pass  # колонка уже есть
        for key, value in DEFAULT_SETTINGS.items():
            await conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value)
            )
        await conn.commit()
        cur = await conn.execute("SELECT key, value FROM settings")
        for key, value in await cur.fetchall():
            _settings[key] = value


# ---------------------------------------------------------------- settings
def get(key: str, default: str = "") -> str:
    return _settings.get(key, DEFAULT_SETTINGS.get(key, default))


def get_int(key: str, default: int = 0) -> int:
    try:
        return int(float(get(key, str(default))))
    except (TypeError, ValueError):
        return default


async def set_setting(key: str, value: Any) -> None:
    value = str(value)
    _settings[key] = value
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await conn.commit()


# ------------------------------------------------------------------- users
async def upsert_user(user, source: str = "direct", count_start: bool = True) -> bool:
    """Returns True if the user is new."""
    ts = now()
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT user_id FROM users WHERE user_id = ?", (user.id,)
        )
        exists = await cur.fetchone()
        if exists:
            await conn.execute(
                "UPDATE users SET username = ?, first_name = ?, last_name = ?, "
                "last_active = ?, is_blocked = 0, starts = starts + ? WHERE user_id = ?",
                (
                    user.username,
                    user.first_name,
                    user.last_name,
                    ts,
                    1 if count_start else 0,
                    user.id,
                ),
            )
        else:
            await conn.execute(
                "INSERT INTO users(user_id, username, first_name, last_name, source, "
                "created_at, last_active) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (
                    user.id,
                    user.username,
                    user.first_name,
                    user.last_name,
                    source or "direct",
                    ts,
                    ts,
                ),
            )
        await conn.commit()
    return not exists


async def touch_user(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "UPDATE users SET last_active = ?, is_blocked = 0 WHERE user_id = ?",
            (now(), user_id),
        )
        await conn.commit()


async def set_blocked(user_id: int, blocked: bool = True) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "UPDATE users SET is_blocked = ? WHERE user_id = ?",
            (1 if blocked else 0, user_id),
        )
        await conn.commit()


async def set_last_bot_msg(user_id: int, message_id: Optional[int]) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "UPDATE users SET last_bot_msg = ? WHERE user_id = ?", (message_id, user_id)
        )
        await conn.commit()


async def get_last_bot_msg(user_id: int) -> Optional[int]:
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT last_bot_msg FROM users WHERE user_id = ?", (user_id,)
        )
        row = await cur.fetchone()
    return row[0] if row else None


async def log_event(user_id: int, type_: str, target: str = "") -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO events(user_id, type, target, created_at) VALUES(?, ?, ?, ?)",
            (user_id, type_, str(target), now()),
        )
        await conn.commit()


# ---------------------------------------------------------------- sections
def _row_to_section(row) -> dict:
    section = dict(row)
    for field in ("buttons", "media_group"):
        try:
            section[field] = json.loads(section.get(field) or "[]")
        except (json.JSONDecodeError, TypeError):
            section[field] = []
    return section


async def get_sections(parent_id: Optional[int] = None, only_active: bool = False) -> list[dict]:
    query = "SELECT * FROM sections WHERE parent_id IS ?"
    params: list = [parent_id]
    if only_active:
        query += " AND is_active = 1"
    query += " ORDER BY position, id"
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(query, params)
        rows = await cur.fetchall()
    return [_row_to_section(r) for r in rows]


async def get_section(section_id: int) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT * FROM sections WHERE id = ?", (section_id,))
        row = await cur.fetchone()
    return _row_to_section(row) if row else None


async def all_sections() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT * FROM sections ORDER BY position, id")
        rows = await cur.fetchall()
    return [_row_to_section(r) for r in rows]


async def create_section(title: str, parent_id: Optional[int] = None) -> int:
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM sections WHERE parent_id IS ?",
            (parent_id,),
        )
        position = (await cur.fetchone())[0]
        cur = await conn.execute(
            "INSERT INTO sections(parent_id, title, position, created_at) VALUES(?, ?, ?, ?)",
            (parent_id, title, position, now()),
        )
        await conn.commit()
        return cur.lastrowid


async def update_section(section_id: int, **fields) -> None:
    if not fields:
        return
    for field in ("buttons", "media_group"):
        if field in fields and not isinstance(fields[field], str):
            fields[field] = json.dumps(fields[field], ensure_ascii=False)
    keys = ", ".join(f"{k} = ?" for k in fields)
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            f"UPDATE sections SET {keys} WHERE id = ?", (*fields.values(), section_id)
        )
        await conn.commit()


async def delete_section(section_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        stack = [section_id]
        while stack:
            current = stack.pop()
            cur = await conn.execute(
                "SELECT id FROM sections WHERE parent_id = ?", (current,)
            )
            stack.extend(r[0] for r in await cur.fetchall())
            await conn.execute("DELETE FROM sections WHERE id = ?", (current,))
        await conn.commit()


async def move_section(section_id: int, direction: int) -> None:
    section = await get_section(section_id)
    if not section:
        return
    siblings = await get_sections(section["parent_id"])
    index = next((i for i, s in enumerate(siblings) if s["id"] == section_id), None)
    if index is None:
        return
    target = index + direction
    if target < 0 or target >= len(siblings):
        return
    siblings[index], siblings[target] = siblings[target], siblings[index]
    async with aiosqlite.connect(DB_PATH) as conn:
        for position, item in enumerate(siblings, start=1):
            await conn.execute(
                "UPDATE sections SET position = ? WHERE id = ?", (position, item["id"])
            )
        await conn.commit()


# ------------------------------------------------------------------ admins
async def is_admin(user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
        return await cur.fetchone() is not None


async def add_admin(user_id: int, added_by: int) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT OR IGNORE INTO admins(user_id, added_at, added_by) VALUES(?, ?, ?)",
            (user_id, now(), added_by),
        )
        await conn.commit()


async def remove_admin(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        await conn.commit()


async def list_admins() -> list[int]:
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute("SELECT user_id FROM admins ORDER BY added_at")
        rows = await cur.fetchall()
    return [r[0] for r in rows]


async def admin_ids() -> list[int]:
    return sorted(set(ADMIN_IDS) | set(await list_admins()))


# -------------------------------------------------------------- broadcasts
async def create_broadcast(**fields) -> int:
    fields.setdefault("created_at", now())
    fields.setdefault("status", "draft")
    keys = ", ".join(fields)
    placeholders = ", ".join("?" for _ in fields)
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(
            f"INSERT INTO broadcasts({keys}) VALUES({placeholders})",
            tuple(fields.values()),
        )
        await conn.commit()
        return cur.lastrowid


async def update_broadcast(broadcast_id: int, **fields) -> None:
    if not fields:
        return
    keys = ", ".join(f"{k} = ?" for k in fields)
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            f"UPDATE broadcasts SET {keys} WHERE id = ?",
            (*fields.values(), broadcast_id),
        )
        await conn.commit()


async def get_broadcast(broadcast_id: int) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT * FROM broadcasts WHERE id = ?", (broadcast_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def recent_broadcasts(limit: int = 10) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT * FROM broadcasts WHERE status != 'draft' "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def due_broadcasts() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT * FROM broadcasts WHERE status = 'scheduled' AND scheduled_at <= ?",
            (now(),),
        )
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


SEGMENTS = {
    "all": ("Все пользователи", "1 = 1"),
    "active": ("Активные (7 дней)", "last_active >= strftime('%s','now') - 604800"),
    "sleeping": ("Не заходили 7+ дней", "last_active < strftime('%s','now') - 604800"),
    "alive": ("Не заблокировали бота", "is_blocked = 0"),
    "new7": ("Пришли за 7 дней", "created_at >= strftime('%s','now') - 604800"),
}


async def segment_users(segment: str) -> list[tuple]:
    """Returns (user_id, first_name, last_name, username) for a segment."""
    condition = SEGMENTS.get(segment, SEGMENTS["all"])[1]
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT user_id, first_name, last_name, username FROM users "
            f"WHERE is_blocked = 0 AND ({condition})"
        )
        rows = await cur.fetchall()
    return list(rows)


async def segment_count(segment: str) -> int:
    condition = SEGMENTS.get(segment, SEGMENTS["all"])[1]
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(
            f"SELECT COUNT(*) FROM users WHERE is_blocked = 0 AND ({condition})"
        )
        return (await cur.fetchone())[0]


# ------------------------------------------------------------------- stats
async def scalar(query: str, params: tuple = ()) -> int:
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(query, params)
        row = await cur.fetchone()
    return row[0] if row and row[0] is not None else 0


async def fetch(query: str, params: tuple = ()) -> list[tuple]:
    async with aiosqlite.connect(DB_PATH) as conn:
        cur = await conn.execute(query, params)
        return list(await cur.fetchall())
