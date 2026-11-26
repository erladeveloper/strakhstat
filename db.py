"""Работа с базой SQLite: схема, подключение, запись результатов разбора."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id           INTEGER PRIMARY KEY,
    dataset      TEXT NOT NULL,
    segment      TEXT NOT NULL,
    date         TEXT NOT NULL,          -- ГГГГ-ММ-ДД
    company      TEXT NOT NULL,          -- каноническое название (справочник синонимов)
    company_raw  TEXT,                   -- написание как в файле НБРК
    is_total_row INTEGER NOT NULL DEFAULT 0,
    l1           TEXT,
    l2           TEXT,
    l3           TEXT,
    indicator    TEXT NOT NULL,
    code         TEXT,
    col_order    INTEGER,
    is_aux       INTEGER NOT NULL DEFAULT 0,
    value        REAL,
    value_text   TEXT,
    source       TEXT,
    file_id      INTEGER
);
CREATE INDEX IF NOT EXISTS ix_rec_key  ON records(dataset, segment, date);
CREATE INDEX IF NOT EXISTS ix_rec_ind  ON records(dataset, indicator);
CREATE INDEX IF NOT EXISTS ix_rec_comp ON records(dataset, company);

CREATE TABLE IF NOT EXISTS files (
    id        INTEGER PRIMARY KEY,
    dataset   TEXT NOT NULL,
    year      INTEGER,
    title     TEXT,
    url       TEXT UNIQUE,
    segment   TEXT,
    status    TEXT,      -- ok / error / skipped
    records   INTEGER DEFAULT 0,
    sheets    INTEGER DEFAULT 0,
    error     TEXT,
    loaded_at TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

RECORD_FIELDS = (
    "dataset", "segment", "date", "company", "company_raw", "is_total_row", "l1", "l2", "l3",
    "indicator", "code", "col_order", "is_aux", "value", "value_text", "source", "file_id",
)


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with session() as conn:
        conn.executescript(SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(records)")}
        if "company_raw" not in cols:  # миграция баз, созданных до справочника компаний
            conn.execute("ALTER TABLE records ADD COLUMN company_raw TEXT")
        conn.execute("UPDATE records SET company_raw = company WHERE company_raw IS NULL")


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, None if value is None else str(value)),
    )


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def all_meta(conn):
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}


def upsert_file(conn, dataset, year, title, url, segment):
    """Регистрирует файл в журнале и возвращает его id."""
    row = conn.execute("SELECT id FROM files WHERE url = ?", (url,)).fetchone()
    if row:
        conn.execute(
            "UPDATE files SET dataset=?, year=?, title=?, segment=? WHERE id=?",
            (dataset, year, title, segment, row["id"]),
        )
        return row["id"]
    cur = conn.execute(
        "INSERT INTO files(dataset, year, title, url, segment, status) VALUES(?,?,?,?,?, 'pending')",
        (dataset, year, title, url, segment),
    )
    return cur.lastrowid


def finish_file(conn, file_id, status, records=0, sheets=0, error=None):
    conn.execute(
        "UPDATE files SET status=?, records=?, sheets=?, error=?, loaded_at=? WHERE id=?",
        (status, records, sheets, error, now_iso(), file_id),
    )


def replace_records(conn, records, file_id):
    """Записывает записи файла.

    Правило 5 из PRD: при совпадении (раздел, сегмент, дата) побеждает
    более новый файл — поэтому старые записи с тем же ключом удаляются.
    Загрузчик обрабатывает файлы от старых лет к новым.
    """
    if not records:
        return 0
    keys = {(r["dataset"], r["segment"], r["date"]) for r in records}
    for key in keys:
        conn.execute("DELETE FROM records WHERE dataset=? AND segment=? AND date=?", key)
    rows = []
    for r in records:
        r = dict(r)
        r["file_id"] = file_id
        r.setdefault("company_raw", r["company"])
        rows.append(tuple(r.get(f) for f in RECORD_FIELDS))
    conn.executemany(
        "INSERT INTO records(%s) VALUES(%s)" % (",".join(RECORD_FIELDS), ",".join("?" * len(RECORD_FIELDS))),
        rows,
    )
    return len(rows)


def remove_demo(conn):
    conn.execute("DELETE FROM records WHERE source LIKE 'DEMO%'")
    conn.execute("DELETE FROM files WHERE url LIKE 'demo://%'")
    set_meta(conn, "demo", "0")
