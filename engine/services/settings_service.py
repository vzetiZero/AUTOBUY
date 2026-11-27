"""Nghiệp vụ cài đặt: chuẩn hoá + kiểm tra giá trị trước khi lưu."""
from __future__ import annotations

from typing import Any

from ..errors import ServiceError
from ..store import Store

# (khoá, min, max, kiểu)
_RANGES: dict[str, tuple[float, float, type]] = {
    "timeout_request": (3, 120, int),
    "monitor_cycle": (0.5, 120, float),
    "login_before_min": (0, 60, float),
    "wait_3ds": (30, 900, int),
    "wait_card_next": (5, 300, int),
    "wait_checkout": (5, 300, int),
}


class SettingsService:
    def __init__(self, store: Store) -> None:
        self.store = store

    def get(self) -> dict[str, Any]:
        return self.store.settings()

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = dict(payload or {})
        for key, (low, high, cast) in _RANGES.items():
            if key in data and data[key] is not None:
                try:
                    value = cast(data[key])
                except (TypeError, ValueError) as exc:
                    raise ServiceError(f"{key} phải là số.") from exc
                if not low <= value <= high:
                    raise ServiceError(f"{key} phải trong khoảng {low}–{high}.")
                data[key] = value
        hook = str(data.get("webhook_url") or "").strip()
        if hook and not hook.startswith("https://"):
            raise ServiceError("Webhook phải là URL https://")
        return self.store.update_settings(data)

    def test_webhook(self) -> dict[str, Any]:
        import requests

        url = self.store.settings().get("webhook_url") or ""
        if not url:
            raise ServiceError("Chưa có URL webhook.")
        try:
            r = requests.post(url, json={"content": "AUTO BUY: test webhook ✅"}, timeout=15)
            return {"ok": r.status_code in (200, 204), "status": r.status_code}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:200]}

    def notify(self, title: str, body: str, ok: bool = True) -> bool:
        """Gửi thông báo webhook (dùng chung cho task/monitor)."""
        import requests

        url = self.store.settings().get("webhook_url") or ""
        if not url:
            return False
        try:
            r = requests.post(
                url,
                json={
                    "content": None,
                    "embeds": [
                        {
                            "title": title[:240],
                            "description": body[:1800],
                            "color": 0x2ECC71 if ok else 0xE74C3C,
                        }
                    ],
                },
                timeout=15,
            )
            return r.status_code in (200, 204)
        except Exception:  # noqa: BLE001
            return False

    def set_discord_token(self, token: str) -> dict[str, Any]:
        return self.store.update_settings({"discord_token": token})
