"""Kho dữ liệu SQLite cho accounts / proxies / profiles / settings / monitor.

Trường nhạy cảm (mật khẩu, số thẻ, CVV, token, webhook) được mã hoá DPAPI
trước khi ghi, nên file .db bị copy đi vẫn không đọc được nội dung.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import dpapi
from .db import Database, new_id

DEFAULT_SETTINGS: dict[str, Any] = {
    "webhook_url": "",
    "auto_confirm": True,
    "headless": False,
    "timeout_request": 15,
    "monitor_cycle": 5.0,
    "login_before_min": 4.0,
    "wait_3ds": 180,
    "wait_card_next": 45,
    "wait_checkout": 45,
    "discord_token": "",
}

DEFAULT_MONITOR: dict[str, Any] = {
    "channels": [],
    "auto_start": False,
    "keywords_any": [],
    "keywords_all": [],
    "keywords_out_of_stock": ["Out of Stock", "在庫なし", "no_inventory_sign"],
    "keywords_exclude": [],
    "auto_task": False,
    "account_ids": [],
    "mode": "Auto Checkout (tự bấm xác nhận)",
    "quantity": 1,
    "max_quantity": True,
    "max_price": 0,
    "dedupe_seconds": 60,
    "hold_accounts": False,
    "hold_max": 3,
    "sound": True,
}

DEFAULT_STORE: dict[str, Any] = {
    "accounts": [],
    "proxies": [],
    "profiles": [],
    "settings": DEFAULT_SETTINGS,
    "monitor": DEFAULT_MONITOR,
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _col(row: Any, name: str, default: Any = None) -> Any:
    """Đọc cột có thể chưa tồn tại (DB cũ chưa migrate xong)."""
    try:
        return row[name]
    except (IndexError, KeyError):
        return default


class Store:
    """Bọc Database, giữ nguyên API cũ để phần còn lại của app không phải đổi."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.db = Database(path)
        self._lock = threading.RLock()
        self._migrate_json_if_needed()
        self._ensure_defaults()

    # ---------------------------------------------------------------- khởi tạo
    def _migrate_json_if_needed(self) -> None:
        """Lần chạy đầu: nhập `data/store.json` cũ (nếu có) rồi đổi tên nó."""
        if self.db.get_meta("json_migrated") == "1":
            return
        legacy = self.db.path.parent / "store.json"
        if legacy.exists():
            try:
                raw = json.loads(legacy.read_text(encoding="utf-8"))
                for acc in raw.get("accounts") or []:
                    payload = dict(acc)
                    payload.setdefault("id", new_id())
                    if payload.get("password"):
                        payload["password"] = dpapi.unprotect(payload["password"])
                    self.upsert_account(payload, _raw=True)
                for p in raw.get("proxies") or []:
                    if not p.get("account_id"):
                        continue
                    self.db.exec(
                        """INSERT OR REPLACE INTO proxies(account_id, kind, host, port, username, password, label,
                               test_ok, test_ip, test_ms, test_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            p["account_id"],
                            p.get("kind", "http"),
                            p.get("host", ""),
                            p.get("port", ""),
                            p.get("username", ""),
                            p.get("password", ""),
                            p.get("label", ""),
                            None,
                            "",
                            None,
                            "",
                        ),
                    )
                for prof in raw.get("profiles") or []:
                    payload = dict(prof)
                    for k in ("card_number", "card_exp", "cvv"):
                        payload[k] = dpapi.unprotect(payload.get(k, ""))
                    self.upsert_profile(payload)
                if isinstance(raw.get("settings"), dict):
                    self.update_settings(raw["settings"])
                if isinstance(raw.get("monitor"), dict):
                    self.update_monitor(raw["monitor"])
                legacy.rename(legacy.with_suffix(".json.migrated"))
            except Exception:
                pass
        self.db.set_meta("json_migrated", "1")

    def _ensure_defaults(self) -> None:
        if not self.db.get_meta("settings"):
            self.db.set_meta("settings", json.dumps(DEFAULT_SETTINGS))
        if not self.db.get_meta("monitor"):
            self.db.set_meta("monitor", json.dumps(DEFAULT_MONITOR))

    # ---------------------------------------------------------------- accounts
    def _acc_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "email": row["email"],
            "password": row["password"],
            "profile": row["profile"],
            "proxy_id": row["proxy_id"],
            "enabled": bool(row["enabled"]),
            "note": row["note"],
        }

    def accounts(self) -> list[dict[str, Any]]:
        rows = self.db.rows("SELECT * FROM accounts ORDER BY created_at, name")
        out = []
        for r in rows:
            acc = self._acc_row(r)
            real = dpapi.unprotect(acc["password"])
            acc["has_password"] = bool(real)
            acc["password"] = dpapi.mask(real, 0)
            out.append(acc)
        return out

    def account(self, account_id: str) -> dict[str, Any] | None:
        row = self.db.row("SELECT * FROM accounts WHERE id = ?", (account_id,))
        if not row:
            return None
        acc = self._acc_row(row)
        real = dpapi.unprotect(acc["password"])
        acc["has_password"] = bool(real)
        acc["password"] = dpapi.mask(real, 0)
        return acc

    def upsert_account(self, payload: dict[str, Any], _raw: bool = False) -> dict[str, Any]:
        with self._lock:
            account_id = payload.get("id") or new_id()
            exists = self.db.row("SELECT id FROM accounts WHERE id = ?", (account_id,))
            if not exists:
                name = payload.get("name") or f"acc{len(self.accounts()) + 1}"
                self.db.exec(
                    """INSERT INTO accounts(id, name, email, password, profile, proxy_id, enabled, note, created_at, updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        account_id,
                        name,
                        payload.get("email", ""),
                        dpapi.protect(payload.get("password", "") or ""),
                        payload.get("profile", ""),
                        payload.get("proxy_id", ""),
                        1 if payload.get("enabled", True) else 0,
                        payload.get("note", ""),
                        _now(),
                        _now(),
                    ),
                )
            else:
                sets, args = [], []
                for key in ("name", "email", "profile", "proxy_id", "note"):
                    if key in payload:
                        sets.append(f"{key} = ?")
                        args.append(payload[key])
                if payload.get("password") and not dpapi.is_masked(payload["password"]):
                    sets.append("password = ?")
                    args.append(dpapi.protect(payload["password"]))
                if "enabled" in payload:
                    sets.append("enabled = ?")
                    args.append(1 if payload["enabled"] else 0)
                if sets:
                    sets.append("updated_at = ?")
                    args.extend([_now(), account_id])
                    self.db.exec(f"UPDATE accounts SET {', '.join(sets)} WHERE id = ?", tuple(args))
            return self.account(account_id) or {}

    def delete_account(self, account_id: str) -> bool:
        with self._lock:
            exists = self.db.row("SELECT id FROM accounts WHERE id = ?", (account_id,))
            if not exists:
                return False
            with self.db.transaction() as conn:
                conn.execute("DELETE FROM proxies WHERE account_id = ?", (account_id,))
                conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            return True

    def toggle_account(self, account_id: str) -> dict[str, Any] | None:
        row = self.db.row("SELECT enabled FROM accounts WHERE id = ?", (account_id,))
        if not row:
            return None
        self.db.exec("UPDATE accounts SET enabled = ?, updated_at = ? WHERE id = ?", (0 if row["enabled"] else 1, _now(), account_id))
        return self.account(account_id)

    def account_secret(self, account_id: str) -> dict[str, Any]:
        """Nội bộ: email + mật khẩu đã giải mã."""
        row = self.db.row("SELECT * FROM accounts WHERE id = ?", (account_id,))
        if not row:
            return {}
        return {
            "name": row["name"],
            "email": row["email"],
            "password": dpapi.unprotect(row["password"]),
            "profile": row["profile"],
        }

    # ---------------------------------------------------------------- proxies
    def _proxy_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["account_id"],
            "account_id": row["account_id"],
            "kind": row["kind"],
            "host": row["host"],
            "port": row["port"],
            "username": row["username"],
            "password": row["password"],
            "label": row["label"] or f"{row['host']}:{row['port']}",
            "test": {
                "ok": None if row["test_ok"] is None else bool(row["test_ok"]),
                "ip": row["test_ip"] or "",
                "ms": row["test_ms"],
                "at": row["test_at"] or "",
            },
            # Kiểm tra riêng với yodobashi.com: proxy sống chưa chắc vào được site
            "site": {
                "ok": None if _col(row, "site_ok") is None else bool(_col(row, "site_ok")),
                "status": _col(row, "site_status"),
                "at": _col(row, "site_at") or "",
            },
        }

    def proxies(self) -> list[dict[str, Any]]:
        rows = self.db.rows("SELECT * FROM proxies ORDER BY account_id")
        out = []
        for r in rows:
            p = self._proxy_row(r)
            p["password"] = dpapi.mask(dpapi.unprotect(p["password"]), 0)
            out.append(p)
        return out

    def proxy_for(self, account_id: str) -> dict[str, Any] | None:
        row = self.db.row("SELECT * FROM proxies WHERE account_id = ?", (account_id,))
        if not row:
            return None
        p = self._proxy_row(row)
        p["password"] = dpapi.mask(dpapi.unprotect(p["password"]), 0)
        return p

    def set_proxy(self, account_id: str, raw: str) -> dict[str, Any]:
        parsed = parse_proxy(raw)
        self.db.exec(
            """INSERT INTO proxies(account_id, kind, host, port, username, password, label,
                   test_ok, test_ip, test_ms, test_at)
               VALUES(?,?,?,?,?,?,?,NULL,'',NULL,'')
               ON CONFLICT(account_id) DO UPDATE SET
                   kind = excluded.kind, host = excluded.host, port = excluded.port,
                   username = excluded.username, password = excluded.password, label = excluded.label,
                   test_ok = NULL, test_ip = '', test_ms = NULL, test_at = ''""",
            (
                account_id,
                parsed["kind"],
                parsed["host"],
                parsed["port"],
                parsed["username"],
                dpapi.protect(parsed["password"]),
                parsed["label"],
            ),
        )
        return self.proxy_for(account_id) or {}

    def delete_proxy(self, account_id: str) -> bool:
        row = self.db.row("SELECT account_id FROM proxies WHERE account_id = ?", (account_id,))
        if not row:
            return False
        self.db.exec("DELETE FROM proxies WHERE account_id = ?", (account_id,))
        return True

    def delete_blocked_proxies(self) -> list[str]:
        """Xoá proxy đã test và bị site chặn (site_ok = 0).

        Proxy chưa test (site_ok IS NULL) được giữ lại — chưa test không có
        nghĩa là hỏng. Chỉ xoá cái đã có bằng chứng bị chặn.
        """
        rows = self.db.rows("SELECT account_id FROM proxies WHERE site_ok = 0")
        ids = [r["account_id"] for r in rows]
        if ids:
            self.db.exec("DELETE FROM proxies WHERE site_ok = 0")
        return ids

    def proxy_secret(self, account_id: str) -> dict[str, Any] | None:
        row = self.db.row("SELECT * FROM proxies WHERE account_id = ?", (account_id,))
        if not row:
            return None
        p = self._proxy_row(row)
        p["password"] = dpapi.unprotect(p["password"])
        return p

    def save_proxy_test(self, account_id: str, ok: bool, ip: str, ms: int | None) -> None:
        self.db.exec(
            "UPDATE proxies SET test_ok = ?, test_ip = ?, test_ms = ?, test_at = ? WHERE account_id = ?",
            (1 if ok else 0, ip or "", ms, time.strftime("%Y-%m-%d %H:%M:%S"), account_id),
        )

    def save_proxy_site(self, account_id: str, ok: bool, status: int | None) -> None:
        """Lưu kết quả kiểm tra riêng với yodobashi.com."""
        self.db.exec(
            "UPDATE proxies SET site_ok = ?, site_status = ?, site_at = ? WHERE account_id = ?",
            (1 if ok else 0, status, time.strftime("%Y-%m-%d %H:%M:%S"), account_id),
        )

    # ---------------------------------------------------------------- profiles
    def profiles(self) -> list[dict[str, Any]]:
        rows = self.db.rows("SELECT * FROM profiles ORDER BY name")
        out = []
        for r in rows:
            card = dpapi.unprotect(r["card_number"])
            out.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "card_number": dpapi.mask(card, 4),
                    "card_exp": dpapi.mask(dpapi.unprotect(r["card_exp"]), 0),
                    "has_cvv": bool(r["cvv"]),
                    "note": r["note"],
                }
            )
        return out

    def profile_secret(self, profile_id: str) -> dict[str, Any] | None:
        row = self.db.row("SELECT * FROM profiles WHERE id = ?", (profile_id,))
        if not row:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "card_number": dpapi.unprotect(row["card_number"]),
            "card_exp": dpapi.unprotect(row["card_exp"]),
            "cvv": dpapi.unprotect(row["cvv"]),
            "note": row["note"],
        }

    def profile_by_name(self, name: str) -> dict[str, Any] | None:
        row = self.db.row("SELECT id FROM profiles WHERE name = ?", (name,))
        return self.profile_secret(row["id"]) if row else None

    def upsert_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            profile_id = payload.get("id") or new_id()
            exists = self.db.row("SELECT id FROM profiles WHERE id = ?", (profile_id,))
            if not exists:
                self.db.exec(
                    "INSERT INTO profiles(id, name, card_number, card_exp, cvv, note) VALUES(?,?,?,?,?,?)",
                    (
                        profile_id,
                        payload.get("name", ""),
                        dpapi.protect(payload.get("card_number", "") or ""),
                        dpapi.protect(payload.get("card_exp", "") or ""),
                        dpapi.protect(payload.get("cvv", "") or ""),
                        payload.get("note", ""),
                    ),
                )
            else:
                sets, args = [], []
                if "name" in payload:
                    sets.append("name = ?")
                    args.append(payload["name"])
                if "note" in payload:
                    sets.append("note = ?")
                    args.append(payload["note"])
                for key in ("card_number", "card_exp", "cvv"):
                    if payload.get(key) and not dpapi.is_masked(payload[key]):
                        sets.append(f"{key} = ?")
                        args.append(dpapi.protect(payload[key]))
                if sets:
                    args.append(profile_id)
                    self.db.exec(f"UPDATE profiles SET {', '.join(sets)} WHERE id = ?", tuple(args))
            out = self.profile_secret(profile_id) or {}
            out.pop("card_number", None)
            out.pop("card_exp", None)
            out.pop("cvv", None)
            return out

    def delete_profile(self, profile_id: str) -> bool:
        row = self.db.row("SELECT id FROM profiles WHERE id = ?", (profile_id,))
        if not row:
            return False
        self.db.exec("DELETE FROM profiles WHERE id = ?", (profile_id,))
        return True

    # ---------------------------------------------------------------- kv settings
    def _kv(self, scope: str) -> dict[str, Any]:
        row = self.db.row("SELECT value FROM kv WHERE scope = ? AND key = ''", (scope,))
        if not row or not row["value"]:
            return {}
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return {}

    def _kv_set(self, scope: str, data: dict[str, Any]) -> None:
        self.db.exec(
            "INSERT INTO kv(scope, key, value) VALUES(?, '', ?) ON CONFLICT(scope, key) DO UPDATE SET value = excluded.value",
            (scope, json.dumps(data, ensure_ascii=False)),
        )

    # ---------------------------------------------------------------- settings
    def settings(self) -> dict[str, Any]:
        data = {**DEFAULT_SETTINGS, **self._kv("settings")}
        data["webhook_url"] = dpapi.unprotect(data.get("webhook_url", ""))
        token = dpapi.unprotect(data.get("discord_token", ""))
        data["discord_token"] = dpapi.mask(token, 4)
        data["has_discord_token"] = bool(token)
        data["has_webhook"] = bool(data.get("webhook_url"))
        return data

    def settings_raw(self) -> dict[str, Any]:
        return {**DEFAULT_SETTINGS, **self._kv("settings")}

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = {**DEFAULT_SETTINGS, **self._kv("settings")}
            for key in (
                "auto_confirm",
                "headless",
                "timeout_request",
                "monitor_cycle",
                "login_before_min",
                "wait_3ds",
                "wait_card_next",
                "wait_checkout",
            ):
                if key in payload and payload[key] is not None:
                    cur[key] = payload[key]
            hook = str(payload.get("webhook_url") or "")
            if hook and not dpapi.is_masked(hook):
                cur["webhook_url"] = dpapi.protect(hook)
            token = str(payload.get("discord_token") or "")
            if token and not dpapi.is_masked(token):
                cur["discord_token"] = dpapi.protect(token)
            self._kv_set("settings", cur)
            return self.settings()

    def discord_token(self) -> str:
        return dpapi.unprotect(self._kv("settings").get("discord_token", ""))

    # ---------------------------------------------------------------- monitor
    def monitor(self) -> dict[str, Any]:
        return {**DEFAULT_MONITOR, **self._kv("monitor")}

    def update_monitor(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = {**DEFAULT_MONITOR, **self._kv("monitor")}
            for key, value in payload.items():
                if key in DEFAULT_MONITOR:
                    cur[key] = value
            self._kv_set("monitor", cur)
            return self.monitor()

    # ---------------------------------------------------------------- runs / events
    def save_run(self, run: dict[str, Any]) -> None:
        """Ghi/ghi đè một lượt chạy vào bảng runs."""
        self.db.exec(
            """INSERT INTO runs(id, account_id, account_name, product_url, status, step, result,
                   source, options, started_at, ended_at, elapsed)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                   status = excluded.status, step = excluded.step, result = excluded.result,
                   ended_at = excluded.ended_at, elapsed = excluded.elapsed""",
            (
                run.get("id", ""),
                run.get("account_id", ""),
                run.get("account_name", ""),
                run.get("product_url", ""),
                run.get("status", ""),
                run.get("step", ""),
                json.dumps(run.get("result") or {}, ensure_ascii=False),
                run.get("source", "tasks"),
                json.dumps(run.get("options") or {}, ensure_ascii=False),
                run.get("started_at", ""),
                run.get("ended_at", ""),
                int(run.get("elapsed") or 0),
            ),
        )

    def runs(self, limit: int = 200, account_id: str = "") -> list[dict[str, Any]]:
        if account_id:
            rows = self.db.rows(
                "SELECT * FROM runs WHERE account_id = ? ORDER BY started_at DESC LIMIT ?", (account_id, limit)
            )
        else:
            rows = self.db.rows("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,))
        out = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "account_id": r["account_id"],
                    "account": r["account_name"],
                    "product_url": r["product_url"],
                    "status": r["status"],
                    "step": r["step"],
                    "result": _loads(r["result"]),
                    "source": r["source"],
                    "options": _loads(r["options"]),
                    "started_at": r["started_at"],
                    "ended_at": r["ended_at"],
                    "elapsed": r["elapsed"],
                }
            )
        return out

    def run_stats(self) -> dict[str, Any]:
        total = self.db.scalar("SELECT COUNT(*) FROM runs", default=0) or 0
        ordered = self.db.scalar("SELECT COUNT(*) FROM runs WHERE status = 'done'", default=0) or 0
        failed = self.db.scalar("SELECT COUNT(*) FROM runs WHERE status = 'error'", default=0) or 0
        by_status: dict[str, int] = {}
        for r in self.db.rows("SELECT status, COUNT(*) AS n FROM runs GROUP BY status"):
            by_status[r["status"]] = r["n"]
        return {"total": total, "ordered": ordered, "failed": failed, "by_status": by_status}

    def log_event(self, kind: str, payload: dict[str, Any] | None = None, ref: str = "") -> None:
        self.db.exec(
            "INSERT INTO events(kind, ref, payload, at) VALUES(?,?,?,?)",
            (kind, ref, json.dumps(payload or {}, ensure_ascii=False), _now()),
        )

    def events(self, kind: str = "", limit: int = 100) -> list[dict[str, Any]]:
        if kind:
            rows = self.db.rows("SELECT * FROM events WHERE kind = ? ORDER BY id DESC LIMIT ?", (kind, limit))
        else:
            rows = self.db.rows("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
        return [
            {"id": r["id"], "kind": r["kind"], "ref": r["ref"], "payload": _loads(r["payload"]), "at": r["at"]}
            for r in rows
        ]

    # ---------------------------------------------------------------- backup
    def backup_to(self, target: Path | str) -> Path:
        """Sao lưu nóng an toàn (API backup của SQLite)."""
        dest = Path(target)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            out = __import__("sqlite3").connect(str(dest))
            try:
                self.db.conn.backup(out)
            finally:
                out.close()
        return dest

    def stats(self) -> dict[str, int]:
        return {
            "accounts": self.db.scalar("SELECT COUNT(*) FROM accounts", default=0) or 0,
            "proxies": self.db.scalar("SELECT COUNT(*) FROM proxies", default=0) or 0,
            "profiles": self.db.scalar("SELECT COUNT(*) FROM profiles", default=0) or 0,
            "runs": self.db.scalar("SELECT COUNT(*) FROM runs", default=0) or 0,
            "events": self.db.scalar("SELECT COUNT(*) FROM events", default=0) or 0,
        }


def _loads(raw: str) -> Any:
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}


def parse_proxy(raw: str) -> dict[str, Any]:
    """Chấp nhận `host:port:user:pass`, `user:pass@host:port`, URL http/socks5."""
    raw = (raw or "").strip()
    kind = "http"
    lower = raw.lower()
    for scheme in ("socks5", "socks4", "http", "https"):
        if lower.startswith(scheme + "://"):
            kind = "socks5" if scheme in ("socks5", "socks4") else "http"
            raw = raw[len(scheme) + 3:]
            break

    username = password = ""
    if "@" in raw:
        cred, raw = raw.rsplit("@", 1)
        if ":" in cred:
            username, password = cred.split(":", 1)
        else:
            username = cred

    parts = raw.split(":")
    host = parts[0] if parts else ""
    port = parts[1] if len(parts) > 1 else ""
    if not username and len(parts) >= 4:
        username, password = parts[2], ":".join(parts[3:])
    if not password and len(parts) == 3:
        password = parts[2]

    label = f"{host}:{port}"
    if username:
        label = f"{username}@{label}"
    return {
        "kind": kind,
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "label": label,
    }
