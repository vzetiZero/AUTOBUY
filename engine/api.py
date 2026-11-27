"""FastAPI backend cho AUTO BUY (Electron UI gọi qua HTTP/JSON)."""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from . import discord_monitor, yodobashi
from .browser import build_driver, save_shot
from .hub import LogBuffer, RunOptions, Task, TaskRegistry
from .store import Store

app = FastAPI(title="AUTO BUY API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "app://local", "*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

store = Store()
logs = LogBuffer()
tasks = TaskRegistry()

_monitor: discord_monitor.Monitor | None = None
_monitor_lock = threading.Lock()
_hold_lock = threading.Lock()
_held: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------- helpers
def _log(task_id: str, level: str, text: str) -> None:
    logs.add(task_id, level, text)


def _start_task(account_id: str, options: RunOptions) -> str:
    acc = store.account(account_id)
    if not acc:
        raise HTTPException(404, f"Không có tài khoản {account_id}")
    task_id = tasks.new_id()
    task = Task(task_id, account_id, acc.get("name", account_id))
    tasks.add(task)
    task.status = "running"

    def worker() -> None:
        log = lambda level, text: _log(task_id, level, text)  # noqa: E731
        log("info", f"=== AUTO BUY · {task.account_name} ===")
        log("info", f"Tùy chọn: {options.as_dict()}")
        runner = yodobashi.PurchaseRunner(
            store,
            account_id,
            options,
            log=log,
            should_stop=lambda: task.stopped,
        )
        try:
            result = runner.run()
            task.step = result.get("status", "")
            task.status = "done" if result.get("status") in ("ordered", "dry_run", "out_of_stock", "price_skip") else "error"
            log("ok" if task.status == "done" else "warn", f"Kết thúc: {result}")
            _notify_webhook(task, result)
        except Exception as exc:  # noqa: BLE001
            task.status = "error"
            task.step = "error"
            log("error", f"Task lỗi: {exc}")
        finally:
            task.ended_at = time.time()

    task.thread = threading.Thread(target=worker, name=f"task-{task_id}", daemon=True)
    task.thread.start()
    return task_id


def _notify_webhook(task: Task, result: dict[str, Any]) -> None:
    settings = store.settings()
    url = settings.get("webhook_url") or ""
    if not url:
        return
    import requests

    try:
        requests.post(
            url,
            json={
                "content": None,
                "embeds": [
                    {
                        "title": f"AUTO BUY · {task.account_name}",
                        "description": f"Kết quả: **{result.get('status')}**\n{result.get('note', '')}",
                        "color": 0x2ECC71 if result.get("status") == "ordered" else 0xE74C3C,
                    }
                ],
            },
            timeout=15,
        )
    except Exception as exc:  # noqa: BLE001
        _log(task.id, "warn", f"Webhook lỗi: {exc}")


# ---------------------------------------------------------------- health
@app.get("/api/health")
def health() -> dict[str, Any]:
    import selenium

    return {
        "ok": True,
        "time": datetime.now().isoformat(timespec="seconds"),
        "tasks": len(tasks.tasks),
        "version": "1.0.0",
        "selenium": getattr(selenium, "__version__", "?"),
    }


# ---------------------------------------------------------------- tasks
@app.get("/api/tasks")
def list_tasks() -> list[dict[str, Any]]:
    return tasks.list()


@app.post("/api/tasks/start")
def start_tasks(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    options = RunOptions(payload)
    if not options.account_ids:
        raise HTTPException(400, "Chưa chọn tài khoản nào.")
    started = [_start_task(aid, options) for aid in options.account_ids]
    return {"ids": started, "status": "running"}


@app.post("/api/tasks/stop-all")
def stop_all() -> dict[str, Any]:
    return {"stopped": tasks.stop_all()}


@app.post("/api/tasks/{task_id}/stop")
def stop_task(task_id: str) -> dict[str, Any]:
    t = tasks.get(task_id)
    if not t:
        raise HTTPException(404, "Không có task.")
    t.request_stop()
    return {"ok": True}


@app.post("/api/tasks/clear")
def clear_tasks() -> dict[str, Any]:
    tasks.tasks.clear()
    return {"ok": True}


# ---------------------------------------------------------------- logs
@app.get("/api/logs")
def get_logs(after: int = 0, task_id: str | None = None, limit: int = 2000) -> dict[str, Any]:
    if after:
        return {"lines": logs.since(after, task_id)}
    return {"lines": logs.tail(task_id, limit)}


# ---------------------------------------------------------------- accounts
@app.get("/api/accounts")
def list_accounts() -> list[dict[str, Any]]:
    accounts = store.accounts()
    for acc in accounts:
        proxy = store.proxy_for(acc["id"])
        acc["proxy_label"] = proxy["label"] if proxy else "-"
        acc["has_password"] = bool(acc.get("password"))
        acc.pop("password", None)
    return accounts


@app.post("/api/accounts")
def create_account(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return store.upsert_account(payload)


@app.put("/api/accounts/{account_id}")
def update_account(account_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    payload["id"] = account_id
    return store.upsert_account(payload)


@app.delete("/api/accounts/{account_id}")
def delete_account(account_id: str) -> dict[str, Any]:
    return {"ok": store.delete_account(account_id)}


@app.post("/api/accounts/{account_id}/toggle")
def toggle_account(account_id: str) -> dict[str, Any]:
    acc = store.toggle_account(account_id)
    if not acc:
        raise HTTPException(404, "Không có tài khoản.")
    return {"ok": True, "enabled": acc.get("enabled", True)}


# ---------------------------------------------------------------- proxies
@app.get("/api/proxies")
def list_proxies() -> list[dict[str, Any]]:
    out = []
    for acc in store.accounts():
        p = store.proxy_for(acc["id"])
        out.append(
            {
                "account_id": acc["id"],
                "account": f"{acc.get('name')} · {acc.get('email')}",
                "proxy": p["label"] if p else "-",
                "test": (p or {}).get("test", {"ok": None, "ip": "", "ms": None, "at": ""}),
            }
        )
    return out


@app.put("/api/proxies/{account_id}")
def set_proxy(account_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not store.account(account_id):
        raise HTTPException(404, "Không có tài khoản.")
    raw = (payload.get("proxy") or "").strip()
    if not raw:
        store.delete_proxy(account_id)
        return {"ok": True, "removed": True}
    entry = store.set_proxy(account_id, raw)
    entry.pop("password", None)
    return entry


def _parse_proxy_lines(text: str) -> list[str]:
    """Tách danh sách proxy từ text dán hoặc nội dung file."""
    import re

    lines: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip().strip('",')
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        # Hỗ trợ CSV: host,port,user,pass
        if "," in line and ":" not in line.split(",")[0]:
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2:
                line = ":".join(parts)
        # Bỏ nhãn dạng  label|proxy
        if "|" in line:
            line = line.split("|")[-1].strip()
        if re.match(r"^(https?|socks[45])://", line, re.I) or ":" in line:
            lines.append(line)
    return lines


@app.post("/api/proxies/bulk")
def bulk_proxies(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Gán danh sách proxy cho nhiều tài khoản theo thứ tự."""
    text = payload.get("text") or ""
    target = payload.get("target") or "enabled"
    clear = bool(payload.get("clear"))
    proxies = _parse_proxy_lines(text)

    if target == "selected":
        ids = [i for i in (payload.get("account_ids") or []) if store.account(i)]
    elif target == "all":
        ids = [a["id"] for a in store.accounts()]
    else:
        ids = [a["id"] for a in store.accounts() if a.get("enabled")]

    if not ids:
        raise HTTPException(400, "Không có tài khoản nào để gán proxy.")
    if not proxies:
        raise HTTPException(400, "Danh sách proxy trống hoặc sai định dạng.")

    applied = 0
    unmatched: list[str] = []
    for idx, account_id in enumerate(ids):
        if clear:
            store.delete_proxy(account_id)
        if idx < len(proxies):
            store.set_proxy(account_id, proxies[idx])
            applied += 1
    if len(proxies) > len(ids):
        unmatched = proxies[len(ids):]

    return {
        "ok": True,
        "parsed": len(proxies),
        "targets": len(ids),
        "applied": applied,
        "unused": len(unmatched),
    }


@app.post("/api/proxies/{account_id}/test")
def test_proxy(account_id: str) -> dict[str, Any]:
    proxy = store.proxy_secret(account_id)
    if not proxy:
        raise HTTPException(400, "Tài khoản chưa có proxy.")
    import requests

    proxies = {"http": f"http://{proxy['host']}:{proxy['port']}", "https": f"http://{proxy['host']}:{proxy['port']}"}
    if proxy.get("username"):
        auth = (proxy["username"], proxy.get("password", ""))
    else:
        auth = None
    started = time.time()
    try:
        r = requests.get("https://api.ipify.org?format=json", proxies=proxies, auth=auth, timeout=20)
        r.raise_for_status()
        ip = r.json().get("ip", "")
        ms = int((time.time() - started) * 1000)
        store.save_proxy_test(account_id, True, ip, ms)
        return {"ok": True, "ip": ip, "ms": ms}
    except Exception as exc:  # noqa: BLE001
        store.save_proxy_test(account_id, False, "", None)
        return {"ok": False, "error": str(exc)[:200]}


# ---------------------------------------------------------------- profiles
@app.get("/api/profiles")
def list_profiles() -> list[dict[str, Any]]:
    return store.profiles()


@app.post("/api/profiles")
def create_profile(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return store.upsert_profile(payload)


@app.put("/api/profiles/{profile_id}")
def update_profile(profile_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    payload["id"] = profile_id
    return store.upsert_profile(payload)


@app.delete("/api/profiles/{profile_id}")
def delete_profile(profile_id: str) -> dict[str, Any]:
    return {"ok": store.delete_profile(profile_id)}


# ---------------------------------------------------------------- settings
@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return store.settings()


@app.put("/api/settings")
def put_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return store.update_settings(payload)


@app.post("/api/settings/webhook-test")
def webhook_test() -> dict[str, Any]:
    import requests

    url = store.settings().get("webhook_url") or ""
    if not url:
        raise HTTPException(400, "Chưa có URL webhook.")
    try:
        r = requests.post(url, json={"content": "AUTO BUY: test webhook ✅"}, timeout=15)
        return {"ok": r.status_code in (200, 204), "status": r.status_code}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}


@app.get("/api/db/stats")
def db_stats() -> dict[str, Any]:
    return {"path": str(store.db.path), **store.stats()}


@app.post("/api/db/backup")
def db_backup() -> dict[str, Any]:
    target = store.db.path.parent / "backups" / f"yodobashi-{datetime.now():%Y%m%d-%H%M%S}.db"
    try:
        store.backup_to(target)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"Sao lưu lỗi: {exc}") from exc
    return {"ok": True, "path": str(target)}


# ---------------------------------------------------------------- monitor
@app.get("/api/monitor")
def get_monitor() -> dict[str, Any]:
    cfg = store.monitor()
    cfg["running"] = bool(_monitor and _monitor.running)
    cfg["stats"] = _monitor.stats if _monitor else {"scanned": 0, "filtered": 0, "links": 0}
    cfg["user"] = _monitor.user if _monitor else ""
    cfg["held"] = list(_held.values())
    return cfg


@app.put("/api/monitor")
def put_monitor(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return store.update_monitor(payload)


@app.post("/api/monitor/start")
def start_monitor(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    global _monitor
    token = store.discord_token()
    if not token:
        raise HTTPException(400, "Chưa lưu Discord token (tab Settings).")
    with _monitor_lock:
        if _monitor and _monitor.running:
            return {"ok": True, "already": True}
        cfg = store.monitor()
        dry = bool(payload.get("dry"))

        def on_link(link: dict[str, Any]) -> None:
            _log("monitor", "ok", f"[LINK] {link['url']}")
            if dry:
                return
            if cfg.get("auto_task") and cfg.get("account_ids"):
                opts = RunOptions(
                    {
                        "account_ids": cfg["account_ids"],
                        "product_url": link["url"],
                        "quantity": cfg.get("quantity", 1),
                        "max_to_cart": cfg.get("max_quantity", True),
                        "max_price": cfg.get("max_price", 0),
                        "auto_confirm": True,
                        "clear_cart": True,
                    }
                )
                for aid in cfg["account_ids"]:
                    _start_task(aid, opts)

        _monitor = discord_monitor.Monitor(token, cfg, log=lambda lv, tx: _log("monitor", lv, tx), on_link=on_link)
        try:
            _monitor.start()
        except Exception as exc:  # noqa: BLE001
            _monitor = None
            raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@app.post("/api/monitor/stop")
def stop_monitor() -> dict[str, Any]:
    global _monitor
    with _monitor_lock:
        if _monitor:
            _monitor.stop()
            _monitor = None
    return {"ok": True}


@app.get("/api/monitor/discord/channels")
def discord_channels() -> list[dict[str, Any]]:
    token = store.discord_token()
    if not token:
        raise HTTPException(400, "Chưa lưu Discord token.")
    try:
        return discord_monitor.list_guild_channels(token)
    except discord_monitor.DiscordError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/monitor/discord/test")
def discord_test() -> dict[str, Any]:
    token = store.discord_token()
    if not token:
        raise HTTPException(400, "Chưa lưu Discord token.")
    try:
        info = discord_monitor.me(token)
        return {"ok": True, "user": info.get("username", ""), "id": info.get("id", "")}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}


# ---------------------------------------------------------------- discover (mở Chrome để dò selector)
@app.post("/api/discover")
def discover(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    url = payload.get("url") or "https://www.yodobashi.com/"
    account_id = payload.get("account_id") or ""
    proxy = store.proxy_secret(account_id) if account_id else None
    try:
        driver = build_driver(account_id or "discover", proxy=proxy, headless=False)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"Không mở được Chrome: {exc}") from exc
    try:
        driver.get(url)
        time.sleep(3)
        shot = save_shot(driver, "discover")
        return {"ok": True, "url": driver.current_url, "title": driver.title, "shot": shot}
    finally:
        driver.quit()


def run(host: str = "127.0.0.1", port: int = 8790, log_level: str = "warning") -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level=log_level)


if __name__ == "__main__":
    run()
