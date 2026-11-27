"""Nghiệp vụ hồ sơ thẻ (tên profile + số thẻ + CVV, mã hoá DPAPI)."""
from __future__ import annotations

import re
from typing import Any

from ..errors import Conflict, NotFound, ServiceError
from ..store import Store


class ProfileService:
    def __init__(self, store: Store) -> None:
        self.store = store

    def list(self) -> list[dict[str, Any]]:
        out = []
        used = {a.get("profile") for a in self.store.accounts() if a.get("profile")}
        for p in self.store.profiles():
            row = dict(p)
            row["in_use"] = row.get("name") in used
            row["accounts"] = [a.get("name") for a in self.store.accounts() if a.get("profile") == row.get("name")]
            out.append(row)
        return out

    def get(self, profile_id: str) -> dict[str, Any]:
        p = next((x for x in self.store.profiles() if x["id"] == profile_id), None)
        if not p:
            raise NotFound(f"Không có profile {profile_id}.")
        return p

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = self._validate(payload)
        if not data.get("name"):
            raise ServiceError("Tên profile không được trống.")
        self._ensure_unique(data["name"])
        out = self.store.upsert_profile(data)
        return self.get(out["id"])

    def update(self, profile_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        cur = self.get(profile_id)
        data = self._validate(payload)
        if data.get("name") and data["name"] != cur.get("name"):
            self._ensure_unique(data["name"], ignore_id=profile_id)
            # đổi tên: cập nhật luôn account đang trỏ tới
            for acc in self.store.accounts():
                if acc.get("profile") == cur.get("name"):
                    self.store.upsert_account({"id": acc["id"], "profile": data["name"]})
        self.store.upsert_profile({**data, "id": profile_id})
        return self.get(profile_id)

    def delete(self, profile_id: str) -> dict[str, Any]:
        cur = self.get(profile_id)
        users = [a.get("name") for a in self.store.accounts() if a.get("profile") == cur.get("name")]
        if users:
            raise Conflict(f"Profile đang được dùng bởi: {', '.join(users)}. Gỡ khỏi tài khoản trước.")
        if not self.store.delete_profile(profile_id):
            raise NotFound(f"Không có profile {profile_id}.")
        return {"ok": True, "id": profile_id}

    def reveal_cvv(self, profile_id: str) -> dict[str, Any]:
        """Chỉ trả CVV khi người dùng chủ động bấm xem."""
        p = self.store.profile_secret(profile_id)
        if not p:
            raise NotFound(f"Không có profile {profile_id}.")
        return {"ok": True, "cvv": p.get("cvv", ""), "card_last4": (p.get("card_number") or "")[-4:]}

    # ---------------------------------------------------------------- nội bộ
    def _validate(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = dict(payload or {})
        for k in ("in_use", "accounts", "has_cvv"):
            data.pop(k, None)
        card = re.sub(r"\D", "", str(data.get("card_number") or ""))
        if card and len(card) not in (14, 15, 16, 19):
            raise ServiceError("Số thẻ phải có 14–19 chữ số.")
        if card:
            data["card_number"] = card
        exp = str(data.get("card_exp") or "").strip()
        if exp and not re.match(r"^(\d{2}\s*/\s*\d{2}|\d{4}-\d{2})$", exp):
            raise ServiceError("Hạn thẻ phải dạng MM/YY.")
        cvv = str(data.get("cvv") or "").strip()
        if cvv and not re.match(r"^\d{3,4}$", cvv):
            raise ServiceError("CVV phải 3–4 chữ số.")
        return data

    def _ensure_unique(self, name: str, ignore_id: str = "") -> None:
        for p in self.store.profiles():
            if p["id"] != ignore_id and (p.get("name") or "").strip().lower() == name.strip().lower():
                raise Conflict(f"Đã có profile tên {name}.")
