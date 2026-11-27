"""Nghiệp vụ chạy task: khởi tạo, vòng đời, dừng, lịch sử, webhook, treo phiên.

Đây là nơi duy nhất biết cách biến "bấm Bắt đầu" thành tiến trình Selenium.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any, Callable

from .. import yodobashi
from ..errors import Conflict, NotFound, ServiceError
from ..hub import LogBuffer, RunOptions, Task, TaskRegistry
from ..store import Store

Log = Callable[[str, str], None]


class TaskService:
    def __init__(
        self,
        store: Store,
        registry: TaskRegistry,
        logs: LogBuffer,
        accounts: Any = None,
        settings: Any = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.logs = logs
        self.accounts = accounts
        self.settings = settings
        self._hold: dict[str, Task] = {}
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- đọc
    def list(self) -> list[dict[str, Any]]:
        # task treo phiên / xoá giỏ có mục riêng, không đưa vào bảng task mua
        return [
            t
            for t in self.registry.list()
            if not str(t.get("id", "")).startswith(("hold-", "cart-"))
        ]

    def get(self, task_id: str) -> dict[str, Any]:
        t = self.registry.get(task_id)
        if not t:
            raise NotFound(f"Không có task {task_id}.")
        return t.as_dict()

    def history(self, limit: int = 200, account_id: str = "") -> list[dict[str, Any]]:
        return self.store.runs(limit=limit, account_id=account_id)

    def stats(self) -> dict[str, Any]:
        return {
            "active": self.registry.active_count(),
            "in_memory": len(self.registry.tasks),
            "history": self.store.run_stats(),
        }

    # ---------------------------------------------------------------- chạy
    def start(self, payload: dict[str, Any]) -> dict[str, Any]:
        options = RunOptions(payload)
        options.apply_mode()
        if not options.account_ids:
            raise ServiceError("Chưa chọn tài khoản nào.")
        if not options.product_url:
            raise ServiceError("Chưa nhập URL sản phẩm.")
        if not options.product_url.lower().startswith(("http://", "https://")):
            raise ServiceError("URL sản phẩm phải bắt đầu bằng http:// hoặc https://")

        started: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []
        for account_id in options.account_ids:
            acc = self.store.account(account_id) or {}
            label = acc.get("name") or account_id
            blocked = self._blocked_proxy_reason(account_id, options)
            if blocked:
                skipped.append({"account_id": account_id, "account": label, "reason": blocked})
                self._log(f"proxy-{account_id}", "warn", f"Bỏ qua {label}: {blocked}")
                continue
            untested = self._untested_proxy_note(account_id, options)
            if untested:
                warnings.append({"account_id": account_id, "account": label, "reason": untested})
            try:
                task_id = self.start_one(account_id, options)
            except Conflict as exc:
                skipped.append({"account_id": account_id, "account": label, "reason": exc.message})
                continue
            started.append({"account_id": account_id, "task_id": task_id})

        if not started and skipped:
            detail = "; ".join(f"{s.get('account') or s['account_id']}: {s['reason']}" for s in skipped)
            if any("Yodobashi" in s["reason"] for s in skipped):
                detail += " — bật Dry-run nếu chỉ muốn kiểm tra trước."
            raise Conflict(detail)
        return {
            "ok": True,
            "status": "running",
            "ids": [s["task_id"] for s in started],
            "tasks": started,
            "skipped": skipped,
            "warnings": warnings,
        }

    def _blocked_proxy_reason(self, account_id: str, options: RunOptions) -> str:
        """Lý do không nên chạy, dựa trên kết quả test Yodobashi đã lưu.

        Proxy "sống" vẫn có thể bị site chặn (`Access Denied`) và mọi bước sau
        sẽ hỏng, nên chặn trước thay vì đốt thời gian mở Chrome.
        """
        if not options.skip_blocked_proxy or options.dry_run:
            return ""
        proxy = self.store.proxy_for(account_id)
        if not proxy:
            return ""
        site = proxy.get("site") or {}
        if site.get("ok") is False:
            status = site.get("status")
            code = f" ({status})" if status else ""
            return f"Proxy bị Yodobashi chặn{code} — Test Yodobashi lại hoặc đổi proxy"
        test = proxy.get("test") or {}
        if test.get("ok") is False:
            return "Proxy không kết nối được — test lại ở tab Proxy"
        return ""

    def _untested_proxy_note(self, account_id: str, options: RunOptions) -> str:
        """Cảnh báo (không chặn) khi proxy chưa từng được test với site."""
        if not options.skip_blocked_proxy or options.dry_run:
            return ""
        proxy = self.store.proxy_for(account_id)
        if not proxy:
            return ""
        site = proxy.get("site") or {}
        if site.get("ok") is None:
            return "Proxy chưa test Yodobashi — nên chạy Test Yodobashi trước"
        return ""

    def start_one(self, account_id: str, options: RunOptions) -> str:
        if not self.store.account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        blocked = self._blocked_proxy_reason(account_id, options)
        if blocked:
            raise Conflict(blocked)
        if options.skip_running and self.registry.active_for(account_id):
            raise Conflict("Tài khoản đang có task chạy.")
        # Nếu acc đang treo phiên thì nhường Chrome cho task thật (1 profile = 1 cửa sổ)
        with self._lock:
            holding = self._hold.pop(account_id, None)
        if holding:
            holding.request_stop()
            time.sleep(1.0)
            self._log(f"hold-{account_id}", "info", "Nhường phiên cho task mới.")

        acc = self.store.account(account_id) or {}
        task_id = self.registry.new_id()
        task = Task(task_id, account_id, acc.get("name", account_id), options.product_url)
        self.registry.add(task)
        task.status = "running"
        self._persist(task, options, status="running")
        self._log(task_id, "info", f"=== AUTO BUY · {task.account_name} ===")
        self._log(task_id, "info", f"Tùy chọn: {options.as_dict()}")

        def worker() -> None:
            runner = yodobashi.PurchaseRunner(
                self.store,
                account_id,
                options,
                log=lambda lv, tx: self._log(task_id, lv, tx),
                should_stop=lambda: task.stopped,
                should_pause=task.wait_if_paused,
            )
            try:
                result = runner.run()
                task.result = result
                task.step = str(result.get("status", ""))
                task.status = _map_status(str(result.get("status", "")))
                self._log(task_id, "ok" if task.status == "done" else "warn", f"Kết thúc: {result}")
                self._notify(task, result)
            except Exception as exc:  # noqa: BLE001
                task.status = "error"
                task.step = "error"
                task.result = {"status": "error", "note": str(exc)}
                self._log(task_id, "error", f"Task lỗi: {exc}")
            finally:
                task.ended_at = time.time()
                self._persist(task, options, status=task.status)
                self.store.log_event(
                    "run.finish",
                    {"task": task_id, "account": task.account_name, "status": task.status, "result": task.result},
                    task_id,
                )

        task.thread = threading.Thread(target=worker, name=f"task-{task_id}", daemon=True)
        task.thread.start()
        return task_id

    def start_many_for_url(self, account_ids: list[str], url: str, source: str = "monitor", **overrides: Any) -> dict[str, Any]:
        """Dùng cho monitor: tạo task cho danh sách account với 1 URL."""
        payload = {
            "account_ids": account_ids,
            "product_url": url,
            "source": source,
            **overrides,
        }
        return self.start(payload)

    # ---------------------------------------------------------------- điều khiển
    def stop(self, task_id: str) -> dict[str, Any]:
        if not self.registry.stop(task_id):
            raise NotFound(f"Không có task {task_id}.")
        self._log(task_id, "warn", "Đã yêu cầu dừng.")
        return {"ok": True, "id": task_id}

    def stop_all(self) -> dict[str, Any]:
        n = self.registry.stop_all()
        return {"ok": True, "stopped": n}

    def pause(self, task_id: str) -> dict[str, Any]:
        t = self.registry.get(task_id)
        if not t:
            raise NotFound(f"Không có task {task_id}.")
        t.request_pause()
        t.status = "paused"
        self._log(task_id, "info", "Tạm dừng trước bước thanh toán.")
        return {"ok": True, "id": task_id}

    def resume(self, task_id: str) -> dict[str, Any]:
        t = self.registry.get(task_id)
        if not t:
            raise NotFound(f"Không có task {task_id}.")
        t.resume()
        t.status = "running"
        self._log(task_id, "info", "Tiếp tục chạy.")
        return {"ok": True, "id": task_id}

    def clear(self) -> dict[str, Any]:
        """Xoá task đã kết thúc khỏi bộ nhớ (giữ lịch sử trong DB)."""
        return {"ok": True, "removed": self.registry.clear_finished()}

    # ---------------------------------------------------------------- treo phiên
    def start_hold(self, account_ids: list[str], limit: int = 3) -> dict[str, Any]:
        """Mở Chrome + đăng nhập sẵn để chờ link (keepalive)."""
        ids = [a for a in (account_ids or []) if self.store.account(a)][: max(1, int(limit or 3))]
        if not ids:
            raise ServiceError("Chưa chọn tài khoản để treo.")
        started = []
        with self._lock:
            for account_id in ids:
                if account_id in self._hold and self._hold[account_id].alive:
                    continue
                acc = self.store.account(account_id) or {}
                task_id = f"hold-{account_id}"
                task = Task(task_id, account_id, acc.get("name", account_id), "")
                task.status = "running"
                self._hold[account_id] = task
                self.registry.add(task)

                def worker(aid: str = account_id, t: Task = task) -> None:
                    try:
                        yodobashi.run_keepalive(
                            self.store,
                            aid,
                            log=lambda lv, tx: self._log(t.id, lv, tx),
                            stop=lambda: t.stopped,
                        )
                    finally:
                        t.ended_at = time.time()
                        t.status = "stopped" if t.stopped else "done"

                task.thread = threading.Thread(target=worker, name=f"hold-{account_id}", daemon=True)
                task.thread.start()
                started.append({"account_id": account_id, "task_id": task_id})
        return {"ok": True, "held": started, "held_ids": [s["account_id"] for s in started]}

    def stop_hold(self, account_id: str = "") -> dict[str, Any]:
        with self._lock:
            targets = [account_id] if account_id else list(self._hold)
            for aid in targets:
                t = self._hold.pop(aid, None)
                if t:
                    t.request_stop()
        return {"ok": True, "stopped": len(targets)}

    def held(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {"account": t.account_name, "account_id": t.account_id, "task_id": t.id, "alive": t.alive}
                for t in self._hold.values()
                if t.alive
            ]

    # ---------------------------------------------------------------- xoá giỏ
    def clear_carts(self, account_ids: list[str]) -> dict[str, Any]:
        """Mở Chrome từng tài khoản, đăng nhập rồi dọn giỏ (chạy nền)."""
        ids = [a for a in (account_ids or []) if self.store.account(a)]
        if not ids:
            raise ServiceError("Chưa chọn tài khoản nào.")
        started: list[str] = []
        for account_id in ids:
            if self.registry.active_for(account_id):
                raise Conflict(f"Tài khoản {account_id} đang chạy task — dừng trước khi xoá giỏ.")
            acc = self.store.account(account_id) or {}
            task_id = f"cart-{account_id}"
            task = Task(task_id, account_id, acc.get("name", account_id), "")
            task.status = "running"
            self.registry.add(task)

            def worker(aid: str = account_id, t: Task = task, a: dict[str, Any] = acc) -> None:
                try:
                    result = yodobashi.run_clear_cart(
                        self.store,
                        aid,
                        log=lambda lv, tx: self._log(t.id, lv, tx),
                        stop=lambda: t.stopped,
                    )
                    t.result = result
                    t.step = str(result.get("status", ""))
                except Exception as exc:  # noqa: BLE001
                    t.step = "error"
                    t.result = {"status": "error", "note": str(exc)}
                    self._log(t.id, "error", f"Xoá giỏ lỗi: {exc}")
                finally:
                    t.ended_at = time.time()
                    t.status = "stopped" if t.stopped else "done"
                    self.store.log_event("cart.clear", {"account": a.get("name"), "result": t.result}, t.id)

            task.thread = threading.Thread(target=worker, name=f"cart-{account_id}", daemon=True)
            task.thread.start()
            started.append(task_id)
        return {"ok": True, "ids": started, "count": len(started)}

    # ---------------------------------------------------------------- nội bộ
    def _log(self, task_id: str, level: str, text: str) -> None:
        self.logs.add(task_id, level, text)

    def _persist(self, task: Task, options: RunOptions, status: str) -> None:
        try:
            self.store.save_run(
                {
                    "id": task.id,
                    "account_id": task.account_id,
                    "account_name": task.account_name,
                    "product_url": task.product_url,
                    "status": status,
                    "step": task.step,
                    "result": task.result,
                    "source": options.source,
                    "options": options.as_dict(),
                    "started_at": datetime.fromtimestamp(task.started_at).isoformat(timespec="seconds"),
                    "ended_at": datetime.fromtimestamp(task.ended_at).isoformat(timespec="seconds") if task.ended_at else "",
                    "elapsed": task.elapsed(),
                }
            )
        except Exception as exc:  # noqa: BLE001 — ghi lịch sử không được làm chết task
            self._log(task.id, "warn", f"Không ghi được lịch sử: {exc}")

    def _notify(self, task: Task, result: dict[str, Any]) -> None:
        if not self.settings:
            return
        status = str(result.get("status", ""))
        ok = status in _OK_STATUSES
        sent = self.settings.notify(
            f"AUTO BUY · {task.account_name}",
            f"Kết quả: **{status}**\n{result.get('note', '')}\n{task.product_url}",
            ok=ok,
        )
        if not sent:
            return
        self.store.log_event("webhook.sent", {"task": task.id, "status": status}, task.id)


_OK_STATUSES = {
    "ordered",
    "dry_run",
    "out_of_stock",
    "price_skip",
    "awaiting_confirm",
    "add_failed",
    "checkout_failed",
    "unverified",
    "stopped",
}


def _map_status(run_status: str) -> str:
    """Trạng thái nghiệp vụ → trạng thái hiển thị của task."""
    if run_status == "stopped":
        return "stopped"
    if run_status == "error":
        return "error"
    return "done"

