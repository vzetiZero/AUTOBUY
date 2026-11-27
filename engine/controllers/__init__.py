"""Router HTTP cho từng nhóm tài nguyên.

Controller chỉ làm 3 việc: đọc request → gọi service → trả JSON.
Không có nghiệp vụ nào ở đây.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from ..errors import ServiceError
from ..container import Container


def _http(exc: ServiceError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


def build_routers(c: Container) -> list[APIRouter]:
    """Trả về danh sách router; api.py chỉ cần include."""
    return [
        _system_router(c),
        _account_router(c),
        _proxy_router(c),
        _profile_router(c),
        _settings_router(c),
        _task_router(c),
        _monitor_router(c),
    ]


# ---------------------------------------------------------------- system
def _system_router(c: Container) -> APIRouter:
    r = APIRouter(tags=["system"])

    @r.get("/api/health")
    def health() -> dict[str, Any]:
        return c.system.health()

    @r.get("/api/overview")
    def overview() -> dict[str, Any]:
        return c.system.overview()

    @r.get("/api/db/stats")
    def db_stats() -> dict[str, Any]:
        return {"path": str(c.store.db.path), **c.store.stats()}

    @r.get("/api/db/runs")
    def db_runs(limit: int = 100, account_id: str = "") -> list[dict[str, Any]]:
        return c.store.runs(limit=min(max(limit, 1), 1000), account_id=account_id)

    @r.get("/api/db/events")
    def db_events(kind: str = "", limit: int = 100) -> list[dict[str, Any]]:
        return c.store.events(kind=kind, limit=min(max(limit, 1), 1000))

    @r.post("/api/db/backup")
    def db_backup() -> dict[str, Any]:
        try:
            return c.system.backup()
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.get("/api/db/backups")
    def db_backups() -> list[dict[str, Any]]:
        return c.system.backups()

    @r.post("/api/db/restore")
    def db_restore(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.system.restore(payload.get("name", ""))
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.get("/api/logs/files")
    def log_files() -> list[dict[str, Any]]:
        return c.system.log_files()

    @r.get("/api/logs/file")
    def log_file(name: str, limit: int = 2000) -> dict[str, Any]:
        try:
            return {"name": name, "lines": c.system.read_log(name, limit)}
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/api/system/cleanup")
    def cleanup(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return c.system.cleanup(days=int(payload.get("days") or 14))

    @r.post("/api/system/prune-runs")
    def prune_runs(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return c.system.prune_runs(keep=int(payload.get("keep") or 500))

    @r.post("/api/discover")
    def discover(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.system.discover(payload.get("url") or "", payload.get("account_id") or "")
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/api/check-link")
    def check_link(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.system.check_link(payload.get("url") or "", payload.get("account_id") or "")
        except ServiceError as exc:
            raise _http(exc) from exc

    return r


# ---------------------------------------------------------------- accounts
def _account_router(c: Container) -> APIRouter:
    r = APIRouter(prefix="/api/accounts", tags=["accounts"])

    @r.get("")
    def list_accounts() -> list[dict[str, Any]]:
        return c.accounts.list()

    @r.get("/{account_id}")
    def get_account(account_id: str) -> dict[str, Any]:
        try:
            return c.accounts.get(account_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("")
    def create_account(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.accounts.create(payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.put("/{account_id}")
    def update_account(account_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.accounts.update(account_id, payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.delete("/{account_id}")
    def delete_account(account_id: str) -> dict[str, Any]:
        try:
            return c.accounts.delete(account_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{account_id}/toggle")
    def toggle_account(account_id: str) -> dict[str, Any]:
        try:
            return c.accounts.toggle(account_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{account_id}/enable")
    def enable_account(account_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.accounts.set_enabled(account_id, bool(payload.get("enabled", True)))
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{account_id}/profile")
    def assign_profile(account_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.accounts.assign_profile(account_id, payload.get("profile") or "")
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/bulk/enable")
    def bulk_enable(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return c.accounts.bulk_set_enabled(payload.get("account_ids") or [], bool(payload.get("enabled", True)))

    return r


# ---------------------------------------------------------------- proxies
def _proxy_router(c: Container) -> APIRouter:
    r = APIRouter(prefix="/api/proxies", tags=["proxies"])

    @r.get("")
    def list_proxies() -> list[dict[str, Any]]:
        return c.proxies.list_rows()

    @r.get("/{account_id}")
    def get_proxy(account_id: str) -> dict[str, Any]:
        try:
            return c.proxies.get(account_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.put("/{account_id}")
    def set_proxy(account_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.proxies.set(account_id, payload.get("proxy") or "")
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.delete("/{account_id}")
    def delete_proxy(account_id: str) -> dict[str, Any]:
        try:
            return c.proxies.remove(account_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/bulk")
    def bulk_proxies(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.proxies.bulk(payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/prune-blocked")
    def prune_blocked_proxies() -> dict[str, Any]:
        return c.proxies.prune_blocked()

    @r.post("/distribute")
    def distribute_proxies(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.proxies.distribute(payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{account_id}/test")
    def test_proxy(account_id: str) -> dict[str, Any]:
        try:
            return c.proxies.test(account_id, log=lambda lv, tx: c.logs.add("proxy", lv, tx))
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/test-all")
    def test_all() -> list[dict[str, Any]]:
        return c.proxies.test_all(log=lambda lv, tx: c.logs.add("proxy", lv, tx))

    # Phải đứng trước /{account_id}/... để không bị hiểu là account_id
    @r.post("/test-site")
    def test_site_all(payload: dict[str, Any] = Body(default={})) -> list[dict[str, Any]]:
        return c.proxies.test_site_all(payload.get("url") or "", log=lambda lv, tx: c.logs.add("proxy", lv, tx))

    @r.post("/{account_id}/test-site")
    def test_site_one(account_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        try:
            return c.proxies.test_site(account_id, payload.get("url") or "", log=lambda lv, tx: c.logs.add("proxy", lv, tx))
        except ServiceError as exc:
            raise _http(exc) from exc

    return r


# ---------------------------------------------------------------- profiles
def _profile_router(c: Container) -> APIRouter:
    r = APIRouter(prefix="/api/profiles", tags=["profiles"])

    @r.get("")
    def list_profiles() -> list[dict[str, Any]]:
        return c.profiles.list()

    @r.post("")
    def create_profile(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.profiles.create(payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.put("/{profile_id}")
    def update_profile(profile_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.profiles.update(profile_id, payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.delete("/{profile_id}")
    def delete_profile(profile_id: str) -> dict[str, Any]:
        try:
            return c.profiles.delete(profile_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{profile_id}/reveal")
    def reveal_cvv(profile_id: str) -> dict[str, Any]:
        try:
            return c.profiles.reveal_cvv(profile_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    return r


# ---------------------------------------------------------------- settings
def _settings_router(c: Container) -> APIRouter:
    r = APIRouter(prefix="/api/settings", tags=["settings"])

    @r.get("")
    def get_settings() -> dict[str, Any]:
        return c.settings.get()

    @r.put("")
    def put_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.settings.update(payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/webhook-test")
    def webhook_test() -> dict[str, Any]:
        try:
            return c.settings.test_webhook()
        except ServiceError as exc:
            raise _http(exc) from exc

    return r


# ---------------------------------------------------------------- tasks
def _task_router(c: Container) -> APIRouter:
    r = APIRouter(prefix="/api/tasks", tags=["tasks"])

    @r.get("")
    def list_tasks() -> list[dict[str, Any]]:
        return c.tasks.list()

    @r.get("/stats")
    def task_stats() -> dict[str, Any]:
        return c.tasks.stats()

    @r.get("/history")
    def task_history(limit: int = 200, account_id: str = "") -> list[dict[str, Any]]:
        return c.tasks.history(limit=limit, account_id=account_id)

    @r.post("/start")
    def start_tasks(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.tasks.start(payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/clear-cart")
    def clear_cart(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.tasks.clear_carts(payload.get("account_ids") or [])
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/stop-all")
    def stop_all() -> dict[str, Any]:
        return c.tasks.stop_all()

    @r.post("/clear")
    def clear_tasks() -> dict[str, Any]:
        return c.tasks.clear()

    # Các route /hold/* phải đứng TRƯỚC /{task_id}... nếu không "hold" sẽ bị
    # hiểu là task_id và trả 404.
    @r.get("/hold/list")
    def held_list() -> list[dict[str, Any]]:
        return c.tasks.held()

    @r.post("/hold/start")
    def hold_start(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.tasks.start_hold(payload.get("account_ids") or [], payload.get("limit") or 3)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/hold/stop")
    def hold_stop(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return c.tasks.stop_hold(payload.get("account_id") or "")

    @r.get("/{task_id}")
    def get_task(task_id: str) -> dict[str, Any]:
        try:
            return c.tasks.get(task_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{task_id}/stop")
    def stop_task(task_id: str) -> dict[str, Any]:
        try:
            return c.tasks.stop(task_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{task_id}/pause")
    def pause_task(task_id: str) -> dict[str, Any]:
        try:
            return c.tasks.pause(task_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/{task_id}/resume")
    def resume_task(task_id: str) -> dict[str, Any]:
        try:
            return c.tasks.resume(task_id)
        except ServiceError as exc:
            raise _http(exc) from exc

    return r


# ---------------------------------------------------------------- monitor
def _monitor_router(c: Container) -> APIRouter:
    r = APIRouter(prefix="/api/monitor", tags=["monitor"])

    @r.get("")
    def get_monitor() -> dict[str, Any]:
        return c.monitor.state()

    @r.put("")
    def put_monitor(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return c.monitor.update_config(payload)
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/start")
    def start_monitor(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        try:
            return c.monitor.start(dry=bool(payload.get("dry")), token=payload.get("token") or "")
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/stop")
    def stop_monitor() -> dict[str, Any]:
        return c.monitor.stop()

    @r.post("/dry")
    def monitor_dry(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        try:
            return c.monitor.set_dry(bool(payload.get("dry", True)))
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.get("/queue")
    def monitor_queue() -> list[dict[str, Any]]:
        return c.monitor.queue()

    @r.post("/queue/clear")
    def clear_queue() -> dict[str, Any]:
        return c.monitor.clear_queue()

    @r.get("/discord/channels")
    def discord_channels() -> list[dict[str, Any]]:
        try:
            return c.monitor.channels()
        except ServiceError as exc:
            raise _http(exc) from exc

    @r.post("/discord/test")
    def discord_test() -> dict[str, Any]:
        try:
            return c.monitor.test_token()
        except ServiceError as exc:
            raise _http(exc) from exc

    return r
