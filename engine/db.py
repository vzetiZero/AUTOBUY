"""Lớp truy cập SQLite: một file, không cần server, an toàn khi nhiều thread.

SQLite là lựa chọn phù hợp cho app desktop cá nhân:
- Có sẵn trong Python (không phải cài thêm), không cần chạy daemon.
- Ghi nguyên tử + WAL nên không mất dữ liệu khi app tắt đột ngột.
- Truy vấn nhanh khi danh sách tài khoản/log lớn dần.
- Sao lưu/chuyển máy chỉ cần copy 1 file `data/yodobashi.db`.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("AB_DATA_DIR", ROOT / "data"))
DB_FILE = Path(os.environ.get("AB_DB_FILE", DATA_DIR / "yodobashi.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS accounts (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL DEFAULT '',
    email      TEXT NOT NULL DEFAULT '',
    password   TEXT NOT NULL DEFAULT '',
    profile    TEXT NOT NULL DEFAULT '',
    proxy_id   TEXT NOT NULL DEFAULT '',
    enabled    INTEGER NOT NULL DEFAULT 1,
    note       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS proxies (
    account_id TEXT PRIMARY KEY,
    kind       TEXT NOT NULL DEFAULT 'http',
    host       TEXT NOT NULL DEFAULT '',
    port       TEXT NOT NULL DEFAULT '',
    username   TEXT NOT NULL DEFAULT '',
    password   TEXT NOT NULL DEFAULT '',
    label      TEXT NOT NULL DEFAULT '',
    test_ok    INTEGER,
    test_ip    TEXT NOT NULL DEFAULT '',
    test_ms    INTEGER,
    test_at    TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS profiles (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT '',
    card_number TEXT NOT NULL DEFAULT '',
    card_exp    TEXT NOT NULL DEFAULT '',
    cvv         TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS kv (
    scope TEXT NOT NULL,
    key   TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (scope, key)
);

CREATE INDEX IF NOT EXISTS idx_accounts_email ON accounts(email);
CREATE INDEX IF NOT EXISTS idx_accounts_name  ON accounts(name);
"""

SCHEMA_VERSION = "2"


class Database:
    """Một kết nối dùng chung, bảo vệ bằng RLock (đủ cho quy mô app này)."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or DB_FILE)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=20)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)
            self.set_meta("schema_version", SCHEMA_VERSION)
            self.conn.commit()

    # ---------- truy vấn ----------
    def rows(self, sql: str, args: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return list(self.conn.execute(sql, args).fetchall())

    def row(self, sql: str, args: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def scalar(self, sql: str, args: Sequence[Any] = (), default: Any = None) -> Any:
        r = self.row(sql, args)
        return r[0] if r is not None else default

    def exec(self, sql: str, args: Sequence[Any] = ()) -> None:
        with self.lock, self.conn:
            self.conn.execute(sql, args)

    def executemany(self, sql: str, seq: Iterable[Sequence[Any]]) -> None:
        with self.lock, self.conn:
            self.conn.executemany(sql, seq)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    # ---------- meta ----------
    def get_meta(self, key: str, default: str = "") -> str:
        return self.scalar("SELECT value FROM meta WHERE key = ?", (key,), default) or default

    def set_meta(self, key: str, value: str) -> None:
        self.exec("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    def close(self) -> None:
        with self.lock:
            self.conn.close()


def new_id() -> str:
    import uuid

    return uuid.uuid4().hex[:8]
