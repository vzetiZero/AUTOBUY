"""Nghiệp vụ tài khoản: CRUD, bật/tắt, kiểm tra dùng được để chạy task."""
from __future__ import annotations

from typing import Any

from ..errors import Conflict, NotFound, ServiceError
from ..store import Store


def _public(acc: dict[str, Any]) -> dict[str, Any]:
    """Bỏ mật khẩu, gắn cờ has_password."""
    out = dict(acc)
    out["has_password"] = bool(out.get("password"))
    out.pop("password", None)
    return out


class AccountService:
    def __init__(self, store: Store) -> None:
        self.store = store

    # ---------------------------------------------------------------- đọc
    def list(self) -> list[dict[str, Any]]:
        accounts = self.store.accounts()
        out = []
        for acc in accounts:
            row = _public(acc)
            proxy = self.store.proxy_for(acc["id"])
            row["proxy_label"] = proxy["label"] if proxy else "-"
            row["has_proxy"] = bool(proxy)
            row["ready"] = self.readiness(row)["ready"]
            out.append(row)
        return out

    def get(self, account_id: str) -> dict[str, Any]:
        acc = self.store.account(account_id)
        if not acc:
            raise NotFound(f"Không có tài khoản {account_id}.")
        row = _public(acc)
        proxy = self.store.proxy_for(account_id)
        row["proxy_label"] = proxy["label"] if proxy else "-"
        row["has_proxy"] = bool(proxy)
        return row

    # ---------------------------------------------------------------- ghi
    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = self._validate(payload, require_password=True)
        if not data.get("name"):
            data["name"] = f"acc{len(self.store.accounts()) + 1}"
        self._ensure_unique(data.get("email", ""))
        acc = self.store.upsert_account(data)
        self.store.log_event("account.create", {"name": acc.get("name"), "email": acc.get("email")}, acc.get("id", ""))
        return self.get(acc["id"])

    def update(self, account_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.store.account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        data = self._validate(payload, require_password=False)
        if data.get("email"):
            self._ensure_unique(data["email"], ignore_id=account_id)
        self.store.upsert_account({**data, "id": account_id})
        return self.get(account_id)

    def delete(self, account_id: str) -> dict[str, Any]:
        if not self.store.delete_account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        return {"ok": True, "id": account_id}

    def toggle(self, account_id: str) -> dict[str, Any]:
        acc = self.store.toggle_account(account_id)
        if not acc:
            raise NotFound(f"Không có tài khoản {account_id}.")
        return {"ok": True, "id": account_id, "enabled": bool(acc.get("enabled", True))}

    def set_enabled(self, account_id: str, enabled: bool) -> dict[str, Any]:
        if not self.store.account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        self.store.upsert_account({"id": account_id, "enabled": bool(enabled)})
        return self.get(account_id)

    def bulk_set_enabled(self, account_ids: list[str], enabled: bool) -> dict[str, Any]:
        changed = 0
        for aid in account_ids or []:
            if self.store.account(aid):
                self.store.upsert_account({"id": aid, "enabled": bool(enabled)})
                changed += 1
        return {"ok": True, "changed": changed, "enabled": bool(enabled)}

    def assign_profile(self, account_id: str, profile_name: str) -> dict[str, Any]:
        if not self.store.account(account_id):
            raise NotFound(f"Không có tài khoản {account_id}.")
        if profile_name and not self.store.profile_by_name(profile_name):
            raise NotFound(f"Không có profile tên {profile_name}.")
        self.store.upsert_account({"id": account_id, "profile": profile_name})
        return self.get(account_id)

    # ---------------------------------------------------------------- kiểm tra
    def readiness(self, acc: dict[str, Any]) -> dict[str, Any]:
        """Tài khoản có đủ điều kiện chạy task không, và thiếu gì."""
        missing: list[str] = []
        if not acc.get("email"):
            missing.append("email")
        if not acc.get("has_password", True):
            missing.append("mật khẩu")
        if not acc.get("enabled", True):
            missing.append("đang tắt")
        profile = acc.get("profile") or ""
        if profile and not self.store.profile_by_name(profile):
            missing.append(f"profile '{profile}' không tồn tại")
        return {"ready": not missing, "missing": missing}

    def assert_ready(self, account_id: str) -> dict[str, Any]:
        acc = self.get(account_id)
        check = self.readiness(acc)
        if not check["ready"]:
            raise Conflict(f"Tài khoản {acc.get('name') or account_id} chưa sẵn sàng: {', '.join(check['missing'])}.")
        return acc

    # ---------------------------------------------------------------- nội bộ
    def _validate(self, payload: dict[str, Any], require_password: bool) -> dict[str, Any]:
        data = dict(payload or {})
        data.pop("has_password", None)
        data.pop("proxy_label", None)
        data.pop("has_proxy", None)
        data.pop("ready", None)
        email = str(data.get("email", "")).strip()
        if require_password:
            if not email:
                raise ServiceError("Email không được trống.")
            if not str(data.get("password") or "").strip():
                raise ServiceError("Mật khẩu không được trống.")
        elif email and "@" not in email:
            raise ServiceError("Email không hợp lệ.")
        if email and "@" not in email:
            raise ServiceError("Email không hợp lệ.")
        if "email" in data:
            data["email"] = email
        return data

    def _ensure_unique(self, email: str, ignore_id: str = "") -> None:
        email = (email or "").strip().lower()
        if not email:
            return
        for acc in self.store.accounts():
            if acc["id"] == ignore_id:
                continue
            if (acc.get("email") or "").strip().lower() == email:
                raise Conflict(f"Email {email} đã có ở tài khoản {acc.get('name')}.")
