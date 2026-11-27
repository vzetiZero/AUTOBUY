"""Log buffer + registry tác vụ nền + phát sự kiện cho UI (polling)."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

MAX_LOG_LINES = 5000


class LogBuffer:
    def __init__(self, maxlen: int = MAX_LOG_LINES) -> None:
        self._lines: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._seq = 0
        self._lock = threading.Lock()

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


class Task:
    def __init__(self, task_id: str, account_id: str, account_name: str) -> None:
        self.id = task_id
        self.account_id = account_id
        self.account_name = account_name
        self.status = "queued"  # queued/running/paused/done/error/stopped
        self.step = ""
        self.started_at = time.time()
        self.ended_at: float | None = None
        self._stop = threading.Event()
        self._pause = threading.Event()
        self.thread: threading.Thread | None = None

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
            "status": self.status,
            "step": self.step,
            "elapsed": self.elapsed(),
            "started_at": time.strftime("%H:%M:%S", time.localtime(self.started_at)),
        }


class TaskRegistry:
    def __init__(self) -> None:
        self.tasks: dict[str, Task] = {}
        self._lock = threading.Lock()
        self._counter = 0

    def new_id(self) -> str:
        with self._lock:
            self._counter += 1
            return f"task{self._counter:04d}"

    def add(self, task: Task) -> None:
        with self._lock:
            self.tasks[task.id] = task

    def get(self, task_id: str) -> Task | None:
        return self.tasks.get(task_id)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self.tasks.values())
        items.sort(key=lambda t: t.started_at, reverse=True)
        return [t.as_dict() for t in items]

    def stop_all(self) -> int:
        n = 0
        with self._lock:
            items = list(self.tasks.values())
        for t in items:
            if t.status in ("running", "paused", "queued"):
                t.request_stop()
                n += 1
        return n


class RunOptions:
    """Tham số một lượt chạy, ánh xạ từ form tab Tasks."""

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
        }


Callback = Callable[[dict[str, Any]], None]
