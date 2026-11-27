"""Nghiệp vụ monitor Discord: cấu hình, vòng đời, hàng đợi link, tự tạo task."""
from __future__ import annotations

import json
import threading
import time
from typing import Any

from .. import discord_monitor
from ..errors import ServiceError
from ..store import Store

Log = Any


class MonitorService:
    def __init__(self, store: Store, tasks: Any = None, settings: Any = None, logs: Any = None) -> None:
        self.store = store
        self.tasks = tasks
        self.settings = settings
        self.logs = logs
        self._monitor: discord_monitor.Monitor | None = None
        self._lock = threading.RLock()
        self._queue: list[dict[str, Any]] = []
        self._history: list[dict[str, Any]] = []
        self._dry = False

    # ---------------------------------------------------------------- cấu hình
    def config(self) -> dict[str, Any]:
        return self.store.monitor()

    def update_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = dict(payload or {})
        self._validate(data)
        saved = self.store.update_monitor(data)
        return saved

    def _validate(self, data: dict[str, Any]) -> None:
        if "channels" in data:
            channels = data["channels"] or []
            if not isinstance(channels, list):
                raise ServiceError("channels phải là danh sách.")
            clean = []
            for c in channels:
                if isinstance(c, str):
                    clean.append({"id": c, "name": c})
                elif isinstance(c, dict) and c.get("id"):
                    clean.append(
                        {
                            "id": str(c["id"]),
                            "name": c.get("name") or str(c["id"]),
                            "guild": c.get("guild") or "",
                        }
                    )
                else:
                    raise ServiceError("Mỗi kênh phải có id.")
            data["channels"] = clean
        if "account_ids" in data and not isinstance(data["account_ids"], list):
            raise ServiceError("account_ids phải là danh sách.")
        if "dedupe_seconds" in data:
            try:
                data["dedupe_seconds"] = max(0, int(data["dedupe_seconds"]))
            except (TypeError, ValueError) as exc:
                raise ServiceError("dedupe_seconds phải là số.") from exc
        if "quantity" in data:
            try:
                data["quantity"] = max(1, int(data["quantity"]))
            except (TypeError, ValueError) as exc:
                raise ServiceError("quantity phải là số.") from exc

    # ---------------------------------------------------------------- trạng thái
    def state(self) -> dict[str, Any]:
        cfg = self.config()
        mon = self._monitor
        running = bool(mon and mon.running)
        payload = dict(cfg)
        payload["running"] = running
        payload["user"] = mon.user if mon else ""
        payload["stats"] = (
            dict(mon.stats) if mon else {"scanned": 0, "filtered": 0, "links": 0}
        )
        payload["held"] = self.tasks.held() if self.tasks else []
        payload["queue"] = list(self._queue[-20:])
        payload["history"] = list(self._history[-20:])
        payload["has_token"] = bool(self.store.discord_token())
        payload["dry"] = self._dry
        return payload

    # ---------------------------------------------------------------- vòng đời
    def start(self, dry: bool = False, token: str = "") -> dict[str, Any]:
        if token:
            self.store.update_settings({"discord_token": token})
        token_value = self.store.discord_token()
        if not token_value:
            raise ServiceError("Chưa lưu Discord token.")

        with self._lock:
            if self._monitor and self._monitor.running:
                return {"ok": True, "already": True, "dry": dry}

            cfg = self.config()
            def on_link(link: dict[str, Any]) -> None:
                self._on_link(link, cfg)

            mon = discord_monitor.Monitor(
                token_value,
                cfg,
                log=lambda lv, tx: self._log(lv, tx),
                on_link=on_link,
            )
            try:
                mon.start()
            except Exception as exc:  # noqa: BLE001
                raise ServiceError(str(exc)) from exc
            self._monitor = mon
            self._dry = dry
        self._log("ok", f"Monitor bật (dry={dry}).")
        self.store.log_event("monitor.start", {"dry": dry})
        # "Treo sẵn account": mở Chrome + đăng nhập trước để link nổ là mua ngay
        if cfg.get("hold_accounts") and self.tasks:
            ids = [a for a in (cfg.get("account_ids") or []) if a]
            if ids:
                try:
                    held = self.tasks.start_hold(ids, int(cfg.get("hold_max") or 3))
                    self._log("ok", f"Treo sẵn {len(held.get('held', []))} account.")
                except Exception as exc:  # noqa: BLE001
                    self._log("warn", f"Không treo được account: {exc}")
        return {"ok": True, "dry": dry}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._monitor:
                self._monitor.stop()
                self._monitor = None
            self._dry = False
        self._log("warn", "Monitor đã dừng.")
        self.store.log_event("monitor.stop", {})
        return {"ok": True}

    def set_dry(self, dry: bool) -> dict[str, Any]:
        """Bật/tắt chế độ nghe thử khi monitor đang chạy."""
        with self._lock:
            if not (self._monitor and self._monitor.running):
                raise ServiceError("Monitor chưa chạy.")
            self._dry = bool(dry)
            try:
                self._monitor.config["dry_run"] = bool(dry)
            except Exception:  # noqa: BLE001
                pass
        self._log("info", f"Chế độ nghe thử: {'BẬT' if dry else 'TẮT'}.")
        return {"ok": True, "dry": self._dry}

    def auto_start(self) -> dict[str, Any]:
        """Gọi lúc khởi động backend nếu người dùng bật auto_start."""
        cfg = self.config()
        if not cfg.get("auto_start"):
            return {"started": False, "reason": "auto_start tắt"}
        if not self.store.discord_token():
            return {"started": False, "reason": "chưa có token"}
        try:
            return {"started": True, **self.start(dry=False)}
        except ServiceError as exc:
            return {"started": False, "reason": exc.message}

    # ---------------------------------------------------------------- discord api
    def test_token(self) -> dict[str, Any]:
        token = self.store.discord_token()
        if not token:
            raise ServiceError("Chưa lưu Discord token.")
        try:
            info = discord_monitor.me(token)
            return {"ok": True, "user": info.get("username", ""), "id": info.get("id", "")}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:200]}

    def channels(self) -> list[dict[str, Any]]:
        token = self.store.discord_token()
        if not token:
            raise ServiceError("Chưa lưu Discord token.")
        try:
            return discord_monitor.list_guild_channels(token)
        except discord_monitor.DiscordError as exc:
            raise ServiceError(str(exc)) from exc

    # ---------------------------------------------------------------- link
    def _on_link(self, link: dict[str, Any], cfg: dict[str, Any]) -> None:
        # đọc cờ mỗi lần nổ link để bật/tắt nghe thử giữa chừng vẫn có hiệu lực
        dry = self._dry
        entry = {**link, "at": time.strftime("%H:%M:%S"), "dry": dry}
        self._queue.append(entry)
        self._queue[:] = self._queue[-50:]
        self._history.append({**entry, "action": "received"})
        self._history[:] = self._history[-100:]
        try:
            self.store.log_event("monitor.link", entry)
        except Exception:  # noqa: BLE001
            pass
        self._log("ok", f"[LINK] {link.get('url', '')}")
        if dry:
            self._history[-1]["action"] = "dry"
            return
        if not cfg.get("auto_task"):
            return
        account_ids = [a for a in (cfg.get("account_ids") or []) if a]
        if not account_ids:
            self._log("warn", "Bắt được link nhưng chưa chọn tài khoản nào cho monitor.")
            return
        if not self.tasks:
            return
        payload = {
            "account_ids": account_ids,
            "product_url": link.get("url", ""),
            "quantity": cfg.get("quantity", 1),
            "max_to_cart": cfg.get("max_quantity", True),
            "max_price": cfg.get("max_price", 0),
            "mode": cfg.get("mode", "Auto Checkout (tự bấm xác nhận)"),
            "auto_confirm": True,
            "clear_cart": True,
            "source": "monitor",
        }
        try:
            result = self.tasks.start(payload)
            self._history.append({**entry, "action": "task", "task_ids": result.get("ids", [])})
            self._log("ok", f"Đã tạo {len(result.get('ids', []))} task cho link.")
        except Exception as exc:  # noqa: BLE001
            self._history.append({**entry, "action": "error", "error": str(exc)})
            self._log("warn", f"Không tạo được task: {exc}")

    def queue(self) -> list[dict[str, Any]]:
        return list(self._queue)

    def clear_queue(self) -> dict[str, Any]:
        n = len(self._queue)
        self._queue.clear()
        return {"ok": True, "cleared": n}

    # ---------------------------------------------------------------- nội bộ
    def _log(self, level: str, text: str) -> None:
        if self.logs:
            self.logs.add("monitor", level, text)
