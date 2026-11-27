"""Nghiệp vụ hệ thống: health, thống kê, sao lưu/khôi phục, log file, discover."""
from __future__ import annotations

import os
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..browser import build_driver, save_shot
from ..db import DATA_DIR
from ..errors import ServiceError
from ..store import Store

LOG_DIR = DATA_DIR / "logs"
SHOT_DIR = DATA_DIR / "shots"
BACKUP_DIR = DATA_DIR / "backups"
PROFILE_DIR = DATA_DIR / "chrome_profiles"


def _rm_profile(account_id: str) -> None:
    """Dọn profile Chrome tạm sau khi dò/kiểm tra xong."""
    try:
        shutil.rmtree(PROFILE_DIR / account_id, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass


class SystemService:
    def __init__(self, store: Store, registry: Any = None, logs: Any = None, tasks: Any = None, monitor: Any = None) -> None:
        self.store = store
        self.registry = registry
        self.logs = logs
        self.tasks = tasks
        self.monitor = monitor
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- health
    def health(self) -> dict[str, Any]:
        import selenium

        mon = self.monitor.state() if self.monitor else {}
        return {
            "ok": True,
            "time": datetime.now().isoformat(timespec="seconds"),
            "version": "1.1.0",
            "selenium": getattr(selenium, "__version__", "?"),
            "python": os.sys.version.split()[0],
            "tasks": {
                "active": self.registry.active_count() if self.registry else 0,
                "in_memory": len(self.registry.tasks) if self.registry else 0,
            },
            "monitor": {"running": bool(mon.get("running")), "user": mon.get("user", "")},
            "db": {"path": str(self.store.db.path), **self.store.stats()},
        }

    def overview(self) -> dict[str, Any]:
        """Dữ liệu tổng hợp cho dashboard/trang chủ."""
        return {
            "health": self.health(),
            "accounts": self.store.stats(),
            "runs": self.store.run_stats(),
            "recent_runs": self.store.runs(limit=10),
            "recent_events": self.store.events(limit=10),
            "held": self.tasks.held() if self.tasks else [],
        }

    # ---------------------------------------------------------------- log file
    def log_path(self) -> Path:
        return LOG_DIR / f"autobuy-{datetime.now():%Y%m%d}.log"

    def append_log(self, entry: dict[str, Any]) -> None:
        """Sink cho LogBuffer: ghi mỗi dòng log ra file ngày."""
        try:
            with open(self.log_path(), "a", encoding="utf-8") as fh:
                fh.write(f"{entry.get('at','')}\t{entry.get('level','')}\t{entry.get('task_id','')}\t{entry.get('text','')}\n")
        except OSError:
            pass

    def log_files(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted(LOG_DIR.glob("*.log"), reverse=True):
            out.append({"name": p.name, "size": p.stat().st_size, "path": str(p)})
        return out

    def read_log(self, name: str, limit: int = 2000) -> list[str]:
        safe = Path(name).name
        path = LOG_DIR / safe
        if not path.exists():
            raise ServiceError("Không có file log này.")
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-limit:]

    # ---------------------------------------------------------------- backup
    def backup(self) -> dict[str, Any]:
        target = BACKUP_DIR / f"autobuy-{datetime.now():%Y%m%d-%H%M%S}.db"
        try:
            self.store.backup_to(target)
        except Exception as exc:  # noqa: BLE001
            raise ServiceError(f"Sao lưu lỗi: {exc}") from exc
        return {"ok": True, "path": str(target), "size": target.stat().st_size}

    def backups(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted(BACKUP_DIR.glob("*.db"), reverse=True):
            st = p.stat()
            out.append(
                {
                    "name": p.name,
                    "size": st.st_size,
                    "path": str(p),
                    "at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                }
            )
        return out

    def restore(self, name: str) -> dict[str, Any]:
        """Khôi phục từ bản backup (an toàn: sao lưu bản hiện tại trước)."""
        safe = Path(name).name
        src = BACKUP_DIR / safe
        if not src.exists():
            raise ServiceError("Không có bản backup này.")
        safety = BACKUP_DIR / f"before-restore-{datetime.now():%Y%m%d-%H%M%S}.db"
        self.store.backup_to(safety)
        target = self.store.db.path
        # xoá file WAL/SHM cũ rồi thay bằng bản backup
        for suffix in ("-wal", "-shm"):
            p = Path(str(target) + suffix)
            if p.exists():
                p.unlink()
        with self.store._lock:  # noqa: SLF001 — cùng tiến trình
            self.store.db.close()
            shutil.copy2(src, target)
            from ..db import Database

            self.store.db = Database(target)
        return {"ok": True, "restored": safe, "safety_copy": str(safety)}

    # ---------------------------------------------------------------- discover
    def check_link(self, url: str, account_id: str = "") -> dict[str, Any]:
        """Kiểm tra nhanh một link (dùng cho nút "Kiểm tra" và tiền kiểm)."""
        import requests

        url = (url or "").strip()
        if not url:
            raise ServiceError("Chưa nhập link cần kiểm tra.")
        if not url.lower().startswith(("http://", "https://")):
            raise ServiceError("Link phải bắt đầu bằng http:// hoặc https://")
        proxy = self.store.proxy_secret(account_id) if account_id else None
        proxies = None
        if proxy:
            from .proxy_service import build_requests_proxies

            try:
                proxies = build_requests_proxies(proxy)
            except ServiceError:
                proxies = None
        started = time.time()
        try:
            r = requests.get(
                url,
                timeout=20,
                allow_redirects=True,
                proxies=proxies,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AUTO BUY"},
            )
            text = r.text or ""
            import re

            title = ""
            m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
            if m:
                title = re.sub(r"\s+", " ", m.group(1)).strip()[:160]
            return {
                "ok": r.status_code < 400,
                "status": r.status_code,
                "url": r.url,
                "title": title,
                "ms": int((time.time() - started) * 1000),
                "via_proxy": bool(proxy),
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "status": 0,
                "error": str(exc)[:200],
                "ms": int((time.time() - started) * 1000),
                "via_proxy": bool(proxy),
            }

    def discover(self, url: str, account_id: str = "") -> dict[str, Any]:
        """Mở Chrome thật để kiểm tra trang / dò selector."""
        url = (url or "https://www.yodobashi.com/").strip()
        proxy = self.store.proxy_secret(account_id) if account_id else None
        # Profile tạm cho lần dò — không để rác lại trong data/chrome_profiles
        probe_id = f"discover-{int(time.time())}"
        try:
            driver = build_driver(probe_id, proxy=proxy, headless=False)
        except Exception as exc:  # noqa: BLE001
            _rm_profile(probe_id)
            raise ServiceError(f"Không mở được Chrome: {exc}") from exc
        try:
            driver.get(url)
            time.sleep(3)
            shot = save_shot(driver, "discover")
            title = driver.title
            current = driver.current_url
            body = ""
            try:
                body = (driver.find_element("tag name", "body").text or "")[:400]
            except Exception:  # noqa: BLE001
                pass
            return {"ok": True, "url": current, "title": title, "shot": shot, "preview": body}
        finally:
            try:
                driver.quit()
            except Exception:  # noqa: BLE001
                pass
            _rm_profile(probe_id)

    # ---------------------------------------------------------------- maintenance
    def cleanup(self, days: int = 14) -> dict[str, Any]:
        """Xoá ảnh chụp và log cũ hơn N ngày."""
        cutoff = time.time() - days * 86400
        removed = 0
        for folder in (SHOT_DIR, LOG_DIR):
            for p in folder.glob("*"):
                try:
                    if p.stat().st_mtime < cutoff:
                        p.unlink()
                        removed += 1
                except OSError:
                    continue
        return {"ok": True, "removed": removed, "older_than_days": days}

    def prune_runs(self, keep: int = 500) -> dict[str, Any]:
        """Giữ N lượt chạy gần nhất trong DB."""
        total = self.store.db.scalar("SELECT COUNT(*) FROM runs", default=0) or 0
        if total <= keep:
            return {"ok": True, "removed": 0}
        self.store.db.exec(
            "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY started_at DESC LIMIT ?)", (keep,)
        )
        return {"ok": True, "removed": max(0, total - keep)}
