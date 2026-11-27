"""Model dùng chung: log buffer, task, registry, tham số một lượt chạy.

Đây là lớp "M" của MVC: không biết gì về HTTP hay giao diện, chỉ mô tả
dữ liệu và vòng đời của một lượt chạy.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

MAX_LOG_LINES = 5000

# Thứ tự trạng thái dùng để so sánh/hiển thị
TASK_STATUSES = ("queued", "running", "paused", "done", "error", "stopped")


class LogBuffer:
    """Bộ đệm log trong RAM + đẩy ra file (sink) nếu có."""

    def __init__(self, maxlen: int = MAX_LOG_LINES, sink: Callable[[dict[str, Any]], None] | None = None) -> None:
        self._lines: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._seq = 0
        self._lock = threading.Lock()
        self._sink = sink

    def set_sink(self, sink: Callable[[dict[str, Any]], None] | None) -> None:
        self._sink = sink

    def add(self, task_id: str, level: str, text: str) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            entry = {
                "seq": self._seq,
                "task_id": task_id,
                "level": level,
                "text": text,
                "at": time.strftime("%H:%M:%S"),
                "ts": time.time(),
            }
            self._lines.append(entry)
        if self._sink:
            try:
                self._sink(entry)
            except Exception:  # noqa: BLE001 — log không được làm chết app
                pass
        return entry

    def since(self, seq: int, task_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                e
                for e in self._lines
                if e["seq"] > seq and (task_id is None or e["task_id"] == task_id)
            ]

    def tail(self, task_id: str | None = None, limit: int = 2000) -> list[dict[str, Any]]:
        with self._lock:
            lines = [e for e in self._lines if task_id is None or e["task_id"] == task_id]
        return lines[-limit:]

    def clear(self, task_id: str | None = None) -> int:
        """Xoá log trong RAM (không xoá file)."""
        with self._lock:
            if task_id is None:
                n = len(self._lines)
                self._lines.clear()
                return n
            keep = [e for e in self._lines if e["task_id"] != task_id]
            n = len(self._lines) - len(keep)
            self._lines.clear()
            self._lines.extend(keep)
            return n

    @property
    def seq(self) -> int:
        return self._seq


class Task:
    """Một lượt chạy cho MỘT tài khoản."""

    def __init__(self, task_id: str, account_id: str, account_name: str, product_url: str = "") -> None:
        self.id = task_id
        self.account_id = account_id
        self.account_name = account_name
        self.product_url = product_url
        self.status = "queued"  # queued/running/paused/done/error/stopped
        self.step = ""
        self.result: dict[str, Any] = {}
        self.started_at = time.time()
        self.ended_at: float | None = None
        self._stop = threading.Event()
        self._pause = threading.Event()
        self.thread: threading.Thread | None = None

    # ---------- điều khiển ----------
    def request_stop(self) -> None:
        self._stop.set()
        self._pause.clear()

    def request_pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    @property
    def alive(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    @property
    def active(self) -> bool:
        return self.status in ("queued", "running", "paused")

    def wait_if_paused(self) -> None:
        while self._pause.is_set() and not self._stop.is_set():
            time.sleep(0.2)

    def elapsed(self) -> int:
        end = self.ended_at or time.time()
        return int(end - self.started_at)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "account_id": self.account_id,
            "account": self.account_name,
            "product_url": self.product_url,
            "status": self.status,
            "step": self.step,
            "result": self.result,
            "elapsed": self.elapsed(),
            "started_at": time.strftime("%H:%M:%S", time.localtime(self.started_at)),
        }


class TaskRegistry:
    """Danh sách task đang sống trong phiên này."""

    def __init__(self) -> None:
        self.tasks: dict[str, Task] = {}
        self._lock = threading.RLock()
        self._counter = 0

    def new_id(self) -> str:
        with self._lock:
            self._counter += 1
            return f"task{self._counter:04d}"

    def add(self, task: Task) -> None:
        with self._lock:
            self.tasks[task.id] = task

    def get(self, task_id: str) -> Task | None:
        with self._lock:
            return self.tasks.get(task_id)

    def remove(self, task_id: str) -> bool:
        with self._lock:
            return self.tasks.pop(task_id, None) is not None

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self.tasks.values())
        items.sort(key=lambda t: t.started_at, reverse=True)
        return [t.as_dict() for t in items]

    def active_for(self, account_id: str) -> Task | None:
        with self._lock:
            for t in self.tasks.values():
                # task treo phiên (hold-…) không tính là task mua đang chạy
                if t.account_id == account_id and t.active and not t.id.startswith("hold-"):
                    return t
        return None

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for t in self.tasks.values() if t.active and not t.id.startswith("hold-"))

    def stop(self, task_id: str) -> bool:
        t = self.get(task_id)
        if not t:
            return False
        t.request_stop()
        return True

    def stop_all(self) -> int:
        with self._lock:
            items = list(self.tasks.values())
        n = 0
        for t in items:
            if t.active:
                t.request_stop()
                n += 1
        return n

    def clear_finished(self) -> int:
        with self._lock:
            done = [tid for tid, t in self.tasks.items() if not t.active]
            for tid in done:
                del self.tasks[tid]
        return len(done)


class RunOptions:
    """Tham số một lượt chạy, ánh xạ từ form tab Tasks / Monitor."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.account_ids: list[str] = list(payload.get("account_ids") or [])
        self.product_url: str = (payload.get("product_url") or "").strip()
        self.quantity: int = max(1, int(payload.get("quantity") or 1))
        self.max_to_cart: bool = bool(payload.get("max_to_cart", True))
        self.max_price: int = int(payload.get("max_price") or 0)
        self.max_total: int = int(payload.get("max_total") or 0)
        self.auto_confirm: bool = bool(payload.get("auto_confirm", True))
        self.dry_run: bool = bool(payload.get("dry_run", False))
        self.open_at_jst: str = (payload.get("open_at_jst") or "").strip()
        self.login_now: bool = bool(payload.get("login_now", True))
        self.clear_cart: bool = bool(payload.get("clear_cart", True))
        # Chế độ từ tab Monitor: auto / confirm / notify
        self.mode: str = (payload.get("mode") or "auto").strip()
        # Bỏ qua nếu tài khoản đang có task chạy (mặc định bật)
        self.skip_running: bool = bool(payload.get("skip_running", True))
        # Bỏ qua tài khoản có proxy đã biết bị Yodobashi chặn (mặc định bật).
        # Không áp dụng cho dry-run: dry-run không mua nên vẫn cho kiểm tra.
        self.skip_blocked_proxy: bool = bool(payload.get("skip_blocked_proxy", True))
        self.source: str = (payload.get("source") or "tasks").strip()

    def apply_mode(self) -> None:
        """Chuyển chế độ monitor thành cờ hành vi."""
        mode = (self.mode or "").strip().lower()
        if mode in ("chỉ báo", "chi bao", "notify"):
            self.dry_run = True
        elif mode.startswith("dừng") or mode.startswith("dung") or mode == "confirm":
            self.auto_confirm = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "account_ids": self.account_ids,
            "product_url": self.product_url,
            "quantity": self.quantity,
            "max_to_cart": self.max_to_cart,
            "max_price": self.max_price,
            "max_total": self.max_total,
            "auto_confirm": self.auto_confirm,
            "dry_run": self.dry_run,
            "open_at_jst": self.open_at_jst,
            "login_now": self.login_now,
            "clear_cart": self.clear_cart,
            "mode": self.mode,
            "skip_blocked_proxy": self.skip_blocked_proxy,
            "source": self.source,
        }


Callback = Callable[[dict[str, Any]], None]
