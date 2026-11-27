"""Monitor kênh Discord bằng user token: lắng nghe tin nhắn, lọc link, bắt link mới.

Dùng REST + Gateway (websocket) trực tiếp, không cần thư viện discord.py.
Chỉ đọc tin nhắn trong các kênh được cấu hình.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Callable
from urllib.parse import urlparse

import requests
import websocket

API = "https://discord.com/api/v10"
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
YODOBASHI_RE = re.compile(r"yodobashi\.com", re.I)


class DiscordError(RuntimeError):
    pass


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": token,
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    }


def me(token: str) -> dict[str, Any]:
    r = requests.get(f"{API}/users/@me", headers=_headers(token), timeout=20)
    if r.status_code == 401:
        raise DiscordError("Token Discord không hợp lệ (401).")
    r.raise_for_status()
    return r.json()


def guilds(token: str) -> list[dict[str, Any]]:
    r = requests.get(f"{API}/users/@me/guilds", headers=_headers(token), timeout=20)
    if r.status_code != 200:
        raise DiscordError(f"Không lấy được server (HTTP {r.status_code}).")
    return r.json()


def channels(token: str, guild_id: str) -> list[dict[str, Any]]:
    r = requests.get(f"{API}/guilds/{guild_id}/channels", headers=_headers(token), timeout=20)
    if r.status_code != 200:
        raise DiscordError(f"Không lấy được kênh (HTTP {r.status_code}).")
    return [c for c in r.json() if c.get("type") in (0, 5)]


def extract_links(text: str) -> list[str]:
    return [u.rstrip(".,;") for u in URL_RE.findall(text or "")]


class Monitor:
    """Vòng lặp gateway; gọi `on_link` khi phát hiện link mới."""

    def __init__(
        self,
        token: str,
        config: dict[str, Any],
        log: Callable[[str, str], None],
        on_link: Callable[[dict[str, Any]], None],
    ) -> None:
        self.token = token
        self.config = config
        self.log = log
        self.on_link = on_link
        self._stop = threading.Event()
        self._ws: websocket.WebSocketApp | None = None
        self._thread: threading.Thread | None = None
        self._seen: dict[str, float] = {}
        self.stats = {"scanned": 0, "filtered": 0, "links": 0}
        self.user = ""

    # ---------- vòng đời ----------
    def start(self) -> None:
        info = me(self.token)
        self.user = info.get("username", "") + (f"#{info['discriminator']}" if info.get("discriminator") not in (None, "0") else "")
        self.log("ok", f"Đã kết nối Discord: {self.user}")
        self._thread = threading.Thread(target=self._run_gateway, name="discord-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    # ---------- gateway ----------
    def _run_gateway(self) -> None:
        backoff = 2
        while not self._stop.is_set():
            try:
                self._ws = websocket.WebSocketApp(
                    GATEWAY,
                    on_message=self._on_message,
                    on_error=lambda _ws, err: self.log("warn", f"Discord ws error: {err}"),
                    on_close=lambda *_a: self.log("info", "Discord gateway đóng kết nối."),
                )
                self._ws.run_forever(ping_interval=40, ping_timeout=20)
            except Exception as exc:  # noqa: BLE001
                self.log("warn", f"Gateway lỗi: {exc}")
            if self._stop.is_set():
                break
            self.log("info", f"Kết nối lại Discord sau {backoff}s...")
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)

    def _on_message(self, _ws, raw: str) -> None:
        data = json.loads(raw)
        op = data.get("op")
        if op == 10:  # hello
            interval = data["d"]["heartbeat_interval"] / 1000
            threading.Thread(target=self._heartbeat, args=(interval,), daemon=True).start()
            self._identify()
        elif op == 0 and data.get("t") in ("MESSAGE_CREATE", "MESSAGE_UPDATE"):
            self._handle_message(data["d"])
        elif op == 7:  # reconnect
            try:
                _ws.close()
            except Exception:
                pass

    def _heartbeat(self, interval: float) -> None:
        while not self._stop.is_set() and self._ws:
            try:
                self._ws.send(json.dumps({"op": 1, "d": None}))
            except Exception:
                return
            time.sleep(interval)

    def _identify(self) -> None:
        if not self._ws:
            return
        self._ws.send(
            json.dumps(
                {
                    "op": 2,
                    "d": {
                        "token": self.token,
                        "capabilities": 125,
                        "properties": {
                            "os": "Windows",
                            "browser": "Chrome",
                            "device": "",
                            "system_locale": "ja-JP",
                            "browser_user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
                            "browser_version": "141.0.0.0",
                            "os_version": "10",
                            "referrer": "",
                            "referring_domain": "",
                            "release_channel": "stable",
                        },
                        "compress": False,
                    },
                }
            )
        )

    # ---------- lọc ----------
    def _wanted_channel(self, channel_id: str) -> bool:
        chans = self.config.get("channels") or []
        if not chans:
            return True
        return any(c.get("id") == channel_id for c in chans)

    def _passes_filters(self, text: str) -> bool:
        low = (text or "").lower()
        any_kw = [k.lower() for k in self.config.get("keywords_any") or [] if k]
        all_kw = [k.lower() for k in self.config.get("keywords_all") or [] if k]
        oos = [k.lower() for k in self.config.get("keywords_out_of_stock") or [] if k]
        excl = [k.lower() for k in self.config.get("keywords_exclude") or [] if k]

        if any(k in low for k in excl):
            return False
        if any(k in low for k in oos) and not any(k in low for k in any_kw + all_kw):
            return False
        if any_kw and not any(k in low for k in any_kw):
            return False
        if all_kw and not all(k in low for k in all_kw):
            return False
        return True

    def _handle_message(self, msg: dict[str, Any]) -> None:
        if not self._wanted_channel(str(msg.get("channel_id"))):
            return
        author = msg.get("author") or {}
        if author.get("bot"):
            return
        text = msg.get("content") or ""
        self.stats["scanned"] += 1
        if not self._passes_filters(text):
            self.stats["filtered"] += 1
            return

        dedupe = float(self.config.get("dedupe_seconds") or 60)
        now = time.time()
        for link in extract_links(text):
            if not YODOBASHI_RE.search(link):
                continue
            key = link
            if now - self._seen.get(key, 0) < dedupe:
                continue
            self._seen[key] = now
            self.stats["links"] += 1
            self.log("ok", f"[LINK] {link}")
            try:
                self.on_link({"url": link, "channel_id": msg.get("channel_id"), "author": author.get("username", ""), "text": text[:500]})
            except Exception as exc:  # noqa: BLE001
                self.log("warn", f"Xử lý link lỗi: {exc}")


def list_guild_channels(token: str) -> list[dict[str, Any]]:
    """Dò toàn bộ server + kênh để UI chọn nhanh."""
    out: list[dict[str, Any]] = []
    for g in guilds(token):
        try:
            chans = channels(token, g["id"])
        except DiscordError:
            continue
        for c in chans:
            out.append({"id": c["id"], "name": c.get("name", ""), "guild": g.get("name", ""), "guild_id": g["id"]})
    return out
