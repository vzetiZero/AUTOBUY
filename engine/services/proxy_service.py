"""Nghiệp vụ proxy: gán, xoá, nhập hàng loạt, test IP + độ trễ."""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

from ..errors import NotFound, ServiceError
from ..store import Store

_SCHEME_RE = re.compile(r"^(https?|socks[45])://", re.I)


def parse_lines(text: str) -> list[str]:
    """Tách danh sách proxy từ text dán hoặc nội dung file.

    Nhận: `host:port:user:pass`, `user:pass@host:port`, URL đầy đủ,
    CSV `host,port,user,pass`, dạng có nhãn `label|proxy`, và file JSON
    (mảng chuỗi hoặc mảng object có host/port/username/password).
    """
    raw_text = (text or "").strip()
    if raw_text.startswith(("[", "{")):
        loaded = _parse_json(raw_text)
        if loaded:
            return loaded

    lines: list[str] = []
    for raw in raw_text.splitlines():
        line = raw.strip().strip('",;')
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if "|" in line:
            line = line.split("|")[-1].strip()
        # CSV: chỉ coi là CSV khi phần đầu không phải host:port
        if "," in line and ":" not in line.split(",")[0]:
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2 and parts[0] and parts[1].isdigit():
                line = ":".join(parts)
        if _SCHEME_RE.match(line) or ":" in line:
            lines.append(line)
    return lines


def _parse_json(raw: str) -> list[str]:
    """Đọc danh sách proxy từ JSON (mảng chuỗi hoặc mảng object)."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(data, dict):
        data = data.get("proxies") or data.get("list") or data.get("items") or []
    if not isinstance(data, list):
        return []
    out: list[str] = []
    for item in data:
        value = ""
        if isinstance(item, str):
            value = item.strip()
        elif isinstance(item, dict):
            server = str(item.get("server") or item.get("proxy") or item.get("url") or "")
            host = str(item.get("host") or item.get("ip") or "")
            port = str(item.get("port") or "")
            if not server and host:
                server = f"{host}:{port}" if port else host
            user = str(item.get("username") or item.get("user") or "")
            pwd = str(item.get("password") or item.get("pass") or "")
            if user and pwd and server:
                if "://" in server:
                    head, _, tail = server.partition("://")
                    value = f"{head}://{user}:{pwd}@{tail}"
                else:
                    value = f"{user}:{pwd}@{server}"
            else:
                value = server
        if value and (_SCHEME_RE.match(value) or ":" in value):
            out.append(value)
    return out


class ProxyService:
    def __init__(self, store: Store) -> None:
        self.store = store

    # ---------------------------------------------------------------- đọc
    def list_rows(self) -> list[dict[str, Any]]:
        out = []
        for acc in self.store.accounts():
            p = self.store.proxy_for(acc["id"])
            out.append(
                {
                    "account_id": acc["id"],
                    "account": f"{acc.get('name')} · {acc.get('email')}",
                    "proxy": p["label"] if p else "-",
                    "kind": (p or {}).get("kind", ""),
                    "has_proxy": bool(p),
                    "test": (p or {}).get("test", {"ok": None, "ip": "", "ms": None, "at": ""}),
                    "site": (p or {}).get("site", {"ok": None, "status": None, "at": ""}),
                }
            )
        return out

    def get(self, account_id: str) -> dict[str, Any]:
        if not self.store.account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        p = self.store.proxy_for(account_id)
        return p or {"account_id": account_id, "proxy": "-", "has_proxy": False}

    # ---------------------------------------------------------------- ghi
    def set(self, account_id: str, raw: str) -> dict[str, Any]:
        if not self.store.account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        raw = (raw or "").strip()
        if not raw:
            return self.remove(account_id)
        parsed_rows = parse_lines(raw)
        if not parsed_rows:
            raise ServiceError("Proxy không đúng định dạng. Ví dụ: host:port:user:pass")
        entry = self.store.set_proxy(account_id, parsed_rows[0])
        entry.pop("password", None)
        self.store.log_event("proxy.set", {"account_id": account_id, "label": entry.get("label", "")}, account_id)
        return entry

    def remove(self, account_id: str) -> dict[str, Any]:
        if not self.store.account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        removed = self.store.delete_proxy(account_id)
        return {"ok": True, "removed": removed, "account_id": account_id}

    def prune_blocked(self) -> dict[str, Any]:
        """Xoá mọi proxy đã test và bị Yodobashi chặn (site_ok = 0).

        Chỉ xoá cái có bằng chứng bị chặn; proxy chưa test được giữ lại.
        """
        ids = self.store.delete_blocked_proxies()
        if ids:
            self.store.log_event("proxy.prune_blocked", {"account_ids": ids, "count": len(ids)})
        return {"ok": True, "removed": len(ids), "account_ids": ids}

    def bulk(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Gán danh sách proxy cho nhiều tài khoản theo thứ tự.

        target: `enabled` (đang bật) · `selected` · `all`
        mode:   `each` (chia đều) · `rotate` (lặp lại danh sách) · `reuse` (dùng chung proxy đầu)
        """
        text = payload.get("text") or ""
        target = payload.get("target") or "enabled"
        mode = (payload.get("mode") or "each").strip().lower()
        clear = bool(payload.get("clear"))
        proxies = parse_lines(text)

        if target == "selected":
            ids = [i for i in (payload.get("account_ids") or []) if self.store.account(i)]
        elif target == "all":
            ids = [a["id"] for a in self.store.accounts()]
        else:
            ids = [a["id"] for a in self.store.accounts() if a.get("enabled")]

        if not ids:
            raise ServiceError("Không có tài khoản nào để gán proxy.")
        if not proxies:
            raise ServiceError("Danh sách proxy trống hoặc sai định dạng.")

        applied = 0
        skipped: list[str] = []
        missing: list[str] = []
        for idx, account_id in enumerate(ids):
            if clear:
                self.store.delete_proxy(account_id)
            if mode == "rotate":
                candidate = proxies[idx % len(proxies)]
            elif mode == "reuse":
                candidate = proxies[0]
            else:
                if idx >= len(proxies):
                    missing.append(account_id)
                    continue
                candidate = proxies[idx]
            try:
                self.store.set_proxy(account_id, candidate)
                applied += 1
            except Exception as exc:  # noqa: BLE001
                skipped.append(f"{account_id}: {exc}")
        unused = max(0, len(proxies) - applied) if mode == "each" else 0
        self.store.log_event(
            "proxy.bulk",
            {"parsed": len(proxies), "targets": len(ids), "applied": applied, "unused": unused, "mode": mode},
        )
        return {
            "ok": True,
            "parsed": len(proxies),
            "targets": len(ids),
            "applied": applied,
            "unused": unused,
            "missing": len(missing),
            "missing_ids": missing,
            "errors": skipped,
        }

    def distribute(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Chia vòng danh sách proxy cho các tài khoản (dùng lại khi ít proxy hơn acc)."""
        text = payload.get("text") or ""
        target = payload.get("target") or "all"
        proxies = parse_lines(text)
        if not proxies:
            raise ServiceError("Danh sách proxy trống hoặc sai định dạng.")
        ids = [a["id"] for a in self.store.accounts() if target == "all" or a.get("enabled")]
        if not ids:
            raise ServiceError("Không có tài khoản nào để gán proxy.")
        applied = 0
        for idx, account_id in enumerate(ids):
            self.store.set_proxy(account_id, proxies[idx % len(proxies)])
            applied += 1
        return {"ok": True, "parsed": len(proxies), "targets": len(ids), "applied": applied}

    # ---------------------------------------------------------------- test
    def test(self, account_id: str, log: Callable[[str, str], None] | None = None) -> dict[str, Any]:
        proxy = self.store.proxy_secret(account_id)
        if not proxy:
            raise ServiceError("Tài khoản chưa có proxy.")
        result = self._probe(proxy)
        self.store.save_proxy_test(account_id, bool(result.get("ok")), result.get("ip", ""), result.get("ms"))
        if log:
            log(
                "ok" if result.get("ok") else "warn",
                f"[PROXY] {proxy.get('label', '')} → {result.get('ip') or result.get('error', '')}",
            )
        return result

    def test_all(self, log: Callable[[str, str], None] | None = None) -> list[dict[str, Any]]:
        """Test song song mọi proxy đang gán (nhanh hơn nhiều so với tuần tự)."""
        from concurrent.futures import ThreadPoolExecutor

        items = [a for a in self.store.accounts() if self.store.proxy_for(a["id"])]

        def run(acc: dict[str, Any]) -> dict[str, Any]:
            try:
                r = self.test(acc["id"], log=log)
            except ServiceError as exc:
                r = {"ok": False, "error": exc.message}
            except Exception as exc:  # noqa: BLE001
                r = {"ok": False, "error": str(exc)[:200]}
            return {"account_id": acc["id"], "account": acc.get("name"), **r}

        if not items:
            return []
        with ThreadPoolExecutor(max_workers=min(8, len(items))) as pool:
            return list(pool.map(run, items))

    # ---------------------------------------------------------------- test theo site
    @staticmethod
    def _probe_site(proxy: dict[str, Any], url: str, timeout: float = 45) -> dict[str, Any]:
        """Kiểm tra proxy có mở được đúng trang đích (mặc định yodobashi.com).

        Phải dùng Chrome thật: yodobashi.com chặn theo dấu vết TLS/header nên
        `requests` bị 403 với mọi proxy, kể cả proxy Chrome mở được. Đồng thời
        proxy "sống" (đổi được IP) vẫn có thể bị site chặn kiểu `Access Denied`.
        """
        from .. import browser

        return browser.probe_site(proxy, url, headless=True, timeout=timeout)

    def test_site(self, account_id: str, url: str = "", log: Callable[[str, str], None] | None = None) -> dict[str, Any]:
        proxy = self.store.proxy_secret(account_id)
        if not proxy:
            raise ServiceError("Tài khoản chưa có proxy.")
        target = (url or "").strip() or "https://www.yodobashi.com/"
        result = self._probe_site(proxy, target)
        self.store.save_proxy_site(account_id, bool(result.get("ok")), result.get("status"))
        if log:
            log(
                "ok" if result.get("ok") else "warn",
                f"[PROXY→SITE] {proxy.get('label', '')} → {'OK' if result.get('ok') else result.get('error', 'lỗi')}",
            )
        return result

    def test_site_all(self, url: str = "", log: Callable[[str, str], None] | None = None) -> list[dict[str, Any]]:
        """Kiểm tra song song mọi proxy với đúng trang đích (mở Chrome thật).

        Giới hạn 3 Chrome cùng lúc để không bóp nghẹt máy và không bị site
        coi là tấn công.
        """
        from concurrent.futures import ThreadPoolExecutor

        target = (url or "").strip() or "https://www.yodobashi.com/"
        items = [a for a in self.store.accounts() if self.store.proxy_for(a["id"])]

        def run(acc: dict[str, Any]) -> dict[str, Any]:
            try:
                r = self.test_site(acc["id"], target, log=log)
            except ServiceError as exc:
                r = {"ok": False, "error": exc.message}
            except Exception as exc:  # noqa: BLE001
                r = {"ok": False, "error": str(exc)[:200]}
            return {"account_id": acc["id"], "account": acc.get("name"), **r}

        if not items:
            return []
        with ThreadPoolExecutor(max_workers=min(3, len(items))) as pool:
            return list(pool.map(run, items))

    @staticmethod
    def _probe(proxy: dict[str, Any], timeout: float = 12) -> dict[str, Any]:
        import requests

        started = time.time()
        try:
            proxies = build_requests_proxies(proxy)
        except ServiceError as exc:
            return {"ok": False, "error": exc.message, "ms": 0}
        try:
            r = requests.get("https://api.ipify.org?format=json", proxies=proxies, timeout=timeout)
            r.raise_for_status()
            ip = (r.json() or {}).get("ip", "")
            ms = int((time.time() - started) * 1000)
            return {"ok": True, "ip": ip, "ms": ms, "exit": ip}
        except Exception as exc:  # noqa: BLE001
            ms = int((time.time() - started) * 1000)
            return {"ok": False, "error": _short_error(exc), "ms": ms}


def build_requests_proxies(proxy: dict[str, Any]) -> dict[str, str]:
    """Dict `proxies=` cho requests, có nhúng user/pass vào URL.

    Lưu ý: `requests(..., auth=...)` là auth cho SERVER ĐÍCH, không phải cho
    proxy — proxy auth bắt buộc phải nằm trong URL `scheme://user:pass@host:port`.
    """
    host = str(proxy.get("host") or "").strip()
    if not host:
        raise ServiceError("Proxy thiếu host.")
    try:
        port = int(proxy.get("port") or 0)
    except (TypeError, ValueError) as exc:
        raise ServiceError("Proxy sai cổng.") from exc
    scheme = "socks5" if str(proxy.get("kind", "")).startswith("socks") else "http"
    user = str(proxy.get("username") or "")
    pwd = str(proxy.get("password") or "")
    if user:
        from urllib.parse import quote

        url = f"{scheme}://{quote(user, safe='')}:{quote(pwd, safe='')}@{host}:{port}"
    else:
        url = f"{scheme}://{host}:{port}"
    return {"http": url, "https": url}


def _short_error(exc: BaseException) -> str:
    """Rút gọn lỗi kết nối thành câu dễ hiểu cho người dùng."""
    text = str(exc)
    low = text.lower()
    if "407" in text or "proxy authentication" in low:
        return "Proxy đòi đăng nhập — sai user/pass"
    if "timed out" in low or "timeout" in low:
        return "Hết thời gian chờ (proxy không phản hồi)"
    if "connection refused" in low or "actively refused" in low:
        return "Kết nối bị từ chối (sai host/port)"
    if "name or service not known" in low or "getaddrinfo" in low or "nodename" in low:
        return "Không phân giải được host proxy"
    if "socks" in low:
        return "SOCKS lỗi (thử proxy HTTP thay vì SOCKS)"
    if "ssl" in low:
        return "Lỗi SSL khi qua proxy"
    if "max retries" in low:
        return "Không kết nối được proxy"
    return text.split("\n")[0][:120]
