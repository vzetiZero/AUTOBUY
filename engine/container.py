"""Container: khởi tạo Store + service + controller dùng chung một lần.

`build_container()` là composition root duy nhất — api.py và test đều lấy
đối tượng từ đây, nên không có biến toàn cục rải rác.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .hub import LogBuffer, TaskRegistry
from .services import (
    AccountService,
    MonitorService,
    ProfileService,
    ProxyService,
    SettingsService,
    SystemService,
    TaskService,
)
from .store import Store


@dataclass
class Container:
    store: Store
    registry: TaskRegistry
    logs: LogBuffer
    accounts: AccountService = field(init=False)
    proxies: ProxyService = field(init=False)
    profiles: ProfileService = field(init=False)
    settings: SettingsService = field(init=False)
    tasks: TaskService = field(init=False)
    monitor: MonitorService = field(init=False)
    system: SystemService = field(init=False)

    def __post_init__(self) -> None:
        self.settings = SettingsService(self.store)
        self.accounts = AccountService(self.store)
        self.proxies = ProxyService(self.store)
        self.profiles = ProfileService(self.store)
        self.system = SystemService(self.store)
        self.tasks = TaskService(
            self.store,
            self.registry,
            self.logs,
            accounts=self.accounts,
            settings=self.settings,
        )
        self.monitor = MonitorService(
            self.store,
            tasks=self.tasks,
            settings=self.settings,
            logs=self.logs,
        )
        # nối ngược để SystemService báo được trạng thái task/monitor
        self.system.registry = self.registry
        self.system.logs = self.logs
        self.system.tasks = self.tasks
        self.system.monitor = self.monitor

    def bootstrap(self) -> dict[str, Any]:
        """Chạy lúc backend khởi động: gắn log file, bật monitor nếu cần."""
        self.logs.set_sink(self.system.append_log)
        started = self.monitor.auto_start()
        self.logs.add("app", "ok", "AUTO BUY backend sẵn sàng.")
        return {"monitor": started}


def build_container(store: Store | None = None) -> Container:
    store = store or Store()
    return Container(store=store, registry=TaskRegistry(), logs=LogBuffer())
